"""Explicit Windows fixture join diagnostic; not a playable client launcher."""
import argparse
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))


from authority_client_options import (
    _read_settings, company_channel_options, company_trade_options, company_view_options,
    read_connection_settings, terminal_company_ship_selector,
)
from authority.experimental_remote_load_client import SessionFull
from authority.load_observations import CheckpointLoadRefused
from authority.windows_stock_build import STOCK_STEAM_BUILD
from lockstep.launcher.profile import GraphicsConfigError


def read_motion_request(path):
    """Read an explicit source stream for the optional one-attempt diagnostic."""
    from authority.windows_fixture_session import validate_motion_request
    request = _read_settings(path)
    validate_motion_request(request, participant_timeout=30)
    if request is None:
        raise ValueError('motion settings object required')
    return request


class ObservationWindow:
    """Start the diagnostic observation window at its first admitted poll."""

    def __init__(self, seconds):
        self.seconds = seconds
        self.started = None

    def __call__(self):
        now = time.monotonic()
        if self.started is None:
            self.started = now
        return now - self.started >= self.seconds


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument('--isolated-fixture-test', action='store_true',
                        help='opt into a private fixture test with no other X4 running')
    entry = result.add_mutually_exclusive_group(required=True)
    entry.add_argument('--connection-file', type=Path,
                       help='private JSON containing the verified endpoint and credentials')
    entry.add_argument('--menu', action='store_true',
                       help='launch a private multiplayer-enabled X4 and join from its main menu')
    result.add_argument('--stock-steam-build', choices=(STOCK_STEAM_BUILD,),
                        help='internal opt-in to this exact stock executable in menu mode')
    result.add_argument('--game', type=Path, required=True)
    result.add_argument('--view-container', type=Path, required=True,
                        help='absent container on the game drive; a game view is created inside')
    result.add_argument('--out', type=Path, required=True, help='absent run directory')
    result.add_argument('--network-dll', type=Path, required=True)
    result.add_argument('--network-dll-sha256', required=True,
                        help='independently verified SHA-256 of the Windows network DLL')
    motion = result.add_mutually_exclusive_group()
    motion.add_argument('--motion-config', type=Path,
                        help='optional private JSON for an existing server motion stream; one attempt only')
    motion.add_argument('--company-motion', action='store_true',
                        help='choose a company ship and use the separate authenticated motion channel')
    result.add_argument('--company-purchases', action='store_true',
                        help='opt in to authority-confirmed Company cockpit purchases')
    result.add_argument('--company-fleet-orders', action='store_true',
                        help='request stock Company fleet order control from the provider')
    result.add_argument('--company-trade-view', action='store_true',
                        help='load current server offers and funds in the docked Company trade window')
    result.add_argument('--company-sales', action='store_true',
                        help='opt in to authority-confirmed sales in the Company trade window')
    result.add_argument('--company-undock-test', action='store_true',
                        help='isolated test: require authority confirmation before stock undock')
    result.add_argument('--trial-npc-health', action='store_true',
                        help='record server health alongside visible registered NPC positions')
    result.add_argument('--trial-registered-npc-measurement', action='store_true',
                        help='send read-only native radar samples of MFQ-419 from the vanilla HVC-420 fixture')
    playback = result.add_mutually_exclusive_group()
    playback.add_argument('--observe-registered-npc', nargs=2, metavar=('INDEX', 'CODE'),
                          help='read one visible registered NPC through the Company motion channel')
    playback.add_argument('--company-cockpit-playback', action='store_true',
                          help='follow up to three visible other pilots by HUD target or nearby cockpit radar (requires --company-motion)')
    playback.add_argument('--company-cockpit-playback-index', type=int,
                          help='follow the other pilot by HUD target or nearby cockpit radar (requires --company-motion)')
    playback.add_argument('--company-hull-playback-index', type=int,
                          help='isolated test only: follow another company ship in the same cockpit sector')
    result.add_argument('--company-map-marker', action='store_true',
                        help='internal trial: show the selected Company pilot’s separate map marker (requires --company-motion, expires after one second without a sample)')
    result.add_argument('--company-cockpit-continuous-playback', action='store_true',
                        help='internal trial (requires --company-motion and --company-cockpit-playback)')
    result.add_argument('--company-cockpit-native-velocity', action='store_true',
                        help='internal trial: apply native velocity with automatic cockpit playback and a fresh Company profile')
    result.add_argument('--trial-native-motion-wake', action='store_true',
                        help='also wake on the admitted cockpit native motion socket in menu mode')
    result.add_argument('--trial-arrival-compensation', action='store_true',
                        help='test a 125 ms cockpit buffer with bounded arrival timing correction')
    result.add_argument('--trace-motion-transport', action='store_true',
                        help='record bounded per-sample timing in the private menu session result')
    result.add_argument('--trial-independent-ship-receipts', action='store_true',
                        help='internal menu trial: request independent receipts for observed Company ships')
    result.add_argument('--trial-pvp-target-component', action='store_true',
                        help='keep observing a PvP shield burst through verified hits on parts of the target ship')
    result.add_argument('--trial-shield-preview', action='store_true',
                        help='internal two-pilot trial: preview an unconfirmed shield debit')
    result.add_argument('--trial-motion-wake', action='store_true',
                        help='internal trial: wake the participant poll on incoming Company movement')
    result.add_argument('--company-flight-trail', action='store_true',
                        help='internal trial: use short flight history with automatic continuous cockpit playback')
    result.add_argument('--trial-coalesced-return', action='store_true',
                        help='report a short sector visit skipped by the movement link during --trial-menu-travel')
    result.add_argument('--trial-menu-travel', action='store_true',
                        help='enable the internal cockpit flight and sector return trial')
    result.add_argument('--trial-cockpit-crossing', action='store_true',
                        help='internal menu trial: follow a visible pilot across a zone border during cockpit flight')
    result.add_argument('--company-radar-placement', action='store_true',
                        help='internal trial (requires --company-motion, --company-cockpit-playback and --fresh-company-profile)')
    result.add_argument('--company-pvp-shield-burst', action='store_true',
                        help='internal trial: attribute a bounded series of observed PvP shield debits after a direct Bolt hit')
    result.add_argument('--company-combat', action='store_true',
                        help='report throttled stock gun contacts (requires --company-motion)')
    result.add_argument('--trial-pve-target-index', type=int,
                        help='internal menu combat trial: count stock Bolt shield hits on one registered NPC')
    result.add_argument('--combat-capture', action='store_true',
                        help='diagnostic: log native shield and hull hits on the admitted Company ship (read-only)')
    result.add_argument('--base-game-only', action='store_true',
                        help='exclude official DLC from the private game view and profile')
    result.add_argument('--fresh-company-profile', action='store_true',
                        help='use the first unused reserved profile for an explicit Company seat join')
    result.add_argument('--graphics-config', type=Path,
                        help='absolute path to the normal X4 config.xml for --play-until-exit')
    result.add_argument('--require-registry-snapshot', action='store_true',
                        help='require a marked format-3 registry and check all ship entries before joining')
    result.add_argument('--timeout', type=float, default=600, help='overall deadline in seconds (max 3600)')
    selection = result.add_mutually_exclusive_group()
    selection.add_argument('--choose-company-ship', action='store_true',
                           help='list free company ships and choose one in the terminal before joining')
    selection.add_argument('--company-ship-index', type=int,
                           help='select this exact free registry index before joining')
    observe = result.add_mutually_exclusive_group()
    observe.add_argument('--play-until-exit', action='store_true',
                         help='keep playing after a bounded Company join until X4 exits')
    observe.add_argument('--observe-seconds', type=float, default=30,
                        help='time to poll after admission; does not request a server resume')
    result.add_argument('--keepalive-seconds', type=float, default=5,
                        help='must fit the matching server keepalive configuration')
    return result


def _success_report(args, result, confirmed):
    status = 'menu_session_complete' if result.get('mode') == 'windows_main_menu' else 'fixture_observation_complete'
    return {'status': status, **result,
            'confirmed_stages': confirmed, 'run_directory': str(args.out)}


def _persist_pilot_result(workspace, report):
    try:
        workspace.write_pilot_result(report)
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        print(f'Could not save pilot result ({type(error).__name__}). Keep the console JSON.',
              file=sys.stderr)


_FAILURE_COUNTERS = {
    'company_motion': ('samples_acknowledged', 'velocity_samples_acknowledged', 'snapshots_received',
                       'visibility_ends'),
    'company_observer': ('samples_confirmed', 'velocity_samples_confirmed', 'npc_health_samples',
                         'npc_comparisons'),
    'company_combat': ('observed', 'confirmed', 'rejected', 'unknown', 'retries', 'inferred_observed',
                       'inferred_confirmed', 'observed_not_written', 'written_without_receipt'),
    'company_cockpit_health': ('requested', 'delivered', 'confirmed', 'rejected', 'unknown', 'expired',
                               'shield_previews_staged', 'shield_previews_sent'),
}


@contextmanager
def _interrupted_pilot(workspace):
    """Keep local counters after teardown. Never persist raw exceptions or peer data."""
    stats = {}
    try:
        yield stats
    except (Exception, KeyboardInterrupt) as error:
        groups = {}
        for group, keys in _FAILURE_COUNTERS.items():
            values = stats.get(group)
            if type(values) is dict:
                counters = {key: values[key] for key in keys
                            if type(values.get(key)) is int and 0 <= values[key] < 2**63}
                if counters:
                    groups[group] = counters
        if groups:
            report = {'status': 'failed', 'success': False, 'error_type': type(error).__name__, **groups}
            try:
                _persist_pilot_result(workspace, report)
            except Exception:
                # Broken stderr or an unavailable workspace must not mask the pilot failure.
                pass
        raise


def run(args, *, on_stage=None, confirmed_stages=None):
    travel_options = {}
    if getattr(args, 'trial_coalesced_return', False) and not getattr(args, 'trial_menu_travel', False):
        raise ValueError('--trial-coalesced-return requires --trial-menu-travel')
    if getattr(args, 'trial_menu_travel', False):
        from authority.menu_motion import menu_travel_options

        args = menu_travel_options(args, menu_observer=args.menu)
        args.trial_cockpit_crossing = True
        travel_options = dict(trial_native_velocity_5000=True, route_reset_trial=True)
    if getattr(args, 'trial_arrival_compensation', False) is not False:
        from authority.menu_motion import validate_arrival_compensation

        validate_arrival_compensation(args, menu_observer=args.menu)
    if getattr(args, 'stock_steam_build', None) is not None and not getattr(args, 'menu', False):
        raise ValueError('--stock-steam-build requires --menu')
    if getattr(args, 'trial_native_motion_wake', False) and not args.menu:
        raise ValueError('--trial-native-motion-wake requires --menu')
    if getattr(args, 'trace_motion_transport', False) and not args.menu:
        raise ValueError('--trace-motion-transport requires --menu')
    if getattr(args, 'trial_cockpit_crossing', False) and not (
            args.menu and args.company_cockpit_playback and args.company_cockpit_continuous_playback
            and args.company_cockpit_native_velocity and args.company_flight_trail):
        raise ValueError('--trial-cockpit-crossing requires --menu, --company-cockpit-playback, '
                         '--company-cockpit-continuous-playback, --company-cockpit-native-velocity '
                         'and --company-flight-trail')
    if not args.isolated_fixture_test or os.name != 'nt' or sys.version_info < (3, 11):
        raise ValueError('explicit isolated Windows fixture test with Python 3.11+ required')
    if getattr(args, 'trial_independent_ship_receipts', False) and not (args.menu and args.company_cockpit_playback):
        raise ValueError('--trial-independent-ship-receipts requires --menu and automatic --company-cockpit-playback')
    for selected, option in ((getattr(args, 'trial_shield_preview', False), '--trial-shield-preview'),
                             (getattr(args, 'trial_pvp_target_component', False), '--trial-pvp-target-component')):
        if selected and not (args.menu and args.company_combat and args.company_cockpit_playback
                             and getattr(args, 'trial_pve_target_index', None) is None):
            raise ValueError(f'{option} requires an in-game menu join with automatic cockpit playback and PvP combat')
    if getattr(args, 'trial_pve_target_index', None) is not None:
        if not (args.menu and args.base_game_only and args.company_combat and args.company_cockpit_playback):
            raise ValueError('--trial-pve-target-index requires --menu, --base-game-only, --company-combat '
                             'and automatic --company-cockpit-playback')
        from authority_menu_same_process import validate_pve_target_index

        validate_pve_target_index(args.trial_pve_target_index)
    if (getattr(args, 'menu', False) and getattr(args, 'company_radar_placement', False)
            and not args.company_cockpit_playback):
        raise ValueError('--company-radar-placement requires automatic --company-cockpit-playback')
    if getattr(args, 'menu', False):
        from authority_windows_menu_client import run_windows_menu

        def persist_result(workspace, result):
            _persist_pilot_result(workspace, _success_report(args, result, confirmed_stages or {}))

        return run_windows_menu(args, on_stage=on_stage, trial_cockpit_health=args.company_combat,
                                persist_result=persist_result, failure_context=_interrupted_pilot, **travel_options)
    trade_options = company_trade_options(args)
    company_pilot = (args.choose_company_ship or args.company_motion or args.company_purchases or
                     args.company_ship_index is not None)
    channel_options = company_channel_options(args)
    if channel_options.get('combat_capture') and not company_pilot:
        raise ValueError('--combat-capture requires a Company seat join')
    fresh_company_profile = getattr(args, 'fresh_company_profile', False)
    if getattr(args, 'company_radar_placement', False) and not fresh_company_profile:
        raise ValueError('--company-radar-placement requires --fresh-company-profile')
    if fresh_company_profile and (not company_pilot or args.motion_config is not None):
        raise ValueError('fresh Company profiles require a Company seat join without a legacy motion fixture')
    use_pilot_graphics = args.play_until_exit and company_pilot and args.motion_config is None
    graphics_config = getattr(args, 'graphics_config', None)
    if graphics_config is not None and (not use_pilot_graphics or not graphics_config.is_absolute()):
        raise GraphicsConfigError('--graphics-config requires an absolute path and a Company play-until-exit join')
    company_options = {**trade_options, **channel_options, **company_view_options(args)}
    if company_options.get('cockpit_native_velocity') and not fresh_company_profile:
        raise ValueError('--company-cockpit-native-velocity requires --fresh-company-profile')
    durations = [(args.timeout, 3600), (args.keepalive_seconds, 300)]
    if not args.play_until_exit:
        durations.append((args.observe_seconds, args.timeout))
    for value, maximum in durations:
        if not math.isfinite(value) or not 0 < value <= maximum:
            raise ValueError('invalid diagnostic duration')
    if not re.fullmatch(r'[0-9a-f]{64}', args.network_dll_sha256):
        raise ValueError('invalid trusted DLL digest')
    for path in (args.game, args.view_container, args.out, args.network_dll, args.connection_file):
        if not path.is_absolute():
            raise ValueError('absolute diagnostic paths required')
    settings = read_connection_settings(args.connection_file)
    motion_request = None
    if args.motion_config is not None:
        if not args.motion_config.is_absolute():
            raise ValueError('absolute motion settings path required')
        motion_request = read_motion_request(args.motion_config)

    # Import only for a requested Windows run, so --help and config checks do
    # not require platform-specific APIs or touch game resources.
    from authority.windows_fixture_session import run_fixture_session
    from authority.windows_fixture_workspace import WindowsFixtureWorkspace

    select_ship = (terminal_company_ship_selector
                   if args.choose_company_ship or args.company_motion or args.company_purchases else None)
    if args.company_ship_index is not None:
        if not 1 <= args.company_ship_index <= 200000:
            raise ValueError('company ship index outside the registry range')
        def select_requested_index(_ships, _keepalive):
            return args.company_ship_index
        select_ship = select_requested_index

    view_options = {'base_game_only': True} if getattr(args, 'base_game_only', False) else {}
    if fresh_company_profile:
        view_options['fresh_company_profile'] = True
    if use_pilot_graphics:
        view_options.update(use_pilot_graphics=True, graphics_config=graphics_config)
    workspace = WindowsFixtureWorkspace(args.game, args.view_container, args.out, **view_options)
    if args.play_until_exit:
        company_options['play_until_exit'] = True
    with _interrupted_pilot(workspace) as failure_stats:
        result = run_fixture_session(
            enabled=True, workspace=workspace, **settings, failure_stats=failure_stats,
            windows_dll=args.network_dll, dll_sha256=args.network_dll_sha256,
            deadline=time.monotonic() + args.timeout,
            keepalive_interval=args.keepalive_seconds,
            stop_requested=(lambda: False) if args.play_until_exit else ObservationWindow(args.observe_seconds),
            motion_request=motion_request,
            require_registry_snapshot=args.require_registry_snapshot or select_ship is not None,
            select_ship=select_ship, on_stage=on_stage, **company_options,
        )

    if args.play_until_exit:
        _persist_pilot_result(workspace, _success_report(args, result, confirmed_stages or {}))
    return result


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ['--find-game']:
        from lockstep.launcher.game import find_install
        try:
            game = find_install().resolve(strict=True)
        except (OSError, ImportError, SystemExit):
            print('Could not find X4 Foundations in Steam libraries. Pass -Game with its installed folder.',
                  file=sys.stderr)
            return 1
        print(json.dumps({'game': str(game)}))
        return 0
    args = parser().parse_args(argv)
    from authority.windows_fixture_workspace import WindowsExecutableMismatch

    confirmed = {}

    def report_stage(stage, ship_index=None):
        confirmed[stage] = True if ship_index is None else ship_index
        progress = {'status': 'pilot_progress', 'stage': stage}
        if ship_index is not None:
            progress['ship_index'] = ship_index
        try:
            print(json.dumps(progress), flush=True)
        except (OSError, ValueError):
            pass  # Losing the console must not terminate the pilot session.

    try:
        result = run(args, on_stage=report_stage, confirmed_stages=confirmed)
    except (GraphicsConfigError, WindowsExecutableMismatch) as error:
        print(str(error), file=sys.stderr)
        return 1
    except SessionFull:
        print(SessionFull.message, file=sys.stderr)
        return 1
    except (Exception, KeyboardInterrupt) as error:
        # Exception text can contain credentials supplied by a peer or file.
        # Report only its type and source location, never locals or arguments.
        frames = traceback.extract_tb(error.__traceback__)
        site = frames[-1] if frames else None
        report = {'status': 'failed', 'error_type': type(error).__name__,
                  'failure_site': f'{Path(site.filename).name}:{site.lineno}' if site else None,
                  'confirmed_stages': confirmed, 'run_directory': str(args.out)}
        from authority.experimental_client_owner import CompanyShipChoiceDenied
        if isinstance(error, CompanyShipChoiceDenied) and error.reason in (
                'no_free_company_ships', 'company_ship_unavailable', 'stale_ship_choice',
                'company_ship_catalog_unavailable'):
            report['reason'] = error.reason
        if isinstance(error, CheckpointLoadRefused):
            report.update(reason=error.code, message=str(error))
        print(json.dumps(report), file=sys.stderr)
        return 1
    print(json.dumps(_success_report(args, result, confirmed)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
