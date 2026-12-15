"""No X4. Exercise finite reconnect work and fail-closed movement errors."""
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from authority import company_motion_reconnect as subject
from authority.company_motion_frames import MAX_COUNTER, encode_frame
from authority.company_motion_observer import CompanyMotionObserver
from authority.company_motion_service import CompanyMotionService
from authority.company_motion_source import CompanyMotionSource
from authority.company_motion_timing import MotionTransportTrace


class MotionReconnectTests(unittest.TestCase):
    def test_legacy_provider_retry_drops_only_knowledge_before_other_cockpit_features(self):
        observer = Mock(company_knowledge_enabled=True, resume_routes=Mock(return_value=()))
        source = SimpleNamespace(poll=lambda validate: None, cockpit_radar_playback=True,
                                 observe=Mock(return_value=observer))
        client = subject.ReconnectingCompanyMotionClient.observing(1, {}, source, Mock(), route_reset_trial=True)
        self.addCleanup(client.close)
        first, second = Mock(), Mock()
        first.disconnected_before_bind = True
        first.poll.side_effect = ConnectionResetError
        first.stats.return_value = second.stats.return_value = dict.fromkeys(subject._COUNTERS, 0)
        rows = (('sector_a', '-', '-'),)

        def connect(*args, **options):
            if 'on_company_knowledge' in options:
                options['on_company_knowledge'](rows)
                return first
            return second

        with patch.object(subject, 'CompanyMotionClient', side_effect=connect) as factory:
            client.poll()
            observer.set_company_knowledge.assert_called_once_with(rows)
            with patch.object(subject.time, 'monotonic', return_value=client._retry_at + .001):
                client.poll()
            self.assertEqual(factory.call_count, 2)
            self.assertNotIn('on_company_knowledge', factory.call_args.kwargs)
            self.assertIn('on_pilot_roster', factory.call_args.kwargs)
            self.assertIn('on_route_reset', factory.call_args.kwargs)

    def make(self):
        source = SimpleNamespace(poll=Mock(return_value=None), registry=('b' * 32, 7),
                                 local_generation='a' * 32)
        credential = {'ticket': 'f' * 64}
        return subject.ReconnectingCompanyMotionClient(1, credential, source, Mock()), source

    def test_default_outbound_source_opens_the_first_bind_without_observer(self):
        source = CompanyMotionSource()
        self.addCleanup(source.close)
        epoch = 'a' * 32
        config = source.configure(epoch, 7)
        self.assertNotIn('cockpit_max_pilots', config)
        self.assertIsNone(source.poll(lambda _peer: True))
        credential = {'ticket': 'b' * 64, 'generation': 'c' * 32, 'epoch': epoch,
                      'index': 7, 'session_epoch': 'd' * 32}
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            listener.settimeout(2)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
                sender.connect(source.socket.getsockname())
                sender.send(source._prefix() + f'SAMPLE3|{epoch}|7|1|sector_a|29|30|1|2|3|-|-|-|'.encode())
                validate_peer = Mock(side_effect=lambda peer: peer == sender.getsockname())
                reconnect = subject.ReconnectingCompanyMotionClient(
                    listener.getsockname()[1], credential, source, validate_peer)
                self.addCleanup(reconnect.close)
                reconnect.poll()
                validate_peer.assert_called_once_with(sender.getsockname())
            self.assertIsNone(reconnect.failure)
            connection, _ = listener.accept()
            expected = encode_frame({'kind': 'bind_motion', 'ticket': credential['ticket']})
            with connection:
                connection.settimeout(2)
                with connection.makefile('rb') as stream:
                    self.assertEqual(stream.read(len(expected)), expected)

    def test_constructor_refusal_retries_at_capped_intervals_without_spinning(self):
        client, _ = self.make()
        time = 0.0
        with patch.object(subject.time, 'monotonic', side_effect=lambda: time), \
                patch.object(subject, 'CompanyMotionClient', side_effect=ConnectionRefusedError) as connect:
            connect.assert_not_called()
            attempts = 0
            for time in (0, .25, .75, 1.75, 3.75, 7.75, 12.75, 17.75, 22.75, 27.75):
                client.poll()
                attempts += 1
                self.assertEqual(connect.call_count, attempts)
                for _ in range(10):
                    client.poll()
                self.assertEqual(connect.call_count, attempts)
            self.assertIsNone(client.failure)
            client.close()
            time += 60
            client.poll()
            self.assertEqual(connect.call_count, attempts)
            self.assertIsNone(client._credential)

    def test_invalid_protocol_disables_motion_without_affecting_caller(self):
        client, _ = self.make()
        link = Mock()
        counts = dict(samples_acknowledged=3, velocity_samples_acknowledged=2,
                      snapshots_received=1, visibility_ends=1)
        link.stats.return_value = counts
        link.poll.side_effect = ValueError('untrusted private detail')
        with patch.object(subject, 'CompanyMotionClient', return_value=link) as connect:
            client.poll()
            self.assertEqual(client.failure, 'motion_local_or_protocol_failure')
            client.poll()
            connect.assert_called_once()
            link.close.assert_called_once()
            self.assertEqual(client.stats(), counts)
            client.close()
            link.close.assert_called_once()

    def test_local_socket_error_does_not_schedule_a_transport_retry(self):
        client, source = self.make()
        source.poll.side_effect = OSError('owned source closed')
        with patch.object(subject, 'CompanyMotionClient') as connect:
            client.poll()
            client.poll()
            source.poll.assert_called_once()
            connect.assert_not_called()
        self.assertEqual(client.failure, 'motion_local_or_protocol_failure')
        self.assertIsNone(client._credential)

    def test_reports_the_confirmed_motion_window_and_invalidates_on_link_loss(self):
        source = SimpleNamespace(poll=Mock(return_value=None), registry=('b' * 32, 7), local_generation='a' * 32)
        on_clock = Mock()
        client = subject.ReconnectingCompanyMotionClient(1, {'ticket': 'f' * 64}, source, Mock(), on_clock=on_clock)
        link = Mock()
        link.stats.return_value = dict.fromkeys(subject._COUNTERS, 0)
        with patch.object(subject, 'CompanyMotionClient', return_value=link) as connect:
            client.poll()
            current = connect.call_args.kwargs['on_clock']
            current(1, True)
            current(2, False)
            current(3, True)
            link.poll.side_effect = ConnectionResetError
            client.poll()
        self.assertEqual(on_clock.call_args_list, [call(1, True), call(2, False), call(3, True), call(None, False)])

    def test_observer_retries_ordinary_movement_if_provider_rejects_snapshot_credit(self):
        service = CompanyMotionService()
        self.addCleanup(service.close)
        service.set_running(True)
        epoch = 'b' * 32
        grant = service.admit(1, 'a' * 32, 7, 'sector_a', 'c' * 32, epoch)
        source = SimpleNamespace(poll=lambda _: None, registry=(epoch, 7), local_generation='d' * 32)
        clocks = []
        trace = MotionTransportTrace()
        client = subject.ReconnectingCompanyMotionClient(
            service.port, grant, source, lambda _: True, snapshot_credit_trial=True,
            on_snapshot=Mock(), on_end=Mock(), on_clock=lambda *row: clocks.append(row), transport_trace=trace)
        self.addCleanup(client.close)
        with patch.object(subject.time, 'monotonic', return_value=100.0) as clock:
            for _ in range(5):
                client.poll()
                service.poll()
            self.assertNotIn((service.window, True), clocks)
            self.assertIsNone(client.failure)
            clock.return_value += .5
            for _ in range(5):
                client.poll()
                service.poll()
        self.assertIn((service.window, True), clocks)
        self.assertIsNone(client.failure)
        self.assertIs(client._client._transport_trace, trace)
        self.assertEqual(client.stats()['last_bound_snapshot_credit'], 1)
        client.close()
        self.assertEqual(client.stats()['last_bound_snapshot_credit'], 1)
        self.assertEqual(len(service.participant_traffic()['active']), 1)

    def test_provider_without_radar_query_can_still_supply_the_pilot_roster(self):
        scope = Mock()
        source = SimpleNamespace(poll=lambda validate: None, radar_contact_scope=scope)
        roster = Mock()
        contact = Mock()
        client = subject.ReconnectingCompanyMotionClient(
            1, {}, source, Mock(), on_snapshot=Mock(), on_end=Mock(), cockpit_playback_limit=3,
            resume_routes=lambda: (), on_transport_lost=Mock(), on_pilot_roster=roster, on_radar_contact=contact)
        self.assertFalse(client.request_radar_contact(7))
        first, second = Mock(), Mock()
        first.disconnected_before_bind = True
        first.poll.side_effect = ConnectionResetError
        first.stats.return_value = second.stats.return_value = dict.fromkeys(subject._COUNTERS, 0)
        with patch.object(subject, 'CompanyMotionClient', side_effect=[first, second]) as connect:
            client.poll()
            self.assertIs(connect.call_args.kwargs['radar_contact_scope'], scope)
            with patch.object(subject.time, 'monotonic', return_value=client._retry_at + .001):
                client.poll()
            self.assertNotIn('radar_contact_scope', connect.call_args.kwargs)
            connect.call_args.kwargs['on_pilot_roster']((7,))
            roster.assert_called_once_with((7,))
            self.assertFalse(client.request_radar_contact(7))
        contact.assert_not_called()
        client.close()


class AutomaticRadarContactTests(unittest.TestCase):
    def make(self, *, placement=True, on_contact=None, route_reset=False):
        epoch = 'b' * 32
        observer = CompanyMotionObserver((epoch, 1), Mock(), cockpit_playback_slots=3)
        source = SimpleNamespace(registry=(epoch, 1), poll=Mock(return_value=None),
                                 cockpit_radar_playback=True, private_radar_placement=placement,
                                 observe=Mock(return_value=observer),
                                 radar_contact_scope=Mock(return_value=None), forward_radar_contact=Mock())
        validate = Mock()
        client = subject.ReconnectingCompanyMotionClient.observing(1, {}, source, validate,
                                                                  on_radar_contact=on_contact,
                                                                  route_reset_trial=route_reset)
        self.addCleanup(client.close)
        return client, source, observer, validate

    def view(self, observer, slot, sector, index, *, serial=1):
        observer.receive(['VIEW', slot, str(serial), 'b' * 32, sector, str(index), '44', 'ABC-123'])

    def test_missing_queries_round_robin_with_live_scope_and_ignore_map_interest(self):
        client, source, observer, _ = self.make()
        link = Mock()
        link.stats.return_value = dict.fromkeys(subject._COUNTERS, 0)
        now = 0
        with patch.object(subject.time, 'monotonic', side_effect=lambda: now), \
                patch.object(subject, 'CompanyMotionClient', return_value=link) as connect:
            client.poll()
            negotiated = connect.call_args.kwargs
            link.request_radar_contact.assert_not_called()
            negotiated['on_pilot_roster']((2, 3, 4))
            source.radar_contact_scope.return_value = ('sector_a', 40000, now, 1)
            self.view(observer, 'map', 'sector_a', 2)
            self.view(observer, 'cockpit2', 'sector_a', 3)
            self.view(observer, 'cockpit3', 'sector_b', 4)
            for now in (.5, .6, .99, 1, 1.1, 1.49, 1.5):
                client.poll()
            self.assertEqual(link.request_radar_contact.call_args_list, [call(2), call(4), call(2)])
            # A stale cockpit binding no longer suppresses its rostered pilot.
            now = 3
            client.poll()
            self.assertEqual(link.request_radar_contact.call_args_list[-1], call(3))
            negotiated['on_pilot_roster'](())
            now = 3.5
            client.poll()
            self.assertEqual(link.request_radar_contact.call_count, 4)

    def test_placement_roster_revision_needs_current_membership_and_room_for_withdrawal(self):
        _, _, observer, _ = self.make()
        self.assertIsNone(observer.placement_roster_revision(2))
        observer.set_pilot_roster((2, 3))
        self.assertEqual(observer.placement_roster_revision(2), 1)
        observer.set_pilot_roster((3,))
        self.assertIsNone(observer.placement_roster_revision(2))
        self.assertEqual(observer.placement_roster_revision(3), 2)
        observer._roster_revision = MAX_COUNTER
        self.assertIsNone(observer.placement_roster_revision(3))

    def test_only_explicit_placement_receives_verified_callback_and_rechecks_visibility(self):
        report = Mock()
        client, source, observer, validate = self.make(on_contact=report)
        readonly, readonly_source, _, _ = self.make(placement=False, on_contact=report)
        contact = {'index': 2, 'sector_macro': 'sector_a'}
        with patch.object(subject, 'CompanyMotionClient') as connect:
            client.poll()
            automatic = connect.call_args.kwargs
            automatic['on_pilot_roster']((2,))
            source.forward_radar_contact.assert_not_called()
            automatic['on_radar_contact'](contact)
            source.forward_radar_contact.assert_called_once_with(contact, validate)
            self.view(observer, 'cockpit', 'sector_a', 2)
            automatic['on_radar_contact'](contact)
            source.forward_radar_contact.assert_called_once()
            readonly.poll()
            connect.call_args.kwargs['on_radar_contact'](contact)
            readonly_source.forward_radar_contact.assert_not_called()
        self.assertEqual(report.call_args_list, [call(contact)] * 3)

    def test_visit_start_negotiated_only_for_placement_with_route_reset_and_dropped_first(self):
        client, *_ = self.make(route_reset=True)
        readonly, *_ = self.make(route_reset=True, placement=False, on_contact=Mock())
        legacy, *_ = self.make()
        links = [Mock() for _ in range(4)]
        for link in links:
            link.stats.return_value = dict.fromkeys(subject._COUNTERS, 0)
        first = links[0]
        first.disconnected_before_bind = True
        first.poll.side_effect = ConnectionResetError
        with patch.object(subject, 'CompanyMotionClient', side_effect=links) as connect:
            client.poll()
            self.assertIs(connect.call_args.kwargs['radar_visit_start'], True)
            with patch.object(subject.time, 'monotonic', return_value=client._retry_at + .01):
                client.poll()
            self.assertIn('on_radar_contact', connect.call_args.kwargs)
            self.assertIn('on_route_reset', connect.call_args.kwargs)
            self.assertNotIn('radar_visit_start', connect.call_args.kwargs)
            for other in (readonly, legacy):
                other.poll()
                self.assertNotIn('radar_visit_start', connect.call_args.kwargs)

    def test_old_provider_keeps_roster_without_automatic_requests(self):
        client, source, observer, _ = self.make()
        first, second = Mock(), Mock()
        first.disconnected_before_bind = True
        first.poll.side_effect = ConnectionResetError
        first.stats.return_value = second.stats.return_value = dict.fromkeys(subject._COUNTERS, 0)
        with patch.object(subject, 'CompanyMotionClient', side_effect=[first, second]) as connect:
            client.poll()
            self.assertIn('on_radar_contact', connect.call_args.kwargs)
            first.request_radar_contact.assert_not_called()
            with patch.object(subject.time, 'monotonic', return_value=client._retry_at + .01):
                client.poll()
                options = connect.call_args.kwargs
                self.assertNotIn('on_radar_contact', options)
                options['on_pilot_roster']((2,))
                source.radar_contact_scope.return_value = ('sector_a', 40000, 10, 1)
                client.poll()
            self.assertEqual(observer.missing_radar_pilots('sector_a'), (2,))
            second.request_radar_contact.assert_not_called()
            source.forward_radar_contact.assert_not_called()


if __name__ == '__main__':
    unittest.main()
