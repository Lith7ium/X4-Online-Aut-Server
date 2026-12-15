"""Exercise real loopback framing with a synthetic native damage adapter."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from contextlib import nullcontext
import json
import select
import socket
import time
import unittest
from unittest.mock import Mock, patch

from authority.company_combat_client import CompanyCombatClient
from authority.company_combat_frames import (HEALTH_SUBSCRIPTION_SECONDS, MAX_BATCH, MAX_COUNTER, MAX_FRAME,
                                           PVP_BURST_MAX_EXTRAS, decode_health_request, decode_health_update,
                                           decode_receipts, decode_shield_burst_preview, decode_shield_preview,
                                           encode_frame, validate_impacts)
from authority.company_combat_service import (CombatImpactRejected, CompanyCombatService, HEALTH_READ_TIMEOUT,
                                              NpcShieldTrial, SHIELD_PREVIEW_BASELINE_SECONDS, derive_combat_ticket)


def hit(sequence, target=1074, amount=26):
    return {'id': sequence, 'target_index': target, 'amount': amount}


class CompanyCombatTests(unittest.TestCase):
    def setUp(self):
        self.grants = {}
        self.first, self.second = self.grant(1073), self.grant(943)
        self.health = {1074: (30, 3600), 943: (100, 1000)}
        self.calls = []
        self.service = CompanyCombatService(self.grants.get, self.apply)
        self.addCleanup(self.service.close)

    def grant(self, index):
        ticket = f'{index:064x}'
        generation = f'{index:032x}'
        self.grants[derive_combat_ticket(ticket)] = (generation, 'b' * 32, index)
        return dict(ticket=ticket, generation=generation, epoch='b' * 32, index=index,
                    session_epoch='a' * 32)

    def apply(self, binding, target, amount):
        self.calls.append((binding[2], target, amount))
        shield, hull = self.health[target]
        result = max(shield - amount, 0), hull - max(amount - shield, 0)
        self.health[target] = result
        return result

    def open(self):
        connection = socket.create_connection(('127.0.0.1', self.service.port), timeout=1)
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.addCleanup(connection.close)
        stream = connection.makefile('rb')
        self.addCleanup(stream.close)
        return connection, stream

    def frame(self, credential, impacts, **fields):
        message = dict(kind='combat_impacts', ticket=derive_combat_ticket(credential['ticket']),
                       generation=credential['generation'], registry_epoch=credential['epoch'],
                       shooter_index=credential['index'], impacts=impacts)
        message.update(fields)
        return encode_frame(message)

    def receive(self, stream):
        return json.loads(stream.readline())['receipts']

    def health_request(self, credential, window, sequence, after_revision=None):
        request = json.loads(self.frame(credential, []))
        del request['impacts']
        request.update(kind='combat_health_read', window=window, sequence=sequence, after_revision=after_revision)
        return encode_frame(request)

    def configure_health_reads(self, begin_read, window, *, apply=None, capacity=4):
        self.service.close()
        self.service = CompanyCombatService(self.grants.get, apply or self.apply, begin_health_read=begin_read,
                                           health_window=window, max_health_reads=capacity)
        self.addCleanup(self.service.close)

    def send_health_reads(self, credentials, *, window=3, sequence=1, after_revision=None):
        connections = [self.open() for _ in credentials]
        for credential, (connection, _) in zip(credentials, connections, strict=True):
            connection.sendall(self.health_request(credential, window, sequence, after_revision))
        return connections

    def damage_subscription(self, *, capture_damage_timing=False, subscribe=True):
        baseline = dict(shield=100, maxshield=100, hull=3600, maxhull=3600)
        observation = dict(baseline, shield=75)
        begin = Mock(return_value=Mock(poll=Mock(return_value=baseline)))
        operation = Mock(poll=Mock(return_value=(75, 3600)), confirmed_health_by_target={1074: observation})
        window, pair = Mock(return_value=3), Mock(return_value=('trial',))
        self.service.close()
        self.service = CompanyCombatService(self.grants.get, lambda *_: operation, begin_health_read=begin,
                                           health_window=window, pvp_burst_pair=pair,
                                           capture_damage_timing=capture_damage_timing)
        self.addCleanup(self.service.close)
        victim = self.grant(1074)
        connection, stream = self.open()
        baseline_request = json.loads(self.health_request(victim, 3, 1))
        request = dict(baseline_request, subscribe_damage=True) if subscribe else baseline_request
        connection.sendall(encode_frame(request))
        self.service.poll()
        self.assertEqual(json.loads(stream.readline())['health'], baseline)
        return connection, stream, baseline_request, observation, pair, window

    def start_reciprocal_impacts(self, *, overlap_renewal=False):
        opponent = self.grant(1074)
        self.service.close()
        health = {ship: dict(shield=shield, hull=3600, maxshield=2366, maxhull=3600)
                  for ship, shield in ((1073, 2339), (1074, 2340))}
        operation = Mock(poll=Mock(return_value=((2340, 3600), (2339, 3600))),
                         native_serial=7, confirmed_health_by_target=health)
        apply_pair = Mock(return_value=operation)
        baseline = dict(shield=2366, hull=3600, maxshield=2366, maxhull=3600)
        self.service = CompanyCombatService(self.grants.get, self.apply, apply_opposite_directs=apply_pair,
            begin_health_read=lambda _: Mock(poll=Mock(return_value=baseline)),
            health_window=lambda _: 3, paired_shield_session=lambda: True, pvp_burst_pair=lambda *_: ('pair',),
            capture_damage_timing=True, shield_preview_trial=overlap_renewal)
        self.addCleanup(self.service.close)
        seats = [self.open(), self.open()]
        frames = [self.frame(self.first, [hit(1)]), self.frame(opponent, [hit(1, 1073)])]
        subscriptions = []
        for credential, (client, reply) in zip((self.first, opponent), seats, strict=True):
            subscription = json.loads(self.health_request(credential, 3, 1))
            subscription['subscribe_damage'] = True
            if overlap_renewal:
                subscription['shield_preview'] = True
            subscriptions.append(subscription)
            client.sendall(encode_frame(subscription))
            self.service.poll()
            self.assertEqual(json.loads(reply.readline())['health'], baseline)
        for (client, _), frame, subscription in zip(seats, frames, subscriptions, strict=True):
            renewal = encode_frame(dict(subscription, sequence=2)) if overlap_renewal else b''
            client.sendall(renewal + frame)
        self.service.poll()
        self.assertTrue(self.service.native_pending)
        apply_pair.assert_called_once_with((
            (self.grants[derive_combat_ticket(self.first['ticket'])], 1074, 26, 1),
            (self.grants[derive_combat_ticket(opponent['ticket'])], 1073, 26, 2)))
        return seats, frames, health, apply_pair

    def test_preempted_renewals_leave_room_for_both_previews_in_the_same_poll(self):
        seats, _, _, apply_pair = self.start_reciprocal_impacts(overlap_renewal=True)
        apply_pair.return_value.poll.assert_not_called()
        self.assertEqual(self.service.health_read_stats()['preempted'], 2)
        for (_, stream), revision in zip(seats, (2, 1), strict=True):
            empty = json.loads(stream.readline())
            self.assertEqual((empty['kind'], empty['sequence'], empty['health']), ('combat_health', 2, None))
            preview = json.loads(stream.readline())
            self.assertEqual((preview['kind'], preview['subscription_sequence'], preview['revision']),
                             ('combat_shield_preview', 1, revision))
        self.service.poll()
        for (_, stream), order in zip(seats, (1, 2), strict=True):
            self.assertEqual(self.receive(stream)[0]['order'], order)
            self.assertEqual(json.loads(stream.readline())['kind'], 'combat_health_update')

    def test_partial_renewal_reply_finishes_before_the_preview(self):
        send = socket.socket.send

        def partial_reply(connection, outgoing):
            if b'"health":null' in outgoing:
                return send(connection, outgoing[:12])
            return send(connection, outgoing)

        with patch.object(socket.socket, 'send', partial_reply):
            seats, _, _, apply_pair = self.start_reciprocal_impacts(overlap_renewal=True)
        for peer in self.service._peers.values():
            self.assertTrue(peer.outgoing)
            self.assertIsNone(peer.previewed_subscription)
        apply_pair.return_value.poll.return_value = None
        self.service.poll()
        for _, stream in seats:
            self.assertEqual(json.loads(stream.readline())['kind'], 'combat_health')
            self.assertEqual(json.loads(stream.readline())['kind'], 'combat_shield_preview')

    def test_opposite_directs_settle_one_native_operation_and_keep_receipts_per_shooter(self):
        seats, frames, health, apply_pair = self.start_reciprocal_impacts()
        self.service.poll()
        self.assertFalse(self.service.native_pending)
        receipts = [self.receive(reply)[0] for _, reply in seats]
        self.assertEqual([(r['order'], r['target_index'], r['shield']) for r in receipts],
                         [(1, 1074, 2340), (2, 1073, 2339)])
        self.assertEqual(self.service.damage_push_stats()['pushes_fully_written_to_local_relay'], 2)
        for ship, revision, (_, reply) in zip((1073, 1074), (2, 1), seats, strict=True):
            frame = json.loads(reply.readline())
            self.assertEqual(frame['kind'], 'combat_health_update')
            self.assertEqual((frame['health'], frame['revision']), (health[ship], revision))
        for (client, _), frame in zip(seats, frames, strict=True):
            client.sendall(frame)
        self.service.poll()
        self.service.poll()
        self.assertEqual([self.receive(reply)[0] for _, reply in seats], receipts)
        self.assertEqual(self.calls, [])
        self.assertEqual(apply_pair.call_count, 1)
        timing, = self.service.damage_push_stats()['recent_confirmed_operations']
        self.assertEqual((timing['first_order'], timing['last_order'], timing['native_serial']), (1, 2, 7))
        self.assertEqual(timing['pre_write_recipients']['active_binding'], 2)
        self.assertEqual(len(timing['opposite_frames_received_s']), 2)

    def test_full_receipt_must_precede_damage_and_a_blocked_peer_cannot_delay_the_other(self):
        seats, _, health, _ = self.start_reciprocal_impacts()
        peer = next(p for p in self.service._peers.values() if p.binding[2] == 1073)
        send = socket.socket.send
        writes = []

        def partial(connection, data):
            if connection is not peer.connection:
                return send(connection, data)
            writes.append(len(data))
            if len(writes) == 1:
                return send(connection, data[:1])
            if len(writes) == 3:
                raise BlockingIOError
            return send(connection, data)

        with patch.object(socket.socket, 'send', partial):
            self.service.poll()
            self.assertEqual(len(writes), 1)
            self.assertTrue(peer.outgoing)
            self.assertIsNotNone(peer.latest_update)
            self.assertEqual(self.service.damage_push_stats()['pushes_fully_written_to_local_relay'], 1)
            self.assertEqual(self.receive(seats[1][1])[0]['order'], 2)
            self.assertEqual(json.loads(seats[1][1].readline())['health'], health[1074])
            self.service.poll()
            self.assertEqual(len(writes), 3)
            self.assertEqual(self.receive(seats[0][1])[0]['order'], 1)
            self.assertEqual(peer.outgoing, b'')
            self.assertIsNotNone(peer.latest_update)
            self.assertEqual(self.service.damage_push_stats()['pushes_first_byte_sent'], 1)
            self.service.poll()
            self.assertEqual(len(writes), 4)
            self.assertEqual(json.loads(seats[0][1].readline())['health'], health[1073])
            self.assertIsNone(peer.latest_update)
            self.assertEqual(self.service.damage_push_stats()['pushes_fully_written_to_local_relay'], 2)

    def test_revocation_between_receipt_and_update_suppresses_the_update(self):
        seats, _, _, _ = self.start_reciprocal_impacts()
        peer = next(p for p in self.service._peers.values() if p.binding[2] == 1073)
        send = socket.socket.send

        def revoke_after_receipt(connection, data):
            written = send(connection, data)
            if connection is peer.connection:
                self.grants.pop(peer.ticket)
            return written

        with patch.object(socket.socket, 'send', revoke_after_receipt):
            self.service.poll()
        self.assertEqual(self.receive(seats[0][1])[0]['order'], 1)
        self.assertEqual(seats[0][1].readline(), b'')
        self.assertNotIn(peer.connection, self.service._peers)
        self.assertFalse(self.service.poisoned)

    def test_opposite_refusal_falls_back_and_unknown_never_reapplies(self):
        opponent = self.grant(1074)
        self.health[1073] = 100, 3600
        for outcome in ('refused', 'partial', 'disconnect'):
            with self.subTest(outcome=outcome):
                self.service.close()
                self.calls.clear()
                operation = Mock(poll=Mock(return_value=((4, 3600), (74, 3600))))
                if outcome == 'refused':
                    operation.poll.side_effect = CombatImpactRejected()
                elif outcome == 'partial':
                    operation.poll.return_value = ((4, 3600),)
                adapter = Mock(return_value=operation)
                self.service = CompanyCombatService(self.grants.get, self.apply, apply_opposite_directs=adapter,
                    paired_shield_session=lambda: True, pvp_burst_pair=lambda *_: ('pair',))
                self.addCleanup(self.service.close)
                seats = [self.open(), self.open()]
                frames = [self.frame(self.first, [hit(1)]), self.frame(opponent, [hit(1, 1073)])]
                for (client, _), frame in zip(seats, frames, strict=True):
                    client.sendall(frame)
                self.service.poll()
                if outcome == 'disconnect':
                    client, stream = seats[1]
                    stream.close()
                    client.close()
                with self.assertLogs('authority.company_combat_service', level='ERROR') if outcome == 'partial' else nullcontext():
                    for _ in range(3):
                        self.service.poll()
                receipt = self.receive(seats[0][1])[0]
                self.assertEqual(receipt['status'], 'unknown' if outcome == 'partial' else 'confirmed')
                if outcome == 'disconnect':
                    seats[1] = self.open()
                    seats[1][0].sendall(frames[1])
                    self.service.poll()
                second_receipt = self.receive(seats[1][1])[0]
                self.assertEqual((second_receipt['order'], second_receipt['status']),
                                 (2, 'unknown' if outcome == 'partial' else 'confirmed'))
                if outcome == 'partial':
                    for (client, _), frame in zip(seats, frames, strict=True):
                        client.sendall(frame)
                    for _ in range(2):
                        self.service.poll()
                    self.assertEqual([self.receive(reply)[0] for _, reply in seats], [receipt, second_receipt])
                self.assertEqual(len(self.calls), 2 if outcome == 'refused' else 0)
                self.assertEqual(adapter.call_count, 1)
                self.assertEqual(self.service.poisoned, outcome == 'partial')

    def test_interrupted_pair_cannot_anchor_followups_after_its_direct_hits_settle(self):
        opponent = self.grant(1074)
        current_pair = ('same seats',)
        operation = Mock(poll=Mock(side_effect=[None, ((2340, 3600), (2340, 3600))]))
        self.service.close()
        self.service = CompanyCombatService(
            self.grants.get, self.apply, apply_opposite_directs=lambda _: operation,
            pvp_burst_pair=lambda *_: current_pair, paired_shield_session=lambda: True)
        self.addCleanup(self.service.close)
        first, reverse = self.open(), self.open()
        first[0].sendall(self.frame(self.first, [hit(1)]))
        reverse[0].sendall(self.frame(opponent, [hit(1, 1073)]))
        self.service.poll()
        self.assertTrue(self.service.native_pending)
        current_pair = None
        self.service.poll()
        current_pair = ('same seats',)
        self.service.poll()
        for _, stream in (first, reverse):
            self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')
        first[0].sendall(self.frame(self.first, [dict(hit(2), pvp_anchor=1)]))
        self.service.poll()
        self.assertEqual(self.receive(first[1])[0]['status'], 'rejected')
        self.assertEqual(self.calls, [])

    def test_opposite_trial_does_not_wait_for_a_missing_report(self):
        self.service.close()
        apply_pair = Mock()
        self.service = CompanyCombatService(self.grants.get, self.apply, apply_opposite_directs=apply_pair,
            paired_shield_session=lambda: True, pvp_burst_pair=lambda *_: ('pair',))
        self.addCleanup(self.service.close)
        client, reply = self.open()
        client.sendall(self.frame(self.first, [hit(1)]))
        self.service.poll()
        self.assertEqual(self.receive(reply)[0]['status'], 'confirmed')
        apply_pair.assert_not_called()

    def test_opposite_trial_rejects_nonreciprocal_or_noncurrent_pairs(self):
        opponent = self.grant(1074)
        self.health[1073] = 100, 3600
        for reason in ('extra_seat', 'nonreciprocal', 'unavailable_target'):
            with self.subTest(reason=reason):
                self.service.close()
                self.calls.clear()
                adapter = Mock()
                self.service = CompanyCombatService(self.grants.get, self.apply, apply_opposite_directs=adapter,
                    paired_shield_session=lambda: reason != 'extra_seat',
                    pvp_burst_pair=lambda binding, target: None if reason == 'unavailable_target'
                                                         and binding[2] == 1074 else ('pair',))
                self.addCleanup(self.service.close)
                left, left_reply = self.open()
                right, right_reply = self.open()
                left.sendall(self.frame(self.first, [hit(1)]))
                right.sendall(self.frame(opponent, [hit(1, 943 if reason == 'nonreciprocal' else 1073)]))
                self.service.poll()
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(self.receive(left_reply)[0]['order'], 1)
                self.service.poll()
                self.assertEqual(self.receive(right_reply)[0]['order'], 2)
                adapter.assert_not_called()

    def test_only_subscribed_target_gets_the_final_native_read_once(self):
        _, stream, baseline, observation, _, _ = self.damage_subscription()
        (legacy, legacy_reply), = self.send_health_reads([self.second])
        self.service.poll()
        self.assertIsNotNone(json.loads(legacy_reply.readline())['health'])
        shot = hit(1, amount=25)
        shooter, receipts = self.send_impacts(self.first, [shot], polls=2)
        self.assertEqual(self.receive(receipts)[0]['status'], 'confirmed')
        target_binding = self.grants[baseline['ticket']]
        window, sequence, _, health = decode_health_update(json.loads(stream.readline()), target_binding)
        self.assertEqual((window, sequence, health), (3, 1, dict(observation, revision=1)))
        shooter.sendall(self.frame(self.first, [shot]))
        self.service.poll()
        self.assertEqual(self.receive(receipts)[0]['order'], 1)
        self.assertEqual(select.select([stream, legacy], [], [], 0)[0], [])
        self.assertEqual(self.service.damage_push_stats(), dict(
            native_operation_attempts=1, pre_write_recipient_bindings=1,
            independent_readback_pushes_staged=1, pushes_with_native_capture_time=0,
            fresh_readbacks_after_slow_operation=0, pushes_expired_before_first_byte=0,
            pushes_first_byte_sent=1, pushes_fully_written_to_local_relay=1))

    def test_optional_display_errors_do_not_change_the_shooter_receipt(self):
        victim, _, _, _, pair, window = self.damage_subscription()
        # This failure occurs after native dispatch, before publishing its target's state.
        pair.side_effect = [('trial',), OSError('encounter unavailable')]
        shooter, receipts = self.send_impacts(self.first, [hit(1, amount=25)], polls=2)
        self.assertEqual(self.receive(receipts)[0]['status'], 'confirmed')
        # Losing the health window before a second dispatch only retires the subscription.
        window.side_effect = ValueError('seat unavailable')
        shooter.sendall(self.frame(self.first, [hit(2, amount=25)]))
        for _ in range(2):
            self.service.poll()
        self.assertEqual(self.receive(receipts)[0]['status'], 'confirmed')
        self.assertFalse(self.service.poisoned)
        self.assertEqual(select.select([victim], [], [], 0)[0], [])

    def test_damage_subscription_requires_an_explicit_full_read(self):
        request = json.loads(self.health_request(self.first, 3, 1))
        for changed in (dict(subscribe_damage=1), dict(subscribe_damage=False),
                        dict(subscribe_damage=True, after_revision=0)):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                decode_health_request(dict(request, **changed))

    def test_coalesced_subscribed_read_and_impacts_keep_reply_and_peer_order(self):
        for renewal in (dict(subscribe_damage=True), dict(after_revision=0)):
            with self.subTest(renewal=renewal):
                client, stream, request, *_ = self.damage_subscription()
                peer, = self.service._peers.values()
                original = peer.subscription
                self.service._apply_impact = self.apply
                other, replies = self.open()
                frame = self.frame(self.grant(1074), [hit(1, 943)])
                client.sendall(encode_frame(dict(request, sequence=2, **renewal)) + frame)
                other.sendall(self.frame(self.first, [hit(1)]))
                self.service.poll()
                empty = json.loads(stream.readline())
                self.assertEqual((empty['kind'], empty['sequence'], empty['health'], empty['revision']),
                                 ('combat_health', 2, None, None))
                self.assertIs(peer.subscription, original)
                self.assertEqual(self.service.health_read_stats()['preempted'], 1)
                self.assertEqual(self.service.health_read_stats()['native_started'], 1)
                receipt, = self.receive(stream)
                self.assertEqual((receipt['order'], receipt['status']), (1, 'confirmed'))
                self.service.poll()
                self.assertEqual(self.receive(replies)[0]['order'], 2)

    def test_split_impact_preempts_active_renewal_only_after_validation(self):
        client, stream, request, *_ = self.damage_subscription()
        peer, = self.service._peers.values()
        self.assertEqual(self.service.bound_input_readers(), (peer.connection,))
        original = peer.subscription
        pending = Mock(poll=Mock(return_value=None))
        self.service._begin_health_read.return_value = pending
        impact = self.frame(self.grant(1074), [hit(1, 943)])
        client.sendall(encode_frame(dict(request, sequence=2, subscribe_damage=True)) + impact[:-1])
        self.service.poll()
        pending.poll.assert_called_once_with()
        self.assertEqual(self.service.bound_input_readers(), (peer.connection,))
        bad, rejected = self.open()
        bad.sendall(self.frame(self.first, [hit(2)]))
        self.service.poll()
        self.assertEqual(rejected.readline(), b'')
        pending.cancel.assert_not_called()
        self.assertFalse(select.select([client], [], [], 0)[0])
        client.sendall(impact[-1:])
        self.service.poll()
        pending.cancel.assert_called_once_with()
        self.assertTrue(self.service.native_pending)
        self.assertEqual(self.service.bound_input_readers(), ())
        self.assertIsNone(json.loads(stream.readline())['health'])
        self.assertIs(peer.subscription, original)
        self.service.poll()
        self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')
        self.assertEqual(self.service.health_read_stats()['preempted'], 1)

    def test_first_subscription_other_requests_and_id_gaps_do_not_preempt(self):
        for case in ('first', 'other_request', 'gap', 'new_window'):
            with self.subTest(case=case):
                client, stream, request, health, _, window = self.damage_subscription(subscribe=case != 'first')
                pending = Mock(poll=Mock(return_value=None))
                self.service._begin_health_read.return_value = pending
                if case == 'new_window':
                    window.return_value = 4
                renewal = dict(request, window=window.return_value, sequence=2, subscribe_damage=True)
                following = (encode_frame(dict(renewal, sequence=3)) if case == 'other_request'
                             else self.frame(self.grant(1074), [hit(2 if case == 'gap' else 1, 943)]))
                client.sendall(encode_frame(renewal) + following)
                self.service.poll()
                self.service.poll()
                pending.cancel.assert_not_called()
                self.assertEqual(self.service.health_read_stats()['preempted'], 0)
                self.assertFalse(select.select([client], [], [], 0)[0])
                pending.poll.return_value = health
                self.service.poll()
                self.assertEqual(json.loads(stream.readline())['health'], health)
                self.service.poll()
                if case == 'other_request':
                    self.assertEqual(json.loads(stream.readline())['sequence'], 3)
                elif case == 'gap':
                    self.assertEqual(stream.readline(), b'')
                else:
                    self.service.poll()
                    self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')

    def test_subscribed_lookahead_rejects_changed_admission_or_invalid_impact(self):
        for impact in (self.frame(self.first, [hit(1)]), self.frame(self.grant(1074), [hit(1, 943, amount=0)])):
            with self.subTest(impact=impact):
                client, stream, request, *_ = self.damage_subscription()
                client.sendall(encode_frame(dict(request, sequence=2, subscribe_damage=True)) + impact)
                self.service.poll()
                self.assertEqual(stream.readline(), b'')
                self.assertEqual(self.service.health_read_stats()['preempted'], 0)
                self.assertEqual(self.service.damage_push_stats()['native_operation_attempts'], 0)

    def _preview_fixture(self, *, enabled=True, requested=True, shield=100, burst=False, group=None):
        baseline = dict(shield=shield, maxshield=max(100, shield), hull=3600, maxhull=3600)
        after = dict(baseline, shield=max(shield - 26, 0))
        operation = Mock(poll=Mock(return_value=None), confirmed_health_by_target={1074: after})
        roster = Mock(return_value=True)
        pair = Mock(return_value=('pair',))
        window = Mock(return_value=3)
        apply = Mock(return_value=operation)
        self.service.close()
        self.service = CompanyCombatService(self.grants.get, apply, apply_impacts=group,
            begin_health_read=lambda _: Mock(poll=Mock(return_value=baseline)),
            health_window=window, pvp_burst_pair=pair, paired_shield_session=roster if enabled else None,
            shield_preview_trial=enabled, capture_damage_timing=True)
        self.addCleanup(self.service.close)
        credential = self.grant(1074)
        victim, updates = self.open()
        request = dict(json.loads(self.health_request(credential, 3, 1)), subscribe_damage=True)
        if requested:
            request['shield_preview'] = True
        if burst:
            request['shield_burst_preview'] = True
        victim.sendall(encode_frame(request))
        self.service.poll()
        frame = json.loads(updates.readline())
        self.assertEqual(frame['health'], baseline)
        self.assertFalse('shield_preview' in frame)
        return victim, updates, self.grants[request['ticket']], operation, roster, pair, window, apply

    def _confirmed_direct(self, *, burst=True, shield=1000):
        group = Mock(return_value=Mock(poll=Mock(return_value=None)))
        victim, updates, binding, operation, roster, pair, _, apply = self._preview_fixture(
            shield=shield, burst=burst, group=group)
        shooter, replies = self.open()
        shooter.sendall(self.frame(self.first, [hit(1)]))
        self.service.poll()
        self.assertEqual(json.loads(updates.readline())['kind'], 'combat_shield_preview')
        operation.poll.return_value = (shield - 26, 3600)
        self.service.poll()
        self.assertEqual(self.receive(replies)[0]['status'], 'confirmed')
        self.assertEqual(json.loads(updates.readline())['revision'], 1)
        return victim, updates, binding, shooter, replies, roster, pair, apply, group

    def test_burst_preview_32_then_one_uses_each_independent_push_once(self):
        victim, updates, binding, shooter, replies, _, _, apply, group = self._confirmed_direct()
        for start, count, operation in ((2, 32, group.return_value), (34, 1, Mock(poll=Mock(return_value=None)))):
            if count == 1:
                apply.return_value = operation
            packet = self.frame(self.first, [dict(hit(i), pvp_anchor=1) for i in range(start, start + count)])
            shooter.sendall(packet)
            self.service.poll()
            frame = json.loads(updates.readline())
            end = start + count - 1
            self.assertEqual(decode_shield_burst_preview(frame, binding),
                             (3, 1, frame['elapsed_ms'], end, start - 1, count))
            self.service.poll()
            self.assertFalse(select.select([victim, shooter], [], [], 0)[0])
            results = tuple((1000 - 26 * order, 3600) for order in range(start, end + 1))
            operation.poll.return_value = results if count > 1 else results[0]
            operation.confirmed_health_by_target = {1074: dict(shield=results[-1][0], maxshield=1000,
                                                               hull=3600, maxhull=3600)}
            self.service.poll()
            receipts = self.receive(replies)
            self.assertEqual([r['order'] for r in receipts], list(range(start, end + 1)))
            self.assertEqual(json.loads(updates.readline())['revision'], end)
            shooter.sendall(packet)
            self.service.poll()
            self.assertEqual(self.receive(replies), receipts)
            self.assertFalse(select.select([victim], [], [], 0)[0])
        timings = self.service.damage_push_stats()['recent_confirmed_operations']
        self.assertEqual([row['preview_first_writes_s'][0][0] for row in timings], [1, 33, 34])
        group.assert_called_once()
        self.assertEqual(apply.call_count, 2)

    def test_refused_group_can_settle_serially_without_previewing_the_same_debits_again(self):
        victim, updates, _, shooter, replies, _, _, apply, group = self._confirmed_direct()
        shooter.sendall(self.frame(self.first, [dict(hit(i), pvp_anchor=1) for i in (2, 3)]))
        self.service.poll()
        self.assertEqual(json.loads(updates.readline())['revision'], 3)
        group.return_value.poll.side_effect = CombatImpactRejected()
        self.service.poll()
        for shield in (948, 922):
            final = dict(shield=shield, maxshield=1000, hull=3600, maxhull=3600)
            apply.return_value = Mock(poll=Mock(return_value=(shield, 3600)), confirmed_health_by_target={1074: final})
            self.service.poll()
            self.assertFalse(select.select([victim], [], [], 0)[0])
            self.service.poll()
            self.assertEqual(json.loads(updates.readline())['health'], final)
        self.assertEqual([item['order'] for item in self.receive(replies)], [2, 3])
        timings = self.service.damage_push_stats()['recent_confirmed_operations']
        self.assertEqual([order for row in timings for order, _ in row.get('preview_first_writes_s', ())], [1, 3])

    def test_burst_preview_requires_valid_pair_positive_remainder_and_explicit_opt_in(self):
        for reason in ('old_client', 'zero_shield', 'roster', 'pair', 'expired', 'partial'):
            with self.subTest(reason=reason):
                victim, _, _, shooter, _, roster, pair, _, group = self._confirmed_direct(
                    burst=reason != 'old_client', shield=78 if reason == 'zero_shield' else 100)
                tail = [dict(hit(i), pvp_anchor=1) for i in (2, 3)]
                if reason == 'roster':
                    roster.return_value = False
                elif reason == 'pair':
                    pair.return_value = ('different',)
                elif reason == 'partial':
                    tail.append(hit(4))
                shooter.sendall(self.frame(self.first, tail))
                elapsed = SHIELD_PREVIEW_BASELINE_SECONDS + .1 if reason == 'expired' else 0
                with patch('authority.company_combat_service.time.monotonic', return_value=time.monotonic() + elapsed):
                    self.service.poll()
                self.assertFalse(select.select([victim], [], [], 0)[0])
                if reason != 'pair':
                    group.assert_called_once()

    def test_burst_subscription_requires_both_flags_as_boolean_true(self):
        request = dict(json.loads(self.health_request(self.first, 3, 1)), subscribe_damage=True,
                       shield_burst_preview=True)
        for fields in ({}, dict(shield_preview=False), dict(shield_preview=True, shield_burst_preview=1)):
            with self.assertRaises(ValueError):
                decode_health_request(dict(request, **fields))

    def test_preview_precedes_native_confirmation_with_exactly_the_same_damage_revision(self):
        victim, updates, binding, operation, _, _, _, apply = self._preview_fixture()
        shooter, replies = self.open()
        frame = self.frame(self.first, [hit(1)])
        shooter.sendall(frame)
        self.service.poll()
        operation.poll.assert_not_called()
        self.assertTrue(self.service.native_pending)
        preview = json.loads(updates.readline())
        self.assertEqual(decode_shield_preview(preview, binding), (3, 1, preview['elapsed_ms'], 1, 26))
        self.assertEqual(select.select([shooter], [], [], 0)[0], [])
        self.assertEqual(self.service.damage_push_stats()['pushes_first_byte_sent'], 0)
        self.service.poll()
        self.assertEqual(select.select([victim], [], [], 0)[0], [])
        operation.poll.return_value = (74, 3600)
        self.service.poll()
        receipts = self.receive(replies)
        self.assertEqual((receipts[0]['status'], receipts[0]['order']), ('confirmed', preview['revision']))
        update = decode_health_update(json.loads(updates.readline()), binding)
        self.assertEqual(update[-1]['revision'], preview['revision'])
        self.assertEqual(update[-1]['shield'], 74)
        timing, = self.service.damage_push_stats()['recent_confirmed_operations']
        (order, written_at), = timing['preview_first_writes_s']
        self.assertEqual(order, preview['revision'])
        self.assertLessEqual(timing['operation_started_s'], written_at)
        self.assertLessEqual(written_at, timing['confirmed_s'])
        shooter.sendall(frame)
        self.service.poll()
        self.assertEqual(self.receive(replies), receipts)
        self.assertEqual(select.select([victim], [], [], 0)[0], [])
        apply.assert_called_once()

    def _staggered_preview_fixture(self, *, left_shield=100, group=None, paired_group=None):
        baseline = dict(shield=100, maxshield=100, hull=3600, maxhull=3600)
        after = dict(baseline, shield=74)
        first = Mock(poll=Mock(return_value=None), confirmed_health_by_target={1074: after})
        second = Mock(poll=Mock(return_value=None), confirmed_health_by_target={1073: after})
        apply = Mock(side_effect=(first, second))
        paired_apply = Mock()
        roster = Mock(return_value=True)
        window = Mock(return_value=3)
        self.service.close()
        self.service = CompanyCombatService(self.grants.get, apply, apply_opposite_directs=paired_apply, apply_impacts=group,
            apply_opposite_bursts=paired_group,
            begin_health_read=lambda binding: Mock(poll=Mock(return_value=dict(
                baseline, shield=left_shield if binding[2] == 1073 else 100))),
            health_window=window, paired_shield_session=roster, pvp_burst_pair=lambda *_: ('pair',),
            shield_preview_trial=True, capture_damage_timing=True)
        self.addCleanup(self.service.close)
        other = self.grant(1074)
        left = self.open()
        right = self.open()
        for (connection, stream), credential in ((left, self.first), (right, other)):
            request = json.loads(self.health_request(credential, 3, 1))
            if group is not None:
                request['shield_burst_preview'] = True
            connection.sendall(encode_frame(dict(request, subscribe_damage=True, shield_preview=True)))
            self.service.poll()
            self.assertIsNotNone(json.loads(stream.readline())['health'])
        left[0].sendall(self.frame(self.first, [hit(1)]))
        self.service.poll()
        self.assertEqual(json.loads(right[1].readline())['revision'], 1)
        return left, right, other, first, second, apply, paired_apply, roster, window

    def _confirmed_opposing_directs(self, group, paired_group=None):
        left, right, other, first, second, *_ = self._staggered_preview_fixture(group=group, paired_group=paired_group)
        right[0].sendall(self.frame(other, [hit(1, 1073)]))
        self.service.poll()
        self.assertEqual(json.loads(left[1].readline())['revision'], 2)
        for operation, shooter, victim in ((first, left, right), (second, right, left)):
            operation.poll.return_value = (74, 3600)
            self.service.poll()
            self.assertEqual(self.receive(shooter[1])[0]['status'], 'confirmed')
            self.assertEqual(json.loads(victim[1].readline())['kind'], 'combat_health_update')
            self.service.poll()
        return left, right, other

    def _opposing_tails(self, paired_group=None):
        first_tail, second_tail = (Mock(poll=Mock(return_value=None), confirmed_health_by_target={
            target: dict(shield=22, maxshield=100, hull=3600, maxhull=3600)
        }) for target in (1074, 1073))
        group = Mock(side_effect=(first_tail, second_tail))
        left, right, other = self._confirmed_opposing_directs(group, paired_group)
        left[0].sendall(self.frame(self.first, [dict(hit(i), pvp_anchor=1) for i in (2, 3)]))
        if paired_group is not None:
            right[0].sendall(self.frame(other, [dict(hit(i, 1073), pvp_anchor=1) for i in (2, 3)]))
        self.service.poll()
        self.assertEqual(json.loads(right[1].readline())['revision'], 4)
        if paired_group is not None:
            self.assertEqual(json.loads(left[1].readline())['revision'], 6)
        return left, right, other, first_tail, second_tail, group

    def _renew_burst_recipient(self, right, credential, *, opt_in=True, **changes):
        health = dict(shield=74, maxshield=100, hull=3600, maxhull=3600)
        health.update(changes)
        request = json.loads(self.health_request(credential, 3, 2))
        request.update(subscribe_damage=True, shield_preview=True)
        if opt_in:
            request['shield_burst_preview'] = True
        read = Mock(poll=Mock(return_value=health))
        with patch.object(self.service, '_begin_health_read', return_value=read):
            right[0].sendall(encode_frame(request))
            self.service.poll()
        reply = json.loads(right[1].readline())
        self.assertEqual((reply['health'], reply['revision']), (health, 2))
        return self.grants[request['ticket']]

    def test_equal_renewal_between_opposite_hits_and_bursts_follows_global_revision(self):
        # The right pilot took hit 1. Hit 2 affected only the left pilot.
        paired = Mock(return_value=Mock(poll=Mock(return_value=None)))
        left, right, other = self._confirmed_opposing_directs(Mock(), paired)
        binding = self._renew_burst_recipient(right, other)
        for connection, credential, target in ((left[0], self.first, 1074), (right[0], other, 1073)):
            connection.sendall(self.frame(credential, [dict(hit(i, target), pvp_anchor=1) for i in (2, 3)]))
        self.service.poll()
        paired.assert_called_once()
        self.assertEqual(json.loads(left[1].readline())['revision'], 6)
        self.assertTrue(select.select([right[0]], [], [], 0)[0], 'renewed pilot missed the preview')
        preview = json.loads(right[1].readline())
        self.assertEqual(decode_shield_burst_preview(preview, binding),
                         (3, 2, preview['elapsed_ms'], 4, 2, 2))

    def test_changed_health_or_lost_opt_in_retires_burst_on_renewal(self):
        for change in (dict(shield=75), dict(maxshield=101), dict(hull=3599),
                       dict(maxhull=3601), dict(opt_in=False)):
            with self.subTest(change=change):
                group = Mock(return_value=Mock(poll=Mock(return_value=None)))
                left, right, other = self._confirmed_opposing_directs(group)
                self._renew_burst_recipient(right, other, **change)
                left[0].sendall(self.frame(self.first, [dict(hit(i), pvp_anchor=1) for i in (2, 3)]))
                self.service.poll()
                group.assert_called_once()
                self.assertFalse(select.select([right[0]], [], [], 0)[0])

    def test_matching_renewal_does_not_extend_original_burst_deadline(self):
        group = Mock(return_value=Mock(poll=Mock(return_value=None)))
        left, right, other = self._confirmed_opposing_directs(group)
        now = time.monotonic()
        with patch('authority.company_combat_service.time.monotonic', return_value=now + 4):
            self._renew_burst_recipient(right, other)
        with patch('authority.company_combat_service.time.monotonic', return_value=now + 5.1):
            left[0].sendall(self.frame(self.first, [dict(hit(i), pvp_anchor=1) for i in (2, 3)]))
            self.service.poll()
            group.assert_called_once()
            self.assertFalse(select.select([right[0]], [], [], 0)[0])

    def test_two_anchored_bursts_settle_together_with_individual_receipts(self):
        health = dict(shield=22, maxshield=100, hull=3600, maxhull=3600)
        operation = Mock(poll=Mock(return_value=((48, 3600), (22, 3600)) * 2),
                         confirmed_health_by_target={1073: health, 1074: health}, native_serial=3)
        paired = Mock(return_value=operation)
        left, right, other, _, _, group = self._opposing_tails(paired)
        self.assertEqual([row[1:] for row in paired.call_args.args[0]], [
            (1074, 26, 3), (1074, 26, 4), (1073, 26, 5), (1073, 26, 6)])
        self.service.poll()
        receipts = [self.receive(stream) for _, stream in (left, right)]
        for rows, start in zip(receipts, (3, 5), strict=True):
            self.assertEqual([(r['order'], r['shield'], r['status']) for r in rows],
                             [(start, 48, 'confirmed'), (start + 1, 22, 'confirmed')])
        self.service.poll()
        for (_, stream), revision in ((left, 6), (right, 4)):
            update = json.loads(stream.readline())
            self.assertEqual((update['kind'], update['revision'], update['health']),
                             ('combat_health_update', revision, health))
        timing = self.service.damage_push_stats()['recent_confirmed_operations'][-1]
        self.assertEqual((timing['first_order'], timing['last_order'], timing['native_serial']), (3, 6, 3))
        right[0].sendall(self.frame(other, [dict(hit(i, 1073), pvp_anchor=1) for i in (2, 3)]))
        self.service.poll()
        self.assertEqual(self.receive(right[1]), receipts[1])
        paired.assert_called_once()
        group.assert_not_called()

        # A global cursor is not a request for an independent read. The
        # earlier victim last changed at 4 even though order 6 has settled.
        right[0].sendall(self.health_request(other, 3, 2, after_revision=5))
        self.service.poll()
        self.assertIsNone(json.loads(right[1].readline())['health'])
        for (client, stream), credential in ((left, self.first), (right, other)):
            client.sendall(self.health_request(credential, 3, 3))
            self.service.poll()
            refreshed = json.loads(stream.readline())
            self.assertEqual(refreshed['revision'], 6)
            self.assertIsNotNone(refreshed['health'])

    def test_opposing_burst_preflight_refusal_reuses_reserved_orders(self):
        operation = Mock(poll=Mock(side_effect=CombatImpactRejected()))
        paired = Mock(return_value=operation)
        left, right, _, first, second, group = self._opposing_tails(paired)
        self.service.poll()
        for pending, shooter, victim, start in ((first, left, right, 3), (second, right, left, 5)):
            self.service.poll()
            pending.poll.return_value = ((48, 3600), (22, 3600))
            self.service.poll()
            self.assertEqual([r['order'] for r in self.receive(shooter[1])], [start, start + 1])
            self.assertEqual(json.loads(victim[1].readline())['kind'], 'combat_health_update')
        paired.assert_called_once()
        self.assertEqual(group.call_count, 2)

    def test_incomplete_reciprocal_result_fences_both_groups(self):
        operation = Mock(poll=Mock(return_value=((48, 3600), (22, 3600))))
        paired = Mock(return_value=operation)
        left, right, _, _, _, group = self._opposing_tails(paired)
        with self.assertLogs(level='ERROR'):
            self.service.poll()
        for _, stream in (left, right):
            self.assertEqual([r['status'] for r in self.receive(stream)], ['unknown', 'unknown'])
        self.assertTrue(self.service.poisoned)
        group.assert_not_called()

    def test_queued_opposite_tail_can_preview_but_cannot_write_before_prior_receipts(self):
        left, right, other, first, second, group = self._opposing_tails()
        packet = self.frame(other, [dict(hit(i, 1073), pvp_anchor=1) for i in (2, 3)])
        right[0].sendall(packet)
        self.service.poll()
        preview = json.loads(left[1].readline())
        self.assertEqual((preview['kind'], preview['revision'], preview['base_revision'], preview['hit_count']),
                         ('combat_shield_burst_preview', 6, 2, 2))
        self.assertEqual(self.service._settled_order, 2)
        group.assert_called_once()
        second.poll.assert_not_called()
        for operation, shooter, victim, start in ((first, left, right, 3), (second, right, left, 5)):
            operation.poll.return_value = ((48, 3600), (22, 3600))
            self.service.poll()
            receipts = self.receive(shooter[1])
            self.assertEqual([r['order'] for r in receipts], [start, start + 1])
            self.assertTrue(all(r['status'] == 'confirmed' for r in receipts))
            update = json.loads(victim[1].readline())
            self.assertEqual((update['kind'], update['revision']), ('combat_health_update', start + 1))
            self.service.poll()
            self.assertFalse(select.select([left[0], right[0]], [], [], 0)[0])
        right[0].sendall(packet)
        self.service.poll()
        self.assertEqual(self.receive(right[1]), receipts)
        self.assertEqual(group.call_count, 2)

    def test_queued_tail_that_could_exhaust_shield_gets_no_reservation(self):
        left, right, other, _, _, group = self._opposing_tails()
        right[0].sendall(self.frame(other, [dict(hit(i, 1073), pvp_anchor=1) for i in (2, 3, 4)]))
        self.service.poll()
        self.assertIsNone(self.service._batches[1].reserved_preview)
        self.assertEqual(self.service._order, 4)
        self.assertFalse(select.select([left[0], right[0]], [], [], 0)[0])
        group.assert_called_once()

    def test_previewed_queued_group_refusal_rechecks_each_reserved_hit(self):
        left, right, other, first, second, group = self._opposing_tails()
        packet = self.frame(other, [dict(hit(i, 1073), pvp_anchor=1) for i in (2, 3)])
        right[0].sendall(packet)
        self.service.poll()
        self.assertEqual(json.loads(left[1].readline())['revision'], 6)
        first.poll.return_value = ((48, 3600), (22, 3600))
        self.service.poll()
        self.assertEqual([r['order'] for r in self.receive(left[1])], [3, 4])
        self.assertEqual(json.loads(right[1].readline())['revision'], 4)
        self.service.poll()
        second.poll.side_effect = CombatImpactRejected()
        self.service.poll()
        self.assertEqual(group.call_count, 2)
        self.assertEqual(self.service._settled_order, 4)
        serial = Mock(poll=Mock(return_value=(48, 3600)), confirmed_health_by_target={
            1073: dict(shield=48, maxshield=100, hull=3600, maxhull=3600)})
        self.service._apply_impact.side_effect = [serial]
        self.service.poll()
        self.assertFalse(select.select([left[0], right[0]], [], [], 0)[0])
        self.service.poll()
        update = json.loads(left[1].readline())
        self.assertEqual((update['kind'], update['revision']), ('combat_health_update', 5))
        self.service._pvp_burst_pair = lambda *_: None
        self.service.poll()
        receipts = self.receive(right[1])
        self.assertEqual([(r['order'], r['status']) for r in receipts], [(5, 'confirmed'), (6, 'rejected')])
        self.assertEqual(self.service._apply_impact.call_count, 3)  # Two direct hits and the first serial hit.
        self.assertFalse(select.select([left[0], right[0]], [], [], 0)[0])

    @patch('time.monotonic', return_value=100.0)
    def test_staggered_reciprocal_singleton_previews_while_first_adapter_is_pending(self, clock):
        (left, left_stream), (right, right_stream), credential, first, second, apply, paired, _, _ = (
            self._staggered_preview_fixture())
        reply = self.frame(credential, [hit(1, 1073)])
        clock.return_value += .256
        right.sendall(reply)
        self.service.poll()
        preview = json.loads(left_stream.readline())
        self.assertEqual(decode_shield_preview(preview, self.grants[derive_combat_ticket(self.first['ticket'])]),
                         (3, 1, 256, 2, 26))
        self.assertTrue(self.service.native_pending)
        self.assertEqual(self.service._settled_order, 0)
        apply.assert_called_once()
        paired.assert_not_called()
        second.poll.assert_not_called()
        self.assertEqual(select.select([left, right], [], [], 0)[0], [])

        clock.return_value += .521
        first.poll.return_value = (74, 3600)
        self.service.poll()
        first_receipt, = self.receive(left_stream)
        self.assertEqual((first_receipt['order'], first_receipt['status']), (1, 'confirmed'))
        self.assertEqual(json.loads(right_stream.readline())['revision'], 1)
        self.service.poll()
        self.assertEqual(apply.call_count, 2)
        self.assertEqual(select.select([left, right], [], [], 0)[0], [])
        clock.return_value += .500
        second.poll.return_value = (74, 3600)
        self.service.poll()
        final, = self.receive(right_stream)
        self.assertEqual((final['order'], final['status'], final['shield']), (preview['revision'], 'confirmed', 74))
        update = json.loads(left_stream.readline())
        self.assertEqual((update['kind'], update['revision']), ('combat_health_update', preview['revision']))
        timing = self.service.damage_push_stats()['recent_confirmed_operations'][-1]
        self.assertEqual(timing['preview_first_writes_s'], ((2, 100.256),))
        self.assertAlmostEqual(timing['operation_started_s'] - 100.256, .521)

        # A retry on a new socket gets only the original receipt.
        retry, retry_stream = self.open()
        retry.sendall(reply)
        self.service.poll()
        self.assertEqual(self.receive(retry_stream), [final])
        self.assertEqual(select.select([left], [], [], 0)[0], [])
        self.assertEqual(apply.call_count, 2)

    def test_staggered_reciprocal_preview_skips_ineligible_acceptance(self):
        for case in ('unprotected', 'wrong_target', 'id_gap', 'stale_baseline', 'new_window',
                     'no_pair', 'revoked', 'another_batch'):
            with self.subTest(case=case), patch('time.monotonic', return_value=100.0) as clock:
                (left, _), (right, _), credential, _, _, apply, _, roster, window = (
                    self._staggered_preview_fixture(left_shield=26 if case == 'unprotected' else 100))
                clock.return_value += SHIELD_PREVIEW_BASELINE_SECONDS if case == 'stale_baseline' else .256
                if case == 'new_window':
                    window.return_value = 4
                elif case == 'no_pair':
                    roster.return_value = False
                elif case == 'revoked':
                    self.grants.pop(derive_combat_ticket(credential['ticket']))
                elif case == 'another_batch':
                    extra, _ = self.open()
                    extra.sendall(self.frame(self.second, [hit(1)]))
                right.sendall(self.frame(credential,
                    [hit(2 if case == 'id_gap' else 1, 943 if case == 'wrong_target' else 1073)]))
                self.service.poll()
                apply.assert_called_once()
                self.assertEqual(select.select([left], [], [], 0)[0], [])
                self.assertEqual(self.service._order, 1)

    @patch('time.monotonic', return_value=100.0)
    def test_revocation_after_staggered_preview_prevents_queued_native_write(self, clock):
        (left, left_stream), (right, right_stream), credential, first, second, apply, _, _, _ = (
            self._staggered_preview_fixture())
        right.sendall(self.frame(credential, [hit(1, 1073)]))
        clock.return_value += .256
        self.service.poll()
        self.assertEqual(json.loads(left_stream.readline())['revision'], 2)

        del self.grants[derive_combat_ticket(credential['ticket'])]
        first.poll.return_value = (74, 3600)
        self.service.poll()
        self.assertEqual(self.receive(left_stream)[0]['order'], 1)
        self.service.poll()
        self.assertEqual(right_stream.readline(), b'')
        apply.assert_called_once()
        self.assertFalse(self.service.native_pending)
        self.assertEqual(select.select([left], [], [], 0)[0], [])

        # A later valid report uses the next order even though 2 could not write.
        left.sendall(self.frame(self.first, [hit(2, 943, 25)]))
        self.service.poll()
        second.poll.return_value = (75, 3600)
        self.service.poll()
        later, = self.receive(left_stream)
        self.assertEqual((later['order'], later['status']), (3, 'confirmed'))

    @patch('time.monotonic', return_value=100.0)
    def test_order_from_early_preview_remains_rejected_if_first_outcome_is_uncertain(self, clock):
        (left, left_stream), (right, right_stream), credential, first, _, apply, _, _, _ = (
            self._staggered_preview_fixture())
        right.sendall(self.frame(credential, [hit(1, 1073)]))
        clock.return_value += .256
        self.service.poll()
        preview = json.loads(left_stream.readline())
        first.poll.side_effect = ValueError('unknown native outcome')
        with self.assertLogs('authority.company_combat_service', level='ERROR'):
            self.service.poll()
        self.service.poll()
        self.assertEqual(self.receive(left_stream)[0]['status'], 'unknown')
        self.service.poll()
        rejected, = self.receive(right_stream)
        self.assertEqual((rejected['order'], rejected['status']), (preview['revision'], 'rejected'))
        self.assertEqual(select.select([left], [], [], 0)[0], [])
        apply.assert_called_once()

    def test_paired_previews_arrive_on_both_clients_while_they_wait_for_their_own_receipts(self):
        for refused in (False, True):
            with self.subTest(paired_native_refusal=refused):
                self._check_paired_previews(refused)

    def _check_paired_previews(self, refused):
        baseline = dict(shield=100, maxshield=100, hull=3600, maxhull=3600)
        after = dict(baseline, shield=74)
        health = {1073: after, 1074: after}
        shared = Mock(poll=Mock(return_value=None), confirmed_health_by_target=health)
        apply_pair = Mock(return_value=shared)
        serial = Mock(poll=Mock(return_value=(74, 3600)), confirmed_health_by_target=health)
        apply_single = Mock(return_value=serial)
        self.service.close()
        self.service = CompanyCombatService(self.grants.get, apply_single, apply_opposite_directs=apply_pair,
            begin_health_read=lambda _: Mock(poll=Mock(return_value=baseline)),
            health_window=lambda _: 3, paired_shield_session=lambda: True, pvp_burst_pair=lambda *_: ('pair',),
            shield_preview_trial=True, capture_damage_timing=True)
        self.addCleanup(self.service.close)
        other = self.grant(1074)
        bridges = [Mock(shield_preview_trial=True), Mock(shield_preview_trial=True)]
        clients = [CompanyCombatClient(self.service.port, credential, health_bridge=bridge)
                   for credential, bridge in zip((self.first, other), bridges, strict=True)]
        for client in clients:
            self.addCleanup(client.close)

        def until(predicate):
            deadline = time.monotonic() + 2
            while not predicate():
                if time.monotonic() >= deadline:
                    self.fail('paired shield preview loopback timed out')
                self.service.poll()
                time.sleep(.001)

        with ThreadPoolExecutor(max_workers=2) as workers:
            for client, number in zip(clients, (11, 22), strict=True):
                subscription = workers.submit(client.read_health, 3, number)
                until(subscription.done)
                self.assertEqual(subscription.result()['shield'], 100)
            left, right = (next(peer.connection for peer in self.service._peers.values()
                                if peer.binding[2] == index) for index in (1073, 1074))
            reports = [workers.submit(client.exchange, [hit(1, target)], timeout=4)
                       for client, target in zip(clients, (1074, 1073), strict=True)]
            # Withhold the first owner pass until both separate clients have sent.
            for provider_socket in (left, right):
                self.assertEqual(select.select([provider_socket], [], [], 2)[0], [provider_socket])
            self.service.poll()
            shared.poll.assert_not_called()
            self.assertTrue(self.service.native_pending)
            apply_pair.assert_called_once()
            until(lambda: all(bridge.accept_shield_preview.called for bridge in bridges))
            self.assertFalse(any(future.done() for future in reports))
            directions = ((11, 2), (22, 1))
            for bridge, (baseline_sequence, order) in zip(bridges, directions, strict=True):
                bridge.accept_shield_preview.assert_called_once()
                self.assertEqual(bridge.accept_shield_preview.call_args.args[:4], (3, baseline_sequence, order, 26))
                bridge.accept_update.assert_not_called()

            if refused:
                shared.poll.side_effect = CombatImpactRejected()
            else:
                shared.poll.return_value = ((74, 3600), (74, 3600))
            until(lambda: all(future.done() for future in reports))
            for future, order in zip(reports, (1, 2), strict=True):
                result, = future.result()
                self.assertEqual((result['status'], result['order']), ('confirmed', order))
            def all_updates_received():
                for client in clients:
                    client.poll_updates()
                return all(bridge.accept_update.called for bridge in bridges)

            until(all_updates_received)
            for bridge, (baseline_sequence, order) in zip(bridges, directions, strict=True):
                bridge.accept_shield_preview.assert_called_once()
                bridge.accept_update.assert_called_once()
                window, sequence, health, _ = bridge.accept_update.call_args.args
                self.assertEqual((window, sequence, health['revision'], health['shield']),
                                 (3, baseline_sequence, order, 74))
            timings = self.service.damage_push_stats()['recent_confirmed_operations']
            writes = [entry for row in timings for entry in row['preview_first_writes_s']]
            self.assertEqual([order for order, _ in writes], [1, 2])
            for row in timings:
                for _, written_at in row['preview_first_writes_s']:
                    self.assertLessEqual(written_at, row['confirmed_s'])
                    if refused:
                        self.assertLessEqual(written_at, row['operation_started_s'])
            self.assertEqual(apply_single.call_count, 2 if refused else 0)

    def test_optional_preview_needs_opt_ins_recent_sufficient_shield_and_the_regular_pair(self):
        for case in ('disabled', 'unrequested', 'insufficient', 'aged', 'other_amount', 'roster', 'pair', 'window'):
            with self.subTest(case=case):
                victim, _, _, operation, roster, pair, window, _ = self._preview_fixture(
                    enabled=case != 'disabled', requested=case != 'unrequested', shield=26 if case == 'insufficient' else 100)
                shooter, replies = self.open()
                if case == 'roster':
                    roster.return_value = False
                if case == 'pair':
                    pair.return_value = None
                if case == 'window':
                    window.return_value = 4
                shooter.sendall(self.frame(self.first, [hit(1, amount=25 if case == 'other_amount' else 26)]))
                now = time.monotonic() + (SHIELD_PREVIEW_BASELINE_SECONDS + .1 if case == 'aged' else 0)
                with patch('authority.company_combat_service.time.monotonic', return_value=now):
                    self.service.poll()
                    self.assertTrue(self.service.native_pending)
                    self.assertEqual(select.select([victim], [], [], 0)[0], [])
                    operation.poll.return_value = (74, 3600)
                    self.service.poll()
                self.assertEqual(self.receive(replies)[0]['status'], 'confirmed')

    def test_preview_is_not_replayed_after_a_native_refusal(self):
        victim, updates, binding, operation, _, _, _, apply = self._preview_fixture()
        shooter, replies = self.open()
        frame = self.frame(self.first, [hit(1)])
        shooter.sendall(frame)
        self.service.poll()
        preview = json.loads(updates.readline())
        self.assertEqual(decode_shield_preview(preview, binding), (3, 1, preview['elapsed_ms'], 1, 26))
        operation.poll.side_effect = CombatImpactRejected()
        self.service.poll()
        self.service.poll()
        receipts = self.receive(replies)
        self.assertEqual(receipts[0]['status'], 'rejected')
        self.assertEqual(select.select([victim], [], [], 0)[0], [])
        shooter.sendall(frame)
        self.service.poll()
        self.assertEqual(self.receive(replies), receipts)
        self.assertEqual(select.select([victim], [], [], 0)[0], [])
        apply.assert_called_once()

    def test_shield_preview_wire_requires_exact_fields_and_integer_debit(self):
        request = json.loads(self.health_request(self.first, 3, 1))
        for changed in (dict(shield_preview=True), dict(subscribe_damage=True, shield_preview=1),
                        dict(subscribe_damage=True, shield_preview=False),
                        dict(subscribe_damage=True, shield_preview=True, after_revision=0)):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                decode_health_request(dict(request, **changed))
        binding = self.grants[request['ticket']]
        frame = dict(kind='combat_shield_preview', window=3, subscription_sequence=1, elapsed_ms=42, revision=2, amount=26,
                     generation=binding[0], registry_epoch=binding[1], shooter_index=binding[2])
        self.assertEqual(decode_shield_preview(frame, binding), (3, 1, 42, 2, 26))
        for changed in (dict(amount=26.0), dict(amount=25), dict(revision=True), dict(revision=0),
                        dict(window=True), dict(subscription_sequence=1.0), dict(health={}),
                        dict(elapsed_ms=True), dict(elapsed_ms=-1), dict(elapsed_ms=30_000),
                        dict(shooter_index=1074), dict(generation='c' * 32)):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                decode_shield_preview(dict(frame, **changed), binding)

    def test_partial_damage_frame_precedes_owed_receipts_and_unsent_frame_is_revocable(self):
        victim, stream, baseline, observation, pair, _ = self.damage_subscription()
        victim_binding = self.grants[baseline['ticket']]
        victim_peer = next(peer for peer in self.service._peers.values() if peer.binding == victim_binding)
        send = socket.socket.send
        send_limit = 24

        def limited_send(connection, outgoing):
            if connection is not victim_peer.connection or send_limit is None:
                return send(connection, outgoing)
            if send_limit == 0:
                raise BlockingIOError
            return send(connection, outgoing[:send_limit])

        with patch.object(socket.socket, 'send', limited_send):
            shooter, receipts = self.send_impacts(self.first, [hit(1, amount=25)], polls=1)
            # The subscribed target also fires while the first impact settles.
            victim_credential = self.grant(victim_binding[2])
            victim.sendall(self.frame(victim_credential, [hit(1, target=self.first['index'])]))
            self.service.poll()
            self.assertEqual(self.receive(receipts)[0]['status'], 'confirmed')
            self.assertTrue(victim_peer.request_pending)
            self.assertIsNone(victim_peer.latest_update)
            self.assertEqual(victim_peer.outgoing.count(b'\n'), 1)

            send_limit = 0
            self.service.poll()
            self.assertTrue(victim_peer.request_pending)
            self.service.poll()
            self.assertFalse(victim_peer.request_pending)
            self.assertEqual(victim_peer.outgoing.count(b'\n'), 2)
            key = 'pushes_fully_written_to_local_relay'
            self.assertEqual(self.service.damage_push_stats()[key], 0)
            # Finish just the last byte of the push, leaving the owed reply queued.
            send_limit = victim_peer.outgoing.index(b'\n')
            self.service.poll()
            self.assertEqual(self.service.damage_push_stats()[key], 0)
            send_limit = 1
            self.service.poll()
            self.assertEqual(self.service.damage_push_stats()[key], 1)
            self.assertEqual(victim_peer.outgoing.count(b'\n'), 1)
            send_limit = None
            self.service.poll()
            self.assertEqual(self.service.damage_push_stats()[key], 1)
            window, sequence, _, health = decode_health_update(json.loads(stream.readline()), victim_binding)
            self.assertEqual((window, sequence, health), (3, 1, dict(observation, revision=1)))
            receipt, = self.receive(stream)
            self.assertEqual((receipt['order'], receipt['status']), (2, 'confirmed'))

            # Blocking before byte one allows the provider to discard the entire frame.
            send_limit = 0
            shooter.sendall(self.frame(self.first, [hit(2, amount=25)]))
            self.service.poll()
            self.service.poll()
            self.assertEqual(self.receive(receipts)[0]['status'], 'confirmed')
            self.assertIsNotNone(victim_peer.latest_update)
            self.assertEqual(victim_peer.outgoing, b'')
            self.assertEqual(self.service.damage_push_stats()['pushes_first_byte_sent'], 1)
            pair.return_value = None
            send_limit = None
            self.service.poll()
            self.assertIsNone(victim_peer.latest_update)
            self.assertEqual(victim_peer.outgoing, b'')
            self.assertEqual(select.select([victim], [], [], 0)[0], [])
            self.assertFalse(self.service.poisoned)

    def test_damage_push_can_age_out_after_a_blocked_first_write(self):
        victim, _, baseline, _, _, _ = self.damage_subscription()
        victim_binding = self.grants[baseline['ticket']]
        victim_peer = next(peer for peer in self.service._peers.values() if peer.binding == victim_binding)
        send = socket.socket.send

        def blocked_send(connection, outgoing):
            if connection is victim_peer.connection:
                raise BlockingIOError
            return send(connection, outgoing)

        with patch.object(socket.socket, 'send', blocked_send):
            _, receipts = self.send_impacts(self.first, [hit(1, amount=25)], polls=2)
            self.assertEqual(self.receive(receipts)[0]['status'], 'confirmed')
            update = victim_peer.latest_update
            self.assertIsNotNone(update)
            self.service._write(victim_peer, update.observed_since + HEALTH_READ_TIMEOUT)
            self.assertIsNone(victim_peer.latest_update)
            self.service._write(victim_peer, update.observed_since + HEALTH_READ_TIMEOUT)

        self.assertEqual(select.select([victim], [], [], 0)[0], [])
        self.assertEqual(self.service.damage_push_stats(), dict(
            native_operation_attempts=1, pre_write_recipient_bindings=1,
            independent_readback_pushes_staged=1, pushes_with_native_capture_time=0,
            fresh_readbacks_after_slow_operation=0, pushes_expired_before_first_byte=1,
            pushes_first_byte_sent=0, pushes_fully_written_to_local_relay=0))

    def test_timing_trial_retains_confirmed_provider_boundaries_without_ticket_or_foreign_reads(self):
        operation = Mock(started_at=100.25, native_serial=4, native_send_window=(100.3, 100.4),
                         confirmed_health_capture_times={1074: 100.75, 943: 101.5})
        operation.poll.return_value = (4, 3600)
        self.service.close()
        self.service = CompanyCombatService(self.grants.get, lambda *_: operation, capture_damage_timing=True)
        self.addCleanup(self.service.close)
        with patch('time.monotonic', return_value=100.0) as clock:
            _, stream = self.send_impacts(self.first, [hit(1)])
            clock.return_value = 102.0
            self.service.poll()
            self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')
        expected = dict(first_order=1, last_order=1, native_serial=4, frame_received_s=100.,
                        operation_started_s=100., native_preflight_done_s=100.25, last_native_read_s=100.75,
                        native_send_started_s=100.3, native_send_returned_s=100.4,
                        confirmed_s=102., pre_write_recipients=dict(
                            targets_without_peer=1, no_subscription=0, expired_subscription=0,
                            noncurrent_subscription=0, ineligible_pair=0, active_binding=0))
        rows = self.service.damage_push_stats()['recent_confirmed_operations']
        self.assertEqual(rows, [expected])
        rows[0]['pre_write_recipients'].clear()
        rows[0].clear()
        self.assertEqual(self.service.damage_push_stats()['recent_confirmed_operations'], [expected])

    def test_invalid_send_window_does_not_change_confirmed_combat(self):
        operation = Mock()
        operation.poll.return_value = (4, 3600)
        self.service.close()
        self.service = CompanyCombatService(self.grants.get, lambda *_: operation, capture_damage_timing=True)
        self.addCleanup(self.service.close)
        connection, stream = self.open()
        offsets = (None, (.3,), (.2, .3), (.5, .4), (.3, 2.1), (.3, float('nan')))
        with patch('time.monotonic', return_value=100.) as clock:
            for index, window in enumerate(offsets, 1):
                with self.subTest(window=window):
                    start = clock.return_value
                    operation.started_at = start + .25
                    operation.native_send_window = window and tuple(start + offset for offset in window)
                    connection.sendall(self.frame(self.first, [hit(index)]))
                    self.service.poll()
                    clock.return_value = start + 2.
                    self.service.poll()
                    self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')
                    row = self.service.damage_push_stats()['recent_confirmed_operations'][-1]
                    self.assertEqual(row['first_order'], index)
                    self.assertNotIn('native_send_started_s', row)
                    self.assertNotIn('native_send_returned_s', row)

    def test_timing_trial_classifies_pre_write_recipients_with_existing_checks(self):
        kinds = ('targets_without_peer', 'no_subscription', 'expired_subscription',
                 'noncurrent_subscription', 'ineligible_pair', 'active_binding')
        for kind in kinds:
            with self.subTest(kind=kind), patch('time.monotonic', return_value=100.0) as clock:
                victim, updates, baseline, _, pair, window = self.damage_subscription(
                    capture_damage_timing=True, subscribe=kind != 'no_subscription')
                if kind == 'expired_subscription':
                    clock.return_value += HEALTH_SUBSCRIPTION_SECONDS
                elif kind == 'noncurrent_subscription':
                    window.return_value = 4
                elif kind == 'ineligible_pair':
                    pair.return_value = None
                target = self.second['index'] if kind == 'targets_without_peer' else 1074
                _, receipts = self.send_impacts(self.first, [hit(1, target=target, amount=25)], polls=2)
                self.assertEqual(self.receive(receipts)[0]['status'], 'confirmed')
                stats = self.service.damage_push_stats()
                row, = stats['recent_confirmed_operations']
                self.assertEqual(row['pre_write_recipients'], {label: int(label == kind) for label in kinds})
                self.assertEqual(stats['pre_write_recipient_bindings'], int(kind == 'active_binding'))
                if kind == 'active_binding':
                    _, _, _, health = decode_health_update(
                        json.loads(updates.readline()), self.grants[baseline['ticket']])
                    self.assertEqual(health['revision'], 1)
                else:
                    self.assertEqual(select.select([victim], [], [], 0)[0], [])
                    if kind == 'ineligible_pair':
                        pair.assert_called_once()
                    else:
                        pair.assert_not_called()

    def test_slow_damage_operation_uses_only_the_targets_verified_observation_time(self):
        # Subscribe at 100 s, begin damage at 101 s and receive its result at 104 s.
        cases = (({1074: 103.5}, True), ({1074: 102.0}, False), ({943: 103.5}, False),
                 ({1074: 100.5}, False), ({1074: 104.5}, False), ({1074: float('nan')}, False),
                 ({1074: True}, False), ({}, False))
        for capture_times, expect_update in cases:
            with self.subTest(capture_times=capture_times), patch('time.monotonic', return_value=100.0) as clock:
                victim, updates, baseline, observation, _, _ = self.damage_subscription()
                clock.return_value = 101.0
                _, receipts = self.send_impacts(self.first, [hit(1, amount=25)])
                operation = self.service._pending_impacts.operation
                operation.confirmed_health_capture_times = capture_times
                clock.return_value = 104.0
                self.service.poll()
                receipt, = self.receive(receipts)
                self.assertEqual((receipt['order'], receipt['status'], receipt['shield']), (1, 'confirmed', 75))
                self.assertEqual(bool(select.select([victim], [], [], 0)[0]), expect_update)
                self.assertEqual(self.service.damage_push_stats()['fresh_readbacks_after_slow_operation'],
                                 int(expect_update))
                if expect_update:
                    frame = decode_health_update(json.loads(updates.readline()), self.grants[baseline['ticket']])
                    self.assertEqual(frame, (3, 1, 3500, dict(observation, revision=1)))

    def test_four_native_reads_progress_independently_and_never_overlap_one_seat(self):
        grants = [self.grant(index) for index in range(1, 6)]
        pending = [Mock(poll=Mock(return_value=None)) for _ in range(6)]
        begin = Mock(side_effect=pending)
        self.configure_health_reads(begin, lambda binding: 3)
        peers = self.send_health_reads([*grants[:4], grants[0], grants[4]])
        self.service.poll()
        self.assertEqual([call.args[0][2] for call in begin.call_args_list], [1, 2, 3, 4])
        for read in pending[:4]:
            read.poll.assert_called_once_with()

        health = dict(shield=30, maxshield=100, hull=90, maxhull=100)
        pending[2].poll.return_value = health
        self.service.poll()
        reply = json.loads(peers[2][1].readline())
        self.assertEqual((reply['shooter_index'], reply['health'], reply['revision']), (3, health, 0))
        self.assertEqual([call.args[0][2] for call in begin.call_args_list], [1, 2, 3, 4, 5])
        pending[0].cancel.assert_not_called()

        pending[0].poll.return_value = health
        self.service.poll()
        self.assertEqual(json.loads(peers[0][1].readline())['health'], health)
        self.assertEqual([call.args[0][2] for call in begin.call_args_list], [1, 2, 3, 4, 5, 1])

    def test_health_reads_drop_closed_revoked_paused_and_expired_seats(self):
        clock = self.enterContext(patch('authority.company_combat_service.time'))
        clock.monotonic.return_value = 10
        grants = [self.grant(index) for index in range(1, 5)]
        windows = dict.fromkeys(range(1, 5), 3)
        pending = [Mock(poll=Mock(return_value=None)) for _ in grants]
        self.configure_health_reads(Mock(side_effect=pending), lambda binding: windows[binding[2]])
        peers = self.send_health_reads(grants)
        self.service.poll()
        for read in pending:
            read.poll.assert_called_once_with()

        peers[0][1].close()
        peers[0][0].close()
        del self.grants[derive_combat_ticket(grants[1]['ticket'])]
        windows[3] = None
        clock.monotonic.return_value = 11
        self.service.poll()
        for read in pending[:3]:
            read.poll.assert_called_once_with()
            read.cancel.assert_called_once_with()
        self.assertEqual(peers[1][1].readline(), b'')
        self.assertIsNone(json.loads(peers[2][1].readline())['health'])
        pending[3].cancel.assert_not_called()

        pending[3].poll.return_value = dict(shield=30, maxshield=100, hull=90, maxhull=100)
        clock.monotonic.return_value = 12
        self.service.poll()
        self.assertEqual(pending[3].poll.call_count, 2)  # No result poll at the deadline.
        self.assertIsNone(json.loads(peers[3][1].readline())['revision'])
        stats = self.service.health_read_stats()
        self.assertEqual((stats['native_started'], stats['unavailable'], stats['deadline_exceeded']), (4, 4, 1))

    def _conditional_native_contention(self, yield_pending, *, protected_pair=True):
        self.service.close()
        first, second = self.first, self.grant(1074)
        self.calls.clear()
        other = self.grant(1090)
        self.health = {1073: (500, 3600), 1074: (500, 3600), 943: (500, 3600)}
        held = Mock(poll=Mock(return_value=None), confirmed_health_by_target={})
        begin_read = Mock(side_effect=lambda binding: Mock(poll=Mock(return_value=dict(
            shield=self.health[binding[2]][0], maxshield=500, hull=3600, maxhull=3600))))

        def apply(binding, target, amount):
            outcome = self.apply(binding, target, amount)
            if binding[2] == other['index']:
                return held
            return Mock(poll=Mock(return_value=outcome), confirmed_health_by_target={target:
                dict(shield=outcome[0], maxshield=500, hull=3600, maxhull=3600)})

        self.service = CompanyCombatService(self.grants.get, apply, begin_health_read=begin_read,
            health_window=lambda _: 3, pvp_burst_pair=lambda *_: ('current-pair',),
            shield_preview_trial=yield_pending,
            paired_shield_session=(lambda: protected_pair) if yield_pending else None)
        self.addCleanup(self.service.close)
        bridges = [Mock(shield_preview_trial=False) for _ in range(2)]
        clients = [CompanyCombatClient(self.service.port, credential, health_bridge=bridge)
                   for credential, bridge in zip((first, second), bridges, strict=True)]
        for client in clients:
            self.addCleanup(client.close)

        def until(predicate):
            deadline = time.monotonic() + 1
            while not predicate():
                if time.monotonic() >= deadline:
                    self.fail('conditional collision loopback timed out')
                self.service.poll()
                time.sleep(.001)

        measurements = {}
        with ThreadPoolExecutor(max_workers=2) as workers:
            for client, target in zip(clients, (1074, 1073), strict=True):
                read = workers.submit(client.read_health, 3, 1)
                until(read.done)
                self.assertEqual(read.result()['revision'], 0 if target == 1074 else 1)
                direct = workers.submit(client.exchange, [hit(1, target)])
                until(direct.done)
                self.assertEqual(direct.result()[0]['status'], 'confirmed')
            for client in clients:
                fresh = workers.submit(client.read_health, 3, 2)
                until(fresh.done)
                self.assertEqual(fresh.result()['revision'], 2)
            baseline_refs = {peer.binding[2]: peer.subscription for peer in self.service._peers.values()}
            third, third_reply = self.open()
            third.sendall(self.frame(other, [hit(1, 943)]))
            until(lambda: self.service.native_pending)
            self.assertEqual(len(self.calls), 3)
            stages = {}

            def query_then_tail(client, target, after):
                requested = time.monotonic()
                health = client.read_health(3, 3, after)
                stages[target] = (health, time.monotonic() - requested)
                return client.exchange([dict(hit(2, target), pvp_anchor=1),
                                        dict(hit(3, target), pvp_anchor=1)])

            tails = [workers.submit(query_then_tail, client, target, after)
                     for client, target, after in zip(clients, (1074, 1073), (2, 2), strict=True)]
            if yield_pending and protected_pair:
                until(lambda: len(self.service._batches) == 3)
                for peer in self.service._peers.values():
                    if peer.binding[2] in baseline_refs:
                        self.assertIs(peer.subscription, baseline_refs[peer.binding[2]])
                self.assertEqual([row[0] for row in stages.values()], [None, None])
                self.assertEqual(begin_read.call_count, 4)
            else:
                until(lambda: len(self.service._health_reads) == 2)
                self.assertEqual(stages, {})
                self.assertEqual(len(self.service._batches), 1)
            self.assertEqual(len(self.calls), 3)  # No native write can bypass the current operation.
            time.sleep(.075)
            held.poll.return_value = (474, 3600)
            until(lambda: all(tail.done() for tail in tails))
            self.assertEqual(self.receive(third_reply)[0]['status'], 'confirmed')
            last_order_by_target = {}
            for tail in tails:
                receipts = tail.result()
                self.assertEqual([row['status'] for row in receipts], ['confirmed'] * 2)
                last_order_by_target[receipts[-1]['target_index']] = receipts[-1]['order']

            # Each worker stops reading at its own receipt. Its opponent's last
            # shot can arrive later. Drain the idle clients just as the sender
            # does, and require the final update for each target.
            def both_final_updates_received():
                for client in clients:
                    client.poll_updates()
                for bridge, seat in zip(bridges, (first, second), strict=True):
                    update = bridge.accept_update.call_args
                    if update is None or update.args[2]['revision'] != last_order_by_target[seat['index']]:
                        return False
                return True

            until(both_final_updates_received)
            for client in clients:
                fresh = workers.submit(client.read_health, 3, 4)
                until(fresh.done)
                self.assertIsNotNone(fresh.result())
            measurements = {target: elapsed for target, (_, elapsed) in stages.items()}
        return measurements

    def test_subscribed_conditional_null_releases_both_tails_but_not_native_order(self):
        regular = self._conditional_native_contention(False)
        early = self._conditional_native_contention(True)
        solo = self._conditional_native_contention(True, protected_pair=False)
        self.assertEqual(regular.keys(), early.keys())
        self.assertEqual(regular.keys(), solo.keys())

    def test_only_a_live_subscribed_conditional_request_can_yield(self):
        second, unsubscribed, expired = self.grant(1074), self.grant(1090), self.grant(1091)
        self.service.close()
        health = dict(shield=100, maxshield=100, hull=3600, maxhull=3600)
        begin = Mock(return_value=Mock(poll=Mock(return_value=health)))
        held = Mock(poll=Mock(return_value=None))
        self.service = CompanyCombatService(self.grants.get, lambda *_: held, begin_health_read=begin,
            health_window=lambda _: 3, pvp_burst_pair=lambda *_: ('current-pair',),
            shield_preview_trial=True, paired_shield_session=lambda: True)
        self.addCleanup(self.service.close)
        seats = [self.open() for _ in range(3)]
        for credentials, (connection, stream) in zip((second, unsubscribed, expired), seats, strict=True):
            request = json.loads(self.health_request(credentials, 3, 1))
            if credentials is not unsubscribed:
                request['subscribe_damage'] = True
            connection.sendall(encode_frame(request))
            self.service.poll()
            self.assertEqual(json.loads(stream.readline())['health'], health)
        expired_peer = next(peer for peer in self.service._peers.values() if peer.binding[2] == expired['index'])
        expired_subscription = expired_peer.subscription
        shooter, _ = self.open()
        shooter.sendall(self.frame(self.first, [hit(1)]))
        self.service.poll()
        self.assertTrue(self.service.native_pending)
        with patch('authority.company_combat_service.time.monotonic',
                   return_value=expired_subscription.received_at + HEALTH_SUBSCRIPTION_SECONDS):
            # Scope stays current; only the one older subscription is expired.
            for peer in self.service._peers.values():
                if peer.binding[2] == second['index']:
                    peer.subscription = type(peer.subscription)(3, 1, time.monotonic() - 1)
            for credential, (connection, _), revision in zip(
                    (second, unsubscribed, expired), seats, (None, 0, 0), strict=True):
                connection.sendall(self.health_request(credential, 3, 2, revision))
            self.service.poll()
            waiting = [connection for connection, _ in seats]
            self.assertFalse(select.select(waiting, [], [], 0)[0])
            self.assertEqual(len(self.service._health_reads), 3)
            self.assertIsNone(expired_peer.subscription)  # Normal expiration still retires it.
            self.assertEqual(self.service.health_read_stats()['unchanged'], 0)
            self.assertEqual(begin.call_count, 3)

    def test_conditional_yield_does_not_hide_settled_target_loss_or_accept_forged_revision(self):
        target, unrelated, future = (self.grant(index) for index in (1074, 1090, 1091))
        self.service.close()
        full = dict(shield=100, maxshield=100, hull=3600, maxhull=3600)
        changed = dict(full, shield=74)
        begin = Mock(return_value=Mock(poll=Mock(return_value=full)))
        settled = Mock(poll=Mock(return_value=(74, 3600)), confirmed_health_by_target={1074: changed})
        held = Mock(poll=Mock(return_value=None))
        self.service = CompanyCombatService(self.grants.get, lambda _, index, __: settled if index == 1074 else held,
            begin_health_read=begin, health_window=lambda _: 3, pvp_burst_pair=lambda *_: ('current-pair',),
            shield_preview_trial=True, paired_shield_session=lambda: True)
        self.addCleanup(self.service.close)
        seats = [self.open() for _ in range(3)]
        for credentials, (connection, stream) in zip((target, unrelated, future), seats, strict=True):
            subscription = json.loads(self.health_request(credentials, 3, 1))
            connection.sendall(encode_frame(dict(subscription, subscribe_damage=True)))
            self.service.poll()
            self.assertEqual(json.loads(stream.readline())['revision'], 0)
        shooter, replies = self.open()
        shooter.sendall(self.frame(self.first, [hit(1)]))
        self.service.poll()
        self.service.poll()
        self.assertEqual(self.receive(replies)[0]['order'], 1)
        update = json.loads(seats[0][1].readline())
        self.assertEqual((update['kind'], update['revision']), ('combat_health_update', 1))
        shooter.sendall(self.frame(self.first, [hit(2, 943)]))
        self.service.poll()
        self.assertTrue(self.service.native_pending)
        for credentials, (connection, _), revision in zip(
                (target, unrelated, future), seats, (0, 1, 2), strict=True):
            connection.sendall(self.health_request(credentials, 3, 2, revision))
        self.service.poll()
        self.assertFalse(select.select([connection for connection, _ in seats], [], [], 0)[0])
        self.assertEqual(len(self.service._health_reads), 3)
        self.assertEqual(begin.call_count, 3)

    def test_all_outstanding_reads_cancel_before_even_synchronous_damage(self):
        grants = [self.grant(index) for index in (1074, 100, 101, 102)]
        before = dict(shield=30, maxshield=100, hull=90, maxhull=100)
        after = dict(before, shield=4)
        pending = [Mock(poll=Mock(return_value=None)) for _ in grants]
        begin = Mock(side_effect=[Mock(poll=Mock(return_value=before)), *pending,
                                  Mock(poll=Mock(return_value=after))])

        def apply(binding, target, amount):
            for read in pending:
                read.cancel.assert_called_once_with()
                read.poll.assert_called_once_with()
            return self.apply(binding, target, amount)

        self.configure_health_reads(begin, lambda binding: 3, apply=apply)
        (victim, victim_reply), = self.send_health_reads(grants[:1])
        self.service.poll()
        self.assertEqual(json.loads(victim_reply.readline())['revision'], 0)
        other_peers = self.send_health_reads(grants[1:])
        victim.sendall(self.health_request(grants[0], 3, 2))
        self.service.poll()
        attacker, attack_reply = self.open()
        attacker.sendall(self.frame(self.first, [hit(1)]))
        self.service.poll()
        self.assertEqual(self.receive(attack_reply)[0]['order'], 1)
        for _, reply in [(victim, victim_reply), *other_peers]:
            self.assertIsNone(json.loads(reply.readline())['health'])
        self.assertEqual(self.service.health_read_stats()['preempted'], 4)

        victim.sendall(self.health_request(grants[0], 3, 3, after_revision=0))
        self.service.poll()
        fresh = json.loads(victim_reply.readline())
        self.assertEqual((fresh['health'], fresh['revision']), (after, 1))

    def test_cancelled_window_cannot_use_a_cached_revision(self):
        window = 3
        health = dict(shield=30, maxshield=100, hull=90, maxhull=100)
        begin = Mock(return_value=Mock(poll=Mock(return_value=health)))
        self.configure_health_reads(begin, lambda binding: window)
        (connection, reply), = self.send_health_reads([self.first])
        self.service.poll()
        self.assertEqual(json.loads(reply.readline())['revision'], 0)
        window = None
        connection.sendall(self.health_request(self.first, 3, 2, after_revision=0))
        self.service.poll()
        self.assertIsNone(json.loads(reply.readline())['health'])
        begin.assert_called_once()
        self.assertEqual(self.service.health_read_stats()['unchanged'], 0)

    def test_unchanged_pilot_gets_a_reply_while_another_native_read_is_pending(self):
        self.service.close()
        health = dict(shield=30, maxshield=2366, hull=3600, maxhull=3600)
        first_read = Mock(poll=Mock(return_value=health))
        slow_read = Mock(poll=Mock(return_value=None))
        queued_read = Mock(poll=Mock(return_value=health))
        begin_read = Mock(side_effect=(first_read, slow_read, queued_read))
        self.service = CompanyCombatService(self.grants.get, self.apply, begin_health_read=begin_read,
                                           health_window=lambda binding: 3)
        self.addCleanup(self.service.close)
        first, first_reply = self.open()
        second, second_reply = self.open()
        first.sendall(self.health_request(self.first, 3, 1))
        self.service.poll()
        initial = json.loads(first_reply.readline())
        self.assertEqual(initial['health'], health)

        second.sendall(self.health_request(self.second, 3, 1))
        self.service.poll()
        third_grant = self.grant(1074)
        (_, third_reply), = self.send_health_reads([third_grant])
        first.sendall(self.health_request(self.first, 3, 2, after_revision=initial['revision']))
        self.service.poll()
        unchanged = json.loads(first_reply.readline())
        self.assertEqual((unchanged['sequence'], unchanged['health'], unchanged['revision']), (2, None, None))
        self.assertEqual(begin_read.call_count, 2)
        slow_read.cancel.assert_not_called()

        slow_read.poll.return_value = health
        self.service.poll()
        self.assertEqual(json.loads(second_reply.readline())['health'], health)
        self.assertEqual(json.loads(third_reply.readline())['health'], health)
        self.assertEqual(begin_read.call_count, 3)

    def test_reconnected_pilot_retries_health_until_confirming_the_new_revision(self):
        self.service.close()
        victim = self.grant(1074)
        before = dict(shield=30, maxshield=2366, hull=3600, maxhull=3600)
        after = dict(before, shield=4)
        begin_read = Mock(side_effect=[Mock(poll=Mock(return_value=value))
                                      for value in (before, after, after)])
        self.service = CompanyCombatService(self.grants.get, self.apply, begin_health_read=begin_read,
                                           health_window=lambda binding: 3)
        self.addCleanup(self.service.close)

        old, old_reply = self.open()
        old.sendall(self.health_request(victim, 3, 1))
        self.service.poll()
        baseline = json.loads(old_reply.readline())
        self.assertEqual((baseline['health'], baseline['revision']), (before, 0))
        old_reply.close()
        old.close()
        self.service.poll()

        attacker, attacker_reply = self.open()
        attacker.sendall(self.frame(self.first, [hit(1)]))
        self.service.poll()
        self.service.poll()
        self.assertEqual(self.receive(attacker_reply)[0]['order'], 1)

        rejoined, reply = self.open()
        for sequence in (2, 3):
            # Sequence 2 reaches the pilot but never gets native cockpit confirmation.
            rejoined.sendall(self.health_request(victim, 3, sequence, after_revision=baseline['revision']))
            self.service.poll()
            snapshot = json.loads(reply.readline())
            self.assertEqual((snapshot['sequence'], snapshot['health'], snapshot['revision']),
                             (sequence, after, 1))
        rejoined.sendall(self.health_request(victim, 3, 4, after_revision=1))
        self.service.poll()
        unchanged = json.loads(reply.readline())
        self.assertEqual((unchanged['health'], unchanged['revision']), (None, None))
        self.assertEqual(begin_read.call_count, 3)

    def test_pending_native_health_discarded_when_the_world_pauses(self):
        self.service.close()
        operation = Mock()
        operation.poll.return_value = None
        window = 3
        self.service = CompanyCombatService(self.grants.get, self.apply,
                                           begin_health_read=lambda binding: operation,
                                           health_window=lambda binding: window)
        self.addCleanup(self.service.close)
        connection, stream = self.open()
        connection.sendall(self.health_request(self.first, window, 1))
        self.service.poll()
        operation.poll.assert_called_once_with()

        window = None
        operation.poll.return_value = dict(shield=10, maxshield=100, hull=20, maxhull=100)
        self.service.poll()
        response = json.loads(stream.readline())
        self.assertIsNone(response['health'])
        self.assertIsNone(response['revision'])
        operation.cancel.assert_called_once_with()
        operation.poll.assert_called_once_with()
        self.assertFalse(self.calls)

    def test_pending_impact_discards_an_older_native_health_read(self):
        self.service.close()
        clock = self.enterContext(patch('authority.company_combat_service.time'))
        clock.monotonic.return_value = 10.0
        old_read = Mock(poll=Mock(return_value=None))
        hit_write = Mock(poll=Mock(return_value=None))
        new_health = dict(shield=4, maxshield=2366, hull=3600, maxhull=3600)
        new_read = Mock(poll=Mock(return_value=None))
        begin_read = Mock(side_effect=(old_read, new_read))
        begin_impact = Mock(return_value=hit_write)
        self.service = CompanyCombatService(self.grants.get, begin_impact,
                                           begin_health_read=begin_read, health_window=lambda binding: 3)
        self.addCleanup(self.service.close)
        victim_grant = self.grant(1074)
        victim, victim_reply = self.open()
        victim.sendall(self.health_request(victim_grant, 3, 1))
        self.service.poll()
        old_read.poll.assert_called_once_with()

        old_read.poll.return_value = dict(new_health, shield=30)
        attacker, attacker_reply = self.open()
        attacker.sendall(self.frame(self.first, [hit(1)]))
        clock.monotonic.return_value = 10.2
        self.service.poll()
        self.assertTrue(self.service.native_pending)
        old_read.poll.assert_called_once_with()
        old_read.cancel.assert_called_once_with()
        stale_response = json.loads(victim_reply.readline())
        self.assertIsNone(stale_response['health'])
        self.assertIsNone(stale_response['revision'])
        stats = self.service.health_read_stats()
        self.assertEqual((stats['unavailable'], stats['preempted'], stats['native_started']), (1, 1, 1))
        self.assertIsNone(stats['last_confirmed_native_ms'])
        self.assertIsNone(stats['max_confirmed_native_ms'])

        victim.sendall(self.health_request(victim_grant, 3, 2))
        clock.monotonic.return_value = 10.3
        self.service.poll()
        begin_read.assert_called_once()
        hit_write.poll.return_value = (4, 3600)
        clock.monotonic.return_value = 10.7
        self.assertTrue(self.service.settle_pending())
        self.service.poll()
        new_read.poll.return_value = new_health
        clock.monotonic.return_value = 11.0
        self.service.poll()
        self.assertEqual(self.receive(attacker_reply)[0]['order'], 1)
        fresh_response = json.loads(victim_reply.readline())
        self.assertEqual(fresh_response['health'], new_health)
        self.assertEqual(fresh_response['revision'], 1)
        begin_impact.assert_called_once()
        victim.sendall(self.health_request(victim_grant, 3, 3, after_revision=1))
        self.service.poll()
        self.assertIsNone(json.loads(victim_reply.readline())['health'])
        self.assertEqual(self.service.health_read_stats(), {
            'unchanged': 1, 'confirmed': 1, 'unavailable': 1, 'preempted': 1,
            'deadline_exceeded': 0, 'not_started': 0, 'native_started': 2,
            'last_queue_wait_ms': 400.0, 'max_queue_wait_ms': 400.0,
            'last_confirmed_native_ms': 300.0, 'max_confirmed_native_ms': 300.0,
        })

    def test_health_deadline_without_native_start_records_no_latency(self):
        self.service.close()
        clock = self.enterContext(patch('authority.company_combat_service.time'))
        clock.monotonic.return_value = 15.0
        hit_write = Mock(poll=Mock(return_value=None))
        begin_read = Mock()
        self.service = CompanyCombatService(self.grants.get, Mock(return_value=hit_write),
                                           begin_health_read=begin_read, health_window=lambda _: 3)
        self.addCleanup(self.service.close)
        victim, reply = self.open()
        attacker, _ = self.open()

        victim.sendall(self.health_request(self.second, 3, 1))
        attacker.sendall(self.frame(self.first, [hit(1, self.second['index'])]))
        self.service.poll()
        begin_read.assert_not_called()

        clock.monotonic.return_value = 17.0
        self.service.poll()
        self.assertIsNone(json.loads(reply.readline())['health'])
        begin_read.assert_not_called()
        stats = self.service.health_read_stats()
        self.assertEqual((stats['unavailable'], stats['deadline_exceeded'], stats['not_started']), (1, 1, 1))
        self.assertEqual(stats['native_started'], 0)
        self.assertEqual(stats['last_queue_wait_ms'], 2000.0)
        self.assertEqual(stats['max_queue_wait_ms'], 2000.0)
        self.assertIsNone(stats['last_confirmed_native_ms'])
        self.assertIsNone(stats['max_confirmed_native_ms'])

    def configure_pvp_burst(self, *, group=None, apply=None, **options):
        self.service.close()
        self.health[1074] = 3000, 3600
        self.pair = ('running-window', 'target admission')
        self.pair_lookup = Mock(side_effect=lambda binding, target: self.pair if
                                (binding[2], target) == (1073, 1074) else None)
        self.service = CompanyCombatService(self.grants.get, apply or self.apply, apply_impacts=group,
                                           pvp_burst_pair=self.pair_lookup, **options)
        self.addCleanup(self.service.close)

    def send_impacts(self, credential, impacts, polls=1):
        conn, reply = self.open()
        conn.sendall(self.frame(credential, impacts))
        for _ in range(polls):
            self.service.poll()
        return conn, reply

    def test_inferred_hits_require_opt_in_and_receipt_mode_cannot_be_downgraded(self):
        inferred = dict(hit(2), pvp_anchor=1)
        _, stream = self.send_impacts(self.first, [hit(1), inferred], polls=2)
        direct, refused = self.receive(stream)
        self.assertNotIn('pvp_anchor', direct)
        self.assertEqual((refused['status'], refused['pvp_anchor']), ('rejected', 1))
        self.assertEqual(len(self.calls), 1)
        _, stream = self.send_impacts(self.first, [hit(2), hit(3)])
        self.assertEqual(stream.readline(), b'')
        self.assertEqual(len(self.calls), 1)
        frame = json.loads(self.frame(self.first, []))
        del frame['ticket'], frame['impacts']
        frame.update(kind='combat_receipts', receipts=[refused])
        binding = (self.first['generation'], self.first['epoch'], self.first['index'])
        self.assertEqual(decode_receipts(frame, binding, [inferred]), [refused])
        for bad in (hit(2), dict(inferred, pvp_anchor=True)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                decode_receipts(frame, binding, [bad])
        for bad in (dict(inferred, amount=25), dict(inferred, id=1), dict(inferred, id=65),
                    dict(inferred, pvp_anchor=True), dict(inferred, pvp_anchor=1.0)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_impacts([bad], 1073)

    def test_burst_groups_only_same_anchor_and_amount_and_replays_unchanged(self):
        def group(binding, hits):
            return tuple(self.apply(binding, *impact) for impact in hits)

        grouped = Mock(side_effect=group)
        self.configure_pvp_burst(group=grouped)
        extras = [dict(hit(seq), pvp_anchor=1) for seq in (2, 3)]
        _, stream = self.send_impacts(self.first, [hit(1), *extras], polls=2)
        receipts = self.receive(stream)
        self.assertEqual([it['status'] for it in receipts], ['confirmed'] * 3)
        self.assertEqual([it.get('pvp_anchor') for it in receipts], [None, 1, 1])
        grouped.assert_called_once()
        self.assertEqual(grouped.call_args.args[1], ((1074, 26), (1074, 26)))
        _, stream = self.send_impacts(self.first, extras)
        self.assertEqual(self.receive(stream), receipts[1:])
        self.assertEqual(len(self.calls), 3)
        _, stream = self.send_impacts(self.first, [dict(hit(4, target=943), pvp_anchor=1)])
        self.assertEqual(self.receive(stream)[0]['status'], 'rejected')
        self.assertEqual(len(self.calls), 3)

    def configure_npc_salvo(self, target_index=1074, **options):
        def shield_hits(binding, hits):
            target = hits[0][0]
            if self.health[target][0] < sum(amount for _, amount in hits):
                raise CombatImpactRejected()
            return tuple(self.apply(binding, *impact) for impact in hits)

        self.service.close()
        self.npc_encounter = Mock(return_value=('window', 'observed NPC'))
        self.npc_shield_hits = Mock(side_effect=shield_hits)
        ordinary_group = Mock(side_effect=AssertionError('unexpected ordinary group'))
        self.service = CompanyCombatService(self.grants.get, self.apply, apply_impacts=ordinary_group,
            npc_shield_trial=NpcShieldTrial(target_index, self.npc_encounter, self.npc_shield_hits,
                                            self.npc_shield_hits, **options))
        self.addCleanup(self.service.close)

    def test_idle_aim_reconnect_and_lost_receipt_preserve_both_sequences(self):
        self.configure_npc_salvo(1700, independent_shooters=True)
        self.health[1700] = 1000, 3600
        client = CompanyCombatClient(self.service.port, self.first)
        self.addCleanup(client.close)

        def drive(future):
            deadline = time.monotonic() + 2
            while not future.done() and time.monotonic() < deadline:
                self.service.poll()
                time.sleep(.001)
            return future.result(timeout=.1)

        with ThreadPoolExecutor(max_workers=1) as worker:
            self.assertEqual(drive(worker.submit(client.negotiate_npc_tail, 1700)), PVP_BURST_MAX_EXTRAS)
            peer, = self.service._peers.values()
            self.service._drop(peer)  # Simulate the long pause for another player's join.
            self.assertTrue(client.report_npc_aim(1700, 1))
            self.service.poll()
            self.assertEqual(self.service.damage_push_stats()['npc_aim_reports'], 1)
            self.assertEqual(client.last_written_impact_id, 0)
            self.assertFalse(self.calls)

            impacts = [hit(1, 1700)]
            with patch.object(self.service, '_write', side_effect=lambda peer, now: self.service._drop(peer)):
                with self.assertRaises(ConnectionError):
                    drive(worker.submit(client.exchange, impacts))
            self.assertFalse(client.report_npc_aim(1700, 2))
            receipt, = drive(worker.submit(client.exchange, impacts))
            self.assertEqual((receipt['order'], receipt['shield']), (1, 974))
            self.assertEqual(self.service.damage_push_stats()['npc_aim_reports'], 1)
            self.assertEqual(len(self.calls), 1)

    def test_target_reports_are_advisory_across_reconnect_and_cannot_supply_a_hit(self):
        self.configure_npc_salvo(1700, independent_shooters=True)
        self.health[1700] = 1000, 3600
        fields = json.loads(self.frame(self.first, []))
        del fields['impacts']
        fields['target_index'] = 1700
        aim = dict(fields, kind='combat_npc_aim', sequence=1)

        def negotiated_peer():
            conn, stream = self.open()
            conn.sendall(encode_frame(dict(fields, kind='combat_npc_tail_limit')))
            self.service.poll()
            self.assertIs(json.loads(stream.readline())['accepts_npc_aim'], True)
            return conn, stream

        # A miss, then a repeat on a new socket and a real hit sharing one read.
        first, _ = negotiated_peer()
        first.sendall(encode_frame(aim))
        self.service.poll()
        self.assertFalse(self.calls)
        self.assertFalse(self.service._burst_anchors)
        first.close()
        conn, stream = negotiated_peer()
        conn.sendall(encode_frame(aim) + self.frame(self.first, [hit(1, 1700)]))
        self.service.poll()
        self.assertEqual(self.receive(stream)[0]['shield'], 974)
        self.assertEqual(self.service.damage_push_stats()['npc_aim_reports'], 1)

        for invalid in (dict(sequence=True), dict(sequence=0), dict(target_index=943), dict(amount=26),
                        dict(shooter_index=943)):
            with self.subTest(invalid=invalid):
                conn, stream = negotiated_peer()
                conn.sendall(encode_frame(dict(aim, **invalid)))
                self.service.poll()
                self.assertEqual(stream.readline(), b'')
        self.assertEqual(self.service.damage_push_stats()['npc_aim_reports'], 1)
        self.assertEqual(len(self.calls), 1)

    def test_independent_npc_salvos_interleave_same_local_ids_and_replay_once_per_pilot(self):
        self.configure_npc_salvo(1700, independent_shooters=True)
        self.health[1700] = 1000, 3600
        pilots = self.first, self.second
        connections = [self.open(), self.open()]
        salvos = [[hit(1, 1700)] + [dict(hit(i, 1700), pvp_anchor=1) for i in range(2, n + 1)]
                  for n in (3, 4)]
        receipts = [[], []]
        # Both direct reports are queued before either pilot gets a receipt.
        # Both anchors must then survive the competing queues of follow-ups.
        for part in (slice(1), slice(1, None)):
            for pilot, (conn, _), salvo in zip(pilots, connections, salvos, strict=True):
                conn.sendall(self.frame(pilot, salvo[part]))
            self.service.poll()
            self.service.poll()
            for (_, stream), rows in zip(connections, receipts, strict=True):
                rows.extend(self.receive(stream))

        for pilot, salvo, rows, orders in zip(pilots, salvos, receipts, ((1, 3, 4), (2, 5, 6, 7)), strict=True):
            self.assertEqual(rows, [dict(item, order=order, status='confirmed', shield=1000 - 26 * order, hull=3600)
                                    for item, order in zip(salvo, orders, strict=True)])
            _, retry = self.send_impacts(pilot, salvo)
            self.assertEqual(self.receive(retry), rows)
        self.assertEqual([call[0] for call in self.calls], [1073, 943, 1073, 1073, 943, 943, 943])
        self.assertEqual(self.health[1700], (818, 3600))
        self.assertEqual([len(c.args[1]) for c in self.npc_shield_hits.call_args_list], [1, 1, 2, 3])

    def test_other_pilot_cannot_borrow_or_cancel_an_independent_npc_anchor(self):
        self.configure_npc_salvo(1700, independent_shooters=True)
        self.health[1700] = 1000, 3600
        for pilot, target in ((self.first, 1700), (self.second, 1074)):
            _, stream = self.send_impacts(pilot, [hit(1, target)])
            self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')
        tail = [dict(hit(2, 1700), pvp_anchor=1)]
        for pilot, expected in ((self.second, 'rejected'), (self.first, 'confirmed')):
            _, stream = self.send_impacts(pilot, tail)
            self.assertEqual(self.receive(stream)[0]['status'], expected)
        self.assertEqual(self.calls, [(1073, 1700, 26), (943, 1074, 26), (1073, 1700, 26)])
        self.assertEqual(self.health[1700], (948, 3600))

    def test_default_npc_trial_still_expires_the_anchor_on_another_pilots_direct_hit(self):
        self.configure_npc_salvo()
        self.health[1074] = 1000, 3600
        for pilot in (self.first, self.second):
            _, stream = self.send_impacts(pilot, [hit(1)])
            self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')
        _, stream = self.send_impacts(self.first, [dict(hit(2), pvp_anchor=1)])
        self.assertEqual(self.receive(stream)[0]['status'], 'rejected')
        self.assertEqual(self.health[1074], (948, 3600))

    def test_npc_salvo_receipts_count_every_shield_debit_once_including_singleton_tail(self):
        self.configure_npc_salvo()
        self.health[1074] = 5750, 3600
        hits = [hit(1)] + [dict(hit(seq), pvp_anchor=1) for seq in range(2, 18)]
        _, stream = self.send_impacts(self.first, hits[:-1], polls=2)
        receipts = self.receive(stream)
        _, stream = self.send_impacts(self.first, hits[-1:])
        receipts.extend(self.receive(stream))
        self.assertEqual([r['shield'] for r in receipts], [5750 - 26 * i for i in range(1, 18)])
        self.assertTrue(all(r['status'] == 'confirmed' and r['hull'] == 3600 for r in receipts))
        _, stream = self.send_impacts(self.first, hits)
        self.assertEqual(self.receive(stream), receipts)
        self.assertEqual([len(c.args[1]) for c in self.npc_shield_hits.call_args_list], [1, 15, 1])

    def test_negotiated_npc_tail_retries_the_whole_batch_after_first_receipt_frame_is_lost(self):
        self.configure_npc_salvo()
        self.health[1074] = 5750, 3600
        client = CompanyCombatClient(self.service.port, self.first)
        self.addCleanup(client.close)
        tail = [dict(hit(sequence), pvp_anchor=1) for sequence in range(2, 65)]
        original_write = self.service._write
        split_sizes = []

        def drop_after_first_frame(peer, now):
            rows = peer.outgoing.splitlines(keepends=True)
            if len(rows) == 2:
                split_sizes.extend(len(json.loads(row)['receipts']) for row in rows)
                peer.connection.sendall(rows[0])
                self.service._drop(peer)
            else:
                original_write(peer, now)

        def drive(future):
            deadline = time.monotonic() + 2
            while not future.done() and time.monotonic() < deadline:
                self.service.poll()
                time.sleep(.001)
            return future.result(timeout=.1)

        with ThreadPoolExecutor(max_workers=1) as worker:
            self.assertEqual(drive(worker.submit(client.negotiate_npc_tail, 1074)), PVP_BURST_MAX_EXTRAS)
            self.assertEqual(drive(worker.submit(client.exchange, [hit(1)]))[0]['status'], 'confirmed')
            with patch.object(self.service, '_write', side_effect=drop_after_first_frame):
                with self.assertRaises(ConnectionError):
                    drive(worker.submit(client.exchange, tail))
            receipts = drive(worker.submit(client.exchange, tail))
        self.assertEqual(split_sizes, [32, 31])
        self.assertEqual([(r['id'], r['order'], r['shield']) for r in receipts],
                         [(n, n, 5750 - 26 * n) for n in range(2, 65)])
        self.assertTrue(all(r['status'] == 'confirmed' for r in receipts))
        self.assertEqual([len(c.args[1]) for c in self.npc_shield_hits.call_args_list], [1, 63])

    def test_long_npc_tail_requires_its_own_authenticated_peer_capability(self):
        self.configure_npc_salvo()
        impacts = [dict(hit(sequence), pvp_anchor=1) for sequence in range(2, 37)]
        self.health[1074] = 5750, 3600
        _, stream = self.send_impacts(self.first, [hit(1)])
        self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')

        def probe(connection, stream, target, credential=None):
            request = json.loads(self.frame(credential or self.first, []))
            del request['impacts']
            connection.sendall(encode_frame(dict(request, kind='combat_npc_tail_limit', target_index=target)))
            self.service.poll()
            return stream.readline()

        peer, stream = self.open()
        self.assertEqual(json.loads(probe(peer, stream, 943))['max_hits'], 32)
        peer.sendall(self.frame(self.first, impacts))
        self.service.poll()
        self.assertEqual(stream.readline(), b'')
        peer, stream = self.open()
        self.assertEqual(probe(peer, stream, 1074, dict(self.first, ticket='f' * 64)), b'')
        peer, stream = self.open()
        self.assertEqual(json.loads(probe(peer, stream, 1074))['max_hits'], 63)
        fresh, fresh_stream = self.open()
        fresh.sendall(self.frame(self.first, impacts))
        self.service.poll()
        self.assertEqual(fresh_stream.readline(), b'')
        self.npc_shield_hits.assert_called_once()
        peer.sendall(self.frame(self.first, impacts))
        self.service.poll()
        self.assertEqual([len(self.receive(stream)), len(self.receive(stream))], [32, 3])
        self.assertEqual([len(c.args[1]) for c in self.npc_shield_hits.call_args_list], [1, 35])

    def test_long_npc_tail_shape_and_worst_case_wire_bounds(self):
        anchor = MAX_COUNTER - PVP_BURST_MAX_EXTRAS
        impacts = [dict(hit(n, 200000, 26.0), pvp_anchor=anchor) for n in range(anchor + 1, MAX_COUNTER + 1)]
        self.assertEqual(validate_impacts(impacts, 1073, npc_tail_target=200000), impacts)
        request = self.frame(dict(self.first, index=199999), impacts)
        self.assertLessEqual(len(request) - 1, MAX_FRAME)
        receipts = [dict(item, order=item['id'], status='confirmed',
                         shield=1.1234567890123456e-300, hull=1.1234567890123456e-300)
                    for item in impacts]
        for offset in range(0, len(receipts), MAX_BATCH):
            response = encode_frame(dict(kind='combat_receipts', generation='a' * 32,
                                         registry_epoch='b' * 32, shooter_index=199999,
                                         receipts=receipts[offset:offset + MAX_BATCH]))
            self.assertLessEqual(len(response) - 1, MAX_FRAME)
        for invalid, target in (
                (impacts, None), (impacts, 199998), (impacts + [impacts[-1]], 200000),
                ([hit(anchor + 1, 200000), *impacts[1:]], 200000),
                (impacts[:1] + [dict(impacts[1], pvp_anchor=anchor + 1)] + impacts[2:], 200000)):
            with self.subTest(target=target), self.assertRaises(ValueError):
                validate_impacts(invalid, 1073, npc_tail_target=target)

    def test_refused_npc_tail_cannot_spill_onto_hull_or_reopen_the_anchor(self):
        self.configure_npc_salvo()
        self.health[1074] = 52, 3600
        hits = [hit(1)] + [dict(hit(seq), pvp_anchor=1) for seq in (2, 3)]
        _, stream = self.send_impacts(self.first, hits, polls=2)
        self.assertEqual([r['status'] for r in self.receive(stream)], ['confirmed', 'rejected', 'rejected'])
        _, stream = self.send_impacts(self.first, [dict(hit(4), pvp_anchor=1)])
        self.assertEqual(self.receive(stream)[0]['status'], 'rejected')
        self.assertEqual(self.health[1074], (26, 3600))
        self.assertEqual(self.npc_shield_hits.call_count, 2)

    def test_npc_anchor_expires_even_when_the_helm_and_target_stay_current(self):
        self.configure_npc_salvo()
        with patch('authority.company_combat_service.time.monotonic', return_value=100) as clock:
            _, stream = self.send_impacts(self.first, [hit(1)])
            self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')
            clock.return_value += 16
            _, stream = self.send_impacts(self.first, [dict(hit(2), pvp_anchor=1)])
            self.assertEqual(self.receive(stream)[0]['status'], 'rejected')
        self.npc_shield_hits.assert_called_once()

    def test_npc_direct_can_reach_hull_but_cannot_anchor_inferred_hits(self):
        self.configure_npc_salvo()
        self.health[1074] = 10, 3600
        hits = [hit(1), dict(hit(2), pvp_anchor=1)]
        _, stream = self.send_impacts(self.first, hits, polls=3)
        receipts = self.receive(stream)
        self.assertEqual([(r['order'], r['status']) for r in receipts], [(1, 'confirmed'), (2, 'rejected')])
        self.assertEqual(self.health[1074], (0, 3584))
        self.npc_shield_hits.assert_called_once()

    def test_changed_npc_encounter_stops_a_tail_and_uncertain_damage_is_never_replayed(self):
        self.configure_npc_salvo()
        _, stream = self.send_impacts(self.first, [hit(1)])
        self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')
        self.npc_encounter.return_value = ('different window',)
        _, stream = self.send_impacts(self.first, [dict(hit(2), pvp_anchor=1)])
        self.assertEqual(self.receive(stream)[0]['status'], 'rejected')
        self.npc_shield_hits.side_effect = RuntimeError('lost native confirmation')
        with self.assertLogs('authority.company_combat_service', level='ERROR'):
            _, stream = self.send_impacts(self.first, [hit(3)])
        uncertain = self.receive(stream)
        self.assertEqual(uncertain[0]['status'], 'unknown')
        _, stream = self.send_impacts(self.first, [hit(3)])
        self.assertEqual(self.receive(stream), uncertain)
        self.assertEqual(self.npc_shield_hits.call_count, 2)

    def test_two_pilot_shield_salvo_keeps_each_order_and_replays_the_same_receipts(self):
        def apply_salvo(binding, hits):
            return tuple(self.apply(binding, *impact) for impact in hits)

        native_salvo = Mock(side_effect=apply_salvo)
        ordinary_group = Mock(side_effect=apply_salvo)
        two_pilots = Mock(return_value=True)
        self.configure_pvp_burst(group=ordinary_group, apply_shield_salvo=native_salvo,
                                 paired_shield_session=two_pilots)
        hits = [hit(1), dict(hit(2), pvp_anchor=1), dict(hit(3), pvp_anchor=1)]
        _, stream = self.send_impacts(self.first, hits)
        receipts = self.receive(stream)
        self.assertEqual([(r['order'], r['shield']) for r in receipts], [(1, 2974), (2, 2948), (3, 2922)])
        _, retry = self.send_impacts(self.first, hits)
        self.assertEqual(self.receive(retry), receipts)
        native_salvo.assert_called_once()
        ordinary_group.assert_not_called()

        # With another admitted player the original directly confirmed anchor
        # and a separate group of two extras still work.
        two_pilots.return_value = False
        hits = [hit(4), dict(hit(5), pvp_anchor=4), dict(hit(6), pvp_anchor=4)]
        _, stream = self.send_impacts(self.first, hits, polls=2)
        self.assertEqual([r['shield'] for r in self.receive(stream)], [2896, 2870, 2844])
        native_salvo.assert_called_once()
        ordinary_group.assert_called_once()

    def test_retry_of_full_combined_frame_preserves_the_anchor_for_the_next_frame(self):
        def apply_group(binding, impacts):
            return tuple(self.apply(binding, *impact) for impact in impacts)

        combined = Mock(side_effect=apply_group)
        continuation = Mock(side_effect=apply_group)
        self.configure_pvp_burst(group=continuation, apply_shield_salvo=combined, paired_shield_session=lambda: True)
        self.health[1074] = 2366, 3600
        # The longest supported Bolt burst has one direct contact and 63 additional shield debits.
        impacts = [hit(1)] + [dict(hit(sequence), pvp_anchor=1) for sequence in range(2, 65)]
        first_frame, second_frame = impacts[:MAX_BATCH], impacts[MAX_BATCH:]
        _, reply = self.send_impacts(self.first, first_frame)
        first_receipts = self.receive(reply)
        _, retry = self.send_impacts(self.first, first_frame)
        self.assertEqual(self.receive(retry), first_receipts)
        _, reply = self.send_impacts(self.first, second_frame)
        receipts = first_receipts + self.receive(reply)

        for sequence, receipt in enumerate(receipts, start=1):
            self.assertEqual((receipt['id'], receipt['order'], receipt['status'], receipt['shield'], receipt['hull']),
                             (sequence, sequence, 'confirmed', 2366 - 26 * sequence, 3600))
        self.assertEqual(len(receipts), len(impacts))
        combined.assert_called_once()
        continuation.assert_called_once()
        self.assertEqual(len(self.calls), len(impacts))
        self.assertEqual(self.health[1074], (702, 3600))

    def test_queued_rival_for_the_same_target_prevents_combined_shield_attribution(self):
        combined = Mock()
        self.configure_pvp_burst(group=Mock(), apply_shield_salvo=combined, paired_shield_session=lambda: True)
        shooter, shooter_reply = self.open()
        rival, rival_reply = self.open()
        shooter.sendall(self.frame(self.first, [hit(1), dict(hit(2), pvp_anchor=1)]))
        rival.sendall(self.frame(self.second, [hit(1)]))
        for _ in range(3):
            self.service.poll()
        self.assertEqual([r['status'] for r in self.receive(shooter_reply)], ['confirmed', 'rejected'])
        self.assertEqual(self.receive(rival_reply)[0]['status'], 'confirmed')
        combined.assert_not_called()
        self.assertEqual([call[0] for call in self.calls], [1073, 943])

    def test_combined_salvo_zero_write_refusal_only_dispatches_the_direct_hit(self):
        refused = Mock(poll=Mock(side_effect=CombatImpactRejected))
        native_salvo = Mock(return_value=refused)
        self.configure_pvp_burst(group=Mock(), apply_shield_salvo=native_salvo, paired_shield_session=lambda: True)
        self.health[1074] = 15, 3600
        hits = [hit(1), dict(hit(2), pvp_anchor=1), dict(hit(3), pvp_anchor=1)]
        _, stream = self.send_impacts(self.first, hits, polls=3)
        receipts = self.receive(stream)
        self.assertEqual([(r['order'], r['status']) for r in receipts],
                         [(1, 'confirmed'), (2, 'rejected'), (3, 'rejected')])
        self.assertEqual((receipts[0]['shield'], receipts[0]['hull']), (0, 3589))
        self.assertEqual(self.service._settled_order, 3)
        _, stream = self.send_impacts(self.first, hits)
        self.assertEqual(self.receive(stream), receipts)
        self.assertEqual(self.calls, [(1073, 1074, 26)])
        native_salvo.assert_called_once()

    def test_uncertain_combined_salvo_is_never_reissued_even_on_identical_retry(self):
        operation = Mock(poll=Mock(side_effect=RuntimeError('independent shield read did not return')))
        native_salvo = Mock(return_value=operation)
        self.configure_pvp_burst(group=Mock(), apply_shield_salvo=native_salvo, paired_shield_session=lambda: True)
        hits = [hit(1), dict(hit(2), pvp_anchor=1)]
        with self.assertLogs('authority.company_combat_service', level='ERROR'):
            _, stream = self.send_impacts(self.first, hits, polls=3)
        receipts = self.receive(stream)
        self.assertTrue(self.service.poisoned)
        self.assertEqual([r['status'] for r in receipts], ['unknown', 'unknown'])
        _, retry = self.send_impacts(self.first, hits)
        self.assertEqual(self.receive(retry), receipts)
        native_salvo.assert_called_once()
        self.assertEqual(self.calls, [])

    def test_reciprocal_bursts_with_identical_anchor_ids_keep_their_own_targets(self):
        def apply_group(binding, impacts):
            return tuple(self.apply(binding, target, amount) for target, amount in impacts)

        self.configure_pvp_burst(group=apply_group)
        defender = self.grant(1074)
        seats = {(1073, 1074): defender['generation'], (1074, 1073): self.first['generation']}
        self.pair_lookup.side_effect = lambda binding, target: seats.get((binding[2], target))
        self.health = {1073: (2366, 3600), 1074: (2366, 3600)}
        bursts = []
        for pilot, target, count in ((self.first, 1074, 9), (defender, 1073, 5)):
            impacts = [hit(1, target)] + [dict(hit(seq, target), pvp_anchor=1) for seq in range(2, count + 1)]
            connection, reply = self.open()
            connection.sendall(self.frame(pilot, impacts))
            bursts.append((pilot, impacts, reply))

        for _ in range(4):
            self.service.poll()
        orders = []
        for pilot, impacts, reply in bursts:
            receipts = self.receive(reply)
            self.assertEqual(len(receipts), len(impacts))
            for receipt, impact in zip(receipts, impacts):
                self.assertEqual(receipt, dict(impact, order=receipt['order'], status='confirmed',
                                               shield=2366 - 26 * impact['id'], hull=3600))
                orders.append(receipt['order'])
            # Either pilot can retry the original batch after the other's shots.
            _, retry = self.send_impacts(pilot, impacts)
            self.assertEqual(self.receive(retry), receipts)
        self.assertEqual(sorted(orders), list(range(1, 15)))
        self.assertEqual(self.health, {1073: (2236, 3600), 1074: (2132, 3600)})
        self.assertEqual(len(self.calls), len(orders))

    def test_lost_inferred_receipt_is_replayed_after_the_window_expires_without_a_new_write(self):
        self.configure_pvp_burst()
        _, stream = self.send_impacts(self.first, [hit(1)])
        self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')
        pending = Mock(poll=Mock(return_value=None))
        # The adapter writes once and reports asynchronously, after this socket has gone.
        def apply(binding, target, amount):
            pending.poll.return_value = self.apply(binding, target, amount)
            return pending
        self.service._apply_impact = apply
        inferred = dict(hit(2), pvp_anchor=1)
        connection, stream = self.send_impacts(self.first, [inferred])
        stream.close()
        connection.close()
        self.pair = None
        self.service.poll()
        self.service.poll()
        _, replay = self.send_impacts(self.first, [inferred])
        self.assertEqual([(r['order'], r['pvp_anchor'], r['status']) for r in self.receive(replay)],
                         [(2, 1, 'confirmed')])
        self.assertEqual(len(self.calls), 2)

    def test_group_no_write_fallback_preserves_inferred_orders_and_rechecks_pair(self):
        grouped = Mock(side_effect=CombatImpactRejected)
        self.configure_pvp_burst(group=grouped)
        _, stream = self.send_impacts(self.first, [hit(1)])
        self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')
        extras = [dict(hit(seq), pvp_anchor=1) for seq in (2, 3)]
        _, stream = self.send_impacts(self.first, extras, polls=2)
        self.assertEqual(len(self.calls), 2)
        self.pair = ('new-window', 'target admission')
        self.service.poll()
        self.assertEqual([(r['order'], r['status']) for r in self.receive(stream)],
                         [(2, 'confirmed'), (3, 'rejected')])
        self.assertEqual(len(self.calls), 2)

    def test_competing_report_invalidates_anchor_before_front_batch_dispatch(self):
        self.configure_pvp_burst()
        _, stream = self.send_impacts(self.first, [hit(1)])
        self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')
        # A competing shooter queued behind the inferred hit still invalidates it.
        first, first_reply = self.open()
        rival, rival_reply = self.open()
        first.sendall(self.frame(self.first, [dict(hit(2), pvp_anchor=1)]))
        rival.sendall(self.frame(self.second, [hit(1)]))
        self.service.poll()
        self.service.poll()
        self.assertEqual(self.receive(first_reply)[0]['status'], 'rejected')
        self.assertEqual(self.receive(rival_reply)[0]['status'], 'confirmed')
        self.assertEqual([call[0] for call in self.calls], [1073, 943])

    def test_anchor_confirmed_after_readmission_cannot_authorize_inference(self):
        pending = Mock(poll=Mock(return_value=None))
        self.configure_pvp_burst(apply=Mock(return_value=pending))
        _, stream = self.send_impacts(self.first, [hit(1)])
        self.pair = None
        self.service.poll()
        self.pair = ('running-window', 'replacement target admission')
        pending.poll.return_value = (2900, 3600)
        self.service.poll()
        self.service.poll()
        self.assertEqual(self.receive(stream)[0]['status'], 'confirmed')
        _, stream = self.send_impacts(self.first, [dict(hit(2), pvp_anchor=1)])
        self.assertEqual(self.receive(stream)[0]['status'], 'rejected')

    def test_only_confirmed_26_direct_replaces_anchor_and_extras_expire_at_cap(self):
        def group(binding, impacts):
            return tuple(self.apply(binding, *impact) for impact in impacts)

        self.configure_pvp_burst(group=group)
        _, stream = self.send_impacts(self.first, [hit(1, amount=25), dict(hit(2), pvp_anchor=1)], polls=2)
        self.assertEqual([r['status'] for r in self.receive(stream)], ['confirmed', 'rejected'])
        _, stream = self.send_impacts(self.first, [hit(3), hit(4)])
        self.assertEqual([r['status'] for r in self.receive(stream)], ['confirmed', 'confirmed'])
        for start, end in ((5, 37), (37, 68)):
            _, stream = self.send_impacts(self.first, [dict(hit(seq), pvp_anchor=4) for seq in range(start, end)])
            self.assertTrue(all(r['status'] == 'confirmed' for r in self.receive(stream)))
        self.assertEqual(self.service._burst_anchors, {})
        _, stream = self.send_impacts(self.first, [dict(hit(68), pvp_anchor=4)])
        self.assertEqual(stream.readline(), b'')
        self.assertEqual(len(self.calls), 66)

    def test_fifo_batches_multi_reporter_health_and_retry_versions(self):
        second, second_reply = self.open()
        first, first_reply = self.open()
        original = self.frame(self.first, [hit(1), hit(2, 943, 10)])
        first.sendall(original)
        self.service.poll()
        self.assertTrue(self.service.pending)
        self.assertEqual(self.calls, [(1073, 1074, 26)])
        second.sendall(self.frame(self.second, [hit(1)]))
        self.service.poll()
        self.service.poll()
        receipts = self.receive(first_reply)
        self.assertEqual([(row['order'], row['shield'], row['hull']) for row in receipts],
                         [(1, 4, 3600), (2, 90, 1000)])
        self.assertEqual(self.receive(second_reply),
                         [dict(hit(1), order=3, status='confirmed', shield=0, hull=3578)])

        repeat, repeat_reply = self.open()
        repeat.sendall(original)
        self.service.poll()
        self.assertEqual(self.receive(repeat_reply), receipts)
        self.assertEqual(self.calls, [(1073, 1074, 26), (1073, 943, 10), (943, 1074, 26)])
        self.assertEqual(self.health[1074], (0, 3578))

    def test_changed_retry_and_expired_retry_do_not_apply_new_suffix(self):
        with patch('authority.company_combat_service.RECEIPT_HISTORY', 2):
            first, reply = self.open()
            first.sendall(self.frame(self.first, [hit(1), hit(2), hit(3)]))
            for _ in range(3):
                self.service.poll()
            self.assertEqual(len(self.receive(reply)), 3)

            first.sendall(self.frame(self.first, [hit(2), hit(3, amount=25), hit(4)]))
            self.service.poll()
            self.assertEqual(reply.readline(), b'')
            again, old_reply = self.open()
            again.sendall(self.frame(self.first, [hit(1)]))
            self.service.poll()
            self.assertEqual(old_reply.readline(), b'')
            self.assertEqual(len(self.calls), 3)

            latest, latest_reply = self.open()
            latest.sendall(self.frame(self.first, [hit(3), hit(4)]))
            self.service.poll()
            self.assertEqual([row['order'] for row in self.receive(latest_reply)], [3, 4])
            self.assertEqual(len(self.calls), 4)

    def test_bad_frames_cannot_write_and_partial_peer_does_not_block(self):
        incomplete, _ = self.open()
        incomplete.sendall(self.frame(self.first, [hit(1)])[:20])
        malformed = (
            self.frame(self.first, [hit(1)], ticket=self.first['ticket']),
            self.frame(self.first, [hit(1)], registry_epoch='a' * 32),
            self.frame(self.first, [hit(1)], generation='f' * 32),
            self.frame(self.first, [hit(1)], shooter_index=943),
            self.frame(self.first, [hit(1, 1073)]),
            self.frame(self.first, [hit(1, amount=True)]),
            self.frame(self.first, [hit(2)]),
            self.frame(self.first, [hit(sequence) for sequence in range(1, MAX_BATCH + 2)]),
        )
        for frame in malformed:
            connection, reply = self.open()
            connection.sendall(frame)
            self.service.poll()
            self.assertEqual(reply.readline(), b'')
        self.assertFalse(self.calls)
        healthy, reply = self.open()
        healthy.sendall(self.frame(self.second, [hit(1)]))
        self.service.poll()
        self.assertEqual(self.receive(reply)[0]['status'], 'confirmed')

    def test_revoke_admission_between_impacts(self):
        first, reply = self.open()
        first.sendall(self.frame(self.first, [hit(1), hit(2)]))
        self.service.poll()
        del self.grants[derive_combat_ticket(self.first['ticket'])]
        self.service.poll()
        self.assertEqual(reply.readline(), b'')
        self.assertEqual(self.calls, [(1073, 1074, 26)])
        retry, retry_reply = self.open()
        retry.sendall(self.frame(self.first, [hit(1)]))
        self.service.poll()
        self.assertEqual(retry_reply.readline(), b'')

    def test_no_adapter_and_certain_refusal_leave_writes_closed_or_available(self):
        self.service.close()
        adapter = Mock(side_effect=(CombatImpactRejected(), (4, 3600)))
        service = self.service = CompanyCombatService(self.grants.get, adapter)
        self.addCleanup(service.close)
        first, reply = self.open()
        first.sendall(self.frame(self.first, [hit(1), hit(2)]))
        service.poll()
        service.poll()
        self.assertEqual([row['status'] for row in self.receive(reply)], ['rejected', 'confirmed'])
        self.assertEqual(adapter.call_count, 2)
        self.assertFalse(service.poisoned)

        service.close()
        service = self.service = CompanyCombatService(self.grants.get, None)
        self.addCleanup(service.close)
        first, reply = self.open()
        first.sendall(self.frame(self.first, [hit(1)]))
        service.poll()
        self.assertEqual(self.receive(reply),
                         [dict(hit(1), order=1, status='rejected', shield=None, hull=None)])
        self.assertFalse(service.poisoned)

    def test_uncertain_native_outcome_is_cached_and_poisoned(self):
        self.service.close()
        adapter = Mock(side_effect=TimeoutError('native receipt lost'))
        service = self.service = CompanyCombatService(self.grants.get, adapter)
        self.addCleanup(service.close)
        first, reply = self.open()
        frame = self.frame(self.first, [hit(1), hit(2)])
        first.sendall(frame)
        with self.assertLogs('authority.company_combat_service', level='ERROR'):
            service.poll()
        service.poll()
        receipts = self.receive(reply)
        self.assertEqual([(row['status'], row['shield'], row['hull']) for row in receipts],
                         [('unknown', None, None), ('rejected', None, None)])
        self.assertTrue(service.poisoned)

        first.sendall(frame)
        service.poll()
        self.assertEqual(self.receive(reply), receipts)
        other, other_reply = self.open()
        other.sendall(self.frame(self.second, [hit(1)]))
        service.poll()
        self.assertEqual(self.receive(other_reply)[0]['status'], 'rejected')
        self.assertEqual(adapter.call_count, 1)

    def test_deferred_receipt_survives_disconnect_and_serializes_later_writes(self):
        self.service.close()
        operation = Mock()
        operation.poll.return_value = None
        begin = Mock(side_effect=(operation, (0, 3578)))
        service = self.service = CompanyCombatService(self.grants.get, begin)
        self.addCleanup(service.close)
        original, original_reply = self.open()
        frame = self.frame(self.first, [hit(1)])
        original.sendall(frame)
        service.poll()
        self.assertTrue(service.native_pending)
        original_reply.close()
        original.close()

        retry, reply = self.open()
        second, second_reply = self.open()
        retry.sendall(frame)
        second.sendall(self.frame(self.second, [hit(1)]))
        service.poll()
        self.assertFalse(select.select([retry, second], [], [], 0)[0])
        self.assertEqual(begin.call_count, 1)

        operation.poll.return_value = (4, 3600)
        self.assertTrue(service.settle_pending())
        self.assertFalse(service.native_pending)
        self.assertEqual(begin.call_count, 1)
        for _ in range(3):
            service.poll()
        self.assertEqual(self.receive(reply),
                         [dict(hit(1), order=1, status='confirmed', shield=4, hull=3600)])
        self.assertEqual(self.receive(second_reply),
                         [dict(hit(1), order=2, status='confirmed', shield=0, hull=3578)])
        self.assertEqual(begin.call_count, 2)

    def test_deferred_revocation_settles_the_dispatched_command_without_a_new_one(self):
        self.service.close()
        operation = Mock()
        operation.poll.side_effect = (None, (4, 3600))
        begin = Mock(side_effect=(operation, (0, 3578)))
        service = self.service = CompanyCombatService(self.grants.get, begin)
        self.addCleanup(service.close)
        connection, reply = self.open()
        connection.sendall(self.frame(self.first, [hit(1), hit(2)]))
        service.poll()
        del self.grants[derive_combat_ticket(self.first['ticket'])]

        self.assertFalse(service.settle_pending())
        self.assertTrue(service.settle_pending())
        self.assertEqual(operation.poll.call_count, 2)
        self.assertEqual(begin.call_count, 1)
        service.poll()
        self.assertEqual(reply.readline(), b'')
        second, second_reply = self.open()
        second.sendall(self.frame(self.second, [hit(1)]))
        service.poll()
        self.assertEqual(self.receive(second_reply)[0]['order'], 2)
        self.assertEqual(begin.call_count, 2)

    def test_deferred_timeout_only_poisoned_after_provider_reports_uncertainty(self):
        self.service.close()
        operation = Mock()
        operation.poll.side_effect = (None, TimeoutError('native receipt lost'))
        begin = Mock(return_value=operation)
        service = self.service = CompanyCombatService(self.grants.get, begin)
        self.addCleanup(service.close)
        connection, reply = self.open()
        frame = self.frame(self.first, [hit(1), hit(2)])
        connection.sendall(frame)
        service.poll()
        service.poll()
        self.assertTrue(service.native_pending)
        self.assertFalse(service.poisoned)
        self.assertFalse(select.select([connection], [], [], 0)[0])
        with self.assertLogs('authority.company_combat_service', level='ERROR'):
            service.poll()
        self.assertTrue(service.poisoned)
        self.assertFalse(service.native_pending)
        service.poll()
        receipts = self.receive(reply)
        self.assertEqual([row['status'] for row in receipts], ['unknown', 'rejected'])
        connection.sendall(frame)
        service.poll()
        self.assertEqual(self.receive(reply), receipts)
        self.assertEqual(begin.call_count, 1)

    def grouped_service(self, single, group, **options):
        self.service.close()
        self.service = CompanyCombatService(self.grants.get, single, apply_impacts=group, **options)
        self.addCleanup(self.service.close)

    def test_complete_native_group_replies_on_its_settlement_poll(self):
        operation = Mock(poll=Mock(return_value=None))
        single, group = Mock(return_value=(4, 3600)), Mock(return_value=operation)
        self.grouped_service(single, group)
        first, first_reply = self.open()
        first.sendall(self.frame(self.first, [hit(i) for i in range(1, MAX_BATCH + 1)]))
        self.service.poll()
        self.assertTrue(self.service.native_pending)
        second, second_reply = self.open()
        second.sendall(self.frame(self.second, [hit(1)]))
        self.service.poll()
        self.assertFalse(select.select([first, second], [], [], 0)[0])

        health = tuple((2366 - 26 * i, 3600) for i in range(1, MAX_BATCH + 1))
        operation.poll.return_value = health
        self.service.poll()
        self.assertFalse(self.service.native_pending)
        self.assertEqual(select.select([first, second], [], [], 0)[0], [first])
        receipts = self.receive(first_reply)
        self.assertEqual([(r['id'], r['order'], r['status'], r['shield'], r['hull']) for r in receipts],
                         [(i, i, 'confirmed', shield, hull) for i, (shield, hull) in enumerate(health, 1)])
        group.assert_called_once()
        single.assert_not_called()
        self.assertEqual(self.service.damage_push_stats()['native_operation_attempts'], 1)

        self.service.poll()
        self.assertEqual(self.receive(second_reply)[0]['order'], MAX_BATCH + 1)
        single.assert_called_once()

    def test_native_group_reserves_order_and_skips_a_cached_prefix_on_retry(self):
        group = Mock(side_effect=[((4, 3600), (0, 3578)), ((74, 1000), (0, 3552))])
        self.grouped_service(self.apply, group)
        peer, reply = self.open()
        first = [hit(1), hit(2)]
        peer.sendall(self.frame(self.first, first))
        self.service.poll()
        original = self.receive(reply)
        self.assertEqual([(r['order'], r['shield'], r['hull']) for r in original],
                         [(1, 4, 3600), (2, 0, 3578)])
        mixed = [hit(2), hit(3, 943), hit(4)]
        peer.sendall(self.frame(self.first, mixed))
        self.service.poll()
        received = self.receive(reply)
        self.assertEqual(received[0], original[1])
        self.assertEqual([r['order'] for r in received], [2, 3, 4])
        self.assertEqual([call.args[1] for call in group.call_args_list],
                         [((1074, 26), (1074, 26)), ((943, 26), (1074, 26))])
        peer.sendall(self.frame(self.first, mixed))
        self.service.poll()
        self.assertEqual(self.receive(reply), received)
        peer.sendall(self.frame(self.first, [hit(2, 943), hit(3, 943)]))
        self.service.poll()
        self.assertEqual(reply.readline(), b'')
        self.assertEqual(group.call_count, 2)
        self.assertEqual(self.calls, [])

    def test_rejected_native_group_falls_back_to_its_reserved_orders(self):
        group = Mock(side_effect=CombatImpactRejected('all writes refused by native preflight'))
        single = Mock(side_effect=(CombatImpactRejected('target missing'), (4, 3600), (0, 3578)))
        self.grouped_service(single, group)
        first, first_reply = self.open()
        first.sendall(self.frame(self.first, [hit(1, 943), hit(2)]))
        self.service.poll()
        second, second_reply = self.open()
        second.sendall(self.frame(self.second, [hit(1)]))
        for _ in range(3):
            self.service.poll()
        self.assertEqual([(r['order'], r['status']) for r in self.receive(first_reply)],
                         [(1, 'rejected'), (2, 'confirmed')])
        self.assertEqual(self.receive(second_reply)[0]['order'], 3)
        self.assertFalse(self.service.poisoned)
        group.assert_called_once()
        self.assertEqual(single.call_count, 3)

    def test_health_read_during_serial_fallback_only_advertises_settled_hits(self):
        group = Mock(side_effect=CombatImpactRejected('preflight refused'))
        before = dict(shield=30, maxshield=2366, hull=3600, maxhull=3600)
        after = dict(before, shield=4)
        reads = Mock(side_effect=(Mock(poll=Mock(return_value=before)), Mock(poll=Mock(return_value=after))))
        self.grouped_service(self.apply, group, begin_health_read=reads, health_window=lambda _: 3)
        attacker, _ = self.open()
        victim = self.grant(1074)
        peer, reply = self.open()
        attacker.sendall(self.frame(self.first, [hit(1, 943), hit(2)]))
        peer.sendall(self.health_request(victim, 3, 1))
        self.service.poll()
        baseline = json.loads(reply.readline())
        self.assertEqual((baseline['revision'], baseline['health']), (0, before))
        self.service.poll()
        self.service.poll()
        query = json.loads(self.health_request(victim, 3, 2))
        query['after_revision'] = baseline['revision']
        peer.sendall(encode_frame(query))
        self.service.poll()
        fresh = json.loads(reply.readline())
        self.assertEqual((fresh['revision'], fresh['health']), (2, after))
        self.assertEqual(reads.call_count, 2)

    def test_group_settles_after_revocation_and_preserves_other_pilot_order(self):
        delivered = Mock(poll=Mock(return_value=None))
        group = Mock(return_value=delivered)
        self.grouped_service(self.apply, group)
        first, first_reply = self.open()
        first.sendall(self.frame(self.first, [hit(1), hit(2)]))
        self.service.poll()
        second, second_reply = self.open()
        second.sendall(self.frame(self.second, [hit(1)]))
        del self.grants[derive_combat_ticket(self.first['ticket'])]
        self.service.poll()
        self.assertEqual(self.calls, [])
        delivered.poll.return_value = ((4, 3600), (0, 3578))
        self.assertTrue(self.service.settle_pending())
        for _ in range(2):
            self.service.poll()
        self.assertEqual(first_reply.readline(), b'')
        self.assertEqual(self.receive(second_reply)[0]['order'], 3)
        group.assert_called_once()
        self.assertEqual(len(self.calls), 1)

    def test_incomplete_native_group_remains_unknown_and_refreshes_the_victim(self):
        group_operation = Mock(poll=Mock(return_value=None))
        group = Mock(return_value=group_operation)
        single = Mock()
        before = dict(shield=30, maxshield=2366, hull=3600, maxhull=3600)
        after = dict(before, shield=4)
        read = Mock(side_effect=(Mock(poll=Mock(return_value=before)), Mock(poll=Mock(return_value=after))))
        self.grouped_service(single, group, begin_health_read=read, health_window=lambda _: 3)
        victim = self.grant(1074)
        target_peer, target_reply = self.open()
        target_peer.sendall(self.health_request(victim, 3, 1))
        self.service.poll()
        initial = json.loads(target_reply.readline())
        self.assertEqual(initial['health'], before)

        peer, reply = self.open()
        frame = self.frame(self.first, [hit(1), hit(2, 943)])
        peer.sendall(frame)
        self.service.poll()
        peer.close()
        reply.close()
        retry, retry_reply = self.open()
        retry.sendall(frame)
        self.service.poll()
        self.assertTrue(self.service.native_pending)
        # A correct first row is not a complete receipt for the native frame.
        group_operation.poll.return_value = ((4, 3600),)
        with self.assertLogs('authority.company_combat_service', level='ERROR'):
            self.service.settle_pending()
        self.assertTrue(self.service.poisoned)
        for _ in range(2):
            self.service.poll()
        receipts = self.receive(retry_reply)
        self.assertEqual([(r['status'], r['shield'], r['hull']) for r in receipts],
                         [('unknown', None, None), ('unknown', None, None)])
        retry.sendall(frame)
        self.service.poll()
        self.assertEqual(self.receive(retry_reply), receipts)
        single.assert_not_called()
        group.assert_called_once()

        query = json.loads(self.health_request(victim, 3, 2))
        query['after_revision'] = initial['revision']
        target_peer.sendall(encode_frame(query))
        self.service.poll()
        self.assertEqual(json.loads(target_reply.readline())['health'], after)
        self.assertEqual(read.call_count, 2)

    def test_client_reconnects_only_with_an_unchanged_pending_batch(self):
        client = CompanyCombatClient(self.service.port, self.first)
        self.addCleanup(client.close)
        batch = [hit(1)]
        with self.assertRaises(TimeoutError):
            client.exchange(batch, timeout=0.02)
        with self.assertRaisesRegex(ValueError, 'unchanged'):
            client.exchange([hit(1, amount=25)])
        with ThreadPoolExecutor(max_workers=1) as worker:
            exchange = worker.submit(client.exchange, batch)
            deadline = time.monotonic() + 2
            while not exchange.done() and time.monotonic() < deadline:
                self.service.poll()
                try:
                    exchange.result(timeout=0.01)
                except FutureTimeout:
                    pass
            self.assertEqual(exchange.result(timeout=0)[0]['status'], 'confirmed')
        self.assertEqual(self.calls, [(1073, 1074, 26)])


if __name__ == '__main__':
    unittest.main()
