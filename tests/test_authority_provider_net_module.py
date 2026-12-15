import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import authority_provider_net_module as package_net
import authority_recovery_bridge_live as bridge
import authority_reuse_live as reuse
import linux_snapshot_capture as snapshot


class ProviderNetModuleTests(unittest.TestCase):
    def test_prebuilt_is_optional_but_present_files_must_match(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertIsNone(package_net.read_prebuilt(root))
            source = root / 'src/native/net.c'
            source.parent.mkdir(parents=True)
            source.write_bytes(b'example source')
            native = root / 'native'
            native.mkdir()
            module = native / 'x4lan_net.so'
            image = b'\x7fELF\x02\x01\x01' + bytes(9) + b'\x03\x00\x3e\x00' + bytes(44)
            module.write_bytes(image)
            with self.assertRaisesRegex(ValueError, 'requires both'):
                package_net.read_prebuilt(root)
            record = {
                'module_sha256': hashlib.sha256(image).hexdigest(),
                'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
            }
            (native / 'x4lan_net.build.json').write_text(json.dumps(record))
            self.assertEqual(package_net.read_prebuilt(root), (image, record))
            with patch.object(package_net.shutil, 'which', side_effect=AssertionError('unexpected compiler lookup')):
                self.assertEqual(package_net.read_prebuilt(root, require_compiler_if_missing=True), (image, record))
            source.write_bytes(b'changed source')
            with self.assertRaisesRegex(ValueError, 'source SHA-256'):
                package_net.read_prebuilt(root)
            module.write_bytes(image + b'changed')
            with self.assertRaisesRegex(ValueError, 'module SHA-256'):
                package_net.read_prebuilt(root)

    def test_recovery_overlay_stages_verified_bytes_without_compiler(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            case, profile, _, _ = snapshot.prepare_case(root / 'run', root / 'game', root / 'home')
            image = b'already verified module bytes'
            with patch.object(reuse.shutil, 'which', side_effect=AssertionError('unexpected compiler lookup')):
                protected = bridge.install_probe(case, profile, 1234, 'a' * 32, 'b' * 32, net_module=image)
            module = case / 'extensions/x4_lan_lab/native/x4lan_net.so'
            self.assertIn(module, protected)
            self.assertEqual(module.read_bytes(), image)
