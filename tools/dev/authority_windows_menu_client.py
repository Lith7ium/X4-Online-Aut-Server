"""Start one private Windows X4 and join from its Multiplayer start menu."""
import asyncio
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
import time

from authority.company_ship_selection import reserve_company_ship
from authority.company_combat_source import (attach_menu_combat, capture_company_combat_log_offset,
                                             menu_combat_available)
from authority.company_motion_source import CompanyMotionSource
from authority.menu_company import CompanyControlsUnconfirmed, MenuCompanyOptions
from authority.experimental_client_session import FileAuthorizationUnavailable, client_connection
from authority.experimental_remote_load_client import SessionFull
from authority.experimental_windows_fixture_overlay import _source
from authority.local_participant_control import (
    LocalParticipantControl, LocalParticipantTimeout, LocalParticipantUnavailable,
)
from authority.menu_motion import (attach_menu_motion, menu_motion_available, menu_timing_options,
                                   poll_menu_flight, validate_route_reset_trial)
from authority.menu_session_log import MenuSessionLog
from authority.multiplayer_menu import MenuCancelled, MultiplayerMenu
from authority.observed_client_session import ObservedClientSession
from authority.windows_fixture_workspace import WindowsFixtureWorkspace
from authority.windows_motion_peer import WindowsMotionPeer
from authority.windows_x4_process import WindowsX4Process

from authority_menu_same_process import (EXTENSION_ID, SESSION_DESCRIPTOR, menu_cockpit_flight_enabled,
                                         menu_cockpit_flight_options, prepare_overlay, stage_session,
                                         validate_private_cockpit_crossing)

ROOT = Path(__file__).resolve().parents[2]
_MENU_INSPECTION_INTERVAL = .25


class GameClosed(Exception):
    """The owned menu process exited normally."""


def install_menu(workspace, dll, dll_sha256, menu, *, cockpit_radar_playback=False, combat_enabled=False,
                 private_map_marker=False, cockpit_flight=False, cockpit_health=False, private_radar_placement=False,
                 private_cockpit_crossing=False, company_options=None):
    image = _source(dll, 8 << 20)
    if hashlib.sha256(image).hexdigest() != dll_sha256:
        raise ValueError('Windows network DLL fingerprint differs')
    extension = workspace.view / 'extensions' / EXTENSION_ID
    shutil.copytree(ROOT / 'src/authority/extensions' / EXTENSION_ID, extension)
    prepare_overlay(extension, motion_enabled=True, cockpit_radar_playback=cockpit_radar_playback,
                    combat_enabled=combat_enabled, private_map_marker=private_map_marker, cockpit_flight=cockpit_flight,
                    cockpit_health_enabled=cockpit_health, private_radar_placement=private_radar_placement,
                    private_cockpit_crossing=private_cockpit_crossing, company_options=company_options)
    native = extension / 'native'
    native.mkdir()
    with (native / 'x4lan_net_64.dll').open('xb') as stream:
        stream.write(image)
    save_path = json.dumps(str(workspace.save_dir), ensure_ascii=False)
    with (extension / 'ui/controller_config.lua').open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(f'return {{port={menu.port},nonce="{menu.nonce}",native_session=true,'
                     f'profile_id={workspace.profile_id},save_path={save_path}}}\n')
    files = {path.relative_to(extension).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in extension.rglob('*') if path.is_file()}
    workspace.register_overlay(files)
    return extension


def _collect_motion_result(result, motion):
    motion.close()
    result['company_motion'] = motion.stats()
    if motion.failure is not None:
        result['company_motion_failure'] = motion.failure


def _collect_combat_result(result, combat):
    result['company_combat'] = combat.close()


def _join(workspace, process, menu, generation, settings, extension, timeout, keepalive, on_stage,
          *, cockpit_radar_playback=False, trial_motion_wake=False, combat_requested=False, private_map_marker=False,
          cockpit_flight=False, cockpit_health=False, trial_pve_target_index=None, private_radar_placement=False,
          snapshot_credit_trial=False, route_reset_trial=False, shield_preview_trial=False, trace_motion_transport=False,
          trial_native_motion_wake=False, private_cockpit_crossing=False, trial_native_velocity_5000=False,
          company_options=None, coalesced_return_trial=False, trial_arrival_compensation=False,
          trial_pvp_target_component=False, failure_stats=None):
    validate_private_cockpit_crossing(private_cockpit_crossing, radar=cockpit_radar_playback, flight=cockpit_flight,
                                      travel=trial_native_velocity_5000)
    validate_route_reset_trial(route_reset_trial, cockpit_observer=cockpit_radar_playback)
    deadline = time.monotonic() + timeout
    descriptor = extension / SESSION_DESCRIPTOR
    target = workspace.save_dir / 'save_009.xml.gz'
    directory = workspace.run_directory / f'menu-download-{generation}'
    workspace.download_dir = directory
    ready = f'[X4LAN] AUTH_MENU_SESSION MENU_READY {menu.nonce}'.encode('ascii')
    attempt_log = MenuSessionLog(workspace.read_menu_log, ready)
    next_inspection = 0.0

    def active(*, flight_poll=False, verify_chunk=False):
        nonlocal next_inspection
        menu.check_active(generation)
        if not process.is_running():
            if process.exit_code() == 0:
                raise GameClosed()
            raise RuntimeError('owned X4 process exited')
        now = time.monotonic()
        if not (flight_poll or verify_chunk) or now >= next_inspection:
            if workspace.guard() is not True:
                raise RuntimeError('owned Windows menu workspace changed')
            next_inspection = now + _MENU_INSPECTION_INTERVAL
        elif verify_chunk:
            # The save scanner pumps on every chunk. No game log is consumed
            # here until the next sample or the mandatory post-scan check.
            return True
        if attempt_log.returned_to_menu():
            raise MenuCancelled()
        return True

    admitted = False
    result = {}
    source = None
    health_overlay = radar_placement_overlay = crossing_overlay = None
    try:
        # Infrastructure must confirm the existing motion service. Missing
        # service support leaves the ordinary seat-only admission unchanged.
        identity = {key: settings[key] for key in ('server_host', 'server_port', 'server_fingerprint', 'shared_key')}
        use_motion = asyncio.run(menu_motion_available(**identity))
        if route_reset_trial and not use_motion:
            raise ValueError('route reset requires provider Company motion')
        if trial_native_motion_wake and not use_motion:
            raise ValueError('native movement wake requires provider Company motion')
        wake_options = {'wake_on_native_motion': True} if trial_native_motion_wake else {}
        if trace_motion_transport and not use_motion:
            raise ValueError('movement timing requires provider Company motion')
        if private_radar_placement and not use_motion:
            raise ValueError('radar placement requires provider Company motion')
        if private_cockpit_crossing and not use_motion:
            raise ValueError('cockpit crossing requires provider Company motion')
        use_combat = combat_requested and use_motion and asyncio.run(menu_combat_available(settings))
        if trial_pvp_target_component and not (use_combat and cockpit_radar_playback and trial_pve_target_index is None):
            raise ValueError('target component trial requires provider Company motion and PvP combat')
        if trial_pve_target_index is not None and not use_combat:
            raise ValueError('PvE trial target requires provider Company motion and combat')
        use_health = cockpit_health and use_combat
        if shield_preview_trial and not (use_health and trial_pve_target_index is None):
            raise ValueError('shield preview requires provider Company motion and PvP combat')
        active()
        with client_connection(**settings, deadline=deadline, keepalive_interval=keepalive,
                               motion_enabled=use_motion, combat_enabled=use_combat) as owner, ExitStack() as resources:
            active()
            menu.progress(generation, 'waiting_for_world')
            bound = owner.request_offer()

            def choose(ships, poll):
                def keep_selecting():
                    active()
                    poll()
                return menu.select_ship(generation, ships, keep_selecting)

            index = reserve_company_ship(owner, choose)
            if use_motion:
                owner.request_ship_motion()
                result['company_motion_startup'] = []
                source = CompanyMotionSource(on_stage=result['company_motion_startup'].append,
                                             cockpit_radar_playback=cockpit_radar_playback,
                                             sector_visit_trial=coalesced_return_trial,
                                             private_map_marker=private_map_marker,
                                             private_radar_placement=private_radar_placement,
                                             **menu_cockpit_flight_options(cockpit_flight))
                resources.callback(source.close)
                if use_health:
                    preview = {'shield_preview_trial': True} if shield_preview_trial else {}
                    source.enable_cockpit_health(**preview)
            actions = (company_options.negotiate(owner, settings['server_fingerprint'], resources)
                       if company_options is not None else None)
            active()
            menu.progress(generation, 'receiving_save')
            download = owner.download(directory)
            active()
            menu.progress(generation, 'checking_loading_save')
            owner.copy_to_new_slot(download, target)
            workspace.register_menu_input(target)
            controller = LocalParticipantControl(enabled=True, timeout=30)
            resources.callback(controller.close)
            peer = WindowsMotionPeer(process, controller.sock)

            command_pending = False

            def guarded_participant():
                nonlocal command_pending
                # LocalParticipantControl sets fault before its forced wait hook
                # and clears it only on a matching receipt. Inspect both sides
                # of a pause/resume and keep every admission check synchronous.
                active(flight_poll=admitted and not (command_pending or controller.fault))
                command_pending = controller.fault
                if controller.peer is not None and peer(controller.peer) is not True:
                    # The game can release the participant before MENU_READY.
                    # End the session immediately without inferring a network failure.
                    raise LocalParticipantUnavailable()
                return True

            scanning = True

            def after_verify():
                nonlocal scanning
                scanning = False
                active()

            def pump():
                # stage_session also pumps once before writing its temporary
                # descriptor. Only the repeated scan calls may skip a walk.
                active(verify_chunk=scanning)
                owner.poll()

            combat_identity = combat_offset = None

            def before_publish():
                nonlocal combat_identity, combat_offset
                active()
                if use_combat:
                    combat_identity = workspace.log_identity
                    combat_offset = capture_company_combat_log_offset(workspace.log_path, combat_identity)

            protected_overlay = use_health or private_radar_placement or private_cockpit_crossing
            active()
            watch = stage_session(extension, bound=bound, target=target, index=index,
                participant_port=controller.sock.getsockname()[1],
                participant_lease=controller.lease, menu_nonce=menu.nonce, pump=pump,
                profile_id=workspace.profile_id, log_path=workspace.log_path, read_log=workspace.read_log,
                motion_source=source, combat_enabled=use_combat, after_verify=after_verify, before_publish=before_publish,
                company_actions=actions,
                trial_pve_target_index=trial_pve_target_index,
                trial_pvp_target_component=trial_pvp_target_component,
                descriptor_temp_dir=workspace.menu_descriptor_temp_directory(descriptor),
                private_cockpit_crossing=private_cockpit_crossing,
                trial_arrival_compensation=trial_arrival_compensation,
                trial_native_velocity_5000=trial_native_velocity_5000,
                **({'windows_menu_workspace': workspace} if protected_overlay else {}))
            if use_health:
                health_overlay = watch.cockpit_health_overlay
            if private_radar_placement:
                radar_placement_overlay = watch.radar_placement_overlay
            if private_cockpit_crossing:
                crossing_overlay = watch.cockpit_crossing_overlay
            if not protected_overlay:
                workspace.register_menu_input(descriptor)
            callbacks = (actions.bind(owner, lambda sock: WindowsMotionPeer(process, sock))
                         if actions is not None else {})
            session = ObservedClientSession(owner, bound, controller, slot='save_009',
                read_log=attempt_log.read, guard=guarded_participant, deadline=deadline,
                registry_status=watch.registry_status, registry_nonce=watch.registry_nonce,
                require_full_inspection=True, seat_index=index, on_stage=on_stage, **callbacks)
            resources.callback(session.close)
            motion = None
            # Combat starts first, but closes before motion and the session.
            with ExitStack() as combat_resources:
                if session.start() is not True:
                    raise RuntimeError('Windows menu admission unconfirmed')
                wake = {'wake_on_shield_preview': True} if shield_preview_trial else {}
                health_bridge = (source.bind_cockpit_health(owner.ship_motion_credential, **wake)
                                 if use_health else None)
                health_options = {}
                if health_bridge is not None:
                    health_options['health_bridge'] = health_bridge
                    resources.callback(lambda: result.update(company_cockpit_health=health_bridge.stats()))
                if use_combat:
                    active()
                    combat = attach_menu_combat(owner, workspace.log_path, log_identity=combat_identity,
                        log_start_offset=combat_offset, world_epoch=bound.offer.world_epoch,
                        registry_epoch=watch.registry_status[1], ship_index=index,
                        npc_shield_target=trial_pve_target_index, **health_options)
                    combat_resources.callback(_collect_combat_result, result, combat)
                session.continue_until_exit()
                if source is not None:
                    motion = attach_menu_motion(owner, source, world_epoch=bound.offer.world_epoch,
                        ship_index=index, validate_peer=WindowsMotionPeer(process, source.socket),
                        snapshot_credit_trial=snapshot_credit_trial, route_reset_trial=route_reset_trial,
                        coalesced_return_trial=coalesced_return_trial, **health_options,
                        **menu_timing_options(trace_motion_transport, resources, result))
                    resources.callback(_collect_motion_result, result, motion)
                admitted = True
                result.update(reserved_company_ship_index=index,
                              company_seat_at_admission=session.company_seat_at_admission,
                              company_seat_status=session.company_seat_status)
                menu.finish(generation, 'joined')
                if on_stage is not None:
                    on_stage('menu_pid_retained')
                try:
                    while active(flight_poll=True):
                        poll_menu_flight(session, motion, wake_on_motion=trial_motion_wake, **wake_options)
                        result['company_seat_status'] = session.company_seat_status
                except (MenuCancelled, GameClosed):
                    menu.finish(generation, 'idle')
    except FileAuthorizationUnavailable:
        menu.finish(generation, 'world_access_failed')
    except CompanyControlsUnconfirmed:
        menu.finish(generation, 'company_unconfirmed')
    except SessionFull:
        menu.finish(generation, 'session_full')
    except MenuCancelled:
        menu.finish(generation, 'idle')
    except LocalParticipantUnavailable:
        if admitted:
            result['last_menu_disconnect'] = dict(generation=generation, phase='active',
                                                  reason='local_participant_unverified')
        menu.finish(generation, 'session_ended' if admitted else 'refused')
    except (OSError, ValueError, RuntimeError) as error:
        if admitted and isinstance(error, LocalParticipantTimeout):
            result['last_menu_disconnect'] = dict(generation=generation, phase='active',
                                                  local_control=error.details)
        menu.finish(generation, 'disconnected' if admitted else 'refused')
    finally:
        if failure_stats is not None:
            failure_stats.update(result)
            if source is not None and 'company_motion' in result:
                try:
                    failure_stats['company_observer'] = source.observer_stats()
                except Exception:
                    # Diagnostics must not interrupt removal of the temporary save and descriptor.
                    pass
        # Keep the owned game open. These are private copies created by this join.
        cleanup_deadline = time.monotonic() + 5
        for path in (descriptor, target):
            while True:
                try:
                    workspace.remove_menu_input(path)
                    if path == descriptor:
                        if health_overlay is not None:
                            workspace.clear_menu_cockpit_health(health_overlay)
                            health_overlay = None
                        if radar_placement_overlay is not None:
                            workspace.clear_menu_radar_placement(radar_placement_overlay)
                            radar_placement_overlay = None
                        if crossing_overlay is not None:
                            workspace.clear_menu_cockpit_crossing(crossing_overlay)
                            crossing_overlay = None
                    break
                except PermissionError:
                    bounded_cleanup = cockpit_health or private_radar_placement or private_cockpit_crossing
                    if not process.is_running() or (bounded_cleanup and time.monotonic() >= cleanup_deadline):
                        raise
                    # An in-progress native load may hold the save open. Wait
                    # for the game to release it without restarting the game.
                    time.sleep(.1)
    return result if admitted else None


def run_windows_menu(args, *, on_stage=None, persist_result=None, failure_context=None, trial_cockpit_health=False,
                     trial_native_velocity_5000=False, route_reset_trial=False):
    """Keep the one process created here alive through menu, admission and return."""
    for path in (args.game, args.view_container, args.out, args.network_dll):
        if not path.is_absolute():
            raise ValueError('absolute Windows menu paths required')
    if not 0 < args.timeout <= 3600 or not 0 < args.keepalive_seconds <= 300:
        raise ValueError('invalid Windows menu join limits')
    if args.graphics_config is not None and not args.graphics_config.is_absolute():
        raise ValueError('absolute Windows graphics configuration required')
    cockpit_flight = menu_cockpit_flight_enabled(args.company_cockpit_continuous_playback,
                                                 args.company_cockpit_native_velocity, args.company_flight_trail)
    if cockpit_flight and not args.company_cockpit_playback:
        raise ValueError('Windows menu cockpit flight requires automatic cockpit playback')
    company_options = MenuCompanyOptions.from_flags(
        purchases=getattr(args, 'company_purchases', False), trade_view=getattr(args, 'company_trade_view', False),
        sales=getattr(args, 'company_sales', False), fleet_orders=getattr(args, 'company_fleet_orders', False),
        undock_test=getattr(args, 'company_undock_test', False))
    private_map_marker = args.company_map_marker
    if private_map_marker and not args.company_cockpit_playback:
        raise ValueError('Windows menu map marker requires automatic cockpit playback')
    private_radar_placement = getattr(args, 'company_radar_placement', False)
    private_cockpit_crossing = getattr(args, 'trial_cockpit_crossing', False)
    validate_private_cockpit_crossing(private_cockpit_crossing, radar=args.company_cockpit_playback,
                                      flight=cockpit_flight, travel=trial_native_velocity_5000)
    if type(private_radar_placement) is not bool or (private_radar_placement and not args.company_cockpit_playback):
        raise ValueError('Windows menu radar placement requires automatic cockpit playback')
    snapshot_credit_trial = getattr(args, 'trial_independent_ship_receipts', False)
    validate_route_reset_trial(route_reset_trial, cockpit_observer=args.company_cockpit_playback)
    if type(snapshot_credit_trial) is not bool or (snapshot_credit_trial and not args.company_cockpit_playback):
        raise ValueError('independent ship receipts require automatic cockpit playback')
    combat_requested = args.company_combat
    if combat_requested and not args.company_cockpit_playback:
        raise ValueError('Windows menu Company combat requires automatic cockpit playback')
    if (type(trial_cockpit_health) is not bool
            or (trial_cockpit_health and not (combat_requested and args.company_cockpit_playback))):
        raise ValueError('private Windows cockpit health requires cockpit playback and Company combat')
    preview = {}
    if getattr(args, 'trial_shield_preview', False):
        if not (trial_cockpit_health and getattr(args, 'trial_pve_target_index', None) is None):
            raise ValueError('shield preview requires private Windows PvP cockpit health')
        preview['shield_preview_trial'] = True
    local_app = Path(os.environ.get('LOCALAPPDATA', ''))
    if not local_app.is_absolute():
        raise ValueError('Windows LocalAppData unavailable')
    state = local_app / 'X4Authority' / 'Multiplayer'
    stock_steam_build = getattr(args, 'stock_steam_build', None)
    workspace = WindowsFixtureWorkspace(args.game, args.view_container, args.out,
        base_game_only=args.base_game_only, fresh_company_profile=True,
        use_pilot_graphics=True, graphics_config=args.graphics_config, menu_profile=True,
        stock_steam_build=stock_steam_build)
    workspace.prepare()
    process = WindowsX4Process(enabled=True)
    joined = 0
    last_session = {}
    cockpit_radar_playback = args.company_cockpit_playback

    def redact_after_exit():
        if process.cleanup_confirmed:
            workspace.redact_config()

    with ExitStack() as cleanup:
        # Close X4 and the workspace before attempting to publish a partial report.
        failure_stats = cleanup.enter_context(failure_context(workspace)) if failure_context else None
        cleanup.callback(workspace.close)
        with process:
            validator = None
            def owns_peer(sender, destination):
                return validator is not None and destination == menu.port and validator(sender)
            with MultiplayerMenu(state, owns_peer) as menu:
                extension = install_menu(workspace, args.network_dll, args.network_dll_sha256, menu,
                                         company_options=company_options,
                                         cockpit_radar_playback=cockpit_radar_playback,
                                         combat_enabled=combat_requested, private_map_marker=private_map_marker,
                                         cockpit_flight=cockpit_flight, cockpit_health=trial_cockpit_health,
                                         private_radar_placement=private_radar_placement,
                                         private_cockpit_crossing=private_cockpit_crossing)
                cleanup.callback(redact_after_exit)
                pid = process.start(workspace.view, profile_id=workspace.profile_id, guard=workspace.guard,
                                    stock_steam_build=stock_steam_build)
                validator = WindowsMotionPeer(process, menu.socket, background=True)

                def idle_guard():
                    if process.is_running() is not True:
                        if process.exit_code() == 0:
                            raise GameClosed()
                        raise RuntimeError('owned Windows X4 menu exited with an error')
                    if workspace.guard() is not True or pid != process.pid:
                        raise RuntimeError('owned Windows menu process or workspace changed')

                try:
                    ready = f'[X4LAN] AUTH_MENU_SESSION MENU_READY {menu.nonce}'.encode('ascii')
                    startup_deadline = time.monotonic() + args.timeout
                    while ready not in workspace.read_log():
                        idle_guard()
                        if time.monotonic() >= startup_deadline:
                            raise TimeoutError('private Windows multiplayer menu did not become ready')
                        time.sleep(.1)
                    while True:
                        generation, settings = menu.connection(idle_guard)
                        if failure_stats is not None:
                            failure_stats.clear()
                        session = _join(workspace, process, menu, generation, settings, extension,
                                 args.timeout, args.keepalive_seconds, on_stage,
                                 company_options=company_options, failure_stats=failure_stats,
                                 cockpit_radar_playback=cockpit_radar_playback, trial_motion_wake=args.trial_motion_wake,
                                 combat_requested=combat_requested, private_map_marker=private_map_marker,
                                 cockpit_flight=cockpit_flight, cockpit_health=trial_cockpit_health,
                                 private_radar_placement=private_radar_placement,
                                 private_cockpit_crossing=private_cockpit_crossing,
                                 trial_native_velocity_5000=trial_native_velocity_5000,
                                 snapshot_credit_trial=snapshot_credit_trial,
                                 route_reset_trial=route_reset_trial,
                                 coalesced_return_trial=getattr(args, 'trial_coalesced_return', False),
                                 trace_motion_transport=getattr(args, 'trace_motion_transport', False),
                                 trial_arrival_compensation=getattr(args, 'trial_arrival_compensation', False),
                                 trial_pvp_target_component=getattr(args, 'trial_pvp_target_component', False),
                                 trial_native_motion_wake=getattr(args, 'trial_native_motion_wake', False),
                                 trial_pve_target_index=getattr(args, 'trial_pve_target_index', None), **preview)
                        if session is not None:
                            joined += 1
                            last_session = session
                except GameClosed:
                    pass
    result = {'success': True, 'mode': 'windows_main_menu', 'owned_x4_pid': pid,
              'admitted_sessions': joined, **last_session}
    if stock_steam_build is not None:
        result.update(stock_steam_build=stock_steam_build, x4_exe_sha256=process.executable_sha256)
    if persist_result is not None:
        persist_result(workspace, result)
    return result
