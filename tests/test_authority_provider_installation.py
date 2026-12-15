import os
import pwd
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import authority_load_live as load
import authority_provider_server as provider
import authority_recovered_loopback_server as supervisor
import linux_snapshot_capture as snapshot


class ProviderInstallationTests(unittest.TestCase):
    def test_source_only_host_preflight_checks_the_service_path_for_cc(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            installation = {'distribution': 'gog'}
            with (patch.object(supervisor, 'ROOT', root),
                  patch.object(supervisor, 'verify_provider_installation', return_value=installation),
                  patch.object(supervisor.live, 'x4_executables', return_value=[]),
                  patch('authority_provider_net_module.shutil.which', return_value=None) as compiler):
                with self.assertRaisesRegex(ValueError, 'cc on PATH or a provider build'):
                    provider.check_preflight(root)
                compiler.assert_called_once_with('cc')
                compiler.return_value = '/usr/bin/cc'
                self.assertEqual(provider.check_preflight(root), installation)

    def test_exact_fingerprint_selects_distribution_and_steam_preflight(self):
        with tempfile.TemporaryDirectory() as directory:
            game = Path(directory)
            (game / 'extensions').mkdir()
            (game / 'version.dat').write_text('900\n')
            with (patch.object(supervisor.live, 'sha') as sha,
                  patch.object(supervisor.live, 'x4_executables', return_value=[]),
                  patch.object(supervisor.live, 'steam_identity') as steam_identity):
                sha.return_value = supervisor.GOG_EXE_SHA256
                installation = provider.check_preflight(game)
                self.assertEqual(installation['distribution'], 'gog')
                self.assertEqual(installation['build'], '59740224715189014')
                self.assertEqual(installation['version'], '900')
                steam_identity.assert_not_called()

                (game / 'extensions').rmdir()
                self.assertEqual(provider.check_preflight(game), installation)
                steam_identity.assert_not_called()
                sha.return_value = supervisor.live.EXE_SHA
                with self.assertRaisesRegex(ValueError, 'extensions directory missing'):
                    provider.check_preflight(game)
                steam_identity.assert_not_called()

                (game / 'extensions').symlink_to(game / 'absent')
                sha.return_value = supervisor.GOG_EXE_SHA256
                with self.assertRaisesRegex(ValueError, 'extensions directory missing or invalid'):
                    provider.check_preflight(game)
                steam_identity.assert_not_called()
                (game / 'extensions').unlink()
                (game / 'extensions').mkdir()
                sha.return_value = supervisor.live.EXE_SHA
                self.assertEqual(provider.check_preflight(game)['distribution'], 'steam')
                steam_identity.assert_called_once()

                sha.return_value = '0' * 64
                with self.assertRaisesRegex(ValueError, 'unsupported executable SHA-256'):
                    provider.check_preflight(game)

    def test_provider_fsr_opt_in_only_changes_generated_cpu_gog_profile(self):
        flag = 'X4_AUTHORITY_GOG_FSR1_PERFORMANCE'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game, home = root / 'game', root / 'home'
            def settings(out, distribution, software_rendering=True):
                result = {}
                _, profile, _, _ = supervisor.prepare_provider_case(
                    root / out, game, home, {'distribution': distribution},
                    software_rendering=software_rendering, base_game_only=True, result=result)
                xml = ET.parse(profile / 'config.xml').getroot()
                return {element.tag: element.text for element in xml}, result

            with patch.dict(os.environ):
                os.environ.pop(flag, None)
                default, evidence = settings('default', 'gog')
                self.assertNotIn('upmode', default)
                self.assertNotIn('provider_upscaling_requested', evidence)

                os.environ[flag] = '1'
                enabled, evidence = settings('enabled', 'gog')
                self.assertEqual(enabled, dict(default, upmode='fsr_performance'))
                self.assertEqual(evidence, {'provider_upscaling_requested': 'fsr_performance'})
                for distribution, software in (('steam', True), ('gog', False)):
                    with self.assertRaisesRegex(ValueError, 'CPU-only GOG'):
                        settings('refused', distribution, software)

                graphics = '<root><res_width>3840</res_width><upmode>fsr3_quality</upmode></root>'
                _, pilot, _, _ = snapshot.prepare_case(root / 'pilot', game, home, graphics_xml=graphics)
                self.assertEqual((pilot / 'config.xml').read_text(), graphics)

                os.environ[flag] = 'fsr_performance'
                with self.assertRaisesRegex(ValueError, 'must be 0 or 1'):
                    settings('bad-value', 'gog')

    def test_gog_case_uses_the_stock_executable_without_steam_setup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / 'host-home'
            (home / '.steam').mkdir(parents=True)
            (home / '.steam/steam.pid').write_text('123\n')
            game = root / 'game'
            (game / 'lib').mkdir(parents=True)
            (game / 'X4').write_bytes(b'test executable')
            (game / 'version.dat').write_text('900\n')
            (game / 'alias').symlink_to('X4')

            case, profile, binds, lock = snapshot.prepare_case(root / 'run', game, home, steam=False)
            self.assertFalse((case / 'home/.steam').exists())
            save = profile / 'save/save_008.xml.gz'
            command = load.readonly_save_command(case, game, binds, lock, ':5', root / 'auth',
                                                 pwd.getpwuid(os.geteuid()).pw_name,
                                                 1, save, steam=False)
            self.assertNotIn('SteamAppId', command)
            self.assertNotIn('SteamGameId', command)
            self.assertNotIn('LD_PRELOAD', command)
            self.assertEqual(command[command.index('--') + 1], str(case / 'game/X4'))
            self.assertEqual(command[command.index('--die-with-parent') - 3:
                                     command.index('--die-with-parent')],
                             ['--ro-bind', str(save), str(save)])
            self.assertFalse((game / 'extensions').exists())
            for view in (case / 'game', game):
                start = next(i for i, value in enumerate(command[:-1])
                             if value == '--tmpfs' and command[i + 1] == str(view))
                self.assertEqual(command[start:start + 2], ['--tmpfs', str(view)])
                end = command.index(str(view / 'extensions'), start) + 1
                self.assertEqual(command[start + 2:end + 2], [
                    '--ro-bind', str(game / 'X4'), str(view / 'X4'),
                    '--symlink', 'X4', str(view / 'alias'),
                    '--ro-bind', str(game / 'lib'), str(view / 'lib'),
                    '--ro-bind', str(game / 'version.dat'), str(view / 'version.dat'),
                    '--ro-bind', str(case / 'extensions'), str(view / 'extensions'),
                    '--remount-ro', str(view),
                ])
