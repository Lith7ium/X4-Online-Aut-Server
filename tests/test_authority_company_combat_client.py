"""Exercise expired health exchanges on real loopback TCP streams."""
from concurrent.futures import ThreadPoolExecutor
import json
import select
import socket
import time
from threading import Event
import unittest
from unittest.mock import Mock, patch

from authority.company_cockpit_health import CompanyCockpitHealthBridge
from authority.company_combat_client import CompanyCombatClient, CombatExchangeCancelled, HealthReadDeferred
from authority.company_combat_frames import BINDING_FIELDS, MAX_BATCH, encode_frame


class CombatHealthTransportTest(unittest.TestCase):
    def setUp(self):
        self.listener = socket.socket()
        self.addCleanup(self.listener.close)
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen()
        self.listener.settimeout(2)
        self.credential = dict(ticket='f' * 64, generation='a' * 32, epoch='b' * 32,
                               index=1073, session_epoch='c' * 32)
        self.client = CompanyCombatClient(self.listener.getsockname()[1], self.credential)
        self.addCleanup(self.client.close)
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(self.worker.shutdown)
        limit = patch('authority.company_combat_client._HEALTH_TIMEOUT', .15)
        limit.start()
        self.addCleanup(limit.stop)

    @staticmethod
    def read(conn):
        received = bytearray()
        while not received.endswith(b'\n'):
            part = conn.recv(4096)
            if not part:
                raise AssertionError('connection closed during request')
            received.extend(part)
        return json.loads(received)

    @staticmethod
    def health(request, *, shield=10, **changes):
        result = {key: request[key] for key in (*BINDING_FIELDS, 'sequence', 'window')}
        result.update(kind='combat_health', revision=0,
                      health=dict(shield=shield, maxshield=100, hull=1000, maxhull=1000))
        result.update(changes)
        return encode_frame(result)

    def accept(self):
        peer, _ = self.listener.accept()
        peer.settimeout(2)
        return peer

    def test_cold_npc_capability_accepts_a_later_authenticated_reply(self):
        def serve():
            with self.accept() as peer:
                query = self.read(peer)
                time.sleep(.85)
                reply = {key: query[key] for key in (*BINDING_FIELDS, 'target_index', 'kind')}
                peer.sendall(encode_frame(dict(reply, max_hits=63)))

        server = self.worker.submit(serve)
        self.assertEqual(self.client.negotiate_npc_tail(943), 63)
        self.assertEqual(self.client.npc_tail_negotiation['outcome'], 'provider_reply')
        self.assertFalse(self.client.report_npc_aim(943, 1))
        self.assertEqual(self.client.last_written_impact_id, 0)
        server.result(timeout=2)

    def test_npc_limit_falls_back_on_legacy_disconnect_or_mismatched_target(self):
        for mismatch in (False, True):
            with self.subTest(mismatch=mismatch):
                client = CompanyCombatClient(self.listener.getsockname()[1], self.credential)
                self.addCleanup(client.close)

                def serve():
                    with self.accept() as peer:
                        query = self.read(peer)
                        self.assertEqual((query['kind'], query['target_index']), ('combat_npc_tail_limit', 943))
                        if mismatch:
                            peer.sendall(encode_frame(dict({key: query[key] for key in BINDING_FIELDS},
                                                           kind=query['kind'], target_index=1074, max_hits=63)))
                            self.assertEqual(peer.recv(1), b'')
                    with self.accept() as peer:
                        request = self.read(peer)
                        self.assertEqual(request['kind'], 'combat_impacts')
                        receipt = dict(request['impacts'][0], status='confirmed', shield=74, hull=1000, order=1)
                        peer.sendall(encode_frame(dict({key: request[key] for key in BINDING_FIELDS},
                                                       kind='combat_receipts', receipts=[receipt])))

                server = self.worker.submit(serve)
                self.assertEqual(client.negotiate_npc_tail(943), MAX_BATCH)
                self.assertIsNone(client._connection)
                self.assertEqual(client.exchange([dict(id=1, target_index=943, amount=26)])[0]['status'], 'confirmed')
                server.result(timeout=2)

    def test_npc_tail_rejects_nonincreasing_orders_between_receipt_frames(self):
        def serve():
            with self.accept() as peer:
                query = self.read(peer)
                binding = {key: query[key] for key in BINDING_FIELDS}
                peer.sendall(encode_frame(dict(binding, kind=query['kind'], target_index=943, max_hits=63)))
                request = self.read(peer)
                self.assertEqual(len(request['impacts']), 35)
                receipts = [dict(hit, status='confirmed', shield=74, hull=1000, order=hit['id'])
                            for hit in request['impacts']]
                receipts[32]['order'] = receipts[31]['order']
                peer.sendall(encode_frame(dict(binding, kind='combat_receipts', receipts=receipts[:32]))
                             + encode_frame(dict(binding, kind='combat_receipts', receipts=receipts[32:])))

        server = self.worker.submit(serve)
        self.assertEqual(self.client.negotiate_npc_tail(943), 63)
        hits = [dict(id=n, target_index=943, amount=26, pvp_anchor=1) for n in range(2, 37)]
        with self.assertRaisesRegex(ValueError, 'order differs across frames'):
            self.client.exchange(hits)
        self.assertEqual(self.client._pending, hits)
        self.assertIsNone(self.client._connection)
        server.result(timeout=2)

    def test_partial_late_reply_is_discarded_and_next_read_reuses_one_connection(self):
        timeout = Event()

        def serve():
            with self.accept() as peer:
                request = self.read(peer)
                late = self.health(request)
                peer.sendall(late[:24])
                if not timeout.wait(2):
                    raise AssertionError('client did not time out')
                peer.sendall(late[24:])
                next_request = self.read(peer)
                peer.sendall(self.health(next_request, shield=82))
                return request['sequence'], next_request['sequence']

        server = self.worker.submit(serve)
        try:
            with self.assertRaises(TimeoutError):
                self.client.read_health(3, 1)
            stream = self.client._connection
            self.assertIsNotNone(stream)
            self.assertTrue(self.client._incoming)
        finally:
            timeout.set()
        self.assertEqual(self.client.read_health(4, 2)['shield'], 82)
        self.assertIs(self.client._connection, stream)
        self.assertEqual(server.result(timeout=2), (1, 2))

    def test_impact_reconnects_without_waiting_for_a_stale_reply(self):
        def serve():
            with self.accept() as old:
                self.assertEqual(self.read(old)['kind'], 'combat_health_read')
                # Never send a health reply. The impact must use another socket.
                with self.accept() as fresh:
                    request = self.read(fresh)
                    self.assertEqual(request['kind'], 'combat_impacts')
                    receipt = dict(request['impacts'][0], status='confirmed', shield=74, hull=1000, order=1)
                    fresh.sendall(encode_frame(dict({key: request[key] for key in BINDING_FIELDS},
                                                   kind='combat_receipts', receipts=[receipt])))
                with self.assertRaises(ConnectionResetError):
                    old.recv(1)

        server = self.worker.submit(serve)
        with self.assertRaises(TimeoutError):
            self.client.read_health(3, 1)
        impacts = [dict(id=1, target_index=1074, amount=26)]
        self.assertEqual(self.client.exchange(impacts, timeout=1)[0]['status'], 'confirmed')
        server.result(timeout=2)

    def test_invalid_late_reply_closes_before_sending_next_read(self):
        expired = Event()

        def serve():
            with self.accept() as peer:
                request = self.read(peer)
                if not expired.wait(2):
                    raise AssertionError('client did not time out')
                peer.sendall(self.health(request, window=9))
                self.assertEqual(peer.recv(1), b'')

        server = self.worker.submit(serve)
        try:
            with self.assertRaises(TimeoutError):
                self.client.read_health(3, 1)
        finally:
            expired.set()
        with self.assertRaisesRegex(ValueError, 'does not match'):
            self.client.read_health(3, 2)
        self.assertIsNone(self.client._connection)
        server.result(timeout=2)

    def test_cancelled_late_drain_closes_without_sending_again(self):
        def serve():
            with self.accept() as peer:
                self.read(peer)
                with self.assertRaises(ConnectionResetError):
                    peer.recv(1)

        server = self.worker.submit(serve)
        with self.assertRaises(TimeoutError):
            self.client.read_health(3, 1)
        with self.assertRaises(CombatExchangeCancelled):
            self.client.read_health(3, 2, cancelled=lambda: True)
        self.assertIsNone(self.client._connection)
        server.result(timeout=2)

    def test_timeout_while_draining_closes_without_sending_a_new_request(self):
        def serve():
            with self.accept() as peer:
                self.assertEqual(self.read(peer)['sequence'], 1)
                self.assertEqual(peer.recv(1), b'')

        server = self.worker.submit(serve)
        with self.assertRaises(TimeoutError):
            self.client.read_health(3, 1)
        with self.assertRaises(TimeoutError):
            self.client.read_health(3, 2)
        self.assertIsNone(self.client._connection)
        server.result(timeout=2)

    def test_partial_request_write_timeout_closes_and_is_never_parked(self):
        original_connect = self.client._connect

        class PartialSocket:
            def __init__(self, stream):
                self.stream = stream
                self.sent_prefix = False

            def __getattr__(self, name):
                return getattr(self.stream, name)

            def send(self, data):
                if self.sent_prefix:
                    raise BlockingIOError
                self.sent_prefix = True
                return self.stream.send(data[:7])

        def partial_connect(*args):
            original_connect(*args)
            self.client._connection = PartialSocket(self.client._connection)

        def serve():
            with self.accept() as peer:
                parts = []
                while part := peer.recv(1024):
                    parts.append(part)
                return b''.join(parts)

        server = self.worker.submit(serve)
        with patch.object(self.client, '_connect', side_effect=partial_connect):
            with self.assertRaises(TimeoutError):
                self.client.read_health(3, 1)
        self.assertIsNone(self.client._connection)
        self.assertEqual(server.result(timeout=2), b'{"gener')


    def subscribe_client(self, *, shield_preview=False, burst_preview=False):
        bridge = Mock(shield_preview_trial=shield_preview, shield_burst_preview_trial=burst_preview)
        self.client = CompanyCombatClient(self.listener.getsockname()[1], self.credential, health_bridge=bridge)
        self.addCleanup(self.client.close)
        return bridge

    @staticmethod
    def update(request, *, elapsed_ms=0, **changes):
        return CombatHealthTransportTest.health(request, kind='combat_health_update', revision=1,
                                              shield=74, elapsed_ms=elapsed_ms, **changes)

    @staticmethod
    def preview(request, *, elapsed_ms=0, **changes):
        result = {key: request[key] for key in (*BINDING_FIELDS, 'window')}
        result.update(kind='combat_shield_preview', subscription_sequence=request['sequence'],
                      revision=1, amount=26, elapsed_ms=elapsed_ms)
        result.update(changes)
        return encode_frame(result)

    def test_opted_in_socket_delivers_preview_before_delayed_confirmed_update(self):
        bridge = self.subscribe_client(shield_preview=True)
        allow_update = Event()
        update_sent = Event()
        finish = Event()

        def serve():
            with self.accept() as peer:
                request = self.read(peer)
                self.assertIs(request['subscribe_damage'], True)
                self.assertIs(request['shield_preview'], True)
                peer.sendall(self.health(request, shield=100) + self.preview(request))
                if not allow_update.wait(2):
                    raise AssertionError('client did not consume the unconfirmed preview')
                peer.sendall(self.update(request))
                update_sent.set()
                if not finish.wait(2):
                    raise AssertionError('client did not consume the confirmed update')

        server = self.worker.submit(serve)
        try:
            self.assertEqual(self.client.read_health(3, 1)['shield'], 100)
            if not self.client._incoming:
                self.assertTrue(select.select([self.client._connection], [], [], 2)[0])
            self.client.poll_updates()
            bridge.accept_shield_preview.assert_called_once()
            window, sequence, revision, amount, remaining = bridge.accept_shield_preview.call_args.args
            self.assertEqual((window, sequence, revision, amount), (3, 1, 1, 26))
            self.assertTrue(0 < remaining <= 1.98)
            bridge.accept_update.assert_not_called()
            self.assertEqual(self.client.damage_update_stats()['decoded'], 0)
            allow_update.set()
            self.assertTrue(update_sent.wait(2))
            self.assertTrue(select.select([self.client._connection], [], [], 2)[0])
            self.client.poll_updates()
            bridge.accept_update.assert_called_once()
            same_window, same_sequence, health, _ = bridge.accept_update.call_args.args
            self.assertEqual((same_window, same_sequence, health['revision'], health['shield']), (3, 1, 1, 74))
        finally:
            allow_update.set()
            finish.set()
        server.result(timeout=2)

    def test_older_provider_keeps_direct_preview_on_burst_capability_downgrade(self):
        bridge = self.subscribe_client(shield_preview=True, burst_preview=True)

        def serve():
            with self.accept() as probe:
                request = self.read(probe)
                self.assertIs(request.pop('shield_burst_preview'), True)
            with self.accept() as peer:
                self.assertEqual(self.read(peer), request)
                self.assertIs(request['shield_preview'], True)
                peer.sendall(self.health(request, shield=100))
                renewal = self.read(peer)
                self.assertNotIn('shield_burst_preview', renewal)
                peer.sendall(self.preview(request) + self.health(renewal))

        server = self.worker.submit(serve)
        self.client.read_health(3, 1)
        self.client.read_health(3, 2)
        server.result(timeout=2)
        bridge.accept_shield_preview.assert_called_once()
        bridge.accept_shield_burst_preview.assert_not_called()
        bridge.on_combat_disconnect.assert_not_called()

    def test_burst_requires_negotiated_matching_live_subscription_and_bounded_group(self):
        self.subscribe_client(shield_preview=True)
        frame = dict(zip(BINDING_FIELDS, self.client._binding), kind='combat_shield_burst_preview',
                     window=3, subscription_sequence=1, revision=35, elapsed_ms=300, base_revision=1, hit_count=32)
        self.assertFalse(self.client._receive_update(frame))
        bridge = self.subscribe_client(shield_preview=True, burst_preview=True)
        for invalid in (dict(base_revision=0), dict(base_revision=True), dict(base_revision=4),
                        dict(hit_count=0), dict(hit_count=33), dict(hit_count=True), dict(hit_count=2.5),
                        dict(amount=26), dict(shooter_index=1074), dict(revision=32), dict(elapsed_ms=-1)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.client._receive_update(dict(frame, **invalid))
        with patch('authority.company_combat_client.time.monotonic', return_value=100):
            for baseline in ((3, 2, 99.5), (4, 1, 99.5), (3, 1, 97), (3, 1, 99.9)):
                self.client._damage_baseline = baseline
                self.assertTrue(self.client._receive_update(frame))
            bridge.accept_shield_burst_preview.assert_not_called()
            self.client._damage_baseline = (3, 1, 99.5)
            self.assertTrue(self.client._receive_update(frame))
        bridge.accept_shield_burst_preview.assert_called_once()
        args = bridge.accept_shield_burst_preview.call_args.args
        self.assertEqual(args[:5], (3, 1, 35, 1, 32))
        self.assertAlmostEqual(args[5], 1.78)
        bridge.accept_shield_preview.assert_not_called()
        bridge.accept_update.assert_not_called()

    def test_provider_without_preview_falls_back_to_confirmed_pushes(self):
        bridge = self.subscribe_client(shield_preview=True)

        def serve():
            with self.accept() as probe:
                request = self.read(probe)
                self.assertIs(request['subscribe_damage'], True)
                self.assertIs(request.pop('shield_preview'), True)
            with self.accept() as peer:
                self.assertEqual(self.read(peer), request)
                peer.sendall(self.health(request, shield=100))
                renewal = self.read(peer)
                self.assertIs(renewal['subscribe_damage'], True)
                self.assertNotIn('shield_preview', renewal)
                peer.sendall(self.update(request) + self.health(renewal))

        server = self.worker.submit(serve)
        self.assertEqual(self.client.read_health(3, 1)['shield'], 100)
        self.assertEqual(self.client.read_health(3, 2)['revision'], 0)
        bridge.accept_shield_preview.assert_not_called()
        bridge.accept_update.assert_called_once()
        bridge.on_combat_disconnect.assert_not_called()
        self.assertEqual(self.client._damage_baseline[:2], (3, 2))
        server.result(timeout=2)

    def test_preview_requires_boolean_opt_in_and_matching_fresh_stream_baseline(self):
        bridge = self.subscribe_client(shield_preview=1)
        request = dict(zip(BINDING_FIELDS, self.client._binding), window=3, sequence=1)
        self.assertFalse(self.client._receive_update(json.loads(self.preview(request))))
        bridge.accept_shield_preview.assert_not_called()
        bridge = self.subscribe_client(shield_preview=True)
        with patch('authority.company_combat_client.time.monotonic', return_value=100):
            for baseline, changes in (((3, 2, 99.5), {}), ((4, 1, 99.5), {}),
                                      ((3, 1, 97), {}), ((3, 1, 69), {'elapsed_ms': 29000}),
                                      ((3, 1, 99.5), {'elapsed_ms': 1000})):
                with self.subTest(baseline=baseline, changes=changes):
                    self.client._damage_baseline = baseline
                    self.assertTrue(self.client._receive_update(json.loads(self.preview(request, **changes))))
            self.client._damage_baseline = (3, 1, 99.5)
            self.client.close()
            self.assertTrue(self.client._receive_update(json.loads(self.preview(request))))
        bridge.accept_shield_preview.assert_not_called()
        bridge.accept_update.assert_not_called()

    def test_own_shield_update_can_follow_a_shooter_receipt_in_one_write(self):
        bridge = self.subscribe_client()
        drained = Event()

        def serve():
            with self.accept() as peer:
                baseline = self.read(peer)
                peer.sendall(self.health(baseline))
                request = self.read(peer)
                receipt = dict(request['impacts'][0], status='confirmed', shield=74, hull=1000, order=1)
                reply = dict({key: request[key] for key in BINDING_FIELDS},
                             kind='combat_receipts', receipts=[receipt])
                update = self.health(baseline, kind='combat_health_update', revision=2, shield=5, elapsed_ms=0)
                peer.sendall(encode_frame(reply) + update)
                self.assertTrue(drained.wait(2))

        server = self.worker.submit(serve)
        try:
            self.client.read_health(3, 1)
            impact = dict(id=1, target_index=1074, amount=26)
            self.assertEqual(self.client.exchange([impact], timeout=1)[0]['order'], 1)
            deadline = time.monotonic() + 1
            while not bridge.accept_update.called and time.monotonic() < deadline:
                self.client.poll_updates()
                if not bridge.accept_update.called:
                    time.sleep(.005)
            self.client.poll_updates()
            bridge.accept_update.assert_called_once()
            self.assertEqual(bridge.accept_update.call_args.args[2]['revision'], 2)
            self.assertEqual(bridge.accept_update.call_args.args[2]['shield'], 5)
        finally:
            drained.set()
        server.result(timeout=2)

    def test_followup_damage_during_exchange_uses_the_renewed_subscription(self):
        clock = 100.0
        binding = tuple(self.credential[key] for key in ('generation', 'epoch', 'index'))
        bridge = CompanyCockpitHealthBridge(binding, clock=lambda: clock, shield_preview_trial=True)
        client = CompanyCombatClient(self.listener.getsockname()[1], self.credential, health_bridge=bridge)
        self.addCleanup(client.close)

        def serve():
            with self.accept() as peer:
                initial = self.read(peer)
                peer.sendall(self.health(initial, shield=100))
                renewal = self.read(peer)
                self.assertTrue(renewal['subscribe_damage'])
                # The hit crosses the poll, then the poll reports the same shield.
                peer.sendall(self.update(initial) + self.health(renewal, revision=1, shield=74))
                shots = self.read(peer)
                update = self.health(renewal, kind='combat_health_update', elapsed_ms=0, revision=3, shield=48)
                receipt = dict(shots['impacts'][0], status='confirmed', shield=74, hull=1000, order=2)
                reply = dict({key: shots[key] for key in BINDING_FIELDS}, kind='combat_receipts', receipts=[receipt])
                peer.sendall(update + encode_frame(reply))

        def confirm_cockpit_write():
            messages = []
            bridge.deliver(lambda message: not messages.append(message))
            write, = [message.split('|') for message in messages if message.startswith('HEALTH|')]
            bridge.native_result(['HEALTH_RESULT', *write[2:7], 'confirmed', *write[9:13]])

        server = self.worker.submit(serve)
        bridge.on_clock(3, True)
        bridge.on_sample(dict(sequence=1, capture_time=clock))
        initial = bridge.take_request()
        self.assertTrue(bridge.accept_reply(*initial[:2], client.read_health(*initial)))
        confirm_cockpit_write()
        for sample in range(2, 6):
            clock += 1
            bridge.on_sample(dict(sequence=sample, capture_time=clock))
        renewal = bridge.take_request()
        reply = client.read_health(*renewal)
        confirm_cockpit_write()
        self.assertFalse(bridge.accept_reply(*renewal[:2], reply))
        client.exchange([dict(id=1, target_index=1074, amount=26)], timeout=1)
        server.result(timeout=2)
        self.assertEqual(client.damage_update_stats()['staged'], 2)
        confirm_cockpit_write()
        final = bridge.stats()['last_confirmed_readback']
        self.assertEqual((final['revision'], final['source'], final['cockpit']['shield']), (3, 'damage_update', 48))

    def test_subscribed_health_stream_demuxes_interleaved_and_idle_updates(self):
        bridge = self.subscribe_client()
        first_part_sent = Event()
        finish_push = Event()
        push_sent = Event()
        peer_closed = Event()

        def serve():
            with self.accept() as peer:
                baseline = self.read(peer)
                self.assertIs(baseline['subscribe_damage'], True)
                update = self.update(baseline)
                peer.sendall(self.health(baseline) + update[:23])
                first_part_sent.set()
                request = self.read(peer)
                self.assertNotIn('subscribe_damage', request)
                peer.sendall(update[23:] + self.health(request))
                impacts = self.read(peer)
                receipt = dict(impacts['impacts'][0], status='confirmed', shield=74, hull=1000, order=1)
                peer.sendall(update + encode_frame(dict({key: impacts[key] for key in BINDING_FIELDS},
                                                        kind='combat_receipts', receipts=[receipt])))
                if not finish_push.wait(2):
                    raise AssertionError('client did not request the idle update')
                peer.sendall(update)
                push_sent.set()
                if not peer_closed.wait(2):
                    raise AssertionError('client did not finish consuming updates')

        server = self.worker.submit(serve)
        try:
            self.assertEqual(self.client.read_health(3, 1)['revision'], 0)
            self.assertTrue(first_part_sent.wait(2))
            self.client.poll_updates()
            bridge.accept_update.assert_not_called()
            self.assertEqual(self.client.read_health(3, 2, 0)['revision'], 0)
            self.assertEqual(bridge.accept_update.call_count, 1)
            hits = [dict(id=1, target_index=1074, amount=26)]
            self.assertEqual(self.client.exchange(hits, timeout=1)[0]['status'], 'confirmed')
            self.assertEqual(bridge.accept_update.call_count, 2)
            finish_push.set()
            self.assertTrue(push_sent.wait(2))
            ready, _, _ = select.select([self.client._connection], [], [], 2)
            self.assertTrue(ready)
            self.client.poll_updates()
            self.assertEqual(bridge.accept_update.call_count, 3)
            window, sequence, state, remaining = bridge.accept_update.call_args.args
            self.assertEqual((window, sequence, state['revision'], state['shield']), (3, 1, 1, 74))
            self.assertTrue(0 < remaining <= 1.98)
        finally:
            finish_push.set()
            peer_closed.set()
        server.result(timeout=2)

    def test_pipelined_exchange_switches_baselines_at_the_renewal_reply(self):
        bridge = self.subscribe_client()
        impact = dict(id=1, target_index=1074, amount=26)

        def serve():
            with self.accept() as peer, peer.makefile('rb') as stream:
                first = json.loads(stream.readline())
                peer.sendall(self.health(first))
                renewal = json.loads(stream.readline())
                batch = json.loads(stream.readline())
                self.assertEqual(batch['impacts'], [impact])
                receipt = dict(impact, status='confirmed', shield=74, hull=1000, order=3)
                reply = dict({key: batch[key] for key in BINDING_FIELDS}, kind='combat_receipts', receipts=[receipt])
                # The provider completed the read before seeing our impacts.
                # Both the old and new subscriptions have updates on the wire.
                peer.sendall(self.update(first) + self.health(renewal, shield=74, revision=1)
                             + self.update(first) + self.update(renewal) + encode_frame(reply))

        server = self.worker.submit(serve)
        self.client.read_health(3, 1)
        with self.assertRaises(HealthReadDeferred):
            self.client.read_health(3, 2, impact_waiting=lambda: True)
        self.client.poll_updates()
        with self.assertRaises(ValueError):
            self.client.read_health(3, 3)
        self.assertEqual(self.client.exchange([impact], timeout=1)[0]['order'], 3)
        server.result(timeout=2)
        self.assertEqual([call.args[:2] for call in bridge.accept_update.call_args_list], [(3, 1), (3, 2)])
        self.assertEqual(bridge.accept_reply.call_args.args[:2], (3, 2))
        self.assertEqual(bridge.accept_reply.call_args.args[2]['shield'], 74)
        self.assertEqual(self.client.damage_update_stats()['baseline_mismatch'], 1)
        bridge.on_combat_disconnect.assert_not_called()

    def test_deferred_read_rejects_a_mismatched_reply_ahead_of_valid_receipts(self):
        bridge = self.subscribe_client()
        impact = dict(id=1, target_index=1074, amount=26)

        def serve():
            with self.accept() as peer, peer.makefile('rb') as stream:
                first = json.loads(stream.readline())
                peer.sendall(self.health(first))
                renewal = json.loads(stream.readline())
                batch = json.loads(stream.readline())
                receipt = dict(impact, status='confirmed', shield=74, hull=1000, order=1)
                reply = dict({key: batch[key] for key in BINDING_FIELDS}, kind='combat_receipts', receipts=[receipt])
                peer.sendall(self.health(renewal, sequence=first['sequence']) + encode_frame(reply))

        server = self.worker.submit(serve)
        self.client.read_health(3, 1)
        with self.assertRaises(HealthReadDeferred):
            self.client.read_health(3, 2, impact_waiting=lambda: True)
        with self.assertRaisesRegex(ValueError, 'does not match'):
            self.client.exchange([impact], timeout=1)
        server.result(timeout=2)
        bridge.accept_reply.assert_not_called()
        bridge.on_combat_disconnect.assert_called_once_with()
        self.assertEqual(self.client.last_written_impact_id, 1)

    def test_lost_conditional_reply_retries_only_the_identical_outgoing_impacts(self):
        bridge = self.subscribe_client()
        impact = dict(id=1, target_index=1074, amount=26)

        def serve():
            with self.accept() as peer, peer.makefile('rb') as stream:
                peer.sendall(self.health(json.loads(stream.readline())))
                self.assertEqual(json.loads(stream.readline())['after_revision'], 0)
                batch = json.loads(stream.readline())
            with self.accept() as fresh:
                self.assertEqual(self.read(fresh), batch)
                receipt = dict(impact, status='confirmed', shield=74, hull=1000, order=1)
                fresh.sendall(encode_frame(dict({key: batch[key] for key in BINDING_FIELDS},
                                                kind='combat_receipts', receipts=[receipt])))

        server = self.worker.submit(serve)
        self.client.read_health(3, 1)
        with self.assertRaises(HealthReadDeferred):
            self.client.read_health(3, 2, 0, impact_waiting=lambda: True)
        with self.assertRaises(ConnectionError):
            self.client.exchange([impact], timeout=1)
        bridge.on_combat_disconnect.assert_called_once_with()
        bridge.accept_reply.assert_not_called()
        with self.assertRaises(ValueError):
            self.client.exchange([dict(impact, id=2)], timeout=1)
        self.assertEqual(self.client.exchange([impact], timeout=1)[0]['order'], 1)
        server.result(timeout=2)

    def test_subscription_renewal_accepts_old_updates_only_before_new_reply(self):
        bridge = self.subscribe_client()

        def serve():
            with self.accept() as peer:
                first = self.read(peer)
                peer.sendall(self.health(first))
                second = self.read(peer)
                peer.sendall(self.update(first) + self.health(second) + self.update(first)
                             + self.update(second, elapsed_ms=5000) + self.update(second))

        server = self.worker.submit(serve)
        self.client.read_health(3, 1)
        self.client.read_health(3, 2)
        self.assertEqual([call.args[:2] for call in bridge.accept_update.call_args_list], [(3, 1)])
        server.result(timeout=2)
        self.client.poll_updates()
        self.assertEqual([call.args[:2] for call in bridge.accept_update.call_args_list], [(3, 1), (3, 2)])
        bridge.on_combat_disconnect.assert_called_once_with()
        self.assertIsNone(self.client._damage_baseline)

    def test_new_window_discards_earlier_baseline_during_full_read(self):
        bridge = self.subscribe_client()

        def serve():
            with self.accept() as peer:
                first = self.read(peer)
                peer.sendall(self.health(first))
                second = self.read(peer)
                peer.sendall(self.update(first) + self.health(second))

        server = self.worker.submit(serve)
        self.client.read_health(3, 1)
        self.client.read_health(4, 2)
        bridge.accept_update.assert_not_called()
        server.result(timeout=2)

    def test_timed_out_renewal_discards_old_and_late_baselines(self):
        bridge = self.subscribe_client()
        timeout = Event()

        def serve():
            with self.accept() as peer:
                first = self.read(peer)
                peer.sendall(self.health(first))
                second = self.read(peer)
                if not timeout.wait(2):
                    raise AssertionError('client did not time out')
                peer.sendall(self.update(first) + self.health(second) + self.update(second))

        server = self.worker.submit(serve)
        self.client.read_health(3, 1)
        try:
            with self.assertRaises(TimeoutError):
                self.client.read_health(3, 2)
            self.assertIsNone(self.client._damage_baseline)
        finally:
            timeout.set()
        server.result(timeout=2)
        self.client.poll_updates()
        bridge.accept_update.assert_not_called()

    def test_legacy_rejection_retries_full_read_and_keeps_link_for_impacts(self):
        bridge = self.subscribe_client()
        fields = {*BINDING_FIELDS, 'kind', 'ticket', 'window', 'sequence', 'after_revision'}

        def serve():
            with self.accept() as probe:
                request = self.read(probe)
                self.assertEqual(request.keys(), fields | {'subscribe_damage'})
                self.assertIs(request.pop('subscribe_damage'), True)
                # The older strict parser rejects and closes on any extra key.
            with self.accept() as legacy:
                self.assertEqual(self.read(legacy), request)
                legacy.sendall(self.health(request))
                next_read = self.read(legacy)
                self.assertEqual(next_read.keys(), fields)
                legacy.sendall(self.health(next_read))
                hit = self.read(legacy)
                self.assertEqual(hit['kind'], 'combat_impacts')
                self.assertEqual(hit['impacts'], [dict(id=1, target_index=1074, amount=26)])
                receipt = dict(hit['impacts'][0], status='confirmed', shield=74, hull=1000, order=1)
                legacy.sendall(encode_frame(dict({key: hit[key] for key in BINDING_FIELDS},
                                                 kind='combat_receipts', receipts=[receipt])))

        server = self.worker.submit(serve)
        self.assertEqual(self.client.read_health(3, 1)['revision'], 0)
        bridge.on_combat_disconnect.assert_not_called()
        self.assertEqual(self.client.read_health(3, 2)['revision'], 0)
        self.assertIsNone(self.client._damage_baseline)
        hits = [dict(id=1, target_index=1074, amount=26)]
        self.assertEqual(self.client.exchange(hits, timeout=1)[0]['status'], 'confirmed')
        server.result(timeout=2)

    def test_malformed_subscription_reply_does_not_trigger_legacy_fallback(self):
        bridge = self.subscribe_client()

        def serve():
            with self.accept() as peer:
                request = self.read(peer)
                self.assertIs(request['subscribe_damage'], True)
                peer.sendall(self.health(request, window=request['window'] + 1))
                self.assertEqual(peer.recv(1), b'')

        server = self.worker.submit(serve)
        with self.assertRaisesRegex(ValueError, 'does not match'):
            self.client.read_health(3, 1)
        server.result(timeout=2)
        self.assertFalse(select.select([self.listener], [], [], 0)[0])
        bridge.on_combat_disconnect.assert_called_once_with()

    def test_stale_push_cannot_extend_the_baseline_or_damage_lifetime(self):
        bridge = self.subscribe_client()
        request = dict(zip(BINDING_FIELDS, self.client._binding), window=3, sequence=1)
        self.client._damage_baseline = 3, 1, time.monotonic() - 3
        self.assertTrue(self.client._receive_update(json.loads(self.update(request))))
        self.client._damage_baseline = 3, 1, time.monotonic() - 30.25
        self.assertTrue(self.client._receive_update(json.loads(self.update(request, elapsed_ms=29750))))
        self.client._damage_baseline = None
        self.assertTrue(self.client._receive_update(json.loads(self.update(request))))
        bridge.accept_update.assert_not_called()
        mismatch = dict(update_window=3, update_sequence=1, damage_revision=1,
                        baseline_window=None, baseline_sequence=None, last_subscription_requested=0)
        self.assertEqual(self.client.damage_update_stats(), dict(
            decoded=3, baseline_mismatch=1, outside_lifetime=2,
            bridge_refused=0, staged=0, bridge_outcome_unreported=0, last_baseline_mismatch=mismatch))

        bridge.accept_update.side_effect = [False, True, None]
        self.client._damage_baseline = 3, 1, time.monotonic()
        for _ in range(3):
            self.assertTrue(self.client._receive_update(json.loads(self.update(request))))
        self.client.close()
        self.assertEqual(bridge.accept_update.call_count, 3)
        self.assertEqual(self.client.damage_update_stats(), dict(
            decoded=6, baseline_mismatch=1, outside_lifetime=2,
            bridge_refused=1, staged=1, bridge_outcome_unreported=1, last_baseline_mismatch=mismatch))


if __name__ == '__main__':
    unittest.main()
