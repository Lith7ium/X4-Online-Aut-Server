"""Loopback regressions for the optional provider input wake with synthetic engine controls."""
import json
from pathlib import Path
import select
import socket
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import authority.experimental_tcp_control as control_module
from authority.checkpoints import CheckpointStore
from authority.company_motion_frames import encode_frame
from authority.company_motion_service import CompanyMotionService
from authority.company_ships import CompanyShip, CompanyShipCatalogue
from authority.experimental_local_host import ExperimentalLocalHost
from authority.experimental_tcp_control import ExperimentalTCPControl, offer_request
from authority.save_transfer import SaveOffers
from authority.trusted_load_messages import decode_bound_offer, encode_load_claim
from authority.trusted_marker_load_session import TrustedMarkerLoadSession
from authority.world import WorldCoordinator
import authority_recovered_loopback_server as provider
from lockstep.launcher.joinfiles import FileService
from test_authority_trusted_marker_load_session import FakeEngine, claim_for

EPOCH, REGISTRY, SECTOR = 'a' * 32, 'b' * 32, 'sector_a'


class ProviderMotionWakeTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store_path = directory / 'store'
        self.store_path.mkdir()
        self.engine = FakeEngine(directory)
        self.engine.resume = Mock()
        participants = Mock()
        participants.pause.return_value = participants.resume.return_value = True
        files = FileService('c' * 32, slots=(1,)).start()
        self.addCleanup(files.close)
        store = CheckpointStore(self.store_path)
        self.world = WorldCoordinator(EPOCH, self.engine, store, SaveOffers(files, store),
                                      participants=participants)
        catalogue = CompanyShipCatalogue(REGISTRY, tuple(
            CompanyShip(index, f'[0x{index:x}]', SECTOR, 'Fighter', f'FTR-{index}')
            for index in range(1, 5)))
        session = TrustedMarkerLoadSession(self.world, enabled=True, require_company_ship=True,
                                           company_ship_reader=lambda _: catalogue)
        self.motion = CompanyMotionService()
        self.addCleanup(self.motion.close)
        self.control = ExperimentalTCPControl(session, enabled=True, motion_service=self.motion)
        self.addCleanup(self.control.close)
        self.host = ExperimentalLocalHost(self.world, self.control, files, enabled=True)
        self.listener = self.enterContext(socket.socket())
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen()

    def join(self, count):
        control_clients = []
        for _ in range(count):
            client = self.enterContext(socket.create_connection(self.listener.getsockname(), timeout=1))
            self.host.adopt(self.listener.accept()[0], defer_attach=True)
            control_clients.append((client, self.enterContext(client.makefile('rb'))))

        def exchange(client, stream, frame):
            client.sendall(frame if frame.endswith(b'\n') else frame + b'\n')
            for _ in range(30):
                self.host.tick(.005)
                if select.select([client], [], [], 0)[0]:
                    return json.loads(stream.readline())
            self.fail('expected a real control response')

        offers = []
        for client, stream in control_clients:
            for _ in range(10):
                answer = exchange(client, stream, offer_request())
                if answer['kind'] == 'marked_offer':
                    offers.append(decode_bound_offer(json.dumps(answer).encode()).offer)
                    break
            else:
                self.fail('missing confirmed offer')

        grants = []
        for index, ((client, stream), offer) in enumerate(zip(control_clients, offers, strict=True), 1):
            choice = dict(version=1, kind='choose_company_ship', attempt_id=offer.attempt_id, ship_index=index)
            self.assertEqual(exchange(client, stream, encode_frame(choice))['kind'], 'company_ship_chosen')
            accepted = exchange(client, stream, encode_load_claim(claim_for(offer), ship_motion=True))
            self.assertEqual(accepted['kind'], 'accepted')
            grants.append(accepted['ship_motion'])
        self.assertEqual(self.world.session.state, 'running')
        self.motion.set_running(True)
        movers = []
        for grant in grants:
            client = self.enterContext(socket.create_connection(('127.0.0.1', self.motion.port), timeout=1))
            client.sendall(encode_frame(dict(kind='bind_motion', ticket=grant['ticket'])))
            self.motion.poll()
            with client.makefile('rb') as stream:
                self.assertEqual(json.loads(stream.readline())['kind'], 'motion_bound')
            movers.append(client)
        return [client for client, _ in control_clients], movers, grants

    def send_sample(self, client, grant, sequence=1):
        sample = dict(version=3, epoch=REGISTRY, sector_macro=SECTOR, sequence=sequence,
                      source_time=sequence, capture_time=sequence, x=sequence, y=0, z=0, real_velocity=None,
                      index=grant['index'], generation=grant['generation'])
        client.sendall(encode_frame(dict(kind='motion_sample', window=self.motion.window, sample=sample)))

    def test_motion_only_wake_drains_input_before_the_normal_combat_pump(self):
        controls, movers, grants = self.join(2)
        movers[1].sendall(encode_frame(dict(kind='motion_view', window=self.motion.window,
                                            view_id=1, sector_macro=SECTOR, indices=[1])))
        self.motion.poll()
        calls, waits = [], []
        now = 5.0
        combat = Mock(native_pending=False, poll=lambda: calls.append('combat'))

        def observe(readers, writers, exceptional, timeout):
            nonlocal now
            waits.append(timeout)
            if not calls:
                now += .01
                self.send_sample(movers[0], grants[0])
            elif calls == ['select']:
                self.assertEqual(self.motion.accepted_samples, 1)
                with movers[1].makefile('rb') as stream:
                    row = json.loads(stream.readline())
                self.assertEqual((row['kind'], row['sample']['index'], row['sample']['sequence']),
                                 ('motion_snapshot', 1, 1))
                self.assertFalse(combat.settle_pending.called)
                self.assertGreater(timeout, 0)
                self.assertLess(timeout, waits[0] - .005)
            calls.append('select')
            return select.select(readers, writers, exceptional, timeout)

        with (patch.object(control_module, 'select', SimpleNamespace(select=observe)),
              patch.object(provider, 'time', SimpleNamespace(monotonic=lambda: now))):
            result = provider.serve(self.listener, self.host, deadline=None, check=lambda: None,
                should_stop=lambda: calls.count('combat') != 0, tick_interval=.1,
                motion_service=self.motion, combat_service=combat, trial_provider_motion_wake=True)
        self.assertEqual(calls, ['select', 'select', 'combat'])
        self.assertEqual(result['provider_motion_wake_early_polls'], 1)
        self.assertEqual(result['provider_motion_wake_eligible_passes'], 1)
        self.assertEqual(result['provider_motion_wake_eligible_pose_pending_passes'], 0)
        self.assertEqual(len(self.control._peers), len(controls))

    def test_control_disconnect_revokes_ready_movement_before_it_is_read(self):
        controls, movers, grants = self.join(2)
        earlier = len(self.control._peers)
        def observe(readers, writers, exceptional, timeout):
            controls[0].shutdown(socket.SHUT_WR)
            self.send_sample(movers[0], grants[0])
            return select.select(readers, writers, exceptional, timeout)

        with patch.object(control_module, 'select', SimpleNamespace(select=observe)):
            result = provider.serve(self.listener, self.host, deadline=None, check=lambda: None,
                should_stop=lambda: len(self.control._peers) < earlier, motion_service=self.motion,
                trial_provider_motion_wake=True)
        self.assertEqual(result['provider_motion_wake_early_polls'], 0)
        self.assertEqual(self.motion.accepted_samples, 0)
        try:
            self.assertEqual(movers[0].recv(1), b'')
        except ConnectionResetError:
            pass  # Closing with unread bytes can cause a TCP reset.

    def test_control_deadline_still_takes_the_ordinary_pass_when_motion_is_ready(self):
        controls, movers, grants = self.join(2)
        _, other = tuple(self.control._peers.values())

        def observe(readers, writers, exceptional, timeout):
            other['deadline'] = time.monotonic() - .001
            self.send_sample(movers[0], grants[0])
            return select.select(readers, writers, exceptional, timeout)

        with patch.object(control_module, 'select', SimpleNamespace(select=observe)):
            result = provider.serve(self.listener, self.host, deadline=None, check=lambda: None,
                should_stop=lambda: len(self.control._peers) == 1, motion_service=self.motion,
                trial_provider_motion_wake=True)
        self.assertEqual(controls[1].recv(1), b'')
        self.assertEqual(result['provider_motion_wake_early_polls'], 0)
        self.assertEqual(self.motion.accepted_samples, 1)

    def test_pending_pose_reader_keeps_priority_during_noisy_motion(self):
        _, movers, grants = self.join(2)
        movers[1].sendall(encode_frame(dict(kind='motion_view', window=self.motion.window,
                                            view_id=1, sector_macro=SECTOR, indices=[1])))
        self.motion.poll()
        marker, sender = socket.socketpair()
        with marker, sender:
            request = object()
            pose = SimpleNamespace(channel=SimpleNamespace(pending=request, socket=marker))
            replies, waits = [], []
            now = 5.0

            def poll(_service):
                self.assertIs(pose.channel.pending, request)
                replies.append(marker.recv(1))

            pose.poll = poll

            def observe(readers, writers, exceptional, timeout):
                nonlocal now
                waits.append(timeout)
                attempt = len(waits)
                if attempt <= 4:
                    self.assertIn(marker, readers)
                    self.assertEqual(replies, [])
                    self.assertEqual(self.motion.accepted_samples, attempt - 1)
                    if attempt == 2:
                        with movers[1].makefile('rb') as stream:
                            row = json.loads(stream.readline())
                        self.assertEqual((row['kind'], row['sample']['sequence']), ('motion_snapshot', 1))
                    if attempt == 4:
                        sender.sendall(b'x')
                    self.send_sample(movers[0], grants[0], attempt)
                    now += .01
                    return select.select(readers, writers, exceptional, timeout)
                self.assertEqual(attempt, 5)
                self.assertEqual(replies, [b'x'])
                # A second datagram for the same request cannot earn a second
                # early pose wake. The ordinary timeout still services it.
                sender.sendall(b'y')
                self.assertNotIn(marker, readers)
                now += timeout
                return select.select(readers, writers, exceptional, 0)

            with (patch.object(control_module, 'select', SimpleNamespace(select=observe)),
                  patch.object(provider, 'time', SimpleNamespace(monotonic=lambda: now))):
                result = provider.serve(self.listener, self.host, deadline=None, check=lambda: None,
                    should_stop=lambda: len(replies) == 2, motion_service=self.motion, pose_trial=pose,
                    trial_provider_motion_wake=True)
        self.assertEqual(replies, [b'x', b'y'])
        for actual, expected in zip(waits, (.1, .09, .08, .07, .1), strict=True):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual(result['provider_motion_wake_early_polls'], 3)
        self.assertEqual(result['provider_motion_wake_eligible_passes'], 2)
        self.assertEqual(result['provider_motion_wake_eligible_pose_pending_passes'], 2)
        self.assertEqual(self.motion.accepted_samples, 4)

    def test_combat_input_advances_one_wait_without_consuming_the_stream(self):
        _, movers, grants = self.join(2)
        reader, writer = socket.socketpair()
        with reader, writer:
            waits, received = [], []
            combat = SimpleNamespace(bound_input_readers=lambda: (reader,),
                                     poll=lambda: received.append(reader.recv(10)))

            def observe(readers, writers, exceptional, timeout):
                waits.append(timeout)
                if len(waits) == 1:
                    self.assertIn(reader, readers)
                    writer.sendall(b'partial')
                    self.send_sample(movers[0], grants[0])
                else:
                    self.assertEqual(len(waits), 2)
                    self.assertNotIn(reader, readers)
                    self.assertEqual(self.motion.accepted_samples, 1)
                    writer.sendall(b'end')
                return select.select(readers, writers, exceptional, timeout)

            with (patch.object(control_module, 'select', SimpleNamespace(select=observe)),
                  patch.object(provider, 'time', SimpleNamespace(monotonic=lambda: 5.0))):
                result = provider.serve(self.listener, self.host, deadline=None, check=lambda: None,
                    should_stop=lambda: bool(received), motion_service=self.motion, combat_service=combat,
                    trial_provider_motion_wake=True, trial_provider_combat_wake=True)
            self.assertEqual(received, [b'partialend'])
            self.assertAlmostEqual(waits[0], .1)
            self.assertAlmostEqual(waits[1], .016)
            self.assertEqual(result['provider_combat_shortened_waits'], 1)
            self.assertEqual(result['provider_motion_wake_early_polls'], 1)

    def test_combat_input_never_extends_a_shorter_control_interval(self):
        self.join(2)
        reader, writer = socket.socketpair()
        with reader, writer:
            writer.sendall(b'input')
            combat = SimpleNamespace(bound_input_readers=lambda: (reader,), poll=Mock())
            waits = []

            def observe(readers, writers, exceptional, timeout):
                waits.append(timeout)
                return select.select(readers, writers, exceptional, timeout)

            with (patch.object(control_module, 'select', SimpleNamespace(select=observe)),
                  patch.object(provider, 'time', SimpleNamespace(monotonic=lambda: 5.0))):
                result = provider.serve(self.listener, self.host, deadline=None, check=lambda: None,
                    should_stop=lambda: combat.poll.called, motion_service=self.motion, combat_service=combat,
                    tick_interval=.004, trial_provider_combat_wake=True)
            self.assertEqual(len(waits), 2)
            self.assertAlmostEqual(waits[1], .004)
            self.assertEqual(result['provider_combat_shortened_waits'], 0)
            self.assertNotIn('provider_motion_wake_early_polls', result)

    def test_control_disconnect_takes_priority_over_new_combat_input(self):
        controls, _, _ = self.join(2)
        reader, writer = socket.socketpair()
        with reader, writer:
            counts = []

            def observe(readers, writers, exceptional, timeout):
                self.assertIn(reader, readers)
                writer.sendall(b'input')
                controls[0].shutdown(socket.SHUT_WR)
                return select.select(readers, writers, exceptional, timeout)

            def record_controls():
                counts.append(len(self.control._peers))

            combat = SimpleNamespace(native_pending=False, bound_input_readers=lambda: (reader,),
                                     poll=record_controls, settle_pending=record_controls)
            with patch.object(control_module, 'select', SimpleNamespace(select=observe)):
                result = provider.serve(self.listener, self.host, deadline=None, check=lambda: None,
                    should_stop=lambda: bool(counts), motion_service=self.motion, combat_service=combat,
                    trial_provider_combat_wake=True)
            self.assertEqual(set(counts), {1})
            self.assertEqual(result['provider_combat_shortened_waits'], 0)

    def test_damage_reply_wakes_control_alongside_pose_and_motion(self):
        _, movers, grants = self.join(2)
        impact, response = socket.socketpair()
        pose_reader, pose_writer = socket.socketpair()
        with impact, response, pose_reader, pose_writer:
            impact.setblocking(False)
            pose = SimpleNamespace(channel=SimpleNamespace(pending=object(), socket=pose_reader), poll=Mock())
            receipts = []
            combat = SimpleNamespace(native_pending=True, poll=lambda: receipts.append(impact.recv(16)))

            def observe(readers, writers, exceptional, timeout):
                self.assertIn(impact, readers)
                self.assertIn(pose_reader, readers)
                self.assertFalse(receipts)
                self.send_sample(movers[0], grants[0], 1)
                response.sendall(b'reply')
                return select.select(readers, writers, exceptional, timeout)

            with patch.object(control_module, 'select', SimpleNamespace(select=observe)):
                result = provider.serve(self.listener, self.host, deadline=None, check=lambda: None,
                    should_stop=lambda: bool(receipts), motion_service=self.motion, pose_trial=pose,
                    combat_service=combat, trial_provider_motion_wake=True, damage_wake=lambda: (1, impact))
            self.assertEqual(receipts, [b'reply'])
            self.assertEqual(self.motion.accepted_samples, 1)
            self.assertEqual(result['provider_motion_wake_early_polls'], 0)
            pose.poll.assert_called_once_with(self.motion)

    def test_damage_ready_does_not_bypass_a_simultaneous_control_disconnect(self):
        controls, _, _ = self.join(2)
        impact, response = socket.socketpair()
        with impact, response:
            impact.setblocking(False)
            before = len(self.control._peers)
            counts = []

            def settle():
                self.assertEqual(impact.recv(16), b'reply')
                counts.append(len(self.control._peers))

            def observe(readers, writers, exceptional, timeout):
                self.assertIn(impact, readers)
                response.sendall(b'reply')
                controls[0].shutdown(socket.SHUT_WR)
                return select.select(readers, writers, exceptional, timeout)

            combat = SimpleNamespace(native_pending=True, poll=settle, settle_pending=settle)
            with patch.object(control_module, 'select', SimpleNamespace(select=observe)):
                provider.serve(self.listener, self.host, deadline=None, check=lambda: None,
                    should_stop=lambda: bool(counts), motion_service=self.motion, combat_service=combat,
                    trial_provider_motion_wake=True, damage_wake=lambda: (1, impact))
            self.assertEqual(counts, [before - 1])

    def test_damage_wake_budget_tracks_each_native_request(self):
        reader = Mock()
        reader.fileno.return_value = 15
        pending = Mock(return_value=None)
        wake = provider._ProviderDamageWake(pending, .1)
        options = {}
        wake.arm(options, 2)
        self.assertEqual(options, {})
        for serial, now, eligible in ((1, 2., True), (1, 2.01, False), (2, 2.02, True),
                                     (2, 2.11, False), (2, 2.13, True)):
            pending.return_value = (serial, reader)
            options = {}
            wake.arm(options, now)
            self.assertEqual(options, {'wake_reader': reader} if eligible else {})
        for invalid_fd in (-1, 1024):
            reader.fileno.return_value = invalid_fd
            options = {'wake_reader': 'pose'}
            wake.arm(options, 3.)
            self.assertEqual(options, {'wake_reader': 'pose'})

    def test_combat_fast_pass_stays_nonblocking_without_motion_readers(self):
        _, movers, grants = self.join(2)
        waits = []
        combat = Mock(native_pending=False, poll=Mock(side_effect=(True, False)))

        def observe(readers, writers, exceptional, timeout):
            waits.append(timeout)
            if len(waits) == 1:
                self.assertGreater(len(readers), len(self.control._peers))
            elif len(waits) == 2:
                self.assertEqual(readers, tuple(self.control._peers))
                self.send_sample(movers[0], grants[0])
            return select.select(readers, writers, exceptional, timeout)

        with patch.object(control_module, 'select', SimpleNamespace(select=observe)):
            result = provider.serve(self.listener, self.host, deadline=None, check=lambda: None,
                should_stop=lambda: combat.poll.call_count == 2, motion_service=self.motion,
                combat_service=combat, trial_combat_owner_wake=True, trial_provider_motion_wake=True)
        self.assertEqual(len(waits), 2)
        self.assertGreater(waits[0], 0)
        self.assertEqual(waits[1], 0)
        self.assertEqual(result['provider_motion_wake_early_polls'], 0)
        self.assertEqual(result['provider_motion_wake_eligible_passes'], 1)
        self.assertEqual(result['provider_motion_wake_eligible_pose_pending_passes'], 0)
        self.assertEqual(self.motion.accepted_samples, 1)

    def test_real_readiness_budget_leaves_credit_for_the_other_three_seats(self):
        _, movers, grants = self.join(4)
        handles = {peer['handle'] for peer in self.control._peers.values()}
        rogue = self.enterContext(socket.create_connection(('127.0.0.1', self.motion.port), timeout=1))
        self.motion.poll()  # Unbound transport is deliberately excluded.
        self.assertEqual(len(self.motion._peers), 5)
        budget = provider._ProviderInputWake(self.motion)
        now = 5.0
        with patch.object(provider, 'time', SimpleNamespace(monotonic=lambda: now)):
            self.assertEqual(len(budget.readers(handles)), 4)
            self.assertEqual(len(budget.readers(set())), 0)
            for i, mover in enumerate(movers):
                self.send_sample(mover, grants[i])
                for _ in range(budget._PER_SHIP):
                    candidates = budget.readers(handles)
                    self.assertEqual(len(candidates), 4 - i)
                    ready = select.select(candidates, [], [], 0)[0]
                    self.assertEqual(len(ready), 1)
                    budget.selected(ready, control_ready=False)
                # Leave the old socket readable to model a noisy or undrained stream.
                self.assertEqual(len(budget.readers(handles)), 3 - i)
                if i == 0:
                    mover.close()
                    self.motion.poll()
                    reconnected = self.enterContext(socket.create_connection(('127.0.0.1', self.motion.port), timeout=1))
                    reconnected.sendall(encode_frame(dict(kind='bind_motion', ticket=grants[i]['ticket'])))
                    self.motion.poll()
                    with reconnected.makefile('rb') as stream:
                        self.assertEqual(json.loads(stream.readline())['kind'], 'motion_bound')
                    self.assertEqual(len(self.motion.bound_input_readers(handles)), 4)
                    self.assertEqual(len(budget.readers(handles)), 3)
            self.assertEqual(len(budget._wakes), budget._ABSOLUTE)
            self.assertEqual(budget.readers(handles), ())
            now += .101
            self.assertEqual(len(budget.readers(handles)), 4)
