"""Real loopback movement sockets with explicit admission and visibility."""
import json
import socket
import time
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from authority.company_motion_client import CompanyMotionClient
from authority.company_motion_frames import MAX_PEERS, company_knowledge_rows, validate_pilot_roster
from authority.company_motion_service import CompanyMotionService, MAX_SAMPLE_AGE
from authority.company_motion_timing import MotionTransportTrace


class CompanyKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        self.enterContext(patch('authority.company_motion_service.time', SimpleNamespace(monotonic=lambda: self.now)))
        self.read = Mock(return_value=())
        self.service = CompanyMotionService(company_knowledge=self.read)
        self.addCleanup(self.service.close)
        self.grant = self.service.admit(1, '1' * 32, 1, 'sector_a', 'a' * 32, 'b' * 32)
        self.source = SimpleNamespace(registry=('b' * 32, 1), poll=lambda check: None)
        self.received = []
        self.rosters = []
        self.rows = (('sector_a', '-', '-'), *(('sector_a', f'ABC-{i:03d}', 'station_macro') for i in range(10)))

    def connect(self, *, request=True):
        self.client = CompanyMotionClient(
            self.service.port, self.grant, self.source, Mock(), cockpit_playback_limit=3, on_transport_lost=Mock(),
            on_pilot_roster=self.rosters.append, on_company_knowledge=self.received.append if request else None)
        self.addCleanup(self.client.close)
        self.client.poll()
        self.tick(0)

    def tick(self, dt):
        self.now += dt
        self.service.poll()
        self.client.poll()

    def test_running_grant_only_paced_additions_pause_reconnect_and_revoke(self):
        self.read.return_value = self.rows
        self.connect()
        self.read.assert_not_called()
        self.service.set_running(True)
        self.tick(0)
        self.assertEqual(self.rosters, [()])
        self.assertEqual(self.received, [self.rows[:8]])
        self.tick(.01)
        self.assertEqual(self.read.call_count, 1)
        self.tick(.06)
        self.assertEqual(self.received, [self.rows[:8], self.rows[8:]])
        self.service.set_running(False)
        new = (('sector_b', '-', '-'),)
        self.read.return_value = self.rows[1:] + new
        self.tick(1)
        self.assertEqual(self.read.call_count, 2)
        self.service.set_running(True)
        self.tick(0)
        self.assertEqual(self.received, [self.rows[:8], self.rows[8:], new])
        self.tick(1)
        self.assertEqual(len(self.received), 3)
        self.client.close()
        self.service.poll()
        self.connect()
        self.assertEqual(self.received[-1], self.rows[1:9])
        self.service.revoke(1)
        self.read.reset_mock()
        self.now += 1
        self.service.poll()
        self.read.assert_not_called()

    def test_optional_source_failure_keeps_flight_and_discards_unsent_rows(self):
        self.service.set_running(True)
        self.read.side_effect = [self.rows, (self.rows[0], self.rows[0]), OSError(), (('sector_b', '-', '-'),)]
        self.connect()
        self.tick(1)
        self.tick(1)
        self.assertEqual(self.service.company_knowledge_errors, 2)
        self.assertEqual(self.received, [self.rows[:8]])
        self.tick(1)
        self.assertEqual(self.received[-1], (('sector_b', '-', '-'),))

    def test_partial_writes_commit_once_and_blocked_writes_do_not_advance(self):
        self.service.set_running(True)
        self.connect()
        peer, = self.service._peers.values()
        self.read.return_value = self.rows
        self.now += 1
        transport = Mock()
        transport.send.side_effect = [BlockingIOError(), 3, BlockingIOError()]
        with patch.object(peer, 'connection', transport):
            self.service._write(peer)
            self.assertEqual(peer.knowledge_sent, set())
            self.assertEqual(peer.outgoing, b'')
            self.now += 1
            self.service._write(peer)
            first = transport.send.call_args_list[1].args[0]
            self.assertEqual(peer.outgoing, first[3:])
            self.assertEqual(peer.knowledge_sent, set(self.rows[:8]))
            transport.send.side_effect = len
            self.now += 1
            self.service._write(peer)
            self.assertEqual(transport.send.call_args_list[-2].args[0], first[3:])
            second = json.loads(transport.send.call_args.args[0])
            self.assertEqual(second['offset'], 8)
            self.assertEqual(second['rows'], list(map(list, self.rows[8:])))

    def test_motion_receipts_and_snapshots_precede_map_additions_and_cap_never_wraps(self):
        self.service.set_running(True)
        self.connect()
        peer, = self.service._peers.values()
        peer.source_ack = b'{"kind":"motion_sampled"}\n'
        peer.latest[2] = dict(index=2, generation='a' * 32, sector_macro='sector_a', sequence=1), ()
        peer.knowledge_sent.update((f'sector_{i:04d}', '-', '-') for i in range(4095))
        self.read.return_value = self.rows
        self.now += 1
        transport = Mock()
        transport.send.side_effect = len
        with patch.object(peer, 'connection', transport):
            self.service._write(peer)
            self.now += 1
            self.service._write(peer)
        frames = [json.loads(call.args[0]) for call in transport.send.call_args_list]
        self.assertEqual([frame['kind'] for frame in frames], ['motion_sampled', 'motion_snapshot', 'company_knowledge'])
        self.assertEqual(frames[-1]['offset'], 4095)
        self.assertEqual(frames[-1]['rows'], [list(self.rows[0])])

    def test_rejects_stale_unordered_malformed_or_replayed_frames(self):
        self.service.set_running(True)
        self.connect()
        frame = dict(kind='company_knowledge', window=1, epoch='b' * 32, index=1,
                     generation=self.grant['generation'], offset=0, rows=[list(self.rows[0])])
        for changes in (dict(window=3), dict(epoch='c' * 32), dict(generation='d' * 32), dict(index=2),
                        dict(offset=1), dict(offset=False), dict(x=1), dict(rows=[]),
                        dict(rows=list(map(list, self.rows[:9]))), dict(rows=[list(self.rows[0])] * 2),
                        dict(rows=list(map(list, reversed(self.rows[:2])))), dict(rows=[['s', '-', 'st']]),
                        dict(rows=[['s', 'ABC-111', '-']]), dict(rows=[['s', '1BC-111', 'st']]),
                        dict(rows=[['s', 'ABC-11X', 'st']]), dict(rows=[['s', 'ABC-111', 1]]),
                        dict(rows=[['bad|name', '-', '-']]), dict(rows=[['s', '-', '-', 2]])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.client._receive(dict(frame, **changes))
        self.assertEqual(self.received, [])
        with patch.object(self.source, 'registry', ('a' * 32, 1)), self.assertRaises(ValueError):
            self.client._receive(dict(frame, epoch='a' * 32))
        self.client._receive(frame)
        for offset in (0, 1):
            with self.assertRaises(ValueError):
                self.client._receive(dict(frame, offset=offset))
        self.assertEqual(self.received, [self.rows[:1]])

    def test_unrequested_feed_cannot_publish_or_trigger_a_source_read(self):
        self.service.set_running(True)
        self.connect(request=False)
        self.tick(1)
        self.read.assert_not_called()
        with self.assertRaises(ValueError):
            self.client._receive(dict(kind='company_knowledge', window=1))
        with self.assertRaises(ValueError):
            CompanyMotionClient(self.service.port, self.grant, self.source, Mock(), on_company_knowledge=Mock())
        with self.assertRaises(ValueError):
            CompanyMotionService(company_knowledge=True)
        rows = tuple((f'sector_{i:04d}', '-', '-') for i in range(4097))
        self.assertEqual(company_knowledge_rows(rows[:-1]), rows[:-1])
        with self.assertRaises(ValueError):
            company_knowledge_rows(rows)


class CompanyMotionServiceTests(unittest.TestCase):
    def setUp(self):
        self.application_drops = {}
        self.service = CompanyMotionService(application_drops=self.application_drops)
        self.addCleanup(self.service.close)
        self.first = self.grant(1)
        self.second = self.grant(2)

    def grant(self, index):
        return self.service.admit(index, f'{index:032x}', index, 'sector_a', 'a' * 32, 'b' * 32)

    def open(self):
        connection = socket.create_connection(('127.0.0.1', self.service.port), timeout=1)
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.addCleanup(connection.close)
        stream = connection.makefile('rb')
        self.addCleanup(stream.close)
        return connection, stream

    def send(self, connection, message):
        connection.sendall(json.dumps(message).encode() + b'\n')
        self.service.poll()

    def bind(self, grant, **capabilities):
        connection, stream = self.open()
        self.send(connection, {'kind': 'bind_motion', 'ticket': grant['ticket'], **capabilities})
        reply = json.loads(stream.readline())
        self.assertEqual(reply['kind'], 'motion_bound')
        for key, value in capabilities.items():
            self.assertIs(reply[key], value)
        return connection, stream

    def sample(self, grant, sequence, sector='sector_a', velocity=None, *, x=None, capture_time=None):
        return {'version': 3, 'epoch': grant['epoch'], 'generation': grant['generation'],
                'index': grant['index'], 'sequence': sequence, 'sector_macro': sector,
                'source_time': sequence / 2, 'capture_time': float(sequence) if capture_time is None else capture_time,
                'x': sequence * 10 if x is None else x, 'y': 100, 'z': 0, 'real_velocity': velocity}

    def publish(self, source, grant, seq, **kwargs):
        self.send(source, {'kind': 'motion_sample', 'window': self.service.window,
                           'sample': self.sample(grant, seq, **kwargs)})

    def view(self, viewer, indices, sector='sector_a', view_id=1):
        self.send(viewer, {'kind': 'motion_view', 'window': self.service.window,
                           'view_id': view_id, 'indices': indices, 'sector_macro': sector})

    def start_snapshot_view(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        viewer, stream = self.bind(self.second)
        self.view(viewer, [1])
        return source, viewer, stream

    def test_pilots_receive_each_others_new_positions_in_the_same_provider_poll(self):
        self.service.set_running(True)
        first, first_stream = self.bind(self.first)
        second, second_stream = self.bind(self.second)
        self.view(first, [2])
        self.view(second, [1])
        for pilot, grant in ((first, self.first), (second, self.second)):
            message = {'kind': 'motion_sample', 'window': self.service.window,
                       'sample': self.sample(grant, 1)}
            pilot.sendall(json.dumps(message).encode() + b'\n')
        self.service.poll()
        traffic = self.service.participant_traffic()['active']
        self.assertEqual([pilot['peak_snapshots_awaiting_receipt'] for pilot in traffic], [1, 1])
        for stream, other_index in ((first_stream, 2), (second_stream, 1)):
            received = [json.loads(stream.readline()) for _ in range(2)]
            self.assertCountEqual([row['kind'] for row in received], ['motion_sampled', 'motion_snapshot'])
            snapshot = next(row['sample'] for row in received if row['kind'] == 'motion_snapshot')
            self.assertEqual((snapshot['index'], snapshot['sequence']), (other_index, 1))

    def publish_with_snapshot_write_blocked(self, source, first_bytes=0):
        write = self.service._write

        def write_with_backpressure(peer):
            if peer.grant is not self.service._grants[2]:
                return write(peer)
            connection = peer.connection

            def send(payload):
                nonlocal first_bytes
                if first_bytes:
                    count = first_bytes
                    first_bytes = 0
                    return connection.send(payload[:count])
                raise BlockingIOError

            with patch.object(peer, 'connection', SimpleNamespace(send=send)):
                return write(peer)

        with patch.object(self.service, '_write', side_effect=write_with_backpressure):
            self.publish(source, self.first, 1)
            self.service.poll()

    def test_unsent_snapshot_yields_to_newer_visible_sample(self):
        source, _, stream = self.start_snapshot_view()
        self.publish_with_snapshot_write_blocked(source)

        self.publish(source, self.first, 2)
        frame = json.loads(stream.readline())
        self.assertEqual((frame['kind'], frame['sample']['sequence']), ('motion_snapshot', 2))

    def test_unsent_snapshot_does_not_send_after_view_withdrawal(self):
        source, viewer, _ = self.start_snapshot_view()
        self.publish_with_snapshot_write_blocked(source)

        self.view(viewer, [], view_id=2)
        viewer.setblocking(False)
        with self.assertRaises(BlockingIOError):
            viewer.recv(1)

    def test_partially_sent_snapshot_finishes_before_newer_sample(self):
        source, viewer, stream = self.start_snapshot_view()
        self.publish_with_snapshot_write_blocked(source, first_bytes=12)

        self.publish(source, self.first, 2)
        frame = json.loads(stream.readline())
        self.assertEqual((frame['kind'], frame['sample']['sequence']), ('motion_snapshot', 1))
        self.send(viewer, {'kind': 'motion_received', 'window': self.service.window,
                           'view_id': frame['view_id'], 'index': 1,
                           'generation': self.first['generation'], 'sequence': 1})
        frame = json.loads(stream.readline())
        self.assertEqual((frame['kind'], frame['sample']['sequence']), ('motion_snapshot', 2))

    def start_snapshot_credit(self):
        self.service.close()
        self.service = CompanyMotionService(snapshot_credit_trial=True, flight_trail_trial=True)
        self.addCleanup(self.service.close)
        self.service.set_running(True)
        self.first, self.second = self.grant(1), self.grant(2)
        viewer, stream = self.bind(self.second, snapshot_credit=3, flight_trail=True)
        peer = next(peer for peer in self.service._peers.values() if peer.grant.index == 2)
        return viewer, stream, peer

    def snapshot_receipt(self, frame):
        sample = frame['sample']
        return dict(kind='motion_received', window=frame['window'], view_id=frame['view_id'],
                    index=sample['index'], generation=sample['generation'], sequence=sample['sequence'])

    def test_snapshot_credit_negotiates_only_explicit_three(self):
        connection, stream = self.open()
        self.send(connection, dict(kind='bind_motion', ticket=self.second['ticket'], snapshot_credit=3))
        self.assertEqual(stream.readline(), b'')
        self.start_snapshot_credit()
        for value in (True, 1, 2, 4, 3.0):
            with self.subTest(value=value):
                connection, stream = self.open()
                self.send(connection, dict(kind='bind_motion', ticket=self.first['ticket'], snapshot_credit=value))
                self.assertEqual(stream.readline(), b'')
        self.bind(self.first)
        legacy = next(peer for peer in self.service._peers.values() if peer.grant.index == 1)
        self.assertEqual(legacy.snapshot_credit, 1)

    def test_three_snapshot_credits_coalesce_per_ship_and_drain_out_of_order(self):
        viewer, stream, tracked = self.start_snapshot_credit()
        indices = (1, 3, 4, 5)
        grants = {index: self.first if index == 1 else self.grant(index) for index in indices}
        sources = {index: self.bind(grant)[0] for index, grant in grants.items()}
        self.view(viewer, list(indices))
        for index in indices:
            self.publish(sources[index], grants[index], 1)
        initial = [json.loads(stream.readline()) for _ in range(3)]
        self.assertEqual([frame['sample']['index'] for frame in initial], [1, 3, 4])
        self.assertEqual(set(tracked.awaiting_ack), {1, 3, 4})
        for seq in (2,3):
            self.publish(sources[1], grants[1], seq, velocity={'x': 20, 'y': 0, 'z': 0})
        self.send(viewer, self.snapshot_receipt(initial[2]))
        waiting = json.loads(stream.readline())
        self.assertEqual(waiting['sample']['index'], 5)
        self.assertIn(1, tracked.awaiting_ack)
        self.send(viewer, self.snapshot_receipt(initial[0]))
        latest = json.loads(stream.readline())
        self.assertEqual((latest['sample']['index'], latest['sample']['sequence']), (1, 3))
        self.assertEqual(set(tracked.awaiting_ack), {1, 3, 5})
        self.assertEqual(set(tracked.trail_anchors), {1, 4})

    def test_snapshot_credit_partial_write_and_stale_view_keep_exact_ack_tombstone(self):
        viewer, stream, tracked = self.start_snapshot_credit()
        source, _ = self.bind(self.first)
        third = self.grant(3)
        third_source, _ = self.bind(third)
        self.view(viewer, [1, 3])
        self.publish_with_snapshot_write_blocked(source, first_bytes=12)
        self.assertEqual(set(tracked.awaiting_ack), {1})
        self.view(viewer, [3], view_id=2)
        old = json.loads(stream.readline())
        self.assertEqual(old['view_id'], 1)
        self.assertNotIn(1, tracked.trail_pending)
        self.publish(third_source, third, 1)
        self.service.poll()
        active = json.loads(stream.readline())
        self.assertEqual((active['view_id'], active['sample']['index']), (2, 3))
        self.send(viewer, self.snapshot_receipt(old))
        self.assertNotIn(1, tracked.trail_anchors)
        self.assertEqual(set(tracked.awaiting_ack), {3})
        self.send(viewer, self.snapshot_receipt(active))
        self.assertEqual(set(tracked.trail_anchors), {3})
        self.send(viewer, self.snapshot_receipt(old))
        self.assertEqual(stream.readline(), b'')

    def test_snapshot_credit_discards_all_pending_at_window_change(self):
        viewer, stream, tracked = self.start_snapshot_credit()
        source, _ = self.bind(self.first)
        self.view(viewer, [1])
        self.publish(source, self.first, 1)
        self.service.poll()
        old = json.loads(stream.readline())
        self.service.set_running(False)
        self.service.set_running(True)
        self.service.poll()
        self.assertEqual(json.loads(stream.readline())['window'], 2)
        self.assertEqual(json.loads(stream.readline())['window'], 3)
        self.assertFalse(tracked.awaiting_ack)
        self.assertFalse(tracked.trail_pending)
        self.view(viewer, [1])
        self.publish(source, self.first, 2)
        self.service.poll()
        current = json.loads(stream.readline())
        self.send(viewer, self.snapshot_receipt(old))
        self.assertEqual(set(tracked.awaiting_ack), {1})
        self.send(viewer, self.snapshot_receipt(current))
        self.assertEqual(tracked.trail_anchors[1]['sequence'], 2)

    def test_sole_helm_changes_after_a_visibility_gap_even_inside_one_poll(self):
        self.service.revoke(2)
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        binding = self.first['generation'], self.first['epoch'], self.first['index']
        with patch('authority.company_motion_service.time.monotonic', return_value=100) as clock:
            self.assertIsNone(self.service.sole_combat_helm(binding))
            self.publish(source, self.first, 1)
            encounter = self.service.sole_combat_helm(binding)
            self.assertIsNotNone(encounter)
            self.publish(source, self.first, 2)
            self.assertEqual(self.service.sole_combat_helm(binding), encounter)
            clock.return_value += MAX_SAMPLE_AGE + 0.1
            self.publish(source, self.first, 3)
            self.assertNotEqual(self.service.sole_combat_helm(binding), encounter)
            self.grant(2)
            self.assertIsNone(self.service.sole_combat_helm(binding))

    def publish_npc(self, npc, sequence, sector='sector_a'):
        source = dict(epoch=npc.epoch, generation=npc.generation, index=npc.index)
        sample = self.sample(source, sequence, sector, capture_time=time.monotonic())
        self.assertTrue(self.service.publish_npc_sample(npc, sample))

    def test_npc_helm_requires_a_visible_unreserved_npc_in_the_shooters_registry(self):
        helm = self.service.npc_combat_helm
        self.service.set_running(True)
        first, _ = self.bind(self.first)
        second, _ = self.bind(self.second)
        binding = self.first['generation'], self.first['epoch'], self.first['index']
        teammate = self.second['generation'], self.second['epoch'], self.second['index']
        guard = Mock(return_value=True)
        npc = self.service.register_npc_source(self.first['epoch'], 3, 'NPC-003', reservation_guard=guard)
        self.publish(second, self.second, 1)
        self.assertIsNone(helm(teammate, 3))
        self.publish_npc(npc, 1)
        self.assertIsNone(helm(binding, 3))
        self.publish(first, self.first, 1)
        other = self.service.register_npc_source('c' * 32, 4, 'NPC-004', reservation_guard=guard)
        self.publish_npc(other, 1)
        guard.reset_mock()
        for index in (1, 2, 4, 5):
            self.assertIsNone(helm(binding, index))
        self.assertIsNone(helm((self.second['generation'], *binding[1:]), 3))
        guard.assert_not_called()
        encounter = helm(binding, 3)
        self.assertIsNotNone(encounter)
        guard.assert_called_once_with()
        other_encounter = helm(teammate, 3)
        self.assertIsNotNone(other_encounter)
        self.assertNotEqual(encounter, other_encounter)
        self.service.revoke(2)
        self.assertIsNone(helm(teammate, 3))
        self.assertEqual(helm(binding, 3), encounter)
        guard.return_value = False
        self.assertIsNone(helm(binding, 3))
        guard.return_value = True
        self.assertIsNone(helm(binding, 3))
        replacement = self.service.register_npc_source(npc.epoch, 3, npc.ship_code, reservation_guard=guard)
        self.publish_npc(replacement, 1)
        self.assertIsNotNone(helm(binding, 3))
        self.assertNotEqual(helm(binding, 3), encounter)
        self.grant(3)
        self.assertIsNone(helm(binding, 3))

    def test_npc_helm_changes_on_sector_returns_motion_gaps_and_window_end(self):
        self.service.set_running(True)
        first, _ = self.bind(self.first)
        binding = self.first['generation'], self.first['epoch'], self.first['index']
        npc = self.service.register_npc_source(self.first['epoch'], 3, 'NPC-003', reservation_guard=lambda: True)

        def encounter():
            return self.service.npc_combat_helm(binding, 3)

        with patch('authority.company_motion_service.time.monotonic', return_value=100.) as clock:
            self.publish(first, self.first, 1)
            self.publish_npc(npc, 1)
            original = encounter()
            self.assertIsNotNone(original)
            clock.return_value += MAX_SAMPLE_AGE / 2
            self.publish(first, self.first, 2)
            self.publish_npc(npc, 2)
            self.assertEqual(encounter(), original)
            self.publish(first, self.first, 3, sector='sector_b')
            self.assertIsNone(encounter())
            self.publish(first, self.first, 4)
            returned = encounter()
            self.assertIsNotNone(returned)
            self.assertNotEqual(returned, original)
            clock.return_value += 0.1
            self.publish_npc(npc, 3, sector='sector_b')
            self.assertIsNone(encounter())
            clock.return_value += 0.1
            self.publish_npc(npc, 4)
            reunited = encounter()
            self.assertIsNotNone(reunited)
            self.assertNotEqual(reunited, returned)
            clock.return_value += MAX_SAMPLE_AGE - 0.1
            self.assertIsNone(encounter())  # Only the shooter has expired.
            self.publish(first, self.first, 5)
            resumed = encounter()
            self.assertIsNotNone(resumed)
            self.assertNotEqual(resumed, reunited)
            clock.return_value += 0.2
            self.assertIsNone(encounter())  # Only the NPC has expired.
            self.publish_npc(npc, 5)
            self.assertIsNotNone(encounter())
            self.assertNotEqual(encounter(), resumed)
            self.service.set_running(False)
            self.assertIsNone(encounter())

    def test_pvp_burst_pair_requires_both_recent_helms_and_changes_with_windows_and_admission(self):
        def binding(grant):
            return grant['generation'], grant['epoch'], grant['index']

        pair = self.service.current_pvp_burst_pair
        shooter = binding(self.first)
        self.assertIsNone(pair(shooter, 2))
        self.service.set_running(True)
        first, _ = self.bind(self.first)
        second, _ = self.bind(self.second)
        now = [100.]
        with patch('authority.company_motion_service.time.monotonic', side_effect=lambda: now[0]):
            self.publish(first, self.first, 1)
            self.assertIsNone(pair(shooter, 2))
            self.publish(second, self.second, 1)
            original = pair(shooter, 2)
            self.assertEqual(original[:3], (self.service.window, shooter, binding(self.second)))
            self.assertIsNone(pair(shooter, 1))
            self.publish(second, self.second, 2, sector='sector_b')
            self.assertIsNone(pair(shooter, 2))
            self.publish(second, self.second, 3, sector='sector_a')
            self.assertIsNotNone(pair(shooter, 2))
            self.assertNotEqual(pair(shooter, 2), original)
            now[0] += MAX_SAMPLE_AGE
            self.assertIsNone(pair(shooter, 2))
            self.service.set_running(False)
            self.assertIsNone(pair(shooter, 2))
            self.service.set_running(True)
            self.publish(first, self.first, 2)
            self.publish(second, self.second, 4)
            self.assertNotEqual(pair(shooter, 2), original)
            self.assertEqual(pair(shooter, 2)[2], binding(self.second))
            self.service.revoke(2)
            self.assertIsNone(pair(shooter, 2))
            replacement = self.grant(2)
            second, _ = self.bind(replacement)
            self.publish(second, replacement, 1)
            self.assertEqual(pair(shooter, 2)[2], binding(replacement))

    def test_npc_observation_expiry_and_competing_grant_retire_without_writes(self):
        self.service.set_running(True)
        viewer, stream = self.bind(self.first)
        self.view(viewer, [3])
        now = [100.]
        guard = Mock(return_value=True)
        with patch('authority.company_motion_service.time.monotonic', side_effect=lambda: now[0]):
            npc = self.service.register_npc_source(self.first['epoch'], 3, 'NPC-003', reservation_guard=guard)
            source = dict(epoch=npc.epoch, generation=npc.generation, index=npc.index)
            old = dict(self.sample(source, 1), capture_time=now[0] - MAX_SAMPLE_AGE)
            self.assertFalse(self.service.publish_npc_sample(npc, old))
            current = dict(old, capture_time=now[0])
            self.assertTrue(self.service.publish_npc_sample(npc, current))
            self.assertFalse(self.service.publish_npc_sample(npc, current))
            self.service.poll()
            self.assertEqual(json.loads(stream.readline())['sample'], current)
            self.send(viewer, dict(kind='motion_received', window=self.service.window, view_id=1,
                                   index=npc.index, generation=npc.generation, sequence=1))
            self.assertEqual(self.service.take_application_batch(), ())
            now[0] += MAX_SAMPLE_AGE
            self.service.poll()
            self.assertEqual(json.loads(stream.readline())['kind'], 'motion_end')
            self.assertFalse(self.service.publish_npc_sample(npc, dict(current, sequence=2)))
            refreshed = dict(current, sequence=2, capture_time=now[0])
            self.assertTrue(self.service.publish_npc_sample(npc, refreshed))
            self.service.poll()
            self.assertEqual(json.loads(stream.readline())['sample'], refreshed)
            self.grant(3)
            self.service.poll()
            self.assertEqual(json.loads(stream.readline())['kind'], 'motion_end')
            self.assertFalse(self.service.withdraw_npc_source(npc))
            with self.assertRaises(ValueError):
                self.service.register_npc_source(npc.epoch, npc.index, npc.ship_code, reservation_guard=guard)
            self.assertFalse(self.service.publish_npc_sample(npc, current))

    def test_new_npc_observation_generation_respects_current_visibility(self):
        self.service.set_running(True)
        viewer, stream = self.bind(self.first)
        self.view(viewer, [3])
        guard = Mock(return_value=True)
        npc = self.service.register_npc_source(self.first['epoch'], 3, 'NPC-003', reservation_guard=guard)
        old = self.sample({'epoch': npc.epoch, 'index': npc.index, 'generation': npc.generation},
                          1, capture_time=time.monotonic())
        self.assertTrue(self.service.publish_npc_sample(npc, old))
        self.service.poll()
        self.assertEqual(json.loads(stream.readline())['sample'], old)
        self.send(viewer, dict(kind='motion_received', window=self.service.window, view_id=1,
                               index=npc.index, generation=npc.generation, sequence=1))
        self.assertTrue(self.service.withdraw_npc_source(npc))
        self.service.poll()
        self.assertEqual(json.loads(stream.readline())['kind'], 'motion_end')

        self.view(viewer, [], view_id=2)
        refreshed = self.service.register_npc_source(npc.epoch, npc.index, npc.ship_code, reservation_guard=guard)
        fresh = dict(old, generation=refreshed.generation, sequence=2, source_time=1.,
                     capture_time=time.monotonic())
        self.assertTrue(self.service.publish_npc_sample(refreshed, fresh))
        self.service.poll()
        self.view(viewer, [3], view_id=3)
        reply = json.loads(stream.readline())
        self.assertEqual(reply['view_id'], 3)
        self.assertEqual(reply['sample'], fresh)
        self.assertNotEqual(reply['sample']['generation'], old['generation'])
        self.assertEqual(self.service.take_application_batch(), ())

    def test_npc_binding_does_not_cross_world_windows_or_service_close(self):
        self.service.set_running(True)
        guard = Mock(return_value=True)
        npc = self.service.register_npc_source(self.first['epoch'], 3, 'NPC-003', reservation_guard=guard)
        self.service.set_running(False)
        self.assertFalse(self.service.withdraw_npc_source(npc))
        self.service.set_running(True)
        fresh = self.service.register_npc_source('c' * 32, 3, 'NPC-003', reservation_guard=guard)
        self.assertNotEqual((fresh.window, fresh.generation), (npc.window, npc.generation))
        self.assertFalse(self.service.publish_npc_sample(npc, None))
        self.service.close()
        self.assertFalse(self.service.withdraw_npc_source(fresh))
        self.assertFalse(self.service.publish_npc_sample(fresh, None))
        with self.assertRaises(ValueError):
            self.service.register_npc_source(fresh.epoch, fresh.index, fresh.ship_code, reservation_guard=guard)

    def test_pilot_roster_tracks_same_epoch_control_grants_without_view_subscriptions(self):
        self.service.set_running(True)
        for index in reversed(range(4, MAX_PEERS + 1)):
            self.grant(index)
        self.service.admit(3, '3' * 32, 3, 'sector_a', 'a' * 32, 'c' * 32)
        source, source_stream = self.bind(self.first)
        viewer, stream = self.bind(self.second, loss_notifications=True, cockpit_playback_limit=3,
                                   pilot_roster=True)
        expected = [1, 4, 5]
        self.assertEqual(json.loads(stream.readline()), {
            'kind': 'pilot_roster', 'window': 1, 'epoch': self.second['epoch'], 'ship_indices': expected,
        })
        self.publish(source, self.first, 1)
        self.assertEqual(json.loads(source_stream.readline())['kind'], 'motion_sampled')
        self.view(viewer, [1])
        snapshot = json.loads(stream.readline())
        self.assertEqual((snapshot['kind'], snapshot['view_id']), ('motion_snapshot', 1))
        self.service.revoke(4)
        self.grant(100)
        self.service.poll()
        self.assertEqual(json.loads(stream.readline())['ship_indices'], [1, 5, 6])
        source.shutdown(socket.SHUT_RDWR)
        self.service.poll()
        self.assertEqual(json.loads(stream.readline())['kind'], 'motion_hidden')
        self.service.transport_lost(1)
        self.service.poll()
        self.assertEqual(json.loads(stream.readline())['ship_indices'], [5, 6, 7])

    def test_pilot_roster_clears_on_pause_and_disconnect_and_refreshes_after_bind(self):
        self.service.set_running(True)
        changes = []
        source = SimpleNamespace(registry=(self.second['epoch'], self.second['index']),
                                 poll=Mock(return_value=None))

        def connect():
            client = CompanyMotionClient(self.service.port, self.second, source, Mock(),
                                         cockpit_playback_limit=3, on_transport_lost=Mock(),
                                         on_pilot_roster=changes.append)
            self.addCleanup(client.close)
            client.poll()
            self.service.poll()
            client.poll()
            return client

        client = connect()
        self.assertEqual(changes, [(1,)])
        self.service.set_running(False)
        self.grant(3)
        self.service.revoke(1)
        self.service.poll()
        client.poll()
        self.assertEqual(changes, [(1,), None])
        self.service.set_running(True)
        self.service.poll()
        client.poll()
        self.assertEqual(changes, [(1,), None, (3,)])
        client.close()
        self.service.poll()
        self.grant(4)
        client = connect()
        self.assertEqual(changes, [(1,), None, (3,), None, (3, 4)])
        client.close()
        self.service.revoke(3)
        self.service.revoke(4)
        self.service.poll()
        changes.clear()
        lone_pilot = connect()
        self.assertEqual(changes, [()])
        lone_pilot.close()
        self.assertEqual(changes, [(), None])

    def test_pilot_roster_does_not_accept_invalid_capability(self):
        for capabilities in ({'pilot_roster': True}, {'pilot_roster': False, 'cockpit_playback_limit': 1,
                                                     'loss_notifications': True}):
            connection, stream = self.open()
            self.send(connection, {'kind': 'bind_motion', 'ticket': self.second['ticket'], **capabilities})
            self.assertEqual(stream.readline(), b'')

    def test_company_knowledge_requires_a_roster_and_can_be_declined_without_losing_it(self):
        options = dict(kind='bind_motion', ticket=self.first['ticket'], loss_notifications=True,
                       cockpit_playback_limit=1, company_knowledge=True)
        for update in ({}, dict(pilot_roster=True, company_knowledge=1)):
            connection, stream = self.open()
            self.send(connection, dict(options, **update))
            self.assertEqual(stream.readline(), b'')
        self.service.set_running(True)
        connection, stream = self.open()
        self.send(connection, dict(options, pilot_roster=True))
        self.assertIs(json.loads(stream.readline())['company_knowledge'], False)
        self.assertEqual(json.loads(stream.readline())['ship_indices'], [2])

    def test_unnegotiated_return_is_rejected_without_invalidating_the_current_position(self):
        self.service.set_running(True)
        refused, reader = self.open()
        self.send(refused, dict(kind='bind_motion', ticket=self.first['ticket'], coalesced_return=True))
        self.assertEqual(reader.readline(), b'')
        source, stream = self.bind(self.first)
        self.publish(source, self.first, 1)
        original, = self.service.take_application_batch()
        self.assertEqual(json.loads(stream.readline())['sequence'], 1)
        self.send(source, dict(kind='motion_sample', window=self.service.window,
                               sample=self.sample(self.first, 4), coalesced_return=[2, 3]))
        self.assertEqual(stream.readline(), b'')
        self.assertTrue(self.service.is_application_current(original))
        self.assertEqual(self.service.accepted_samples, 1)

    def test_return_requires_a_fresh_increasing_pair_inside_the_accepted_interval(self):
        self.service = CompanyMotionService(coalesced_return_trial=True)
        self.addCleanup(self.service.close)
        self.service.set_running(True)
        grant = self.grant(1)
        source, stream = self.bind(grant, coalesced_return=True)
        self.publish(source, grant, 2)
        self.assertEqual(json.loads(stream.readline())['sequence'], 2)
        peer, = (peer for peer in self.service._peers.values() if peer.grant)
        frame = dict(kind='motion_sample', window=self.service.window,
                     sample=self.sample(grant, 6), coalesced_return=[3, 4])
        initial, = self.service.take_application_batch()
        invalid = [dict(coalesced_return=pair) for pair in (
            None, True, 3, 3.5, '3 4', [], [3], [3, 4, 5], [True, 4], [3, 4.0],
            [2, 4], [3, 3], [4, 3], [3, 7])]
        invalid.extend((dict(trail=[]), dict(sample=self.sample(grant, 6, sector='sector_b')),
                        dict(sample=self.sample(grant, 6, velocity=dict(x=1, y=0, z=0)))))
        for change in invalid:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.service._sample(peer, frame | change)
        self.assertTrue(self.service.is_application_current(initial))
        self.assertEqual(peer.grant.sector_revision, 0)
        self.service._sample(peer, frame)
        self.assertIsNone(peer.grant.traffic.max_source_step_metres)
        with self.assertRaisesRegex(ValueError, 'coalesced sector return'):
            self.service._sample(peer, frame | dict(sample=self.sample(grant, 7)))
        self.assertEqual((peer.grant.sector_revision, peer.grant.visit_start_sequence), (2, 4))
        self.service.set_running(False)
        self.service.set_running(True)
        with self.assertRaisesRegex(ValueError, 'coalesced sector return'):
            self.service._sample(peer, dict(kind='motion_sample', window=self.service.window,
                                          sample=self.sample(grant, 10), coalesced_return=[7, 8]))

    def test_route_reset_needs_an_explicit_automatic_cockpit(self):
        for capabilities in ({'route_reset': True},
                             {'route_reset': 1, 'cockpit_playback_limit': 1, 'loss_notifications': True},
                             {'route_reset': True, 'trial_index': 1, 'loss_notifications': True}):
            connection, stream = self.open()
            self.send(connection, {'kind': 'bind_motion', 'ticket': self.second['ticket'], **capabilities})
            self.assertEqual(stream.readline(), b'')

    def test_route_reset_is_negotiated_per_observer_and_does_not_disclose_the_destination(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        legacy, old_stream = self.bind(self.second, loss_notifications=True, cockpit_playback_limit=1)
        viewer, stream = self.bind(self.grant(3), loss_notifications=True, cockpit_playback_limit=1,
                                   route_reset=True)
        for connection in (legacy, viewer):
            self.view(connection, [1])
        self.publish(source, self.first, 1)
        self.service.poll()
        for reader in (old_stream, stream):
            self.assertEqual(json.loads(reader.readline())['sample']['sequence'], 1)
        self.publish(source, self.first, 2, sector='sector_b')
        self.service.poll()
        identity = dict(index=1, generation=self.first['generation'], window=1, view_id=1)
        self.assertEqual(json.loads(stream.readline()), dict(kind='motion_route_reset', **identity))
        self.assertEqual(json.loads(old_stream.readline()), dict(kind='motion_end', **identity))

    def test_resume_never_treats_a_replaced_or_foreign_epoch_grant_as_a_route_reset(self):
        self.service.set_running(True)
        retired = self.first
        self.service.revoke(1)
        self.grant(1)
        foreign = self.service.admit(3, '3' * 32, 3, 'sector_b', 'a' * 32, 'f' * 32)
        current = self.grant(4)
        connection, stream = self.open()
        self.send(connection, dict(kind='bind_motion', ticket=self.second['ticket'], loss_notifications=True,
                                   cockpit_playback_limit=3, route_reset=True,
                                   resume_routes=[[grant['index'], grant['generation'], 'sector_a']
                                                  for grant in (retired, foreign, current)]))
        bound = json.loads(stream.readline())
        self.assertEqual(bound['resume_valid_indices'], [])
        self.assertEqual(bound['resume_reset_indices'], [4])

    def test_ambiguous_route_reset_verdicts_do_not_reactivate_a_cockpit(self):
        source = SimpleNamespace(registry=(self.second['epoch'], 2), poll=Mock(return_value=None))
        callback = Mock()
        client = CompanyMotionClient(self.service.port, self.second, source, Mock(),
                                     cockpit_playback_limit=1, on_transport_lost=Mock(), on_route_reset=callback,
                                     resume_routes=[(1, self.first['generation'], 'sector_a')])
        self.addCleanup(client.close)
        base = dict(kind='motion_bound', window=1, running=True, last_sequence=0, loss_notifications=True,
                    cockpit_playback_limit=1, route_reset=True)
        for valid, reset in (([1], [1]), ([], [1, 1]), ([], [True]), ([], [3]), ([3], [])):
            with self.subTest(valid=valid, reset=reset), self.assertRaises(ValueError):
                client._receive(dict(base, resume_valid_indices=valid, resume_reset_indices=reset))
        self.assertIsNone(client._window)
        callback.assert_not_called()

    def test_pilot_roster_frame_requires_bounded_ordered_foreign_indices(self):
        frame = {'kind': 'pilot_roster', 'window': 1, 'epoch': 'b' * 32,
                 'ship_indices': [2, 3, 4]}
        self.assertEqual(validate_pilot_roster(frame, epoch='b' * 32, own_index=1), (2, 3, 4))
        invalid_fields = ({'ship_indices': indices} for indices in
                          ([1], [3, 2], [2, 2], [True], [200001], [2, 3, 4, 5]))
        for fields in (*invalid_fields, {'epoch': 'c' * 32}, {'x': 0}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                validate_pilot_roster(dict(frame, **fields), epoch='b' * 32, own_index=1)

    def test_initial_bind_only_identifies_empty_transport_disconnect_for_legacy_retry(self):
        source = SimpleNamespace(registry=(self.second['epoch'], self.second['index']),
                                 poll=Mock(return_value=None))
        cases = ((b'', ConnectionError, True), (b'{"kind":', ConnectionError, False),
                 (b'{"kind":"motion_bound"}\n', ValueError, False))
        for response, error, disconnected in cases:
            with self.subTest(response=response), socket.socket() as listener:
                listener.bind(('127.0.0.1', 0))
                listener.listen()
                client = CompanyMotionClient(listener.getsockname()[1], self.second, source, Mock(),
                                             cockpit_playback_limit=3, on_transport_lost=Mock(),
                                             on_pilot_roster=Mock())
                self.addCleanup(client.close)
                with listener.accept()[0] as server:
                    server.settimeout(1)
                    client.poll()
                    self.assertTrue(server.recv(4096).endswith(b'\n'))
                    server.sendall(response)
                    server.shutdown(socket.SHUT_WR)
                    with self.assertRaises(error):
                        for _ in range(2):
                            client.poll()
                    self.assertIs(client.disconnected_before_bind, disconnected)

    def test_latest_visible_sample_waits_for_previous_receipt(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        viewer, stream = self.bind(self.second)
        self.view(viewer, [1, 2])
        self.publish(source, self.first, 1)
        self.service.poll()
        first = json.loads(stream.readline())
        self.assertEqual(first['sample']['index'], 1)
        self.assertEqual(first['view_id'], 1)
        for seq in range(2, 21):
            self.publish(source, self.first, seq, velocity={'x': 10, 'y': 0, 'z': 0})
        self.send(viewer, {'kind': 'motion_received', 'window': 1, 'view_id': 1, 'index': 1,
                           'generation': self.first['generation'], 'sequence': 1})
        latest = json.loads(stream.readline())['sample']
        self.assertEqual((latest['sequence'], latest['real_velocity']['x']), (20, 10))
        self.assertEqual(self.service.accepted_samples, 20)
        self.publish(source, self.first, 21, sector='sector_b')
        self.service.poll()
        self.assertEqual(json.loads(stream.readline())['kind'], 'motion_end')
        self.service.revoke(2)
        traffic = self.service.participant_traffic()
        publisher, = traffic['active']
        observer, = traffic['recently_closed']
        self.assertEqual((publisher['ship_index'], publisher['channel_bindings'],
                          publisher['samples_accepted'], publisher['samples_with_velocity'],
                          publisher['last_source_sequence']), (1, 1, 21, 19, 21))
        self.assertEqual((observer['ship_index'], observer['view_updates'],
                          observer['nonempty_view_updates'], observer['snapshot_receipts'],
                          observer['last_received_ship_index']), (2, 1, 1, 1, 1))
        self.assertEqual((observer['samples_accepted'], publisher['snapshot_receipts']), (0, 0))
        self.assertEqual(traffic['older_grants_omitted'], 0)
        self.assertNotIn(self.second['ticket'], json.dumps(traffic))
        self.assertNotIn(self.first['generation'], json.dumps(traffic))

    def test_source_movement_measurements_exclude_unrelated_positions(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)

        def record(sequence, sector, x, y, velocity=None):
            sample = self.sample(self.first, sequence, sector, velocity)
            sample.update(x=x, y=y)
            self.send(source, {'kind': 'motion_sample', 'window': self.service.window, 'sample': sample})
            return self.service.participant_traffic()['active'][0]

        zero_velocity = {'x': 0, 'y': 0, 'z': 0}
        with patch('authority.company_motion_service.time.monotonic', return_value=10):
            first = record(1, 'sector_a', 0, 0)
            self.assertEqual(first['last_accepted_position'],
                             dict(sector_macro='sector_a', x=0, y=0, z=0, window=1))
            self.assertIsNone(first['max_source_step_metres'])
            self.assertIsNone(first['max_reported_speed_mps'])
            stationary = record(2, 'sector_a', 0, 0, zero_velocity)
            self.assertEqual(stationary['max_source_step_metres'], 0)
            self.assertEqual(stationary['max_reported_speed_mps'], 0)
            record(3, 'sector_a', 3, 4, {'x': 2, 'y': 3, 'z': 6})
            record(4, 'sector_b', 2000, 0)

        with patch('authority.company_motion_service.time.monotonic', return_value=10 + MAX_SAMPLE_AGE + 1):
            record(5, 'sector_b', 4000, 0)
            self.service.set_running(False)
            self.service.set_running(True)
            prior = self.service.participant_traffic()['active'][0]
            self.assertEqual(prior['last_accepted_position'],
                             dict(sector_macro='sector_b', x=4000, y=0, z=0, window=1))
            prior['last_accepted_position']['x'] = -1
            self.assertEqual(self.service.participant_traffic()['active'][0]['last_accepted_position']['x'], 4000)
            final = record(6, 'sector_b', 6000, 20)
        self.assertEqual(final['samples_accepted'], 6)
        self.assertEqual(final['max_source_step_metres'], 5)
        self.assertEqual(final['max_reported_speed_mps'], 7)
        self.assertEqual(final['last_accepted_position'],
                         dict(sector_macro='sector_b', x=6000, y=20, z=0, window=3))
        self.service.transport_lost(1)
        departed = self.service.participant_traffic()['recently_closed']
        self.assertEqual(departed, [final])
        departed[0]['last_accepted_position']['x'] = -1
        self.service.admit(3, 'd' * 32, 1, 'sector_b', 'a' * 32, 'f' * 32)
        traffic = self.service.participant_traffic()
        replacement = next(row for row in traffic['active'] if row['ship_index'] == 1)
        self.assertIsNone(replacement['last_accepted_position'])
        self.assertEqual(traffic['recently_closed'], [final])

    def test_unobserved_sector_and_stale_window_are_fenced(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        viewer, stream = self.bind(self.second)
        self.view(viewer, [1], sector='sector_b')
        self.publish(source, self.first, 1)
        self.service.set_running(False)
        self.service.poll()
        self.assertEqual(json.loads(stream.readline()), {'kind': 'motion_state', 'window': 2, 'running': False})
        self.service.set_running(True)
        self.service.poll()
        self.assertEqual(json.loads(stream.readline())['window'], 3)
        self.send(source, {'kind': 'motion_sample', 'window': 1, 'sample': self.sample(self.first, 2)})
        self.assertEqual(self.service.accepted_samples, 1)
        self.publish(source, self.first, 3, sector='sector_b')
        self.view(viewer, [1], sector='sector_b')
        self.assertEqual(json.loads(stream.readline())['sample']['sequence'], 3)

    def test_only_one_socket_and_the_selected_ship_can_use_a_grant(self):
        self.service.set_running(True)
        source, stream = self.bind(self.first)
        duplicate, duplicate_stream = self.open()
        self.send(duplicate, {'kind': 'bind_motion', 'ticket': self.first['ticket']})
        self.assertEqual(duplicate_stream.readline(), b'')
        self.publish(source, self.second, 1)
        self.assertEqual(stream.readline(), b'')
        self.assertEqual(self.service.accepted_samples, 0)
        rebound, rebound_stream = self.bind(self.first)
        self.service.revoke(1)
        self.assertEqual(rebound_stream.readline(), b'')
        late, late_stream = self.open()
        self.send(late, {'kind': 'bind_motion', 'ticket': self.first['ticket']})
        self.assertEqual(late_stream.readline(), b'')

    def test_traffic_retains_active_grants_and_only_a_bounded_departure_history(self):
        self.service.revoke(2)
        for index in range(3, MAX_PEERS + 5):
            self.grant(index)
            self.service.transport_lost(index)
        traffic = self.service.participant_traffic()
        self.assertEqual([row['ship_index'] for row in traffic['active']], [1])
        self.assertEqual(len(traffic['recently_closed']), MAX_PEERS)
        self.assertEqual(traffic['older_grants_omitted'], 3)
        self.assertEqual(traffic['recently_closed'][-1]['channel_bindings'], 0)

    def test_outdated_last_position_expires_without_reporting_an_unseen_ship(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        viewer, stream = self.bind(self.second)
        self.view(viewer, [1], sector='sector_a')
        with patch('authority.company_motion_service.time.monotonic', return_value=100.0):
            self.publish(source, self.first, 1)
            self.service.poll()
            self.assertEqual(json.loads(stream.readline())['sample']['sequence'], 1)
        with patch('authority.company_motion_service.time.monotonic', return_value=105.0):
            self.service.poll()
            end = json.loads(stream.readline())
            self.assertEqual((end['kind'], end['index'], end['view_id']), ('motion_end', 1, 1))
            self.view(viewer, [1], sector='sector_b', view_id=2)
            self.service.revoke(1)
            self.service.set_running(False)
            self.service.poll()
            self.assertEqual(json.loads(stream.readline())['kind'], 'motion_state')

    def test_opt_in_route_survives_stale_pose_until_view_or_revoke(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        third = self.grant(3)
        viewers = [self.bind(grant, loss_notifications=True, trial_index=1)
                   for grant in (self.second, third)]
        for viewer, _ in viewers:
            self.view(viewer, [1])
        clock_path = 'authority.company_motion_service.time.monotonic'
        with patch(clock_path, return_value=100):
            self.publish(source, self.first, 1)
            for _, stream in viewers:
                self.assertEqual(json.loads(stream.readline())['sample']['sequence'], 1)
        with patch(clock_path, return_value=103):
            self.service.poll()
            for _, stream in viewers:
                self.assertEqual(json.loads(stream.readline())['kind'], 'motion_hidden')
            self.view(viewers[0][0], [], view_id=2)
        self.assertIsNone(self.service._grants[2].trial_route)
        with patch(clock_path, return_value=200):
            self.service.poll()
            self.assertIsNotNone(self.service._grants[3].trial_route)
            self.service.revoke(1)
            self.service.set_running(False)
            self.service.poll()
        self.assertEqual(json.loads(viewers[0][1].readline())['kind'], 'motion_state')
        self.assertEqual(json.loads(viewers[1][1].readline())['kind'], 'motion_end')
        self.assertEqual(json.loads(viewers[1][1].readline())['kind'], 'motion_state')
        self.assertIsNone(self.service._grants[3].trial_route)

    def test_protocol_error_before_rebound_publisher_sample_hard_ends_hidden_route(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        viewer, stream = self.bind(self.second, loss_notifications=True, trial_index=1)
        self.view(viewer, [1])
        self.publish(source, self.first, 1)
        self.assertEqual(json.loads(stream.readline())['kind'], 'motion_snapshot')

        source.shutdown(socket.SHUT_RDWR)
        self.service.poll()
        self.assertEqual(json.loads(stream.readline())['kind'], 'motion_hidden')
        rebound, rebound_stream = self.bind(self.first)
        self.send(rebound, {'kind': 'motion_sample', 'window': self.service.window, 'sample': {}})
        self.assertEqual(rebound_stream.readline(), b'')
        self.service.poll()
        self.assertEqual(json.loads(stream.readline())['kind'], 'motion_end')
        self.assertIsNone(self.service._grants[2].trial_route)

    def test_control_transport_loss_removes_authority_and_regrant_ends_trial_route(self):
        self.service.set_running(True)
        source, source_stream = self.bind(self.first)
        trial, trial_stream = self.bind(self.second, loss_notifications=True, trial_index=1)
        legacy, legacy_stream = self.bind(self.grant(3))
        self.view(trial, [1])
        self.view(legacy, [1])
        self.publish(source, self.first, 1)
        self.assertEqual(json.loads(source_stream.readline())['kind'], 'motion_sampled')
        for stream in (trial_stream, legacy_stream):
            self.assertEqual(json.loads(stream.readline())['kind'], 'motion_snapshot')

        self.service.transport_lost(1)
        self.service.poll()
        self.assertEqual(source_stream.readline(), b'')
        self.assertNotIn(1, self.service._grants)
        stale, stale_stream = self.open()
        self.send(stale, {'kind': 'bind_motion', 'ticket': self.first['ticket']})
        self.assertEqual(stale_stream.readline(), b'')
        self.assertEqual(json.loads(trial_stream.readline())['kind'], 'motion_hidden')
        self.assertEqual(json.loads(legacy_stream.readline())['kind'], 'motion_end')
        self.assertIsNotNone(self.service._grants[2].trial_route)

        replacement = self.grant(1)
        self.assertNotEqual(replacement['generation'], self.first['generation'])
        self.service.poll()
        self.assertEqual(json.loads(trial_stream.readline())['kind'], 'motion_end')
        self.assertIsNone(self.service._grants[2].trial_route)
        self.assertEqual(self.service.accepted_samples, 1)

    def test_revoke_after_resume_verdict_but_before_view_still_prioritizes_hard_end(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        viewer, stream = self.bind(self.second, loss_notifications=True, trial_index=1)
        self.view(viewer, [1])
        self.publish(source, self.first, 1)
        self.assertEqual(json.loads(stream.readline())['kind'], 'motion_snapshot')
        viewer.shutdown(socket.SHUT_RDWR)
        self.service.poll()
        resumed, reply = self.open()
        self.send(resumed, {'kind': 'bind_motion', 'ticket': self.second['ticket'], 'loss_notifications': True,
                            'trial_index': 1, 'resume_route': [1, self.first['generation'], 'sector_a']})
        self.assertIs(json.loads(reply.readline())['resume_valid'], True)
        self.service.revoke(1)
        self.view(resumed, [1])
        self.assertEqual(json.loads(reply.readline())['kind'], 'motion_end')

    def test_control_loss_resume_is_scoped_to_the_prior_observer_and_ends_on_regrant(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        viewer, stream = self.bind(self.second, loss_notifications=True, trial_index=1)
        self.view(viewer, [1])
        self.publish(source, self.first, 1)
        self.assertEqual(json.loads(stream.readline())['kind'], 'motion_snapshot')
        viewer.shutdown(socket.SHUT_RDWR)
        self.service.poll()
        self.service.transport_lost(1)

        claim = [1, self.first['generation'], 'sector_a']
        for grant, expected in ((self.grant(3), False), (self.second, True)):
            resumed, reply = self.open()
            self.send(resumed, {'kind': 'bind_motion', 'ticket': grant['ticket'], 'loss_notifications': True,
                                'trial_index': 1, 'resume_route': claim})
            self.assertIs(json.loads(reply.readline())['resume_valid'], expected)
            self.view(resumed, [1])
        self.grant(1)
        self.service.poll()
        end = json.loads(reply.readline())
        self.assertEqual((end['kind'], end['generation']), ('motion_end', self.first['generation']))

    def test_clock_change_before_binding_sends_only_current_bound_state(self):
        connection, stream = self.open()
        self.service.poll()
        self.service.set_running(True)
        self.send(connection, {'kind': 'bind_motion', 'ticket': self.first['ticket']})
        self.assertEqual(json.loads(stream.readline()), {
            'kind': 'motion_bound', 'window': 1, 'running': True, 'last_sequence': 0,
        })

    def test_application_is_latest_per_ship_without_starving_the_waiting_ship(self):
        self.service.set_running(True)
        fast, fast_stream = self.bind(self.first)
        slow, _ = self.bind(self.second)
        self.publish(fast, self.first, 1)
        self.publish(slow, self.second, 1)
        velocity = {'x': 10, 'y': 0, 'z': 0}
        for sequence in range(2, 5):
            self.publish(fast, self.first, sequence, velocity=velocity)
        for sequence in range(1, 5):
            # TCP acknowledgement requires no application consumer at all.
            self.assertEqual(json.loads(fast_stream.readline()), {
                'kind': 'motion_sampled', 'window': 1, 'sequence': sequence,
            })
        first, = self.service.take_application_batch()
        self.assertEqual((first.handle, first.window, first.sample),
                         (1, 1, self.sample(self.first, 4, velocity=velocity)))
        first.sample['real_velocity']['x'] = -50
        self.assertEqual(first.sample['real_velocity'], velocity)
        self.assertTrue(self.service.is_application_current(first))
        self.publish(fast, self.first, 5, velocity=velocity)
        self.publish(fast, self.first, 6, velocity=velocity)
        second, = self.service.take_application_batch()
        self.assertEqual((second.index, second.sample['sequence']), (2, 1))
        self.assertFalse(self.service.is_application_current(first))
        latest, = self.service.take_application_batch()
        self.assertEqual((latest.index, latest.sample['sequence']), (1, 6))
        self.assertEqual(self.service.take_application_batch(), ())

    def test_stationary_successor_replaces_only_the_expired_running_batch_entry(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        other, _ = self.bind(self.second)
        zero = dict.fromkeys(('x', 'y', 'z'), 0)
        promote = self.service.promote_stationary_successor
        with patch('authority.company_motion_service.time.monotonic', return_value=100.0) as clock:
            self.publish(source, self.first, 1, x=10)
            self.publish(source, self.first, 2, x=10, velocity=zero)
            clock.return_value = 101.0
            self.publish(other, self.second, 1)
            original, unrelated = self.service.take_application_batch(2)
            clock.return_value = 102.0
            self.publish(source, self.first, 3, x=10, velocity=zero)
            self.assertIsNone(promote(original))

            clock.return_value = 103.0
            self.publish(source, self.first, 4, x=10, velocity=zero)
            self.assertIsNone(promote(replace(original)))
            successor = promote(original)
            self.assertEqual((successor.sample['sequence'], successor.accepted_at), (4, 103.0))
            self.assertTrue(self.service.is_application_current(successor))
            self.assertTrue(self.service.is_application_current(unrelated))
            self.assertFalse(self.service.is_application_current(original))
            self.assertIsNone(promote(original))
            self.assertEqual(self.service.take_application_batch(), ())

    def test_stationary_successor_fences_discontinuities(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        zero = dict.fromkeys(('x', 'y', 'z'), 0)
        promote = self.service.promote_stationary_successor
        cases = {
            'away and back': (2.0, {'x': 11, 'velocity': zero}, {}),
            'moving at same position': (2.0, {'x': 10, 'velocity': {**zero, 'y': 1}}, {}),
            'no native velocity': (2.0, {'x': 10}, {}),
            'three-second arrival gap': (3.0, {'x': 10, 'velocity': zero}, {}),
            'three-second capture gap': (2.0, {'x': 10, 'velocity': zero}, {'capture_gap': 3.0}),
            'sector round trip': (2.0, {'x': 10, 'sector': 'sector_b'}, {'sector_round_trip': True}),
            'motion peer lost and rebound': (2.0, {'x': 10}, {'rebind': True}),
            'motion peer lost with fresh pending': (2.0, {'x': 10, 'velocity': zero}, {'disconnect': True}),
            'control grant lost': (2.0, {'x': 10, 'velocity': zero}, {'revoke': True}),
        }
        with patch('authority.company_motion_service.time.monotonic', return_value=100.0) as clock:
            for case_index, (case, (delta, interim, options)) in enumerate(cases.items()):
                with self.subTest(case=case):
                    self.service.set_running(False)
                    self.service.set_running(True)
                    t = 100.0 + case_index * 10
                    sequence = 10 * case_index + 1
                    clock.return_value = t
                    self.publish(source, self.first, sequence, x=10)
                    self.publish(source, self.first, sequence + 1, x=10, velocity=zero)
                    original, = self.service.take_application_batch()
                    clock.return_value = t + delta
                    if options.get('rebind'):
                        source.shutdown(socket.SHUT_RDWR)
                        self.service.poll()
                        source, _ = self.bind(self.first)
                    capture_gap = options.get('capture_gap', 1.0)
                    capture = sequence + 1 + capture_gap
                    self.publish(source, self.first, sequence + 2, capture_time=capture, **interim)
                    clock.return_value = t + 3.5
                    if options.get('sector_round_trip'):
                        self.publish(source, self.first, sequence + 3, x=10, capture_time=capture + 1)
                    self.publish(source, self.first, sequence + 4, x=10, velocity=zero, capture_time=capture + 2)
                    if options.get('revoke'):
                        self.service.transport_lost(1)
                    if options.get('disconnect'):
                        source.shutdown(socket.SHUT_RDWR)
                        self.service.poll()
                    self.assertIsNone(promote(original))
                    pending, = self.service.take_application_batch()
                    self.assertEqual(pending.sample['sequence'], sequence + 4)
                    if options.get('disconnect'):
                        source, _ = self.bind(self.first)

    def test_stationary_successor_fences_late_movement_in_accepted_flight_trail(self):
        self.service.close()
        self.service = CompanyMotionService(flight_trail_trial=True)
        self.addCleanup(self.service.close)
        self.first = self.grant(1)
        self.service.set_running(True)
        source, _ = self.bind(self.first, flight_trail=True)
        zero = dict.fromkeys(('x', 'y', 'z'), 0)
        with patch('authority.company_motion_service.time.monotonic', return_value=100.0) as clock:
            self.publish(source, self.first, 1, x=10)
            self.publish(source, self.first, 2, x=10, velocity=zero)
            original, = self.service.take_application_batch()
            clock.return_value = 102.0
            self.publish(source, self.first, 4, x=10, velocity=zero, capture_time=2.75)
            clock.return_value = 103.0
            self.send(source, {'kind': 'motion_sample', 'window': self.service.window,
                              'sample': self.sample(self.first, 5, x=10, velocity=zero, capture_time=3.0),
                              'trail': [[3, 1.5, 2.5, 11, 100, 0, 1, 0, 0],
                                        [4, 2.0, 2.75, 10, 100, 0, 0, 0, 0]]})
            self.assertIsNone(self.service.promote_stationary_successor(original))
            pending, = self.service.take_application_batch()
            self.assertEqual(pending.sample['sequence'], 5)

    def test_stationary_successor_requires_fresh_pending_and_live_window(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        zero = dict.fromkeys(('x', 'y', 'z'), 0)
        with patch('authority.company_motion_service.time.monotonic', return_value=100.0) as clock:
            self.publish(source, self.first, 1, x=10)
            self.publish(source, self.first, 2, x=10, velocity=zero)
            original, = self.service.take_application_batch()
            clock.return_value = 102.0
            self.publish(source, self.first, 3, x=10, velocity=zero)
            clock.return_value = 105.0
            self.assertIsNone(self.service.promote_stationary_successor(original))
            self.publish(source, self.first, 4, x=10, velocity=zero)
            frozen, = self.service.freeze_application()
            clock.return_value = 108.0
            self.assertIsNone(self.service.promote_stationary_successor(frozen))

    def test_only_accepted_sector_changes_invalidate_the_inspected_ship(self):
        self.service.set_running(True)
        source, stream = self.bind(self.first)
        other, _ = self.bind(self.second)
        self.publish(source, self.first, 1, sector='sector_b')
        self.publish(other, self.second, 1)
        initial, unrelated = self.service.take_application_batch(2)
        self.assertEqual(initial.sector_revision, 0)
        self.assertEqual(json.loads(stream.readline())['sequence'], 1)

        velocity = {'x': 10, 'y': 0, 'z': 0}
        self.publish(source, self.first, 2, sector='sector_b', velocity=velocity)
        self.assertEqual(json.loads(stream.readline())['sequence'], 2)
        self.assertTrue(self.service.is_application_current(initial))
        self.publish(source, self.first, 3, sector='sector_a', velocity=velocity)
        self.assertEqual(stream.readline(), b'')
        self.assertTrue(self.service.is_application_current(initial))
        self.assertEqual(self.service.accepted_samples, 3)

        source, _ = self.bind(self.first)
        self.publish(source, self.first, 3, sector='sector_a')
        self.assertFalse(self.service.is_application_current(initial, after_inspect=True))
        self.assertEqual(self.application_drops['last_reason'], 'after_inspect_invalidated')
        self.assertTrue(self.service.is_application_current(unrelated))
        self.publish(source, self.first, 4, sector='sector_a', velocity=velocity)
        changed, = self.service.take_application_batch()
        self.assertEqual((changed.sample['sector_macro'], changed.sample['sequence'], changed.sector_revision),
                         ('sector_a', 4, 1))

        self.publish(source, self.first, 5, sector='sector_b')
        self.assertFalse(self.service.is_application_current(changed))
        self.assertFalse(self.service.is_application_current(initial))
        self.service.revoke(1)
        self.assertFalse(self.service.is_application_current(changed))
        latest, = self.service.freeze_application()
        self.assertEqual((latest.sample['sector_macro'], latest.sector_revision), ('sector_b', 2))
        self.assertTrue(self.service.is_application_current(latest))

    def test_sector_revision_continues_across_motion_windows(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        self.publish(source, self.first, 1)
        self.publish(source, self.first, 2, sector='sector_b')
        frozen, = self.service.freeze_application()
        self.assertEqual(frozen.sector_revision, 1)
        self.assertTrue(self.service.is_application_current(frozen))
        self.service.set_running(True)
        self.publish(source, self.first, 3, sector='sector_b')
        resumed, = self.service.take_application_batch()
        self.assertEqual(resumed.sector_revision, 1)
        self.assertFalse(self.service.is_application_current(frozen))
        self.assertTrue(self.service.is_application_current(resumed))

    def test_freeze_checks_the_ship_closest_to_expiry_first(self):
        self.service.set_running(True)
        first, _ = self.bind(self.first)
        second, _ = self.bind(self.second)
        with patch('authority.company_motion_service.time.monotonic', return_value=100.0) as clock:
            self.publish(first, self.first, 1)
            clock.return_value = 100.2
            self.publish(second, self.second, 1)
            clock.return_value = 101.9
            self.publish(first, self.first, 2)
            clock.return_value = 102.5
            frozen = self.service.freeze_application()
            self.assertEqual([(record.index, record.sample['sequence']) for record in frozen], [(2, 1), (1, 2)])

            # In reverse order the second ship would reach its three-second limit during inspection.
            for checked_at, record in zip((102.7, 103.3), frozen, strict=True):
                clock.return_value = checked_at
                self.assertTrue(self.service.is_application_current(record, after_inspect=True))

    def test_freeze_keeps_only_accepted_data_from_the_closed_window(self):
        self.service.set_running(True)
        departed, _ = self.bind(self.first)
        remaining, _ = self.bind(self.second)
        self.publish(departed, self.first, 1)
        self.publish(departed, self.first, 2, sector='sector_b')
        self.publish(remaining, self.second, 1)
        for socket_, grant in ((departed, self.first), (remaining, self.second)):
            socket_.sendall(json.dumps({'kind': 'motion_sample', 'window': 1,
                                        'sample': self.sample(grant, 3)}).encode() + b'\n')
        self.service.revoke(1)
        first, second = self.service.freeze_application()
        self.assertEqual([(record.index, record.sample['sequence'], record.sector_revision)
                          for record in (first, second)], [(1, 2, 1), (2, 1, 0)])
        self.service.poll()
        self.assertEqual(self.service.accepted_samples, 3)
        self.assertFalse(self.service.running)
        self.assertTrue(self.service.is_application_current(first))
        self.assertTrue(self.service.is_application_current(second))
        self.assertEqual(self.service.take_application_batch(), ())
        self.assertEqual(self.service.freeze_application(), ())

        replacement = self.service.admit(3, '3' * 32, 1, 'sector_a', 'a' * 32, 'b' * 32)
        self.assertFalse(self.service.is_application_current(first))
        self.assertTrue(self.service.is_application_current(second))
        self.service.set_running(True)
        self.assertFalse(self.service.is_application_current(second))
        self.assertEqual(self.service.take_application_batch(), ())
        source, stream = self.bind(replacement)
        self.publish(source, replacement, 1)
        current, = self.service.take_application_batch()
        self.assertEqual((current.handle, current.window, current.sample['generation'], current.sector_revision),
                         (3, 3, replacement['generation'], 0))
        self.assertTrue(self.service.is_application_current(current))
        self.assertEqual(json.loads(stream.readline())['sequence'], 1)

    def test_regrant_removes_an_undelivered_retired_sample(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        self.publish(source, self.first, 1)
        self.service.revoke(1)
        self.service.admit(3, '3' * 32, 1, 'sector_a', 'a' * 32, 'b' * 32)
        self.assertEqual(self.service.freeze_application(), ())

    def test_two_accepted_ships_expire_in_the_queue_and_after_inspect(self):
        self.service.set_running(True)
        first, _ = self.bind(self.first)
        second, _ = self.bind(self.second)
        with patch('authority.company_motion_service.time.monotonic', return_value=100.0):
            self.publish(first, self.first, 1)
            self.publish(second, self.second, 7)
            inspected, = self.service.take_application_batch(1)
            self.assertTrue(self.service.is_application_current(inspected, after_inspect=False))
        self.assertEqual(self.service.accepted_samples, 2)
        self.assertEqual(self.application_drops, {'last_reason': None, 'by_reason': {}})
        with patch('authority.company_motion_service.time.monotonic', return_value=100.0 + MAX_SAMPLE_AGE):
            self.assertFalse(self.service.is_application_current(inspected, after_inspect=True))
            self.assertEqual(self.service.freeze_application(), ())
            self.assertEqual(self.service.freeze_application(), ())
        self.assertEqual(self.application_drops['last_reason'], 'queued_expired')
        self.assertEqual(self.application_drops['by_reason'], {
            'after_inspect_expired': {'count': 1, 'last_ship_index': 1, 'last_sequence': 1,
                                      'last_age_seconds': MAX_SAMPLE_AGE},
            'queued_expired': {'count': 1, 'last_ship_index': 2, 'last_sequence': 7,
                               'last_age_seconds': MAX_SAMPLE_AGE},
        })

    def test_reassignment_invalidates_the_inspected_ship_and_queued_successor(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        with patch('authority.company_motion_service.time.monotonic', return_value=100.0):
            self.publish(source, self.first, 1)
            inspected, = self.service.take_application_batch()
            self.publish(source, self.first, 2)
            self.service.revoke(1)
            self.assertTrue(self.service.is_application_current(inspected, after_inspect=False))
        with patch('authority.company_motion_service.time.monotonic', return_value=100.5):
            self.service.admit(3, '3' * 32, 1, 'sector_a', 'a' * 32, 'b' * 32)
            self.assertFalse(self.service.is_application_current(inspected, after_inspect=True))
        self.assertEqual(self.application_drops['last_reason'], 'after_inspect_invalidated')
        self.assertEqual(self.application_drops['by_reason'], {
            'queued_reassigned': {'count': 1, 'last_ship_index': 1, 'last_sequence': 2,
                                  'last_age_seconds': .5},
            'after_inspect_invalidated': {'count': 1, 'last_ship_index': 1, 'last_sequence': 1,
                                          'last_age_seconds': .5},
        })

    def test_old_data_expires_with_server_age_including_frozen_batch(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        with patch('authority.company_motion_service.time.monotonic', return_value=100.0):
            self.publish(source, self.first, 1)
            record, = self.service.take_application_batch()
            self.publish(source, self.first, 2)
        with patch('authority.company_motion_service.time.monotonic', return_value=100.0 + MAX_SAMPLE_AGE):
            self.assertFalse(self.service.is_application_current(record))
            self.assertEqual(self.service.freeze_application(), ())

    def test_reconnect_cannot_reinsert_a_regressed_capture_clock(self):
        self.service.set_running(True)
        source, _ = self.bind(self.first)
        self.publish(source, self.first, 4)
        source.shutdown(socket.SHUT_RDWR)
        self.service.poll()
        reconnect, replies = self.bind(self.first)
        stale = self.sample(self.first, 5)
        stale['capture_time'] = 2.0
        self.send(reconnect, {'kind': 'motion_sample', 'window': 1, 'sample': stale})
        self.assertEqual(replies.readline(), b'')
        self.assertEqual(self.service.accepted_samples, 1)
        accepted, = self.service.take_application_batch()
        self.assertEqual(accepted.sample['sequence'], 4)

    def test_departed_grants_cannot_grow_the_application_queue(self):
        self.service.set_running(True)
        for index in range(3, MAX_PEERS + 6):
            grant = self.grant(index)
            source, _ = self.bind(grant)
            self.publish(source, grant, 1)
            self.service.revoke(index)
        active, _ = self.bind(self.first)
        self.publish(active, self.first, 1)
        batch = self.service.freeze_application()
        self.assertEqual(len(batch), MAX_PEERS)
        self.assertEqual(batch[-1].index, 1)
        self.assertEqual(batch[0].index, 7)


class MotionSourceBackpressureTests(unittest.TestCase):
    def setUp(self):
        self.server = CompanyMotionService()
        self.addCleanup(self.server.close)
        self.server.set_running(True)
        self.grant = self.server.admit(1, 'a' * 32, 1, 'sector_a', 'b' * 32, 'c' * 32)
        self.source = SimpleNamespace(registry=(self.grant['epoch'], 1), local_generation='d' * 32,
                                      poll=Mock(return_value=None))
        self.client = CompanyMotionClient(self.server.port, self.grant, self.source, lambda _: True)
        self.addCleanup(self.client.close)
        self.client.poll()
        self.server.poll()
        self.client.poll()

    def queue_sample(self, sequence, sector='sector_a'):
        self.source.poll.return_value = dict(version=3, epoch=self.grant['epoch'], index=1,
                                             generation=self.source.local_generation, sequence=sequence,
                                             sector_macro=sector, source_time=sequence, capture_time=sequence,
                                             x=1, y=0, z=0, real_velocity={'x': 10, 'y': 0, 'z': 0})

    def block_sample(self, *, first_bytes=0):
        connection = self.client._connection
        wire = Mock(wraps=connection)

        def send(payload):
            nonlocal first_bytes
            if first_bytes:
                prefix = payload[:first_bytes]
                first_bytes = 0
                return connection.send(prefix)
            raise BlockingIOError

        wire.send.side_effect = send
        with patch.object(self.client, '_connection', wire):
            self.client.poll()
        self.assertTrue(wire.send.called)

    def settle(self):
        self.server.poll()
        self.client.poll()
        return self.client.stats()['last_acknowledged_sample']

    def test_unsent_source_sample_is_replaced_and_new_baselines_are_rate_less(self):
        self.queue_sample(1)
        self.block_sample()
        self.queue_sample(2)
        self.client.poll()
        acknowledged = self.settle()
        self.assertEqual((acknowledged['sequence'], acknowledged['real_velocity']), (2, None))
        self.assertEqual(self.client._acked_native_generation, self.source.local_generation)

        self.queue_sample(3, 'sector_b')
        self.block_sample()
        self.queue_sample(4, 'sector_b')
        self.client.poll()
        acknowledged = self.settle()
        self.assertEqual((acknowledged['sequence'], acknowledged['real_velocity']), (4, None))

    def test_local_gap_drops_a_pose_that_never_entered_tcp(self):
        self.queue_sample(1)
        self.client.poll()
        self.settle()
        self.queue_sample(2)
        self.block_sample()
        self.source.poll.return_value = None
        self.source.motion_gap_count = 1
        self.client.poll()
        self.assertEqual(self.settle()['sequence'], 1)
        self.assertEqual(self.server.accepted_samples, 1)
        self.assertIsNone(self.client._acked_native_generation)

    def test_gap_preserves_partial_frame_but_restarts_velocity_on_latest_same_sector_pose(self):
        self.queue_sample(1)
        self.block_sample(first_bytes=12)
        self.queue_sample(2)
        self.client.poll()
        # A local gap and the first post-gap point can share a UDP drain.
        # Another point can replace that one while the old receipt is due.
        self.source.motion_gap_count = 1
        self.queue_sample(3)
        self.client.poll()
        self.queue_sample(4)
        self.client.poll()
        self.assertEqual(self.settle()['sequence'], 1)
        self.assertIsNone(self.client._acked_native_generation)
        fresh = self.settle()
        self.assertEqual((fresh['sequence'], fresh['real_velocity']), (4, None))
        self.assertEqual(self.client._acked_native_generation, self.source.local_generation)
        self.queue_sample(5)
        self.client.poll()
        self.assertEqual(self.settle()['real_velocity'], {'x': 10, 'y': 0, 'z': 0})

    def test_pause_discards_a_sample_with_no_written_bytes(self):
        self.queue_sample(1)
        self.block_sample()
        self.source.poll.return_value = None

        self.server.set_running(False)
        self.server.poll()
        wire = Mock(wraps=self.client._connection)
        with patch.object(self.client, '_connection', wire):
            self.client.poll()
        wire.send.assert_not_called()

        self.server.set_running(True)
        self.server.poll()
        self.client.poll()
        self.queue_sample(2)
        self.client.poll()
        acknowledged = self.settle()
        self.assertEqual((acknowledged['sequence'], acknowledged['real_velocity']), (2, None))

    def test_transport_trace_pairs_only_committed_newest_samples(self):
        source_trace = MotionTransportTrace()
        provider_trace = MotionTransportTrace()
        observer_trace = MotionTransportTrace()
        self.client._transport_trace = source_trace
        self.server._transport_trace = provider_trace
        viewer_grant = self.server.admit(2, 'e' * 32, 2, 'sector_a', 'b' * 32, self.grant['epoch'])
        viewer_source = SimpleNamespace(registry=(viewer_grant['epoch'], 2), local_generation='a' * 32,
                                        poll=lambda _: None)
        observe = Mock()
        viewer = CompanyMotionClient(self.server.port, viewer_grant, viewer_source, lambda _: True,
                                     on_snapshot=observe, on_end=Mock(), transport_trace=observer_trace)
        self.addCleanup(viewer.close)
        viewer.poll()
        self.server.poll()
        viewer.poll()
        viewer.set_views([{'sector_macro': 'sector_a', 'indices': [1]}])
        viewer.poll()
        self.server.poll()

        self.queue_sample(1)
        self.block_sample()
        self.queue_sample(2)
        self.client.poll()
        write = self.server._write

        def write_with_backpressure(peer):
            if peer.grant is self.server._grants[2]:
                with patch.object(peer, 'connection', SimpleNamespace(send=Mock(side_effect=BlockingIOError))):
                    return write(peer)
            return write(peer)

        with patch.object(self.server, '_write', side_effect=write_with_backpressure):
            self.assertEqual(self.settle()['sequence'], 2)
        self.queue_sample(3)
        self.client.poll()
        self.assertEqual(self.settle()['sequence'], 3)
        viewer.poll()
        self.assertEqual(observe.call_count, 1)
        self.assertEqual(observe.call_args.args[0]['sequence'], 3)

        records = source_trace.rows() + provider_trace.rows() + observer_trace.rows()
        self.assertEqual([(row['stage'], row['sequence']) for row in records], [
            ('source_selected', 1), ('source_selected', 2), ('source_write_started', 2),
            ('source_selected', 3), ('source_write_started', 3),
            ('provider_accepted', 2), ('provider_accepted', 3), ('provider_write_started', 3),
            ('observer_decoded', 3),
        ])
        for row in records:
            self.assertEqual((row['window'], row['generation'], row['index'], row['source_capture_s']),
                             (self.server.window, self.grant['generation'], 1, row['sequence']))
            self.assertEqual(set(row), {'stage', 'monotonic_s', 'window', 'generation', 'index', 'sequence',
                                        'source_capture_s', 'observer_index'})
        complete = [row for row in records if row['sequence'] == 3]
        timestamps = [row['monotonic_s'] for row in complete]
        self.assertEqual(timestamps, sorted(timestamps))
        self.assertEqual([row['observer_index'] for row in complete], [None, None, None, 2, 2])

    def test_partial_source_sample_finishes_and_is_acknowledged_before_next_sample(self):
        trace = MotionTransportTrace()
        self.client._transport_trace = trace
        self.queue_sample(1)
        self.block_sample(first_bytes=12)
        self.queue_sample(2)
        self.client.poll()

        acknowledged = self.settle()
        self.assertEqual((acknowledged['sequence'], acknowledged['real_velocity']), (1, None))
        acknowledged = self.settle()
        self.assertEqual((acknowledged['sequence'], acknowledged['real_velocity']), (2, {'x': 10, 'y': 0, 'z': 0}))
        self.assertEqual([row['sequence'] for row in trace.rows() if row['stage'] == 'source_write_started'], [1, 2])

    def test_transport_trace_retains_bounded_suffix_and_reports_overwrite(self):
        trace = MotionTransportTrace(capacity=2)
        for sequence in (1, 2, 3):
            trace.record('source_selected', dict(self.grant, sequence=sequence, capture_time=1), self.server.window)
        self.assertEqual(trace.overwritten, 1)
        self.assertEqual([row['sequence'] for row in trace.rows()], [2, 3])


class RadarContactTransportFixture(unittest.TestCase):
    server_options = {}
    visit_start = False

    def setUp(self):
        from authority.company_npc_measurement import native_capture_now

        self.scope_time = native_capture_now
        self.epoch = 'a' * 32
        self.server = CompanyMotionService(radar_contact_trial=True, **self.server_options)
        self.server.set_running(True)
        self.addCleanup(self.server.close)
        self.scope = None
        self.result = []
        self.rosters = []
        self.observer, self.own, self.own_grant = self.connect(1, observing=True)
        self.target, self.remote, self.remote_grant = self.connect(2)
        self.pump()
        self.assertEqual(self.rosters[-1], (2,))

    def connect(self, index, *, observing=False):
        grant = self.server.admit(index, f'{index:032x}', index, 'sector_a', 'b' * 32, self.epoch)
        samples = []
        source = SimpleNamespace(registry=(self.epoch, index), local_generation=f'{index:032x}',
                                 samples=samples, poll=lambda _: samples.pop(0) if samples else None)
        opts = dict(cockpit_playback_limit=3, on_transport_lost=lambda *_: None,
                    on_pilot_roster=self.rosters.append, radar_contact_scope=lambda: self.scope,
                    on_radar_contact=self.result.append) if observing else {}
        if observing and self.visit_start:
            opts.update(on_route_reset=Mock(), radar_visit_start=True)
        client = CompanyMotionClient(self.server.port, grant, source, lambda _: True, **opts)
        self.addCleanup(client.close)
        return client, source, grant

    def pump(self):
        for _ in range(5):
            self.server.poll()
            self.observer.poll()
            self.target.poll()

    def source_sample(self, source, sequence, sector, x):
        return dict(version=3, epoch=self.epoch, generation=source.local_generation, index=source.registry[1],
                    sequence=sequence, source_time=sequence, capture_time=sequence,
                    sector_macro=sector, x=x, y=0, z=0, real_velocity=None)

    def native_pose(self, source, sequence, sector, x, *, confirm=True, radius=40000):
        source.samples.append(self.source_sample(source, sequence, sector, x))
        self.pump()
        accepted, = self.server.take_application_batch()
        self.assertEqual((accepted.index, accepted.sample['sequence']), (source.registry[1], sequence))
        if confirm:
            self.confirm(accepted, x, radius)
        return accepted

    def confirm(self, accepted, x, radius):
        self.server.record_confirmed_radar_pose(accepted, position=(x, 0, 0),
                                                code='BBS-493' if accepted.index == 2 else 'XNA-002',
                                                radar_range_m=radius, native_read_at=time.monotonic())

    def request(self, *, sector='sector_a', radius=40000, revision=1):
        self.scope = (sector, radius, self.scope_time(), revision)
        self.assertTrue(self.observer.request_radar_contact(2))
        self.assertFalse(self.observer.request_radar_contact(2))
        self.observer.poll()  # TCP query sent; provider has not processed it yet.


class RadarContactTransportTests(RadarContactTransportFixture):
    def test_unnegotiated_visit_start_cannot_reach_the_cockpit(self):
        self.native_pose(self.own, 1, 'sector_a', 0)
        self.request()
        contact = dict(index=2, code='BBS-493', generation=self.remote_grant['generation'],
                       sector_macro='sector_a', sector_revision=1, sequence=3, visit_start_sequence=2, x=1, y=0, z=0)
        with self.assertRaisesRegex(ValueError, 'negotiated sector visit'):
            self.observer._receive_radar_contact(dict(kind='radar_contact_result', window=self.server.window,
                                                      request_id=1, contact=contact))
        self.assertFalse(self.result)

    def test_local_gap_retires_inflight_radar_query_until_fresh_pose_ack(self):
        self.native_pose(self.own, 1, 'sector_a', 0)
        self.native_pose(self.remote, 1, 'sector_b', 100)
        self.native_pose(self.remote, 2, 'sector_a', 100)
        self.request()
        self.own.motion_gap_count = 1
        self.pump()
        self.assertFalse(self.result)
        self.assertFalse(self.observer.request_radar_contact(2))
        self.native_pose(self.own, 2, 'sector_a', 0)
        self.request(revision=2)
        self.pump()
        self.assertEqual([contact['index'] for contact in self.result], [2])

    def test_opt_in_contact_requires_native_target_arrival_and_never_opens_a_view(self):
        self.native_pose(self.own, 1, 'sector_a', 0)
        self.native_pose(self.remote, 1, 'sector_b', 100)
        self.request()
        self.pump()
        self.assertFalse(self.result)

        accepted = self.native_pose(self.remote, 2, 'sector_a', 100, confirm=False)
        self.request()
        self.pump()
        self.assertFalse(self.result)
        self.confirm(accepted, 100, 40000)
        self.request()
        self.pump()
        self.assertEqual(self.result, [dict(index=2, code='BBS-493', generation=self.remote_grant['generation'],
                                            sector_macro='sector_a', sector_revision=1, sequence=2, x=100, y=0, z=0)])
        self.assertEqual(self.observer.stats()['snapshots_received'], 0)
        self.assertEqual(self.server.participant_traffic()['active'][0]['view_updates'], 0)

        self.native_pose(self.remote, 3, 'sector_b', 100)
        self.native_pose(self.remote, 4, 'sector_a', 100)
        self.request()
        self.pump()
        self.assertEqual([item['sector_revision'] for item in self.result], [1, 3])

    def test_radius_bounds_and_rechecks_local_scope_before_delivery(self):
        self.native_pose(self.own, 1, 'sector_a', 0, radius=400)
        self.native_pose(self.remote, 1, 'sector_a', 500)
        self.request()
        self.pump()
        self.assertFalse(self.result)  # Provider's narrower verified range.
        self.native_pose(self.own, 2, 'sector_a', 0, radius=5000)
        self.request(radius=400)
        self.pump()
        self.assertFalse(self.result)  # Client's narrower verified range.
        for local_change in ('revision', 'sector', 'radius', 'expired', 'reloaded'):
            with self.subTest(local_change=local_change):
                self.request()
                self.server.poll()
                before = self.own.local_generation
                if local_change == 'revision':
                    self.scope = ('sector_a', 40000, self.scope_time(), 2)
                elif local_change == 'sector':
                    self.scope = ('sector_b', 40000, self.scope_time(), 1)
                elif local_change == 'radius':
                    self.scope = ('sector_a', 400, self.scope_time(), 1)
                elif local_change == 'expired':
                    self.scope = ('sector_a', 40000, self.scope_time() - 2, 1)
                else:
                    self.own.local_generation = 'd' * 32
                self.observer.poll()
                self.own.local_generation = before
                self.assertFalse(self.result)
        self.request()
        self.server.poll()
        with patch('authority.company_motion_client.time.monotonic',
                   return_value=self.observer._radar_request.deadline + .01):
            self.scope = ('sector_a', 40000, self.scope_time(), 1)
            self.observer.poll()
        self.assertFalse(self.result, 'refreshing the same scope must not extend the original round trip')
        self.request()
        self.pump()
        self.assertEqual(len(self.result), 1)
        self.own.local_generation = 'e' * 32
        self.scope = ('sector_a', 40000, self.scope_time(), 3)
        self.assertFalse(self.observer.request_radar_contact(2), 'new local source must obtain a new own ACK')

    def test_revoke_and_pause_suppress_pending_contacts(self):
        self.native_pose(self.own, 1, 'sector_a', 0)
        self.native_pose(self.remote, 1, 'sector_a', 100)
        self.request()
        self.server.poll()  # A positive result is already ahead of the pause in TCP.
        self.server.set_running(False)
        self.server.poll()
        self.observer.poll()  # Both frames must be consumed before exposing the result.
        self.assertFalse(self.result)
        self.assertFalse(self.observer.request_radar_contact(2))

        self.server.set_running(True)
        self.pump()
        self.native_pose(self.own, 2, 'sector_a', 0)
        self.native_pose(self.remote, 2, 'sector_a', 100)
        self.request()
        self.server.revoke(2)  # The pending TCP query is now evaluated against a departed grant.
        self.server.poll()
        self.observer.poll()
        self.assertFalse(self.result)
        self.assertFalse(self.observer.request_radar_contact(2))


class RadarPilotPlacementTests(RadarContactTransportFixture):
    server_options = {'radar_readback_time_trial': True, 'radar_pilot_placement_trial': True}

    def test_later_position_and_sequence_travel_together_after_verified_arrival(self):
        self.native_pose(self.own, 1, 'sector_a', 0)
        self.native_pose(self.remote, 1, 'sector_b', 4)
        self.native_pose(self.remote, 2, 'sector_a', 100)
        self.native_pose(self.remote, 3, 'sector_a', 420, confirm=False)
        self.request()
        self.pump()
        self.assertEqual(self.result, [dict(index=2, code='BBS-493', generation=self.remote_grant['generation'],
                                           sector_macro='sector_a', sector_revision=1, sequence=3, x=420, y=0, z=0)])
        proof = self.server.confirmed_radar_pose(2)
        self.assertEqual((proof.sequence, proof.position), (2, (100, 0, 0)))
        self.assertEqual(self.observer.stats()['snapshots_received'], 0)

    def test_older_native_position_is_used_in_the_initial_sector(self):
        self.native_pose(self.own, 1, 'sector_a', 0)
        self.native_pose(self.remote, 1, 'sector_a', 100)
        self.native_pose(self.remote, 2, 'sector_a', 400, confirm=False)
        self.request()
        self.pump()
        self.assertEqual([(row['sequence'], row['x']) for row in self.result], [(1, 100)])

    def test_superseding_pose_must_be_fresh_and_in_range_at_reply_time(self):
        self.native_pose(self.own, 1, 'sector_a', 0)
        self.native_pose(self.remote, 1, 'sector_b', 4)
        self.native_pose(self.remote, 2, 'sector_a', 100)
        self.native_pose(self.remote, 3, 'sector_a', 400, confirm=False)
        self.request()
        with patch('authority.company_motion_service.time.monotonic', return_value=time.monotonic() + 0.3):
            self.pump()
        self.assertFalse(self.result)
        self.native_pose(self.remote, 4, 'sector_a', 40001, confirm=False)
        self.request()
        self.pump()
        self.assertFalse(self.result)
        self.native_pose(self.remote, 5, 'sector_b', 4, confirm=False)
        self.native_pose(self.remote, 6, 'sector_a', 400, confirm=False)
        self.request()
        self.pump()
        self.assertFalse(self.result, 'a return visit requires a new native proof')


class LivePilotRadarTests(RadarContactTransportFixture):
    server_options = dict(radar_readback_time_trial=True, radar_pilot_placement_trial=True,
                          live_pilot_radar_trial=True)
    visit_start = True

    def fly(self, source, sequence, x, speed, *, sector='sector_a', capture_time=None):
        sample = self.source_sample(source, sequence, sector, x)
        sample['capture_time'] = 1 + sequence / 10 if capture_time is None else capture_time
        if speed is not None:
            sample['real_velocity'] = dict(x=speed, y=0, z=0)
        source.samples.append(sample)
        self.pump()
        record, = self.server.take_application_batch()
        return record

    def approach(self, radius=40000):
        self.native_pose(self.own, 1, 'sector_a', 0, radius=radius)
        departure = self.native_pose(self.remote, 1, 'sector_b', 0)
        self.server.invalidate_radar_pose(departure, moving=True)
        self.fly(self.own, 2, 0, 0)
        self.fly(self.own, 3, 0, 0)
        return self.fly(self.remote, 2, 8600, None)

    def test_arrival_uses_live_tracks_without_manufacturing_native_proof(self):
        moved = self.approach()
        self.request()
        self.pump()
        self.assertFalse(self.result, 'a lone sector-change sample has no velocity')
        self.server.invalidate_radar_pose(moved, moving=True)
        current = self.fly(self.remote, 3, 9014, 4140)
        self.request()
        self.pump()
        self.assertEqual(self.result, [dict(index=2, code='BBS-493', generation=self.remote_grant['generation'],
                                            sector_macro='sector_a', sector_revision=1, visit_start_sequence=2,
                                            sequence=3, x=9014, y=0, z=0)])
        self.assertIsNone(self.server.confirmed_radar_pose(2))
        self.assertTrue(self.server.is_application_current(current))
        self.assertEqual(self.observer.stats()['snapshots_received'], 0)
        self.confirm(current, 9014, 40000)
        self.assertEqual(self.server.confirmed_radar_pose(2).sequence, 3)

    def test_return_visit_starts_at_sector_change_and_survives_pause(self):
        self.native_pose(self.own, 1, 'sector_a', 0)
        self.native_pose(self.remote, 1, 'sector_a', 10)
        self.request()
        self.pump()
        self.assertNotIn('visit_start_sequence', self.result.pop())
        self.native_pose(self.remote, 2, 'sector_b', 4)
        self.native_pose(self.remote, 3, 'sector_a', 10)
        self.native_pose(self.remote, 4, 'sector_a', 12, confirm=False)
        self.request()
        self.pump()
        self.server.set_running(False)
        self.pump()
        self.server.set_running(True)
        self.pump()
        self.native_pose(self.own, 2, 'sector_a', 0)
        self.native_pose(self.remote, 5, 'sector_a', 12)
        self.request()
        self.pump()
        self.assertEqual([(c['sector_revision'], c['visit_start_sequence'], c['sequence']) for c in self.result],
                         [(2, 3, 4), (2, 3, 5)])

    def test_range_uses_both_positions_and_the_smaller_radius(self):
        self.approach(radius=8500)
        self.fly(self.remote, 3, 8200, -4000)
        self.request()
        self.pump()
        self.assertFalse(self.result, 'first position beyond native radar range')
        self.fly(self.remote, 4, 7800, -4000)
        self.request(radius=7900)
        self.pump()
        self.assertFalse(self.result, 'first position beyond current cockpit range')
        self.request()
        self.pump()
        self.assertEqual(self.result[0]['x'], 7800)

    def test_discontinuous_or_expired_motion_cannot_reveal_an_arrival(self):
        self.approach()
        self.fly(self.remote, 3, 9800, 0)
        self.request()
        self.pump()
        self.fly(self.remote, 5, 9800, 0)
        self.request()
        self.pump()
        self.fly(self.remote, 6, 9800, 0)
        self.request()
        with patch('authority.company_motion_service.time.monotonic', return_value=time.monotonic() + 0.3):
            self.pump()
        self.assertFalse(self.result)

    def test_short_capture_step_cannot_hide_a_long_gap_in_provider_arrivals(self):
        self.approach()
        with patch('authority.company_motion_service.time.monotonic', return_value=time.monotonic() + 0.3):
            self.fly(self.own, 4, 0, 0)
            self.fly(self.own, 5, 0, 0)
            self.fly(self.remote, 3, 9014, 4140)
            self.request()
            self.pump()
            self.assertFalse(self.result)
            self.fly(self.remote, 4, 9428, 4140)
            self.request()
            self.pump()
        self.assertEqual([contact['sequence'] for contact in self.result], [4])

    def exit_after_silence(self, *, first_sequence=2, gap=3.395):
        # The Fedora highway trace lost 3.395 s of ingress, but the last
        # independent X4 read arrived just 601 ms before the first exit pose.
        with patch('authority.company_motion_service.time.monotonic') as clock:
            clock.return_value = 100.0
            departure = self.native_pose(self.remote, 1, 'sector_b', 0, confirm=False)
            clock.return_value = 102.794
            self.confirm(departure, 0, 40000)
            clock.return_value = 100.0 + gap
            self.native_pose(self.own, 1, 'sector_a', 0)
            self.fly(self.own, 2, 0, 0)
            self.fly(self.own, 3, 0, 0)
            self.fly(self.remote, first_sequence, 9000, None, capture_time=4.272)
            self.request()
            self.pump()
            self.assertFalse(self.result)
            clock.return_value += .1
            self.fly(self.remote, first_sequence + 1, 9338, 3380, capture_time=4.372)
            self.request()
            self.pump()
            self.assertIsNone(self.server.confirmed_radar_pose(2))
            self.assertEqual(self.server._grants[2].helm_continuity, 1)

    def test_contiguous_highway_exit_can_reuse_identity_but_needs_two_fresh_poses(self):
        self.exit_after_silence()
        self.assertEqual([contact['sequence'] for contact in self.result], [3])

    def test_expired_departure_identity_cannot_authorize_exit_after_silence(self):
        self.exit_after_silence(gap=13)
        self.assertFalse(self.result)

    def test_missing_sequence_cannot_bridge_highway_silence(self):
        self.exit_after_silence(first_sequence=3)
        self.assertFalse(self.result)

    def test_new_window_cannot_reuse_pre_pause_identity_for_live_placement(self):
        self.approach()
        self.server.set_running(False)
        self.pump()
        self.server.set_running(True)
        self.pump()
        for sequence in (4, 5):
            self.fly(self.own, sequence, 0, 0)
            self.fly(self.remote, sequence, 9000, 0)
        self.request()
        self.pump()
        self.assertFalse(self.result)

    def test_identity_survives_slow_pose_checks_but_expires_independently_of_positions(self):
        self.native_pose(self.own, 1, 'sector_a', 0)
        self.native_pose(self.remote, 1, 'sector_b', 0)
        start = time.monotonic()
        for sequence in range(2, 113):
            with patch('authority.company_motion_service.time.monotonic', return_value=start + sequence / 10):
                self.fly(self.own, sequence, 0, 0)
                self.fly(self.remote, sequence, 9000, None if sequence == 2 else 0)
                if sequence in (41, 112):
                    self.request()
                    self.pump()
        self.assertEqual([contact['sequence'] for contact in self.result], [41])

    def test_unavailable_ship_and_second_sector_crossing_revoke_early_placement(self):
        self.approach()
        current = self.fly(self.remote, 3, 9014, 4140)
        self.server.invalidate_radar_pose(current)
        self.request()
        self.pump()
        self.assertFalse(self.result)
        self.confirm(current, 9014, 40000)
        self.fly(self.remote, 4, 0, None, sector='sector_b')
        self.fly(self.remote, 5, 8600, None)
        self.fly(self.remote, 6, 9014, 4140)
        self.request()
        self.pump()
        self.assertFalse(self.result)

    def test_query_cannot_outlive_a_control_grant(self):
        self.approach()
        self.fly(self.remote, 3, 9014, 4140)
        self.request()
        self.server.revoke(2)
        self.server.poll()
        self.observer.poll()
        self.assertFalse(self.result)
