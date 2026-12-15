#!/usr/bin/env python3
"""Join a base-game authority world from one interactive Linux cockpit."""
import argparse
from contextlib import ExitStack, contextmanager
import fcntl
import os
from pathlib import Path
import pwd
import stat
import sys
import tempfile

FLIGHT_AND_COMBAT = (
    '--company-cockpit-continuous-playback', '--company-cockpit-native-velocity',
    '--company-flight-trail', '--company-radar-placement', '--company-map-marker',
    '--company-combat', '--combat-capture', '--company-pvp-shield-burst',
)


class PilotAlreadyRunning(Exception):
    pass


@contextmanager
def pilot_lock(account_home, uid):
    state = account_home / '.local/state/x4-authority'
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        if info.st_uid != uid or info.st_mode & 0o077:
            raise OSError('X4 authority pilot state directory must be owner-only.')
        fd = os.open('human-pilot.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                     0o600, dir_fd=directory)
        with os.fdopen(fd, 'rb+') as lock:
            info = os.fstat(lock.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077 or info.st_nlink != 1:
                raise OSError('X4 authority pilot lock must be an owner-only regular file.')
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise PilotAlreadyRunning from error
            yield
    finally:
        os.close(directory)


def steam_game(account_home):
    from lockstep.launcher.game import library_paths

    roots = (account_home / '.local/share/Steam', account_home / '.steam/root',
             account_home / '.steam/steam')
    for root in roots:
        steamapps = root / 'steamapps'
        libraries = [root]
        try:
            libraries.extend(library_paths((steamapps / 'libraryfolders.vdf').read_text(encoding='utf-8')))
        except (OSError, UnicodeError):
            pass
        for library in libraries:
            apps = library / 'steamapps'
            game = apps / 'common/X4 Foundations'
            if (apps / 'appmanifest_392160.acf').is_file() and (game / 'X4').is_file():
                return game
    raise OSError('X4 Foundations was not found in the native Steam libraries. Set --game for diagnostics.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--connection-file', type=Path, help='join directly with an owner-only server invitation JSON')
    parser.add_argument('--game', type=Path, help='native X4 folder (Steam library by default; pass the GOG game/ folder for menu joins)')
    parser.add_argument('--company-ship-index', type=int, help='choose one free ship directly instead of prompting')
    parser.add_argument('--graphics-config', type=Path, help='read graphics settings from this X4 config.xml')
    parser.add_argument('--flight-and-combat', action='store_true', help='enable the matching internal provider trial')
    parser.add_argument('--trial-motion-wake', action='store_true', help='wake the pilot on incoming motion')
    parser.add_argument('--trial-native-motion-wake', action='store_true',
                        help='also wake the menu pilot on local native motion')
    parser.add_argument('--trace-motion-transport', action='store_true', help='measure private menu movement timing')
    parser.add_argument('--trial-shield-preview', action='store_true',
                        help='opt into the internal cockpit shield preview with --menu-combat')
    parser.add_argument('--trial-independent-ship-receipts', action='store_true',
                        help='request independent ship receipts for the internal cockpit observer')
    parser.add_argument('--private-xvfb', type=Path, help='internal menu test on a private Xvfb with Mesa software Vulkan')
    parser.add_argument('--menu-motion', action=argparse.BooleanOptionalAction, default=None,
                        help='send position and velocity if the selected server supports it (default for menu joins)')
    parser.add_argument('--menu-cockpit-playback', action=argparse.BooleanOptionalAction, default=None,
                        help='follow visible pilots on the cockpit radar (default for menu joins with movement)')
    parser.add_argument('--menu-radar-placement', action='store_true',
                        help='internal radar recovery with a provider running --radar-contact-trial')
    parser.add_argument('--menu-map-marker', action='store_true',
                        help='show the received position of the selected ship on the map')
    parser.add_argument('--menu-cockpit-flight', action='store_true',
                        help='use continuous cockpit playback and native velocity with a server running --flight-trail-trial')
    parser.add_argument('--trial-menu-travel', action='store_true',
                        help='internal sector travel with radar recovery and native velocity up to 5,000 m/s')
    parser.add_argument('--trial-arrival-compensation', action='store_true',
                        help='test a 125 ms playback buffer with bounded arrival timing correction')
    parser.add_argument('--trial-menu-company', action='store_true',
                        help='test server-confirmed trade, fleet orders and undocking in the private menu')
    parser.add_argument('--trial-coalesced-return', action='store_true',
                        help='report a sampled sector visit even if the movement link skipped it')
    parser.add_argument('--menu-combat', action='store_true',
                        help='send witnessed weapon contacts if the selected server supports combat')
    parser.add_argument('--trial-pvp-target-component', action='store_true',
                        help='keep observing a PvP shield burst through verified hits on parts of the target ship')
    args = parser.parse_args(argv)
    if args.connection_file is None and (args.company_ship_index is not None or args.flight_and_combat):
        parser.error('direct join and gameplay trial flags require --connection-file')
    if args.private_xvfb is not None and args.connection_file is not None:
        parser.error('--private-xvfb is for private menu testing')
    if args.trial_menu_company and args.connection_file is not None:
        parser.error('--trial-menu-company requires an in-game menu join')
    if args.menu_motion is not None and args.connection_file is not None:
        parser.error('--menu-motion is for the in-game multiplayer menu')
    if args.trace_motion_transport and (args.connection_file is not None or args.menu_motion is False):
        parser.error('--trace-motion-transport requires a menu join with movement enabled')
    if args.menu_cockpit_playback is not None and args.connection_file is not None:
        parser.error('--menu-cockpit-playback is for the in-game multiplayer menu')
    if args.menu_cockpit_playback and args.menu_motion is False:
        parser.error('--menu-cockpit-playback requires a menu join with movement enabled')
    cockpit_playback = args.connection_file is None and args.menu_motion is not False and args.menu_cockpit_playback is not False
    if args.trial_independent_ship_receipts and not cockpit_playback:
        parser.error('--trial-independent-ship-receipts requires a menu join with automatic cockpit playback')
    if args.menu_cockpit_flight and not cockpit_playback:
        parser.error('--menu-cockpit-flight requires --menu-cockpit-playback')
    if args.trial_menu_travel and not cockpit_playback:
        parser.error('--trial-menu-travel requires a menu join with automatic cockpit playback')
    if args.trial_arrival_compensation and not (args.menu_cockpit_flight or args.trial_menu_travel):
        parser.error('--trial-arrival-compensation requires --menu-cockpit-flight or --trial-menu-travel')
    if args.trial_coalesced_return and not args.trial_menu_travel:
        parser.error('--trial-coalesced-return requires --trial-menu-travel')
    if args.menu_radar_placement and not cockpit_playback:
        parser.error('--menu-radar-placement requires a menu join with automatic cockpit playback')
    if args.menu_map_marker and not cockpit_playback:
        parser.error('--menu-map-marker requires --menu-cockpit-playback')
    if args.menu_combat and not cockpit_playback:
        parser.error('--menu-combat requires --menu-cockpit-playback')
    if args.trial_pvp_target_component and not args.menu_combat:
        parser.error('--trial-pvp-target-component requires an in-game menu join with --menu-combat')
    if args.trial_shield_preview and not (cockpit_playback and args.menu_combat):
        parser.error('--trial-shield-preview requires an in-game menu join with --menu-combat')
    if args.trial_native_motion_wake and (args.connection_file is not None or args.menu_motion is False):
        parser.error('--trial-native-motion-wake requires a menu join with movement enabled')
    if args.trial_motion_wake and args.menu_motion is False:
        parser.error('--trial-motion-wake requires movement enabled')
    uid = os.geteuid()
    if sys.platform != 'linux' or uid == 0:
        parser.error('run as an unprivileged Linux user')
    account_home = Path(pwd.getpwuid(uid).pw_dir)
    here = Path(__file__).resolve().parent
    runtime = here.parent if here.name == 'tools' else here / 'x4-authority-test-server'
    tools = runtime / 'tools/dev'
    if not (tools / 'authority_linux_player_client.py').is_file():
        parser.error('could not find the extracted Linux authority client')
    sys.path.insert(0, str(runtime / 'src'))
    try:
        game = args.game or steam_game(account_home)
        with pilot_lock(account_home, uid):
            local = runtime / '.local'
            local.mkdir(mode=0o700, exist_ok=True)
            out = Path(tempfile.mkdtemp(prefix='pilot-', dir=local)) / 'run'
            flags = ['--game', str(game), '--out', str(out), '--base-game-only']
            if args.connection_file is None:
                flags.extend(['--menu-state', str(account_home / '.local/state/x4-authority')])
                if args.menu_motion is not False:
                    flags.append('--company-motion')
                if cockpit_playback:
                    flags.append('--company-cockpit-playback')
                if args.trace_motion_transport:
                    flags.append('--trace-motion-transport')
                if args.trial_independent_ship_receipts:
                    flags.append('--trial-independent-ship-receipts')
                if args.trial_shield_preview:
                    flags.append('--trial-shield-preview')
                if args.menu_cockpit_flight:
                    flags.extend(('--company-cockpit-continuous-playback', '--company-cockpit-native-velocity',
                                  '--company-flight-trail'))
                if args.menu_radar_placement:
                    flags.append('--company-radar-placement')
                if args.trial_menu_travel:
                    flags.append('--trial-menu-travel')
                if args.trial_arrival_compensation:
                    flags.append('--trial-arrival-compensation')
                if args.trial_menu_company:
                    flags.extend(('--company-purchases', '--company-trade-view', '--company-sales',
                                  '--company-fleet-orders', '--company-undock-test'))
                if args.trial_coalesced_return:
                    flags.append('--trial-coalesced-return')
                if args.menu_map_marker:
                    flags.append('--company-map-marker')
                if args.menu_combat:
                    flags.append('--company-combat')
                if args.trial_pvp_target_component:
                    flags.append('--trial-pvp-target-component')
            else:
                flags.extend(['--connection-file', str(args.connection_file), '--company-motion', '--company-cockpit-playback'])
            if args.company_ship_index is not None:
                flags.extend(['--company-ship-index', str(args.company_ship_index)])
            if args.graphics_config is not None:
                flags.extend(['--graphics-config', str(args.graphics_config)])
            if args.flight_and_combat:
                flags.extend(FLIGHT_AND_COMBAT)
            if args.trial_motion_wake:
                flags.append('--trial-motion-wake')
            if args.trial_native_motion_wake:
                flags.append('--trial-native-motion-wake')
            print(f'Private pilot output: {out}', flush=True)
            sys.path.insert(0, str(tools))
            from authority_linux_player_client import main as start_client
            if args.private_xvfb is not None:
                import authority_provider_server

                xauth = os.environ.get('XAUTHORITY')
                authority_provider_server.PROVIDER_RENDER_SIZE = (1280, 720)
                with ExitStack() as displays:
                    display, auth, _ = displays.enter_context(authority_provider_server.private_display(
                        str(args.private_xvfb.resolve(strict=True)), '/usr/bin/xauth', '/usr/bin/xdpyinfo',
                        container_runtime=True))
                    os.environ['XAUTHORITY'] = str(auth)
                    try:
                        return start_client([*flags, '--display', display, '--software-vulkan'],
                                            release_private_display=displays.close)
                    finally:
                        if xauth is None:
                            os.environ.pop('XAUTHORITY', None)
                        else:
                            os.environ['XAUTHORITY'] = xauth
            return start_client(flags)
    except PilotAlreadyRunning:
        print('An X4 authority pilot launcher is already running for this Linux user.', file=sys.stderr)
        return 2
    except OSError as error:
        print(f'Pilot launcher failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
