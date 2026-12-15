"""Own successive menu joins while retaining the same isolated Linux X4."""
import asyncio
from contextlib import ExitStack
from pathlib import Path
import time

from authority.company_combat_source import (attach_menu_combat, capture_company_combat_log_offset,
                                             menu_combat_available)
from authority.company_motion_source import CompanyMotionSource
from authority.company_ship_selection import reserve_company_ship
from authority.experimental_client_session import FileAuthorizationUnavailable, client_connection
from authority.experimental_remote_load_client import SessionFull
from authority.local_participant_control import (
    LocalParticipantControl, LocalParticipantTimeout, LocalParticipantUnavailable,
)
from authority.menu_company import CompanyControlsUnconfirmed
from authority.menu_motion import (attach_menu_motion, menu_motion_available, menu_timing_options,
                                   poll_menu_flight, validate_route_reset_trial)
from authority.menu_session_log import MenuSessionLog
from authority.multiplayer_menu import MenuCancelled
from authority.observed_client_session import ObservedClientSession

import authority_marked_admission_evidence as evidence
import authority_menu_same_process as same_process
from authority_linux_player_namespace import record_launcher_returncode
import authority_saved_fixture_log as fixture_log
from authority_tcp_job_client_live import socket_owner


_MENU_FAILURE_OPERATIONS = {
    (__name__, 'owned_guard'): 'owned_game_guard',
    (__name__, 'guard_attempt'): 'menu_attempt_guard',
    (__name__, 'guard_participant'): 'guard_participant',
    (__name__, 'controlled_peer'): 'check_controlled_peer',
    (__name__, 'read'): 'menu_log_read',
    ('authority.menu_motion', 'attach_menu_motion'): 'attach_motion',
    ('authority.menu_motion', 'poll_menu_flight'): 'poll_menu_flight',
    ('authority.observed_client_session', 'continue_until_exit'): 'continue_session',
    ('authority.observed_client_session', 'poll'): 'poll_session',
    ('authority.observed_client_session', '_finish_poll_log'): 'finish_poll_log',
    ('authority.observed_client_session', 'close'): 'close_session',
    ('authority.observed_client_session', '_invariants'): 'check_session_invariants',
    ('authority.observed_client_session', '_check'): 'check_session',
    ('authority.observed_client_session', '_feed_log'): 'feed_session_log',
    ('authority.observed_client_session', '_operation'): 'enter_session_operation',
    ('authority.experimental_client_owner', 'poll'): 'poll_control_owner',
    ('authority.experimental_tcp_participant_client', 'poll'): 'poll_participant',
    ('authority.company_motion_reconnect', 'poll'): 'poll_motion',
}


def _menu_disconnect(error, generation):
    error_type = next(kind.__name__ for kind in (TimeoutError, ConnectionError, OSError, RuntimeError, ValueError)
                      if isinstance(error, kind))
    diagnostic = {'generation': generation, 'phase': 'active', 'error_type': error_type,
                  'observed_monotonic_s': time.monotonic()}
    if isinstance(error, _MenuLogReadError):
        diagnostic['menu_log_reason'] = error.reason
    if isinstance(error, LocalParticipantUnavailable):
        diagnostic['reason'] = 'local_participant_unverified'
    if isinstance(error, LocalParticipantTimeout):
        diagnostic['local_control'] = error.details
    trace = error.__traceback__
    # Keep only the innermost known operation, without traceback text or paths.
    while trace is not None:
        frame = trace.tb_frame
        operation = _MENU_FAILURE_OPERATIONS.get((frame.f_globals.get('__name__'), frame.f_code.co_name))
        if operation is not None:
            diagnostic['operation'] = operation
        trace = trace.tb_next
    return diagnostic


class _GameClosed(Exception):
    """The owned menu process ended normally or the pilot asked to leave."""


class _MenuLogReadError(ValueError):
    def __init__(self, reason):
        super().__init__('owned menu log could not be verified')
        self.reason = reason


class _MenuLog:
    def __init__(self, path):
        self.path = Path(path)
        self.identity = None
        self.snapshot = b''
        self._prefix = None

    def read(self):
        try:
            captured = fixture_log.capture_contents(self.path, self._prefix, evidence.MAX_LOG)
        except fixture_log.PrefixCaptureError as error:
            raise _MenuLogReadError(error.reason) from error
        except OSError as error:
            raise _MenuLogReadError('log_io_error') from error
        if captured is None:
            return self.snapshot
        self._prefix = captured
        self.identity, _, self.snapshot = captured
        return self.snapshot


def _offer_motion(settings, requested):
    if not requested:
        return False
    fields = ('server_host', 'server_port', 'server_fingerprint', 'shared_key')
    return asyncio.run(menu_motion_available(**{field: settings[field] for field in fields}))


def _attempt(args, menu, generation, settings, extension, target, out, read_log, guard,
             controlled_peer, result, on_admitted, motion_requested, cockpit_radar_playback=False,
             trial_motion_wake=False, *, combat_requested=False, log=None, private_map_marker=False,
             cockpit_flight=False, trial_native_velocity_5000=False, trial_pve_target_index=None,
             private_radar_placement=False, private_cockpit_crossing=False, company_options=None):
    deadline = time.monotonic() + (3600 if args.timeout is None else args.timeout)
    same_process.validate_private_cockpit_crossing(private_cockpit_crossing, radar=cockpit_radar_playback,
                                                  flight=cockpit_flight)
    use_motion = _offer_motion(settings, motion_requested)
    route_reset_trial = getattr(args, 'route_reset_trial', False)
    validate_route_reset_trial(route_reset_trial, cockpit_observer=use_motion and cockpit_radar_playback)
    native_wake = getattr(args, 'trial_native_motion_wake', False)
    if native_wake and not use_motion:
        raise ValueError('native movement wake requires provider Company motion')
    wake_options = {'wake_on_native_motion': True} if native_wake else {}
    trace_requested = getattr(args, 'trace_motion_transport', False)
    if trace_requested and not use_motion:
        raise ValueError('movement timing requires provider Company motion')
    if private_radar_placement and not use_motion:
        raise ValueError('radar placement requires provider Company motion')
    if private_cockpit_crossing and not use_motion:
        raise ValueError('private cockpit crossing requires provider Company motion')
    crossing = {'private_cockpit_crossing': True} if private_cockpit_crossing else {}
    use_combat = combat_requested and use_motion and asyncio.run(menu_combat_available(settings))
    shield_preview = getattr(args, 'trial_shield_preview', False)
    component_trial = getattr(args, 'trial_pvp_target_component', False)
    pvp_available = use_combat and cockpit_radar_playback and trial_pve_target_index is None
    if shield_preview and not pvp_available:
        raise ValueError('shield preview requires provider Company motion and PvP combat')
    if component_trial and not pvp_available:
        raise ValueError('target component trial requires provider Company motion and PvP combat')
    if trial_pve_target_index is not None and not use_combat:
        raise ValueError('PvE trial target requires provider Company motion and combat')
    with client_connection(**settings, deadline=deadline, keepalive_interval=args.keepalive_interval,
                           motion_enabled=use_motion, combat_enabled=use_combat) as owner, ExitStack() as inputs:
        guard()
        menu.progress(generation, 'waiting_for_world')
        bound = owner.request_offer()

        def choose(ships, select_poll):
            def keep_selecting():
                guard()
                select_poll()
            return menu.select_ship(generation, ships, keep_selecting)

        index = reserve_company_ship(owner, choose)
        guard()
        motion_source = None
        if owner.motion_port is not None:
            owner.request_ship_motion()
            result['company_motion_startup'] = []
            motion_source = CompanyMotionSource(on_stage=result['company_motion_startup'].append,
                                                cockpit_radar_playback=cockpit_radar_playback,
                                                sector_visit_trial=getattr(args, 'trial_coalesced_return', False),
                                                private_map_marker=private_map_marker,
                                                private_radar_placement=private_radar_placement,
                                                **same_process.menu_cockpit_flight_options(cockpit_flight))
            if use_combat:
                preview = {'shield_preview_trial': True} if shield_preview else {}
                motion_source.enable_cockpit_health(**preview)
        health_bridge = None
        controller = session = motion = combat = None
        try:
            actions = (company_options.negotiate(owner, settings['server_fingerprint'], inputs)
                       if company_options is not None else None)
            menu.progress(generation, 'receiving_save')
            staged = owner.download(out / f'menu-download-{generation}')
            guard()
            menu.progress(generation, 'checking_loading_save')
            owner.copy_to_new_slot(staged, target)
            controller = LocalParticipantControl(enabled=True, timeout=30)
            next_context_check = 0

            def pump():
                nonlocal next_context_check
                now = time.monotonic()
                if now >= next_context_check:
                    guard()
                    next_context_check = now + .25
                owner.poll()

            combat_identity = combat_offset = None

            def before_publish():
                nonlocal combat_identity, combat_offset
                guard()
                if use_combat:
                    combat_identity = log.identity
                    combat_offset = capture_company_combat_log_offset(log.path, combat_identity)

            watch = same_process.stage_session(extension, bound=bound, target=target, index=index,
                participant_port=controller.sock.getsockname()[1], participant_lease=controller.lease,
                menu_nonce=menu.nonce, pump=pump, read_log=read_log, motion_source=motion_source,
                before_publish=before_publish, combat_enabled=use_combat,
                trial_pvp_target_component=component_trial,
                trial_arrival_compensation=getattr(args, 'trial_arrival_compensation', False),
                trial_native_velocity_5000=trial_native_velocity_5000,
                trial_pve_target_index=trial_pve_target_index, company_actions=actions, **crossing)
            if private_cockpit_crossing:
                inputs.callback(same_process.clear_cockpit_crossing, extension, watch.cockpit_crossing_overlay)
            if private_radar_placement:
                inputs.callback(same_process.clear_radar_placement, extension, watch.radar_placement_overlay)
            if use_combat:
                inputs.callback(same_process.clear_cockpit_health, extension, watch.cockpit_health_overlay)
            if use_combat or private_radar_placement or private_cockpit_crossing:
                inputs.callback(same_process.clear_session, extension)

            def guard_participant():
                guard()
                if controller.peer is not None and not controlled_peer(controller.peer, controller.sock.getsockname()):
                    # X4 can release this socket before it logs MENU_READY.
                    # Fail the session immediately, even during title return.
                    raise LocalParticipantUnavailable()
                return True

            def on_stage(stage, _ship_index=None):
                if stage == 'first_local_resume_confirmed':
                    result['server_resume_confirmations'] += 1

            def validator_for(sock):
                return lambda peer: controlled_peer(peer, sock.getsockname())

            callbacks = actions.bind(owner, validator_for) if actions is not None else {}
            session = ObservedClientSession(owner, bound, controller, slot=same_process.SLOT,
                read_log=read_log, guard=guard_participant, deadline=deadline,
                registry_status=watch.registry_status, registry_nonce=watch.registry_nonce,
                require_full_inspection=True, seat_index=index, on_stage=on_stage, **callbacks)
            result['phase'] = 'load_receipts'
            if session.start() is not True:
                raise RuntimeError('menu admission unconfirmed')
            identity = guard()
            if use_combat:
                wake = {'wake_on_shield_preview': True} if shield_preview else {}
                health_bridge = motion_source.bind_cockpit_health(owner.ship_motion_credential, **wake)
                combat = attach_menu_combat(owner, log.path, log_identity=combat_identity,
                    log_start_offset=combat_offset, world_epoch=bound.offer.world_epoch,
                    registry_epoch=watch.registry_status[1], ship_index=index, health_bridge=health_bridge,
                    npc_shield_target=trial_pve_target_index)
            result.update(phase='active', admission_state='accepted', joined_x4_identity=identity,
                load_requested=True, loaded_marker_observed=True, pause_observed=True,
                checkpoint_id=bound.offer.checkpoint_id, checkpoint_sha256=bound.offer.sha256,
                checkpoint_bytes=bound.offer.size, reserved_company_ship_index=index,
                company_seat_at_admission=session.company_seat_at_admission)
            result['admitted_sessions'] += 1
            menu.finish(generation, 'joined')
            same_process.clear_session(extension)
            if args.timeout is None:
                session.continue_until_exit()
            on_admitted(index, session.company_seat_status)
            if motion_source is not None:
                motion = attach_menu_motion(owner, motion_source, world_epoch=bound.offer.world_epoch,
                    ship_index=index, health_bridge=health_bridge, validate_peer=validator_for(motion_source.socket),
                    snapshot_credit_trial=getattr(args, 'trial_independent_ship_receipts', False),
                    route_reset_trial=route_reset_trial,
                    coalesced_return_trial=getattr(args, 'trial_coalesced_return', False),
                    **menu_timing_options(trace_requested, inputs, result))
            while True:
                guard()
                poll_menu_flight(session, motion, wake_on_motion=trial_motion_wake, **wake_options)
                status = session.company_seat_status
                result['company_seat_status'] = status
                if status == 'controlled':
                    result['controlled_company_ship_index'] = index
                else:
                    result.pop('controlled_company_ship_index', None)
        finally:
            try:
                if combat is not None:
                    result['company_combat'] = combat.close()
            finally:
                try:
                    if motion is not None:
                        motion.close()
                        result['company_motion'] = motion.stats()
                        if motion.failure is not None:
                            result['company_motion']['failure'] = motion.failure
                    if health_bridge is not None:
                        result['company_cockpit_health'] = health_bridge.stats()
                finally:
                    try:
                        if motion_source is not None:
                            motion_source.close()
                    finally:
                        if session is not None:
                            session.close()
                            result['poll_log_rechecks'] = session.poll_log_rechecks
                        elif controller is not None:
                            controller.close()


def serve_menu_sessions(args, menu, extension, profile, out, process, check_owned_game,
                        result, stop_requested, on_admitted, *, motion_requested=False, cockpit_radar_playback=False,
                        trial_motion_wake=False, combat_requested=False, private_map_marker=False,
                        cockpit_flight=False, trial_native_velocity_5000=False, trial_pve_target_index=None,
                        private_radar_placement=False, private_cockpit_crossing=False, company_options=None):
    same_process.validate_private_cockpit_crossing(private_cockpit_crossing, radar=cockpit_radar_playback,
                                                  flight=cockpit_flight)
    crossing = {'private_cockpit_crossing': True} if private_cockpit_crossing else {}
    target = profile / 'save' / (same_process.SLOT + '.xml.gz')
    log = _MenuLog(profile / 'engine-output.log')
    ready = f'[X4LAN] AUTH_MENU_SESSION MENU_READY {menu.nonce}'.encode('ascii')
    result['admitted_sessions'] = 0

    def owned_guard():
        if stop_requested() or record_launcher_returncode(process, result) == 0:
            raise _GameClosed()
        try:
            return check_owned_game()
        except (OSError, RuntimeError) as error:
            if record_launcher_returncode(process, result, error=error) == 0:
                raise _GameClosed() from None
            raise

    def controlled_peer(peer, destination):
        identity = owned_guard()
        return identity is not None and socket_owner(peer, destination, identity)

    try:
        while ready not in log.read():
            owned_guard()
            time.sleep(.1)
        while True:
            result['phase'] = 'menu'
            generation, settings = menu.connection(owned_guard)
            attempt_log = MenuSessionLog(log.read, ready)

            def guard_attempt():
                menu.check_active(generation)
                identity = owned_guard()
                if attempt_log.returned_to_menu():
                    raise MenuCancelled()
                if identity is None:
                    raise RuntimeError('owned_x4_disappeared')
                return identity

            result['menu_x4_identity'] = guard_attempt()
            result['admission_state'] = 'not_attempted'
            # A refused or delayed rejoin must not inherit evidence from the previous seat.
            for field in ('company_motion', 'company_motion_startup', 'motion_transport_trace',
                          'company_combat', 'company_cockpit_health', 'poll_log_rechecks',
                          'controlled_company_ship_index', 'reserved_company_ship_index', 'company_seat_status',
                          'company_seat_at_admission', 'checkpoint_id', 'checkpoint_sha256', 'checkpoint_bytes',
                          'load_requested', 'loaded_marker_observed', 'pause_observed', 'joined_x4_identity'):
                result.pop(field, None)
            try:
                _attempt(args, menu, generation, settings, extension, target, out, attempt_log.read,
                         guard_attempt, controlled_peer, result, on_admitted, motion_requested, cockpit_radar_playback,
                         trial_motion_wake, combat_requested=combat_requested, log=log,
                         private_map_marker=private_map_marker, cockpit_flight=cockpit_flight,
                         private_radar_placement=private_radar_placement,
                         trial_native_velocity_5000=trial_native_velocity_5000,
                         trial_pve_target_index=trial_pve_target_index, company_options=company_options, **crossing)
            except FileAuthorizationUnavailable:
                menu.finish(generation, 'world_access_failed')
            except CompanyControlsUnconfirmed:
                menu.finish(generation, 'company_unconfirmed')
            except SessionFull:
                menu.finish(generation, 'session_full')
            except MenuCancelled:
                menu.finish(generation, 'idle')
            except (OSError, RuntimeError, ValueError) as error:
                if result['admission_state'] == 'accepted':
                    result['last_menu_disconnect'] = _menu_disconnect(error, generation)
                    # Losing the local socket alone proves neither a network
                    # failure nor an intentional departure or successful save.
                    status = 'session_ended' if isinstance(error, LocalParticipantUnavailable) else 'disconnected'
                    menu.finish(generation, status)
                else:
                    menu.finish(generation, 'refused')
            finally:
                same_process.clear_session(extension)
                target.unlink(missing_ok=True)
            if b'[X4LAN] AUTH_DOWNLOAD_LOAD load_requested|' in attempt_log.read():
                while not attempt_log.returned_to_menu():
                    owned_guard()
                    time.sleep(.1)
    except _GameClosed:
        result['success'] = True
        result['session_end'] = 'user_left' if stop_requested() else 'game_closed'
