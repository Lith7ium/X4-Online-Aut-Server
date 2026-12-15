import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import authority_provider_container as container


class ProviderContainerTests(unittest.TestCase):
    def test_require_readonly_rejects_writable_path_or_nested_mount(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            with (patch.object(container.os, 'statvfs', return_value=SimpleNamespace(f_flag=os.ST_RDONLY)) as probe,
                  patch.object(container, 'mounts', return_value=[(path, {'ro'}, 'ext4')]) as table):
                self.assertEqual(container.require_readonly(path, 'fixture'), path)
                table.return_value.append((path / 'child', {'rw'}, 'tmpfs'))
                with self.assertRaisesRegex(ValueError, 'read-only'):
                    container.require_readonly(path, 'fixture')
                table.return_value.pop()
                probe.return_value = SimpleNamespace(f_flag=0)
                with self.assertRaisesRegex(ValueError, 'read-only'):
                    container.require_readonly(path, 'fixture')

    def test_launch_uses_verified_private_elf_and_only_case_extension(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            game = root / 'installed'
            game.mkdir()
            image = b'fixture executable'
            (game / 'X4').write_bytes(image)
            (game / 'lib').mkdir()
            (game / '01.cat').touch()
            case = root / 'case'
            (case / 'game').mkdir(parents=True)
            extension = case / 'extensions/x4_lan_lab'
            extension.mkdir(parents=True)
            installation = {'executable_sha256': hashlib.sha256(image).hexdigest()}
            with patch.object(container, 'verify_rendering', return_value={'VK_DRIVER_FILES': '/icd'}):
                command, view = container.prepare_command(case, game, installation, ':11',
                    root / 'auth', root / 'icd', 'operator', 7, root / 'report')
            self.assertFalse(any(item.startswith('LP_NUM_THREADS=') for item in command))
            self.assertFalse(any(item.startswith('LP_NO_RAST=') for item in command))
            self.assertEqual(command[:4], ['/usr/bin/env', '-i', '-C', str(view)])
            self.assertIn(str(view / 'X4'), command)
            self.assertEqual((view / 'X4').read_bytes(), image)
            self.assertFalse((view / 'X4').samefile(game / 'X4'))
            self.assertEqual((view / 'extensions').resolve(), extension.parent)
            self.assertEqual((view / 'lib').resolve(), game / 'lib')
            self.assertFalse((game / 'extensions').exists())
            self.assertFalse(any(item.startswith(('Steam', 'LD_PRELOAD=')) for item in command))

    def test_worker_count_only_changes_the_game_environment(self):
        with (patch.object(container, 'verify_rendering', return_value={'VK_DRIVER_FILES': '/icd'}),
              patch.object(container, 'private_game', return_value=Path('/private/game'))):
            for count in (4, 8):
                with self.subTest(count=count):
                    command, _ = container.prepare_command(
                        Path('/private/case'), Path('/game'), {'executable_sha256': 'unused'}, ':11',
                        Path('/auth'), Path('/icd'), 'operator', 7, Path('/report'), worker_count=count,
                        no_raster=True)
                    self.assertEqual(command.count('LP_NO_RAST=1'), 1)
                    self.assertEqual([arg for arg in command if arg.startswith('LP_NUM_THREADS=')],
                                     [f'LP_NUM_THREADS={count}'])

    def test_active_input_seal_detects_mode_or_content_changes(self):
        with TemporaryDirectory() as directory:
            target = Path(directory) / 'save_008.xml.gz'
            target.write_bytes(b'protected')
            inputs = {target: hashlib.sha256(b'protected').hexdigest()}
            container.protect_files(inputs)
            container.verify_protected(inputs)
            target.chmod(0o600)
            with self.assertRaisesRegex(ValueError, 'changed'):
                container.verify_protected(inputs)
            target.write_bytes(b'changed')
            target.chmod(0o400)
            with self.assertRaisesRegex(ValueError, 'changed'):
                container.verify_protected(inputs)
