"""Start one recovered authority server on a private software-rendered display."""
import argparse
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import pwd
import secrets
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile

import authority_container_history as history
import authority_provider_container as container
import authority_recovered_loopback_server as supervisor
from authority_software_vulkan import PROVIDER_RENDER_SIZE, add_renderer_options, display_namespace, verify
from linux_gate_live import lavapipe_icd


def authorize(tool, path, hostname, display, cookie):
    subprocess.run([tool, '-q', '-f', str(path)], text=True,
                   input=f'add {hostname}/unix{display} MIT-MAGIC-COOKIE-1 {cookie}\n',
                   capture_output=True, timeout=5, check=True)


@contextmanager
def private_display(xvfb, xauth, xdpyinfo, *, container_runtime=False):
    if container_runtime:
        socket_directory = Path('/tmp/.X11-unix')
        socket_directory.mkdir(mode=0o1777, exist_ok=True)
        if socket_directory.is_symlink() or not socket_directory.is_dir():
            raise ValueError('invalid private X11 socket directory')
    with tempfile.TemporaryDirectory(prefix='x4-authority-display-',
                                     dir='/tmp' if container_runtime else None) as directory:
        authorization = Path(directory) / 'authority'
        authorization.touch(mode=0o600, exist_ok=False)
        cookie = secrets.token_hex(16)
        hostname = socket.gethostname() if container_runtime else 'x4-private-' + secrets.token_hex(8)
        # Xvfb loads the cookie regardless of the record's display number.
        # The local-family entry for the allocated display is added below.
        authorize(xauth, authorization, hostname, ':9999', cookie)
        readiness_reader, readiness_writer = os.pipe()
        process = None
        try:
            try:
                width, height = PROVIDER_RENDER_SIZE
                with (Path(directory) / 'xvfb.log').open('wb') as log:
                    process = subprocess.Popen(
                        [xvfb, '-displayfd', str(readiness_writer), '-screen', '0', f'{width}x{height}x24',
                         '-nolisten', 'tcp', '-noreset', '-auth', str(authorization)],
                        stdin=subprocess.DEVNULL, stdout=log, stderr=log, pass_fds=(readiness_writer,),
                        start_new_session=True)
            finally:
                os.close(readiness_writer)
            if not select.select([readiness_reader], [], [], 10)[0]:
                raise RuntimeError('Xvfb did not allocate a display')
            number = os.read(readiness_reader, 16).strip()
            if not number.isdigit() or process.poll() is not None:
                raise RuntimeError('Xvfb failed to initialize')
            display = ':' + number.decode('ascii')
            authorize(xauth, authorization, hostname, display, cookie)
            environment = dict(os.environ, DISPLAY=display, XAUTHORITY=str(authorization))
            if container_runtime:
                environment = {'PATH': '/usr/bin:/bin', 'DISPLAY': display, 'XAUTHORITY': str(authorization)}
                probe = [xdpyinfo]
            else:
                probe = ['bwrap', '--ro-bind', '/', '/', *display_namespace(hostname), '--', xdpyinfo]
            subprocess.run(probe, env=environment, capture_output=True, check=True, timeout=5)
            # Reject a display that also accepts clients without the private cookie.
            environment['XAUTHORITY'] = str(authorization.parent / 'missing')
            if subprocess.run(probe, env=environment, capture_output=True, timeout=5).returncode == 0:
                raise RuntimeError('Xvfb accepts connections without the private cookie')
            yield display, authorization, hostname
        finally:
            try:
                if process is not None and process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
            finally:
                os.close(readiness_reader)


@contextmanager
def _display_environment(display, authorization):
    overrides = {'DISPLAY': display, 'XAUTHORITY': str(authorization)}
    previous = {name: os.environ.get(name) for name in overrides}
    try:
        os.environ.update(overrides)
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def check_rendering(xvfb, xauth, xdpyinfo, icd):
    """Probe the private X11 and CPU renderer as the provider user."""
    with private_display(xvfb, xauth, xdpyinfo) as (display, authorization, hostname):
        socket = Path('/tmp/.X11-unix') / ('X' + display[1:])
        namespace = [
            shutil.which('bwrap'), '--die-with-parent', '--ro-bind', '/', '/',
            '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp',
            '--ro-bind', str(socket), str(socket),
            '--ro-bind', str(authorization), str(authorization),
            *display_namespace(hostname), '--clearenv', '--setenv', 'HOME', '/tmp',
            '--setenv', 'DISPLAY', display, '--setenv', 'XAUTHORITY', str(authorization),
            '--setenv', 'VK_DRIVER_FILES', str(icd), '--setenv', 'VK_ICD_FILENAMES', str(icd),
            '--',
        ]
        connection = subprocess.run([*namespace, xdpyinfo], capture_output=True, timeout=10)
        if connection.returncode:
            detail = connection.stderr.decode(errors='replace').strip()[:400]
            raise RuntimeError(f'private X11 probe failed inside Bubblewrap: {detail}')
        verify(namespace)


def check_preflight(game, *, container_runtime=False):
    """Check installed prerequisites without opening a display or world."""
    game = game.resolve(strict=True)
    live = supervisor.live
    installation = supervisor.verify_provider_installation(game)
    prebuilt = supervisor.read_prebuilt(supervisor.ROOT, require_compiler_if_missing=not container_runtime)
    if container_runtime:
        container.verify_provider(game, installation, prebuilt)
    if live.x4_executables():
        raise ValueError('another X4 process is running')
    if installation['distribution'] == 'steam':
        user = pwd.getpwuid(os.geteuid())
        live.steam_identity(Path(user.pw_dir), user.pw_uid)
    return installation


@contextmanager
def provider_paths(args):
    """Keep the per-world lock from source selection through final supervisor cleanup."""
    if args.world_directory is None:
        yield args.store, args.out
        return

    state = supervisor.load.local_directory(args.world_directory)
    seed_store = supervisor.load.local_directory(args.store)
    source = seed_store.parent
    if seed_store.name != 'checkpoints' or state.is_relative_to(source) or source.is_relative_to(state):
        raise ValueError('use separate world and seed directories with --store pointing to checkpoints')
    descriptor = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(descriptor)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError('world directory must be private to the provider user')
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError('another provider owns this world directory') from error
        if not os.path.samestat(info, state.lstat()):
            raise ValueError('world directory changed while acquiring the lock')
        if set(os.listdir(descriptor)) - {'runs', history.CURSOR}:
            raise ValueError('use a dedicated world directory with no unrelated files')
        runs = state / 'runs'
        selected, run = history.native_successor(source, runs)
        if not args.preflight:
            runs.mkdir(mode=0o700, exist_ok=True)
            history.reserve_run(runs, run)
        yield selected / 'checkpoints', run / 'world'
    finally:
        os.close(descriptor)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--game', type=Path, required=True, help='directory containing pinned Linux X4')
    parser.add_argument('--store', type=Path, required=True, help='verified recovery source under .local')
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument('--out', type=Path, help='fresh output directory under .local')
    destination.add_argument('--world-directory', type=Path,
                             help='private directory under .local for automatic native restarts')
    parser.add_argument('--xvfb', help='Xvfb executable; defaults to PATH')
    parser.add_argument('--vulkan-icd', type=Path, help='Mesa lavapipe ICD; defaults to system detection')
    parser.add_argument('--timeout', type=float, default=3600, help='run duration in seconds, or startup timeout with --persistent')
    parser.add_argument('--container-runtime', action='store_true',
                        help='use a validated unprivileged OCI container for native Linux GOG')
    parser.add_argument('--preflight', action='store_true',
                        help='check installed prerequisites and private rendering without launching the game')
    add_renderer_options(parser)
    parser.add_argument('--provider-time-witness', action='store_true',
                        help='log paired native game and host-monotonic times while running')
    parser.add_argument('--persistent', action='store_true',
                        help='keep accepting pilots after the last one leaves, until the operator stops the server')
    parser.add_argument('--company-motion', action='store_true',
                        help='enable the pinned movement channel and require company ship selection; TLS flags required')
    parser.add_argument('--trial-provider-motion-wake', action='store_true',
                        help='privately wake the provider on bounded, bound Company movement input')
    parser.add_argument('--trace-motion-transport', action='store_true',
                        help='record bounded per-sample relay timing in the private provider result')
    parser.add_argument('--trial-independent-ship-receipts', action='store_true',
                        help='negotiate up to three independent ship receipts on the Company motion channel')
    parser.add_argument('--company-pvp-shield-burst', action='store_true',
                        help='internal trial: attribute a bounded series of observed PvP shield debits after a direct Bolt hit')
    parser.add_argument('--company-combat', action='store_true',
                        help='accept confirmed primary-gun hits on a dedicated TLS channel; requires Company movement')
    parser.add_argument('--trial-provider-damage-wake', action='store_true',
                        help='wake the server control loop when X4 replies to a pending impact')
    parser.add_argument('--trial-provider-combat-wake', action='store_true',
                        help='schedule the next control poll within 16 ms of input on a bound combat stream')
    parser.add_argument('--trial-ordered-gun-hits', action='store_true',
                        help='enable Company combat and apply one pilot frame of gun hits in a single X4 update')
    parser.add_argument('--trial-npc-health', action='store_true',
                        help='attach a read-only health sample to visible registered NPC motion')
    parser.add_argument('--trial-npc-shield-salvo', action='store_true',
                        help='test stock Bolt shield salvos from one pilot against the observed registered NPC')
    parser.add_argument('--trial-shared-npc-salvos', action='store_true',
                        help='keep separate hit sequences for the two test pilots firing on MFQ-419')
    parser.add_argument('--trial-paired-shield-salvos', action='store_true',
                        help='combine a direct Bolt hit and its same-target shield debits in a two-pilot trial')
    parser.add_argument('--trial-opposite-directs', action='store_true',
                        help='test two already queued reciprocal direct Bolt hits in one X4 update')
    parser.add_argument('--trial-opposite-bursts', action='store_true',
                        help='test two queued reciprocal shield groups in one X4 update')
    parser.add_argument('--trial-shield-preview', action='store_true',
                        help='allow opted-in victims to preview a shield debit in the protected two-pilot trial')
    parser.add_argument('--trial-damage-readback-time', action='store_true',
                        help='time PvP cockpit updates from the verified native health read')
    parser.add_argument('--trial-registered-npc-measurement', action='store_true',
                        help='receive bounded read-only cockpit measurements for the private MFQ-419 trial')
    parser.add_argument('--observe-registered-npc', nargs=2, metavar=('INDEX', 'SHIP_CODE'),
                        help='enable one read-only registered NPC sample stream during an internal run')
    parser.add_argument('--company-purchases', action='store_true',
                        help='enable Company purchases and require company ship selection and pinned TLS')
    parser.add_argument('--company-fleet-orders', action='store_true',
                        help='enable stock orders for eligible Company fleet ships')
    parser.add_argument('--company-sales', action='store_true',
                        help='enable stock Company sales over the authenticated market connection')
    parser.add_argument('--company-undock-test', action='store_true',
                        help='allow one witnessed Company departure after an admitted purchase')
    parser.add_argument('--trial-saved-berth-undock', action='store_true',
                        help='also check a saved berth for a prior confirmed trade before native departure')
    parser.add_argument('--require-company-ship', action='store_true',
                        help='require every player to select an available company ship; enables full registry checks')
    parser.add_argument('--trial-company-map', action='store_true',
                        help='share known sectors and stations with opted-in cockpit clients')
    parser.add_argument('--trial-four-pilot-roster', action='store_true',
                        help='offer only the four starting Pulsars in the private playtest world')
    parser.add_argument('--base-game-only', action='store_true',
                        help='exclude official DLC from the private game view and profile')
    parser.add_argument('--bootstrap-registry-snapshot', action='store_true',
                        help='capture a format-3 snapshot from a clean ready-registry source')
    parser.add_argument('--registry-status', action='store_true', help='verify saved registry status')
    parser.add_argument('--trial-coalesced-return', action='store_true',
                        help='accept evidence of a sector visit between two delivered pilot positions')
    parser.add_argument('--flight-trail-trial', action='store_true',
                        help='enable negotiation of short flight histories on the Company motion channel')
    parser.add_argument('--trial-radar-pilot-placement', action='store_true',
                        help='use a fresh in-range pilot sample for experimental radar placement after a sector change')
    parser.add_argument('--trial-live-pilot-radar', action='store_true',
                        help='use two live pilot tracks for first contact during a pending sector transfer')
    parser.add_argument('--radar-contact-trial', action='store_true',
                        help='answer private cockpit radar queries during live ship position confirmation')
    parser.add_argument('--require-registry-snapshot', action='store_true',
                        help='require and verify format-3 saved registry snapshots')
    parser.add_argument('--trial-company-attitude', action='store_true',
                        help='apply ship orientation during live Company ship position updates')
    parser.add_argument('--trial-stationary-pose-successor', action='store_true',
                        help='allow a fresh unchanged standstill sample after a slow native position check')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--company-shuttle-pair', choices=('prepare', 'verify'),
                      help='prepare or cold-check two fully equipped Company shuttles on a private copy')
    mode.add_argument('--park-server-avatar', choices=('prepare', 'verify'),
                      help='prepare or verify the parked avatar on the isolated two-ship fixture')
    mode.add_argument('--company-pose-trial', '--company-ship-positions', action='store_true',
                      help='apply authenticated flight samples to the reserved Company ships')
    mode.add_argument('--verify-company-pose', action='store_true',
                      help='cold-check the saved company pose in an isolated run with no clients')
    mode.add_argument('--company-trade-trial', choices=('buy', 'six-unit', 'inspect'),
                        help='isolated two-ship stock trade experiment')
    mode.add_argument('--company-cockpit-purchase', type=Path, metavar='RESULT_JSON',
                      help='run the private provider with a recorded native cockpit purchase')
    tls = parser.add_argument_group('optional TLS gateway')
    tls.add_argument('--tls-bind', help='IPv4 address for the TLS listener')
    tls.add_argument('--tls-port', type=int, help='TLS listener port; 0 selects an available port')
    tls.add_argument('--tls-advertise', help='client-reachable IPv4 address or DNS name')
    tls.add_argument('--tls-advertise-port', type=int, help='client-reachable port, if different')
    tls.add_argument('--tls-certificate', type=Path, help='PEM server certificate')
    tls.add_argument('--tls-private-key', type=Path, help='PEM server private key')
    tls.add_argument('--tls-shared-key-file', type=Path, help='private file containing the shared key')
    tls.add_argument('--no-tls-connection-file', action='store_true',
                     help='serve TLS without publishing the legacy per-run invitation')
    args = parser.parse_args(argv)
    if args.world_directory is not None:
        if args.container_runtime or args.registry_status or not args.persistent:
            parser.error('--world-directory requires a native --persistent server without --registry-status')
        args.require_registry_snapshot = True
    server_flags = []
    for flag in ('bind', 'port', 'advertise', 'advertise-port', 'certificate',
                 'private-key', 'shared-key-file'):
        value = getattr(args, 'tls_' + flag.replace('-', '_'))
        if value is not None:
            server_flags.extend(('--tls-' + flag, str(value)))
    if args.no_tls_connection_file:
        if not server_flags:
            parser.error('--no-tls-connection-file requires TLS')
        server_flags.append('--no-tls-connection-file')
    if args.company_fleet_orders and (not args.company_purchases or not server_flags):
        parser.error('--company-fleet-orders requires --company-purchases and pinned TLS')
    if args.company_sales and (not args.company_purchases or not server_flags):
        parser.error('--company-sales requires --company-purchases and pinned TLS')
    if args.company_undock_test and (not args.company_purchases or not server_flags):
        parser.error('--company-undock-test requires --company-purchases and pinned TLS')
    if args.trial_saved_berth_undock and not args.company_undock_test:
        parser.error('--trial-saved-berth-undock requires --company-undock-test')
    if args.trial_registered_npc_measurement:
        if args.observe_registered_npc != ['943', 'MFQ-419']:
            parser.error('--trial-registered-npc-measurement requires --observe-registered-npc 943 MFQ-419')
    company_motion = args.company_motion or args.company_pose_trial
    if args.trial_provider_motion_wake and not company_motion:
        parser.error('--trial-provider-motion-wake requires --company-motion or --company-ship-positions')
    if args.trace_motion_transport and not company_motion:
        parser.error('--trace-motion-transport requires --company-motion or --company-ship-positions')
    if args.trial_coalesced_return and not company_motion:
        parser.error('--trial-coalesced-return requires --company-motion or --company-ship-positions')
    if args.trial_independent_ship_receipts and not company_motion:
        parser.error('--trial-independent-ship-receipts requires --company-motion or --company-ship-positions')
    if args.observe_registered_npc is not None:
        if not (company_motion and args.base_game_only and server_flags):
            parser.error('--observe-registered-npc requires Company movement, --base-game-only and pinned TLS')
        server_flags.extend(('--observe-registered-npc', *args.observe_registered_npc))
    if args.trial_registered_npc_measurement:
        server_flags.append('--trial-registered-npc-measurement')
    if server_flags or args.require_company_ship or args.company_motion or args.company_purchases:
        if args.company_shuttle_pair:
            parser.error('--company-shuttle-pair uses an isolated fixture with no TLS or Company hosting options')
        if args.park_server_avatar:
            parser.error('--park-server-avatar uses an isolated fixture with no TLS or Company hosting options')
        if args.verify_company_pose:
            parser.error('--verify-company-pose uses an isolated fixture with no TLS or Company hosting options')
    if args.flight_trail_trial and not company_motion:
        parser.error('--flight-trail-trial requires --company-motion or --company-ship-positions')
    if args.trial_company_attitude and not args.company_pose_trial:
        parser.error('--trial-company-attitude requires --company-ship-positions')
    if args.trial_stationary_pose_successor and not args.company_pose_trial:
        parser.error('--trial-stationary-pose-successor requires --company-ship-positions')
    if args.trial_radar_pilot_placement and not args.radar_contact_trial:
        parser.error('--trial-radar-pilot-placement requires --radar-contact-trial')
    if args.trial_live_pilot_radar and not args.trial_radar_pilot_placement:
        parser.error('--trial-live-pilot-radar requires --trial-radar-pilot-placement')
    if args.radar_contact_trial and not args.company_pose_trial:
        parser.error('--radar-contact-trial requires --company-ship-positions')
    if args.trial_company_map and not args.company_pose_trial:
        parser.error('--trial-company-map requires --company-ship-positions')
    company_combat = args.company_combat or args.trial_ordered_gun_hits
    if args.trial_provider_damage_wake and not company_combat:
        parser.error('--trial-provider-damage-wake requires --company-combat or --trial-ordered-gun-hits')
    if args.trial_provider_combat_wake and not company_combat:
        parser.error('--trial-provider-combat-wake requires --company-combat or --trial-ordered-gun-hits')
    if args.company_pvp_shield_burst and not company_combat:
        parser.error('--company-pvp-shield-burst requires --company-combat or --trial-ordered-gun-hits')
    if args.trial_npc_health:
        if not (args.observe_registered_npc and company_combat):
            parser.error('--trial-npc-health requires --observe-registered-npc and Company combat')
        server_flags.append('--trial-npc-health')
    if args.trial_npc_shield_salvo:
        if not (args.observe_registered_npc and args.trial_ordered_gun_hits) or args.company_pvp_shield_burst:
            parser.error('--trial-npc-shield-salvo requires one observed NPC, ordered hits and PvP attribution off')
        server_flags.append('--trial-npc-shield-salvo')
    if args.trial_shared_npc_salvos:
        if not (args.trial_npc_shield_salvo and args.trial_npc_health
                and args.observe_registered_npc == ['943', 'MFQ-419']):
            parser.error('--trial-shared-npc-salvos requires shield salvos and health for MFQ-419')
        server_flags.append('--trial-shared-npc-salvos')
    if args.trial_paired_shield_salvos and not (args.trial_ordered_gun_hits and args.company_pvp_shield_burst):
        parser.error('--trial-paired-shield-salvos requires --trial-ordered-gun-hits and --company-pvp-shield-burst')
    if args.trial_opposite_directs and not (args.trial_ordered_gun_hits and args.company_pvp_shield_burst):
        parser.error('--trial-opposite-directs requires --trial-ordered-gun-hits and --company-pvp-shield-burst')
    if args.trial_opposite_bursts and not (args.trial_opposite_directs and args.trial_paired_shield_salvos):
        parser.error('--trial-opposite-bursts requires --trial-opposite-directs and --trial-paired-shield-salvos')
    if args.trial_shield_preview and not (args.company_pvp_shield_burst and not args.trial_npc_shield_salvo):
        parser.error('--trial-shield-preview requires --company-pvp-shield-burst and excludes the NPC shield trial')
    if args.trial_damage_readback_time and not args.company_pvp_shield_burst:
        parser.error('--trial-damage-readback-time requires --company-pvp-shield-burst')
    if company_combat and not company_motion:
        parser.error('--company-combat requires --company-motion or --company-ship-positions')
    require_ship = args.require_company_ship or company_motion or args.company_purchases
    if args.trial_four_pilot_roster and not require_ship:
        parser.error('--trial-four-pilot-roster requires company ship admission')
    if args.bootstrap_registry_snapshot:
        if (server_flags or args.registry_status or require_ship or args.require_registry_snapshot
                or args.company_shuttle_pair or args.park_server_avatar or args.verify_company_pose
                or args.company_trade_trial or args.company_cockpit_purchase):
            parser.error('--bootstrap-registry-snapshot requires an isolated provider with no TLS or fixture mode')
        server_flags.append('--bootstrap-registry-snapshot')
    if args.trial_llvmpipe_workers is not None:
        server_flags.extend(('--trial-llvmpipe-workers', str(args.trial_llvmpipe_workers)))
    if args.trial_llvmpipe_no_raster:
        server_flags.append('--trial-llvmpipe-no-raster')
    if args.provider_time_witness:
        server_flags.append('--provider-time-witness')
    if args.persistent:
        if (args.bootstrap_registry_snapshot or args.park_server_avatar or args.company_shuttle_pair
                or args.verify_company_pose or args.company_trade_trial or args.company_cockpit_purchase):
            parser.error('--persistent requires a serving run')
        server_flags.append('--persistent')
    if args.base_game_only:
        server_flags.append('--base-game-only')
    if args.registry_status:
        server_flags.append('--registry-status')
    if (args.require_registry_snapshot or require_ship or args.park_server_avatar or args.company_shuttle_pair
            or args.verify_company_pose or args.company_trade_trial or args.company_cockpit_purchase):
        server_flags.append('--require-registry-snapshot')
    if args.company_shuttle_pair:
        server_flags.extend(('--company-shuttle-pair', args.company_shuttle_pair))
    if args.company_trade_trial:
        server_flags.extend(('--company-trade-trial', args.company_trade_trial))
    if args.company_cockpit_purchase:
        server_flags.extend(('--company-cockpit-purchase', str(args.company_cockpit_purchase)))
    if args.park_server_avatar:
        server_flags.extend(('--park-server-avatar', args.park_server_avatar))
    if require_ship:
        server_flags.append('--require-company-ship')
    if args.trial_four_pilot_roster:
        server_flags.append('--trial-four-pilot-roster')
    if args.trial_company_map:
        server_flags.append('--trial-company-map')
    if company_motion:
        server_flags.append('--company-motion')
    if args.trial_provider_motion_wake:
        server_flags.append('--trial-provider-motion-wake')
    if args.trace_motion_transport:
        server_flags.append('--trace-motion-transport')
    if args.trial_coalesced_return:
        server_flags.append('--trial-coalesced-return')
    if args.trial_independent_ship_receipts:
        server_flags.append('--trial-independent-ship-receipts')
    if company_combat:
        server_flags.append('--company-combat')
    if args.trial_provider_damage_wake:
        server_flags.append('--trial-provider-damage-wake')
    if args.trial_provider_combat_wake:
        server_flags.append('--trial-provider-combat-wake')
    if args.company_pvp_shield_burst:
        server_flags.append('--company-pvp-shield-burst')
    if args.trial_ordered_gun_hits:
        server_flags.append('--trial-ordered-gun-hits')
    if args.trial_paired_shield_salvos:
        server_flags.append('--trial-paired-shield-salvos')
    if args.trial_opposite_directs:
        server_flags.append('--trial-opposite-directs')
    if args.trial_opposite_bursts:
        server_flags.append('--trial-opposite-bursts')
    if args.trial_shield_preview:
        server_flags.append('--trial-shield-preview')
    if args.trial_damage_readback_time:
        server_flags.append('--trial-damage-readback-time')
    if args.company_purchases:
        server_flags.append('--company-purchases')
    if args.company_fleet_orders:
        server_flags.append('--company-fleet-orders')
    if args.company_sales:
        server_flags.append('--company-sales')
    if args.company_undock_test:
        server_flags.append('--company-undock-test')
    if args.trial_saved_berth_undock:
        server_flags.append('--trial-saved-berth-undock')
    if args.company_pose_trial:
        server_flags.append('--company-pose-trial')
    if args.trial_company_attitude:
        server_flags.append('--trial-company-attitude')
    if args.trial_stationary_pose_successor:
        server_flags.append('--trial-stationary-pose-successor')
    if args.radar_contact_trial:
        server_flags.append('--radar-contact-trial')
    if args.trial_radar_pilot_placement:
        server_flags.append('--trial-radar-pilot-placement')
    if args.trial_live_pilot_radar:
        server_flags.append('--trial-live-pilot-radar')
    if args.flight_trail_trial:
        server_flags.append('--flight-trail-trial')
    if args.verify_company_pose:
        server_flags.append('--verify-company-pose')
    xvfb, xauth, xdpyinfo = (shutil.which(name) for name in (args.xvfb or 'Xvfb', 'xauth', 'xdpyinfo'))
    icd = args.vulkan_icd or lavapipe_icd()
    if sys.platform != 'linux' or os.geteuid() == 0:
        parser.error('run as an unprivileged Linux user')
    if not all((xvfb, xauth, xdpyinfo, icd, shutil.which('vulkaninfo'))):
        parser.error('Xvfb, xauth, xdpyinfo, vulkaninfo and Mesa lavapipe are required')
    if not args.container_runtime and not shutil.which('bwrap'):
        parser.error('bubblewrap is required outside container runtime mode')
    display_options = {}
    if args.container_runtime:
        if not args.base_game_only:
            parser.error('--container-runtime requires --base-game-only')
        display_options['container_runtime'] = True
        try:
            check_preflight(args.game, container_runtime=True)
            container.require_readonly(args.store.resolve(strict=True).parent, 'recovery source')
        except (OSError, ValueError, RuntimeError) as error:
            print(f'Container provider preflight failed: {error}', file=sys.stderr)
            return 1
    if args.preflight:
        try:
            if args.container_runtime:
                with private_display(xvfb, xauth, xdpyinfo, **display_options) as (display, auth, _):
                    container.verify_rendering(display, auth, icd)
            else:
                check_preflight(args.game)
                check_rendering(xvfb, xauth, xdpyinfo, icd.resolve(strict=True))
                if args.world_directory is not None:
                    with provider_paths(args) as (store, out):
                        print(f'Checked source {store} for {out}. No run reserved.')
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            print(f'Provider preflight failed: {error}', file=sys.stderr)
            return 1
        mode = 'OCI' if args.container_runtime else 'Bubblewrap'
        print(f'Provider prerequisites passed with private X11, {mode} and CPU-only Vulkan. No game was started.')
        return 0
    old_handler = signal.getsignal(signal.SIGTERM)

    def interrupt(_number, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    try:
        with private_display(xvfb, xauth, xdpyinfo, **display_options) as (display, authorization, hostname):
            with _display_environment(display, authorization), provider_paths(args) as (store, out):
                return supervisor.main([
                    *server_flags, '--game', str(args.game), '--store', str(store),
                    '--out', str(out), '--display', display, '--timeout', str(args.timeout),
                    '--software-vulkan-icd', str(icd.resolve(strict=True)),
                ], display_hostname=hostname, **display_options)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'Provider startup failed: {error}', file=sys.stderr)
        return 1
    finally:
        signal.signal(signal.SIGTERM, old_handler)


if __name__ == '__main__':
    raise SystemExit(main())
