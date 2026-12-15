#!/usr/bin/env python3
"""Opt-in independent Linux client: private native load and cooperative control.

No local server/coordinator is constructed. This internal diagnostic cannot
prove exact file consumption, gameplay, Windows operation or Internet quality.
"""
import argparse
from contextlib import ExitStack
import hashlib
import json
import math
import os
from pathlib import Path
import pwd
import re
import shutil
import signal
import socket
import stat
import sys
import threading
import time
import subprocess

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'src'), str(ROOT/'tools/dev')]
from authority.company_ship_selection import reserve_company_ship
from authority.combat_capture import capture_binding
from authority.experimental_client_owner import CompanyShipChoiceDenied
from authority.experimental_remote_load_client import SessionFull
from authority.experimental_client_session import client_connection
from authority.client_seat_overlay import REFUSALS
from authority.load_observations import CheckpointLoadRefused
from authority.company_motion_source import CompanyMotionSource, validate_map_marker, validate_npc_observation, validate_playback_index
from authority.company_npc_measurement import NPC_INDEX, validate_measurement_trial
from authority.company_purchase_source import CompanyPurchaseSource
from lockstep.launcher import profile as x4_profile
import authority_client_stage as stage_cli
from authority_client_options import validate_npc_shield_sync
import authority_download_load_live as download
import authority_load_live as load
import authority_linux_company_seat as company_seat
from authority_linux_player_namespace import (command_with_private_lock, command_with_private_session_bus,
                                              interactive_player_command, record_launcher_returncode)
from authority_sector_pair_transfer_live import compile_net
import authority_trusted_marked_live as marked
from authority_two_x4_resume_live import Participant
from authority_tcp_job_client_live import socket_owner
from authority_tcp_native_worker import check_process
import authority_native_client_playback as native_playback
import linux_gate_live as live
import linux_snapshot_capture as snapshot

MAX_NATIVE_BUDGET = 3600
# Native Steam build 27093066, supported for internal authority pilot trials.
STEAM_27093066_PILOT_SHA = 'f7e9f8f2035506d64fcefa535a72424a32cfeeb9078f529d7affe118c36e97df'


class NativeParticipant(Participant):
    """Fence native calls and verify their connected UDP socket belongs to X4."""
    def __init__(self, owner, deadline, guard, *, keepalive_interval=None):
        super().__init__()
        self.owner, self.deadline, self.guard = owner, deadline, guard
        self.keepalive_interval = keepalive_interval
        self.loading = True
        self.process = None
        self.server_control = False
        self.playback = None
        self.seat_watch = None
        self.confirmations = {'pause': 0, 'resume': 0}
        self.wait_hook = self._wait
        self.sock.settimeout(.1)

    def poll_load_keepalive(self):
        if self.loading and self.keepalive_interval is not None:
            self.owner.poll()

    def _wait(self):
        self.guard()
        self.poll_load_keepalive()
        if self.process is not None:
            check_process(self.process)

    def _peer_guard(self):
        self.guard(full=True)
        self._wait()
        if self.peer is None or not socket_owner(self.peer, self.sock.getsockname(), self.process):
            raise RuntimeError('participant_socket_not_owned')
        self.guard(full=True)

    def enroll(self, epoch, deadline):
        super().enroll(epoch, min(deadline, self.deadline))
        self._peer_guard()

    def request(self, operation):
        if operation == 'pause' and self.server_control and self.playback is not None:
            self.playback.before_pause()
        self._peer_guard()
        if operation == 'resume' and self.seat_watch is not None:
            self.seat_watch.allow_seat_handoff()
        previous = self.timeout
        command_timeout = min(previous, 30)
        if self.deadline is not None:
            command_timeout = min(command_timeout, marked.remaining(self.deadline))
        self.timeout = command_timeout
        try:
            super().request(operation)
            self._peer_guard()
        finally:
            self.timeout = previous
        if self.server_control:
            self.confirmations[operation] += 1


def ticket_for(bound):
    ticket = {key: getattr(bound.offer, key) for key in download.FIELDS if key != 'slot'}
    return dict(ticket, slot='save_009')


def stage_offered_save(owner, new_directory, target):
    """Download, then copy and verify through the owner's single transition.

    copy_to_new_slot requires the downloaded state and itself verifies the
    completed target before advancing to staged. Do not mutate its metadata
    after verification: the owner rechecks its full fingerprint at claim time.
    The private game's view of the save remains read-only. For a menu join,
    its empty save directory was mounted before launch and the Lua load gate
    waits until the staged bytes and session descriptor are both verified.
    """
    downloaded = owner.download(new_directory)
    return owner.copy_to_new_slot(downloaded, target)


def verify_receipts(path, ticket, marker):
    before = marked.file_evidence._read_regular(path, marked.file_evidence.MAX_LOG, collect=True)
    marked.validate_client_receipts(before[2], ticket, marker)
    if marked.file_evidence._read_regular(path, marked.file_evidence.MAX_LOG, collect=True) != before:
        raise ValueError('client_receipts_changed')


def observe_and_activate(owner, participant, watch, ticket, marker, guard, verify_loaded, result, *,
                         registry_check=None, motion_consumer=None, company_purchase_exchange=None,
                         company_purchase_statement=None, company_purchase_statement_result=None,
                         company_undock_exchange=None, company_trade_view_exchange=None, company_fleet_exchange=None,
                         company_sale_exchange=None, play_until_exit=False):
    """No owner load assertion is made until complete native evidence is checked."""
    result['phase'] = 'load_receipts'
    while True:
        guard()
        participant.poll_load_keepalive()
        if watch.poll() and watch.stage == 2:
            verify_loaded()
            verify_receipts(watch.path, ticket, marker)
            if registry_check is not None:
                registry_check()
            break
        time.sleep(.1)
    attempt = ticket['attempt_id']
    owner.load_requested(attempt)
    owner.loaded_marker(attempt, marker)
    owner.paused(attempt, True)
    participant.handle = ticket['connection_handle']
    result['phase'] = 'enroll'
    participant.enroll(ticket['world_epoch'], participant.deadline)
    result['phase'] = 'local_pause'
    participant.request('pause')
    verify_loaded()
    verify_receipts(watch.path, ticket, marker)
    if registry_check is not None:
        registry_check()
    guard(full=True)
    result.update(load_requested=True, loaded_marker_observed=True, pause_observed=True,
                  admission_state='indeterminate')
    participant.loading = False  # activate may receive server participant traffic immediately.
    result['phase'] = 'claim'
    activation_options = {} if motion_consumer is None else {'apply_motion': motion_consumer}
    if company_purchase_exchange is not None:
        activation_options['company_purchase_exchange'] = company_purchase_exchange
    if company_fleet_exchange is not None:
        activation_options['company_fleet_exchange'] = company_fleet_exchange
    if company_sale_exchange is not None:
        activation_options['company_sale_exchange'] = company_sale_exchange
    if company_trade_view_exchange is not None:
        activation_options['company_trade_view_exchange'] = company_trade_view_exchange
    if company_undock_exchange is not None:
        activation_options['company_undock_exchange'] = company_undock_exchange
    if company_purchase_statement is not None:
        activation_options.update(company_purchase_statement=company_purchase_statement,
                              company_purchase_statement_result=company_purchase_statement_result)
    command_timeout = 30 if play_until_exit else min(30, marked.remaining(participant.deadline))
    owner.activate(attempt, participant, participant_timeout=command_timeout, **activation_options)
    guard(full=True)
    if play_until_exit:
        # The load owner has handed off to per-command participant budgets.
        participant.deadline = None
    result['admission_state'] = 'accepted'
    participant.server_control = True
    result['phase'] = 'active'


def validate_environment(args, *, player_mode=False, menu_mode=False):
    if args.internal_native_client is not True or sys.platform != 'linux' or os.geteuid() == 0:
        raise ValueError('explicit_unprivileged_linux_opt_in_required')
    if threading.current_thread() is not threading.main_thread():
        raise ValueError('native_main_thread_required')
    out = snapshot.output_path(args.out)
    game = args.game.resolve(strict=True)
    supported_images = {live.EXE_SHA}
    if player_mode:
        supported_images.add(STEAM_27093066_PILOT_SHA)
    digest = live.sha(game / 'X4')
    gog = False
    if digest not in supported_images and player_mode and menu_mode:
        from authority_recovered_loopback_server import GOG_EXE_SHA256, verify_provider_installation
        if digest == GOG_EXE_SHA256:
            gog = verify_provider_installation(game)['distribution'] == 'gog'
    if (not shutil.which('bwrap') or
            (not gog and (digest not in supported_images or not (game / 'extensions').is_dir()))):
        raise ValueError('pinned_game_or_namespace_unavailable')
    if not player_mode and live.x4_executables():
        raise ValueError('another_x4_running')
    if not re.fullmatch(r':[0-9]+(?:\.[0-9]+)?', args.display):
        raise ValueError('local_x11_display_required')
    default_auth = str(Path.home() / '.Xauthority') if player_mode else ''
    auth = Path(os.environ.get('XAUTHORITY', default_auth))
    if not auth.is_file() or not os.access(auth, os.R_OK):
        raise ValueError('readable_xauthority_required')
    if ((args.timeout is not None and
            (not math.isfinite(args.timeout) or not 0 < args.timeout <= MAX_NATIVE_BUDGET)) or
            (not player_mode and (args.timeout is None or not math.isfinite(args.active_seconds) or
                                 not 0 < args.active_seconds < args.timeout)) or
            not 0 <= args.seed <= 0xffffffff):
        raise ValueError('invalid_native_budget')
    library = None
    if gog:
        from authority_provider_net_module import read_prebuilt
        prebuilt = read_prebuilt(ROOT)
        if prebuilt is not None:
            library = prebuilt[0]
    if player_mode:
        if library is None and not shutil.which('cc'):
            raise ValueError('native_udp_compiler_unavailable')
    else:
        library = args.native_library.resolve(strict=True)
        if (args.native_library.is_symlink() or not stat.S_ISREG(library.stat().st_mode) or
                not re.fullmatch(r'[0-9a-f]{64}', args.native_library_sha256) or
                live.sha(library) != args.native_library_sha256):
            raise ValueError('verified_native_library_required')
    if args.archived_identity_fixture is not None and (
            args.archived_identity_fixture_sha256 is None or args.expected_content_sha256 is None):
        raise ValueError('archived_fixture_and_content_pins_required')
    if args.archived_identity_fixture is None and args.archived_identity_fixture_sha256 is not None:
        raise ValueError('archived_fixture_required')
    for digest in (args.archived_identity_fixture_sha256, args.expected_content_sha256):
        if digest is not None and not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('invalid_compatibility_pin')
    user = pwd.getpwuid(os.geteuid())
    home = Path(user.pw_dir)
    steam = None if gog else live.steam_identity(home, user.pw_uid)
    return out, game, auth.resolve(strict=True), library, user, home, steam


def error_code(error):
    """Map only known failures to fixed, credential-free diagnostic codes."""
    if isinstance(error, SessionFull):
        return SessionFull.code
    if isinstance(error, CheckpointLoadRefused):
        return error.code
    known_codes = {'native_client_deadline', 'owned_launcher_stopped', 'owned_x4_changed',
        'owned_x4_disappeared', 'steam_identity_changed', 'protected_configuration_changed',
        'owned_loaded_state_unconfirmed', 'no_server_control_confirmed', 'insufficient_active_budget',
        'participant_socket_not_owned', 'tls_startup_timeout', 'tls_startup_failed', 'tls_bridge_failed',
        'client_cleanup_failed', 'tls_cleanup_failed', 'private_content_configuration_differs',
        'archived_fixture_differs', 'native_library_copy_changed', 'local_x11_socket_unavailable',
        'native UDP module compilation failed', 'owned seat log incomplete', 'owned seat log changed'}
    code = error.args[0] if len(error.args) == 1 and type(error.args[0]) is str else None
    if isinstance(error, CompanyShipChoiceDenied) and code in (
            'no_free_company_ships', 'company_ship_unavailable', 'stale_ship_choice',
            'company_ship_catalog_unavailable'):
        return code
    if code and code.startswith('client seat refused: ') and code.removeprefix('client seat refused: ').encode() in REFUSALS:
        return code
    if code == 'staged save changed during load attempt':
        return 'staged_save_changed_during_load'
    return code if code in known_codes else 'operation_failed'


def stop_private_display(processes, release_private_display):
    """Release our X11 context before certifying that any dependent helpers exited."""
    try:
        for process, started in processes:
            if started is not None and process.poll() is None:
                snapshot.stop_owned(process, started)
    finally:
        release_private_display()


def run(args, *, playback_driver=None, player_settings=None, select_ship=None, on_admitted=None,
        company_motion=False, software_vulkan_icd=None, company_hull_playback_index=None, company_purchases=False,
        cockpit_radar_playback=False, cockpit_continuous_playback=False, company_undock_test=False,
        company_trade_view=False, company_fleet_orders=False,
        company_sales=False,
        observed_npc=None, registered_npc_hold_trial=False, registered_npc_alignment_trial=False,
        registered_npc_local_measurement=False, observe_npc_health=False, sync_npc_shield=False,
        sync_npc_shooter=False, combat_capture=False, company_combat=False,
        company_pvp_shield_burst=False,
        private_map_marker=False, private_radar_placement=False, cockpit_native_velocity=False,
        flight_trail_trial=False, trial_motion_wake=False, menu_state=None, release_private_display=None,
        trial_menu_cockpit_native_velocity_5000=False, trial_pve_target_index=None, private_cockpit_crossing=False):
    menu_mode = menu_state is not None
    player_mode = player_settings is not None or menu_mode
    if menu_mode and player_settings is not None:
        raise ValueError('choose the multiplayer menu or a connection file')
    if release_private_display is not None and (not menu_mode or not callable(release_private_display)):
        raise ValueError('private display release requires the owned multiplayer menu')
    if menu_mode and combat_capture:
        raise ValueError('the private menu trial does not enable combat capture')
    cockpit_flight = False
    if menu_mode:
        import authority_menu_same_process as same_process

        menu_company = same_process.MenuCompanyOptions.from_flags(
            purchases=company_purchases, trade_view=company_trade_view, sales=company_sales,
            fleet_orders=company_fleet_orders, undock_test=company_undock_test)
        cockpit_flight = same_process.menu_cockpit_flight_enabled(
            cockpit_continuous_playback, cockpit_native_velocity, flight_trail_trial)
    if private_cockpit_crossing is not False:
        if not menu_mode or not company_motion or company_hull_playback_index is not None or observed_npc is not None:
            raise ValueError('private cockpit crossing requires automatic Linux menu cockpit observation')
        same_process.validate_private_cockpit_crossing(private_cockpit_crossing, radar=cockpit_radar_playback,
                                                      flight=cockpit_flight)
    crossing = {'private_cockpit_crossing': True} if private_cockpit_crossing else {}
    if (type(trial_menu_cockpit_native_velocity_5000) is not bool
            or (trial_menu_cockpit_native_velocity_5000 and
                not (cockpit_flight and cockpit_radar_playback and company_motion
                     and company_hull_playback_index is None))):
        raise ValueError('private 5000 m/s trial requires automatic Linux menu cockpit flight')
    if trial_pve_target_index is not None:
        if not (menu_mode and getattr(args, 'base_game_only', False) and company_combat and company_motion
                and cockpit_radar_playback and company_hull_playback_index is None):
            raise ValueError('PvE trial target requires base-game Linux menu combat and automatic cockpit playback')
        same_process.validate_pve_target_index(trial_pve_target_index)
    if menu_mode and private_map_marker and not cockpit_radar_playback:
        raise ValueError('menu map marker requires automatic cockpit playback')
    if menu_mode and company_combat and not cockpit_radar_playback:
        raise ValueError('private menu Company combat requires automatic cockpit playback')
    if menu_mode and cockpit_radar_playback and (not company_motion or company_hull_playback_index is not None):
        raise ValueError('private menu cockpit playback requires Company motion and automatic pilot selection')
    if type(combat_capture) is not bool or (combat_capture and not player_mode):
        raise ValueError('combat capture requires a Company pilot')
    if type(company_motion) is not bool or (company_motion and not player_mode):
        raise ValueError('company motion requires player mode')
    if type(trial_motion_wake) is not bool or (trial_motion_wake and not company_motion):
        raise ValueError('movement wake requires Company motion')
    if getattr(args, 'trial_native_motion_wake', False) and not (menu_mode and company_motion):
        raise ValueError('native movement wake requires menu Company motion')
    if type(company_pvp_shield_burst) is not bool or (company_pvp_shield_burst and (
            not company_combat or not cockpit_radar_playback or company_hull_playback_index is not None)):
        raise ValueError('Company PvP shield burst requires Company combat and automatic cockpit playback')
    if type(company_combat) is not bool or (company_combat and not company_motion):
        raise ValueError('Company combat requires Company motion')
    if type(company_purchases) is not bool or (company_purchases and not player_mode):
        raise ValueError('Company purchases require player mode')
    if type(company_fleet_orders) is not bool or (company_fleet_orders and not company_purchases):
        raise ValueError('Company fleet orders require Company purchases')
    if type(company_sales) is not bool or (company_sales and not (company_trade_view and company_purchases)):
        raise ValueError('Company sales require Company purchases and trade view')
    if type(company_trade_view) is not bool or (company_trade_view and not company_purchases):
        raise ValueError('Company trade view requires Company purchases')
    if type(company_undock_test) is not bool or (company_undock_test and not company_purchases):
        raise ValueError('Company undock test requires Company purchases')
    observed_npc = validate_npc_observation(observed_npc, company_motion=company_motion,
                                            playback_index=company_hull_playback_index,
                                            cockpit_radar_playback=cockpit_radar_playback)
    validate_map_marker(private_map_marker, company_motion=company_motion, observed_npc=observed_npc)
    requested_pilot = None if menu_mode else getattr(args, 'company_ship_index', None)
    npc_sync_options = validate_npc_shield_sync(
        sync_npc_shield, shooter=sync_npc_shooter, base_game_only=getattr(args, 'base_game_only', False),
        pilot_index=requested_pilot,
        observed_npc=observed_npc, observe_npc_health=observe_npc_health,
        company_combat=company_combat, combat_capture=combat_capture,
        other_npc_trial=registered_npc_hold_trial or registered_npc_alignment_trial or registered_npc_local_measurement,
        other_shooter_trial=company_pvp_shield_burst or trial_motion_wake or company_undock_test)
    validate_measurement_trial(registered_npc_local_measurement, base_game_only=getattr(args, 'base_game_only', False),
                               observed_npc=observed_npc)
    if registered_npc_local_measurement and registered_npc_hold_trial:
        raise ValueError('NPC measurement requires a read-only radar observation')
    if type(registered_npc_alignment_trial) is not bool or (registered_npc_alignment_trial and not registered_npc_hold_trial):
        raise ValueError('NPC alignment trial requires its reversible hold')
    if type(registered_npc_hold_trial) is not bool or (registered_npc_hold_trial and
            (not getattr(args, 'base_game_only', False) or observed_npc != (943, 'MFQ-419'))):
        raise ValueError('NPC hold trial requires the vanilla MFQ-419 observation')
    validate_playback_index(company_hull_playback_index, company_motion=company_motion,
                            cockpit_radar_playback=cockpit_radar_playback)
    if type(private_radar_placement) is not bool or (private_radar_placement and
            (not player_mode or not company_motion or not cockpit_radar_playback or company_hull_playback_index is not None)):
        raise ValueError('private radar placement requires an admitted pilot and automatic cockpit observation')
    if type(cockpit_native_velocity) is not bool or (cockpit_native_velocity and
            (not player_mode or not company_motion or not cockpit_radar_playback or company_hull_playback_index is not None)):
        raise ValueError('private cockpit native velocity requires an admitted pilot and automatic cockpit observation')
    if type(cockpit_continuous_playback) is not bool or (cockpit_continuous_playback and
            (not company_motion or not cockpit_radar_playback or company_hull_playback_index is not None)):
        raise ValueError('Company continuous playback requires automatic cockpit playback')
    if type(flight_trail_trial) is not bool or (flight_trail_trial and not cockpit_continuous_playback):
        raise ValueError('Company flight trail requires automatic continuous cockpit playback')
    if player_mode and ((not menu_mode and not callable(select_ship))
                        or not callable(on_admitted) or playback_driver is not None):
        raise ValueError('player seat selection and admission callback required')
    if software_vulkan_icd is not None and (
        (not company_motion and not menu_mode) or args.keepalive_interval is None
        or not 0 < args.keepalive_interval <= 30
    ):
        raise ValueError('software Vulkan requires company motion and load keepalive')
    playback_scripts = native_playback.read_config(
        getattr(args, 'internal_saved_playback_config', None), args, playback_driver)
    if player_mode:
        out, game, auth, library, user, home, steam = validate_environment(
            args, player_mode=True, menu_mode=menu_mode)
        connection_settings = player_settings
        if playback_scripts is not None or args.archived_identity_fixture is not None:
            raise ValueError('fixture diagnostics unavailable in player mode')
        library_digest = None
    else:
        out, game, auth, library, user, home, steam = validate_environment(args)
        connection_settings = dict(server_host=args.host, server_port=args.port,
            server_fingerprint=args.fingerprint, file_slot=args.slot,
            shared_key=bytes.fromhex(stage_cli._read_secret_file(args.shared_key_file, 64)),
            file_token=stage_cli._read_secret_file(args.file_token_file, 32))
        library_digest = args.native_library_sha256
    case_options = {'base_game_only': True} if getattr(args, 'base_game_only', False) else {}
    if player_mode and args.timeout is None and software_vulkan_icd is None:
        config_home = Path(os.environ.get('XDG_CONFIG_HOME', ''))
        if not config_home.is_absolute():
            config_home = home / '.config'
        case_options.update(x4_profile.human_pilot_options(
            config_home / 'EgoSoft' / 'X4', source=getattr(args, 'graphics_config', None)))
    join_deadline = time.monotonic() + (MAX_NATIVE_BUDGET if args.timeout is None else args.timeout)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    result = dict(success=False, scope='one private Linux native client; cooperative load/control; no gameplay proof',
        exact_loaded_file_proven=False, admission_state='not_attempted', server_pause_confirmations=0,
        server_resume_confirmations=0, owned_cleanup_confirmed=False, archived_identity_fixture_installed=False)
    processes, lockbox, handlers, cleanup_errors, evidence_errors = [], [], {}, [], []
    participant = watch = target = ticket = playback = seat_watch = None
    company_source = company_client = purchase_source = fleet_source = combat_sender = health_bridge = None
    protected = {}
    resources_stopped = False
    cleanup_attempted = False
    result['phase'] = 'connect'
    stop_requested = False
    extension = None
    menu_context = ExitStack()

    def cancel(number, frame):
        nonlocal stop_requested
        if player_mode and number == signal.SIGINT and (menu_mode or result['phase'] == 'active'):
            stop_requested = True
        else:
            snapshot.cancel_capture(number, frame)

    try:
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            handlers[number] = signal.signal(number, cancel)
        if player_mode:
            result['phase'] = 'build_native_module'
            prebuilt_body = library
            library = out / 'x4lan_net.so'
            if prebuilt_body is not None:
                library.write_bytes(prebuilt_body)
            else:
                compile_net(shutil.which('cc'), library)
            library_digest = live.sha(library)
            result['phase'] = 'connect'
        else:
            download.create_owned_lock(user.pw_uid, user.pw_gid, lockbox)
        if menu_mode:
            from authority.multiplayer_menu import MultiplayerMenu

            menu_identity = None

            def check_owned_game():
                nonlocal menu_identity
                owner_process, started = processes[0]
                observed = download.game_identity(owner_process, started, game)
                if observed is None:
                    if menu_identity is not None:
                        raise RuntimeError('owned_x4_disappeared')
                    return None
                if menu_identity is not None and observed != menu_identity:
                    raise RuntimeError('owned_x4_changed')
                if menu_identity is None and steam is None:
                    from authority_recovered_loopback_server import GOG_EXE_SHA256
                    if live.sha(Path('/proc') / str(observed[0]) / 'exe') != GOG_EXE_SHA256:
                        raise RuntimeError('owned_x4_changed')
                menu_identity = observed
                image = (Path('/proc') / str(observed[0]) / 'exe').stat()
                return dict(pid=observed[0], start_ticks=observed[1], exe_dev=image.st_dev, exe_ino=image.st_ino)

            def owns_menu_peer(peer, port):
                try:
                    identity = check_owned_game() if processes else None
                    return identity is not None and socket_owner(peer, ('127.0.0.1', port), identity)
                except (OSError, RuntimeError, ValueError):
                    return False

            menu = menu_context.enter_context(MultiplayerMenu(menu_state, owns_menu_peer))
            if steam is None:
                case_options['steam'] = False
            case, profile, binds, lock = snapshot.prepare_case(out, game, home, **case_options)
            shutil.rmtree(case / 'extensions/x4_lan_lab')
            extension = case / 'extensions' / same_process.EXTENSION_ID
            shutil.copytree(ROOT / 'src/authority/extensions' / same_process.EXTENSION_ID, extension)
            (extension / 'native').mkdir(exist_ok=True)
            shutil.copyfile(library, extension / 'native/x4lan_net.so')
            same_process.prepare_overlay(extension, motion_enabled=company_motion, private_map_marker=private_map_marker,
                                         company_options=menu_company,
                                         cockpit_flight=cockpit_flight, cockpit_radar_playback=cockpit_radar_playback,
                                         combat_enabled=company_combat, cockpit_health_enabled=company_combat,
                                         private_radar_placement=private_radar_placement, **crossing)
            (extension / 'ui/controller_config.lua').write_text(
                'return {nonce="' + menu.nonce + '",port=' + str(menu.port)
                + ',native_session=true,save_path=' + load.lua_literal(str(profile / 'save')) + '}\n',
                encoding='ascii')
            content = profile / 'content.xml'
            content.write_text(content.read_text(encoding='utf-8').replace(
                'id="x4_lan_lab"', f'id="{same_process.EXTENSION_ID}"'), encoding='utf-8')
            command = snapshot.command_for(case, game, binds, lock, args.display, auth, user.pw_name, args.seed,
                                           steam=steam is not None)
            position = command.index('--die-with-parent')
            save_dir = str(profile / 'save')
            command[position:position] = ['--ro-bind', save_dir, save_dir]
            if software_vulkan_icd is not None:
                import authority_software_vulkan
                command = authority_software_vulkan.constrain(command, display=args.display,
                    authorization=auth, icd=software_vulkan_icd)
                authority_software_vulkan.verify(command, out / 'client-software-vulkan.log')
            else:
                command = command_with_private_lock(command, display=args.display, authorization=auth)
                command = interactive_player_command(command)
            command = command_with_private_session_bus(command)
            result['phase'] = 'menu'
            load.spawn_owned_gated(command, out / 'process.log', processes)
            from authority_linux_menu_sessions import serve_menu_sessions

            serve_menu_sessions(args, menu, extension, profile, out, processes[0][0],
                                check_owned_game, result, lambda: stop_requested,
                                on_admitted, motion_requested=company_motion, company_options=menu_company,
                                cockpit_radar_playback=cockpit_radar_playback, trial_motion_wake=trial_motion_wake,
                                combat_requested=company_combat, private_map_marker=private_map_marker,
                                cockpit_flight=cockpit_flight, private_radar_placement=private_radar_placement,
                                trial_native_velocity_5000=trial_menu_cockpit_native_velocity_5000,
                                trial_pve_target_index=trial_pve_target_index, **crossing)
            return result
        channel_options = {'motion_enabled': True} if company_motion else {}
        if company_combat:
            channel_options['combat_enabled'] = True

        connection = client_connection(**connection_settings, deadline=join_deadline,
            keepalive_interval=args.keepalive_interval, **channel_options)
        with connection as owner:
            try:
                case, profile, binds, lock = snapshot.prepare_case(out, game, home, **case_options)
                if any((profile/'save').iterdir()):
                    raise ValueError('private_save_directory_not_empty')
                result['phase'] = 'offer'
                bound = owner.request_offer()
                index = None
                if player_mode:
                    result['phase'] = 'choose_company_ship'
                    index = reserve_company_ship(owner, select_ship)
                    if npc_sync_options and index != requested_pilot:
                        raise ValueError('NPC shield sync requires the pilot selected for this trial')
                    validate_playback_index(company_hull_playback_index,
                                            company_motion=company_motion, own_index=index)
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
                result['phase'] = 'download'
                target = profile/'save'/snapshot.SLOT
                stage_offered_save(owner, out/'download', target)
                ticket = ticket_for(bound)
                process_identity = None
                next_context_check = 0

                def guard(*, full=False):
                    nonlocal process_identity, next_context_check
                    now = time.monotonic()
                    if participant.deadline is not None and now >= participant.deadline:
                        raise TimeoutError('native_client_deadline')
                    owner_process, started = processes[0]
                    if owner_process.poll() is not None:
                        raise RuntimeError('owned_launcher_stopped')
                    if full or now >= next_context_check:
                        observed = download.game_identity(owner_process, started, game)
                        if observed is not None:
                            if process_identity is not None and observed != process_identity:
                                raise RuntimeError('owned_x4_changed')
                            process_identity = observed
                            image = (Path('/proc')/str(observed[0])/'exe').stat()
                            participant.process = dict(pid=observed[0], start_ticks=observed[1],
                                exe_dev=image.st_dev, exe_ino=image.st_ino)
                        elif process_identity is not None:
                            raise RuntimeError('owned_x4_disappeared')
                        if live.steam_identity(home, user.pw_uid) != steam:
                            raise RuntimeError('steam_identity_changed')
                        next_context_check = now+.5
                    if full and any(live.sha(path) != digest for path, digest in protected.items()):
                        raise ValueError('protected_configuration_changed')
                    return True

                result['phase'] = 'prepare'
                participant = NativeParticipant(owner, join_deadline, guard,
                    keepalive_interval=args.keepalive_interval)
                participant.server_library = library
                fixture_path = None
                config = download.install_probe(case, profile, ticket)
                participant.install(case, include_identity=False)
                marked.install_marked_load_probe(case)
                lab = case/'extensions/x4_lan_lab'
                if args.expected_content_sha256 is not None and live.sha(profile/'content.xml') != args.expected_content_sha256:
                    raise ValueError('private_content_configuration_differs')
                if args.archived_identity_fixture is not None:
                    fixture_bytes = marked.file_evidence._read_regular(args.archived_identity_fixture, 65536, collect=True)[2]
                    if hashlib.sha256(fixture_bytes).hexdigest() != args.archived_identity_fixture_sha256:
                        raise ValueError('archived_fixture_differs')
                    fixture_path = lab/'md/authority_identity_fixture.xml'
                    with fixture_path.open('xb') as output:
                        output.write(fixture_bytes)
                    result['archived_identity_fixture_installed'] = True
                if playback_scripts is not None:
                    playback = native_playback.install(case, profile, bound, ticket, participant,
                        playback_scripts, playback_driver, join_deadline, out)
                    participant.playback = playback
                paths = [config, lab/'ui.xml', profile/'content.xml', profile/'config.xml',
                    lab/'md/authority_checkpoint_marker.xml', lab/'ui/authority_checkpoint_marker_probe.lua',
                    *participant.protected(case)]
                paths += [lab/'ui'/name for name in
                    ('client_load_barrier.lua', 'x4_client_load_engine.lua', 'authority_download_load_probe.lua')]
                if player_mode:
                    source_options = dict(software_rendered=software_vulkan_icd is not None)
                    if combat_capture:
                        source_options['combat_capture'] = True
                    if company_combat:
                        source_options['company_combat'] = True
                        if company_pvp_shield_burst:
                            source_options['company_pvp_shield_burst'] = True
                    if company_motion:
                        company_source = CompanyMotionSource(
                            playback_index=company_hull_playback_index, observed_npc=observed_npc,
                            observe_npc_health=observe_npc_health,
                            cockpit_radar_playback=cockpit_radar_playback,
                            cockpit_continuous_playback=cockpit_continuous_playback,
                            flight_trail_trial=flight_trail_trial,
                            cockpit_native_velocity=cockpit_native_velocity,
                            private_radar_placement=private_radar_placement,
                            private_map_marker=private_map_marker,
                            registered_npc_hold_trial=registered_npc_hold_trial,
                            registered_npc_alignment_trial=registered_npc_alignment_trial,
                            registered_npc_local_measurement=registered_npc_local_measurement,
                            **npc_sync_options)
                        source_options['company_motion'] = company_source
                    if company_purchases:
                        sale_options = {'sales': True} if company_sales else {}
                        purchase_source = CompanyPurchaseSource(expected_epoch=purchase_epoch,
                            server_fingerprint=connection_settings['server_fingerprint'], undock=company_undock_test,
                            trade_view=company_trade_view, **sale_options)
                        source_options['company_purchase'] = purchase_source
                    if company_fleet_orders:
                        from authority.company_fleet_source import CompanyFleetSource

                        fleet_source = CompanyFleetSource(version=owner._company_fleet_order_version)
                        source_options['company_fleet'] = fleet_source
                    seat_paths, seat_watch = company_seat.install(case, profile, bound, target, index,
                        owner.poll, **source_options)
                    paths.extend(seat_paths)
                if fixture_path is not None:
                    paths.append(fixture_path)
                if playback is not None:
                    paths.extend(playback.paths)
                protected = {path: live.sha(path) for path in paths}
                if live.sha(lab/'native/x4lan_net.so') != library_digest:
                    raise ValueError('native_library_copy_changed')
                command = load.readonly_save_command(case, game, binds, lock,
                    args.display, auth, user.pw_name, args.seed, target)
                if software_vulkan_icd is not None:
                    import authority_software_vulkan
                    command = authority_software_vulkan.constrain(command, display=args.display,
                        authorization=auth, icd=software_vulkan_icd)
                    authority_software_vulkan.verify(command, out/'client-software-vulkan.log')
                if player_mode:
                    command = command_with_private_lock(command, display=args.display, authorization=auth)
                    command = command_with_private_session_bus(command)
                position = command.index('--die-with-parent')
                for path in protected:
                    command[position:position] = ['--ro-bind', str(path), str(path)]
                    position += 3
                # The existing signal-fenced helper registers ownership before gate release.
                result['phase'] = 'launch'
                load.spawn_owned_gated(command, out/'process.log', processes)
                watch = seat_watch if seat_watch is not None else download.ReceiptWatch(
                    profile/'engine-output.log', ticket)

                def verify_loaded():
                    guard(full=True)
                    if process_identity is None or live.sha(target) != ticket['sha256']:
                        raise ValueError('owned_loaded_state_unconfirmed')

                registry_check = None
                if seat_watch is not None:
                    registry_check = seat_watch.verify
                    participant.seat_watch = seat_watch
                elif playback is not None:
                    registry_check = playback.verify_registry
                purchase_options = {}
                if purchase_source is not None:
                    def validate_purchase_peer(peer):
                        guard()
                        return participant.process is not None and socket_owner(
                            peer, purchase_source.socket.getsockname(), participant.process)

                    purchase_source.bind_validator(validate_purchase_peer)
                    purchase_options = purchase_source.control_callbacks(owner)
                if fleet_source is not None:
                    def validate_fleet_peer(peer):
                        guard()
                        return participant.process is not None and socket_owner(
                            peer, fleet_source.socket.getsockname(), participant.process)

                    fleet_source.bind_validator(validate_fleet_peer)
                    purchase_options['company_fleet_exchange'] = fleet_source.exchange
                observe_and_activate(owner, participant, watch, ticket, bound.marker,
                    guard, verify_loaded, result, registry_check=registry_check,
                    motion_consumer=(playback_driver.accept_motion
                        if type(playback_driver) is native_playback.LiveSourceInput else None),
                    play_until_exit=player_mode and args.timeout is None, **purchase_options)
                if player_mode:
                    result['reserved_company_ship_index'] = index
                    result['company_seat_at_admission'] = seat_watch.seat_at_admission
                    if combat_capture:
                        result['combat_capture'] = capture_binding(
                            bound.offer.checkpoint_id, bound.offer.sha256, seat_watch.registry_epoch, index)
                    if seat_watch.seat_status == 'controlled':
                        result['controlled_company_ship_index'] = index
                    if company_source is not None:
                        from authority.company_motion_reconnect import ReconnectingCompanyMotionClient

                        def validate_peer(peer):
                            guard(full=True)
                            return participant.process is not None and socket_owner(
                                peer, company_source.socket.getsockname(), participant.process)

                        def start_combat_sender():
                            from authority.company_combat_source import CompanyCombatSender

                            guard(full=True)
                            target = dict(npc_shield_target=NPC_INDEX, sync_npc_shooter=True) if sync_npc_shooter else {}
                            return CompanyCombatSender(seat_watch.path, owner.combat_port, credential,
                                epoch=seat_watch.registry_epoch, index=index, log_identity=seat_watch.log_identity,
                                health_bridge=health_bridge, pvp_shield_burst=company_pvp_shield_burst or sync_npc_shooter,
                                **target)

                        credential = owner.ship_motion_credential
                        motion_options = {}
                        if sync_npc_shooter:
                            # Bind the receipt reader before the first NPC health snapshot.
                            combat_sender = start_combat_sender()
                            motion_options['npc_shooter'] = combat_sender
                        elif company_combat:
                            health_bridge = company_source.bind_cockpit_health(credential)
                            motion_options['on_clock'] = health_bridge.on_clock
                        company_client = ReconnectingCompanyMotionClient.observing(owner.motion_port,
                            credential, company_source, validate_peer, **motion_options)
                        if company_combat and not sync_npc_shooter:
                            combat_sender = start_combat_sender()
                    on_admitted(index)
                    result['session_end'] = poll_player(owner, processes[0][0], guard,
                        participant.deadline, lambda: stop_requested, result=result, company_client=company_client,
                        seat_watch=seat_watch, trial_motion_wake=trial_motion_wake)
                    if seat_watch.seat_status == 'controlled':
                        result['controlled_company_ship_index'] = index
                    result['company_seat_status'] = seat_watch.seat_status
                else:
                    active_until = time.monotonic()+args.active_seconds
                    if active_until >= join_deadline:
                        raise TimeoutError('insufficient_active_budget')
                    while time.monotonic() < active_until:
                        guard()
                        owner.poll(.1)
                        if playback is not None:
                            if playback.thread is None and participant.confirmations['resume']:
                                guard(full=True)
                                playback.start(participant.process, protected)
                            playback.poll()
                    guard(full=True)
                if playback is not None:
                    result['playback'] = playback.finish()
                result.update(server_pause_confirmations=participant.confirmations['pause'],
                              server_resume_confirmations=participant.confirmations['resume'])
                if not sum(participant.confirmations.values()):
                    raise RuntimeError('no_server_control_confirmed')
                result['success'] = True
            except BaseException:
                result['failure_phase'] = result['phase']
                raise
            finally:
                result['phase'] = 'cleanup'
                if player_mode and processes and not stop_requested:
                    record_launcher_returncode(processes[0][0], result)
                # Native ownership is fenced before owner/tunnel/thread release.
                for number in handlers:
                    signal.signal(number, signal.SIG_IGN)
                if combat_sender is not None:
                    try:
                        result['company_combat'] = combat_sender.close()
                    except BaseException:
                        cleanup_errors.append('company_combat_sender_cleanup_failed')
                if health_bridge is not None:
                    result['company_cockpit_health'] = health_bridge.stats()
                if company_client is not None:
                    try:
                        company_client.close()
                        result['company_motion'] = company_client.stats()
                        result['company_observer'] = company_source.observer_stats()
                        if company_client.failure is not None:
                            result['company_motion_failure'] = company_client.failure
                    except BaseException:
                        cleanup_errors.append('company_motion_client_cleanup_failed')
                if company_source is not None:
                    try:
                        company_source.close()
                    except BaseException:
                        cleanup_errors.append('company_motion_source_cleanup_failed')
                if purchase_source is not None:
                    try:
                        purchase_source.close()
                    except OSError:
                        cleanup_errors.append('company_purchase_source_cleanup_failed')
                if fleet_source is not None:
                    try:
                        fleet_source.close()
                    except OSError:
                        cleanup_errors.append('Company fleet order source cleanup failed')
                resources_stopped = download.stop_owned_resources([], processes, result, cleanup_errors)
                cleanup_attempted = True
                if watch is not None and ticket is not None:
                    try:
                        watch.poll()
                        verify_receipts(watch.path, ticket, bound.marker)
                        if seat_watch is not None:
                            seat_watch.verify()
                            if result['success'] and seat_watch.seat_status == 'controlled':
                                result['controlled_company_ship_index'] = index
                        if playback is not None:
                            playback.verify_registry()
                            playback.records()
                        result['final_native_evidence_valid'] = True
                    except BaseException:
                        result['success'] = False
                        result['final_native_evidence_valid'] = False
                        evidence_errors.append('final_native_evidence_invalid')
                    # A failed observation does not establish a live resource.
                    # Input integrity remains a separate release precondition
                    # and must still be checked when receipt validation fails.
                    try:
                        if live.sha(target) != ticket['sha256'] or any(
                                live.sha(path) != digest for path, digest in protected.items()):
                            raise ValueError('final_native_evidence_changed')
                    except BaseException:
                        result['success'] = False
                        cleanup_errors.append('final_native_inputs_invalid')
                if playback is not None:
                    try:
                        playback.close(native_stopped=resources_stopped)
                    except BaseException:
                        cleanup_errors.append('playback_cleanup_failed')
                    result['playback'] = dict(playback.evidence)
                    # Joining can reveal a late worker/producer failure after
                    # finish(). Keep it distinct from successful resource cleanup.
                    if getattr(playback, 'failure', None) is not None:
                        evidence_errors.append('playback_failed')
                if participant is not None:
                    result.update(server_pause_confirmations=participant.confirmations['pause'],
                                  server_resume_confirmations=participant.confirmations['resume'])
                    try:
                        participant.close()
                        if resources_stopped:
                            participant.redact()
                    except BaseException:
                        cleanup_errors.append('participant_cleanup_failed')
    except (Exception, KeyboardInterrupt) as error:
        result.setdefault('failure_phase', result['phase'])
        error_type = next((kind.__name__ for kind in (KeyboardInterrupt, TimeoutError, ValueError, OSError, RuntimeError)
                           if isinstance(error, kind)), 'other_failure')
        result.update(success=False, error_class='native_client_failed', error_type=error_type,
                      error_code=error_code(error))
        if isinstance(error, CheckpointLoadRefused):
            result['error_message'] = str(error)
        if any(note.endswith('cleanup_failed') for note in getattr(error, '__notes__', ())):
            cleanup_errors.append('client_connection_cleanup_failed')
        if error.args in (('client_cleanup_failed',), ('tls_cleanup_failed',)):
            cleanup_errors.append('client_connection_cleanup_failed')
    finally:
        try:
            for number in handlers:
                signal.signal(number, signal.SIG_IGN)
            if menu_mode:
                if processes and not stop_requested:
                    record_launcher_returncode(processes[0][0], result)
                try:
                    menu_context.close()
                    if extension is not None:
                        same_process.clear_session(extension)
                except (OSError, ValueError):
                    cleanup_errors.append('menu_cleanup_failed')
            if release_private_display is not None:
                try:
                    stop_private_display(processes, release_private_display)
                except (OSError, RuntimeError, subprocess.SubprocessError):
                    cleanup_errors.append('private_display_cleanup_failed')
            if not cleanup_attempted:
                resources_stopped = download.stop_owned_resources([], processes, result, cleanup_errors)
            if steam is not None:
                try:
                    if live.steam_identity(home, user.pw_uid) != steam:
                        cleanup_errors.append('steam_identity_changed')
                except BaseException:
                    cleanup_errors.append('steam_identity_unavailable')
            if lockbox:
                download.finish_owned_lock(*lockbox[0], resources_stopped and not cleanup_errors, cleanup_errors)
            if evidence_errors:
                result.update(success=False, evidence_errors=evidence_errors)
            if cleanup_errors:
                result.update(success=False, cleanup_errors=cleanup_errors)
            result['phase'] = 'finished'
            (out/'result.json').write_text(json.dumps(result, indent=2)+'\n')
        finally:
            for number, handler in handlers.items():
                signal.signal(number, handler)

    return result


def poll_player(owner, process, guard, deadline, stop_requested, *, result, company_client=None, seat_watch=None,
                trial_motion_wake=False):
    """Serve the admitted client until its own game exits or the user leaves."""
    next_seat_check = 0
    while deadline is None or time.monotonic() < deadline:
        if stop_requested():
            return 'user_left'
        if record_launcher_returncode(process, result) == 0:
            return 'game_closed'
        try:
            guard()
        except (OSError, RuntimeError) as error:
            if record_launcher_returncode(process, result, error=error) == 0:
                return 'game_closed'
            raise
        if trial_motion_wake and company_client is not None:
            owner.poll(.1, wake_reader=company_client.wake_reader)
        else:
            owner.poll(.1)
        if seat_watch is not None and seat_watch.seat_status == 'aboard' and time.monotonic() >= next_seat_check:
            seat_watch.poll()
            next_seat_check = time.monotonic() + .25
        if company_client is not None:
            company_client.poll()
    return 'session_limit'


def main(argv=None, *, playback_driver=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--internal-native-client', action='store_true')
    for name in ('game', 'out', 'shared-key-file', 'file-token-file', 'native-library'):
        parser.add_argument('--'+name, required=True, type=Path)
    for name in ('display', 'host', 'fingerprint', 'native-library-sha256'):
        parser.add_argument('--'+name, required=True)
    parser.add_argument('--port', required=True, type=int)
    parser.add_argument('--slot', required=True, type=int)
    parser.add_argument('--timeout', type=float, default=600)
    parser.add_argument('--active-seconds', type=float, default=60)
    parser.add_argument('--keepalive-interval', type=float)
    parser.add_argument('--seed', type=int, default=276944566)
    parser.add_argument('--archived-identity-fixture', type=Path)
    parser.add_argument('--archived-identity-fixture-sha256')
    parser.add_argument('--expected-content-sha256')
    parser.add_argument('--internal-saved-playback-config', type=Path)
    try:
        result = run(parser.parse_args(argv), playback_driver=playback_driver)
    except (Exception, KeyboardInterrupt):
        result = dict(success=False, error_class='native_client_refused', exact_loaded_file_proven=False)
    print(json.dumps(result))
    return 0 if result['success'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
