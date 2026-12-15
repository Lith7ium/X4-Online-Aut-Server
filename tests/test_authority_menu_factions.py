from pathlib import Path, PureWindowsPath
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET

from lockstep.launcher import extension as base_extension
from authority_menu_same_process import EXTENSION_ID, prepare_overlay


class MenuFactionCompatibilityTests(unittest.TestCase):
    def test_private_overlay_preserves_saved_faction_definitions_and_icons(self):
        module_root = Path(__file__).resolve().parents[1]
        source = module_root / 'src/authority/extensions' / EXTENSION_ID
        with tempfile.TemporaryDirectory() as directory:
            installed = Path(directory) / EXTENSION_ID
            shutil.copytree(source, installed)
            prepare_overlay(installed)
            for relative in base_extension.FACTION_ASSETS:
                if relative != 'libraries/icons.xml':
                    self.assertEqual((installed / relative).read_bytes(), (base_extension.BASE / relative).read_bytes())
            icons = ET.parse(installed / 'libraries/icons.xml').getroot()
            self.assertEqual({element.get('name') for element in icons},
                             {f'x4lan_player{index}' for index in range(1, 17)})
            for element in icons:
                texture = PureWindowsPath(element.attrib['texture'])
                self.assertEqual(texture.parts[:2], ('extensions', EXTENSION_ID))
                asset = Path(*texture.parts[2:]).with_suffix('.dds')
                self.assertTrue((installed / asset).is_file())
