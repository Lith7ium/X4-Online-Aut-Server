"""One opt-in Windows fixture join using caller-owned disposable resources.

This composes the existing experimental load, participant and process owners.
It does not prove loaded bytes, native Windows operation, gameplay or a WAN
session. The workspace owns the profile/view/log and must keep them exclusive.
"""
import io
import math
import re
import secrets
import socket
import time

from lockstep.launcher import profile

from .checkpoints import Checkpoint
from .combat_capture import capture_binding, collect_hits, write_receipt
from .company_motion_source import validate_map_marker, validate_npc_observation, validate_playback_index
from .company_npc_measurement import validate_measurement_trial
from .company_ship_selection import reserve_company_ship
from .experimental_client_owner import CompanyShipChoiceDenied
from .experimental_client_session import client_connection
from .experimental_windows_fixture_overlay import install_fixture_overlay
from .local_participant_control import LocalParticipantControl
from .observed_client_session import ObservedClientSession
from .participant_motion import ParticipantMotion
from .registry_availability_evidence import verify_join_snapshot
from .saved_registry import saved_status
from .windows_x4_process import WindowsX4Process
from .windows_motion_peer import WindowsMotionPeer


class _GameClosed(Exception):
    """The admitted pilot's owned X4 process returned exit code zero."""


class FixtureCleanupError(RuntimeError):
    """An owned resource did not confirm cleanup; do not reuse the profile."""

    def __init__(self, message, *, process_owner, workspace):
        super().__init__(message)
        self.process_owner = process_owner
        self.workspace = workspace


def _annotate(error, message):
    try:
        error.add_note(message)
    except BaseException:
        pass


def _write_capture_receipt(workspace, summary, final_log):
    """Record the pilot's hits after the session verifies the final X4 log."""
    try:
        with io.TextIOWrapper(io.BytesIO(final_log), encoding='utf-8', errors='replace') as lines:
            receipt = collect_hits(dict(summary, hits=[]), lines)
        path = workspace.run_directory / 'combat-capture-receipt.json'
        write_receipt(path, receipt)
    except Exception as error:
        summary['receipt_error'] = type(error).__name__
        return
    summary.update(receipt=str(path), sequences=[hit['sequence'] for hit in receipt['hits']])


def validate_motion_request(request, participant_timeout):
    """Validate the explicit stream and optional fixture-only replica control."""
    if request is None:
        return
    fields = {'generation', 'indices', 'timeout'}
    if (type(request) is not dict or
            set(request) - {'saved_playback_fixture', 'saved_replica_control_fixture',
                            'saved_initial_alignment_fixture'} != fields or
            type(request['generation']) is not str or
            not re.fullmatch(r'[0-9a-f]{32}', request['generation']) or
            type(request['indices']) is not list or not 1 <= len(request['indices']) <= 32 or
            any(type(index) is not int or not 1 <= index <= 200000 for index in request['indices']) or
            len(set(request['indices'])) != len(request['indices']) or
            type(request['timeout']) not in (int, float) or not math.isfinite(request['timeout']) or
            not 0 < request['timeout'] <= 30 or request['timeout'] >= participant_timeout or
            participant_timeout + 2 * request['timeout'] + 1 > 300):
        raise ValueError('invalid bounded client motion request')
    if 'saved_playback_fixture' in request and (
            request['saved_playback_fixture'] != 'recovery_enh_870' or request['indices'] != [1318]):
        raise ValueError('invalid saved playback request')
    if 'saved_replica_control_fixture' in request and (
            request['saved_replica_control_fixture'] != 'recovery_enh_870' or
            request.get('saved_playback_fixture') != 'recovery_enh_870'):
        raise ValueError('invalid saved replica control request')
    if 'saved_initial_alignment_fixture' in request and (
            request['saved_initial_alignment_fixture'] != 'recovery_enh_870' or
            request.get('saved_replica_control_fixture') != 'recovery_enh_870' or
            request.get('saved_playback_fixture') != 'recovery_enh_870'):
        raise ValueError('invalid saved initial alignment request')


def _motion_settings(request, registry_status, bound, controller, registry_nonce, port):
    """Combine one explicit source generation with fresh local IPC contexts."""
    if not registry_status or registry_status[0] != 'ready':
        raise ValueError('client motion requires an initialized saved registry')
    excluded = {registry_status[1], bound.offer.world_epoch, bound.offer.attempt_id,
                bound.offer.checkpoint_id.removeprefix('checkpoint-'), controller.lease, registry_nonce}
    if request['generation'] in excluded:
        raise ValueError('motion generation overlaps an existing context')
    excluded.add(request['generation'])
    settings = {'port': port, 'generation': request['generation'], 'timeout': request['timeout']}
    for name in ('lease', 'attempt', 'nonce', 'router_generation'):
        token = secrets.token_hex(16)
        while token in excluded:
            token = secrets.token_hex(16)
        excluded.add(token)
        settings[name] = token
    if len(request['indices']) == 1:
        settings['index'] = request['indices'][0]
    else:
        settings['indices'] = list(request['indices'])
    for option in ('saved_playback_fixture', 'saved_replica_control_fixture',
                   'saved_initial_alignment_fixture'):
        if option in request:
            settings[option] = request[option]
    return settings


def run_fixture_session(*, enabled=False, workspace, server_host, server_port,
                        server_fingerprint, shared_key, file_token, file_slot,
                        windows_dll, dll_sha256, deadline, keepalive_interval,
                        stop_requested, io_timeout=30, participant_timeout=30, motion_request=None,
                        require_registry_snapshot=False, select_ship=None, company_motion=False,
                        company_hull_playback_index=None, on_stage=None, company_purchases=False, company_undock_test=False, company_trade_view=False,
                        company_sales=False,
                        play_until_exit=False, cockpit_radar_playback=False, cockpit_continuous_playback=False,
                        company_fleet_orders=False, observed_npc=None, observe_npc_health=False,
                        registered_npc_local_measurement=False, combat_capture=False, company_combat=False,
                        company_pvp_shield_burst=False,
                        private_map_marker=False, private_radar_placement=False, cockpit_native_velocity=False,
                        flight_trail_trial=False, trial_motion_wake=False, failure_stats=None):
    """Stage, admit and poll one fixture, stopping its owned job on every exit.

    The workspace must provide prepare/view/save_dir/download_dir/guard,
    register_overlay/read_log/redact_config/close. Its path, ACL, file and log
    assertions are caller responsibilities. No operation is automatically
    retried; cleanup cannot undo a possible claim or participant command.
    ``stop_requested`` is called only after admission. It and the workspace
    callbacks must be bounded and cannot be interrupted by the deadline. No
    profile is deleted or reused here.

    On failure, ``failure_stats`` receives available Company reports in memory.
    No connection settings, session log or exception details are copied.

    The staged save is inspected on this same thread before launching X4.
    Its streaming reader pumps the load connection between bounded chunks.
    The saved registry header is then required in both the live and final log;
    this does not independently prove runtime actor identity.
    """
    valid_file_authorization = ((file_token is None and file_slot is None) or
        (type(file_token) is str and re.fullmatch(r'[0-9a-f]{32}', file_token) is not None
         and type(file_slot) is int and 1 <= file_slot <= 8))
    if (enabled is not True or type(require_registry_snapshot) is not bool or not callable(stop_requested) or
            (failure_stats is not None and type(failure_stats) is not dict) or
            (on_stage is not None and not callable(on_stage)) or
            type(deadline) not in (int, float) or not math.isfinite(deadline) or
            not 0 < deadline - time.monotonic() <= 3600 or
            type(keepalive_interval) not in (int, float) or not math.isfinite(keepalive_interval) or
            not 0 < keepalive_interval <= 300 or
            type(io_timeout) not in (int, float) or not math.isfinite(io_timeout) or not 0 < io_timeout <= 300 or
            type(participant_timeout) not in (int, float) or not math.isfinite(participant_timeout) or
            not 0 < participant_timeout <= 299 or
            type(server_host) is not str or not server_host or type(server_port) is not int or
            not 1 <= server_port <= 65535 or not valid_file_authorization or
            type(server_fingerprint) is not str or not re.fullmatch(r'[0-9a-f]{64}', server_fingerprint) or
            type(shared_key) is not bytes or len(shared_key) != 32 or
            type(dll_sha256) is not str or not re.fullmatch(r'[0-9a-f]{64}', dll_sha256)):
        raise ValueError('invalid enabled fixture session configuration')
    if select_ship is not None and (not callable(select_ship) or not require_registry_snapshot):
        raise ValueError('company ship choice requires full registry inspection and a selector')
    fresh_company_profile = getattr(workspace, 'fresh_company_profile', False)
    if fresh_company_profile and (select_ship is None or motion_request is not None):
        raise ValueError('fresh Company profiles require a Company seat join without a legacy motion fixture')
    if type(company_motion) is not bool or (company_motion and (select_ship is None or motion_request is not None)):
        raise ValueError('company motion requires a seat selection and its own transport')
    if type(trial_motion_wake) is not bool or (trial_motion_wake and not company_motion):
        raise ValueError('movement wake trial requires company motion')
    if type(play_until_exit) is not bool or (play_until_exit and (select_ship is None or motion_request is not None)):
        raise ValueError('open-ended play requires a Company pilot')
    if type(company_fleet_orders) is not bool or (company_fleet_orders and not company_purchases):
        raise ValueError('Company fleet orders require Company purchases')
    if type(company_sales) is not bool or (company_sales and not (company_trade_view and company_purchases)):
        raise ValueError('Company sales require Company purchases and trade view')
    if type(company_trade_view) is not bool or (company_trade_view and not company_purchases):
        raise ValueError('Company trade view requires Company purchases')
    if type(company_undock_test) is not bool or (company_undock_test and not company_purchases):
        raise ValueError('Company undock test requires Company purchases')
    if type(company_purchases) is not bool or (company_purchases and (select_ship is None or not require_registry_snapshot)):
        raise ValueError('Company purchases require a verified selected seat')
    if type(combat_capture) is not bool or (combat_capture and (select_ship is None or not require_registry_snapshot)):
        raise ValueError('combat capture requires a verified selected seat')
    if type(company_pvp_shield_burst) is not bool or (company_pvp_shield_burst and (
            not company_combat or not cockpit_radar_playback or company_hull_playback_index is not None)):
        raise ValueError('Company PvP shield burst requires Company combat and automatic cockpit playback')
    if type(company_combat) is not bool or (company_combat and (not company_motion or not require_registry_snapshot)):
        raise ValueError('Company combat requires Company motion and registry snapshot')
    observed_npc = validate_npc_observation(observed_npc, company_motion=company_motion,
                                            playback_index=company_hull_playback_index,
                                            cockpit_radar_playback=cockpit_radar_playback)
    validate_map_marker(private_map_marker, company_motion=company_motion, observed_npc=observed_npc)
    validate_playback_index(company_hull_playback_index, company_motion=company_motion,
                            cockpit_radar_playback=cockpit_radar_playback)
    if type(cockpit_continuous_playback) is not bool or (cockpit_continuous_playback and
            (not company_motion or not cockpit_radar_playback or company_hull_playback_index is not None)):
        raise ValueError('Company continuous playback requires automatic cockpit playback')
    if type(flight_trail_trial) is not bool or (flight_trail_trial and not cockpit_continuous_playback):
        raise ValueError('Company flight trail requires automatic continuous cockpit playback')
    if type(private_radar_placement) is not bool or (private_radar_placement and (
            not company_motion or not cockpit_radar_playback or company_hull_playback_index is not None
            or fresh_company_profile is not True)):
        raise ValueError('Company radar placement requires automatic cockpit playback in a fresh Company profile')
    if type(cockpit_native_velocity) is not bool or (cockpit_native_velocity and (
            not company_motion or not cockpit_radar_playback or company_hull_playback_index is not None
            or fresh_company_profile is not True)):
        raise ValueError('private cockpit native velocity requires automatic cockpit playback in a fresh Company profile')
    validate_measurement_trial(registered_npc_local_measurement, base_game_only=getattr(workspace, 'base_game_only', False),
                               observed_npc=observed_npc)
    if type(observe_npc_health) is not bool or (observe_npc_health and (
            getattr(workspace, 'base_game_only', False) is not True or observed_npc is None)):
        raise ValueError('NPC health requires a registered NPC in the base game')
    validate_motion_request(motion_request, participant_timeout)

    outer_error = None
    reports = {}
    try:
        workspace.prepare()
        profile_id = getattr(workspace, 'profile_id', profile.CAPTURE_PROFILE)
        profile_ids = (profile.CAPTURE_PROFILE,)
        if fresh_company_profile:
            profile_ids += profile.PROFILES
        if type(profile_id) is not int or profile_id not in profile_ids:
            raise ValueError('invalid Windows fixture workspace profile')
        channel_options = {'motion_enabled': True} if company_motion else {}
        if company_combat:
            channel_options['combat_enabled'] = True
        with client_connection(server_host=server_host, server_port=server_port,
                server_fingerprint=server_fingerprint, shared_key=shared_key, file_token=file_token,
                file_slot=file_slot, deadline=deadline, io_timeout=io_timeout,
                keepalive_interval=keepalive_interval, **channel_options) as owner:
            controller = process = session = None
            company_source = company_client = purchase_source = fleet_source = combat_sender = health_bridge = None
            motion_socket = motion = combat_binding = None
            launch_attempted = overlay_registered = False
            original = None
            cleanup_errors = []
            process_stopped = False
            result = None
            try:
                if time.monotonic() >= deadline or workspace.guard() is not True:
                    raise RuntimeError('fixture workspace unavailable')
                bound = owner.request_offer()
                seat_index = None if select_ship is None else reserve_company_ship(owner, select_ship)
                if on_stage is not None and seat_index is not None:
                    on_stage('company_ship_reserved', seat_index)
                validate_playback_index(company_hull_playback_index,
                                        company_motion=company_motion, own_index=seat_index)
                if company_motion:
                    owner.request_ship_motion()
                if company_purchases:
                    capabilities = {}
                    if company_undock_test:
                        capabilities['undock'] = True
                    if company_trade_view:
                        capabilities['trade_view'] = True
                    if company_sales:
                        capabilities['sales'] = True
                    if company_fleet_orders:
                        capabilities['fleet_orders'] = True
                        capabilities['fleet_order_version'] = 2
                    purchase_epoch = owner.enable_company_purchases(**capabilities)
                download = owner.download(workspace.download_dir)
                staged_path = owner.copy_to_new_slot(download, workspace.save_dir / 'save_009.xml.gz')
                if time.monotonic() >= deadline or workspace.guard() is not True:
                    raise RuntimeError('fixture workspace unavailable before registry inspection')
                checkpoint = Checkpoint(bound.offer.checkpoint_id, staged_path, bound.offer.sha256,
                                        bound.offer.size, bound.marker)
                registry_snapshot = None
                if require_registry_snapshot:
                    registry_snapshot = verify_join_snapshot(checkpoint, pump=owner.poll)
                    registry_status = ('ready', registry_snapshot['epoch'], registry_snapshot['issued_count'],
                                       registry_snapshot['mapping_sha256'])
                    if motion_request is not None:
                        operational_bits = registry_snapshot['operational_bits']
                        if any(index > len(operational_bits) or operational_bits[index - 1] != '1'
                               for index in motion_request['indices']):
                            raise ValueError('requested ship is unavailable for motion in the checkpoint')
                else:
                    registry_status = saved_status(checkpoint, pump=owner.poll)
                if time.monotonic() >= deadline or workspace.guard() is not True:
                    raise RuntimeError('fixture workspace unavailable after registry inspection')
                registry_nonce = secrets.token_hex(16)
                controller = LocalParticipantControl(enabled=True, timeout=participant_timeout)
                motion_settings = None
                if motion_request is not None:
                    motion_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    motion_socket.bind(('127.0.0.1', 0))
                    motion_settings = _motion_settings(motion_request, registry_status, bound,
                        controller, registry_nonce, motion_socket.getsockname()[1])
                source_options = {}
                if company_motion:
                    from .company_motion_source import CompanyMotionSource
                    company_source = CompanyMotionSource(playback_index=company_hull_playback_index, observed_npc=observed_npc,
                                                        observe_npc_health=observe_npc_health,
                                                        registered_npc_local_measurement=registered_npc_local_measurement,
                                                        cockpit_radar_playback=cockpit_radar_playback,
                                                        cockpit_continuous_playback=cockpit_continuous_playback,
                                                        flight_trail_trial=flight_trail_trial,
                                                        private_map_marker=private_map_marker,
                                                        private_radar_placement=private_radar_placement,
                                                        cockpit_native_velocity=cockpit_native_velocity,
                                                        on_stage=on_stage)
                    source_options['company_motion'] = company_source
                if company_purchases:
                    from .company_purchase_source import CompanyPurchaseSource
                    sale_options = {'sales': True} if company_sales else {}
                    purchase_source = CompanyPurchaseSource(expected_epoch=purchase_epoch,
                                                            server_fingerprint=server_fingerprint, undock=company_undock_test,
                                                            trade_view=company_trade_view, **sale_options)
                    source_options['company_purchase'] = purchase_source
                if company_fleet_orders:
                    from .company_fleet_source import CompanyFleetSource

                    fleet_source = CompanyFleetSource(version=owner._company_fleet_order_version)
                    source_options['company_fleet'] = fleet_source
                if combat_capture:
                    combat_binding = capture_binding(bound.offer.checkpoint_id, bound.offer.sha256,
                                                     registry_snapshot['epoch'], seat_index)
                    source_options['combat_capture'] = True
                if company_combat:
                    source_options['company_combat'] = True
                    if company_pvp_shield_burst:
                        source_options['company_pvp_shield_burst'] = True
                hashes = install_fixture_overlay(workspace.view, new_test_view=True, bound_offer=bound,
                    save_path=str(workspace.save_dir), participant_port=controller.sock.getsockname()[1],
                    participant_lease=controller.lease, windows_dll=windows_dll, dll_sha256=dll_sha256,
                    registry_status=registry_status, registry_nonce=registry_nonce, registry_snapshot=registry_snapshot,
                    motion_settings=motion_settings, seat_index=seat_index,
                    profile_id=profile_id, **source_options)
                workspace.register_overlay(hashes)
                overlay_registered = True
                def launch_guard():
                    return time.monotonic() < deadline and workspace.guard() is True and time.monotonic() < deadline

                if launch_guard() is not True:
                    raise RuntimeError('fixture workspace changed before launch')
                process = WindowsX4Process(enabled=True)
                launch_attempted = True
                process.start(workspace.view, profile_id=profile_id, guard=launch_guard)

                # The initial deadline covers the entire join, including the claim.
                # An admitted player still has finite participant and socket timeouts.
                admission_complete = False

                def expired():
                    return not (play_until_exit and admission_complete) and time.monotonic() >= deadline

                def running_guard():
                    if expired() or workspace.guard() is not True:
                        return False
                    if process.is_running() is not True:
                        if play_until_exit and admission_complete and process.exit_code() == 0:
                            raise _GameClosed()
                        return False
                    return workspace.guard() is True and not expired()

                if motion_settings is not None:
                    motion = ParticipantMotion(motion_socket,
                        {'motion': {**motion_settings, 'epoch': registry_status[1]}}, running_guard,
                        WindowsMotionPeer(process, motion_socket))
                purchase_options = {}
                if purchase_source is not None:
                    purchase_source.bind_validator(WindowsMotionPeer(process, purchase_source.socket))
                    purchase_options = purchase_source.control_callbacks(owner)
                if fleet_source is not None:
                    fleet_source.bind_validator(WindowsMotionPeer(process, fleet_source.socket))
                    purchase_options['company_fleet_exchange'] = fleet_source.exchange
                session = ObservedClientSession(owner, bound, controller, slot='save_009',
                    read_log=workspace.read_log, guard=running_guard, deadline=deadline,
                    registry_status=registry_status, registry_nonce=registry_nonce,
                    require_full_inspection=require_registry_snapshot, seat_index=seat_index,
                    apply_motion=motion, motion_control=motion, on_stage=on_stage, **purchase_options)
                if session.start() is not True:
                    raise RuntimeError('fixture admission unconfirmed')
                if play_until_exit:
                    session.continue_until_exit()
                admission_complete = True
                if company_source is not None:
                    from .company_motion_reconnect import ReconnectingCompanyMotionClient
                    validate_peer = WindowsMotionPeer(process, company_source.socket)
                    credential = owner.ship_motion_credential
                    if company_combat:
                        health_bridge = company_source.bind_cockpit_health(credential)
                    clock_options = {'on_clock': health_bridge.on_clock} if health_bridge is not None else {}
                    company_client = ReconnectingCompanyMotionClient.observing(owner.motion_port,
                        credential, company_source, validate_peer, **clock_options)
                if company_combat:
                    from .company_combat_source import CompanyCombatSender

                    if running_guard() is not True:
                        raise RuntimeError('Company combat source process unavailable')
                    combat_sender = CompanyCombatSender(workspace.log_path, owner.combat_port,
                        owner.ship_motion_credential, epoch=registry_snapshot['epoch'], index=seat_index,
                        log_identity=workspace.log_identity, health_bridge=health_bridge,
                        pvp_shield_burst=company_pvp_shield_burst)
                first_traffic = {
                    'samples_acknowledged': 'first_own_sample_acknowledged',
                    'snapshots_received': 'first_remote_pose_received',
                } if on_stage is not None else {}
                commands = 0
                try:
                    while True:
                        if expired():
                            raise TimeoutError('fixture session deadline expired')
                        if running_guard() is not True:
                            raise RuntimeError('fixture process or workspace changed')
                        stop = stop_requested()
                        if type(stop) is not bool:
                            raise ValueError('stop callback must return a boolean')
                        if expired():
                            raise TimeoutError('fixture session deadline expired')
                        if running_guard() is not True:
                            raise RuntimeError('fixture process or workspace changed')
                        if stop:
                            break
                        poll_started = time.monotonic()
                        wake_reader = (company_client.wake_reader
                                       if trial_motion_wake and company_client is not None else None)
                        poll_options = {} if wake_reader is None else {'wake_reader': wake_reader}
                        if session.poll(.1, **poll_options):
                            commands += 1
                        if company_client is not None:
                            company_client.poll()
                            if first_traffic:
                                counts = company_client.stats()
                                for counter in tuple(first_traffic):
                                    if counts[counter] > 0:
                                        on_stage(first_traffic.pop(counter))
                        now = time.monotonic()
                        if expired():
                            raise TimeoutError('fixture session deadline expired')
                        # An incomplete log can return without entering the socket wait.
                        # Keep a short floor on fast iterations of the guarded trial loop.
                        minimum_iteration = .005 if wake_reader is not None else .05
                        delay = minimum_iteration - (now - poll_started)
                        if not play_until_exit:
                            delay = min(delay, deadline - now)
                        if delay > 0:
                            time.sleep(delay)
                except _GameClosed:
                    pass
                if motion is not None and motion.confirmed_samples == 0:
                    raise RuntimeError('client motion diagnostic consumed no source sample')
                result = {'client_admitted': True, 'participant_receipts': commands,
                          'profile_id': profile_id}
                if seat_index is not None:
                    result['reserved_company_ship_index'] = seat_index
                    result['company_seat_at_admission'] = session.company_seat_at_admission
                    if session.company_seat_status == 'controlled':
                        result['controlled_company_ship_index'] = seat_index
                if motion is not None:
                    result['motion_receipts'] = motion.confirmed_samples
                if combat_binding is not None:
                    result['combat_capture'] = combat_binding
            except BaseException as error:
                original = error
            finally:
                # The sender returns its final report exactly once. Keep these
                # groups separate until TLS and workspace cleanup also finish.
                if combat_sender is not None:
                    try:
                        reports['company_combat'] = combat_sender.close()
                    except BaseException:
                        cleanup_errors.append('Company combat sender cleanup failed')
                collect_reports = result is not None or failure_stats is not None
                if health_bridge is not None and collect_reports:
                    try:
                        reports['company_cockpit_health'] = health_bridge.stats()
                    except BaseException as error:
                        if original is None and not cleanup_errors:
                            original = error
                if company_client is not None:
                    try:
                        company_client.close()
                        if result is not None and company_client.failure is not None:
                            result['company_motion_failure'] = company_client.failure
                    except BaseException:
                        cleanup_errors.append('company motion client cleanup failed')
                    if collect_reports:
                        for group, read in (('company_motion', lambda: company_client.stats()),
                                            ('company_observer', lambda: company_source.observer_stats())):
                            try:
                                reports[group] = read()
                            except BaseException:
                                if original is None and not cleanup_errors:
                                    cleanup_errors.append('company motion client cleanup failed')
                if company_source is not None:
                    try:
                        company_source.close()
                    except BaseException:
                        cleanup_errors.append('company motion source cleanup failed')
                if purchase_source is not None:
                    try:
                        purchase_source.close()
                    except OSError:
                        cleanup_errors.append('company purchase source cleanup failed')
                if fleet_source is not None:
                    try:
                        fleet_source.close()
                    except OSError:
                        cleanup_errors.append('Company fleet order source cleanup failed')
                if motion is not None:
                    try:
                        if motion.running and not motion.stopped:
                            motion.stop()
                        if result is not None and not motion.stopped:
                            raise RuntimeError('client motion stop unconfirmed')
                        motion.close()
                        if result is not None:
                            result['motion_stop_confirmed'] = True
                    except BaseException:
                        cleanup_errors.append('client motion stop or cleanup unconfirmed')
                # A construction failure can leave only the bound socket. On
                # an IPC failure, close it even if cooperative STOP was lost.
                if motion_socket is not None:
                    try:
                        motion_socket.close()
                    except BaseException:
                        cleanup_errors.append('client motion socket cleanup failed')
                if process is not None:
                    try:
                        closed = process.close()
                        process_stopped = closed is True and process.cleanup_confirmed is True
                        if launch_attempted and not process_stopped:
                            cleanup_errors.append('owned X4 stop unconfirmed')
                    except BaseException:
                        cleanup_errors.append('owned X4 cleanup failed')
                if process_stopped and result is not None and original is None:
                    try:
                        if workspace.guard() is not True:
                            raise RuntimeError('fixture workspace unavailable')
                        final_log = workspace.read_log()
                        if (not session.verify_final_log(final_log) or
                                workspace.guard() is not True):
                            raise RuntimeError('final fixture observations incomplete')
                        if seat_index is not None and session.company_seat_status == 'controlled':
                            result['controlled_company_ship_index'] = seat_index
                        if combat_binding is not None:
                            _write_capture_receipt(workspace, combat_binding, final_log)
                    except BaseException:
                        cleanup_errors.append('final fixture observations unconfirmed')
                if session is not None:
                    try:
                        session.close()
                    except BaseException:
                        cleanup_errors.append('participant session cleanup failed')
                elif controller is not None:
                    try:
                        controller.close()
                    except BaseException:
                        cleanup_errors.append('participant controller cleanup failed')
                if overlay_registered and (not launch_attempted or process_stopped):
                    try:
                        workspace.redact_config()
                    except BaseException:
                        cleanup_errors.append('fixture configuration redaction failed')
            if cleanup_errors:
                failure = FixtureCleanupError('; '.join(cleanup_errors), process_owner=process, workspace=workspace)
                if original is not None:
                    _annotate(original, str(failure))
                    try:
                        original.fixture_cleanup = failure
                    except BaseException:
                        pass
                    raise original
                raise failure
            if original is not None:
                raise original
            result.update(reports, owned_cleanup_confirmed=True, configuration_redacted=True)
            return result
    except BaseException as error:
        outer_error = error
        raise
    finally:
        try:
            workspace.close()
        except BaseException as cleanup_error:
            if outer_error is not None:
                _annotate(outer_error, 'fixture workspace cleanup failed: ' + type(cleanup_error).__name__)
            else:
                outer_error = FixtureCleanupError('fixture workspace cleanup failed', process_owner=None,
                                                  workspace=workspace)
                raise outer_error from cleanup_error
        finally:
            if outer_error is not None and failure_stats is not None:
                try:
                    failure_stats.update({key: value for key, value in reports.items() if type(value) is dict})
                except BaseException:
                    # A failed diagnostic must never replace the session error.
                    pass
