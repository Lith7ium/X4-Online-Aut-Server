"""CLI/config checks only; no Windows, X4 or network connection."""
import contextlib
from argparse import Namespace
import importlib.util
import io
from itertools import product
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    'fixture_cli', ROOT / 'tools/dev/authority_windows_fixture_client.py')
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)

import authority_client_options as options
from authority.company_ship_selection import CompanyShipChoiceDenied, reserve_company_ship


class FixtureCliTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.connection = self.root / 'connection.json'
        self.settings = dict(server_host='example.invalid', server_port=47050,
                             server_fingerprint='a' * 64, shared_key='b' * 64,
                             file_token='c' * 32, file_slot=1)
        self.connection.write_text(json.dumps(self.settings))

    def test_versioned_invitation_reaches_windows_session_without_download_fields(self):
        stable = {key: value for key, value in self.settings.items()
                  if key not in ('file_token', 'file_slot')}
        self.connection.write_text(json.dumps(dict(stable, version=2)))
        argv = ['--isolated-fixture-test', '--connection-file', str(self.connection),
                '--game', str(self.root / 'game'), '--view-container', str(self.root / 'view'),
                '--out', str(self.root / 'out'), '--network-dll', str(self.root / 'net.dll'),
                '--network-dll-sha256', 'a' * 64, '--choose-company-ship']
        with (patch.object(cli, 'os') as platform,
              patch('authority.windows_fixture_session.run_fixture_session', return_value={}) as session,
              patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace')):
            platform.name = 'nt'
            cli.run(cli.parser().parse_args(argv))
        settings = session.call_args.kwargs
        self.assertEqual(settings['server_fingerprint'], stable['server_fingerprint'])
        self.assertEqual(settings['shared_key'], bytes.fromhex(stable['shared_key']))
        self.assertIsNone(settings['file_token'])
        self.assertIsNone(settings['file_slot'])

        for value in (stable, dict(stable, version=1), dict(stable, version=2, file_slot=1),
                      dict(self.settings, version=2)):
            with self.subTest(fields=sorted(value)):
                self.connection.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    cli.read_connection_settings(self.connection)

    def test_menu_combat_enables_cockpit_health_at_cli_dispatch(self):
        argv = ['--isolated-fixture-test', '--menu', '--base-game-only', '--company-cockpit-playback',
                '--game', str(self.root / 'game'), '--view-container', str(self.root / 'view'),
                '--out', str(self.root / 'out'), '--network-dll', str(self.root / 'net.dll'),
                '--network-dll-sha256', 'a' * 64]
        for enabled in (False, True):
            with (self.subTest(enabled=enabled),
                  patch.object(cli, 'os') as platform,
                  patch('authority_windows_menu_client.run_windows_menu',
                        return_value={'mode': 'windows_main_menu'}) as menu,
                  contextlib.redirect_stdout(io.StringIO())):
                platform.name = 'nt'
                self.assertEqual(cli.main(argv + (['--company-combat'] if enabled else [])), 0)
                menu.assert_called_once()
                self.assertIs(menu.call_args.args[0].company_combat, enabled)
                self.assertIs(menu.call_args.kwargs['trial_cockpit_health'], enabled)

    def test_native_motion_wake_requires_menu_and_can_run_without_incoming_wake(self):
        base = ['--isolated-fixture-test', '--game', str(self.root / 'game'),
                '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        flag = '--trial-native-motion-wake'
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch('authority_windows_menu_client.run_windows_menu') as menu):
            platform.name = 'nt'
            with self.assertRaisesRegex(ValueError, f'{flag} requires --menu'):
                cli.run(parse([*base, '--connection-file', str(self.connection), flag]))
            menu.assert_not_called()
            for remote, local in ((True, False), (False, True), (True, True)):
                options = (['--trial-motion-wake'] if remote else []) + ([flag] if local else [])
                cli.run(parse([*base, '--menu', *options]))
                self.assertIs(menu.call_args.args[0].trial_native_motion_wake, local)
                self.assertIs(menu.call_args.args[0].trial_motion_wake, remote)

    def test_menu_travel_uses_the_same_automatic_flight_and_radar_options_as_linux(self):
        base = ['--isolated-fixture-test', '--game', str(self.root / 'game'),
                '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64,
                '--base-game-only', '--company-cockpit-playback']
        travel = [*base, '--trial-menu-travel']
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch('authority_windows_menu_client.run_windows_menu') as menu):
            platform.name = 'nt'
            for missing in ('--base-game-only', '--company-cockpit-playback'):
                with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, 'trial-menu-travel'):
                    cli.run(parse(['--menu', *[flag for flag in travel if flag != missing]]))
            with self.assertRaisesRegex(ValueError, 'trial-menu-travel'):
                cli.run(parse([*travel, '--connection-file', str(self.connection)]))
            with self.assertRaisesRegex(ValueError, 'trial-menu-travel'):
                cli.run(parse([*base, '--menu', '--trial-coalesced-return']))
            menu.assert_not_called()
            cli.run(parse([*travel, '--menu', '--trial-coalesced-return']))
            self.assertTrue(menu.call_args.args[0].trial_coalesced_return)
            self.assertFalse(menu.call_args.args[0].trial_arrival_compensation)
            with self.assertRaisesRegex(ValueError, 'trial-arrival-compensation'):
                cli.run(parse([*base, '--menu', '--trial-arrival-compensation']))
            cli.run(parse([*travel, '--menu', '--trial-arrival-compensation']))
            self.assertTrue(menu.call_args.args[0].trial_arrival_compensation)
            for requested, flags in ((True, travel), (False, base)):
                original = parse([*flags, '--menu'])
                cli.run(original)
                self.assertFalse(menu.call_args.args[0].trial_coalesced_return)
                self.assertFalse(original.trial_cockpit_crossing)
                args = menu.call_args.args[0]
                for name in ('company_cockpit_continuous_playback', 'company_cockpit_native_velocity',
                             'company_flight_trail', 'company_radar_placement', 'trial_motion_wake',
                             'trial_native_motion_wake', 'trial_cockpit_crossing'):
                    self.assertIs(getattr(args, name), requested, name)
                self.assertIs(menu.call_args.kwargs.get('trial_native_velocity_5000', False), requested)
                self.assertIs(menu.call_args.kwargs.get('route_reset_trial', False), requested)

    def test_cockpit_crossing_requires_complete_menu_flight(self):
        base = ['--isolated-fixture-test', '--game', str(self.root / 'game'),
                '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        flight = ['--company-cockpit-playback', '--company-cockpit-continuous-playback',
                  '--company-cockpit-native-velocity', '--company-flight-trail']
        crossing = '--trial-cockpit-crossing'
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch('authority_windows_menu_client.run_windows_menu') as menu):
            platform.name = 'nt'
            direct = ['--connection-file', str(self.connection), '--company-motion', '--fresh-company-profile']
            with self.assertRaisesRegex(ValueError, f'{crossing} requires --menu'):
                cli.run(parse([*base, *direct, *flight, crossing]))
            for missing in flight:
                options = [flag for flag in flight if flag != missing]
                with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, f'{crossing} requires'):
                    cli.run(parse([*base, '--menu', *options, crossing]))
            menu.assert_not_called()
            for enabled in (False, True):
                options = [crossing] if enabled else []
                cli.run(parse([*base, '--menu', *flight, *options]))
                self.assertIs(menu.call_args.args[0].trial_cockpit_crossing, enabled)

    def test_independent_ship_receipts_require_menu_observation(self):
        base = ['--isolated-fixture-test', '--game', str(self.root / 'game'),
                '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        flag = '--trial-independent-ship-receipts'
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch('authority_windows_menu_client.run_windows_menu') as menu):
            platform.name = 'nt'
            for mode in (['--menu'], ['--connection-file', str(self.connection), '--company-cockpit-playback']):
                with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, f'{flag} requires --menu'):
                    cli.run(parse([*base, *mode, flag]))
            menu.assert_not_called()
            for enabled in (False, True):
                selected = [flag] if enabled else []
                cli.run(parse([*base, '--menu', '--company-cockpit-playback', *selected]))
                self.assertIs(menu.call_args.args[0].trial_independent_ship_receipts, enabled)

    def test_pvp_trials_are_explicit_menu_options(self):
        base = ['--isolated-fixture-test', '--game', str(self.root / 'game'),
                '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64,
                '--company-cockpit-playback']
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch('authority_windows_menu_client.run_windows_menu') as menu):
            platform.name = 'nt'
            for mode in (['--menu'],
                         ['--connection-file', str(self.connection), '--company-combat'],
                         ['--menu', '--company-combat', '--trial-pve-target-index', '943']):
                for flag in ('--trial-shield-preview', '--trial-pvp-target-component'):
                    with self.subTest(mode=mode, flag=flag), self.assertRaisesRegex(ValueError, flag + ' requires'):
                        cli.run(parse([*base, *mode, flag]))
            menu.assert_not_called()
            for selected in ([], ['--trial-shield-preview'], ['--trial-pvp-target-component'],
                             ['--trial-shield-preview', '--trial-pvp-target-component']):
                cli.run(parse([*base, '--menu', '--company-combat', *selected]))
                args = menu.call_args.args[0]
                self.assertIs(args.trial_shield_preview, '--trial-shield-preview' in selected)
                self.assertIs(args.trial_pvp_target_component, '--trial-pvp-target-component' in selected)
                self.assertIs(menu.call_args.kwargs['trial_cockpit_health'], True)

    def test_menu_pve_trial_requires_base_game_automatic_playback_and_explicit_combat(self):
        argv = ['--isolated-fixture-test', '--game', str(self.root / 'game'),
                '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        required = ['--base-game-only', '--company-cockpit-playback', '--company-combat']
        option = '--trial-pve-target-index'
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch('authority_windows_menu_client.run_windows_menu') as menu):
            platform.name = 'nt'
            for missing in required:
                modes = ['--menu', *(flag for flag in required if flag != missing)]
                with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, f'{option} requires'):
                    cli.run(parse([*argv, *modes, option, '943']))
            with self.assertRaisesRegex(ValueError, f'{option} requires --menu'):
                cli.run(parse([*argv, '--connection-file', str(self.connection), *required, option, '943']))
            normal = [*argv, '--menu', *required]
            for invalid in ('0', '200001'):
                with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'between 1 and 200000'):
                    cli.run(parse([*normal, option, invalid]))
            menu.assert_not_called()
            cli.run(parse(normal))
            self.assertIsNone(menu.call_args.args[0].trial_pve_target_index)
            cli.run(parse([*normal, option, '943']))
            self.assertEqual(menu.call_args.args[0].trial_pve_target_index, 943)

    def test_stock_build_opt_in_is_menu_only_and_rejects_unknown_builds(self):
        base = ['--isolated-fixture-test', '--game', str(self.root / 'game'),
                '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        selector = ['--stock-steam-build', '27093066']
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch.object(cli, 'read_connection_settings') as read_invitation,
              patch('authority_windows_menu_client.run_windows_menu') as menu,
              contextlib.redirect_stderr(io.StringIO())):
            platform.name = 'nt'
            with self.assertRaisesRegex(ValueError, '--stock-steam-build requires --menu'):
                cli.run(parse([*base, '--connection-file', str(self.connection), *selector]))
            with self.assertRaises(SystemExit) as invalid:
                parse([*base, '--menu', '--stock-steam-build', '27093067'])
            self.assertEqual(invalid.exception.code, 2)
            read_invitation.assert_not_called()
            menu.assert_not_called()
            cli.run(parse([*base, '--menu']))
            self.assertIsNone(menu.call_args.args[0].stock_steam_build)
            cli.run(parse([*base, '--menu', *selector]))
            self.assertEqual(menu.call_args.args[0].stock_steam_build, '27093066')

    def test_menu_radar_placement_requires_automatic_cockpit_playback(self):
        base = ['--isolated-fixture-test', '--menu', '--base-game-only', '--game', str(self.root / 'game'),
                '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch('authority_windows_menu_client.run_windows_menu') as menu):
            platform.name = 'nt'
            with self.assertRaisesRegex(ValueError, 'requires automatic --company-cockpit-playback'):
                cli.run(parse([*base, '--company-radar-placement']))
            menu.assert_not_called()
            cli.run(parse([*base, '--company-cockpit-playback', '--company-radar-placement']))
            self.assertTrue(menu.call_args.args[0].company_radar_placement)

    def test_find_game_uses_packaged_steam_libraries_with_spaces(self):
        from lockstep.launcher import game

        steamapps = self.root / 'Steam root' / 'steamapps'
        library = self.root / 'Alternate Steam Libräry'
        installed = library / 'steamapps/common/X4 Foundations'
        steamapps.mkdir(parents=True)
        installed.mkdir(parents=True)
        (steamapps / 'libraryfolders.vdf').write_text(
            f'"libraryfolders" {{ "1" {{ "path" "{library}" }} }}', encoding='utf-8')
        (steamapps / 'appmanifest_392160.acf').touch()
        (installed / 'X4.exe').touch()
        output, errors = io.StringIO(), io.StringIO()
        with (patch.object(game, 'steam_root', return_value=steamapps.parent),
              contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors)):
            self.assertEqual(cli.main(['--find-game']), 1)
            self.assertEqual(output.getvalue(), '')
            self.assertIn('Pass -Game', errors.getvalue())

            (library / 'steamapps/appmanifest_392160.acf').touch()
            self.assertEqual(cli.main(['--find-game']), 0)
        self.assertEqual(json.loads(output.getvalue()), {'game': str(installed.resolve())})

    def test_explicit_game_bypasses_steam_discovery(self):
        from lockstep.launcher import game

        installed = self.root / 'Explicit X4'
        arguments = ['--connection-file', str(self.connection), '--game', str(installed),
                     '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                     '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        with (patch.object(game, 'find_install') as discover, patch.object(cli, 'run', return_value={}) as run,
              contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(cli.main(arguments), 0)
        discover.assert_not_called()
        self.assertEqual(run.call_args.args[0].game, installed)

    def test_executable_mismatch_is_printed_without_paths_or_invitation(self):
        from authority.windows_fixture_workspace import WindowsExecutableMismatch, verify_windows_executable
        from lockstep.launcher import game

        image = self.root / 'X4.exe'
        image.write_bytes(b'changed test image')
        with patch.object(game, 'verify_exe', side_effect=SystemExit(str(image))):
            with self.assertRaises(WindowsExecutableMismatch) as rejected:
                verify_windows_executable(self.root)
        arguments = ['--connection-file', str(self.connection), '--game', str(self.root),
                     '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                     '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        output, errors = io.StringIO(), io.StringIO()
        with (patch.object(cli, 'run', side_effect=rejected.exception),
              contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors)):
            self.assertEqual(cli.main(arguments), 1)
        self.assertEqual(output.getvalue(), '')
        self.assertIn('pinned Windows X4.exe', errors.getvalue())
        self.assertIn('with SHA-256', errors.getvalue())
        self.assertNotIn(str(self.root), errors.getvalue())
        self.assertNotIn(self.settings['shared_key'], errors.getvalue())

    def test_pilot_summary_matches_console_even_if_persistence_fails(self):
        arguments = ['--isolated-fixture-test', '--play-until-exit', '--company-ship-index', '18',
                     '--connection-file', str(self.connection), '--game', str(self.root / 'game'),
                     '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                     '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]

        def finish(*, on_stage, **_):
            on_stage('participant_admitted', 18)
            return {'profile_id': 45841, 'owned_cleanup_confirmed': True}

        for write_error in (None, OSError('PRIVATE_PATH')):
            with self.subTest(write_error=write_error):
                output, errors = io.StringIO(), io.StringIO()
                with (patch.object(cli, 'os') as platform,
                      patch('authority.windows_fixture_session.run_fixture_session', side_effect=finish),
                      patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace') as workspace,
                      contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors)):
                    platform.name = 'nt'
                    writer = workspace.return_value.write_pilot_result
                    writer.side_effect = write_error
                    self.assertEqual(cli.main(arguments), 0)
                final = json.loads(output.getvalue().splitlines()[-1])
                writer.assert_called_once_with(final)
                self.assertEqual(final['status'], 'fixture_observation_complete')
                self.assertEqual(final['confirmed_stages'], {'participant_admitted': 18})
                self.assertNotIn('PRIVATE_PATH', errors.getvalue())
                self.assertEqual(bool(errors.getvalue()), write_error is not None)

    def test_interrupted_pilot_keeps_only_allowlisted_counts_and_preserves_error(self):
        arguments = ['--isolated-fixture-test', '--play-until-exit', '--company-ship-index', '18',
                     '--connection-file', str(self.connection), '--game', str(self.root / 'game'),
                     '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                     '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]

        def interrupt(*, failure_stats, **_):
            failure_stats.update(
                company_motion={'samples_acknowledged': 8, 'last_acknowledged_sample': self.settings},
                company_observer={'samples_confirmed': 3, 'snapshots_received': 999},
                company_combat={'confirmed': 2, 'observed': 4, 'rejected': -1, 'unknown': True},
                company_cockpit_health={'expired': 0, 'delivered': self.settings['shared_key']},
                company_motion_failure=self.settings['shared_key'])
            raise KeyboardInterrupt(self.settings['shared_key'])

        with (patch.object(cli, 'os') as platform,
              patch('authority.windows_fixture_session.run_fixture_session', side_effect=interrupt),
              patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace') as workspace,
              contextlib.redirect_stderr(io.StringIO()) as errors):
            platform.name = 'nt'
            self.assertEqual(cli.main(arguments), 1)
        workspace.return_value.write_pilot_result.assert_called_once_with({
            'status': 'failed', 'success': False, 'error_type': 'KeyboardInterrupt',
            'company_motion': {'samples_acknowledged': 8},
            'company_observer': {'samples_confirmed': 3},
            'company_combat': {'confirmed': 2, 'observed': 4},
            'company_cockpit_health': {'expired': 0},
        })
        self.assertNotIn(self.settings['shared_key'], errors.getvalue())
        self.assertEqual(json.loads(errors.getvalue())['error_type'], 'KeyboardInterrupt')

    def test_failure_diagnostics_are_best_effort_and_ignore_empty_runs(self):
        workspace = Mock()
        workspace.write_pilot_result.side_effect = OSError('private directory')
        original = TimeoutError('private request')
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            for samples in (None, 0):
                with self.assertRaises(TimeoutError) as caught, cli._interrupted_pilot(workspace) as stats:
                    stats['company_motion'] = {'samples_acknowledged': samples}
                    raise original
                self.assertIs(caught.exception, original)
        workspace.write_pilot_result.assert_called_once()
        self.assertNotIn('private', errors.getvalue())

    def test_menu_persists_same_sanitized_report_as_console(self):
        arguments = ['--isolated-fixture-test', '--menu', '--game', str(self.root / 'game'),
                     '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                     '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        workspace = Mock()

        def run_menu(_args, *, on_stage, persist_result, failure_context, trial_cockpit_health=False):
            self.assertIs(failure_context, cli._interrupted_pilot)
            on_stage('menu_pid_retained')
            result = {'success': True, 'mode': 'windows_main_menu', 'admitted_sessions': 2,
                      'company_motion': {'samples_acknowledged': 5},
                      'company_combat': {'confirmed': 1}}
            persist_result(workspace, result)
            return result

        with (patch.object(cli, 'os') as platform,
              patch('authority_windows_menu_client.run_windows_menu', side_effect=run_menu),
              contextlib.redirect_stdout(io.StringIO()) as output):
            platform.name = 'nt'
            self.assertEqual(cli.main(arguments), 0)
        final = json.loads(output.getvalue().splitlines()[-1])
        workspace.write_pilot_result.assert_called_once_with(final)
        self.assertEqual(final['status'], 'menu_session_complete')
        self.assertEqual(final['confirmed_stages'], {'menu_pid_retained': True})

    def test_connection_decodes_only_expected_fields(self):
        settings = cli.read_connection_settings(self.connection)
        self.assertEqual(settings, self.settings | {'shared_key': bytes.fromhex('b' * 64)})
        for changes in ({'file_slot': True}, {'extra': 'secret'}, {'shared_key': 'short'}):
            with self.subTest(changes=changes):
                self.connection.write_text(json.dumps(self.settings | changes))
                with self.assertRaises(ValueError):
                    cli.read_connection_settings(self.connection)
        self.connection.write_text('{"shared_key":"one","shared_key":"two"}')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            cli.read_connection_settings(self.connection)

    def test_connection_bound_and_reparse_rejection(self):
        self.connection.write_bytes(b' ' * 4097)
        with self.assertRaisesRegex(ValueError, 'bounded'):
            cli.read_connection_settings(self.connection)
        from types import SimpleNamespace
        import stat
        with patch.object(Path, 'lstat', return_value=SimpleNamespace(
                st_mode=stat.S_IFREG, st_size=100, st_file_attributes=0x400)):
            with self.assertRaises(ValueError):
                cli.read_connection_settings(self.connection)

    def test_connection_rejects_replacement_between_metadata_check_and_open(self):
        replacement = self.root / 'replacement.json'
        replacement.write_bytes(self.connection.read_bytes())
        open_file = os.open

        def open_replacement(path, flags):
            self.assertEqual(Path(path), self.connection)
            replacement.replace(self.connection)
            return open_file(path, flags)

        with patch.object(options.os, 'open', side_effect=open_replacement):
            with self.assertRaisesRegex(ValueError, 'changed before opening'):
                cli.read_connection_settings(self.connection)

    def test_observation_window_starts_at_first_admitted_poll(self):
        window = cli.ObservationWindow(30)
        with patch.object(cli.time, 'monotonic', side_effect=(100, 129, 130)):
            self.assertFalse(window())
            self.assertFalse(window())
            self.assertTrue(window())

    def test_motion_config_is_explicit_bounded_and_fixture_checked(self):
        path = self.root / 'motion.json'
        request = {'generation': '1' * 32, 'indices': [1318], 'timeout': 5,
                   'saved_playback_fixture': 'recovery_enh_870'}
        path.write_text(json.dumps(request))
        self.assertEqual(cli.read_motion_request(path), request)
        for invalid in (None, {**request, 'indices': [1]}, {**request, 'timeout': 30},
                        {**request, 'generation': 'bad'}, {**request, 'extra': True}):
            with self.subTest(invalid=invalid):
                path.write_text(json.dumps(invalid))
                with self.assertRaises(ValueError):
                    cli.read_motion_request(path)

    def test_motion_request_counts_both_ipc_deadlines_in_overall_limit(self):
        from authority.windows_fixture_session import validate_motion_request
        request = {'generation': '1' * 32, 'indices': [1318], 'timeout': 30}
        validate_motion_request(request, participant_timeout=239)
        with self.assertRaisesRegex(ValueError, 'bounded'):
            validate_motion_request(request, participant_timeout=240)

    def test_failure_does_not_print_exception_text_or_credentials(self):
        arguments = ['--connection-file', str(self.connection), '--game', str(self.root / 'game'),
                     '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                     '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        output = io.StringIO()
        with patch.object(cli, 'run', side_effect=RuntimeError('PRIVATE_CREDENTIAL')):
            with contextlib.redirect_stderr(output):
                self.assertEqual(cli.main(arguments), 1)
        report = json.loads(output.getvalue())
        self.assertEqual(report['error_type'], 'RuntimeError')
        self.assertEqual(report['status'], 'failed')
        self.assertNotIn('PRIVATE_CREDENTIAL', output.getvalue())

    def test_cli_reports_session_full_from_remote_client(self):
        arguments = ['--connection-file', str(self.connection), '--game', str(self.root / 'game'),
                     '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                     '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        with (patch.object(cli, 'run', side_effect=cli.SessionFull('private detail')),
              contextlib.redirect_stdout(io.StringIO()) as stdout,
              contextlib.redirect_stderr(io.StringIO()) as stderr):
            self.assertEqual(cli.main(arguments), 1)
        self.assertEqual(stderr.getvalue(), 'Session Full\n')
        self.assertEqual(stdout.getvalue(), '')

    def test_cli_reports_fixed_checkpoint_refusal(self):
        arguments = ['--connection-file', str(self.connection), '--game', str(self.root / 'game'),
                     '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                     '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        refusal = cli.CheckpointLoadRefused('checkpoint_extensions_unavailable')
        refusal.add_note('PRIVATE_CLEANUP_DETAIL')
        with (patch.object(cli, 'run', side_effect=refusal),
              contextlib.redirect_stdout(io.StringIO()) as stdout,
              contextlib.redirect_stderr(io.StringIO()) as stderr):
            self.assertEqual(cli.main(arguments), 1)
        self.assertEqual(stdout.getvalue(), '')
        report = json.loads(stderr.getvalue())
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(report['reason'], 'checkpoint_extensions_unavailable')
        self.assertEqual(report['message'], 'The downloaded checkpoint requires X4 extensions that are unavailable.')
        self.assertNotIn('PRIVATE_CLEANUP_DETAIL', stderr.getvalue())

    def test_terminal_selector_explains_lost_choice_and_prompts_again(self):
        first = dict(ship_index=7, code='ABC-123', name='Scout', sector_macro='sector_01_macro')
        second = dict(ship_index=8, code='DEF-456', name='Courier', sector_macro='sector_01_macro')
        owner = Mock()
        owner.list_company_ships.side_effect = [(first, second), (second,)]
        owner.choose_company_ship.side_effect = [CompanyShipChoiceDenied('company_ship_unavailable'), second]
        with (patch('builtins.input', side_effect=['7', '8']),
              contextlib.redirect_stderr(io.StringIO()) as stderr):
            self.assertEqual(reserve_company_ship(owner, cli.terminal_company_ship_selector), 8)
        listing = stderr.getvalue()
        first_prompt = listing.index('Available company ships')
        rejection = listing.index('Company ship 7 is no longer available.')
        second_prompt = listing.index('Available company ships', first_prompt + 1)
        self.assertLess(rejection, second_prompt)
        self.assertNotIn('ABC-123', listing[second_prompt:])
        self.assertIn('DEF-456', listing[second_prompt:])

    def test_terminal_selector_explains_empty_catalogue_without_prompting(self):
        owner = Mock()
        owner.list_company_ships.return_value = ()
        with (patch('builtins.input') as read,
              contextlib.redirect_stderr(io.StringIO()) as stderr):
            with self.assertRaisesRegex(CompanyShipChoiceDenied, '^no_free_company_ships$'):
                reserve_company_ship(owner, cli.terminal_company_ship_selector)
        self.assertEqual(stderr.getvalue(),
                         'No company ships are free. Try joining again when one is available.\n')
        read.assert_not_called()
        owner.choose_company_ship.assert_not_called()

    def test_final_failure_preserves_live_confirmations(self):
        arguments = ['--connection-file', str(self.connection), '--game', str(self.root / 'game'),
                     '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                     '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        def late_failure(args, *, on_stage, confirmed_stages):
            on_stage('cockpit_control_confirmed', 18)
            on_stage('participant_admitted')
            on_stage('first_local_resume_confirmed')
            on_stage('first_local_motion_datagram_matched')
            on_stage('first_local_motion_peer_verified')
            on_stage('first_local_own_pose_validated')
            raise RuntimeError('PRIVATE_CREDENTIAL')

        output, errors = io.StringIO(), io.StringIO()
        with (patch.object(cli, 'run', side_effect=late_failure), contextlib.redirect_stdout(output),
              contextlib.redirect_stderr(errors)):
            self.assertEqual(cli.main(arguments), 1)
        progress = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(progress, [
            {'status': 'pilot_progress', 'stage': 'cockpit_control_confirmed', 'ship_index': 18},
            {'status': 'pilot_progress', 'stage': 'participant_admitted'},
            {'status': 'pilot_progress', 'stage': 'first_local_resume_confirmed'},
            {'status': 'pilot_progress', 'stage': 'first_local_motion_datagram_matched'},
            {'status': 'pilot_progress', 'stage': 'first_local_motion_peer_verified'},
            {'status': 'pilot_progress', 'stage': 'first_local_own_pose_validated'}])
        report = json.loads(errors.getvalue())
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(report['confirmed_stages'], {
            'cockpit_control_confirmed': 18, 'participant_admitted': True,
            'first_local_resume_confirmed': True, 'first_local_motion_datagram_matched': True,
            'first_local_motion_peer_verified': True, 'first_local_own_pose_validated': True,
        })
        self.assertNotIn('PRIVATE_CREDENTIAL', errors.getvalue())

    def test_missing_opt_in_refuses_before_reading_credentials(self):
        args = type('Arguments', (), {'isolated_fixture_test': False})()
        with patch.object(cli, 'read_connection_settings') as reader:
            with self.assertRaises(ValueError):
                cli.run(args)
        reader.assert_not_called()

    def test_cockpit_playback_cli_options_require_company_motion_and_are_exclusive(self):
        base = ['--isolated-fixture-test', '--connection-file', str(self.connection),
                '--game', str(self.root / 'game'), '--view-container', str(self.root / 'view'),
                '--out', str(self.root / 'out'), '--network-dll', str(self.root / 'net.dll'),
                '--network-dll-sha256', 'a' * 64]
        parsed = cli.parser().parse_args([*base, '--company-motion', '--company-cockpit-playback'])
        self.assertTrue(parsed.company_cockpit_playback)
        self.assertIsNone(parsed.company_cockpit_playback_index)
        with patch.object(cli, 'os') as platform, \
                patch('authority.windows_fixture_session.run_fixture_session', return_value={}) as run_session, \
                patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace'):
            platform.name = 'nt'
            observe = ['--observe-registered-npc', '42', 'NPC-042']
            cli.run(cli.parser().parse_args([*base, '--company-motion', *observe]))
            self.assertEqual(run_session.call_args.kwargs['observed_npc'], (42, 'NPC-042'))
            self.assertNotIn('company_combat', run_session.call_args.kwargs)
            self.assertNotIn('observe_npc_health', run_session.call_args.kwargs)
            for incomplete in (observe, ['--base-game-only']):
                with self.assertRaisesRegex(ValueError, '--trial-npc-health requires'):
                    cli.run(cli.parser().parse_args([*base, '--company-motion', *incomplete, '--trial-npc-health']))
            cli.run(cli.parser().parse_args([*base, '--base-game-only', '--company-motion', *observe,
                                             '--trial-npc-health']))
            self.assertTrue(run_session.call_args.kwargs['observe_npc_health'])
            cli.run(cli.parser().parse_args([*base, '--company-motion', '--company-combat', '--combat-capture']))
            self.assertTrue(run_session.call_args.kwargs['company_combat'])
            self.assertTrue(run_session.call_args.kwargs['combat_capture'])
            with self.assertRaisesRegex(ValueError, '--company-combat requires --company-motion'):
                cli.run(cli.parser().parse_args([*base, '--company-combat']))
            measure = ['--company-motion', '--company-ship-index', '1073', '--observe-registered-npc',
                       '943', 'MFQ-419', '--trial-registered-npc-measurement']
            cli.run(cli.parser().parse_args([*base, '--base-game-only', *measure]))
            self.assertTrue(run_session.call_args.kwargs['registered_npc_local_measurement'])
            with self.assertRaisesRegex(ValueError, 'vanilla pilot'):
                cli.run(cli.parser().parse_args([*base, *measure]))
            cli.run(parsed)
            self.assertNotIn('cockpit_continuous_playback', run_session.call_args.kwargs)
            self.assertNotIn('private_map_marker', run_session.call_args.kwargs)
            marker = '--company-map-marker'
            cli.run(cli.parser().parse_args([*base, '--company-motion', marker]))
            self.assertIs(run_session.call_args.kwargs['private_map_marker'], True)
            self.assertNotIn('cockpit_radar_playback', run_session.call_args.kwargs)
            for extra in ([marker], ['--company-motion', marker, *observe]):
                with self.assertRaisesRegex(ValueError, '--company-map-marker requires --company-motion'):
                    cli.run(cli.parser().parse_args([*base, *extra]))
            recovery = '--company-cockpit-continuous-playback'
            cli.run(cli.parser().parse_args([*base, '--company-motion', '--company-cockpit-playback', recovery]))
            self.assertIs(run_session.call_args.kwargs['cockpit_continuous_playback'], True)
            with self.assertRaisesRegex(ValueError, 'requires --company-motion and --company-cockpit-playback'):
                cli.run(cli.parser().parse_args([*base, '--company-motion', '--company-cockpit-playback-index', '1074', recovery]))
            with self.assertRaisesRegex(ValueError, 'requires company motion'):
                cli.run(cli.parser().parse_args([*base, '--company-cockpit-playback']))
        self.assertTrue(run_session.call_args.kwargs['company_motion'])
        self.assertTrue(run_session.call_args.kwargs['cockpit_radar_playback'])
        self.assertNotIn('company_hull_playback_index', run_session.call_args.kwargs)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.parser().parse_args([*base, '--company-motion', '--company-cockpit-playback',
                                     '--company-cockpit-playback-index', '1074'])

    def test_company_feature_normalization_for_all_valid_boolean_combinations(self):
        trade_modes = [(False, False, False, False, False)] + [
            (True, fleet, trade, sales, undock)
            for fleet, (trade, sales), undock in product(
                (False, True), ((False, False), (True, False), (True, True)), (False, True))
        ]
        names = ('company_motion', 'company_combat', 'combat_capture',
                 'company_purchases', 'company_fleet_orders', 'company_trade_view',
                 'company_sales', 'company_undock_test')
        for (motion, combat), capture, trade in product(
                ((False, False), (True, False), (True, True)), (False, True), trade_modes):
            switches = dict(zip(names, (motion, combat, capture, *trade), strict=True))
            args = Namespace(**switches)
            with self.subTest(switches=switches):
                self.assertEqual(options.company_channel_options(args) | options.company_trade_options(args),
                                 {name: True for name, enabled in switches.items() if enabled})

    def test_company_fixture_forwards_all_enabled_features_together(self):
        base = ['--isolated-fixture-test', '--connection-file', str(self.connection),
                '--game', str(self.root / 'game'), '--view-container', str(self.root / 'view'),
                '--out', str(self.root / 'out'), '--network-dll', str(self.root / 'net.dll'),
                '--network-dll-sha256', 'a' * 64]
        features = ('company_motion', 'company_combat', 'combat_capture', 'company_purchases',
                    'company_fleet_orders', 'company_trade_view', 'company_sales', 'company_undock_test',
                    'play_until_exit', 'trial_motion_wake')
        flags = ['--' + name.replace('_', '-') for name in features]
        with (patch.object(cli, 'os') as platform,
              patch('authority.windows_fixture_session.run_fixture_session', return_value={}) as session,
              patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace')):
            platform.name = 'nt'
            cli.run(cli.parser().parse_args(base))
            self.assertTrue(set(features).isdisjoint(session.call_args.kwargs))
            with self.assertRaisesRegex(ValueError, '--trial-motion-wake requires --company-motion'):
                cli.run(cli.parser().parse_args([*base, '--trial-motion-wake']))
            cli.run(cli.parser().parse_args([*base, *flags, '--company-cockpit-playback-index', '1074']))
            forwarded = session.call_args.kwargs
            self.assertEqual({name: forwarded[name] for name in features}, dict.fromkeys(features, True))
            self.assertIs(forwarded['cockpit_radar_playback'], True)
            self.assertEqual(forwarded['company_hull_playback_index'], 1074)

    def test_radar_placement_requires_automatic_playback_and_a_fresh_company_profile(self):
        base = ['--isolated-fixture-test', '--connection-file', str(self.connection),
                '--game', str(self.root / 'game'), '--view-container', str(self.root / 'view'),
                '--out', str(self.root / 'out'), '--network-dll', str(self.root / 'net.dll'),
                '--network-dll-sha256', 'a' * 64]
        parse = cli.parser().parse_args
        automatic = ['--company-motion', '--company-cockpit-playback', '--fresh-company-profile']
        with (patch.object(cli, 'os') as platform,
              patch('authority.windows_fixture_session.run_fixture_session') as session,
              patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace') as workspace):
            platform.name = 'nt'
            for invalid in (automatic[:-1], [automatic[0], automatic[2]],
                            ['--company-motion', '--company-cockpit-playback-index', '7', '--fresh-company-profile']):
                with self.subTest(flags=invalid), self.assertRaisesRegex(ValueError, '--company-radar-placement'):
                    cli.run(parse([*base, *invalid, '--company-radar-placement']))
            workspace.assert_not_called()
            session.assert_not_called()
            cli.run(parse([*base, *automatic]))
            self.assertNotIn('private_radar_placement', session.call_args.kwargs)
            cli.run(parse([*base, *automatic, '--company-radar-placement']))
            self.assertTrue(session.call_args.kwargs['private_radar_placement'])
            self.assertTrue(workspace.call_args.kwargs['fresh_company_profile'])

    def test_flight_trail_requires_automatic_continuous_playback(self):
        base = ['--isolated-fixture-test', '--connection-file', str(self.connection),
                '--game', str(self.root / 'game'), '--view-container', str(self.root / 'view'),
                '--out', str(self.root / 'out'), '--network-dll', str(self.root / 'net.dll'),
                '--network-dll-sha256', 'a' * 64, '--company-motion']
        parse = cli.parser().parse_args
        continuous = '--company-cockpit-continuous-playback'
        trail = '--company-flight-trail'
        with (patch.object(cli, 'os') as platform,
              patch('authority.windows_fixture_session.run_fixture_session') as session,
              patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace')):
            platform.name = 'nt'
            with self.assertRaisesRegex(ValueError, '--company-flight-trail requires'):
                cli.run(parse([*base, '--company-cockpit-playback', trail]))
            with self.assertRaisesRegex(ValueError, '--company-cockpit-continuous-playback requires'):
                cli.run(parse([*base, '--company-cockpit-playback-index', '7', continuous, trail]))
            session.assert_not_called()
            automatic = [*base, '--company-cockpit-playback', continuous]
            cli.run(parse(automatic))
            self.assertNotIn('flight_trail_trial', session.call_args.kwargs)
            cli.run(parse([*automatic, trail]))
            self.assertIs(session.call_args.kwargs['flight_trail_trial'], True)
            self.assertNotIn('cockpit_native_velocity', session.call_args.kwargs)

    def test_native_velocity_requires_fresh_automatic_cockpit_and_is_independent_of_flight_trail(self):
        base = ['--isolated-fixture-test', '--connection-file', str(self.connection),
                '--game', str(self.root / 'game'), '--view-container', str(self.root / 'view'),
                '--out', str(self.root / 'out'), '--network-dll', str(self.root / 'net.dll'),
                '--network-dll-sha256', 'a' * 64, '--company-motion']
        parse = cli.parser().parse_args
        fresh = '--fresh-company-profile'
        automatic = '--company-cockpit-playback'
        velocity = '--company-cockpit-native-velocity'
        with (patch.object(cli, 'os') as platform,
              patch.object(cli, 'read_connection_settings', wraps=cli.read_connection_settings) as read_settings,
              patch('authority.windows_fixture_session.run_fixture_session') as session,
              patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace') as workspace):
            platform.name = 'nt'
            for invalid in ([automatic], [fresh], [fresh, '--company-cockpit-playback-index', '7'],
                            [fresh, '--company-hull-playback-index', '7'],
                            [fresh, '--observe-registered-npc', '42', 'NPC-042']):
                with self.subTest(flags=invalid), self.assertRaisesRegex(ValueError, velocity):
                    cli.run(parse([*base, *invalid, velocity]))
            read_settings.assert_not_called()
            session.assert_not_called()
            workspace.assert_not_called()
            cli.run(parse([*base, fresh, automatic]))
            self.assertNotIn('cockpit_native_velocity', session.call_args.kwargs)
            cli.run(parse([*base, fresh, automatic, '--company-cockpit-continuous-playback', velocity]))
            self.assertIs(session.call_args.kwargs['cockpit_native_velocity'], True)
            self.assertTrue(workspace.call_args.kwargs['fresh_company_profile'])
            self.assertNotIn('flight_trail_trial', session.call_args.kwargs)
            self.assertNotIn('private_radar_placement', session.call_args.kwargs)

    def test_fresh_company_profile_requires_explicit_seat_join_and_no_legacy_motion(self):
        base = ['--isolated-fixture-test', '--connection-file', str(self.connection),
                '--game', str(self.root / 'game'), '--view-container', str(self.root / 'view'),
                '--out', str(self.root / 'out'), '--network-dll', str(self.root / 'net.dll'),
                '--network-dll-sha256', 'a' * 64]
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch('authority.windows_fixture_session.run_fixture_session', return_value={}) as session,
              patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace') as workspace,
              patch.object(cli, 'read_connection_settings', wraps=cli.read_connection_settings) as read_settings):
            platform.name = 'nt'
            for flags in ([], ['--play-until-exit'],
                          ['--choose-company-ship', '--motion-config', str(self.root / 'motion.json')]):
                with self.subTest(flags=flags), self.assertRaisesRegex(ValueError, 'Company seat join'):
                    cli.run(parse([*base, '--fresh-company-profile', *flags]))
            read_settings.assert_not_called()
            workspace.assert_not_called()
            session.assert_not_called()
            for flags in (['--choose-company-ship'], ['--company-ship-index', '2'],
                          ['--company-motion'], ['--company-purchases']):
                with self.subTest(flags=flags):
                    cli.run(parse([*base, '--fresh-company-profile', *flags]))
                    self.assertTrue(workspace.call_args.kwargs['fresh_company_profile'])
                    self.assertTrue(session.call_args.kwargs['require_registry_snapshot'])
            cli.run(parse([*base, '--company-ship-index', '2']))
            self.assertNotIn('fresh_company_profile', workspace.call_args.kwargs)

    def test_graphics_config_is_for_company_play_until_exit(self):
        base = ['--isolated-fixture-test', '--connection-file', str(self.connection),
                '--game', str(self.root / 'game'), '--view-container', str(self.root / 'view'),
                '--out', str(self.root / 'out'), '--network-dll', str(self.root / 'net.dll'),
                '--network-dll-sha256', 'a' * 64, '--company-ship-index', '2']
        source = self.root / 'X4 settings' / 'config.xml'
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch('authority.windows_fixture_session.run_fixture_session', return_value={}),
              patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace') as workspace):
            platform.name = 'nt'
            with self.assertRaisesRegex(ValueError, 'Company play-until-exit'):
                cli.run(parse([*base, '--graphics-config', str(source)]))
            with self.assertRaisesRegex(ValueError, 'absolute path'):
                cli.run(parse([*base, '--play-until-exit', '--graphics-config', 'config.xml']))
            workspace.assert_not_called()
            cli.run(parse(base))
            self.assertEqual(workspace.call_args.kwargs, {})
            cli.run(parse([*base, '--play-until-exit']))
            self.assertEqual(workspace.call_args.kwargs,
                             {'use_pilot_graphics': True, 'graphics_config': None})
            cli.run(parse([*base, '--play-until-exit', '--graphics-config', str(source)]))
            self.assertEqual(workspace.call_args.kwargs,
                             {'use_pilot_graphics': True, 'graphics_config': source})

    def test_main_reports_safe_graphics_config_error(self):
        args = ['--connection-file', str(self.connection), '--game', str(self.root / 'game'),
                '--view-container', str(self.root / 'view'), '--out', str(self.root / 'out'),
                '--network-dll', str(self.root / 'net.dll'), '--network-dll-sha256', 'a' * 64]
        errors = io.StringIO()
        with (patch.object(cli, 'run', side_effect=cli.GraphicsConfigError('Pass -GraphicsConfig.')),
              contextlib.redirect_stderr(errors)):
            self.assertEqual(cli.main(args), 1)
        self.assertEqual(errors.getvalue(), 'Pass -GraphicsConfig.\n')

    def test_fleet_orders_require_purchase_and_reach_the_fixture_session(self):
        args = ['--isolated-fixture-test', '--connection-file', str(self.connection),
                '--game', str(self.root / 'game'), '--view-container', str(self.root / 'view'),
                '--out', str(self.root / 'out'), '--network-dll', str(self.root / 'net.dll'),
                '--network-dll-sha256', 'a' * 64, '--company-fleet-orders']
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch('authority.windows_fixture_session.run_fixture_session', return_value={}) as session,
              patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace') as workspace):
            platform.name = 'nt'
            with self.assertRaisesRegex(ValueError, '--company-fleet-orders requires --company-purchases'):
                cli.run(parse(args))
            session.assert_not_called()
            workspace.assert_not_called()
            cli.run(parse([*args, '--company-purchases']))
        self.assertIs(session.call_args.kwargs['company_fleet_orders'], True)
        self.assertIs(session.call_args.kwargs['company_purchases'], True)
        self.assertNotIn('company_trade_view', session.call_args.kwargs)

    def test_combat_capture_is_opt_in_for_an_admitted_company_seat(self):
        base = ['--isolated-fixture-test', '--connection-file', str(self.connection),
                '--game', str(self.root / 'game'), '--view-container', str(self.root / 'view'),
                '--out', str(self.root / 'out'), '--network-dll', str(self.root / 'net.dll'),
                '--network-dll-sha256', 'a' * 64]
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch('authority.windows_fixture_session.run_fixture_session', return_value={}) as session,
              patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace')):
            platform.name = 'nt'
            with self.assertRaisesRegex(ValueError, '--combat-capture requires a Company seat join'):
                cli.run(parse([*base, '--combat-capture']))
            session.assert_not_called()
            cli.run(parse([*base, '--company-ship-index', '2']))
            self.assertNotIn('combat_capture', session.call_args.kwargs)
            cli.run(parse([*base, '--company-ship-index', '2', '--combat-capture']))
            self.assertIs(session.call_args.kwargs['combat_capture'], True)
            self.assertTrue(session.call_args.kwargs['require_registry_snapshot'])

    def test_sales_require_purchase_and_market_view_and_reach_session(self):
        base = ['--isolated-fixture-test', '--connection-file', str(self.connection),
                '--game', str(self.root / 'game'), '--view-container', str(self.root / 'view'),
                '--out', str(self.root / 'out'), '--network-dll', str(self.root / 'net.dll'),
                '--network-dll-sha256', 'a' * 64]
        parse = cli.parser().parse_args
        with (patch.object(cli, 'os') as platform,
              patch('authority.windows_fixture_session.run_fixture_session', return_value={}) as session,
              patch('authority.windows_fixture_workspace.WindowsFixtureWorkspace') as workspace):
            platform.name = 'nt'
            for prerequisite in ([], ['--company-purchases'], ['--company-trade-view']):
                with self.subTest(prerequisite=prerequisite), self.assertRaisesRegex(ValueError, '--company-sales requires'):
                    cli.run(parse([*base, '--company-sales', *prerequisite]))
            session.assert_not_called()
            workspace.assert_not_called()
            normal = [*base, '--company-purchases', '--company-trade-view']
            cli.run(parse(normal))
            self.assertNotIn('company_sales', session.call_args.kwargs)
            cli.run(parse([*normal, '--company-sales']))
            self.assertIs(session.call_args.kwargs['company_sales'], True)


if __name__ == '__main__':
    unittest.main()
