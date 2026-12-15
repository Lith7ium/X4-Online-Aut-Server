"""Filesystem-backed workspace checks with Windows APIs and game setup mocked."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from authority import windows_fixture_workspace as subject

_CREATE_VIEW = subject.game.create_view
_VERIFY_EXE = subject.game.verify_exe


class WindowsWorkspaceFixture(unittest.TestCase):
    """Prepare an isolated game tree with the Windows system calls simulated."""
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.game = self.root / 'game'
        self.game.mkdir()
        (self.game / 'X4.exe').write_bytes(b'pinned fixture executable')
        (self.game / 'extensions' / 'ego_dlc_1').mkdir(parents=True)
        self.documents = self.root / 'documents' / 'Egosoft' / 'X4'
        self.documents.mkdir(parents=True)
        self.view_container = self.root / 'private-view'
        self.run_directory = self.root / 'private-run'
        self.commands = []
        self.acl_targets = []
        self.workspace = subject.WindowsFixtureWorkspace(
            self.game, self.view_container, self.run_directory)
        self.patches = [
            patch.object(subject, '_is_windows', return_value=True),
            patch.object(subject.profile, 'documents', return_value=self.documents),
            patch.object(subject.game, 'verify_exe'),
            patch.object(subject.game, 'create_view', side_effect=self._create_view),
            patch.object(subject.subprocess, 'run', side_effect=self._command),
        ]
        for active_patch in self.patches:
            active_patch.start()
            self.addCleanup(active_patch.stop)

    def _command(self, command, **options):
        self.commands.append(command)
        if command[0] == 'icacls':
            target = Path(command[1])
            self.acl_targets.append(target)
            if target == self.view_container:
                self.assertFalse((self.view_container / 'game').exists())
        if command[0] == 'tasklist':
            output = '"Steam.exe","100"\r\n'
        elif command[0] == 'whoami':
            output = '"USER","S-1-5-21-1-2-3-1000"\r\n'
        else:
            output = ''
        return SimpleNamespace(stdout=output, stderr='', returncode=0)

    def _create_view(self, game_directory, view):
        view.mkdir()
        (view / '.x4ls-view').write_text(str(game_directory) + '\n')
        for entry in Path(game_directory).iterdir():
            if entry.name == 'extensions':
                continue
            if entry.is_dir():
                (view / entry.name).mkdir()
            else:
                os.link(entry, view / entry.name)
        extensions = view / 'extensions'
        extensions.mkdir()
        for dlc in (Path(game_directory) / 'extensions').glob('ego_dlc_*'):
            (extensions / dlc.name).mkdir()


class WindowsFixtureWorkspaceTests(WindowsWorkspaceFixture):
    def test_installed_executable_mismatches_report_safe_identity_before_creating_run(self):
        image = (self.game / 'X4.exe').read_bytes()
        digest = hashlib.sha256(image).hexdigest()
        for size, expected_digest in ((len(image) + 1, digest), (len(image), 'a' * 64)):
            with (self.subTest(size=size), patch.object(subject.game, 'verify_exe', _VERIFY_EXE),
                  patch.object(subject.game, 'EXE_SIZE', size),
                  patch.object(subject.game, 'EXE_SHA256', expected_digest)):
                with self.assertRaises(subject.WindowsExecutableMismatch) as rejected:
                    self.workspace.prepare()
                message = str(rejected.exception)
                self.assertIn('9.00 version label alone is insufficient', message)
                self.assertIn(f'{len(image)} bytes', message)
                self.assertIn(digest, message)
                self.assertNotIn(str(self.root), message)
                self.assertFalse(self.run_directory.exists())
                self.assertFalse(self.view_container.exists())
                self.assertEqual(self.commands, [])

    def test_menu_rejects_mismatched_stock_build_before_creating_profile_or_view(self):
        workspace = subject.WindowsFixtureWorkspace(self.game, self.view_container, self.run_directory,
                                                    fresh_company_profile=True, menu_profile=True,
                                                    stock_steam_build='27093066')
        with self.assertRaisesRegex(subject.WindowsExecutableMismatch, 'size does not match'):
            workspace.prepare()
        self.assertFalse(self.run_directory.exists())
        self.assertFalse(self.view_container.exists())
        self.assertEqual(self.commands, [])

    def test_matching_executable_skips_diagnostic_hash(self):
        image = (self.game / 'X4.exe').read_bytes()
        with (patch.object(subject.game, 'verify_exe', _VERIFY_EXE),
              patch.object(subject.game, 'EXE_SIZE', len(image)),
              patch.object(subject.game, 'EXE_SHA256', hashlib.sha256(image).hexdigest()),
              patch.object(subject.hashlib, 'file_digest') as diagnostic_hash):
            self.workspace.prepare()
        diagnostic_hash.assert_not_called()
        self.assertTrue(self.run_directory.is_dir())

    def test_pilot_result_survives_close_and_never_replaces_existing_file(self):
        self.workspace.prepare()
        result = {'status': 'fixture_observation_complete', 'profile_id': 45841}
        path = self.run_directory / 'result.json'
        with self.assertRaises(RuntimeError):
            self.workspace.write_pilot_result(result)
        self.workspace.close()
        self.workspace.write_pilot_result(result)
        self.assertEqual(json.loads(path.read_text(encoding='utf-8')), result)
        with self.assertRaises(FileExistsError):
            self.workspace.write_pilot_result({'different': True})
        self.assertEqual(json.loads(path.read_text(encoding='utf-8')), result)

    def test_pilot_result_rejects_replaced_run_directory(self):
        self.workspace.prepare()
        self.workspace.close()
        self.run_directory.rename(self.root / 'retained-run')
        self.run_directory.mkdir()
        with self.assertRaisesRegex(RuntimeError, 'pilot run directory identity changed'):
            self.workspace.write_pilot_result({'status': 'fixture_observation_complete'})
        self.assertEqual(list(self.run_directory.iterdir()), [])

    def test_base_game_view_omits_owned_dlc_without_touching_install(self):
        workspace = subject.WindowsFixtureWorkspace(self.game, self.view_container,
                                                    self.run_directory, base_game_only=True)

        def create_view(game, view, **options):
            return _CREATE_VIEW(game, view, junction=lambda source, target: target.mkdir(),
                                **options)

        with patch.object(subject.game, 'create_view', side_effect=create_view):
            workspace.prepare()
        self.assertEqual(list((workspace.view / 'extensions').iterdir()), [])
        self.assertEqual((workspace.profile_directory / 'content.xml').read_text(),
                         subject.profile.content_xml(['x4_lan_lab']))
        self.assertTrue((self.game / 'extensions' / 'ego_dlc_1').is_dir())

    def test_menu_overlay_is_registered_empty_and_owns_only_per_join_files(self):
        workspace = subject.WindowsFixtureWorkspace(self.game, self.view_container, self.run_directory,
                                                     fresh_company_profile=True, menu_profile=True)
        workspace.prepare()
        root = workspace.view / 'extensions' / workspace.extension_id
        config = root / 'ui/controller_config.lua'
        config.parent.mkdir(parents=True)
        config.write_bytes(b'local menu controller')
        workspace.register_overlay({'ui/controller_config.lua': hashlib.sha256(config.read_bytes()).hexdigest()})
        target = workspace.save_dir / 'save_009.xml.gz'
        descriptor = root / 'ui/session_descriptor.lua'
        with self.assertRaisesRegex(ValueError, 'unexpected private menu descriptor destination'):
            workspace.menu_descriptor_temp_directory(config)
        with self.assertRaisesRegex(ValueError, 'unexpected private menu descriptor destination'):
            workspace.menu_descriptor_temp_directory(workspace.run_directory / descriptor.name)
        for attempt in (b'first', b'second'):
            target.write_bytes(attempt)
            workspace.register_menu_input(target)
            temporary_dir = workspace.menu_descriptor_temp_directory(descriptor)
            self.assertEqual(temporary_dir, self.view_container)
            self.assertFalse(temporary_dir.is_relative_to(workspace.view))
            temporary = temporary_dir / '.session-test'
            temporary.write_bytes(attempt)
            self.assertTrue(workspace.guard())
            temporary.replace(descriptor)
            with self.assertRaisesRegex(ValueError, 'unexpected private menu descriptor destination'):
                workspace.menu_descriptor_temp_directory(descriptor)
            workspace.register_menu_input(descriptor)
            self.assertTrue(workspace.guard())
            workspace.remove_menu_input(descriptor)
            workspace.remove_menu_input(target)
            self.assertFalse(target.exists())
            self.assertFalse(descriptor.exists())
            self.assertTrue(workspace.guard())
        self.assertTrue(config.exists())
        workspace.redact_config()
        self.assertFalse(config.exists())
        self.assertTrue((self.game / 'extensions/ego_dlc_1').is_dir())

    def _register_menu_health(self, *, crossing=False):
        workspace = subject.WindowsFixtureWorkspace(self.game, self.view_container, self.run_directory,
                                                     fresh_company_profile=True, menu_profile=True)
        workspace.prepare()
        root = workspace.view / 'extensions' / workspace.extension_id
        files = {
            'ui/controller_config.lua': b'local menu controller',
            'md/company_cockpit_health.xml': (subject.Path(__file__).resolve().parents[1]
                                            / subject.COMPANY_COCKPIT_HEALTH_MD).read_bytes(),
        }
        files[subject._MENU_RADAR_PLACEMENT.as_posix()] = subject.radar_contact_action_template()
        if crossing:
            files['md/company_cockpit_crossing.xml'] = (
                ROOT / 'src/authority/md/company_cockpit_crossing.xml').read_bytes()
        for relative, body in files.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        workspace.register_overlay({name: hashlib.sha256(body).hexdigest() for name, body in files.items()})
        return workspace, root, files['md/company_cockpit_health.xml']

    def test_menu_log_between_inspections_rechecks_directory_and_complete_prefix(self):
        workspace, _, _ = self._register_menu_health()
        self.addCleanup(workspace.close)
        workspace.log_path.write_bytes(b'original')
        with patch.object(workspace, 'guard', wraps=workspace.guard) as guard:
            self.assertEqual(workspace.read_menu_log(), b'original')
            guard.assert_called_once_with()  # First open still inspects the full workspace.
            with workspace.log_path.open('ab') as stream:
                stream.write(b' tail')
            self.assertEqual(workspace.read_menu_log(), b'original tail')
            parent = workspace.log_path.parent
            with patch.dict(workspace._directory_pins, {parent: (-1, -1)}):
                with self.assertRaisesRegex(RuntimeError, 'log directory identity changed'):
                    workspace.read_menu_log()
            workspace.log_path.write_bytes(b'replaced tail')
            with self.assertRaisesRegex(RuntimeError, 'changed or shrunk'):
                workspace.read_menu_log()
            self.assertEqual(guard.call_count, 1)

    def test_menu_health_swaps_only_the_pinned_md_and_rejects_stale_clear(self):
        workspace, root, template = self._register_menu_health()
        md = root / subject._MENU_HEALTH
        config = root / 'ui/controller_config.lua'
        config_pin = workspace._manifest[config]
        with self.assertRaisesRegex(ValueError, 'nonce'):
            workspace.arm_menu_cockpit_health('arbitrary')
        first = workspace.arm_menu_cockpit_health('1' * 32)
        self.assertEqual(md.read_bytes(), template.replace(subject._HEALTH_LEASE, b'1' * 32))
        self.assertTrue(workspace.guard())
        self.assertEqual(workspace._manifest[config], config_pin)
        self.assertTrue(any(path.name.startswith('.menu-md-') for path in self.acl_targets))
        with self.assertRaisesRegex(RuntimeError, 'unarmed'):
            workspace.arm_menu_cockpit_health('2' * 32)
        workspace.clear_menu_cockpit_health(first)
        second = workspace.arm_menu_cockpit_health('2' * 32)
        with self.assertRaisesRegex(ValueError, 'another attempt'):
            workspace.clear_menu_cockpit_health(first)
        self.assertIn(b'2' * 32, md.read_bytes())
        workspace.clear_menu_cockpit_health(second)
        self.assertEqual(md.read_bytes(), template)
        self.assertEqual(workspace._manifest[config], config_pin)
        self.assertTrue(workspace.guard())
        self.assertFalse(list(workspace.view_directory.glob('.menu-md-*')))

    def test_menu_radar_placement_can_share_the_armed_health_workspace(self):
        workspace, root, health_template = self._register_menu_health()
        radar = root / subject._MENU_RADAR_PLACEMENT
        health = root / subject._MENU_HEALTH
        nonce = '1' * 32
        health_receipt = workspace.arm_menu_cockpit_health(nonce)
        first = workspace.arm_menu_radar_placement(nonce)
        descriptor = root / subject._MENU_DESCRIPTOR
        descriptor.write_bytes(b'local staged descriptor')
        workspace.register_menu_input(descriptor)
        self.assertEqual(radar.read_bytes(), subject.render_radar_contact_action(nonce))
        self.assertEqual(health.read_bytes(), health_template.replace(subject._HEALTH_LEASE, nonce.encode('ascii')))
        self.assertTrue(workspace.guard())
        with self.assertRaisesRegex(RuntimeError, 'withdraw the current menu descriptor'):
            workspace.clear_menu_radar_placement(first)
        workspace.remove_menu_input(descriptor)
        workspace.clear_menu_radar_placement(first)
        second = workspace.arm_menu_radar_placement('2' * 32)
        with self.assertRaisesRegex(ValueError, 'another attempt'):
            workspace.clear_menu_radar_placement(first)
        self.assertEqual(radar.read_bytes(), subject.render_radar_contact_action('2' * 32))
        workspace.clear_menu_radar_placement(second)
        workspace.clear_menu_cockpit_health(health_receipt)
        self.assertEqual(radar.read_bytes(), subject.radar_contact_action_template())
        self.assertEqual(health.read_bytes(), health_template)
        self.assertTrue(workspace.guard())

    def test_menu_cockpit_crossing_requires_registered_opt_in(self):
        with self.assertRaisesRegex(RuntimeError, 'registered menu workspace'):
            self.workspace.arm_menu_cockpit_crossing('a' * 32)
        workspace, root, _ = self._register_menu_health()
        with self.assertRaisesRegex(ValueError, 'manifest'):
            workspace.arm_menu_cockpit_crossing('a' * 32)
        self.assertFalse((root / subject._MENU_COCKPIT_CROSSING).exists())
        self.assertTrue(workspace.guard())

    def test_menu_cockpit_crossing_rejects_bad_nonces_and_stale_receipts(self):
        workspace, root, _ = self._register_menu_health(crossing=True)
        md = root / subject._MENU_COCKPIT_CROSSING
        template = md.read_bytes()
        marker = b'__COCKPIT_CROSSING_NONCE__'
        self.assertEqual(template.count(marker), 1)
        for invalid in (None, b'a' * 32, 'f' * 31, '0' * 33, 'F' * 32, 'x' * 32, 'a' * 32 + '\n'):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'nonce'):
                workspace.arm_menu_cockpit_crossing(invalid)
        self.assertEqual(md.read_bytes(), template)
        first = workspace.arm_menu_cockpit_crossing('a' * 32)
        self.assertEqual(md.read_bytes(), template.replace(marker, b'a' * 32))
        with self.assertRaisesRegex(RuntimeError, 'unarmed'):
            workspace.arm_menu_cockpit_crossing('b' * 32)
        workspace.clear_menu_cockpit_crossing(first)
        self.assertEqual(md.read_bytes(), template)
        second = workspace.arm_menu_cockpit_crossing('b' * 32)
        with self.assertRaisesRegex(ValueError, 'another attempt'):
            workspace.clear_menu_cockpit_crossing(first)
        self.assertEqual(md.read_bytes(), template.replace(marker, b'b' * 32))
        self.assertTrue(workspace.guard())
        workspace.clear_menu_cockpit_crossing(second)
        self.assertEqual(md.read_bytes(), template)
        self.assertTrue(workspace.guard())

    def test_menu_cockpit_crossing_obeys_descriptor_guard_and_coexists_with_radar_and_health(self):
        workspace, root, _ = self._register_menu_health(crossing=True)
        health = workspace.arm_menu_cockpit_health('1' * 32)
        radar = workspace.arm_menu_radar_placement('2' * 32)
        md = root / subject._MENU_COCKPIT_CROSSING
        template = md.read_bytes()
        others = {p: pin for p, pin in workspace._manifest.items() if p != md}
        descriptor = root / subject._MENU_DESCRIPTOR
        descriptor.write_bytes(b'local staged descriptor')
        workspace.register_menu_input(descriptor)
        with self.assertRaisesRegex(RuntimeError, 'withdraw the current menu descriptor'):
            workspace.arm_menu_cockpit_crossing('3' * 32)
        workspace.remove_menu_input(descriptor)
        crossing = workspace.arm_menu_cockpit_crossing('3' * 32)
        with self.assertRaisesRegex(ValueError, 'another attempt'):
            workspace.clear_menu_cockpit_crossing(radar)
        descriptor.write_bytes(b'local staged descriptor')
        workspace.register_menu_input(descriptor)
        with self.assertRaisesRegex(RuntimeError, 'withdraw the current menu descriptor'):
            workspace.clear_menu_cockpit_crossing(crossing)
        workspace.remove_menu_input(descriptor)
        workspace.clear_menu_cockpit_crossing(crossing)
        self.assertEqual(md.read_bytes(), template)
        self.assertEqual({p: pin for p, pin in workspace._manifest.items() if p != md}, others)
        self.assertTrue(workspace.guard())
        workspace.clear_menu_radar_placement(radar)
        workspace.clear_menu_cockpit_health(health)
        self.assertTrue(workspace.guard())

    def test_menu_cockpit_crossing_preserves_foreign_file_on_clear(self):
        workspace, root, _ = self._register_menu_health(crossing=True)
        md = root / subject._MENU_COCKPIT_CROSSING
        receipt = workspace.arm_menu_cockpit_crossing('1' * 32)
        md.write_bytes(b'foreign replacement')
        with self.assertRaisesRegex(RuntimeError, 'fixture overlay file identity changed'):
            workspace.clear_menu_cockpit_crossing(receipt)
        self.assertEqual(md.read_bytes(), b'foreign replacement')

    def test_menu_health_preserves_pinned_bytes_on_lock_and_descriptor_registration_failure(self):
        workspace, root, template = self._register_menu_health()
        md = root / subject._MENU_HEALTH
        original = dict(workspace._manifest)
        with patch.object(subject.os, 'replace', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                workspace.arm_menu_cockpit_health('3' * 32)
        self.assertEqual(workspace._manifest, original)
        self.assertEqual(md.read_bytes(), template)
        receipt = workspace.arm_menu_cockpit_health('3' * 32)
        armed = md.read_bytes()
        with patch.object(subject.os, 'replace', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                workspace.clear_menu_cockpit_health(receipt)
        self.assertEqual(md.read_bytes(), armed)
        self.assertTrue(workspace.guard())
        destination = root / subject._MENU_DESCRIPTOR
        temporary = workspace.menu_descriptor_temp_directory(destination) / '.session-test'
        temporary.write_bytes(b'local staged descriptor')
        register = workspace.register_menu_input
        def fail_after_pin(path):
            register(path)
            raise RuntimeError('mock pin failure')
        with patch.object(workspace, 'register_menu_input', side_effect=fail_after_pin):
            with self.assertRaisesRegex(RuntimeError, 'mock pin failure'):
                workspace.publish_menu_descriptor(temporary, destination)
        self.assertFalse(destination.exists())
        self.assertNotIn(destination, workspace._manifest)
        workspace.clear_menu_cockpit_health(receipt)
        self.assertEqual(md.read_bytes(), template)
        self.assertTrue(workspace.guard())

    def test_menu_replacements_retry_a_transient_lock_after_rename(self):
        workspace, root, template = self._register_menu_health()
        md = root / subject._MENU_HEALTH
        descriptor = root / subject._MENU_DESCRIPTOR
        temporary = workspace.menu_descriptor_temp_directory(descriptor) / '.session-test'
        temporary.write_bytes(b'local staged descriptor')
        replace, read = subject.os.replace, subject._read_small_file
        locked = set()

        def lock_after_replace(source, destination):
            replace(source, destination)
            locked.add(destination)

        def read_after_lock(path):
            if path in locked:
                locked.remove(path)
                raise PermissionError('temporary post-replacement sharing lock')
            return read(path)

        with patch.object(subject.os, 'replace', side_effect=lock_after_replace), \
                patch.object(subject, '_read_small_file', side_effect=read_after_lock), \
                patch.object(subject.time, 'sleep') as sleep:
            receipt = workspace.arm_menu_cockpit_health('1' * 32)
            workspace.publish_menu_descriptor(temporary, descriptor)
        self.assertEqual(sleep.call_count, 2)
        self.assertTrue(workspace.guard())
        self.assertEqual(descriptor.read_bytes(), b'local staged descriptor')
        self.assertIn(b'1' * 32, md.read_bytes())
        workspace.remove_menu_input(descriptor)
        workspace.clear_menu_cockpit_health(receipt)
        self.assertEqual(md.read_bytes(), template)

    def test_unreadable_installed_health_md_locks_workspace(self):
        workspace, root, _ = self._register_menu_health()
        md = root / subject._MENU_HEALTH
        replace, read = subject.os.replace, subject._read_small_file
        replaced = False

        def lock_after_replace(source, destination):
            nonlocal replaced
            replace(source, destination)
            replaced = True

        def read_locked(path):
            if replaced and path == md:
                raise PermissionError('persistent sharing lock')
            return read(path)

        with patch.object(subject.os, 'replace', side_effect=lock_after_replace), \
                patch.object(subject, '_read_small_file', side_effect=read_locked), \
                patch.object(subject.time, 'sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError, 'workspace locked'):
                workspace.arm_menu_cockpit_health('1' * 32)
        self.assertEqual(sleep.call_count, 2)
        self.assertIn(b'1' * 32, md.read_bytes())
        with self.assertRaisesRegex(RuntimeError, 'workspace locked'):
            workspace.guard()
        with self.assertRaisesRegex(RuntimeError, 'registered menu workspace'):
            workspace.menu_descriptor_temp_directory(root / subject._MENU_DESCRIPTOR)

    def test_foreign_descriptor_after_rename_is_retained_and_locks_workspace(self):
        workspace, root, _ = self._register_menu_health()
        descriptor = root / subject._MENU_DESCRIPTOR
        temporary = workspace.menu_descriptor_temp_directory(descriptor) / '.session-test'
        temporary.write_bytes(b'local staged descriptor')
        other = workspace.view_directory / 'foreign'
        other.write_bytes(b'foreign replacement')
        replace = subject.os.replace

        def substitute_after_replace(source, destination):
            replace(source, destination)
            replace(other, destination)

        with patch.object(subject.os, 'replace', side_effect=substitute_after_replace):
            with self.assertRaisesRegex(RuntimeError, 'workspace locked'):
                workspace.publish_menu_descriptor(temporary, descriptor)
        self.assertEqual(descriptor.read_bytes(), b'foreign replacement')
        self.assertNotIn(descriptor, workspace._manifest)
        with self.assertRaisesRegex(RuntimeError, 'workspace locked'):
            workspace.guard()

    def _install_overlay_files(self):
        extension = self.workspace.view / 'extensions' / 'x4_lan_lab'
        files = {
            'ui/config.lua': b'private ticket config',
            'ui/probe.lua': b'fixture probe',
            'native/x4lan_net_64.dll': b'MZ fixture dll',
        }
        for relative, data in files.items():
            path = extension / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}

    def _prepare_and_register(self):
        # Release the retained log handle before the temporary tree is removed;
        # Windows cannot delete a file that is still open.
        self.addCleanup(self.workspace.close)
        self.workspace.prepare()
        self.assertFalse(self.workspace.download_dir.exists())
        # The receive layer creates this child beneath the restricted run root.
        self.workspace.download_dir.mkdir()
        (self.workspace.save_dir / 'save_009.xml.gz').write_bytes(b'staged fixture save')
        self.workspace.register_overlay(self._install_overlay_files())
        return self.workspace

    def test_prepare_register_log_append_redact_and_close_retain_artifacts(self):
        workspace = self._prepare_and_register()
        settings = workspace.profile_directory / 'config.xml'
        settings.write_bytes(b'X4 rewrote harmless runtime settings')
        self.assertTrue(workspace.guard())
        self.assertTrue(any(command[0] == 'icacls' and str(self.run_directory) in command
                            for command in self.commands))
        self.assertTrue(any(command[0] == 'icacls' and str(self.view_container) in command
                            for command in self.commands))
        self.assertEqual(self.acl_targets, [
            self.view_container,
            self.run_directory,
            self.documents / '45841',
            self.documents / '45841' / 'save',
            self.documents / '45841' / 'config.xml',
            self.documents / '45841' / 'content.xml',
        ])
        self.assertNotIn(self.game, self.acl_targets)
        self.assertNotIn(workspace.view, self.acl_targets)

        self.assertEqual(workspace.read_log(), b'')
        workspace.log_path.write_bytes(b'first line\n')
        first = workspace.read_log()
        self.assertEqual(first, b'first line\n')
        self.assertIs(workspace.read_log(), first)
        with workspace.log_path.open('ab') as output:
            output.write(b'second line\n')
        self.assertEqual(workspace.read_log(), b'first line\nsecond line\n')
        self.assertTrue(workspace.guard())

        config = workspace.view / 'extensions' / 'x4_lan_lab' / 'ui' / 'config.lua'
        self.assertTrue(workspace.redact_config())
        self.assertFalse(config.exists())
        self.assertTrue((config.parent / 'probe.lua').exists())
        workspace.close()
        self.assertTrue(workspace.view.exists())
        self.assertTrue(workspace.save_dir.exists())
        self.assertTrue(workspace.run_directory.exists())

    def test_guard_rejects_unmanifested_fixture_script(self):
        workspace = self._prepare_and_register()
        extra = workspace.view / 'extensions' / 'x4_lan_lab' / 'md' / 'unexpected.xml'
        extra.parent.mkdir()
        extra.write_text('<md/>')
        with self.assertRaisesRegex(ValueError, 'tree differs'):
            workspace.guard()

    def test_manifested_nested_faction_asset_is_pinned_by_guard(self):
        self.workspace.prepare()
        (self.workspace.save_dir / 'save_009.xml.gz').write_bytes(b'staged fixture save')
        hashes = self._install_overlay_files()
        asset = self.workspace.view / 'extensions/x4_lan_lab/assets/textures/ui/x4lan/x4lan_player1.dds'
        asset.parent.mkdir(parents=True)
        asset.write_bytes(b'fixture texture')
        hashes[asset.relative_to(self.workspace.view / 'extensions/x4_lan_lab').as_posix()] = hashlib.sha256(asset.read_bytes()).hexdigest()
        self.workspace.register_overlay(hashes)
        self.assertTrue(self.workspace.guard())
        asset.write_bytes(b'changed texture')
        with self.assertRaisesRegex(RuntimeError, 'identity changed'):
            self.workspace.guard()

    def test_register_does_not_bless_changed_existing_view_entries(self):
        self.workspace.prepare()
        marker = self.workspace.view / '.x4ls-view'
        marker.write_text('changed view marker\n')
        (self.workspace.save_dir / 'save_009.xml.gz').write_bytes(b'staged fixture save')
        hashes = self._install_overlay_files()
        with self.assertRaisesRegex(ValueError, 'pre-existing game view entry changed'):
            self.workspace.register_overlay(hashes)

    def test_register_rejects_prelaunch_settings_change(self):
        self.workspace.prepare()
        (self.workspace.save_dir / 'save_009.xml.gz').write_bytes(b'staged fixture save')
        hashes = self._install_overlay_files()
        content = self.workspace.profile_directory / 'content.xml'
        content.write_bytes(b'changed before launch')
        with self.assertRaisesRegex(ValueError, 'settings changed before launch'):
            self.workspace.register_overlay(hashes)

    def test_log_replacement_faults_the_reader(self):
        workspace = self._prepare_and_register()
        workspace.log_path.write_bytes(b'original\n')
        workspace.read_log()
        replacement = workspace.log_path.with_name('replacement.log')
        replacement.write_bytes(b'other file\n')
        if os.name == 'nt':
            # The retained handle does not share delete access, so Windows itself
            # refuses to replace the log while the reader holds it.
            with self.assertRaises(PermissionError):
                os.replace(replacement, workspace.log_path)
            workspace.read_log()
            return
        os.replace(replacement, workspace.log_path)
        with self.assertRaisesRegex(RuntimeError, 'replaced, shrunk'):
            workspace.read_log()

    def test_log_truncation_faults_the_reader(self):
        workspace = self._prepare_and_register()
        workspace.log_path.write_bytes(b'original line\n')
        workspace.read_log()
        workspace.log_path.write_bytes(b'short\n')
        with self.assertRaisesRegex(RuntimeError, 'replaced, shrunk'):
            workspace.read_log()

    def test_log_rewrite_with_same_size_is_detected_before_reusing_snapshot(self):
        workspace = self._prepare_and_register()
        workspace.log_path.write_bytes(b'old session\n')
        self.assertEqual(workspace.read_log(), b'old session\n')
        with workspace.log_path.open('r+b') as writable:
            writable.write(b'new')
        with self.assertRaisesRegex(RuntimeError, 'changed or shrunk'):
            workspace.read_log()

    def test_running_x4_is_refused_before_any_workspace_mutation(self):
        workspace = subject.WindowsFixtureWorkspace(
            self.game, self.view_container, self.run_directory)
        with patch.object(subject.subprocess, 'run', return_value=SimpleNamespace(
                stdout='"X4.exe","42"\r\n', stderr='', returncode=0)):
            with self.assertRaisesRegex(RuntimeError, 'already running'):
                workspace.prepare()
        self.assertFalse(self.view_container.exists())
        self.assertFalse(self.run_directory.exists())
        self.assertFalse((self.documents / '45841').exists())

    def test_existing_fixture_profile_and_sentinel_are_preserved(self):
        profile = self.documents / '45841'
        profile.mkdir()
        sentinel = profile / 'keep.bin'
        sentinel.write_bytes(b'keep this existing profile')
        with self.assertRaises(FileExistsError):
            self.workspace.prepare()
        self.assertEqual(sentinel.read_bytes(), b'keep this existing profile')
        self.assertFalse(self.view_container.exists())
        self.assertFalse(self.run_directory.exists())
        self.assertEqual(self.acl_targets, [])

    def test_fresh_company_profile_skips_existing_directory_file_and_dangling_link(self):
        capture = self.documents / str(subject.profile.CAPTURE_PROFILE)
        (capture / 'save').mkdir(parents=True)
        save = capture / 'save' / 'old.xml.gz'
        save.write_bytes(b'old save')
        first, second, third, *_ = [self.documents / str(number) for number in subject.profile.PROFILES]
        first.write_bytes(b'occupied')
        target = self.documents / 'missing'
        try:
            second.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            second.mkdir()
        workspace = subject.WindowsFixtureWorkspace(
            self.game, self.view_container, self.run_directory, fresh_company_profile=True)

        workspace.prepare()
        self.assertEqual(workspace.profile_id, int(third.name))
        self.assertEqual(workspace.profile_directory, third)
        self.assertEqual(workspace.log_path, third / 'x4authority.log')
        self.assertEqual(workspace.save_dir, third / 'save')
        self.assertEqual(self.acl_targets, [
            self.view_container, self.run_directory, third, workspace.save_dir,
            third / 'config.xml', third / 'content.xml'])
        self.assertTrue(workspace.guard())
        self.assertEqual(save.read_bytes(), b'old save')
        self.assertEqual(first.read_bytes(), b'occupied')
        if second.is_symlink():
            self.assertEqual(second.readlink(), target)
        self.assertFalse(target.exists())

    def test_fresh_company_profile_uses_capture_slot_when_absent(self):
        workspace = subject.WindowsFixtureWorkspace(
            self.game, self.view_container, self.run_directory, fresh_company_profile=True)
        workspace.prepare()
        self.assertEqual(workspace.profile_id, subject.profile.CAPTURE_PROFILE)

    def test_fresh_company_profile_skips_a_race_for_an_absent_slot(self):
        capture = self.documents / str(subject.profile.CAPTURE_PROFILE)
        prepare_fresh = subject.profile.prepare_fresh

        def race(profile_id, *args, **kwargs):
            if profile_id == subject.profile.CAPTURE_PROFILE:
                capture.mkdir()
                (capture / 'keep').write_bytes(b'racing owner')
            return prepare_fresh(profile_id, *args, **kwargs)

        workspace = subject.WindowsFixtureWorkspace(
            self.game, self.view_container, self.run_directory, fresh_company_profile=True)
        with patch.object(subject.profile, 'prepare_fresh', side_effect=race):
            workspace.prepare()
        self.assertEqual(workspace.profile_id, subject.profile.PROFILES[0])
        self.assertEqual((capture / 'keep').read_bytes(), b'racing owner')
        self.assertEqual(list(capture.iterdir()), [capture / 'keep'])
        self.assertNotIn(capture, self.acl_targets)

    def test_fresh_company_profile_skips_a_link_created_during_selection(self):
        target = self.root / 'other-profile'
        target.mkdir()
        keep = target / 'keep'
        keep.write_text('unchanged')
        link = self.documents / str(subject.profile.CAPTURE_PROFILE)
        try:
            probe = self.root / 'symlink-probe'
            probe.symlink_to(target, target_is_directory=True)
            probe.unlink()
        except (OSError, NotImplementedError):
            return  # Windows may forbid symlink creation.
        prepare_fresh = subject.profile.prepare_fresh

        def race(profile_id, *args, **kwargs):
            if profile_id == subject.profile.CAPTURE_PROFILE:
                link.symlink_to(target, target_is_directory=True)
            return prepare_fresh(profile_id, *args, **kwargs)

        workspace = subject.WindowsFixtureWorkspace(
            self.game, self.view_container, self.run_directory, fresh_company_profile=True)
        with patch.object(subject.profile, 'prepare_fresh', side_effect=race):
            workspace.prepare()
        self.assertEqual(workspace.profile_id, subject.profile.PROFILES[0])
        self.assertEqual(link.readlink(), target)
        self.assertEqual(keep.read_text(), 'unchanged')
        self.assertEqual(list(target.iterdir()), [keep])
        self.assertNotIn(link, self.acl_targets)

    def test_fresh_company_profile_stops_after_partial_preparation(self):
        capture = self.documents / str(subject.profile.CAPTURE_PROFILE)
        open_path = Path.open

        def race(path, *args, **kwargs):
            if path == capture / 'config.xml':
                with open_path(path, 'x') as sentinel:
                    sentinel.write('keep competing contents')
            return open_path(path, *args, **kwargs)

        workspace = subject.WindowsFixtureWorkspace(
            self.game, self.view_container, self.run_directory, fresh_company_profile=True)
        with patch.object(Path, 'open', race), self.assertRaises(FileExistsError):
            workspace.prepare()
        self.assertEqual((capture / 'config.xml').read_text(), 'keep competing contents')
        self.assertEqual(list(self.documents.iterdir()), [capture])
        self.assertFalse(self.view_container.exists())
        self.assertFalse(self.run_directory.exists())
        self.assertEqual(self.acl_targets, [])

    def test_all_reserved_company_profiles_occupied_leave_no_new_artifacts(self):
        occupied = {}
        for number in (subject.profile.CAPTURE_PROFILE, *subject.profile.PROFILES):
            directory = self.documents / str(number)
            directory.mkdir()
            sentinel = directory / 'keep'
            sentinel.write_text(str(number))
            occupied[sentinel] = str(number)
        workspace = subject.WindowsFixtureWorkspace(
            self.game, self.view_container, self.run_directory, fresh_company_profile=True)
        with self.assertRaisesRegex(FileExistsError, 'all reserved'):
            workspace.prepare()
        self.assertIsNone(workspace.profile_id)
        self.assertFalse(self.view_container.exists())
        self.assertFalse(self.run_directory.exists())
        self.assertEqual(self.acl_targets, [])
        self.assertEqual({path: path.read_text() for path in self.documents.glob('*/*')}, occupied)

    def test_reads_active_steam_account_from_current_user(self):
        registry = MagicMock(REG_DWORD=4)
        with patch.dict(sys.modules, {'winreg': registry}):
            with self.subTest('active account'):
                registry.QueryValueEx.return_value = (123456, 4)
                self.assertEqual(subject._active_steam_account_id(), 123456)
                registry.OpenKey.assert_called_with(registry.HKEY_CURRENT_USER, subject.steam.KEY)
                self.assertEqual(registry.QueryValueEx.call_args.args[1], 'ActiveUser')
            for value in ((0, 4), ('123456', 1), (True, 4)):
                with self.subTest(value=value):
                    registry.QueryValueEx.return_value = value
                    self.assertIsNone(subject._active_steam_account_id())
            registry.QueryValueEx.side_effect = FileNotFoundError
            self.assertIsNone(subject._active_steam_account_id())

    def test_pilot_settings_use_active_account_and_write_only_the_fresh_profile(self):
        current = self.documents / '123456' / 'config.xml'
        current.parent.mkdir()
        normal_settings = b'<root><res_width>1920</res_width><autosave>true</autosave></root>'
        current.write_bytes(normal_settings)
        bindings = b'<inputmap version="1"><config><param name="deadzone" value="10"/></config></inputmap>'
        inputmap = current.with_name('inputmap.xml')
        inputmap.write_bytes(bindings)
        other = self.documents / '234567' / 'config.xml'
        other.parent.mkdir()
        other.write_text('<root><res_width>2560</res_width></root>')
        other.with_name('inputmap.xml').write_bytes(b'<broken')
        reserved = self.documents / str(subject.PROFILE_ID)
        reserved.mkdir()
        workspace = subject.WindowsFixtureWorkspace(
            self.game, self.view_container, self.run_directory,
            fresh_company_profile=True, use_pilot_graphics=True)
        with patch.object(subject, '_active_steam_account_id', return_value=123456):
            workspace.prepare()
        created = (workspace.profile_directory / 'config.xml').read_text()
        self.assertIn('<res_width>1920</res_width>', created)
        self.assertIn('<autosave>false</autosave>', created)
        self.assertIn('<stopshipinmenu>false</stopshipinmenu>', created)
        private_map = workspace.profile_directory / 'inputmap.xml'
        self.assertEqual(private_map.read_bytes(), bindings)
        self.assertIn(private_map, self.acl_targets)
        self.assertEqual(current.read_bytes(), normal_settings)
        self.assertEqual(list(reserved.iterdir()), [])
        self.assertEqual(list(workspace.save_dir.iterdir()), [])
        self.workspace = workspace
        (workspace.save_dir / 'save_009.xml.gz').write_bytes(b'staged fixture save')
        private_map.write_bytes(b'changed before launch')
        with self.assertRaisesRegex(ValueError, 'settings changed before launch'):
            workspace.register_overlay(self._install_overlay_files())
        self.assertEqual(inputmap.read_bytes(), bindings)

    def test_explicit_graphics_config_bypasses_steam_lookup(self):
        source = self.root / 'X4 settings' / 'config.xml'
        source.parent.mkdir()
        source.write_text('<root><res_width>2560</res_width></root>')
        source.with_name('inputmap.xml').write_bytes(b'<inputmap/>')
        workspace = subject.WindowsFixtureWorkspace(
            self.game, self.view_container, self.run_directory,
            use_pilot_graphics=True, graphics_config=source)
        with patch.object(subject, '_active_steam_account_id') as account:
            workspace.prepare()
        account.assert_not_called()
        self.assertEqual(workspace.profile_id, subject.PROFILE_ID)
        self.assertEqual((workspace.profile_directory / 'inputmap.xml').read_bytes(), b'<inputmap/>')
        self.assertIn('<res_width>2560</res_width>',
                      (workspace.profile_directory / 'config.xml').read_text())

    def test_prepare_requires_windows_before_mutating(self):
        with patch.object(subject, '_is_windows', return_value=False):
            with self.assertRaisesRegex(RuntimeError, 'requires Windows'):
                self.workspace.prepare()
        self.assertFalse(self.view_container.exists())
        self.assertFalse(self.run_directory.exists())
        self.assertFalse((self.documents / '45841').exists())


if __name__ == '__main__':
    unittest.main()
