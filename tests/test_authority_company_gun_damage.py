"""Offline checks of the native Company damage transport and install boundary."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from authority.company_combat_frames import MAX_BATCH, MAX_COUNTER, PVP_BURST_MAX_EXTRAS
from authority.company_combat_service import CombatImpactRejected
from authority_company_gun_damage import NativeGunDamageProvider, NativeGunDamageUncertain


ROOT = Path(__file__).resolve().parents[1]
BINDING = ('a' * 32, 'b' * 32, 1073)
RECEIPT = 'applied|0x102|0x103|0|26|30|3600|4|3600|2366|3600|4.000000165|3600|2366|3600'
HEALTH_RECEIPT = b'observed|0x102|100.25|2366|3600|3600'
HEALTH = dict(shield=100.25, maxshield=2366, hull=3600, maxhull=3600)
GROUP_ROW_1 = b'row|1|1074|8.01344|' + RECEIPT.encode('ascii')
GROUP_ROW_2 = b'row|2|943|8.01344|applied|0x102|0x104|0|26|2366|3600|2340|3600|2366|3600|2340|3600|2366|3600'


class NativeDamageTests(unittest.TestCase):
    def setUp(self):
        self.current, self.helm, self.world = True, True, True
        self.now = 100
        self.provider = NativeGunDamageProvider(self.is_current, can_fire=self.can_fire,
                                                world_current=self.world_current, timeout=1,
                                                clock=lambda: self.now)
        self.addCleanup(self.provider.close)
        executable = Path('/proc/self/exe').stat()
        stat = Path('/proc/self/stat').read_text().rsplit(')', 1)[1].split()
        self.provider.bind(dict(pid=os.getpid(), start_ticks=int(stat[19]),
                                exe_dev=executable.st_dev, exe_ino=executable.st_ino), lambda: True)
        self.peer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(self.peer.close)
        self.peer.connect(self.provider._socket.getsockname())
        self.peer.settimeout(2)

    def is_current(self, binding):
        self.assertEqual(binding, BINDING)
        return self.current

    def can_fire(self, binding):
        self.assertEqual(binding, BINDING)
        return self.helm

    def world_current(self, epoch):
        self.assertEqual(epoch, BINDING[1])
        return self.world

    def hello(self):
        self.peer.send(f'GUN_HELLO|{self.provider._lease}'.encode('ascii'))

    def engine(self, receipt):
        fields = self.peer.recv(512).decode('ascii').split('|')
        self.assertEqual(fields[0], 'GUN_IMPACT')
        self.assertEqual(fields[1], self.provider._lease)
        self.assertEqual(fields[3:8], [*BINDING[:2], '1073', '1074', '26'])
        if receipt is not None:
            self.peer.send('|'.join(('GUN_RESULT', *fields[1:7], receipt)).encode('ascii'))
        return int(fields[2])

    def begin(self):
        return self.provider.begin_impact(BINDING, 1074, 26)

    def begin_health(self):
        return self.provider.begin_health_read(BINDING)

    def health_reply_prefix(self):
        fields = self.peer.recv(512).decode('ascii').split('|')
        self.assertEqual(fields[0], 'GUN_HEALTH')
        self.assertEqual(fields[1], self.provider._lease)
        self.assertEqual(fields[3:6], [*BINDING[:2], '1073'])
        self.assertEqual(float(fields[6]), self.now + 2)
        return ('|'.join(('GUN_HEALTH_RESULT', *fields[1:6])) + '|').encode('ascii')

    def assert_no_impact(self):
        self.peer.setblocking(False)
        try:
            with self.assertRaises(BlockingIOError):
                self.peer.recv(512)
        finally:
            self.peer.settimeout(2)

    def test_missing_hello_and_stale_source_do_not_send(self):
        with self.assertRaises(CombatImpactRejected):
            self.begin()
        self.hello()
        self.current = False
        with self.assertRaises(CombatImpactRejected):
            self.begin()
        self.current, self.helm = True, False
        with self.assertRaises(CombatImpactRejected):
            self.begin()
        self.assert_no_impact()

    def test_authoritative_readbacks_and_serial_refusal(self):
        self.assertIsNone(self.provider.pending_impact_reader())
        self.hello()
        refused = self.begin()
        serial, reader = self.provider.pending_impact_reader()
        self.assertIs(reader, self.provider._socket)
        self.assertIsNone(refused.poll())
        self.assertEqual(refused.confirmed_health_by_target, {})
        first = self.engine('refused')
        self.assertEqual(self.provider.pending_impact_reader(), (first, reader))
        self.assertEqual(first, serial)
        with self.assertRaises(CombatImpactRejected):
            refused.poll()
        self.assertIsNone(self.provider.pending_impact_reader())
        self.assertEqual(refused.confirmed_health_by_target, {})
        confirmed = self.begin()
        self.assertGreater(self.provider.pending_impact_reader()[0], first)
        self.assertIsNone(confirmed.native_send_window)
        self.assertGreater(self.engine(RECEIPT), first)
        self.assertEqual(confirmed.poll(), (4.000000165, 3600))
        self.assertIsNone(self.provider.pending_impact_reader())
        self.assertEqual(confirmed.poll(), (4.000000165, 3600))
        expected = {1074: dict(HEALTH, shield=4.000000165)}
        self.assertEqual(confirmed.confirmed_health_by_target, expected)
        confirmed.confirmed_health_by_target[1074]['shield'] = 0
        self.assertEqual(confirmed.confirmed_health_by_target, expected)
        self.assert_no_impact()

    def test_send_window_covers_every_datagram_without_extending_the_deadline(self):
        self.provider._capture_readback_time = True
        self.provider._ordered_hits = True
        self.hello()
        original_send = socket.socket.sendto
        sends = []

        def delayed_send(connection, packet, peer):
            sends.append(self.now)
            self.now += .03125
            return original_send(connection, packet, peer)

        with patch.object(socket.socket, 'sendto', delayed_send):
            group = self.provider.begin_impacts(BINDING, ((1074, 26),) * MAX_BATCH)
        self.assertGreater(len(sends), 1)
        self.assertEqual(group.native_send_window, (sends[0], self.now))
        self.assertEqual(group.deadline, 101)
        for _ in sends:
            self.assertTrue(self.peer.recv(768).startswith(b'GUN_GROUP|'))
        self.assert_no_impact()

    def test_interrupted_measured_group_never_reissues_the_first_packet(self):
        self.provider._capture_readback_time = True
        self.provider._ordered_hits = True
        self.hello()
        original_send = socket.socket.sendto
        sent = []

        def interrupt_after_first_packet(connection, packet, peer):
            if sent:
                raise OSError('injected interruption')
            sent.append(packet)
            return original_send(connection, packet, peer)

        with patch.object(socket.socket, 'sendto', interrupt_after_first_packet):
            with self.assertRaises(NativeGunDamageUncertain):
                self.provider.begin_impacts(BINDING, ((1074, 26),) * MAX_BATCH)
        with self.assertRaises(NativeGunDamageUncertain):
            self.begin()
        self.assertEqual(self.peer.recv(768), sent[0])
        self.assert_no_impact()

    def test_optional_impact_capture_times_are_bounded_by_dispatch_and_receipt(self):
        self.provider._capture_readback_time = True
        self.hello()
        for suffix, expected in (
                ('|100.125', {1074: 100.125}), ('', {}), ('|99.9', {}), ('|100.3', {}),
                ('|nan', {}), ('|inf', {}), ('|unavailable', {}), ('| 100.125', {})):
            with self.subTest(suffix=suffix):
                self.now = 100
                impact = self.begin()
                self.engine(RECEIPT + suffix)
                self.now = 100.25
                self.assertEqual(impact.poll(), (4.000000165, 3600))
                self.assertEqual(impact.confirmed_health_capture_times, expected)
                self.assertEqual(impact.confirmed_health_by_target, {1074: dict(HEALTH, shield=4.000000165)})
                impact.confirmed_health_capture_times.clear()
                self.assertEqual(impact.confirmed_health_capture_times, expected)
        self.assertFalse(self.provider._fenced)

    def test_revocation_after_dispatch_can_still_settle(self):
        self.hello()
        impact = self.begin()
        self.current, self.helm = False, False
        self.engine(RECEIPT)
        self.assertEqual(impact.poll(), (4.000000165, 3600))
        with self.assertRaises(CombatImpactRejected):
            self.begin()
        self.assert_no_impact()

    def test_lost_world_after_single_send_fences(self):
        self.hello()
        impact = self.begin()
        self.world = False
        self.engine(RECEIPT)
        with self.assertRaisesRegex(NativeGunDamageUncertain, 'lost its world'):
            impact.poll()
        self.assertEqual(impact.confirmed_health_by_target, {})
        with self.assertRaisesRegex(NativeGunDamageUncertain, 'fenced'):
            self.begin()
        self.assert_no_impact()

    def test_timeout_never_resends(self):
        self.hello()
        pending = self.begin()
        self.engine(None)
        self.assertIsNone(pending.poll())
        with self.assertRaises(CombatImpactRejected):
            self.begin()
        self.assert_no_impact()
        self.now += 1
        with self.assertRaisesRegex(NativeGunDamageUncertain, 'authoritative receipt'):
            pending.poll()
        with self.assertRaisesRegex(NativeGunDamageUncertain, 'fenced'):
            self.begin()
        self.assert_no_impact()

    def test_unrelated_peer_and_stale_serial_cannot_settle(self):
        self.hello()
        pending = self.begin()
        fields = self.peer.recv(512).decode('ascii').split('|')
        reply = '|'.join(('GUN_RESULT', *fields[1:7], RECEIPT)).encode('ascii')
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
            other.sendto(reply, self.provider._socket.getsockname())
        fields[2] = str(int(fields[2]) + 1)
        self.peer.send('|'.join(('GUN_RESULT', *fields[1:7], RECEIPT)).encode('ascii'))
        self.assertIsNone(pending.poll())
        self.peer.send(reply)
        self.assertEqual(pending.poll(), (4.000000165, 3600))

    def test_close_does_not_reissue_pending_work(self):
        self.hello()
        pending = self.begin()
        self.engine(None)
        self.provider.close()
        with self.assertRaisesRegex(NativeGunDamageUncertain, 'closed during impact'):
            pending.poll()
        self.assert_no_impact()

    def test_disagreeing_health_never_returns_hp(self):
        self.hello()
        pending = self.begin()
        self.engine(RECEIPT.replace('4.000000165', '18'))
        with self.assertRaisesRegex(NativeGunDamageUncertain, 'readbacks disagree'):
            pending.poll()
        self.assert_no_impact()

    def test_lethal_root_readbacks_must_independently_agree(self):
        self.hello()
        pending = self.begin()
        lethal = 'applied|0x102|0x103|1|26|4|22|0|0|2366|3600|0|0|2366|3600'
        self.engine(lethal)
        self.assertEqual(pending.poll(), (0, 0))
        self.assertEqual(pending.confirmed_health_by_target, {})

        # Post-wreck Lua readback (all four observed values 0 after MD verified killed=1, max_hull>0)
        # must also confirm without fencing the provider, while a follow-up hit on the wreck refuses cleanly.
        post_wreck = self.begin()
        self.engine('applied|0x102|0x103|1|26|0|10|0|0|5750|6400|0|0|0|0')
        self.assertEqual(post_wreck.poll(), (0, 0))
        self.assertEqual(post_wreck.confirmed_health_by_target, {})
        followup = self.begin()
        self.engine('refused')
        with self.assertRaises(CombatImpactRejected):
            followup.poll()
        self.assertFalse(self.provider._fenced)

        # Partial zero maxima on a kill must still fence as uncertain.
        bad_partial = self.begin()
        self.engine('applied|0x102|0x103|1|26|0|10|0|0|5750|6400|0|0|5750|0')
        with self.assertRaisesRegex(NativeGunDamageUncertain, 'readbacks disagree'):
            bad_partial.poll()
        self.assertTrue(self.provider._fenced)

    def test_health_uses_fresh_read_with_exact_registry_identity(self):
        self.hello()
        read = self.begin_health()
        prefix = self.health_reply_prefix()
        self.assertIsNone(read.poll())
        with self.assertRaisesRegex(ValueError, 'already pending'):
            self.begin_health()
        self.peer.send(prefix + HEALTH_RECEIPT)
        self.assertEqual(read.poll(), HEALTH)
        read.poll()['shield'] = 0
        self.assertEqual(read.poll(), HEALTH)
        current = self.begin_health()
        current_prefix = self.health_reply_prefix()
        self.assertNotEqual(current_prefix, prefix)
        self.peer.send(prefix + HEALTH_RECEIPT)
        self.assertIsNone(current.poll())
        self.peer.send(current_prefix + HEALTH_RECEIPT.replace(b'100.25', b'50.5'))
        self.assertEqual(current.poll(), dict(HEALTH, shield=50.5))

    def test_cancelling_health_read_releases_slot_and_discards_stale_reply(self):
        self.hello()
        old = self.begin_health()
        old_prefix = self.health_reply_prefix()
        old.cancel()
        old.cancel()
        with self.assertRaisesRegex(ValueError, 'cancelled'):
            old.poll()
        new = self.begin_health()
        new_prefix = self.health_reply_prefix()
        self.peer.send(old_prefix + HEALTH_RECEIPT)
        self.assertIsNone(new.poll())
        self.peer.send(new_prefix + HEALTH_RECEIPT)
        self.assertEqual(new.poll(), HEALTH)
        new.cancel()
        self.assertEqual(new.poll(), HEALTH)

    def test_impact_supersedes_read_and_read_cannot_steal_impact_receipt(self):
        self.hello()
        read = self.begin_health()
        prefix = self.health_reply_prefix()
        impact = self.begin()
        self.engine(RECEIPT)
        self.peer.send(prefix + HEALTH_RECEIPT)
        with self.assertRaisesRegex(ValueError, 'superseded'):
            read.poll()
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            self.begin_health()
        self.assertEqual(impact.poll(), (4.000000165, 3600))
        new_read = self.begin_health()
        new_prefix = self.health_reply_prefix()
        self.assertIsNone(new_read.poll())
        self.peer.send(new_prefix + HEALTH_RECEIPT)
        self.assertEqual(new_read.poll(), HEALTH)

    def test_invalid_expired_and_revoked_health_reads_do_not_fence_impacts(self):
        self.hello()
        for field, replacement in ((b'0x102', b'0x0'), (b'100.25', b'nan'), (b'100.25', b'2367'),
                                   (b'|3600|3600', b'|0|3600'), (b'|3600|3600', b'|3601|3600')):
            with self.subTest(field=field, replacement=replacement):
                read = self.begin_health()
                prefix = self.health_reply_prefix()
                self.peer.send(prefix + HEALTH_RECEIPT.replace(field, replacement))
                with self.assertRaises(ValueError):
                    read.poll()
        expired = self.begin_health()
        expired_prefix = self.health_reply_prefix()
        self.now += 2
        self.peer.send(expired_prefix + HEALTH_RECEIPT)
        with self.assertRaisesRegex(ValueError, 'expired'):
            expired.poll()
        revoked = self.begin_health()
        revoked_prefix = self.health_reply_prefix()
        self.helm = False
        self.peer.send(revoked_prefix + HEALTH_RECEIPT)
        with self.assertRaisesRegex(ValueError, 'lost its Company helm'):
            revoked.poll()
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            self.begin_health()
        self.helm = True
        impact = self.begin()
        self.engine(RECEIPT)
        self.assertEqual(impact.poll(), (4.000000165, 3600))

    def group_prefix(self, count, tag='GUN_GROUP'):
        rows = []
        identity = None
        while len(rows) < count:
            packet = self.peer.recv(768)
            self.assertLessEqual(len(packet), 512)
            command, lease, serial, generation, epoch, source, offset, total, deadline, *chunk = (
                packet.decode('ascii').split('|'))
            self.assertEqual((command, lease, generation, epoch, source),
                             (tag, self.provider._lease, *BINDING[:2], '1073'))
            self.assertEqual((int(offset), int(total), float(deadline)), (len(rows) + 1, count, self.now + 1))
            rows.extend(chunk)
            prefix = f'GUN_GROUP_RESULT|{lease}|{serial}|{generation}|{epoch}|{source}|'.encode('ascii')
            self.assertIn(identity, (None, prefix))
            identity = prefix
        self.assertEqual(len(rows), count)
        return identity, rows

    def send_group(self, *impacts):
        self.hello()
        self.provider._ordered_hits = True
        group = self.provider.begin_impacts(BINDING, impacts)
        prefix, rows = self.group_prefix(len(impacts))
        self.assertEqual(rows, [f'{target},{amount:.17g}' for target, amount in impacts])
        return group, prefix

    def test_shield_salvo_rejects_disabled_or_malformed_input_before_sending(self):
        hits = ((1074, 26),) * 2
        self.hello()
        self.provider._ordered_hits = True
        with self.assertRaises(CombatImpactRejected):
            self.provider.begin_shield_salvo(BINDING, hits)
        self.provider._paired_shield_salvos = True
        for invalid in (hits[:1], hits * 17, ((1074, 26), (943, 26)), ((1074, 26), (1074, 36))):
            with self.subTest(invalid=invalid), self.assertRaises(CombatImpactRejected):
                self.provider.begin_shield_salvo(BINDING, invalid)
        self.assert_no_impact()

    def open_shield_salvo(self):
        self.hello()
        self.provider._ordered_hits = self.provider._paired_shield_salvos = True
        attempt = self.provider.begin_shield_salvo(BINDING, ((1074, 26),) * 2)
        prefix, rows = self.group_prefix(2, 'GUN_SHIELD_SALVO')
        self.assertEqual(rows, ['1074,26'] * 2)
        return attempt, prefix

    def test_shield_salvo_preflight_refusal_leaves_adapter_usable(self):
        attempt, prefix = self.open_shield_salvo()
        self.peer.send(prefix + b'refused')
        with self.assertRaises(CombatImpactRejected):
            attempt.poll()
        self.assertFalse(self.provider._fenced)
        self.assert_no_impact()
        attempt, prefix = self.open_shield_salvo()
        self.peer.send(prefix + b'row|1|1074|5|applied|0x102|0x103|0|26|52|3600|26|3600|2366|3600|0|3600|2366|3600')
        self.peer.send(prefix + b'row|2|1074|5|applied|0x102|0x103|0|26|26|3600|0|3600|2366|3600|0|3600|2366|3600')
        self.peer.send(prefix + b'complete')
        self.assertEqual(attempt.poll(), ((26, 3600), (0, 3600)))
        self.assertEqual(attempt.confirmed_health_by_target, {1074: dict(HEALTH, shield=0)})

    def test_shield_salvo_partial_outcome_fences_without_retry(self):
        attempt, prefix = self.open_shield_salvo()
        self.peer.send(prefix + b'row|1|1074|5|applied|0x102|0x103|0|26|52|3600|26|3600|2366|3600|26|3600|2366|3600')
        self.assertIsNone(attempt.poll())
        self.peer.send(prefix + b'unknown')
        with self.assertRaises(NativeGunDamageUncertain):
            attempt.poll()
        with self.assertRaises(NativeGunDamageUncertain):
            self.provider.begin_shield_salvo(BINDING, ((1074, 26),) * 2)
        self.assert_no_impact()

    def test_shield_salvo_stock_hull_change_is_uncertain(self):
        attempt, prefix = self.open_shield_salvo()
        self.peer.send(prefix + b'row|1|1074|5|applied|0x102|0x103|0|26|52|3600|26|3599|2366|3600|26|3599|2366|3600')
        with self.assertRaisesRegex(NativeGunDamageUncertain, 'did not debit shield only'):
            attempt.poll()
        self.assertTrue(self.provider._fenced)

    def test_npc_shield_salvo_requires_opt_in_and_same_target_stock_amount(self):
        hits = ((943, 26),)
        self.hello()
        self.provider._ordered_hits = self.provider._paired_shield_salvos = True
        with self.assertRaises(CombatImpactRejected):
            self.provider.begin_npc_shield_salvo(BINDING, hits)
        self.provider._npc_shield_salvos = True
        self.provider._npc_shield_target = (943, 'MFQ-419')
        for invalid in ((), hits * (MAX_BATCH + 1), hits + ((1074, 26),), ((943, 25),), ((1074, 26),)):
            with self.subTest(invalid=invalid), self.assertRaises(CombatImpactRejected):
                self.provider.begin_npc_shield_salvo(BINDING, invalid)
        for begin, invalid in (
                (self.provider.begin_impacts, hits * (MAX_BATCH + 1)),
                (self.provider.begin_shield_salvo, hits * (MAX_BATCH + 1)),
                (self.provider.begin_npc_shield_tail, hits * (PVP_BURST_MAX_EXTRAS + 1)),
                (self.provider.begin_npc_shield_tail, ((1074, 26),) * 35)):
            with self.subTest(begin=begin, count=len(invalid)), self.assertRaises(CombatImpactRejected):
                begin(BINDING, invalid)
        self.assert_no_impact()
        for count, begin, command in (
                (1, self.provider.begin_npc_shield_salvo, 'GUN_NPC_SHIELD_SALVO'),
                *((count, self.provider.begin_npc_shield_tail, 'GUN_NPC_SHIELD_TAIL')
                  for count in (MAX_BATCH, 35, PVP_BURST_MAX_EXTRAS))):
            request = begin(BINDING, hits * count)
            prefix, rows = self.group_prefix(count, command)
            self.assertEqual(rows, ['943,26'] * count)
            final_shield = 5750 - count * 26
            for position in range(1, count + 1):
                shield = 5750 - position * 26
                row = (f'row|{position}|943|5|applied|0x102|0x103|0|26|{shield + 26}|6400|'
                       f'{shield}|6400|5750|6400|{final_shield}|6400|5750|6400')
                self.peer.send(prefix + row.encode('ascii'))
            self.peer.send(prefix + b'complete')
            self.assertEqual(request.poll(), tuple((5750 - 26 * n, 6400) for n in range(1, count + 1)))
            self.assertEqual(request.confirmed_health_by_target,
                             {943: dict(shield=final_shield, hull=6400, maxshield=5750, maxhull=6400)})

    def test_npc_single_shield_salvo_refusal_or_uncertainty(self):
        self.hello()
        self.provider._ordered_hits = self.provider._npc_shield_salvos = True
        self.provider._npc_shield_target = (943, 'MFQ-419')
        hits = ((943, 26),)
        request = self.provider.begin_npc_shield_salvo(BINDING, hits)
        prefix, _ = self.group_prefix(1, 'GUN_NPC_SHIELD_SALVO')
        self.peer.send(prefix + b'refused')
        with self.assertRaises(CombatImpactRejected):
            request.poll()
        self.assertFalse(self.provider._fenced)

        request = self.provider.begin_npc_shield_salvo(BINDING, hits)
        prefix, _ = self.group_prefix(1, 'GUN_NPC_SHIELD_SALVO')
        self.peer.send(prefix + b'row|1|943|5|applied|0x102|0x103|0|26|52|6400|26|6399|5750|6400|26|6399|5750|6400')
        with self.assertRaises(NativeGunDamageUncertain):
            request.poll()
        with self.assertRaises(NativeGunDamageUncertain):
            self.provider.begin_impact(BINDING, 943, 26)
        self.assert_no_impact()

    def test_bundled_group_rows_share_one_fence_and_wait_for_separate_terminal(self):
        request, prefix = self.send_group((1074, 26), (943, 26))
        packet = prefix + b'\n'.join((GROUP_ROW_1, GROUP_ROW_2))
        self.assertLessEqual(len(packet), 512)
        with (patch.object(self.provider, '_owns_peer', wraps=self.provider._owns_peer) as owns,
              patch.object(self.provider, '_world_current', wraps=self.provider._world_current) as world):
            self.peer.send(packet)
            self.assertIsNone(request.poll())
            self.assertEqual(request.confirmed_health_by_target, {})
            owns.assert_called_once()
            world.assert_not_called()
            self.peer.send(prefix + b'complete')
            self.assertEqual(request.poll(), ((4, 3600), (2340, 3600)))
            self.assertEqual(request.confirmed_health_by_target, {
                1074: dict(HEALTH, shield=4.000000165),
                943: dict(HEALTH, shield=2340),
            })
            self.assertEqual(owns.call_count, 2)
            world.assert_called_once_with(BINDING[1])
        self.assert_no_impact()

    def test_group_capture_times_use_each_rows_receipt_before_completion(self):
        self.provider._capture_readback_time = True
        request, prefix = self.send_group((1074, 26), (943, 26))
        self.now = 100.25
        self.peer.send(prefix + GROUP_ROW_1 + b'|100.4')
        self.assertIsNone(request.poll())
        self.now = 100.5
        self.peer.send(prefix + GROUP_ROW_2 + b'|100.45')
        self.assertIsNone(request.poll())
        self.assertEqual(request.confirmed_health_capture_times, {})
        self.peer.send(prefix + b'complete')
        self.assertEqual(request.poll(), ((4, 3600), (2340, 3600)))
        self.assertEqual(request.confirmed_health_capture_times, {943: 100.45})
        self.assertEqual(set(request.confirmed_health_by_target), {1074, 943})

    def test_bundled_group_rejects_malformed_and_duplicate_rows(self):
        cases = {
            'order': (GROUP_ROW_2, GROUP_ROW_1),
            'duplicate': (GROUP_ROW_1, GROUP_ROW_1, GROUP_ROW_2),
            'embedded_complete': (GROUP_ROW_1, GROUP_ROW_2, b'complete'),
            'embedded_refused': (GROUP_ROW_1, b'refused'),
            'embedded_unknown': (b'unknown', GROUP_ROW_1),
            'empty_row': (GROUP_ROW_1, b'', GROUP_ROW_2),
            'trailing_lf': (GROUP_ROW_1, GROUP_ROW_2, b''),
            'numeric_whitespace': (GROUP_ROW_1.replace(b'8.01344', b'\t8.01344'), GROUP_ROW_2),
            'oversized': (GROUP_ROW_1, GROUP_ROW_2, b'0' * 513),
        }
        for label, rows in cases.items():
            with self.subTest(label=label):
                self.setUp()
                request, prefix = self.send_group((1074, 26), (943, 26))
                self.peer.send(prefix + b'\n'.join(rows))
                self.peer.send(prefix + b'complete')
                with self.assertRaises(NativeGunDamageUncertain):
                    request.poll()
                self.assertIsNone(request.health)
                with self.assertRaises(NativeGunDamageUncertain):
                    self.begin()
                self.assert_no_impact()

    def test_bundled_group_still_requires_a_current_terminal(self):
        for terminal in ('expired', 'changed_world'):
            with self.subTest(terminal=terminal):
                self.setUp()
                request, prefix = self.send_group((1074, 26), (943, 26))
                self.peer.send(prefix + b'\n'.join((GROUP_ROW_1, GROUP_ROW_2)))
                self.assertIsNone(request.poll())
                if terminal == 'expired':
                    self.now += 1
                else:
                    self.world = False
                    self.peer.send(prefix + b'complete')
                with self.assertRaises(NativeGunDamageUncertain):
                    request.poll()
                self.assertIsNone(request.health)
                self.assertEqual(request.confirmed_health_by_target, {})

    def test_single_receipt_does_not_allow_whitespace_in_numbers(self):
        for whitespace in ('\n', '\r', ' '):
            with self.subTest(whitespace=whitespace):
                self.setUp()
                self.hello()
                request = self.begin()
                self.engine(RECEIPT.replace('|26|', f'|{whitespace}26|'))
                with self.assertRaises(NativeGunDamageUncertain):
                    request.poll()
                self.assertIsNone(request.health)

    def test_group_opt_in_and_maximum_packet_bound(self):
        self.hello()
        with self.assertRaises(CombatImpactRejected):
            self.provider.begin_impacts(BINDING, ((1074, 26),))
        self.assert_no_impact()
        self.provider._ordered_hits = True
        with self.assertRaises(CombatImpactRejected):
            self.provider.begin_impacts(BINDING, ((200000, 26),) * (MAX_BATCH + 1))
        self.assert_no_impact()
        request, prefix = self.send_group(*((200000, 1.234567890123456e-300),) * MAX_BATCH)
        self.peer.send(prefix + b'refused')
        with self.assertRaises(CombatImpactRejected):
            request.poll()
        self.assertFalse(self.provider._fenced)

    def test_group_confirms_interleaved_distinct_targets_and_repeated_target(self):
        request, prefix = self.send_group((1074, 26), (943, 26), (1074, 26))
        self.peer.send(prefix + b'row|1|1074|8.01344|applied|0x102|0x103|0|26|30|3600|4|3600|2366|3600|0|3578|2366|3600')
        self.assertIsNone(request.poll())
        with self.assertRaises(CombatImpactRejected):
            self.begin()
        self.peer.send(prefix + b'row|2|943|8.01344|applied|0x102|0x104|0|26|2366|3600|2340|3600|2366|3600|2340|3600|2366|3600')
        self.peer.send(prefix + b'row|3|1074|8.01344|applied|0x102|0x103|0|26|4|3600|0|3578|2366|3600|0|3578|2366|3600')
        self.peer.send(prefix + b'complete')
        self.assertEqual(request.poll(), ((4, 3600), (2340, 3600), (0, 3578)))
        self.assertEqual(request.confirmed_health_by_target, {
            1074: dict(HEALTH, shield=0, hull=3578),
            943: dict(HEALTH, shield=2340),
        })
        self.assert_no_impact()

    def queue_full_group_rows(self):
        request, prefix = self.send_group(*((1074, 26),) * MAX_BATCH)
        final_shield = 2366 - 26 * MAX_BATCH
        expected = []
        for position in range(1, MAX_BATCH + 1):
            before = 2366 - 26 * (position - 1)
            after = before - 26
            expected.append((after, 3600))
            row = (f'row|{position}|1074|8.01344|applied|0x102|0x103|0|26|'
                   f'{before}|3600|{after}|3600|2366|3600|{final_shield}|3600|2366|3600')
            self.peer.send(prefix + row.encode('ascii'))
        return request, prefix, tuple(expected)

    def test_full_group_and_terminal_settle_in_one_poll(self):
        request, prefix, expected = self.queue_full_group_rows()
        self.peer.send(prefix + b'complete')
        self.assertEqual(request.poll(), expected)
        self.assert_no_impact()

    def test_full_group_waits_for_terminal(self):
        request, prefix, expected = self.queue_full_group_rows()
        self.assertIsNone(request.poll())
        self.peer.send(prefix + b'complete')
        self.assertEqual(request.poll(), expected)
        self.assert_no_impact()

    def test_partial_group_never_reissues_or_accepts_a_prewrite_refusal(self):
        request, prefix = self.send_group((1074, 26), (943, 26))
        self.peer.send(prefix + b'row|1|1074|8.01344|' + RECEIPT.encode('ascii'))
        self.assertIsNone(request.poll())
        self.peer.send(prefix + b'refused')
        with self.assertRaises(NativeGunDamageUncertain):
            request.poll()
        with self.assertRaises(NativeGunDamageUncertain):
            self.begin()
        self.assert_no_impact()

    def test_group_completion_requires_every_row(self):
        request, prefix = self.send_group((1074, 26), (943, 26))
        self.peer.send(prefix + b'row|1|1074|8.01344|' + RECEIPT.encode('ascii'))
        self.peer.send(prefix + b'complete')
        with self.assertRaises(NativeGunDamageUncertain):
            request.poll()
        self.assertTrue(self.provider._fenced)
        self.assert_no_impact()

    def test_group_missing_terminal_receipt_fences_and_never_retransmits(self):
        request, prefix = self.send_group((1074, 26),)
        self.peer.send(prefix + b'row|1|1074|8.01344|' + RECEIPT.encode('ascii'))
        self.assertIsNone(request.poll())
        self.now += 1
        with self.assertRaises(NativeGunDamageUncertain):
            request.poll()
        with self.assertRaises(NativeGunDamageUncertain):
            self.provider.begin_impacts(BINDING, ((1074, 26),))
        self.assert_no_impact()

    def _begin_reciprocal_trial(self):
        peer = ('c' * 32, BINDING[1], 1074)
        reports = ((BINDING, peer[2], 26, 10), (peer, BINDING[2], 26, 11))
        with self.assertRaises(CombatImpactRejected):
            self.provider.begin_opposite_directs(reports)
        self.provider._trial_opposite_directs = True
        self.provider._is_current = lambda binding: binding == BINDING
        self.provider._can_fire = lambda binding: binding in (BINDING, peer)
        with self.assertRaises(CombatImpactRejected):
            self.provider.begin_opposite_directs(reports)
        self.provider._is_current = lambda binding: binding in (BINDING, peer)
        with self.assertRaises(CombatImpactRejected):
            self.provider.begin_opposite_directs(tuple(reversed(reports)))
        self.hello()
        attempt = self.provider.begin_opposite_directs(reports)
        fields = self.peer.recv(512).decode('ascii').split('|')
        self.assertEqual(fields, ['GUN_OPPOSITE_DIRECTS', self.provider._lease, '1',
                                  *BINDING[:2], '1073', peer[0], '1074', '101'])
        return attempt, reports, ('|'.join(('GUN_GROUP_RESULT', *fields[1:6])) + '|').encode('ascii')

    def test_reciprocal_reports_require_positive_bounded_consecutive_orders(self):
        peer = ('c' * 32, BINDING[1], 1074)
        self.provider._trial_opposite_directs = True
        self.provider._is_current = lambda binding: self.fail('invalid orders reached the assignment guard')
        for first, second in ((0, 1), (-1, 0), (1, 1), (2, 1), (1, 3), (MAX_COUNTER, MAX_COUNTER + 1),
                              (True, 2), (1, 2.0)):
            with self.subTest(first=first, second=second), self.assertRaises(CombatImpactRejected):
                self.provider.begin_opposite_directs(((BINDING, peer[2], 26, first),
                                                      (peer, BINDING[2], 26, second)))

    def _begin_opposite_bursts(self):
        peer = ('c' * 32, BINDING[1], 1074)
        reports = tuple((BINDING if i < 2 else peer, 1074 if i < 2 else 1073, 26, 10 + i)
                        for i in range(5))
        self.provider._is_current = self.provider._can_fire = lambda binding: binding in (BINDING, peer)
        self.provider._trial_opposite_directs = self.provider._paired_shield_salvos = True
        with self.assertRaises(CombatImpactRejected):
            self.provider.begin_opposite_bursts(reports)
        self.provider._trial_opposite_bursts = True
        self.hello()
        for invalid in (reports[:2], reports[1:3] + reports[:1] + reports[3:], reports[:1] + reports[2:],
                        tuple((BINDING, 1074, 26, i + 1) for i in range(33)) + ((peer, 1073, 26, 34),)):
            with self.assertRaises(CombatImpactRejected):
                self.provider.begin_opposite_bursts(invalid)
        attempt = self.provider.begin_opposite_bursts(reports)
        fields = self.peer.recv(512).decode('ascii').split('|')
        self.assertEqual(fields, ['GUN_OPPOSITE_BURSTS', self.provider._lease, '1',
                                  *BINDING[:2], '1073', peer[0], '1074', '101', '2', '3'])
        return attempt, ('|'.join(('GUN_GROUP_RESULT', *fields[1:6])) + '|').encode('ascii')

    def test_opposing_groups_change_direction_once_and_confirm_each_final_value(self):
        attempt, prefix = self._begin_opposite_bursts()
        for position, before in enumerate((100, 74, 100, 74, 48), 1):
            source, victim, index, final = (('0x102', '0x103', 1074, 48) if position <= 2
                                            else ('0x103', '0x102', 1073, 22))
            row = (f'row|{position}|{index}|8.01|applied|{source}|{victim}|0|26|{before}|3600|'
                   f'{before - 26}|3600|2366|3600|{final}|3600|2366|3600')
            self.peer.send(prefix + row.encode('ascii'))
        self.assertIsNone(attempt.poll())
        self.peer.send(prefix + b'complete')
        self.assertEqual(attempt.poll(), tuple((shield, 3600) for shield in (74, 48, 74, 48, 22)))
        self.assertEqual({i: state['shield'] for i, state in attempt.confirmed_health_by_target.items()},
                         {1073: 22, 1074: 48})

    def test_opposing_groups_reject_an_early_attacker_change(self):
        attempt, prefix = self._begin_opposite_bursts()
        self.peer.send(prefix + b'row|1|1074|8.01|applied|0x102|0x103|0|26|100|3600|74|3600|2366|3600|48|3600|2366|3600')
        self.peer.send(prefix + b'row|2|1074|8.01|applied|0x104|0x103|0|26|74|3600|48|3600|2366|3600|48|3600|2366|3600')
        with self.assertRaises(NativeGunDamageUncertain):
            attempt.poll()
        self.assert_no_impact()

    def test_reciprocal_reports_settle_in_order_with_two_independent_targets(self):
        attempt, _, prefix = self._begin_reciprocal_trial()
        self.peer.send(prefix + GROUP_ROW_1)
        self.peer.send(prefix + b'row|2|1073|8.01344|applied|0x103|0x102|0|26|50|4000|24|4000|2366|4000|24|4000|2366|4000')
        self.assertIsNone(attempt.poll())
        self.peer.send(prefix + b'complete')
        self.assertEqual(attempt.poll(), ((4, 3600), (24, 4000)))
        self.assertEqual(attempt.confirmed_health_by_target,
                         {1074: dict(shield=4.000000165, hull=3600, maxshield=2366, maxhull=3600),
                          1073: dict(shield=24, hull=4000, maxshield=2366, maxhull=4000)})

    def test_reciprocal_wrong_reverse_attacker_fences_even_after_terminal(self):
        attempt, reports, prefix = self._begin_reciprocal_trial()
        self.peer.send(prefix + GROUP_ROW_1)
        self.peer.send(prefix + b'row|2|1073|8.01344|applied|0x104|0x102|0|26|50|4000|24|4000|2366|4000|24|4000|2366|4000')
        self.peer.send(prefix + b'complete')
        with self.assertRaises(NativeGunDamageUncertain):
            attempt.poll()
        self.assertEqual(attempt.confirmed_health_by_target, {})
        with self.assertRaises(NativeGunDamageUncertain):
            self.provider.begin_opposite_directs(reports)

    def test_group_expressions_do_not_silence_a_mission_director_existence_check(self):
        # X4 parses all branches at load, even for a disabled NPC trial.
        cue = (ROOT / 'tools/dev/authority_company_gun_damage.xml').read_text()
        self.assertNotRegex(cue, r'@\$[\w.$]+\?')

    def test_shared_npc_salvos_require_the_pinned_trial_and_reach_both_native_scripts(self):
        for enabled, target in ((True, None), (True, (944, 'MFQ-419')), (True, (943, 'MFQ-420')),
                                (1, (943, 'MFQ-419'))):
            with self.subTest(enabled=enabled, target=target), self.assertRaisesRegex(ValueError, 'shared NPC'):
                self.provider.install('.', ordered_hits=True, npc_shield_salvos=target is not None,
                                      npc_shield_target=target, shared_npc_salvos=enabled)
        for timed in (False, True):
            with self.subTest(timed=timed), tempfile.TemporaryDirectory() as temporary:
                lab = Path(temporary) / 'extensions/x4_lan_lab'
                (lab / 'ui').mkdir(parents=True)
                (lab / 'md').mkdir()
                (lab / 'ui.xml').write_text('<ui>\n    <file name="ui/authority_world_bridge_probe.lua" />\n</ui>\n')
                bridge = lab / 'ui/authority_world_bridge_probe.lua'
                owner = (ROOT / 'tools/dev/authority_world_bridge_probe.lua').read_text()
                bridge.write_text('local registry_checkpoint\n' + owner)
                provider = NativeGunDamageProvider(self.is_current, capture_readback_time=timed)
                self.addCleanup(provider.close)
                provider.install(temporary, ordered_hits=True, npc_shield_salvos=True,
                                 npc_shield_target=(943, 'MFQ-419'), shared_npc_salvos=True)
                timing = 'company_gun_bridge_timing' if timed else 'nil'
                self.assertIn(f'engine.game_time, true, {str(timed).lower()}, false, true, false, {timing}, false, true)',
                              bridge.read_text())
                xml = (lab / 'md/authority_company_gun_damage.xml').read_text()
                self.assertNotIn('__PROVIDER_', xml)
                self.assertIn('or (true and $args.$partner_source?', xml)
                self.assertIn("$index == 943 and @$target.idcode == 'MFQ-419'", xml)

    def test_opt_in_overlay_contains_one_stock_write_and_archives_cue(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary)
            case = out / 'case'
            lab = case / 'extensions/x4_lan_lab'
            ui, md = lab / 'ui', lab / 'md'
            ui.mkdir(parents=True)
            md.mkdir()
            manifest = lab / 'ui.xml'
            manifest.write_text('<ui>\n    <file name="ui/authority_world_bridge_probe.lua" />\n</ui>\n')
            bridge = ui / 'authority_world_bridge_probe.lua'
            bridge.write_text('local registry_checkpoint\n local ok,reason=bridge:update();assert(ok,reason)\n')
            self.assertNotIn('company_gun_damage', bridge.read_text())
            with self.assertRaises(ValueError):
                self.provider.install(case, paired_shield_salvos=True)
            for enabled in ({}, {'trial_opposite_directs': True}, {'paired_shield_salvos': True}):
                with self.assertRaises(ValueError):
                    self.provider.install(case, ordered_hits=True, trial_opposite_bursts=True, **enabled)
            with self.assertRaises(ValueError):
                self.provider.install(case, npc_shield_salvos=True)
            for identity in (None, (943, 'invalid'), (True, 'MFQ-419')):
                with self.subTest(identity=identity), self.assertRaises(ValueError):
                    self.provider.install(case, ordered_hits=True, npc_shield_salvos=True, npc_shield_target=identity)
            paths = self.provider.install(case)
            self.assertIn('if registry_checkpoint:ready()', bridge.read_text())
            self.assertIn('C.IsGamePaused, X4LAN_COMBAT_OBSERVER.read_lua_health', bridge.read_text())
            cue = md / 'authority_company_gun_damage.xml'
            self.assertIn(cue, paths)
            native = ElementTree.parse(cue)
            commands = native.findall('.//apply_attackstrength')
            self.assertEqual(len(commands), 1)
            self.assertEqual(commands[0].get('hullshield'), 'if $npc_shield_salvo then 0 else $amount')
            self.assertEqual(commands[0].get('shieldonly'), 'if $npc_shield_salvo then $amount else 0')
            self.assertIsNotNone(native.find("./cues/cue[@name='Impact']//include_actions[@ref='ApplyStock']"))
            self.assertIsNotNone(native.find("./cues/library[@name='ApplyGroup']//include_actions[@ref='ApplyStock']"))
            result_cue = native.find("./cues/library[@name='ReportGroup']")
            for name, mode, npc_mode, result_branch in (
                    ('Group', 'false', 'false', 'do_else'),
                    ('ShieldSalvo', 'true', 'false', 'do_if'),
                    ('NpcShieldSalvo', 'true', 'true', 'do_elseif'),
                    ('NpcShieldTail', 'true', 'true', 'do_elseif')):
                entry_cue = native.find(f"./cues/cue[@name='{name}']")
                event = entry_cue.find('./conditions/event_ui_triggered')
                self.assertEqual(event.get('control'), f"'{name}'")
                fixed_mode = entry_cue.find("./actions/set_value[@name='$shield_salvo']")
                self.assertEqual(fixed_mode.get('exact'), mode)
                self.assertEqual(entry_cue.find("./actions/set_value[@name='$npc_shield_salvo']").get('exact'),
                                 npc_mode)
                result_events = result_cue.findall(f'./actions/{result_branch}/raise_lua_event')
                self.assertIn(f"'X4AuthorityCompanyGunDamage.{name}Result'",
                              [event.get('name') for event in result_events])
                self.assertIsNotNone(entry_cue.find("./actions/include_actions[@ref='ApplyGroup']"))
            self.assertIn('engine.game_time, false)', bridge.read_text())
            self.assertFalse(native.findall('.//set_object_shield'))
            self.assertFalse(native.findall('.//set_object_hull'))
            self.assertNotIn('__PROVIDER_LEASE__', cue.read_text())
            health = native.find("./cues/cue[@name='Health']")
            self.assertIsNotNone(health)
            self.assertFalse(health.findall('.//apply_attackstrength'))
            self.assertNotIn('__PROVIDER_HEALTH_LEASE__', cue.read_text())
            self.assertNotIn('__PROVIDER_GROUP_LEASE__', cue.read_text())
            self.assertNotIn('__PROVIDER_SHIELD_SALVOS__', cue.read_text())
            self.assertNotIn('__PROVIDER_NPC_SHIELD_SALVOS__', cue.read_text())
            self.assertNotIn('__PROVIDER_SHARED_NPC_SALVOS__', cue.read_text())
            self.assertNotIn('__PROVIDER_NPC_SHIELD_INDEX__', cue.read_text())
            self.assertNotIn('__PROVIDER_NPC_SHIELD_CODE__', cue.read_text())
            self.assertIn('(false and $args.$count ge 2)', cue.read_text())
            self.assertIn('($npc_shield_salvo and false)', cue.read_text())
            self.assertIn("@$args.$lease == '-'", cue.read_text())
            result = self.provider.archive_cues(case, out)
            self.assertFalse(cue.exists())
            self.assertTrue(result.is_file())
            bridge.write_text('local registry_checkpoint\n local ok,reason=bridge:update();assert(ok,reason)\n')
            manifest.write_text('<ui>\n    <file name="ui/authority_world_bridge_probe.lua" />\n</ui>\n')
            for driver in (ui / 'authority_company_gun_damage.lua', ui / 'combat_observer.lua'):
                driver.unlink()
            provider = NativeGunDamageProvider(self.is_current)
            self.addCleanup(provider.close)
            provider.install(case, ordered_hits=True, paired_shield_salvos=True, npc_shield_salvos=True,
                             npc_shield_target=(943, 'MFQ-419'))
            self.assertIn('(true and $args.$count ge 2)', cue.read_text())
            self.assertIn('($npc_shield_salvo and true)', cue.read_text())
            self.assertIn('or (false and $args.$partner_source?', cue.read_text())
            self.assertIn("$index == 943 and @$target.idcode == 'MFQ-419'", cue.read_text())
            self.assertIn('@$target.lastattacker == $source', cue.read_text())
            self.assertIn(f'$args.$count le (if $npc_shield_tail then {PVP_BURST_MAX_EXTRAS} else {MAX_BATCH})',
                          cue.read_text())
            self.assertIn('engine.game_time, true, false, true, true)', bridge.read_text())


class NativeDamageLuaTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('luajit'), 'LuaJIT required')
    def test_generated_owner_callback_keeps_setup_and_errors_with_optional_timing(self):
        for mode in ('ordinary', 'timed'):
            with self.subTest(mode=mode):
                self._run_owner_callback(mode)

    @unittest.skipUnless(shutil.which('luajit'), 'LuaJIT required')
    def test_older_owner_callback_keeps_native_readback_timing(self):
        self._run_owner_callback('older')

    def _run_owner_callback(self, mode):
        luajit = shutil.which('luajit')
        scripts = ROOT / 'tools/dev'
        source = (scripts / 'authority_world_bridge_probe.lua').read_text()
        source = 'local registry_checkpoint = X4LAN_TEST_REGISTRY\n' + source.replace(
            " if stopped then return end\n local ok,err=pcall(frame)",
            " if stopped then return end\n X4LAN_AUTHORITY_RECOVERY_UPDATE()\n local ok,err=pcall(frame)")
        if mode == 'older':
            source = source.replace("SetScript('onUpdate',function()", "SetScript('onUpdate', function()")
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary)
            lab = case / 'extensions/x4_lan_lab'
            ui, md = lab / 'ui', lab / 'md'
            ui.mkdir(parents=True)
            md.mkdir()
            bridge = ui / 'authority_world_bridge_probe.lua'
            bridge.write_text(source)
            (lab / 'ui.xml').write_text('<ui>\n    <file name="ui/authority_world_bridge_probe.lua" />\n</ui>\n')
            provider = object.__new__(NativeGunDamageProvider)
            provider._staged_md = None
            provider._lease = '1' * 32
            provider._socket = type('UnusedSocket', (), {'getsockname': lambda self: ('127.0.0.1', 42)})()
            provider._capture_readback_time = mode != 'ordinary'
            provider.install(case)
            generated = bridge.read_text()
            self.assertEqual(generated.count("SetScript('onUpdate'"), 1)
            self.assertEqual('company_gun_bridge_timing' in generated, mode == 'timed')
            if mode == 'older':
                self.assertIn("SetScript('onUpdate', function()", generated)
                self.assertIn('engine.game_time, false, true)', generated)
            subprocess.run([luajit, str(ROOT / 'tests/authority_company_gun_owner_timing.lua'),
                            str(bridge), str(scripts / 'authority_company_gun_damage.lua'),
                            mode], check=True, timeout=5)

    def test_paused_start_and_one_dispatch_through_independent_readback(self):
        luajit = shutil.which('luajit')
        self.assertIsNotNone(luajit)
        subprocess.run([luajit, str(ROOT / 'tests/authority_company_gun_damage.lua'),
                        str(ROOT / 'tools/dev/authority_company_gun_damage.lua')], check=True, timeout=5)
