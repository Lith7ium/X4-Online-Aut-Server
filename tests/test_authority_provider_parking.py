"""Exercise the GPU-free provider wrapper without opening X4 or a display."""
from contextlib import contextmanager, nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools/dev'))
import authority_provider_server as provider
import authority_software_vulkan as software_vulkan
from authority.company_ships import CompanyShip

ARGS = ['--game', '/private/game', '--store', '/private/source/checkpoints',
        '--out', '/private/prep']


class ProviderParkingTest(unittest.TestCase):
    def test_preflight_rendering_failure_never_starts_world(self):
        icd = Mock(spec=Path)
        with (patch.object(provider.shutil, 'which', side_effect=lambda name: name),
              patch.object(provider.os, 'geteuid', return_value=1000),
              patch.object(provider, 'lavapipe_icd', return_value=icd),
              patch.object(provider, 'check_preflight') as check,
              patch.object(provider, 'check_rendering', side_effect=RuntimeError('namespace denied')) as render,
              patch.object(provider.supervisor, 'main') as start,
              redirect_stderr(StringIO()) as stderr):
            self.assertEqual(provider.main([*ARGS, '--preflight', '--trial-llvmpipe-four-workers',
                                            '--trial-llvmpipe-no-raster']), 1)
        check.assert_called_once_with(Path('/private/game'))
        render.assert_called_once_with('Xvfb', 'xauth', 'xdpyinfo', icd.resolve.return_value)
        start.assert_not_called()
        self.assertIn('namespace denied', stderr.getvalue())

    def test_worker_count_is_opt_in_and_visible_only_to_provider_x4(self):
        icd = Path(__file__).resolve()
        argv = ['bwrap', '--dev-bind', '/dev', '/dev', '--bind', '/private/lock',
                '/tmp/EGOSOFT_X4.lock', '--clearenv', '--', '/private/game/X4']
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / 'software-vulkan.log'
            with (patch.object(Path, 'is_socket', return_value=True),
                  patch.object(software_vulkan, 'verify') as verify,
                  patch.dict(provider.os.environ, LP_NUM_THREADS='12', LP_NO_RAST='0', MESA_VK_DEVICE_SELECT='anything')):
                settings = dict(display=':99', authorization=Path('/private/auth'), icd=icd,
                                display_hostname='x4-private-aabbccddeeff0011', report=report)
                default = software_vulkan.provider_command(argv, **settings)
                capped = software_vulkan.provider_command(argv, worker_count=4, **settings)
                eight = software_vulkan.provider_command(argv, worker_count=8, **settings)
                trial = software_vulkan.provider_command(argv, worker_count=8, no_raster=True, **settings)
                self.assertEqual(provider.os.environ['LP_NUM_THREADS'], '12')
                self.assertEqual(provider.os.environ['LP_NO_RAST'], '0')
            self.assertEqual(verify.call_count, 4)
            for invocation in verify.call_args_list:
                self.assertEqual(invocation.args, (default, report))
        self.assertNotIn('--dev-bind', capped)
        self.assertEqual(capped[capped.index('--dev') + 1], '/dev')
        self.assertNotIn('LP_NUM_THREADS', default)
        self.assertNotIn('LP_NO_RAST', default)
        self.assertNotIn('MESA_VK_DEVICE_SELECT', capped)
        boundary = default.index('--')
        self.assertEqual(capped, default[:boundary] + ['--setenv', 'LP_NUM_THREADS', '4'] + default[boundary:])
        self.assertEqual(eight, default[:boundary] + ['--setenv', 'LP_NUM_THREADS', '8'] + default[boundary:])
        split = eight.index('--')
        self.assertEqual(trial, eight[:split] + ['--setenv', 'LP_NO_RAST', '1'] + eight[split:])
        self.assertLess(capped.index('--clearenv'), capped.index('LP_NUM_THREADS'))

    def test_worker_count_and_legacy_alias_reach_the_software_provider_launch(self):
        flag = '--trial-llvmpipe-workers'
        icd = Path(__file__).resolve()
        with (patch.object(provider.os, 'geteuid', return_value=1000),
              patch.object(provider.shutil, 'which', side_effect=lambda name: name),
              patch.object(provider, 'lavapipe_icd', return_value=icd),
              patch.object(provider, 'private_display', return_value=nullcontext((':99', '/private/auth', None))),
              patch.object(provider.supervisor, 'main', return_value=0) as start):
            self.assertEqual(provider.main(ARGS), 0)
            self.assertNotIn(flag, start.call_args.args[0])
            raster_flag = '--trial-llvmpipe-no-raster'
            self.assertNotIn(raster_flag, start.call_args.args[0])
            self.assertEqual(provider.main([*ARGS, raster_flag]), 0)
            self.assertEqual(start.call_args.args[0].count(raster_flag), 1)
            self.assertNotIn(flag, start.call_args.args[0])
            for options, expected in ((['--trial-llvmpipe-four-workers'], '4'), ([flag, '4'], '4'), ([flag, '8'], '8')):
                with self.subTest(options=options):
                    self.assertEqual(provider.main([*ARGS, *options]), 0)
                    forwarded = start.call_args.args[0]
                    self.assertEqual(forwarded.count(flag), 1)
                    self.assertEqual(forwarded[forwarded.index(flag) + 1], expected)
                    self.assertIn('--software-vulkan-icd', forwarded)

    def test_invalid_or_conflicting_worker_options_fail_before_launch(self):
        flag = '--trial-llvmpipe-workers'
        for options in ([flag, '0'], [flag, '9'], [flag, '8', '--trial-llvmpipe-four-workers']):
            with self.subTest(options=options), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as failure:
                provider.main([*ARGS, *options])
            self.assertEqual(failure.exception.code, 2)
        for invalid in (True, '8', 4.0, -1):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                software_vulkan.worker_setting(invalid)

    def test_worker_count_requires_software_vulkan(self):
        for count in (4, 8):
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, 'require the software Vulkan provider'):
                provider.supervisor.run(SimpleNamespace(trial_llvmpipe_workers=count))

    def test_no_raster_requires_software_vulkan_and_explicit_boolean(self):
        with self.assertRaisesRegex(ValueError, 'require the software Vulkan provider'):
            provider.supervisor.run(SimpleNamespace(trial_llvmpipe_no_raster=True))
        for invalid in (1, 'false', None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                software_vulkan.renderer_environment(worker_count=None, no_raster=invalid)

    def test_display_shutdown_if_log_close_fails_after_spawn(self):
        log = Mock()

        @contextmanager
        def failing_log():
            yield log
            raise OSError('log close failed')

        ready, notify = provider.os.pipe()
        process = Mock()
        process.poll.return_value = None
        with (
            patch.object(provider, 'authorize'),
            patch.object(provider.os, 'pipe', return_value=(ready, notify)),
            patch.object(Path, 'open', return_value=failing_log()),
            patch.object(provider.subprocess, 'Popen', return_value=process),
            patch.object(provider.select, 'select') as select,
        ):
            with self.assertRaisesRegex(OSError, 'log close failed'):
                with provider.private_display('Xvfb', 'xauth', 'xdpyinfo'):
                    self.fail('a partially initialized display was published')
        select.assert_not_called()
        process.terminate.assert_called_once_with()
        process.wait.assert_called_once_with(timeout=5)
        for descriptor in (ready, notify):
            with self.assertRaises(OSError):
                provider.os.fstat(descriptor)

    def test_display_environment_restored_even_on_interrupt(self):
        with patch.dict(provider.os.environ, DISPLAY=':1'):
            provider.os.environ.pop('XAUTHORITY', None)
            with self.assertRaises(KeyboardInterrupt):
                with provider._display_environment(':99', Path('/private/auth')):
                    self.assertEqual(provider.os.environ['DISPLAY'], ':99')
                    self.assertEqual(provider.os.environ['XAUTHORITY'], '/private/auth')
                    raise KeyboardInterrupt
            self.assertEqual(provider.os.environ['DISPLAY'], ':1')
            self.assertNotIn('XAUTHORITY', provider.os.environ)

    def test_both_modes_keep_the_existing_software_rendered_path(self):
        icd = Path(__file__).resolve()

        def supervise(*_args, **_options):
            self.assertEqual(provider.os.environ['DISPLAY'], ':99')
            self.assertEqual(provider.os.environ['XAUTHORITY'], '/private/auth')
            return 0

        for mode in ('prepare', 'verify'):
            with (
                self.subTest(mode=mode),
                patch.object(provider.os, 'geteuid', return_value=1000),
                patch.dict(provider.os.environ, DISPLAY=':1', XAUTHORITY='/initial/auth'),
                patch.object(provider.shutil, 'which', side_effect=lambda name: '/usr/bin/' + name),
                patch.object(provider, 'lavapipe_icd', return_value=icd),
                patch.object(provider, 'private_display', return_value=nullcontext((':99', '/private/auth', 'x4-private-aabbccddeeff0011'))) as display,
                patch.object(provider.supervisor, 'main', side_effect=supervise) as run,
            ):
                self.assertEqual(provider.main([*ARGS, '--park-server-avatar', mode]), 0)
                display.assert_called_once_with('/usr/bin/Xvfb', '/usr/bin/xauth', '/usr/bin/xdpyinfo')
                flags, = run.call_args.args
                self.assertEqual(flags[:3], ['--require-registry-snapshot', '--park-server-avatar', mode])
                self.assertEqual(flags[flags.index('--display') + 1], ':99')
                self.assertEqual(flags[flags.index('--software-vulkan-icd') + 1], str(icd))
                self.assertEqual(provider.os.environ['DISPLAY'], ':1')
                self.assertEqual(provider.os.environ['XAUTHORITY'], '/initial/auth')
                self.assertEqual(run.call_args.kwargs, {'display_hostname': 'x4-private-aabbccddeeff0011'})
                self.assertFalse(any(flag.startswith('--tls-') for flag in flags))

    def test_parking_rejects_hosting_options_before_starting_the_display(self):
        for extra in (['--tls-port', '0'], ['--tls-bind', '127.0.0.1'], ['--company-motion'],
                      ['--require-company-ship']):
            with (
                self.subTest(extra=extra),
                redirect_stderr(StringIO()) as reported,
                patch.object(provider, 'private_display') as display,
                patch.object(provider.supervisor, 'main') as run,
            ):
                with self.assertRaises(SystemExit) as refused:
                    provider.main([*ARGS, '--park-server-avatar', 'prepare', *extra])
                self.assertEqual(refused.exception.code, 2)
                self.assertIn('no TLS or Company hosting options', reported.getvalue())
                display.assert_not_called()
                run.assert_not_called()

    def test_company_pose_modes_forward_only_their_expected_options(self):
        cases = (
            (['--company-ship-positions', '--trial-four-pilot-roster', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--trial-four-pilot-roster', '--company-motion', '--company-pose-trial']),
            (['--company-shuttle-pair', 'prepare'], ['--require-registry-snapshot', '--company-shuttle-pair', 'prepare']),
            (['--company-shuttle-pair', 'verify'], ['--require-registry-snapshot', '--company-shuttle-pair', 'verify']),
            (['--company-pose-trial', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--company-pose-trial']),
            (['--company-ship-positions', '--observe-registered-npc', '512', 'ABC-442',
              '--base-game-only', '--tls-port', '0'],
             ['--tls-port', '0', '--observe-registered-npc', '512', 'ABC-442', '--base-game-only',
              '--require-registry-snapshot', '--require-company-ship', '--company-motion', '--company-pose-trial']),
            (['--company-motion', '--observe-registered-npc', '943', 'MFQ-419', '--base-game-only', '--tls-port', '0',
              '--trial-ordered-gun-hits', '--trial-npc-shield-salvo'],
             ['--tls-port', '0', '--observe-registered-npc', '943', 'MFQ-419', '--trial-npc-shield-salvo',
              '--base-game-only', '--require-registry-snapshot', '--require-company-ship', '--company-motion',
              '--company-combat', '--trial-ordered-gun-hits']),
            (['--company-motion', '--observe-registered-npc', '943', 'MFQ-419', '--base-game-only', '--tls-port', '0',
              '--trial-ordered-gun-hits', '--trial-npc-health', '--trial-npc-shield-salvo', '--trial-shared-npc-salvos'],
             ['--tls-port', '0', '--observe-registered-npc', '943', 'MFQ-419', '--trial-npc-health',
              '--trial-npc-shield-salvo', '--trial-shared-npc-salvos', '--base-game-only',
              '--require-registry-snapshot', '--require-company-ship', '--company-motion', '--company-combat',
              '--trial-ordered-gun-hits']),
            (['--company-motion', '--observe-registered-npc', '943', 'MFQ-419', '--base-game-only', '--tls-port', '0',
              '--company-combat', '--trial-npc-health'],
             ['--tls-port', '0', '--observe-registered-npc', '943', 'MFQ-419', '--trial-npc-health',
              '--base-game-only', '--require-registry-snapshot', '--require-company-ship', '--company-motion',
              '--company-combat']),
            (['--company-ship-positions', '--trial-company-attitude', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--company-pose-trial', '--trial-company-attitude']),
            (['--company-ship-positions', '--trial-stationary-pose-successor', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--company-pose-trial', '--trial-stationary-pose-successor']),
            (['--verify-company-pose'], ['--require-registry-snapshot', '--verify-company-pose']),
            (['--company-motion', '--company-combat', '--company-pvp-shield-burst', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--company-combat', '--company-pvp-shield-burst']),
            (['--company-motion', '--company-combat', '--company-pvp-shield-burst',
              '--trial-shield-preview', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--company-combat', '--company-pvp-shield-burst', '--trial-shield-preview']),
            (['--company-motion', '--company-pvp-shield-burst', '--trial-ordered-gun-hits',
              '--trial-paired-shield-salvos', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship', '--company-motion',
              '--company-combat', '--company-pvp-shield-burst', '--trial-ordered-gun-hits', '--trial-paired-shield-salvos']),
            (['--company-motion', '--company-pvp-shield-burst', '--trial-ordered-gun-hits',
              '--trial-paired-shield-salvos', '--trial-opposite-directs', '--trial-opposite-bursts', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship', '--company-motion',
              '--company-combat', '--company-pvp-shield-burst', '--trial-ordered-gun-hits',
              '--trial-paired-shield-salvos', '--trial-opposite-directs', '--trial-opposite-bursts']),
            (['--company-motion', '--flight-trail-trial', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--flight-trail-trial']),
            (['--company-motion', '--company-combat', '--trial-provider-damage-wake', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--company-combat', '--trial-provider-damage-wake']),
            (['--company-motion', '--company-combat', '--trial-provider-combat-wake', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--company-combat', '--trial-provider-combat-wake']),
            (['--company-motion', '--trial-ordered-gun-hits', '--trial-provider-damage-wake',
              '--trial-provider-combat-wake', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship', '--company-motion',
              '--company-combat', '--trial-provider-damage-wake', '--trial-provider-combat-wake',
              '--trial-ordered-gun-hits']),
            (['--company-motion', '--trial-provider-motion-wake', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--trial-provider-motion-wake']),
            (['--company-ship-positions', '--trial-provider-motion-wake', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--trial-provider-motion-wake', '--company-pose-trial']),
            (['--company-motion', '--trial-coalesced-return', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--trial-coalesced-return']),
            (['--company-motion', '--trial-independent-ship-receipts', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--trial-independent-ship-receipts']),
            (['--company-ship-positions', '--trial-independent-ship-receipts', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--trial-independent-ship-receipts', '--company-pose-trial']),
            (['--company-ship-positions', '--radar-contact-trial', '--trial-radar-pilot-placement', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--company-pose-trial', '--radar-contact-trial', '--trial-radar-pilot-placement']),
            (['--company-ship-positions', '--radar-contact-trial', '--trial-radar-pilot-placement',
              '--trial-live-pilot-radar', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--company-pose-trial', '--radar-contact-trial',
              '--trial-radar-pilot-placement', '--trial-live-pilot-radar']),
            (['--company-ship-positions', '--radar-contact-trial', '--tls-port', '0'],
             ['--tls-port', '0', '--require-registry-snapshot', '--require-company-ship',
              '--company-motion', '--company-pose-trial', '--radar-contact-trial']),
        )
        for options, expected in cases:
            with (
                self.subTest(options=options),
                patch.object(provider.os, 'geteuid', return_value=1000),
                patch.dict(provider.os.environ),
                patch.object(provider.shutil, 'which', side_effect=lambda name: '/usr/bin/' + name),
                patch.object(provider, 'lavapipe_icd', return_value=Path(__file__)),
                patch.object(provider, 'private_display', return_value=nullcontext((':99', '/private/auth', 'x4-private-aabbccddeeff0011'))),
                patch.object(provider.supervisor, 'main', return_value=0) as run,
            ):
                self.assertEqual(provider.main([*ARGS, *options]), 0)
                flags, = run.call_args.args
                self.assertEqual(flags[:flags.index('--game')], expected)

    def test_four_pilot_roster_requires_ship_admission_at_both_entrypoints(self):
        flag = '--trial-four-pilot-roster'
        with (patch.object(provider, 'private_display') as display,
              redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit)):
            provider.main([*ARGS, flag])
        self.assertIn(flag + ' requires', error.getvalue())
        display.assert_not_called()
        with redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit):
            provider.supervisor.main([*ARGS, '--display', ':99', flag])
        self.assertIn(flag + ' requires', error.getvalue())

    def test_four_pilot_roster_follows_registry_and_ship_identity_across_sectors(self):
        epoch = 'e13ec258d1a1ddd2ed4a9e312987b2a6'
        allowed = provider.supervisor.four_pilot_roster
        codes = ('YWK-071', 'BBS-493', 'EST-929', 'OVO-739', 'XNA-002', 'NEW-001')
        for sector in ('cluster_06_sector002_macro', 'cluster_06_sector001_macro'):
            ships = [CompanyShip(index, f'[0x{index}]', sector, None, code)
                     for index, code in enumerate(codes, 1076)]
            self.assertEqual([ship for ship in ships if allowed(epoch, ship)], ships[1:5])
            self.assertTrue(all(allowed('a' * 32, ship) for ship in ships))
        self.assertFalse(allowed(epoch, CompanyShip(1077, '[0x19]', sector, None, 'XNA-002')))
        self.assertFalse(allowed(epoch, CompanyShip(1076, '[0x20]', sector, None, 'BBS-493')))

    def test_shared_npc_salvos_require_a_verified_target_with_shield_salvos_and_health(self):
        trial = ['--trial-npc-health', '--trial-npc-shield-salvo']
        for target, flags in ((['512', 'ABC-442'], trial), (['943', 'MFQ-419'], trial[:1]),
                              (['943', 'MFQ-419'], trial[1:])):
            with (self.subTest(target=target, flags=flags), patch.object(provider, 'private_display') as display,
                  redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit)):
                provider.main([*ARGS, '--tls-port', '0', '--company-motion', '--base-game-only',
                               '--observe-registered-npc', *target, '--trial-ordered-gun-hits',
                               '--trial-shared-npc-salvos', *flags])
            self.assertIn('--trial-shared-npc-salvos requires', error.getvalue())
            display.assert_not_called()

    def test_flight_trail_with_no_company_motion_refused_before_display(self):
        with (patch.object(provider, 'private_display') as display,
              redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit)):
            provider.main([*ARGS, '--flight-trail-trial'])
        self.assertIn('--flight-trail-trial requires --company-motion', error.getvalue())
        display.assert_not_called()

    def test_supervisor_requires_live_positions_for_company_attitude(self):
        raw_args = [*ARGS, '--display', ':99']
        for mode in ([], ['--require-registry-snapshot', '--verify-company-pose']):
            with self.subTest(mode=mode), redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit) as refused:
                provider.supervisor.main([*raw_args, *mode, '--trial-company-attitude'])
            self.assertEqual(refused.exception.code, 1)
            self.assertIn('--trial-company-attitude requires live Company ship positions', error.getvalue())
        with (patch.object(provider.supervisor, 'run', return_value={'success': True}) as run,
              redirect_stdout(StringIO())):
            for option in ('--company-pose-trial', '--company-ship-positions'):
                for flags, enabled in (([], False), (['--trial-company-attitude'], True)):
                    self.assertEqual(provider.supervisor.main([*raw_args, option, *flags]), 0)
                    args, = run.call_args.args
                    self.assertTrue(args.company_pose_trial)
                    self.assertIs(args.trial_company_attitude, enabled)

    def test_damage_wake_requires_combat_on_both_entrypoints(self):
        self.check_combat_wake_option('--trial-provider-damage-wake')

    def test_combat_wake_requires_combat_on_both_entrypoints(self):
        self.check_combat_wake_option('--trial-provider-combat-wake')

    def check_combat_wake_option(self, option):
        with (patch.object(provider, 'private_display') as display,
              redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit) as refused):
            provider.main([*ARGS, option, '--company-motion', '--tls-port', '0'])
        self.assertEqual(refused.exception.code, 2)
        self.assertIn(f'{option} requires --company-combat', error.getvalue())
        display.assert_not_called()
        with self.assertRaisesRegex(ValueError, f'{option} requires Company combat'):
            provider.supervisor.run(SimpleNamespace(**{option[2:].replace('-', '_'): True}))

    def test_motion_trials_require_company_motion_on_both_entrypoints(self):
        for option in ('--trial-independent-ship-receipts', '--trial-provider-motion-wake', '--trial-coalesced-return'):
            with self.subTest(option=option):
                self.check_motion_option(option)

    def check_motion_option(self, option):
        with (patch.object(provider, 'private_display') as display,
              redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit) as refused):
            provider.main([*ARGS, option, '--tls-port', '0'])
        self.assertEqual(refused.exception.code, 2)
        self.assertIn(f'{option} requires --company-motion', error.getvalue())
        display.assert_not_called()

        raw_args = [*ARGS, '--display', ':99']
        with redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit) as refused:
            provider.supervisor.main([*raw_args, option])
        self.assertEqual(refused.exception.code, 1)
        self.assertIn(f'{option} requires --company-motion', error.getvalue())
        with (patch.object(provider.supervisor, 'run', return_value={'success': True}) as run,
              redirect_stdout(StringIO())):
            for flags, value in (([], False), ([option], True)):
                self.assertEqual(provider.supervisor.main([*raw_args, '--company-motion', *flags]), 0)
                self.assertIs(getattr(run.call_args.args[0], option[2:].replace('-', '_')), value)

    def test_company_purchase_opt_ins_reach_the_raw_supervisor_parser(self):
        tls = ['--tls-port', '0']
        for options in ([], ['--company-purchases'], ['--company-purchases', '--company-undock-test'],
                        ['--company-purchases', '--company-undock-test', '--trial-saved-berth-undock'],
                        ['--company-purchases', '--company-fleet-orders'], ['--company-purchases', '--company-sales']):
            with (
                self.subTest(options=options),
                patch.object(provider.os, 'geteuid', return_value=1000),
                patch.dict(provider.os.environ),
                patch.object(provider.shutil, 'which', side_effect=lambda name: '/usr/bin/' + name),
                patch.object(provider, 'lavapipe_icd', return_value=Path(__file__)),
                patch.object(provider, 'private_display', return_value=nullcontext((':99', '/private/auth', 'x4-private-aabbccddeeff0011'))),
                patch.object(provider.supervisor, 'run', return_value={'success': True}) as run,
                redirect_stdout(StringIO()),
            ):
                enabled = '--company-purchases' in options
                self.assertEqual(provider.main([*ARGS, *tls, *options]), 0)
                args, = run.call_args.args
                self.assertIs(args.company_purchases, enabled)
                self.assertIs(args.company_sales, '--company-sales' in options)
                self.assertIs(args.company_undock_test, '--company-undock-test' in options)
                self.assertIs(args.trial_saved_berth_undock, '--trial-saved-berth-undock' in options)
                self.assertIs(args.company_fleet_orders, '--company-fleet-orders' in options)
                self.assertIs(args.require_company_ship, enabled)
                self.assertIs(args.require_registry_snapshot, enabled)
                self.assertFalse(args.company_motion)

    def test_saved_berth_requires_the_witnessed_undock_path_before_display(self):
        with (patch.object(provider.os, 'geteuid', return_value=1000),
              patch.object(provider, 'private_display') as display,
              redirect_stderr(StringIO()) as reported, self.assertRaises(SystemExit)):
            provider.main([*ARGS, '--tls-port', '0', '--company-purchases', '--trial-saved-berth-undock'])
        self.assertIn('requires --company-undock-test', reported.getvalue())
        display.assert_not_called()

    def test_undock_test_requires_purchase_and_tls_before_display(self):
        for options in (['--tls-port', '0'], ['--company-purchases']):
            with (
                self.subTest(options=options),
                redirect_stderr(StringIO()) as reported,
                patch.object(provider, 'private_display') as display,
                patch.object(provider.supervisor, 'main') as run,
            ):
                with self.assertRaises(SystemExit) as refused:
                    provider.main([*ARGS, '--company-undock-test', *options])
                self.assertEqual(refused.exception.code, 2)
                self.assertIn('requires --company-purchases and pinned TLS', reported.getvalue())
                display.assert_not_called()
                run.assert_not_called()

    def test_conflicting_company_pose_modes_and_verify_hosting_flags_fail_before_display(self):
        cases = (
            ['--company-shuttle-pair', 'prepare', '--tls-port', '0'],
            ['--company-shuttle-pair', 'verify', '--company-motion'],
            ['--company-shuttle-pair', 'prepare', '--company-trade-trial', 'buy'],
            ['--company-pose-trial', '--verify-company-pose'],
            ['--company-pose-trial', '--park-server-avatar', 'prepare'],
            ['--verify-company-pose', '--park-server-avatar', 'verify'],
            ['--verify-company-pose', '--tls-port', '0'],
            ['--verify-company-pose', '--company-motion'],
            ['--company-ship-positions', '--trial-radar-pilot-placement'],
            ['--company-ship-positions', '--radar-contact-trial', '--trial-live-pilot-radar'],
            ['--radar-contact-trial'],
            ['--trial-company-attitude'],
            ['--company-motion', '--trial-company-attitude', '--tls-port', '0'],
            ['--verify-company-pose', '--trial-company-attitude'],
            ['--trial-stationary-pose-successor'],
            ['--verify-company-pose', '--require-company-ship'],
        )
        for options in cases:
            with (
                self.subTest(options=options),
                redirect_stderr(StringIO()),
                patch.object(provider, 'private_display') as display,
                patch.object(provider.supervisor, 'main') as run,
            ):
                with self.assertRaises(SystemExit) as refused:
                    provider.main([*ARGS, *options])
                self.assertEqual(refused.exception.code, 2)
                display.assert_not_called()
                run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
