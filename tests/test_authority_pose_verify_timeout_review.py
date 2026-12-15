"""Offline review reproductions for the 4-second Company pose verification timeout.

Exercises real GamePoseChannel + CompanyPoseTrial over loopback UDP (with
socket_owner patched for cross-platform offline execution), real Lua bridge
logic from src/authority/lua/company_ship_pose.lua via lupa.luajit21, and
the MD contract in src/authority/md/company_ship_pose.xml. No live X4 process
is launched and no production files are modified.
"""
from collections import deque
from pathlib import Path
import select
import socket
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tools/dev')]

from authority.company_ships import CompanyShip, CompanyShipCatalogue
from authority_company_pose_trial import (
    CompanyPoseTrial,
    GamePoseChannel,
    READBACK_METRES,
    TransferNotVisible,
    VERIFY_TIMEOUT_SECONDS,
)

MD_PATH = ROOT / 'src/authority/md/company_ship_pose.xml'
LUA_PATH = ROOT / 'src/authority/lua/company_ship_pose.lua'

SOURCE_DIGEST = 'e' * 64
EPOCH = 'a' * 32
GEN_EST = 'b' * 32
GEN_BBS = 'c' * 32
SECTOR = 'cluster_06_sector002_macro'
EST_INDEX = 1078
EST_CODE = 'EST-929'
EST_ACTOR = '0x20000000000436'
EST_CAPTAIN_SEED = '-97168325741795052'
BBS_INDEX = 1077
BBS_CODE = 'BBS-493'
BBS_ACTOR = '0x20000000000435'
BBS_CAPTAIN_SEED = '-97168325741795051'


def _make_sample(index, generation, target, *, sequence=1434, sector=SECTOR):
    return dict(
        epoch=EPOCH,
        generation=generation,
        index=index,
        sector_macro=sector,
        sequence=sequence,
        source_time=50.0,
        capture_time=50.1,
        real_velocity={'x': 0.0, 'y': 0.0, 'z': 0.0},
        x=target[0],
        y=target[1],
        z=target[2],
    )


class _BatchQueue:
    def __init__(self, *records):
        now = time.monotonic()
        for record in records:
            record.accepted_at = now
        self.queue = deque(records)
        self.current = {record.sample['index']: record for record in records}

    def take_application_batch(self, limit):
        return [self.queue.popleft() for _ in range(min(limit, len(self.queue)))]

    def freeze_application(self):
        return self.take_application_batch(len(self.queue))

    def is_application_current(self, record, *, after_inspect):
        return self.current.get(record.sample['index']) is record


class PoseVerifyTimeoutReviewTests(unittest.TestCase):
    """Offline reproductions of 4-second pose verification timeout paths."""

    def setUp(self):
        owner_patch = patch('authority_company_pose_trial.socket_owner', return_value=True)
        owner_patch.start()
        self.addCleanup(owner_patch.stop)
        self.channel, self.peer = self._open_channel()

    def _open_channel(self):
        channel = GamePoseChannel(EPOCH)
        entries = (
            CompanyShip(BBS_INDEX, f'[0x{BBS_INDEX:x}]', SECTOR, None, BBS_CODE, BBS_CAPTAIN_SEED),
            CompanyShip(EST_INDEX, f'[0x{EST_INDEX:x}]', SECTOR, None, EST_CODE, EST_CAPTAIN_SEED),
        )
        catalogue = CompanyShipCatalogue(EPOCH, entries)
        checkpoint = SimpleNamespace(sha256=SOURCE_DIGEST)
        with patch('authority_company_pose_trial.read_company_ship_catalogue', return_value=catalogue):
            channel.read_company_catalogue(checkpoint)
        self.addCleanup(channel.close)
        peer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(peer.close)
        peer.connect(('127.0.0.1', channel.port))
        peer.settimeout(2.0)
        peer.send(f'P|{channel.lease}|HELLO'.encode('ascii'))
        channel.bind({'pid': 1, 'start_ticks': 1, 'exe_dev': 1, 'exe_ino': 1}, lambda: None)
        return channel, peer

    def _trial(self, *samples):
        report = {}
        trial = CompanyPoseTrial(self.channel, report)
        records = [SimpleNamespace(sample=sample, sector_revision=0) for sample in samples]
        return trial, report, _BatchQueue(*records)

    def _recv_command(self, expected_action, *, expected_index=EST_INDEX, expected_captain=EST_CAPTAIN_SEED):
        row = self.peer.recv(1025).decode('ascii').split('|')
        self.assertEqual(len(row), 13)
        self.assertEqual(row[0], 'P')
        self.assertEqual(row[1], self.channel.lease)
        self.assertEqual(row[2], expected_action)
        self.assertEqual(row[4], EPOCH)
        self.assertEqual(row[5], str(expected_index))
        self.assertEqual(row[12], expected_captain)
        return row

    def _send_reply(self, cmd, *, status=None, md=(0.0, 0.0, 0.0), ui=None, actor=EST_ACTOR, code=EST_CODE):
        action = cmd[2]
        if status is None:
            status = {'inspect': 'INSPECTED', 'apply': 'DISPATCHED', 'verify': 'OBSERVED'}[action]
        if ui is None:
            ui = md
        if status not in ('INSPECTED', 'DISPATCHED', 'OBSERVED'):
            md = ui = (0.0, 0.0, 0.0)
            code = '-'
            if action not in ('apply', 'transfer') or status not in ('DOCKING_OR_STORED', 'PILOT_PRESENT'):
                actor = '0'
        elif action == 'apply':
            md = ui = (0.0, 0.0, 0.0)
            code = '-'
        fields = (
            'P', self.channel.lease, 'RESULT',
            cmd[3], cmd[4], cmd[5], cmd[6], action, status, actor, cmd[7],
            *(format(v, '.17g') for v in md),
            *(format(v, '.17g') for v in ui),
            code,
        )
        self.peer.send('|'.join(fields).encode('ascii'))

    def test_asymmetric_inspect_md_ui_split_dispatches_unprovable_apply_and_times_out(self):
        """Finding 1A: dist(target, md) > 1.0 with dist(target, ui) <= 1.0 makes _observed_move impossible."""
        target = (1000.0, 200.0, 50.0)
        inspect_md = (1001.05, 200.0, 50.0)   # 1.05 m from target -> triggers apply (> 1.0)
        inspect_ui = (1000.95, 200.0, 50.0)   # 0.95 m from target, 0.10 m from md -> stored as active['before']
        sample = _make_sample(EST_INDEX, GEN_EST, target)
        trial, report, service = self._trial(sample)

        with patch('authority_company_pose_trial.time.monotonic', return_value=100.0) as clock:
            trial.poll(service)
            inspect_cmd = self._recv_command('inspect')
            self._send_reply(inspect_cmd, md=inspect_md, ui=inspect_ui)
            trial.poll(service)

            # Even though dist(before=ui, target) == 0.95 <= 1.0, apply is dispatched.
            apply_cmd = self._recv_command('apply')
            self._send_reply(apply_cmd)
            trial.poll(service)

            # Verify reads back exact TARGET (0.000 m error!), yet _observed_move stays False forever.
            verify_1 = self._recv_command('verify')
            clock.return_value = 101.0
            self._send_reply(verify_1, md=target, ui=target)
            trial.poll(service)

            verify_2 = self._recv_command('verify')
            self.assertNotEqual(verify_2[3], verify_1[3])
            # Microsecond boundary: channel.poll() reads at 103.999 (< 104.0), then _advance() sees 104.0.
            self._send_reply(verify_2, md=target, ui=target)
            clock.side_effect = [103.999, 100.0 + VERIFY_TIMEOUT_SECONDS]
            with self.assertRaisesRegex(TimeoutError, 'verification window expired'):
                trial.poll(service)

        self.assertEqual(report['writes_verified'], 0)
        self.assertEqual(report['failed_readback']['md'], target)
        self.assertEqual(report['failed_readback']['ui'], target)
        self.assertEqual(report['failed_readback']['target'], target)
        # Diagnostic blind spot: failed_readback does not preserve active['before'].
        self.assertNotIn('before', report['failed_readback'])

    def test_small_in_place_turn_overlap_lens_cannot_recover_without_reapply(self):
        """Finding 1B + 3A: overlap-lens retries mask failed_readback behind poll():156 receipt expiry."""
        before = (1000.0, 200.0, 50.0)
        target = (1001.15, 200.0, 50.0)       # 1.15 m small turn displacement
        settled = (1000.95, 200.0, 50.0)      # 0.20 m from target (<= 1.0), 0.95 m from before (<= 1.0!)
        sample = _make_sample(EST_INDEX, GEN_EST, target)
        trial, report, service = self._trial(sample)

        with patch('authority_company_pose_trial.time.monotonic', return_value=200.0) as clock:
            trial.poll(service)
            self._send_reply(self._recv_command('inspect'), md=before, ui=before)
            trial.poll(service)
            self._send_reply(self._recv_command('apply'))
            trial.poll(service)

            first = self._recv_command('verify')
            clock.return_value = 202.0
            self._send_reply(first, md=settled, ui=settled)
            trial.poll(service)

            # Verify retries read-only without re-applying. Once wall clock reaches 204.0 before the
            # next poll(), channel.poll():155 fires 'verify receipt expired' before recvfrom(), so
            # report['failed_readback'] is NEVER populated despite two prior unobserved reads!
            second = self._recv_command('verify')
            self.assertEqual(second[2], 'verify')
            self._send_reply(second, md=settled, ui=settled)
            clock.return_value = 200.0 + VERIFY_TIMEOUT_SECONDS
            with self.assertRaisesRegex(TimeoutError, 'X4 company pose verify receipt expired'):
                trial.poll(service)

        self.assertEqual(report['writes_verified'], 0)
        self.assertNotIn('failed_readback', report)
        self.assertLessEqual(abs(settled[0] - target[0]), READBACK_METRES)

    def test_competing_order_between_apply_and_verify_fails_fast_with_pilot_present_not_timeout(self):
        """Finding 2A: explicit competing orders fail fast with PILOT_PRESENT, not a 4-second TimeoutError."""
        # Confirm XML contract: CheckRetainedCaptain rejects competing orders -> PILOT_PRESENT,
        # while ApplyPose warps XYZ only and leaves the retained captain's Wait order intact.
        root = ET.parse(MD_PATH).getroot()
        idle = root.find(".//library[@name='CheckRetainedCaptain']/actions/set_value[@name='$captainIdle']").get('exact')
        for clause in (
            'not $captain.isbusy',
            'not $ship.orders.count',
            'not $ship.tradeorders.count',
            'not @$ship.tradecomputer.exists',
            "@$ship.defaultorder.id == 'Wait'",
            "@$ship.order.id == 'Wait'",
            '$ship.order.state != orderstate.critical',
        ):
            self.assertIn(clause, idle)
        warp = root.find(".//library[@name='ApplyPose']/actions/do_if/warp")
        self.assertIsNotNone(warp)
        self.assertEqual([child.tag for child in warp], ['position'])
        self.assertFalse({'cancel_order', 'create_order'} & {node.tag for node in root.iter()})

        before = (1000.0, 200.0, 50.0)
        target = (1002.5, 200.0, 50.0)

        # Case 1: Competing order before apply -> cleanly skipped as unavailable_before_write.
        trial_pre, report_pre, service_pre = self._trial(_make_sample(EST_INDEX, GEN_EST, target))
        trial_pre.poll(service_pre)
        self._send_reply(self._recv_command('inspect'), md=before, ui=before)
        trial_pre.poll(service_pre)
        self._send_reply(self._recv_command('apply'), status='PILOT_PRESENT', actor=EST_ACTOR)
        trial_pre.poll(service_pre)
        self.assertEqual(report_pre['unavailable_before_write'], 1)
        self.assertEqual(report_pre['unavailable_reasons'], {'PILOT_PRESENT': 1})
        self.assertIsNone(trial_pre.active)

        # Case 2: Competing order starts between apply and verify -> immediate ValueError, NOT TimeoutError.
        trial_post, report_post, service_post = self._trial(_make_sample(EST_INDEX, GEN_EST, target))
        with patch('authority_company_pose_trial.time.monotonic', return_value=300.0) as clock:
            trial_post.poll(service_post)
            self._send_reply(self._recv_command('inspect'), md=before, ui=before)
            trial_post.poll(service_post)
            self._send_reply(self._recv_command('apply'))
            trial_post.poll(service_post)
            verify_cmd = self._recv_command('verify')
            clock.return_value = 300.2
            self._send_reply(verify_cmd, status='PILOT_PRESENT')
            with self.assertRaisesRegex(ValueError, f'X4 refused verify for ship {EST_INDEX}: PILOT_PRESENT'):
                trial_post.poll(service_post)
        self.assertNotIn('failed_readback', report_post)

        # Case 3: Same-sector FRAME_INVALID on verify also fails fast with TransferNotVisible.
        channel3, peer3 = self._open_channel()
        self.channel, self.peer = channel3, peer3
        trial_frame, _, service_frame = self._trial(_make_sample(EST_INDEX, GEN_EST, target))
        with patch('authority_company_pose_trial.time.monotonic', return_value=400.0):
            trial_frame.poll(service_frame)
            self._send_reply(self._recv_command('inspect'), md=before, ui=before)
            trial_frame.poll(service_frame)
            self._send_reply(self._recv_command('apply'))
            trial_frame.poll(service_frame)
            self._send_reply(self._recv_command('verify'), status='FRAME_INVALID')
            with self.assertRaises(TransferNotVisible):
                trial_frame.poll(service_frame)

    def test_wait_pullback_outside_target_tolerance_loops_verify_until_four_second_timeout(self):
        """Finding 2B: Wait hold-position or avoidance keeping ship > 1.0 m from target expires at 4 s."""
        before = (1000.0, 200.0, 50.0)
        target = (1001.5, 200.0, 50.0)
        pulled_back = (1000.25, 200.0, 50.0)  # 1.25 m from target (> 1.0) while Wait order passes CheckRetainedCaptain
        sample = _make_sample(EST_INDEX, GEN_EST, target)
        trial, report, service = self._trial(sample)

        with patch('authority_company_pose_trial.time.monotonic', return_value=500.0) as clock:
            trial.poll(service)
            self._send_reply(self._recv_command('inspect'), md=before, ui=before)
            trial.poll(service)
            self._send_reply(self._recv_command('apply'))
            trial.poll(service)
            # Zero backoff: immediate back-to-back verify retries across the 4 s window.
            for t in (500.5, 501.5, 502.5, 503.5):
                cmd = self._recv_command('verify')
                clock.return_value = t
                self._send_reply(cmd, md=pulled_back, ui=pulled_back)
                trial.poll(service)
            last = self._recv_command('verify')
            self._send_reply(last, md=pulled_back, ui=pulled_back)
            # When the final reply crosses verify_deadline between poll():155 and _advance():315,
            # failed_readback is populated with the > 1.0 m error.
            clock.side_effect = [503.999, 500.0 + VERIFY_TIMEOUT_SECONDS]
            with self.assertRaisesRegex(TimeoutError, 'verification window expired'):
                trial.poll(service)

        self.assertEqual(report['failed_readback']['ui'], pulled_back)
        self.assertGreater(abs(pulled_back[0] - target[0]), READBACK_METRES)

    def test_late_valid_observed_reply_at_deadline_still_aborts_without_failed_readback(self):
        """Finding 3B: a late valid OBSERVED reply at >= verify_deadline aborts and omits failed_readback."""
        before = (1000.0, 200.0, 50.0)
        target = (1005.0, 200.0, 50.0)
        sample = _make_sample(EST_INDEX, GEN_EST, target)
        trial, report, service = self._trial(sample)

        with patch('authority_company_pose_trial.time.monotonic', return_value=600.0) as clock:
            trial.poll(service)
            self._send_reply(self._recv_command('inspect'), md=before, ui=before)
            trial.poll(service)
            self._send_reply(self._recv_command('apply'))
            trial.poll(service)
            verify_cmd = self._recv_command('verify')
            # Channel reads the packet just before deadline (603.999), then _advance sees 604.000.
            self._send_reply(verify_cmd, md=target, ui=target)
            clock.side_effect = [603.999, 604.000]
            with self.assertRaisesRegex(TimeoutError, 'verification window expired'):
                trial.poll(service)

        self.assertEqual(report['writes_verified'], 0)
        self.assertNotIn('failed_readback', report)

    def test_buffered_observed_udp_packet_is_dropped_unread_at_deadline(self):
        """Finding 3A: GamePoseChannel.poll() checks deadline before recvfrom(), dropping buffered OBSERVED."""
        before = (1000.0, 200.0, 50.0)
        target = (1005.0, 200.0, 50.0)
        sample = _make_sample(EST_INDEX, GEN_EST, target)
        trial, report, service = self._trial(sample)

        with patch('authority_company_pose_trial.time.monotonic', return_value=700.0) as clock:
            trial.poll(service)
            self._send_reply(self._recv_command('inspect'), md=before, ui=before)
            trial.poll(service)
            self._send_reply(self._recv_command('apply'))
            trial.poll(service)
            verify_cmd = self._recv_command('verify')

            # X4 replies with a valid OBSERVED packet BEFORE the deadline, sitting ready in the UDP buffer.
            self._send_reply(verify_cmd, md=target, ui=target)
            ready, _, _ = select.select([self.channel.socket], [], [], 1.0)
            self.assertEqual(ready, [self.channel.socket])

            # Main loop resumes right at verify_deadline: poll() raises before draining recvfrom().
            clock.return_value = 700.0 + VERIFY_TIMEOUT_SECONDS
            with self.assertRaisesRegex(TimeoutError, 'X4 company pose verify receipt expired'):
                trial.poll(service)

        # Proof the valid OBSERVED packet was never even read from the socket.
        still_buffered, _, _ = select.select([self.channel.socket], [], [], 0.0)
        self.assertEqual(still_buffered, [self.channel.socket])
        self.assertNotIn('failed_readback', report)

    def test_lua_bridge_per_request_verify_deadline_diverges_from_python_shared_window(self):
        """Finding 3C: Lua resets VERIFY_TIMEOUT=4 per verify request and rejects readbacks crossing it."""
        from lupa.luajit21 import LuaRuntime

        lua = LuaRuntime(unpack_returned_tuples=True)
        module = lua.execute(LUA_PATH.read_text(encoding='ascii'))
        harness = lua.execute(r'''
            return function(M, lease, epoch, sector, actor, index, generation, captain_seed)
                local now = 100.0
                local inbox, outbox, logs, issued = {}, {}, {}, {}
                local callback = nil
                local readback_delay = 0.0
                local ship_x = 1000.0

                local net = {
                    send = function(_, msg) outbox[#outbox + 1] = msg end,
                    receive = function(_)
                        if #inbox == 0 then return nil end
                        return table.remove(inbox, 1)
                    end,
                    close = function(_) end,
                }
                local engine = {
                    ready = function() return true end,
                    paused = function() return false end,
                    clock = function() return now end,
                    log = function(msg) logs[#logs + 1] = msg end,
                    actor = function(args, id, read, frame)
                        if readback_delay > 0 then now = now + readback_delay end
                        if not read then return true end
                        return true, ship_x, 200.0, 50.0, 'EST-929'
                    end,
                    issue = function(args)
                        issued[#issued + 1] = args
                        return true
                    end,
                    register = function(cb)
                        callback = cb
                        return true
                    end,
                }
                local bridge = M.new({lease = lease, epoch = epoch, allow_apply = true}, engine, net)

                local function send_verify(req_id)
                    inbox[#inbox + 1] = table.concat({
                        'P', lease, 'verify', req_id, epoch, tostring(index), generation,
                        sector, actor, '1001.5', '200', '50', captain_seed
                    }, '|')
                end

                -- Part 1: First verify starts at t=100.0, completes at t=103.2 (pre-warp coords).
                send_verify(string.rep('1', 32))
                bridge:tick()
                assert(#issued == 1)
                now = 103.2
                callback(nil, table.concat({
                    string.rep('1', 32), epoch, tostring(index), generation,
                    'verify', 'OBSERVED', actor, sector, '1000', '200', '50'
                }, '|'))
                local first_reply = outbox[#outbox]

                -- Python retries verify at t=103.2 (only 0.8 s left on Python's 104.0 shared deadline).
                -- Lua gives this retry a fresh 4.0 s timer (until 107.2).
                send_verify(string.rep('2', 32))
                bridge:tick()
                assert(#issued == 2)
                now = 104.05  -- Past Python's shared deadline, still inside Lua's fresh 107.2 deadline.
                bridge:tick()
                local logs_at_python_expiry = #logs
                local outbox_at_python_expiry = #outbox

                -- Lua still accepts the late reply at 105.0 (1.0 s after Python already aborted!).
                now = 105.0
                ship_x = 1001.5
                callback(nil, table.concat({
                    string.rep('2', 32), epoch, tostring(index), generation,
                    'verify', 'OBSERVED', actor, sector, '1001.5', '200', '50'
                }, '|'))
                local late_reply = outbox[#outbox]

                -- Part 2: Single verify whose UI actor readback crosses Lua's 4.0 s deadline.
                now = 200.0
                send_verify(string.rep('3', 32))
                bridge:tick()
                assert(#issued == 3)
                now = 203.95
                readback_delay = 0.06  -- finishes at 204.01 >= 204.0
                callback(nil, table.concat({
                    string.rep('3', 32), epoch, tostring(index), generation,
                    'verify', 'OBSERVED', actor, sector, '1001.5', '200', '50'
                }, '|'))
                local timeout_reply = outbox[#outbox]
                local timeout_log = logs[#logs]

                return first_reply, logs_at_python_expiry, outbox_at_python_expiry, late_reply, timeout_reply, timeout_log
            end
        ''')
        first_reply, logs_at_expiry, outbox_at_expiry, late_reply, timeout_reply, timeout_log = harness(
            module, self.channel.lease, EPOCH, SECTOR, EST_ACTOR, EST_INDEX, GEN_EST, EST_CAPTAIN_SEED
        )
        self.assertIn('|OBSERVED|', first_reply)
        # At t=104.05 (past Python's shared 4 s window), Lua has NOT timed out or logged anything.
        self.assertEqual(logs_at_expiry, 0)
        self.assertGreaterEqual(outbox_at_expiry, 1)
        self.assertIn('|OBSERVED|', late_reply)
        # On readback crossing Lua's own 4 s window, Lua sends BRIDGE_MD_TIMEOUT + structured log.
        self.assertIn('|BRIDGE_MD_TIMEOUT|', timeout_reply)
        self.assertIn('AUTH_COMPANY_POSE_TIMEOUT reason=verify_readback_deadline action=verify', timeout_log)
        self.assertIn(f'index={EST_INDEX}', timeout_log)

    def test_before_pause_verify_timeout_propagates_before_engine_pause_preserving_prior_checkpoint(self):
        """Finding 3D: EST verify timeout during before_pause() aborts before pause/save even after BBS settles."""
        bbs_before = (500.0, 100.0, 0.0)
        bbs_target = (500.1, 100.0, 0.0)   # 0.1 m -> within_tolerance (no write needed)
        est_before = (1000.0, 200.0, 50.0)
        est_target = (1001.15, 200.0, 50.0)
        est_settled = (1000.95, 200.0, 50.0)

        bbs_sample = _make_sample(BBS_INDEX, GEN_BBS, bbs_target, sequence=587)
        est_sample = _make_sample(EST_INDEX, GEN_EST, est_target, sequence=1434)
        trial, report, service = self._trial(bbs_sample, est_sample)

        # Drive the responder on each select wait inside before_pause().
        now = [800.0]
        phase = [0]
        real_select = select.select

        def fake_monotonic():
            return now[0]

        def respond_once(rlist, wlist, xlist, timeout=None):
            if real_select([self.peer], [], [], 0.0)[0]:
                row = self.peer.recv(1025).decode('ascii').split('|')
                action, idx = row[2], int(row[5])
                if idx == BBS_INDEX:
                    self._send_reply(row, md=bbs_before, ui=bbs_before, actor=BBS_ACTOR, code=BBS_CODE)
                elif action == 'inspect':
                    self._send_reply(row, md=est_before, ui=est_before, actor=EST_ACTOR, code=EST_CODE)
                elif action == 'apply':
                    self._send_reply(row, actor=EST_ACTOR, code=EST_CODE)
                elif action == 'verify':
                    phase[0] += 1
                    now[0] = 802.0 if phase[0] == 1 else 800.0 + VERIFY_TIMEOUT_SECONDS
                    self._send_reply(row, md=est_settled, ui=est_settled, actor=EST_ACTOR, code=EST_CODE)
            return ([self.channel.socket], [], [])

        with (
            patch('authority_company_pose_trial.time.monotonic', side_effect=fake_monotonic),
            patch('authority_company_pose_trial.select.select', side_effect=respond_once),
        ):
            with self.assertRaisesRegex(TimeoutError, 'X4 company pose verify receipt expired'):
                trial.before_pause(service)

        self.assertFalse(trial.preparing_pause)
        self.assertEqual(report['within_tolerance'], 1)
        self.assertIn(str(BBS_INDEX), report['last_verified'])
        self.assertNotIn(str(EST_INDEX), report['last_verified'])
        self.assertEqual(report['paused'], {})
        self.assertNotIn('saved_checkpoint_id', report)
        # Even though EST returned unobserved readbacks during before_pause(), poll():155 masks
        # them behind 'verify receipt expired' and leaves failed_readback absent!
        self.assertNotIn('failed_readback', report)


if __name__ == '__main__':
    unittest.main()
