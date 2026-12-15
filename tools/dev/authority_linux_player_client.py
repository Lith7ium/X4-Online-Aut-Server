"""Join a pinned-TLS X4 authority server from a private Linux X4 profile."""
import argparse
import json
import os
from pathlib import Path
import sys

import authority_client_native as native
from authority.experimental_remote_load_client import SessionFull
from authority.menu_motion import menu_travel_options, validate_arrival_compensation, validate_route_reset_trial
from authority_client_options import (
    company_channel_options, company_trade_options, company_view_options,
    read_connection_settings, terminal_company_ship_selector,
)
from lockstep.launcher.profile import GraphicsConfigError


def main(argv=None, *, release_private_display=None, private_cockpit_crossing=False,
         trial_native_velocity_5000=False, route_reset_trial=False):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    connection = parser.add_mutually_exclusive_group(required=True)
    connection.add_argument('--connection-file', type=Path,
                        help='owner-only connection.json supplied by the server operator')
    connection.add_argument('--menu-state', type=Path, help='private state for multiplayer from the start menu')
    parser.add_argument('--software-vulkan', action='store_true', help='internal private-display renderer')
    parser.add_argument('--game', type=Path, required=True, help='pinned native X4 installation')
    parser.add_argument('--out', type=Path, required=True, help='new run directory under .local')
    parser.add_argument('--display', default=os.environ.get('DISPLAY'),
                        help='local X11 or Xwayland display, defaults to DISPLAY')
    parser.add_argument('--graphics-config', type=Path,
                        help='read graphics settings from this X4 config.xml for interactive play')
    parser.add_argument('--base-game-only', action='store_true',
                        help='exclude official DLC from the private game view and profile')
    parser.add_argument('--company-ship-index', type=int,
                        help='choose a specific free index instead of prompting')
    parser.add_argument('--company-motion', action='store_true',
                        help='opt into the server’s separate authenticated company motion channel')
    parser.add_argument('--trial-independent-ship-receipts', action='store_true',
                        help='internal menu trial: request independent receipts for observed Company ships')
    parser.add_argument('--trial-coalesced-return', action='store_true',
                        help='report a short sector visit skipped by the movement link during --trial-menu-travel')
    parser.add_argument('--trial-menu-travel', action='store_true',
                        help='enable the internal cockpit flight and sector return trial')
    parser.add_argument('--trial-motion-wake', action='store_true',
                        help='wake the active pilot when its local motion connection becomes readable')
    parser.add_argument('--trial-native-motion-wake', action='store_true',
                        help='also wake on the admitted cockpit native motion socket in menu mode')
    parser.add_argument('--trial-arrival-compensation', action='store_true',
                        help='test a 125 ms cockpit buffer with bounded arrival timing correction')
    parser.add_argument('--trace-motion-transport', action='store_true',
                        help='record bounded per-sample timing in the private menu session result')
    parser.add_argument('--company-map-marker', action='store_true',
                        help='internal trial: show the selected Company pilot’s separate map marker (requires --company-motion, expires after one second without a sample)')
    parser.add_argument('--company-cockpit-continuous-playback', action='store_true',
                        help='internal trial (requires --company-motion and --company-cockpit-playback)')
    parser.add_argument('--company-cockpit-native-velocity', action='store_true',
                        help='internal trial: apply native velocity to visible remote pilots with automatic cockpit playback')
    parser.add_argument('--company-flight-trail', action='store_true',
                        help='internal trial: use short flight history with automatic continuous cockpit playback')
    parser.add_argument('--company-radar-placement', action='store_true',
                        help='internal trial to restore a nearby pilot missing from local cockpit radar')
    parser.add_argument('--company-pvp-shield-burst', action='store_true',
                        help='internal trial: attribute a bounded series of observed PvP shield debits after a direct Bolt hit')
    parser.add_argument('--company-combat', action='store_true',
                        help='report throttled stock gun contacts (requires --company-motion)')
    parser.add_argument('--trial-pvp-target-component', action='store_true',
                        help='keep observing a PvP shield burst through verified hits on parts of the target ship')
    parser.add_argument('--trial-shield-preview', action='store_true',
                        help='internal two-pilot trial: preview an unconfirmed shield debit')
    parser.add_argument('--trial-pve-target-index', type=int,
                        help='isolated Linux menu trial: allow shield bursts against one registered NPC')
    parser.add_argument('--combat-capture', action='store_true',
                        help='record shield and hull hits locally while piloting the reserved ship')
    parser.add_argument('--company-purchases', action='store_true',
                        help='opt in to authority-confirmed Company cockpit purchases')
    parser.add_argument('--company-fleet-orders', action='store_true',
                        help='request stock Company fleet order control from the provider')
    parser.add_argument('--company-trade-view', action='store_true',
                        help='load current server offers and funds in the docked Company trade window')
    parser.add_argument('--company-sales', action='store_true',
                        help='opt in to authority-confirmed sales in the Company trade window')
    parser.add_argument('--company-undock-test', action='store_true',
                        help='isolated test: require authority confirmation before stock undock')
    playback = parser.add_mutually_exclusive_group()
    playback.add_argument('--observe-registered-npc', nargs=2, metavar=('INDEX', 'CODE'),
                          help='read one visible registered NPC through the Company motion channel')
    playback.add_argument('--company-cockpit-playback', action='store_true',
                          help='follow up to three visible other pilots by HUD target or nearby cockpit radar (requires --company-motion)')
    playback.add_argument('--company-cockpit-playback-index', type=int,
                          help='follow the other pilot by HUD target or nearby cockpit radar (requires --company-motion)')
    playback.add_argument('--company-hull-playback-index', type=int,
                          help='isolated test only: follow another company ship in the same cockpit sector')
    parser.add_argument('--trial-npc-health', action='store_true',
                        help='record server health alongside visible registered NPC positions')
    npc_trial = parser.add_mutually_exclusive_group()
    npc_trial.add_argument('--trial-npc-shield-sync', action='store_true',
                           help='apply server shield readings to visible MFQ-419 from HVC-420 or KHI-630')
    npc_trial.add_argument('--trial-npc-shooter-sync', action='store_true',
                           help='refresh MFQ-419 shields after server-confirmed hits from HVC-420 or KHI-630')
    npc_trial.add_argument('--trial-registered-npc-measurement', action='store_true',
                           help='send read-only native radar samples of MFQ-419 from the vanilla HVC-420 fixture')
    npc_trial.add_argument('--trial-registered-npc-align', action='store_true',
                           help='isolated vanilla HVC-420 pilot only: align MFQ-419 once after its verified hold')
    npc_trial.add_argument('--trial-registered-npc-hold', action='store_true',
                        help='isolated vanilla HVC-420 pilot only: briefly hold and release MFQ-419 on radar')
    parser.add_argument('--timeout', type=float,
                        help='optional total run budget in seconds, including join and play (maximum 3600)')
    args = parser.parse_args(argv)
    if args.trial_coalesced_return and not args.trial_menu_travel:
        parser.error('--trial-coalesced-return requires --trial-menu-travel')
    if args.trial_menu_travel:
        if any(value is not False for value in (private_cockpit_crossing, trial_native_velocity_5000, route_reset_trial)):
            parser.error('--trial-menu-travel cannot override individual developer settings')
        try:
            args = menu_travel_options(args, menu_observer=args.menu_state is not None and args.company_motion)
        except ValueError as error:
            parser.error(str(error))
        private_cockpit_crossing = trial_native_velocity_5000 = route_reset_trial = True
    if (type(private_cockpit_crossing) is not bool
            or (private_cockpit_crossing and args.menu_state is None)):
        parser.error('private cockpit crossing requires a Linux menu session')
    if args.graphics_config is not None and args.timeout is not None:
        parser.error('--graphics-config requires interactive play without --timeout')
    if args.menu_state is not None and args.company_ship_index is not None:
        parser.error('choose the ship in the multiplayer menu')
    if args.software_vulkan and args.menu_state is None:
        parser.error('--software-vulkan requires the private multiplayer menu')
    if args.trial_native_motion_wake and (args.menu_state is None or not args.company_motion):
        parser.error('--trial-native-motion-wake requires --menu-state and --company-motion')
    if args.trace_motion_transport and (args.menu_state is None or not args.company_motion):
        parser.error('--trace-motion-transport requires --menu-state and --company-motion')
    if args.trial_independent_ship_receipts and not (
            args.menu_state is not None and args.company_motion and args.company_cockpit_playback):
        parser.error('--trial-independent-ship-receipts requires --menu-state, --company-motion '
                     'and automatic --company-cockpit-playback')
    pvp_menu = (args.menu_state is not None and args.company_motion and args.company_cockpit_playback
                and args.company_combat and args.trial_pve_target_index is None)
    for selected, option in ((args.trial_shield_preview, '--trial-shield-preview'),
                             (args.trial_pvp_target_component, '--trial-pvp-target-component')):
        if selected and not pvp_menu:
            parser.error(f'{option} requires an in-game menu join with Company motion, '
                         'automatic cockpit playback and PvP combat')
    if args.trial_pve_target_index is not None and not (
            args.menu_state is not None and args.base_game_only and args.company_combat
            and args.company_motion and args.company_cockpit_playback):
        parser.error('--trial-pve-target-index requires --menu-state, --base-game-only, --company-motion, '
                     '--company-combat and automatic --company-cockpit-playback')
    hold_npc = args.trial_registered_npc_hold or args.trial_registered_npc_align
    try:
        validate_arrival_compensation(args, menu_observer=args.menu_state is not None and args.company_motion)
        validate_route_reset_trial(route_reset_trial, cockpit_observer=(
            args.menu_state is not None and args.company_motion and args.company_cockpit_playback))
        args.route_reset_trial = route_reset_trial
        channel_options = company_channel_options(args)
        trade_options = company_trade_options(args)
        if args.company_ship_index is not None and not 1 <= args.company_ship_index <= 200000:
            raise ValueError('--company-ship-index must be between 1 and 200000')
        company_options = {**channel_options, **trade_options, **company_view_options(args, hold_npc=hold_npc)}
        if private_cockpit_crossing or trial_native_velocity_5000 is not False:
            from authority_menu_same_process import menu_cockpit_flight_enabled, validate_private_cockpit_crossing

            flight = menu_cockpit_flight_enabled(args.company_cockpit_continuous_playback,
                                                 args.company_cockpit_native_velocity, args.company_flight_trail)
            validate_private_cockpit_crossing(private_cockpit_crossing, radar=args.company_cockpit_playback,
                                              flight=flight, travel=trial_native_velocity_5000)
            company_options['private_cockpit_crossing'] = private_cockpit_crossing
            if trial_native_velocity_5000:
                company_options['trial_menu_cockpit_native_velocity_5000'] = True
        if args.trial_pve_target_index is not None:
            from authority_menu_same_process import validate_pve_target_index

            validate_pve_target_index(args.trial_pve_target_index)
            company_options['trial_pve_target_index'] = args.trial_pve_target_index
    except ValueError as error:
        parser.error(str(error))
    if not args.display:
        parser.error('a local X11 or Xwayland DISPLAY is required')

    def selected_index(_ships, _poll):
        return args.company_ship_index

    def joined(index, seat_status=None):
        if seat_status == 'controlled':
            status = f'Joined at the controls of Company ship {index}.'
        elif seat_status == 'aboard':
            status = f'Joined as a passenger aboard Company ship {index}.'
        else:
            status = f'Joined with Company ship {index} assigned.'
        print(f'{status} Close X4 or press Ctrl-C to leave.',
              file=sys.stderr, flush=True)

    args.internal_native_client = True
    args.seed = 276944566
    args.keepalive_interval = 5
    args.archived_identity_fixture = None
    args.archived_identity_fixture_sha256 = None
    args.expected_content_sha256 = None
    try:
        settings = (read_connection_settings(args.connection_file, require_private=True)
                    if args.connection_file is not None else None)
        selector = terminal_company_ship_selector if args.company_ship_index is None else selected_index
        if hold_npc:
            company_options['registered_npc_hold_trial'] = True
        if args.trial_registered_npc_align:
            company_options['registered_npc_alignment_trial'] = True
        if args.menu_state is not None:
            company_options['menu_state'] = args.menu_state
            if args.software_vulkan:
                company_options['software_vulkan_icd'] = native.live.lavapipe_icd()
            if release_private_display is not None:
                company_options['release_private_display'] = release_private_display
        result = native.run(args, player_settings=settings, select_ship=selector, on_admitted=joined,
                            **company_options)
    except GraphicsConfigError as error:
        print(str(error), file=sys.stderr)
        result = dict(success=False, error_class='player_client_refused',
                      error_code='player_graphics_config_unavailable')
    except (OSError, ValueError, RuntimeError, RecursionError, KeyboardInterrupt) as error:
        known = {'explicit_unprivileged_linux_opt_in_required', 'native_main_thread_required',
                 'pinned_game_or_namespace_unavailable', 'local_x11_display_required',
                 'readable_xauthority_required', 'native_udp_compiler_unavailable', 'invalid_native_budget'}
        message = str(error)
        if error.args == (message,) and message in known:
            reason = message
        else:
            reason = 'invalid_connection_file_or_player_options'
        result = dict(success=False, error_class='player_client_refused', error_code=reason)
    if not result['success'] and result.get('error_code') == SessionFull.code:
        print(SessionFull.message, file=sys.stderr)
        return 1
    if not result['success'] and 'error_message' in result:
        print(result['error_message'], file=sys.stderr)
    print(json.dumps(result))
    return 0 if result['success'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
