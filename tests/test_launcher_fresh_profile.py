"""Fresh-profile preparation never replaces an existing game profile."""
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from lockstep.launcher import profile


class FreshProfileTest(unittest.TestCase):
    def test_only_interactive_fullscreen_uses_a_borderless_window(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / 'config.xml'
            for fullscreen, expected_borderless in [('true', 'true'), ('false', 'false')]:
                data = (f'<root><fullscreen>{fullscreen}</fullscreen><borderless>false</borderless>'
                        '<res_width>3840</res_width><res_height>2160</res_height></root>')
                path.write_text(data)
                options = profile.human_pilot_options(root, source=path)
                display = ET.fromstring(options['graphics_xml'])
                self.assertEqual([x.text for x in display.findall('fullscreen')], ['false'])
                self.assertEqual([x.text for x in display.findall('borderless')], [expected_borderless])
                self.assertEqual(display.findtext('res_width'), '3840')
                self.assertEqual(path.read_text(), data)
                graphics = ET.fromstring(profile.human_graphics_xml(root, source=path))
                self.assertEqual(graphics.findtext('fullscreen'), fullscreen)

    def test_only_active_controls_and_display_fields_are_imported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / '12'
            (source / 'save').mkdir(parents=True)
            values = {
                'config.xml': b'<root><stopshipinmenu>true</stopshipinmenu><gamepadmode>2</gamepadmode>'
                              b'<persistentmousesteering>true</persistentmousesteering><gamma>1.2</gamma>'
                              b'<uisafemode>true</uisafemode><token>private</token></root>',
                'inputmap.xml': b'<inputmap version="1"><range id="1" source="2" code="3"/>'
                                b'<state id="2" source="3" code="1" sgn="-1"/>'
                                b'<config><param name="invert_throttle" value="1"/></config></inputmap>',
                'inputmap_1.xml': b'ignored preset',
                'userdata.xml': b'private account',
                'save/save_001.xml.gz': b'original',
            }
            for name, data in values.items():
                (source / name).write_bytes(data)
            target = profile.prepare_fresh(profile.CAPTURE_PROFILE, [], root=root,
                                           **profile.human_pilot_options(root))
            self.assertEqual({p.name for p in target.iterdir()}, {'config.xml', 'inputmap.xml', 'content.xml', 'save'})
            self.assertEqual(list((target / 'save').iterdir()), [])
            self.assertEqual((target / 'inputmap.xml').read_bytes(), values['inputmap.xml'])
            config = ET.parse(target / 'config.xml').getroot()
            self.assertEqual([s.text for s in config.findall('stopshipinmenu')], ['false'])
            self.assertEqual(config.findtext('gamepadmode'), '2')
            self.assertEqual(config.findtext('persistentmousesteering'), 'true')
            self.assertEqual(config.findtext('gamma'), '1.2')
            self.assertEqual(config.findtext('uisafemode'), 'false')
            self.assertIsNone(config.find('token'))
            for name, data in values.items():
                self.assertEqual((source / name).read_bytes(), data)

    def test_new_pilot_keeps_flying_without_importing_another_accounts_controls(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / '12').mkdir()
            (root / '12/config.xml').write_text('<root/>')
            (root / '12/inputmap.xml').write_text('<inputmap/>')
            options = profile.human_pilot_options(root, account_id=34)
            self.assertNotIn('inputmap_xml', options)
            self.assertEqual(ET.fromstring(options['graphics_xml']).findtext('stopshipinmenu'), 'false')

    def test_inputmap_must_be_an_ordinary_bounded_binding_file_when_present(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'config.xml').write_text('<root/>')
            path = root / 'inputmap.xml'
            self.assertNotIn('inputmap_xml', profile.human_pilot_options(root))
            for data in (b'<broken', b'<root/>', b'<inputmap><credentials/></inputmap>',
                         b'<!DOCTYPE inputmap><inputmap/>', b' ' * (1 + (1 << 20))):
                path.write_bytes(data)
                with self.assertRaisesRegex(profile.GraphicsConfigError, 'inputmap.xml'):
                    profile.human_pilot_options(root)
            path.unlink()
            try:
                path.symlink_to(root / 'config.xml')
            except (OSError, NotImplementedError):
                return
            with self.assertRaisesRegex(profile.GraphicsConfigError, 'regular X4 inputmap.xml'):
                profile.human_pilot_options(root)

    def test_two_normal_profiles_require_selection_and_keep_render_options(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for number in (12, 34, profile.CAPTURE_PROFILE):
                folder = root / str(number)
                folder.mkdir()
                (folder / 'config.xml').write_text(f'<root><gamma>{number}</gamma><dlssmode>quality</dlssmode>'
                                                  '<autosave>true</autosave><gamespeed>3</gamespeed></root>')
            with self.assertRaisesRegex(profile.GraphicsConfigError, 'Multiple normal X4 profiles'):
                profile.human_graphics_xml(root)
            chosen = profile.human_graphics_xml(root, account_id=34)
            self.assertEqual(chosen, profile.human_graphics_xml(root, source=root / '34/config.xml'))
            fields = ET.fromstring(chosen)
            self.assertEqual(fields.findtext('gamma'), '34')
            self.assertEqual(fields.findtext('dlssmode'), 'quality')
            self.assertEqual(fields.findtext('autosave'), 'false')
            self.assertIsNone(fields.find('gamespeed'))

    def test_new_account_uses_game_defaults_and_invalid_explicit_source_is_reported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            existing = root / '12'
            existing.mkdir()
            (existing / 'config.xml').write_text('<root><fullscreen>false</fullscreen></root>')
            self.assertIsNone(ET.fromstring(profile.human_graphics_xml(root, account_id=34)).find('fullscreen'))
            with self.assertRaises(profile.GraphicsConfigError):
                profile.human_graphics_xml(root, source=root / 'missing.xml')
            (existing / 'config.xml').write_text('<broken')
            with self.assertRaises(profile.GraphicsConfigError):
                profile.human_graphics_xml(root)

    def test_windows_root_reparse_attributes_fail_closed(self):
        directory = 0o040700
        regular = SimpleNamespace(st_mode=directory, st_file_attributes=0x10)
        junction = SimpleNamespace(st_mode=directory, st_file_attributes=0x410)
        missing = SimpleNamespace(st_mode=directory)
        with patch.object(profile.stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400, create=True):
            self.assertTrue(profile._valid_profile_root(regular, windows=True))
            self.assertFalse(profile._valid_profile_root(junction, windows=True))
            self.assertFalse(profile._valid_profile_root(missing, windows=True))
            self.assertFalse(profile._valid_profile_root(
                SimpleNamespace(st_mode=directory, st_file_attributes=-1), windows=True))
        with patch.object(profile.stat, 'FILE_ATTRIBUTE_REPARSE_POINT', None, create=True):
            self.assertFalse(profile._valid_profile_root(regular, windows=True))

    def test_creates_empty_save_and_launcher_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            created = profile.prepare_fresh(
                profile.CAPTURE_PROFILE, ['ego_dlc_split', 'x4_lan_lab'], root=root)
            self.assertEqual(created, root / str(profile.CAPTURE_PROFILE))
            self.assertEqual(list((created / 'save').iterdir()), [])
            self.assertEqual((created / 'config.xml').read_text(), profile.config_xml(1280, 720))
            self.assertEqual((created / 'content.xml').read_text(),
                             profile.content_xml(['ego_dlc_split', 'x4_lan_lab']))

    def test_existing_profile_and_save_are_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            old = root / str(profile.CAPTURE_PROFILE)
            (old / 'save').mkdir(parents=True)
            save = old / 'save' / 'save_009.xml.gz'
            save.write_bytes(b'keep original')
            config = old / 'config.xml'
            config.write_text('keep settings')
            with self.assertRaises(FileExistsError):
                profile.prepare_fresh(profile.CAPTURE_PROFILE, [], root=root)
            self.assertEqual(save.read_bytes(), b'keep original')
            self.assertEqual(config.read_text(), 'keep settings')

    def test_invalid_input_does_not_create_profile(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for number, names, options in [
                (123, [], {}), (45841.0, [], {}),
                (45841, ['invalid" /><extension'], {}),
                (45841, [], {'width': True}), (45841, [], {'height': 0}),
                (45841, [], {'fast': 1}),
            ]:
                with self.subTest(number=number, names=names, options=options):
                    with self.assertRaises(ValueError):
                        profile.prepare_fresh(number, names, root=root, **options)
                    self.assertEqual(list(root.iterdir()), [])

    def test_missing_or_linked_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaises(ValueError):
                profile.prepare_fresh(45841, [], root=root / 'missing')
            link = root / 'linked'
            try:
                link.symlink_to(root, target_is_directory=True)
            except (OSError, NotImplementedError):
                return  # Windows may not permit creating symlinks for this user.
            with self.assertRaises(ValueError):
                profile.prepare_fresh(45841, [], root=link)
            self.assertFalse((root / '45841').exists())

    def test_linked_profile_cannot_modify_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / 'other'
            target.mkdir()
            keep = target / 'keep'
            keep.write_text('original')
            try:
                (root / '45841').symlink_to(target, target_is_directory=True)
            except (OSError, NotImplementedError):
                return
            with self.assertRaises(SystemExit):
                profile.prepare_fresh(45841, [], root=root)
            self.assertEqual(keep.read_text(), 'original')
            self.assertEqual([path.name for path in target.iterdir()], ['keep'])

    def test_write_failure_leaves_partial_profile_for_inspection(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original_open = Path.open

            def fail_content(path, *args, **kwargs):
                if path.name == 'content.xml':
                    raise OSError('simulated write failure')
                return original_open(path, *args, **kwargs)

            with patch.object(Path, 'open', fail_content):
                with self.assertRaisesRegex(OSError, 'simulated'):
                    profile.prepare_fresh(45841, [], root=root)
            partial = root / '45841'
            self.assertTrue((partial / 'save').is_dir())
            self.assertTrue((partial / 'config.xml').is_file())
            with self.assertRaises(FileExistsError):
                profile.prepare_fresh(45841, [], root=root)


if __name__ == '__main__':
    unittest.main()
