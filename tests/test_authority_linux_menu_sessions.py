from contextlib import nullcontext
from itertools import product
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tools/dev')]
import authority_linux_menu_sessions as sessions
import authority_client_native as native
from authority import experimental_tcp_participant_client
from authority.load_observations import BoundReceiptStream
from authority.trusted_marker_load_session import MarkerBoundOffer
from test_authority_linux_player_client import INDEX, MARKER, NONCE, OFFER, STATUS, receipt_lines


class MenuControlTimeoutTests(unittest.TestCase):
    def test_silent_game_reproduces_poll_timeout_with_healthy_server_socket(self):
        # The TCP server stays connected. Only the local game stops processing frames.
        with socket.socket() as listener, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as game:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            game.bind(('127.0.0.1', 0))
            game.settimeout(1)
            controller = sessions.LocalParticipantControl(enabled=True, timeout=.05)
            self.addCleanup(controller.close)
            controller.epoch, controller.handle, controller.peer = 'a' * 32, 1, game.getsockname()
            with socket.create_connection(listener.getsockname(), timeout=1) as conn:
                server, _ = listener.accept()
                self.addCleanup(server.close)
                client = experimental_tcp_participant_client.ExperimentalTCPParticipantClient(
                    conn, controller, enabled=True, epoch=controller.epoch, handle=1, timeout=1)
                command = dict(version=1, kind='participant_command', epoch=controller.epoch,
                               connection_handle=1, request_id=1, operation='pause')
                server.sendall(json.dumps(command).encode() + b'\n')
                try:
                    client.poll(.5)
                except sessions.LocalParticipantTimeout as error:
                    report = sessions._menu_disconnect(error, 2)
                else:
                    self.fail('accepted a pause without a reply from X4')
                self.assertTrue(game.recv(769).endswith(b'|1|pause'))
                self.assertEqual(report['operation'], 'poll_participant')
                self.assertEqual(report['local_control'], {
                    'command': 'pause', 'phase': 'awaiting_receipt', 'game_heartbeats_after_send': 0})


class MenuLogPrefixTests(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.path = Path(private.name) / 'engine.log'
        self.path.write_bytes(b'old\n')
        self.log = sessions._MenuLog(self.path)
        self.assertEqual(self.log.read(), b'old\n')
        with self.path.open('ab') as stream:
            stream.write(b'new\n')

    def touch(self):
        st = self.path.stat()
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

    def append(self, value=b'append\n'):
        with self.path.open('ab') as stream:
            stream.write(value)

    def reads_with_changes(self, *changes):
        real_read = os.read
        mutations = iter(changes)

        def read(fd, limit):
            part = real_read(fd, limit)
            change = next(mutations, None)
            if change is not None:
                change()
            return part

        return patch.object(sessions.fixture_log.os, 'read', side_effect=read)

    def assert_log_refused(self, reason):
        try:
            self.log.read()
        except sessions._MenuLogReadError as error:
            diagnostic = sessions._menu_disconnect(error, 2)
        else:
            self.fail(f'expected menu log refusal {reason}')
        self.assertEqual(diagnostic['menu_log_reason'], reason)
        self.assertEqual(diagnostic['operation'], 'menu_log_read')
        self.assertEqual(diagnostic['error_type'], 'ValueError')
        self.assertEqual(self.log.snapshot, b'old\n')

    def test_timestamp_change_and_append_during_two_matching_reads(self):
        def append_with_metadata_change():
            self.touch()
            self.append()

        with self.reads_with_changes(self.touch, append_with_metadata_change) as reads:
            self.assertEqual(self.log.read(), b'old\nnew\n')
        self.assertEqual(reads.call_count, 2)
        self.assertEqual(self.log.read(), b'old\nnew\nappend\n')

    def test_immutable_evidence_still_rejects_timestamp_change(self):
        with self.reads_with_changes(self.touch) as reads:
            with self.assertRaisesRegex(ValueError, 'changed while reading'):
                sessions.evidence._read_regular(self.path, 1024, collect=True)
        self.assertEqual(reads.call_count, 2)

    def test_refuses_same_size_edit_between_reads(self):
        with self.reads_with_changes(lambda: self.path.write_bytes(b'old\nBAD\n')) as reads:
            self.assert_log_refused('log_prefix_mismatch')
        self.assertEqual(reads.call_count, 2)

    def test_second_read_catches_an_edit_beyond_the_first_megabyte(self):
        prefix = b'old\n' + b'x' * (1 << 20)
        self.path.write_bytes(prefix + b'A')
        def change_tail():
            with self.path.open('r+b') as stream:
                stream.seek(-1, os.SEEK_END)
                stream.write(b'B')
        with self.reads_with_changes(None, change_tail):
            self.assert_log_refused('log_prefix_mismatch')

    def test_refuses_prior_prefix_change_even_when_new_reads_match(self):
        self.path.write_bytes(b'BAD\nnew\n')
        self.assert_log_refused('log_prior_prefix_changed')

    def test_equal_verified_contents_reuse_snapshot_but_still_read_twice(self):
        cached = self.log.read()
        with self.reads_with_changes() as reads:
            self.assertIs(self.log.read(), cached)
        self.assertEqual(reads.call_count, 2)
        self.path.write_bytes(b'old\nBAD\n')
        with self.assertRaises(sessions._MenuLogReadError) as refused:
            self.log.read()
        self.assertEqual(refused.exception.reason, 'log_prior_prefix_changed')
        self.assertIs(self.log.snapshot, cached)

    def test_refuses_replacement_with_identical_bytes(self):
        def replace():
            replacement = self.path.with_name('replacement')
            replacement.write_bytes(self.path.read_bytes())
            replacement.replace(self.path)

        with self.reads_with_changes(replace):
            self.assert_log_refused('log_replaced')

    def test_refuses_sampled_shrink_even_if_fixed_prefix_remains_intact(self):
        with self.reads_with_changes(self.append, lambda: os.truncate(self.path, 8)):
            self.assert_log_refused('log_truncated')

    def test_refuses_short_read_once_and_keeps_previous_snapshot(self):
        with patch.object(sessions.fixture_log.os, 'read', return_value=b'') as read:
            self.assert_log_refused('log_short_read')
        read.assert_called_once()

    def test_refuses_growth_over_bound_and_a_symlink(self):
        with patch.object(sessions.evidence, 'MAX_LOG', 8), self.reads_with_changes(self.append):
            self.assert_log_refused('log_size_limit')
        destination = self.path.rename(self.path.with_name('actual'))
        self.path.symlink_to(destination)
        self.assert_log_refused('log_symlink')


class LinuxMenuSessionsTest(unittest.TestCase):
    def test_route_reset_needs_provider_motion_before_admission(self):
        with (patch.object(sessions, '_offer_motion', return_value=False),
              patch.object(sessions, 'client_connection') as connect):
            with self.assertRaisesRegex(ValueError, 'route reset'):
                sessions._attempt(SimpleNamespace(timeout=None, route_reset_trial=True),
                                  Mock(), 1, {}, None, None, None, Mock(), Mock(), Mock(),
                                  {}, Mock(), True, True)
            connect.assert_not_called()

    def test_target_trials_require_provider_combat_before_admission(self):
        async def combat_unavailable(_settings):
            return False

        with (patch.object(sessions, '_offer_motion', return_value=True),
              patch.object(sessions, 'menu_combat_available', combat_unavailable),
              patch.object(sessions, 'client_connection') as connect):
            with self.assertRaisesRegex(ValueError, 'provider Company motion and combat'):
                sessions._attempt(SimpleNamespace(timeout=None), Mock(), 1, {}, None, None, None,
                                  Mock(), Mock(), Mock(), {}, Mock(), True, True,
                                  combat_requested=True, trial_pve_target_index=943)
            with self.assertRaisesRegex(ValueError, 'PvP'):
                sessions._attempt(SimpleNamespace(timeout=None, trial_pvp_target_component=True), Mock(), 1, {},
                                  None, None, None, Mock(), Mock(), Mock(), {}, Mock(), True, True,
                                  combat_requested=True)
        connect.assert_not_called()

    def test_disappearing_game_is_a_normal_menu_exit_only_when_its_launcher_exits_zero(self):
        for error, exit_code, normal in (('owned_x4_disappeared', 0, True),
                                         ('owned_x4_disappeared', 139, False),
                                         ('owned_x4_disappeared', -11, False),
                                         ('owned_x4_changed', 0, False)):
            with self.subTest(error=error, exit_code=exit_code), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                process = Mock()
                process.poll.return_value = None
                process.wait.return_value = exit_code
                result = {}

                def run_menu():
                    sessions.serve_menu_sessions(SimpleNamespace(), Mock(nonce='a' * 32),
                        root / 'extension', root / 'profile', root, process,
                        Mock(side_effect=RuntimeError(error)), result, lambda: False, Mock())

                if normal:
                    run_menu()
                    self.assertEqual(result['session_end'], 'game_closed')
                    self.assertNotIn('last_menu_disconnect', result)
                else:
                    with self.assertRaisesRegex(RuntimeError, error):
                        run_menu()
                if error == 'owned_x4_changed':
                    process.wait.assert_not_called()
                    self.assertNotIn('launcher_returncode', result)
                else:
                    self.assertEqual(result['launcher_returncode'], exit_code)

    def test_launcher_exit_observed_during_discovery_preserves_guard_failure(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            process = Mock()
            process.poll.return_value = None
            result = {}

            def discover():
                process.returncode = 0
                raise RuntimeError('owned launcher changed')

            with self.assertRaisesRegex(RuntimeError, 'owned launcher changed'):
                sessions.serve_menu_sessions(SimpleNamespace(), Mock(nonce='a' * 32),
                    root / 'extension', root / 'profile', root, process, discover,
                    result, lambda: False, Mock())

            self.assertEqual(result['launcher_returncode'], 0)
            self.assertNotIn('session_end', result)
            process.wait.assert_not_called()

    def test_disappearing_game_with_live_launcher_preserves_guard_failure(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            process = Mock()
            process.poll.return_value = None
            process.wait.side_effect = subprocess.TimeoutExpired('launcher', .25)
            result = {}

            with self.assertRaisesRegex(RuntimeError, 'owned_x4_disappeared'):
                sessions.serve_menu_sessions(SimpleNamespace(), Mock(nonce='a' * 32),
                    root / 'extension', root / 'profile', root, process,
                    Mock(side_effect=RuntimeError('owned_x4_disappeared')), result, lambda: False, Mock())

            self.assertNotIn('launcher_returncode', result)

    def test_last_admitted_disconnect_survives_refused_join_and_normal_game_exit(self):
        class PrivatePeerError(ConnectionResetError):
            pass

        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / 'save').mkdir()
            (root / 'engine-output.log').write_bytes(b'[X4LAN] AUTH_MENU_SESSION MENU_READY ' + b'a' * 32)
            target = root / 'save' / f'{sessions.same_process.SLOT}.xml.gz'
            menu = Mock(nonce='a' * 32)
            process = Mock()
            process.poll.return_value = None
            generations = iter((1, 2, 3, 4, 5))
            clock = 0
            result = {}
            peer = Mock()
            peer.recv.side_effect = PrivatePeerError('private peer details')
            participant = Mock(_conn=peer, _deadline=None, _in=b'', _out=b'')

            def poll_participant(timeout):
                return experimental_tcp_participant_client.ExperimentalTCPParticipantClient.poll(participant, timeout)

            def connect(guard):
                nonlocal clock
                generation = next(generations)
                clock = 100.0 + generation
                if generation == 5:
                    process.poll.return_value = 0
                    guard()
                return generation, {}

            def attempt(_args, _menu, generation, _settings, _extension, _target, _out, _read, _guard,
                        controlled_peer, *_unused, **_options):
                self.assertFalse(target.exists())
                target.touch()
                if generation == 1:
                    result['admission_state'] = 'accepted'
                    raise RuntimeError('private first failure details')
                if generation == 2:
                    self.assertEqual(result['last_menu_disconnect'], {
                        'generation': 1, 'phase': 'active', 'error_type': 'RuntimeError',
                        'observed_monotonic_s': 101.0,
                    })
                    result['admission_state'] = 'accepted'
                    session = SimpleNamespace(poll=poll_participant)
                    sessions.poll_menu_flight(session, None, wake_on_motion=False)
                elif generation == 3:
                    self.assertEqual(result['last_menu_disconnect'], {
                        'generation': 2, 'phase': 'active', 'error_type': 'ConnectionError',
                        'operation': 'poll_participant', 'observed_monotonic_s': 102.0,
                    })
                    result['admission_state'] = 'accepted'
                    controlled_peer(('127.0.0.1', 12345), ('127.0.0.1', 23456))
                else:
                    raise ValueError('private rejected join details')

            menu.connection.side_effect = connect
            with (patch.object(sessions, '_attempt', side_effect=attempt),
                  patch.object(sessions.same_process, 'clear_session') as clear,
                  patch.object(sessions.time, 'monotonic', side_effect=lambda: clock),
                  patch.object(sessions, 'socket_owner', side_effect=RuntimeError('private socket details')),
                  patch.object(experimental_tcp_participant_client.select, 'select', return_value=([peer], [], []))):
                sessions.serve_menu_sessions(SimpleNamespace(), menu, root / 'extension', root, root, process,
                    lambda: {'pid': 1, 'start_ticks': 88}, result, lambda: False, Mock())

            self.assertEqual(result['last_menu_disconnect'], {
                'generation': 3, 'phase': 'active', 'error_type': 'RuntimeError',
                'operation': 'check_controlled_peer', 'observed_monotonic_s': 103.0,
            })
            self.assertTrue(result['success'])
            self.assertEqual(result['session_end'], 'game_closed')
            self.assertEqual([entry.args for entry in menu.finish.call_args_list],
                             [(1, 'disconnected'), (2, 'disconnected'), (3, 'disconnected'), (4, 'refused')])
            self.assertEqual(clear.call_count, 4)
            self.assertFalse(target.exists())

    def test_disconnect_classifies_the_innermost_observed_session_frame(self):
        observed = sessions.ObservedClientSession
        expired = SimpleNamespace(_state='active', _deadline=0)
        refused = SimpleNamespace(_state='active', _invariants=Mock(), _guard=lambda: False)
        invalid_log = SimpleNamespace(_state='active', _invariants=Mock(), _guard=lambda: True,
                                      _read_log=lambda: '/private/log path')
        invalid_log._feed_log = lambda snapshot: observed._feed_log(invalid_log, snapshot)
        wrong_thread = SimpleNamespace(_thread=None)
        for operation, error_type, fail in (
                ('check_session_invariants', 'TimeoutError',
                 lambda: observed._invariants(expired, 'active', pending_command=False)),
                ('check_session', 'RuntimeError', lambda: observed._check(refused)),
                ('feed_session_log', 'RuntimeError', lambda: observed._check(invalid_log)),
                ('enter_session_operation', 'RuntimeError',
                 lambda: observed._operation(wrong_thread, ('active',)).__enter__())):
            with self.subTest(operation=operation), patch.object(sessions.time, 'monotonic', return_value=42.5):
                try:
                    fail()
                except (TimeoutError, RuntimeError) as error:
                    self.assertEqual(sessions._menu_disconnect(error, 1), {
                        'generation': 1, 'phase': 'active', 'error_type': error_type,
                        'operation': operation, 'observed_monotonic_s': 42.5,
                    })
                else:
                    self.fail('expected a real observed session exception')

    def test_release_owned_display_after_stopping_live_game(self):
        events = []
        live, reaped = Mock(), Mock()
        live.poll.return_value = None
        reaped.poll.return_value = 0
        with patch.object(native.snapshot, 'stop_owned', side_effect=lambda *args: events.append('game')) as stop:
            native.stop_private_display([(live, 10), (reaped, 11)], lambda: events.append('display'))
        self.assertEqual(events, ['game', 'display'])
        stop.assert_called_once_with(live, 10)

    def test_native_controlled_seat_receipt_passes_ship_index_to_session_callback(self):
        bound = MarkerBoundOffer(OFFER, MARKER)
        owner = Mock(motion_port=None)
        owner.request_offer.return_value = bound
        watch = SimpleNamespace(registry_status=STATUS, registry_nonce=NONCE)
        result = {'server_resume_confirmations': 0}

        def observed(_owner, actual_bound, _controller, **options):
            def start():
                records = BoundReceiptStream(actual_bound, slot=options['slot'],
                    registry_status=options['registry_status'], registry_nonce=options['registry_nonce'],
                    require_full_inspection=options['require_full_inspection'], seat_index=options['seat_index'],
                    on_stage=options['on_stage'])
                self.assertTrue(records.feed(b'\n'.join(receipt_lines()) + b'\n'))
                self.assertEqual(records.seat_status, 'controlled')
                options['on_stage']('first_local_resume_confirmed')
                raise sessions._GameClosed()
            return Mock(start=start, close=_controller.close)

        with (patch.object(sessions, 'client_connection', return_value=nullcontext(owner)),
              patch.object(sessions, 'reserve_company_ship', return_value=INDEX),
              patch.object(sessions.same_process, 'stage_session', return_value=watch),
              patch.object(sessions, 'ObservedClientSession', side_effect=observed)):
            with self.assertRaises(sessions._GameClosed):
                sessions._attempt(SimpleNamespace(timeout=None, keepalive_interval=5), Mock(), 1, {},
                    Path('/private/extension'), Path('/private/save_009.xml.gz'), Path('/private'),
                    Mock(), Mock(), Mock(), result, Mock(), False)
        self.assertEqual(result['server_resume_confirmations'], 1)

    def test_health_is_bound_only_after_admission_and_retired_on_every_exit(self):
        for admitted, preview, route_reset, component_trial in product((False, True), repeat=4):
            with self.subTest(admitted=admitted, preview=preview, route_reset=route_reset, component=component_trial):
                owner = Mock()
                owner.request_offer.return_value = MarkerBoundOffer(OFFER, MARKER)
                source = Mock()
                bridge = source.bind_cockpit_health.return_value
                watch = SimpleNamespace(registry_status=STATUS, registry_nonce=NONCE,
                                        cockpit_health_overlay=object(), radar_placement_overlay=object())
                session = Mock()
                session.start.return_value = admitted
                motion = Mock(failure=None)
                result = {'admitted_sessions': 0}
                extension = Path('/private/extension')
                with (patch.object(sessions, '_offer_motion', return_value=True),
                      patch.object(sessions, 'menu_combat_available', return_value=True),
                      patch.object(sessions, 'client_connection', return_value=nullcontext(owner)),
                      patch.object(sessions, 'reserve_company_ship', return_value=INDEX),
                      patch.object(sessions, 'CompanyMotionSource', return_value=source) as make_source,
                      patch.object(sessions, 'LocalParticipantControl'),
                      patch.object(sessions.same_process, 'stage_session', return_value=watch) as stage,
                      patch.object(sessions.same_process, 'clear_session') as clear_descriptor,
                      patch.object(sessions.same_process, 'clear_radar_placement') as retire_radar,
                      patch.object(sessions.same_process, 'clear_cockpit_health') as retire,
                      patch.object(sessions, 'ObservedClientSession', return_value=session),
                      patch.object(sessions, 'attach_menu_combat') as arm,
                      patch.object(sessions, 'attach_menu_motion', return_value=motion) as observe,
                      patch.object(sessions, 'poll_menu_flight', side_effect=sessions._GameClosed) as poll):
                    with self.assertRaises(sessions._GameClosed if admitted else RuntimeError):
                        sessions._attempt(SimpleNamespace(timeout=None, keepalive_interval=5,
                            trial_independent_ship_receipts=True, trial_shield_preview=preview,
                            trial_pvp_target_component=component_trial,
                            trial_native_motion_wake=preview, route_reset_trial=route_reset,
                            trial_coalesced_return=route_reset), Mock(), 1, {},
                            extension, Path('/private/save_009.xml.gz'), Path('/private'), Mock(),
                            Mock(), Mock(), result, Mock(), True, True, trial_motion_wake=not preview,
                            combat_requested=True, log=Mock(), private_radar_placement=True)
                preview_options = {'shield_preview_trial': True} if preview else {}
                self.assertIs(stage.call_args.kwargs['trial_pvp_target_component'], component_trial)
                self.assertIs(make_source.call_args.kwargs['sector_visit_trial'], route_reset)
                self.assertEqual(result['company_motion_startup'], [])
                make_source.call_args.kwargs['on_stage']('first_local_motion_datagram_matched')
                self.assertEqual(result['company_motion_startup'], ['first_local_motion_datagram_matched'])
                source.enable_cockpit_health.assert_called_once_with(**preview_options)
                retire.assert_called_once_with(extension, watch.cockpit_health_overlay)
                retire_radar.assert_called_once_with(extension, watch.radar_placement_overlay)
                self.assertGreaterEqual(clear_descriptor.call_count, 1)
                if admitted:
                    source.bind_cockpit_health.assert_called_once_with(
                            owner.ship_motion_credential, **({'wake_on_shield_preview': True} if preview else {}))
                    self.assertIs(arm.call_args.kwargs['health_bridge'], bridge)
                    self.assertIs(observe.call_args.kwargs['health_bridge'], bridge)
                    options = {'wake_on_native_motion': True} if preview else {}
                    poll.assert_called_once_with(session, motion, wake_on_motion=not preview, **options)
                    self.assertIs(observe.call_args.kwargs['snapshot_credit_trial'], True)
                    self.assertIs(observe.call_args.kwargs['route_reset_trial'], route_reset)
                    self.assertIs(observe.call_args.kwargs['coalesced_return_trial'], route_reset)
                    self.assertEqual(result['company_cockpit_health'], bridge.stats.return_value)
                else:
                    source.bind_cockpit_health.assert_not_called()
                    observe.assert_not_called()
                    arm.assert_not_called()

    def test_crossing_lease_retired_after_descriptor_on_refused_load(self):
        owner = Mock()
        owner.request_offer.return_value = MarkerBoundOffer(OFFER, MARKER)
        lease = object()
        watch = SimpleNamespace(registry_status=STATUS, registry_nonce=NONCE, cockpit_crossing_overlay=lease)
        extension = Path('/private/extension')
        cleared = []
        with (patch.object(sessions, '_offer_motion', return_value=True),
              patch.object(sessions, 'client_connection', return_value=nullcontext(owner)),
              patch.object(sessions, 'reserve_company_ship', return_value=INDEX),
              patch.object(sessions, 'CompanyMotionSource'),
              patch.object(sessions, 'LocalParticipantControl'),
              patch.object(sessions.same_process, 'stage_session', return_value=watch) as stage,
              patch.object(sessions.same_process, 'clear_session',
                           side_effect=lambda path: cleared.append((path,))),
              patch.object(sessions.same_process, 'clear_cockpit_crossing',
                           side_effect=lambda path, receipt: cleared.append((path, receipt))),
              patch.object(sessions, 'ObservedClientSession') as observed):
            observed.return_value.start.return_value = False
            with self.assertRaisesRegex(RuntimeError, 'menu admission unconfirmed'):
                sessions._attempt(SimpleNamespace(timeout=None, keepalive_interval=5), Mock(), 1, {},
                    extension, Path('/private/save_009.xml.gz'), Path('/private'), Mock(), Mock(), Mock(),
                    {}, Mock(), True, True, cockpit_flight=True, private_cockpit_crossing=True)
            self.assertIs(stage.call_args.kwargs['private_cockpit_crossing'], True)
            self.assertEqual(cleared, [(extension,), (extension, lease)])

    def test_return_to_menu_releases_old_slot_and_reuses_owned_process(self):
        with tempfile.TemporaryDirectory() as work:
            profile = Path(work) / '45841'
            save = profile / 'save'
            save.mkdir(parents=True)
            path = profile / 'engine-output.log'
            ready = b'[X4LAN] AUTH_MENU_SESSION MENU_READY ' + b'a' * 32 + b'\n'
            path.write_bytes(ready)
            menu = Mock(nonce='a' * 32)
            menu.connection.side_effect = [(1, {}), (2, {}), (3, {}), (4, {}), (5, {})]
            process = Mock()
            process.poll.return_value = None
            identity = {'pid': 1, 'start_ticks': 88}
            result = {}
            stopped = False

            def attempt(args, menu, generation, settings, extension, target, out, read_log, guard,
                        controlled_peer, result, on_admitted, motion_requested, cockpit_radar_playback,
                        trial_motion_wake, **_):
                nonlocal stopped
                self.assertTrue(cockpit_radar_playback)
                self.assertTrue(trial_motion_wake)
                self.assertEqual(guard(), identity)
                self.assertFalse(target.exists())
                if generation == 1:
                    raise sessions.FileAuthorizationUnavailable()
                if generation == 2:
                    target.touch()
                    result['admitted_sessions'] += 1
                    with path.open('ab') as stream:
                        stream.write(b'[X4LAN] AUTH_DOWNLOAD_LOAD load_requested|attempt\n' + ready)
                elif generation == 3:
                    result.update(admission_state='accepted', controlled_company_ship_index=1077,
                                  reserved_company_ship_index=1077, checkpoint_id='previous', company_seat_status='controlled')
                    result['admitted_sessions'] += 1
                    with path.open('ab') as stream:
                        stream.write(b'[X4LAN] AUTH_DOWNLOAD_LOAD load_requested|attempt\n')
                    raise sessions.LocalParticipantUnavailable()
                elif generation == 4:
                    raise sessions.CompanyControlsUnconfirmed()
                else:
                    self.assertEqual(result['last_menu_disconnect']['generation'], 3)
                    self.assertEqual(result['last_menu_disconnect']['reason'], 'local_participant_unverified')
                    for key in ('controlled_company_ship_index', 'reserved_company_ship_index',
                                'checkpoint_id', 'company_seat_status'):
                        self.assertNotIn(key, result)
                    stopped = True
                guard()

            def return_to_title(_delay):
                self.assertFalse((save / 'save_009.xml.gz').exists())
                with path.open('ab') as stream:
                    stream.write(ready)

            with patch.object(sessions.time, 'sleep', side_effect=return_to_title) as wait_for_title, \
                    patch.object(sessions, '_attempt', side_effect=attempt) as join, \
                    patch.object(sessions.same_process, 'clear_session') as clear:
                sessions.serve_menu_sessions(SimpleNamespace(), menu, Path(work) / 'extension', profile,
                    Path(work), process, lambda: identity, result, lambda: stopped, Mock(),
                    motion_requested=True, cockpit_radar_playback=True, trial_motion_wake=True)
            self.assertEqual(join.call_count, 5)
            wait_for_title.assert_called_once()
            self.assertEqual(clear.call_count, 5)
            self.assertFalse((save / 'save_009.xml.gz').exists())
            self.assertEqual(result['admitted_sessions'], 2)
            self.assertEqual(result['session_end'], 'user_left')
            self.assertEqual([entry.args for entry in menu.finish.call_args_list],
                             [(1, 'world_access_failed'), (2, 'idle'), (3, 'session_ended'),
                              (4, 'company_unconfirmed')])
