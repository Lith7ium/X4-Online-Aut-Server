from contextlib import contextmanager, nullcontext
from itertools import product
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import authority_menu_same_process as staging
import authority_windows_menu_client as client
from authority_windows_fixture_client import _interrupted_pilot
from authority import windows_x4_process
from authority.experimental_remote_load_client import SessionFull


CONNECTION = dict(server_host='example.invalid', server_port=12345, server_fingerprint='a' * 64,
                  shared_key=b'k' * 32, file_token=None, file_slot=None)


class WindowsMenuInspectionTests(unittest.TestCase):
    """Run the actual Windows join and descriptor writer with a synthetic save scanner."""

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.extension = root / staging.EXTENSION_ID
        (self.extension / 'ui').mkdir(parents=True)
        self.now = 10.0
        self.checks = self.liveness = self.polls = self.inspections = self.reads = 0
        self.cancel = self.fail_inspection = False

        def guard():
            self.inspections += 1
            return not self.fail_inspection

        def read_menu_log():
            self.reads += 1
            return b''

        def check_active(generation):
            self.checks += 1
            if self.cancel:
                raise client.MenuCancelled()

        def is_running():
            self.liveness += 1
            return True

        def poll():
            self.polls += 1

        self.workspace = Mock(run_directory=root, save_dir=root/'45850/save', profile_id=45850,
                              guard=guard, read_log=lambda: b'', read_menu_log=read_menu_log)
        self.workspace.menu_descriptor_temp_directory.return_value = root
        self.menu = Mock(nonce='a' * 32, check_active=check_active)
        self.process = SimpleNamespace(is_running=is_running)
        offer = SimpleNamespace(world_epoch='c' * 32, checkpoint_id='checkpoint-' + 'e' * 32, size=1,
                                sha256='f' * 64, connection_handle=1, baseline_id=1, load_generation=1,
                                attempt_id='7' * 32)
        owner = Mock(poll=poll)
        owner.request_offer.return_value = SimpleNamespace(offer=offer, marker='b' * 32)
        self.control = Mock(peer=None, fault=False, lease='e' * 32)
        self.control.sock.getsockname.return_value = ('127.0.0.1', 12345)
        self.pinned = dict(epoch='d' * 32, issued_count=1, binding_bits='1', operational_bits='1', nonce='b' * 32)
        self.snapshot = dict(self.pinned, mapping_sha256='6' * 64)
        self.enterContext(patch.object(client, 'time', SimpleNamespace(monotonic=lambda: self.now)))
        self.enterContext(patch.object(client, 'menu_motion_available', return_value=False))
        self.enterContext(patch.object(client, 'client_connection', return_value=nullcontext(owner)))
        self.enterContext(patch.object(client, 'reserve_company_ship', return_value=1))
        self.enterContext(patch.object(client, 'WindowsMotionPeer'))
        self.enterContext(patch.object(client, 'LocalParticipantControl', return_value=self.control))
        self.session = self.enterContext(patch.object(client, 'ObservedClientSession'))
        self.enterContext(patch.object(staging, 'encode_bound_offer'))
        self.enterContext(patch.object(staging, 'BoundReceiptStream'))
        self.validate = self.enterContext(patch.object(staging, 'validate_full_snapshot', return_value=self.pinned))

    def join(self, scan):
        with patch.object(staging, 'verify_join_snapshot', side_effect=scan) as verify:
            result = client._join(self.workspace, self.process, self.menu, 1, CONNECTION, self.extension, 60, 2, None)
        verify.assert_called_once()
        return result

    def test_scanner_services_every_chunk_and_flight_rechecks_commands_immediately(self):
        def scan(checkpoint, *, pump):
            before = self.checks, self.liveness, self.inspections, self.reads
            for block in range(1, 19601):
                self.now = 10 + block / 19600
                pump()
            self.assertEqual(self.polls, 19600)
            self.assertEqual((self.checks - before[0], self.liveness - before[1]), (19600, 19600))
            self.assertEqual((self.inspections - before[2], self.reads - before[3]), (4, 4))
            return self.snapshot

        def admit():
            count = self.inspections
            for _ in range(3):
                self.assertTrue(self.session.call_args.kwargs['guard']())
            self.assertEqual(self.inspections - count, 3)
            return True

        def flight(timeout):
            guard = self.session.call_args.kwargs['guard']
            count = self.inspections
            for _ in range(100):
                guard()
            self.assertEqual(self.inspections, count)
            self.now += .25
            guard()
            self.control.fault = True  # forced wait hook before pause/resume dispatch
            guard()
            self.control.fault = False  # first check following its receipt
            guard()
            guard()
            self.assertEqual(self.inspections - count, 3)
            raise client.MenuCancelled()

        self.session.return_value.start.side_effect = admit
        self.session.return_value.poll.side_effect = flight
        self.assertIsNotNone(self.join(scan))
        self.menu.finish.assert_called_with(1, 'idle')

    def test_cancellation_between_scans_stops_before_another_network_poll(self):
        def scan(checkpoint, *, pump):
            pump()
            self.cancel = True
            pump()
            self.fail('verification continued after cancellation')

        self.assertIsNone(self.join(scan))
        self.assertEqual(self.polls, 1)
        self.menu.finish.assert_called_with(1, 'idle')
        self.validate.assert_not_called()

    def test_failed_mandatory_post_scan_guard_aborts_before_registry_use(self):
        def scan(checkpoint, *, pump):
            pump()
            self.fail_inspection = True
            return self.snapshot

        self.assertIsNone(self.join(scan))
        self.menu.finish.assert_called_with(1, 'refused')
        self.validate.assert_not_called()
        self.session.assert_not_called()
        self.assertFalse((self.extension / client.SESSION_DESCRIPTOR).exists())

    def test_failed_periodic_guard_stops_scan_before_polling_or_publication(self):
        def scan(checkpoint, *, pump):
            pump()
            self.now += .25
            self.fail_inspection = True
            pump()
            self.fail('verification continued after guard failure')

        self.assertIsNone(self.join(scan))
        self.assertEqual(self.polls, 1)
        self.menu.finish.assert_called_with(1, 'refused')
        self.validate.assert_not_called()
        self.session.assert_not_called()


class WindowsMenuClientTests(unittest.TestCase):
    def test_retains_owned_process_through_seat_control_and_return_to_menu(self):
        for movement_service, playback in ((False, False), (False, True), (True, False), (True, True)):
            with self.subTest(movement_service=movement_service, playback=playback):
                self._check_owned_join(movement_service, playback)

    def test_independent_ship_receipts_reach_only_the_available_observer(self):
        for movement_service in (False, True):
            with self.subTest(movement_service=movement_service):
                self._check_owned_join(movement_service, True, snapshot_credit_trial=True)

    def test_route_reset_requires_cockpit_observation(self):
        for enabled, radar in ((True, False), (1, True)):
            with self.subTest(enabled=enabled, radar=radar), self.assertRaisesRegex(ValueError, 'route reset'):
                client._join(None, None, None, 1, None, None, 3, 1, None,
                             cockpit_radar_playback=radar, route_reset_trial=enabled)
        self._check_owned_join(True, True, route_reset_trial=True)
        self._check_owned_join(False, True, route_reset_trial=True)

    def test_motion_timing_is_collected_only_for_the_requested_join(self):
        self._check_owned_join(True, True, trace_motion_transport=True)

    def test_native_motion_wake_can_join_or_replace_the_remote_reader(self):
        for remote_wake in (False, True):
            with self.subTest(remote_wake=remote_wake):
                self._check_owned_join(True, True, native_motion_wake=True, incoming_motion_wake=remote_wake)

    def test_combat_close_records_stats_and_failure_does_not_skip_other_cleanup(self):
        for close_fails in (False, True):
            with self.subTest(close_fails=close_fails):
                self._check_owned_join(True, True, combat_service=True, close_fails=close_fails)

    def test_trial_binds_both_health_channels_and_restores_after_attach_failure(self):
        for attach_fails in (False, True):
            with self.subTest(attach_fails=attach_fails):
                self._check_owned_join(True, True, combat_service=True, health_trial=True,
                                       attach_fails=attach_fails)

    def test_shield_preview_wakes_only_the_join_that_enabled_it(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                self._check_owned_join(True, True, combat_service=True, health_trial=True,
                                       shield_preview_trial=enabled)

    def test_radar_placement_is_withdrawn_on_return_or_failed_attach(self):
        for attach_fails in (False, True):
            with self.subTest(attach_fails=attach_fails):
                self._check_owned_join(True, True, radar_trial=True, attach_fails=attach_fails)

    def test_crossing_is_withdrawn_on_return_or_failed_attach(self):
        for attach_fails in (False, True):
            with self.subTest(attach_fails=attach_fails):
                self._check_owned_join(True, True, crossing_trial=True, attach_fails=attach_fails)

    def test_menu_travel_cleans_up_combined_overlays_on_return_or_attachment_failure(self):
        for combat in (False, True):
            for failed in (False, True):
                with self.subTest(combat=combat, attach_fails=failed):
                    self._check_owned_join(True, True, radar_trial=True, crossing_trial=True, travel=True,
                                           route_reset_trial=True, native_motion_wake=True, incoming_motion_wake=True,
                                           combat_service=combat, health_trial=combat, attach_fails=failed)

    def test_travel_speed_is_private_to_complete_crossing_joins(self):
        for crossing, travel in ((False, True), (True, 1)):
            with self.subTest(crossing=crossing, travel=travel), self.assertRaisesRegex(ValueError, '5000'):
                client._join(None, None, None, 1, None, None, 3, 1, None,
                             cockpit_radar_playback=True, cockpit_flight=True,
                             private_cockpit_crossing=crossing, trial_native_velocity_5000=travel)
        for attach_fails in (False, True):
            self._check_owned_join(True, True, crossing_trial=True, travel=True, attach_fails=attach_fails)

    def test_loss_of_local_participant_is_distinct_from_a_network_disconnect(self):
        for interruption in ('before_admission', 'lost_participant', 'lost_connection', 'local_timeout'):
            with self.subTest(interruption=interruption):
                self._check_owned_join(True, True, interruption=interruption)

    def _check_owned_join(self, movement_service, playback, *, combat_service=False, close_fails=False,
                          health_trial=False, attach_fails=False, trial_pve_target_index=None, radar_trial=False,
                          snapshot_credit_trial=False, trace_motion_transport=False, native_motion_wake=False,
                          incoming_motion_wake=None, crossing_trial=False, travel=False, route_reset_trial=False,
                          interruption=None, trial_pvp_target_component=False, shield_preview_trial=False):
        remote_wake = playback if incoming_motion_wake is None else incoming_motion_wake
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = [b'prior unrelated lines\n']
            events = []
            readers = []
            workspace = SimpleNamespace(
                run_directory=root, save_dir=root/'save', profile_id=45850, log_path=root/'x4authority.log',
                log_identity=(1, 2), read_log=lambda: log[0], read_menu_log=lambda: log[0], guard=lambda: True,
                menu_descriptor_temp_directory=Mock(return_value=root/'view-container'),
                clear_menu_cockpit_health=lambda receipt: events.append(('clear health', receipt)),
                clear_menu_radar_placement=lambda receipt: events.append(('clear radar', receipt)),
                clear_menu_cockpit_crossing=lambda receipt: events.append(('clear crossing', receipt)),
                register_menu_input=lambda path: events.append(('pin', path.name)),
                remove_menu_input=lambda path: events.append(('remove', path.name)))
            workspace.save_dir.mkdir()
            process = SimpleNamespace(pid=731, is_running=lambda: True)
            menu = SimpleNamespace(nonce='a' * 32, select_ship=lambda generation, ships, poll: 19,
                                   check_active=lambda generation: None,
                                   progress=lambda generation, state: events.append(state),
                                   finish=lambda generation, state: events.append(state))
            owner = Mock()
            owner.request_offer.return_value = SimpleNamespace(offer=SimpleNamespace(world_epoch='c' * 32))
            owner.ship_motion_credential = dict(epoch='c' * 32, index=19, generation='e' * 32)
            overlay, radar_overlay, crossing_overlay = object(), object(), object()

            @contextmanager
            def connect(**settings):
                self.assertIs(settings['motion_enabled'], movement_service)
                self.assertIs(settings['combat_enabled'], combat_service)
                events.append('connect')
                try:
                    yield owner
                finally:
                    events.append('disconnect')

            class Session:
                company_seat_at_admission = company_seat_status = 'aboard'
                def __init__(self, _owner, _bound, _controller, **options):
                    self.controller = _controller
                    self.assert_guard = options['guard']
                    self.read_log = options['read_log']
                def start(self):
                    events.append('admitted')
                    if interruption == 'before_admission':
                        self.controller.peer = ('127.0.0.1', 40001)
                    return self.assert_guard()
                def poll(self, _timeout, *, wake_reader=None):
                    readers.append(wake_reader)
                    if self.company_seat_status == 'aboard':
                        self.company_seat_status = 'controlled'
                        events.append('controlled')
                    elif interruption == 'lost_participant':
                        self.controller.peer = ('127.0.0.1', 40001)
                        self.assert_guard()
                        raise AssertionError('continued without the local participant')
                    elif interruption == 'lost_connection':
                        raise ConnectionResetError()
                    elif interruption == 'local_timeout':
                        raise client.LocalParticipantTimeout('pause', sent=True)
                    else:
                        log[0] += (f'[X4LAN] AUTH_MENU_SESSION MENU_READY {menu.nonce}\n').encode()
                def continue_until_exit(self):
                    events.append(self.company_seat_status)
                def close(self):
                    events.append('closed session')

            def stage_result(*_args, **options):
                options['before_publish']()
                self.assertIs(options['private_cockpit_crossing'], crossing_trial)
                self.assertIs(options['trial_native_velocity_5000'], travel)
                if health_trial or radar_trial or crossing_trial:
                    self.assertIs(options['windows_menu_workspace'], workspace)
                    settings = options['motion_source'].configure('c' * 32, 19, operational_bits='1' * 19)
                    self.assertIs(settings.get('sector_visit_trial', False), route_reset_trial)
                    self.assertEqual(settings.get('cockpit_health', False), health_trial)
                    self.assertIs(settings.get('shield_preview_trial', False), shield_preview_trial)
                    self.assertEqual(settings.get('private_radar_placement', False), radar_trial)
                    workspace.register_menu_input(root/client.SESSION_DESCRIPTOR)
                else:
                    self.assertNotIn('windows_menu_workspace', options)
                return SimpleNamespace(registry_status=('ready', 'c' * 32), registry_nonce='b' * 32,
                                       cockpit_health_overlay=overlay if health_trial else None,
                                       radar_placement_overlay=radar_overlay if radar_trial else None,
                                       cockpit_crossing_overlay=crossing_overlay if crossing_trial else None)

            def close_combat():
                events.append('closed combat')
                if close_fails:
                    raise RuntimeError('failed closing test combat')
                return {'confirmed': 2}

            with (patch.object(client, 'client_connection', connect),
                  patch.object(client, 'menu_motion_available', return_value=movement_service),
                  patch.object(client, 'menu_combat_available', return_value=combat_service) as combat_probe,
                  patch.object(client, 'capture_company_combat_log_offset', return_value=11),
                  patch.object(client, 'attach_menu_combat') as combat,
                  patch.object(client, 'attach_menu_motion') as attach,
                  patch.object(client, 'reserve_company_ship', return_value=19),
                  patch.object(client, 'stage_session', side_effect=stage_result) as stage,
                  patch.object(client, 'WindowsMotionPeer') as peer_validator,
                  patch.object(client, 'ObservedClientSession', Session)):
                peer_validator.return_value.return_value = False
                combat.return_value.close.side_effect = close_combat
                attach.return_value.close.side_effect = lambda: events.append('closed motion')
                attach.return_value.stats.return_value = {'samples_acknowledged': 7}
                attach.return_value.failure = None
                local_reader = object() if health_trial else None
                attach.return_value.native_health_wake_reader = local_reader
                attach.return_value.preview_wake_reader = None
                native_reader = object() if native_motion_wake else None
                attach.return_value.native_motion_wake_reader = native_reader
                if attach_fails:
                    attach.side_effect = ValueError('test motion attach failed')
                elif health_trial:
                    def bind_preview_reader(*_args, health_bridge, **_options):
                        self.assertIs(health_bridge.shield_preview_trial, shield_preview_trial)
                        self.assertIs(health_bridge.shield_burst_preview_trial, shield_preview_trial)
                        reader = health_bridge.preview_wake_reader
                        self.assertIs(reader is not None, shield_preview_trial)
                        if reader is not None:
                            self.assertGreaterEqual(reader.fileno(), 0)
                        attach.return_value.preview_wake_reader = reader
                        return attach.return_value

                    attach.side_effect = bind_preview_reader
                failure_stats = {}
                result = client._join(workspace, process, menu, 2, CONNECTION, root, 3, 1, None,
                                      failure_stats=failure_stats,
                                      cockpit_radar_playback=playback, trial_motion_wake=remote_wake,
                                      combat_requested=playback, private_map_marker=playback,
                                      cockpit_health=health_trial, trial_pve_target_index=trial_pve_target_index,
                                      shield_preview_trial=shield_preview_trial,
                                      trial_pvp_target_component=trial_pvp_target_component,
                                      private_radar_placement=radar_trial, snapshot_credit_trial=snapshot_credit_trial,
                                      cockpit_flight=crossing_trial, private_cockpit_crossing=crossing_trial,
                                      trial_native_velocity_5000=travel, route_reset_trial=route_reset_trial,
                                      coalesced_return_trial=route_reset_trial,
                                      trace_motion_transport=trace_motion_transport,
                                      trial_native_motion_wake=native_motion_wake)
            if route_reset_trial and not movement_service:
                self.assertIsNone(result)
                self.assertIn('refused', events)
                stage.assert_not_called()
                attach.assert_not_called()
                return
            if health_trial:
                self.assertIs(combat.call_args.kwargs['health_bridge'], attach.call_args.kwargs['health_bridge'])
            cleanup = [('remove', 'session_descriptor.lua')]
            if health_trial:
                cleanup.append(('clear health', overlay))
            if radar_trial:
                cleanup.append(('clear radar', radar_overlay))
            if crossing_trial:
                cleanup.append(('clear crossing', crossing_overlay))
            cleanup.append(('remove', 'save_009.xml.gz'))
            if interruption is not None:
                status = {'before_admission': 'refused', 'lost_participant': 'session_ended',
                          'lost_connection': 'disconnected', 'local_timeout': 'disconnected'}[interruption]
                if interruption == 'before_admission':
                    self.assertIsNone(result)
                    self.assertNotIn('joined', events)
                    attach.assert_not_called()
                else:
                    attach.return_value.close.assert_called_once_with()
                    self.assertEqual(attach.return_value.poll.call_count, 1)
                    if interruption == 'lost_participant':
                        self.assertEqual(result['last_menu_disconnect'], dict(
                            generation=2, phase='active', reason='local_participant_unverified'))
                    elif interruption == 'local_timeout':
                        self.assertEqual(result['last_menu_disconnect']['local_control'], {
                            'command': 'pause', 'phase': 'awaiting_receipt', 'game_heartbeats_after_send': 0})
                    else:
                        self.assertNotIn('last_menu_disconnect', result)
                expected_exit = ['closed session', 'disconnect', status, *cleanup]
                self.assertEqual(events[-len(expected_exit):], expected_exit)
                return
            self.assertEqual(events[-len(cleanup):], cleanup)
            if attach_fails:
                self.assertIsNone(result)
                self.assertIn('refused', events)
                if combat_service:
                    self.assertIn('closed combat', events)
                self.assertIn('closed session', events)
                return
            if health_trial:
                self.assertEqual(result['company_cockpit_health']['confirmed'], 0)
            self.assertEqual(result['reserved_company_ship_index'], 19)
            if trace_motion_transport:
                self.assertEqual(result['motion_transport_trace'], attach.call_args.kwargs['transport_trace'].report())
            else:
                self.assertNotIn('motion_transport_trace', result)
            self.assertEqual(result['company_seat_at_admission'], 'aboard')
            self.assertEqual(result['company_seat_status'], 'controlled')
            if movement_service:
                self.assertEqual(result['company_motion'], {'samples_acknowledged': 7})
                self.assertIs(attach.call_args.kwargs['snapshot_credit_trial'], snapshot_credit_trial)
                self.assertIs(attach.call_args.kwargs['route_reset_trial'], route_reset_trial)
                self.assertIs(attach.call_args.kwargs['coalesced_return_trial'], route_reset_trial)
            else:
                self.assertNotIn('company_motion', result)
                attach.assert_not_called()
            self.assertEqual(combat_probe.await_count, int(movement_service and playback))
            self.assertIs(stage.call_args.kwargs['combat_enabled'], combat_service)
            self.assertEqual(stage.call_args.kwargs['trial_pve_target_index'], trial_pve_target_index)
            self.assertIs(stage.call_args.kwargs['trial_pvp_target_component'], trial_pvp_target_component)
            workspace.menu_descriptor_temp_directory.assert_called_once_with(root/client.SESSION_DESCRIPTOR)
            self.assertEqual(stage.call_args.kwargs['descriptor_temp_dir'], root/'view-container')
            if combat_service:
                self.assertEqual(combat.call_args.kwargs['npc_shield_target'], trial_pve_target_index)
                combat.return_value.close.assert_called_once_with()
            else:
                combat.assert_not_called()
            if combat_service and not close_fails:
                self.assertEqual(result['company_combat'], {'confirmed': 2})
            else:
                self.assertNotIn('company_combat', result)
            self.assertEqual(process.pid, 731)
            expected_readers = []
            if local_reader is not None:
                expected_readers.append(local_reader)
            if shield_preview_trial:
                preview_reader = attach.return_value.preview_wake_reader
                expected_readers.append(preview_reader)
                self.assertEqual(preview_reader.fileno(), -1)
            if movement_service and remote_wake:
                expected_readers.append(attach.return_value.wake_reader)
            if native_reader is not None:
                expected_readers.append(native_reader)
            expected_reader = None
            if expected_readers:
                expected_reader = expected_readers[0] if len(expected_readers) == 1 else tuple(expected_readers)
            self.assertEqual(readers, [expected_reader, expected_reader])
            if movement_service:
                owner.request_ship_motion.assert_called_once_with()
                self.assertEqual(failure_stats['company_motion'], {'samples_acknowledged': 7})
                self.assertIs(stage.call_args.kwargs['motion_source'], attach.call_args.args[1])
                self.assertEqual(result['company_motion_startup'], [])
                self.assertIs(attach.call_args.args[1].cockpit_radar_playback, playback)
                self.assertIs(attach.call_args.args[1].private_map_marker, playback)
                self.assertEqual(attach.call_args.kwargs['ship_index'], 19)
                self.assertEqual(attach.call_args.kwargs['world_epoch'], 'c' * 32)
                self.assertEqual(attach.return_value.poll.call_count, 2)
                attach.return_value.close.assert_called_once_with()
            else:
                owner.request_ship_motion.assert_not_called()
                self.assertIsNone(stage.call_args.kwargs['motion_source'])
                self.assertNotIn('company_motion_startup', result)
                attach.assert_not_called()
            self.assertEqual(stage.call_args.kwargs['profile_id'], 45850)
            self.assertEqual(stage.call_args.kwargs['log_path'], workspace.log_path)
            self.assertEqual(events, [
                'connect', 'waiting_for_world', 'receiving_save', 'checking_loading_save',
                ('pin', 'save_009.xml.gz'), ('pin', 'session_descriptor.lua'),
                'admitted', 'aboard', 'joined', 'controlled', 'idle',
                *(['closed combat'] if combat_service else []),
                *(['closed motion'] if movement_service else []),
                'closed session', 'disconnect', *(['disconnected'] if close_fails else []),
                *cleanup])

    def test_selected_npc_reaches_staged_session_with_owned_health_workspace(self):
        self._check_owned_join(True, True, combat_service=True, health_trial=True, trial_pve_target_index=943)

    def test_pvp_component_trial_reaches_private_session(self):
        self._check_owned_join(True, True, combat_service=True, health_trial=True, trial_pvp_target_component=True)

    def test_target_trials_refuse_before_seat_reservation_when_provider_lacks_required_service(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = Mock(run_directory=root, save_dir=root, read_menu_log=Mock(return_value=b''))
            cases = [dict(trial_pve_target_index=943), dict(trial_pvp_target_component=True)]
            for motion_available, trial in product((False, True), cases):
                with (self.subTest(motion_available=motion_available, trial=trial),
                      patch.object(client, 'menu_motion_available', return_value=motion_available),
                      patch.object(client, 'menu_combat_available', return_value=False) as combat_probe,
                      patch.object(client, 'client_connection') as connect):
                    menu = Mock(nonce='a' * 32)
                    result = client._join(workspace, Mock(), menu, 7, CONNECTION, root, 3, 1, None,
                                          cockpit_radar_playback=True, combat_requested=True,
                                          cockpit_health=True, **trial)
                    self.assertIsNone(result)
                    menu.finish.assert_called_once_with(7, 'refused')
                    self.assertEqual(combat_probe.await_count, int(motion_available))
                    connect.assert_not_called()
                    workspace.register_menu_input.assert_not_called()

    def test_last_admitted_result_is_persisted_after_workspace_cleanup(self):
        self._check_menu_cleanup(interrupted=False)

    def test_interrupted_rejoin_keeps_only_the_last_attempt_after_workspace_cleanup(self):
        self._check_menu_cleanup(interrupted=True)

    def _check_menu_cleanup(self, *, interrupted):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = SimpleNamespace(game=root/'game', view_container=root/'view', out=root/'run',
                network_dll=root/'net.dll', network_dll_sha256='0' * 64, timeout=3, keepalive_seconds=1,
                graphics_config=None, base_game_only=True, company_combat=True, company_map_marker=True,
                company_cockpit_playback=True, trial_motion_wake=False, company_cockpit_continuous_playback=True,
                company_cockpit_native_velocity=True, company_flight_trail=True, trial_pve_target_index=943,
                stock_steam_build='27093066', trial_independent_ship_receipts=True, trial_cockpit_crossing=True,
                trial_coalesced_return=True, company_purchases=True, company_trade_view=True,
                company_sales=True, company_fleet_orders=True, company_undock_test=True)
            last_good = {'reserved_company_ship_index': 19,
                         'company_motion': {'samples_acknowledged': 7},
                         'company_combat': {'confirmed': 2}}
            persist = Mock()
            def simulated_join(*args, failure_stats, **kwargs):
                generation = args[3]
                self.assertFalse(failure_stats)
                if generation < 3:
                    failure_stats.update(last_good)
                    return last_good if generation == 2 else {'reserved_company_ship_index': 11}
                if interrupted:
                    failure_stats['company_motion'] = {'samples_acknowledged': 1}
                    raise KeyboardInterrupt('private')
                return None

            with (patch.dict(client.os.environ, {'LOCALAPPDATA': str(root)}),
                  patch.object(client, 'WindowsFixtureWorkspace') as workspace_class,
                  patch.object(client, 'WindowsX4Process') as process_class,
                  patch.object(client, 'MultiplayerMenu') as menu_class,
                  patch.object(client, 'WindowsMotionPeer'),
                  patch.object(client, 'install_menu') as install,
                  patch.object(client, '_join', side_effect=simulated_join) as join):
                workspace = workspace_class.return_value
                menu = menu_class.return_value.__enter__.return_value
                menu.nonce = 'a' * 32
                workspace.read_log.return_value = f'[X4LAN] AUTH_MENU_SESSION MENU_READY {menu.nonce}'.encode()
                menu.connection.side_effect = [(1, CONNECTION), (2, CONNECTION), (3, CONNECTION), client.GameClosed()]
                closed = Mock()
                workspace.close.side_effect = lambda: closed()
                persist.side_effect = lambda *_: closed.assert_called_once_with()
                process_class.return_value.start.return_value = 731
                process_class.return_value.executable_sha256 = 'f' * 64
                if interrupted:
                    workspace.write_pilot_result.side_effect = lambda _: closed.assert_called_once_with()
                    with self.assertRaises(KeyboardInterrupt):
                        client.run_windows_menu(args, persist_result=persist, failure_context=_interrupted_pilot,
                                                trial_cockpit_health=True, trial_native_velocity_5000=True,
                                                route_reset_trial=True)
                    persist.assert_not_called()
                    workspace.write_pilot_result.assert_called_once_with({
                        'status': 'failed', 'success': False, 'error_type': 'KeyboardInterrupt',
                        'company_motion': {'samples_acknowledged': 1}})
                    return
                result = client.run_windows_menu(args, persist_result=persist, trial_cockpit_health=True,
                                                 failure_context=_interrupted_pilot,
                                                 trial_native_velocity_5000=True, route_reset_trial=True)
            self.assertEqual(workspace_class.call_args.kwargs['stock_steam_build'], '27093066')
            self.assertEqual(process_class.return_value.start.call_args.kwargs['stock_steam_build'], '27093066')
            self.assertEqual(join.call_count, 3)
            company = install.call_args.kwargs['company_options']
            self.assertEqual(company, client.MenuCompanyOptions(sales=True, fleet_orders=True, undock_test=True))
            self.assertTrue(all(call.kwargs['company_options'] is company for call in join.call_args_list))
            self.assertTrue(all(call.kwargs['trial_pve_target_index'] == 943 for call in join.call_args_list))
            self.assertTrue(all(call.kwargs['cockpit_flight'] for call in join.call_args_list))
            self.assertTrue(all(call.kwargs['private_cockpit_crossing'] for call in join.call_args_list))
            self.assertTrue(all(call.kwargs['trial_native_velocity_5000'] for call in join.call_args_list))
            self.assertTrue(all(call.kwargs['snapshot_credit_trial'] for call in join.call_args_list))
            self.assertTrue(all(call.kwargs['route_reset_trial'] for call in join.call_args_list))
            self.assertTrue(all(call.kwargs['coalesced_return_trial'] for call in join.call_args_list))
            self.assertTrue(all(call.kwargs['private_map_marker'] for call in join.call_args_list))
            self.assertEqual(result, {'success': True, 'mode': 'windows_main_menu', 'owned_x4_pid': 731,
                                      'admitted_sessions': 2, 'stock_steam_build': '27093066',
                                      'x4_exe_sha256': 'f' * 64, **last_good})
            persist.assert_called_once_with(workspace, result)

    def test_refused_admissions_return_to_menu_without_starting_or_stopping_x4(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = Mock(run_directory=root, save_dir=root, read_menu_log=Mock(return_value=b''),
                             guard=Mock(return_value=True))
            process = Mock(pid=732)
            menu = Mock(nonce='a' * 32)

            for error, status in ((SessionFull(), 'session_full'),
                                  (client.FileAuthorizationUnavailable(), 'world_access_failed')):
                with (self.subTest(status=status),
                      patch.object(client, 'client_connection', side_effect=error),
                      patch.object(client, 'menu_motion_available', return_value=False)):
                    self.assertFalse(client._join(workspace, process, menu, 7, CONNECTION, root, 3, 1, None))
                    menu.finish.assert_called_once_with(7, status)
                    menu.finish.reset_mock()
            process.start.assert_not_called()
            process.stop.assert_not_called()
            workspace.register_menu_input.assert_not_called()

    def test_pid_observer_keeps_thread_ownership_for_commands(self):
        with patch.object(windows_x4_process, '_windows_runtime', return_value=True):
            process = windows_x4_process.WindowsX4Process(enabled=True)
        process._phase = 'running'
        process.pid = 14
        process._job = Mock()
        process._job.owns_running_pid.return_value = True
        observe = process.pid_observer()
        results = []

        def observe_worker():
            results.append(observe(14))
            results.append(observe(15))
            try:
                process.is_running()
            except RuntimeError:
                results.append('owner-only')

        worker = threading.Thread(target=observe_worker)
        worker.start()
        worker.join(timeout=3)
        self.assertEqual(results, [True, False, 'owner-only'])
        process._phase = 'stopped'
        self.assertFalse(observe(14))
