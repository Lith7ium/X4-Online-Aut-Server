"""The private combat overlay is explicit and seat-bound."""
from pathlib import Path
import re
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import authority_menu_same_process as same_process
from authority.company_motion_source import CompanyMotionSource


class MenuCombatOverlayTests(unittest.TestCase):
    def test_lua_menu_gate_admission_and_playback_scenarios(self):
        from lupa.luajit21 import LuaRuntime

        fixture = (same_process.ROOT / 'tests/authority_menu_same_process.lua').read_text(encoding='utf-8')
        gate = same_process.ROOT / 'src/authority/extensions' / same_process.EXTENSION_ID / 'ui/session_gate.lua'
        for mode in ('default', 'motion', 'cockpit', 'early_pause', 'combat', 'invalid_combat',
                     'options', 'options_windows', 'options_disconnect', 'options_fault', 'options_replaced',
                     'disconnect', 'disconnect_windows', 'receipt_failure', 'delayed_pause',
                     'trade', 'undock', 'fleet', 'fleet_windows', 'invalid_company_seat', 'invalid_company_port',
                     'invalid_company_undock_missing', 'invalid_company_undock_alias', 'invalid_company_undock_token',
                     'invalid_company_lease', 'invalid_company_epoch', 'invalid_company_view',
                     'invalid_company_version', 'invalid_company_fleet_only',
                     'target_component', 'invalid_target_component',
                     'pve', 'invalid_pve_string', 'invalid_pve_fraction', 'invalid_pve_boolean',
                     'invalid_pve_own', 'invalid_pve_bound', 'invalid_pve_offline', 'invalid_pve_range',
                     'invalid_pve_unknown', 'invalid_pve_pvp_mix', 'invalid_pve_disabled',
                     'invalid_pve_no_radar', 'pve_windows', 'invalid_pve_windows_no_health',
                     'invalid_pve_windows_health_nonce', 'invalid_pve_windows_own', 'invalid_pve_windows_bound',
                     'map_marker', 'invalid_marker', 'health', 'invalid_health', 'invalid_health_nonce',
                     'cockpit_flight', 'invalid_flight', 'cockpit_flight_5000', 'invalid_5000',
                     'compensated', 'compensated_windows', 'invalid_compensation', 'invalid_compensation_value',
                     'travel_crossing', 'travel_crossing_windows', 'invalid_5000_windows',
                     'travel_menu', 'travel_menu_windows', 'invalid_visit',
                     'company_travel', 'company_travel_windows',
                     'invalid_placement_flags', 'invalid_placement_value',
                     'invalid_placement_no_radar', 'invalid_placement_assets',
                     'crossing', 'crossing_windows', 'invalid_crossing_platform', 'invalid_crossing_no_radar',
                     'invalid_crossing_no_flight', 'invalid_crossing_false', 'invalid_crossing_assets'):
            with self.subTest(mode=mode):
                lua = LuaRuntime()
                lua.globals().arg = lua.table_from([mode, str(gate)])
                lua.execute(fixture)

    def test_staged_radar_lease_follows_one_menu_attempt_on_both_runtimes(self):
        from lupa.luajit21 import LuaRuntime

        from authority.company_radar_contact_scene import radar_contact_action_template

        fixture = (same_process.ROOT / 'tests/authority_menu_same_process.lua').read_text(encoding='utf-8')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            extension = root / same_process.EXTENSION_ID
            shutil.copytree(same_process.ROOT / 'src/authority/extensions' / extension.name, extension)
            with self.assertRaisesRegex(ValueError, 'invalid private motion option'):
                same_process.prepare_overlay(extension, motion_enabled=True, private_radar_placement=True)
            same_process.prepare_overlay(extension, motion_enabled=True, cockpit_radar_playback=True,
                                         private_radar_placement=True)
            descriptor = extension / same_process.SESSION_DESCRIPTOR
            scene = extension / same_process._RADAR_PLACEMENT_MD
            ui = extension / same_process._RADAR_PLACEMENT_UI
            template = radar_contact_action_template()
            self.assertEqual(scene.read_bytes(), template)
            self.assertIn(b'__RADAR_CONTACT_ACTION_LEASE__', template)
            self.assertIn(b'name="CheckContact"', template)
            gate = extension / 'ui/session_gate.lua'
            epoch, marker = 'd' * 32, 'c' * 32
            pinned = dict(epoch=epoch, run_id=marker, issued_count=2, binding_bits='11',
                          operational_bits='01', nonce='e' * 32)
            offer = SimpleNamespace(world_epoch='f' * 32, checkpoint_id='checkpoint-' + 'a' * 32, size=1,
                                    sha256='9' * 64, connection_handle=1, baseline_id=2,
                                    load_generation=3, attempt_id='8' * 32)
            bound = SimpleNamespace(offer=offer, marker=marker)
            target = root / '45841/save/save_009.xml.gz'
            options = dict(bound=bound, target=target, index=2, participant_port=47000,
                           participant_lease='b' * 32, menu_nonce='a' * 32, pump=lambda: None,
                           read_log=lambda: b'')
            with (patch.object(same_process, 'Checkpoint'),
                  patch.object(same_process, 'encode_bound_offer'),
                  patch.object(same_process, 'verify_join_snapshot', return_value=dict(pinned, mapping_sha256='6' * 64)),
                  patch.object(same_process, 'validate_full_snapshot', return_value=pinned),
                  patch.object(same_process, 'SessionWatch')):
                previous_overlay = previous_body = None
                for mode in ('placement', 'placement_windows'):
                    source = CompanyMotionSource(cockpit_radar_playback=True, private_radar_placement=True)
                    self.addCleanup(source.close)
                    watch = same_process.stage_session(extension, **options, motion_source=source)
                    armed = scene.read_bytes()
                    self.assertEqual(armed, source.radar_placement_scene())
                    self.assertNotEqual(armed, previous_body)
                    runtime = LuaRuntime()
                    runtime.globals().arg = runtime.table_from(
                        [mode, str(gate), str(descriptor), str(ui), str(scene)])
                    runtime.execute(fixture)
                    with self.assertRaisesRegex(RuntimeError, 'withdraw the current menu descriptor'):
                        same_process.clear_radar_placement(extension, watch.radar_placement_overlay)
                    same_process.clear_session(extension)
                    if previous_overlay is not None:
                        with self.assertRaisesRegex(ValueError, 'another attempt'):
                            same_process.clear_radar_placement(extension, previous_overlay)
                    next_source = CompanyMotionSource(cockpit_radar_playback=True, private_radar_placement=True)
                    self.addCleanup(next_source.close)
                    with self.assertRaisesRegex(ValueError, 'already armed'):
                        same_process.stage_session(extension, **options, motion_source=next_source)
                    same_process.clear_radar_placement(extension, watch.radar_placement_overlay)
                    self.assertEqual(scene.read_bytes(), template)
                    previous_overlay, previous_body = watch.radar_placement_overlay, armed

                source = CompanyMotionSource(cockpit_radar_playback=True, private_radar_placement=True)
                self.addCleanup(source.close)
                replace = same_process.os.replace

                def fail_descriptor(source_path, target_path):
                    if target_path == descriptor:
                        self.assertEqual(scene.read_bytes(), source.radar_placement_scene())
                        raise PermissionError('synthetic descriptor publication failure')
                    return replace(source_path, target_path)

                with (patch.object(same_process.os, 'replace', side_effect=fail_descriptor),
                      self.assertRaisesRegex(PermissionError, 'synthetic descriptor publication failure')):
                    same_process.stage_session(extension, **options, motion_source=source)
                self.assertEqual(scene.read_bytes(), template)
                self.assertFalse(descriptor.exists())

    def test_staged_crossing_is_nonce_bound_and_rolled_back(self):
        from lupa.luajit21 import LuaRuntime

        fixture = (same_process.ROOT / 'tests/authority_menu_same_process.lua').read_text(encoding='utf-8')
        source_ui, template = same_process._cockpit_crossing_assets()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundled = same_process.ROOT / 'src/authority/extensions' / same_process.EXTENSION_ID
            options = dict(motion_enabled=True, cockpit_radar_playback=True, cockpit_flight=True)
            plain, explicit = (root / branch / same_process.EXTENSION_ID for branch in ('plain', 'trial'))
            for extension in (plain, explicit):
                shutil.copytree(bundled, extension)
            same_process.prepare_overlay(plain, **options)
            self.assertFalse((plain / same_process._COCKPIT_CROSSING_UI).exists())
            self.assertFalse((plain / same_process._COCKPIT_CROSSING_MD).exists())
            with self.assertRaisesRegex(ValueError, 'complete cockpit radar and flight'):
                same_process.prepare_overlay(explicit, motion_enabled=True, private_cockpit_crossing=True)
            with (patch.object(same_process.sys, 'platform', 'unsupported'),
                  self.assertRaisesRegex(ValueError, 'requires a supported menu')):
                same_process.prepare_overlay(explicit, **options, private_cockpit_crossing=True)
            same_process.prepare_overlay(explicit, **options, private_cockpit_crossing=True)
            descriptor = explicit / same_process.SESSION_DESCRIPTOR
            ui = explicit / same_process._COCKPIT_CROSSING_UI
            scene = explicit / same_process._COCKPIT_CROSSING_MD
            self.assertEqual(scene.read_bytes(), template)
            self.assertEqual(ui.read_bytes(), source_ui)
            marker = 'c' * 32
            pinned = dict(epoch='d' * 32, run_id=marker, issued_count=2, binding_bits='11',
                          operational_bits='01', nonce='e' * 32)
            offer = SimpleNamespace(world_epoch='f' * 32, checkpoint_id='checkpoint-' + 'a' * 32, size=1,
                                    sha256='9' * 64, connection_handle=1, baseline_id=2,
                                    load_generation=3, attempt_id='8' * 32)
            bound = SimpleNamespace(offer=offer, marker=marker)
            settings = dict(bound=bound, target=root / '45841/save/save_009.xml.gz', index=2,
                            participant_port=47000, participant_lease='b' * 32, menu_nonce='a' * 32,
                            pump=lambda: None, read_log=lambda: b'', private_cockpit_crossing=True)

            def source(*, flight=True):
                motion = CompanyMotionSource(cockpit_radar_playback=True,
                                             **same_process.menu_cockpit_flight_options(flight))
                self.addCleanup(motion.close)
                return motion

            with (patch.object(same_process, 'Checkpoint'),
                  patch.object(same_process, 'encode_bound_offer'),
                  patch.object(same_process, 'verify_join_snapshot', return_value=dict(pinned, mapping_sha256='6' * 64)),
                  patch.object(same_process, 'validate_full_snapshot', return_value=pinned),
                  patch.object(same_process, 'SessionWatch')):
                with self.assertRaisesRegex(ValueError, 'complete cockpit radar and flight'):
                    same_process.stage_session(explicit, **settings, motion_source=source(flight=False))
                with self.assertRaisesRegex(ValueError, 'matching workspace'):
                    same_process.stage_session(explicit, **settings, motion_source=source(),
                                               windows_menu_workspace=object())
                ui.write_bytes(source_ui + b'-- changed')
                with self.assertRaisesRegex(ValueError, 'UI was not installed or changed'):
                    same_process.stage_session(explicit, **settings, motion_source=source())
                ui.write_bytes(source_ui)
                previous = None
                for mode in ('crossing', 'travel_crossing'):
                    watch = same_process.stage_session(explicit, **settings, motion_source=source(),
                                                       trial_native_velocity_5000=mode == 'travel_crossing')
                    runtime = LuaRuntime()
                    runtime.globals().arg = runtime.table_from(
                        [mode, str(explicit / 'ui/session_gate.lua'), str(descriptor), str(ui), str(scene)])
                    runtime.execute(fixture)  # Actual descriptor and armed MD are present when stock load is issued.
                    self.assertNotEqual(scene.read_bytes(), template)
                    with self.assertRaisesRegex(RuntimeError, 'withdraw the current menu descriptor'):
                        same_process.clear_cockpit_crossing(explicit, watch.cockpit_crossing_overlay)
                    same_process.clear_session(explicit)
                    if previous is not None:
                        with self.assertRaisesRegex(ValueError, 'another attempt'):
                            same_process.clear_cockpit_crossing(explicit, previous)
                    same_process.clear_cockpit_crossing(explicit, watch.cockpit_crossing_overlay)
                    self.assertEqual(scene.read_bytes(), template)
                    previous = watch.cockpit_crossing_overlay

                replace = same_process.os.replace

                def fail_publish(src, dest):
                    if dest == descriptor:
                        self.assertNotIn(same_process._COCKPIT_CROSSING_NONCE, scene.read_bytes())
                        raise PermissionError('synthetic descriptor publish')
                    return replace(src, dest)

                with (patch.object(same_process.os, 'replace', side_effect=fail_publish),
                      self.assertRaisesRegex(PermissionError, 'synthetic descriptor publish')):
                    same_process.stage_session(explicit, **settings, motion_source=source())
                self.assertFalse(descriptor.exists())
                self.assertEqual(scene.read_bytes(), template)

                # On Windows the registered workspace owns both publication
                # and rollback. Do not use the unregistered Linux writer.
                for publish_ok, travel in ((False, False), (True, False), (False, True), (True, True)):
                    with (self.subTest(windows_publish=publish_ok, travel=travel),
                          patch.object(same_process.sys, 'platform', 'win32')):
                        with self.assertRaisesRegex(ValueError, 'matching workspace'):
                            same_process.stage_session(explicit, **settings, motion_source=source())
                        with self.assertRaisesRegex(ValueError, 'Windows 5000'):
                            same_process.stage_session(explicit, **dict(settings, private_cockpit_crossing=False),
                                                       motion_source=source(), trial_native_velocity_5000=True)
                        receipt = object()
                        overlay = []

                        def arm_crossing(nonce):
                            self.assertRegex(nonce, r'^[0-9a-f]{32}$')
                            self.assertFalse(descriptor.exists())
                            overlay.append(nonce)
                            return receipt

                        def publish_crossing(temporary, destination):
                            self.assertEqual(destination, descriptor)
                            self.assertIn(f'nonce="{overlay[0]}"', temporary.read_text())
                            self.assertIn('private_cockpit_crossing=true', temporary.read_text())
                            self.assertIs('trial_cockpit_native_velocity_5000=true' in temporary.read_text(), travel)
                            if not publish_ok:
                                raise PermissionError('synthetic Windows publication failure')
                            temporary.replace(destination)

                        workspace = SimpleNamespace(arm_menu_cockpit_crossing=arm_crossing,
                                                    clear_menu_cockpit_crossing=overlay.append,
                                                    publish_menu_descriptor=publish_crossing)
                        attempt = dict(settings, motion_source=source(), windows_menu_workspace=workspace,
                                       descriptor_temp_dir=root, trial_native_velocity_5000=travel)
                        if publish_ok:
                            watch = same_process.stage_session(explicit, **attempt)
                            self.assertIs(watch.cockpit_crossing_overlay, receipt)
                            self.assertEqual(len(overlay), 1)
                            same_process.clear_session(explicit)
                        else:
                            with self.assertRaisesRegex(PermissionError, 'synthetic Windows publication failure'):
                                same_process.stage_session(explicit, **attempt)
                            self.assertIs(overlay[-1], receipt)
                        self.assertFalse(descriptor.exists())
                        self.assertEqual(scene.read_bytes(), template)

    def test_menu_cockpit_flight_flag_bundle(self):
        self.assertFalse(same_process.menu_cockpit_flight_enabled(False, False, False))
        self.assertTrue(same_process.menu_cockpit_flight_enabled(True, True, True))
        with self.assertRaisesRegex(ValueError, 'together'):
            same_process.menu_cockpit_flight_enabled(True, False, True)

    def test_health_template_tracks_only_its_verified_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            extension = root / same_process.EXTENSION_ID
            shutil.copytree(same_process.ROOT / 'src/authority/extensions' / extension.name, extension)
            with self.assertRaises(ValueError):
                same_process.prepare_overlay(extension, cockpit_health_enabled=True)
            same_process.prepare_overlay(extension, motion_enabled=True, cockpit_radar_playback=True,
                                         combat_enabled=True, cockpit_health_enabled=True)
            md = extension / 'md/company_cockpit_health.xml'
            descriptor = extension / same_process.SESSION_DESCRIPTOR
            inert = md.read_bytes()
            self.assertIn(b'__COCKPIT_HEALTH_LEASE__', inert)
            epoch, marker = 'a' * 32, 'b' * 32
            pinned = dict(epoch=epoch, issued_count=3, binding_bits='111', operational_bits='011', nonce='c' * 32)
            offer = SimpleNamespace(world_epoch='d' * 32, checkpoint_id='checkpoint-1', size=1,
                                    sha256='e' * 64, connection_handle=1, baseline_id=1,
                                    load_generation=1, attempt_id='f' * 32)
            options = dict(bound=SimpleNamespace(offer=offer, marker=marker), index=2,
                           target=root / '45841/save/save_009.xml.gz', participant_port=47000,
                           participant_lease='4' * 32, menu_nonce='5' * 32, pump=lambda: None,
                           read_log=lambda: b'', combat_enabled=True)
            saved = dict(pinned, mapping_sha256='6' * 64)

            def stage(*, health=True, preview=False, **extra):
                motion = CompanyMotionSource(cockpit_radar_playback=True)
                self.addCleanup(motion.close)
                if health:
                    motion.enable_cockpit_health(shield_preview_trial=preview)
                return same_process.stage_session(extension, **options, motion_source=motion, **extra)

            with (patch.object(same_process, 'Checkpoint'), patch.object(same_process, 'encode_bound_offer'),
                  patch.object(same_process, 'verify_join_snapshot', return_value=saved),
                  patch.object(same_process, 'validate_full_snapshot', return_value=pinned),
                  patch.object(same_process, 'SessionWatch', side_effect=lambda *args: SimpleNamespace())):
                self.assertIsNone(stage(health=False).cockpit_health_overlay)
                self.assertEqual(md.read_bytes(), inert)
                self.assertNotIn('cockpit_health=', descriptor.read_text())
                self.assertNotIn('shield_preview_trial=', descriptor.read_text())
                same_process.clear_session(extension)

                configure = CompanyMotionSource.configure
                for health, value in ((False, True), (True, False)):
                    def invalid_preview(instance, *args, **kwargs):
                        return dict(configure(instance, *args, **kwargs), shield_preview_trial=value)

                    with (self.subTest(health=health, value=value),
                          patch.object(CompanyMotionSource, 'configure', invalid_preview),
                          self.assertRaisesRegex(ValueError, 'prepared PvP cockpit health')):
                        stage(health=health)
                    self.assertFalse(descriptor.exists())
                    self.assertEqual(md.read_bytes(), inert)

                replace = same_process.os.replace

                def fail_descriptor(source, destination):
                    if destination == descriptor:
                        self.assertNotEqual(md.read_bytes(), inert)
                        raise OSError('fixture publication failure')
                    return replace(source, destination)

                with patch.object(same_process.os, 'replace', side_effect=fail_descriptor):
                    with self.assertRaisesRegex(OSError, 'fixture publication failure'):
                        stage()
                self.assertEqual(md.read_bytes(), inert)
                self.assertFalse(descriptor.exists())

                receipt = object()
                calls = []

                def arm(nonce):
                    self.assertRegex(nonce, r'^[0-9a-f]{32}$')
                    self.assertFalse(descriptor.exists())
                    calls.append(nonce)
                    return receipt

                def publish(temporary, destination):
                    self.assertEqual(destination, descriptor)
                    self.assertIn(f'nonce="{calls[0]}"', temporary.read_text())
                    self.assertIn('cockpit_health=true', temporary.read_text())
                    raise OSError('Windows fixture publication failure')

                workspace = SimpleNamespace(arm_menu_cockpit_health=arm, publish_menu_descriptor=publish,
                                            clear_menu_cockpit_health=lambda value: calls.append(value))
                with self.assertRaisesRegex(OSError, 'Windows fixture publication failure'):
                    stage(windows_menu_workspace=workspace, descriptor_temp_dir=root)
                self.assertIs(calls[1], receipt)
                self.assertFalse(descriptor.exists())

                with self.assertRaisesRegex(ValueError, 'Windows menu MD staging requires'):
                    stage(health=False, trial_pve_target_index=3, windows_menu_workspace=workspace)
                self.assertEqual(len(calls), 2)

                def publish_pve(temporary, destination):
                    body = temporary.read_text()
                    self.assertIn(f'nonce="{calls[-1]}"', body)
                    self.assertIn('cockpit_health=true', body)
                    self.assertIn(f'combat={{epoch="{epoch}",index=2,shield_burst=true,pve_target_index=3}}', body)
                    temporary.replace(destination)

                workspace.publish_menu_descriptor = publish_pve
                self.assertIs(stage(trial_pve_target_index=3, windows_menu_workspace=workspace,
                                    descriptor_temp_dir=root).cockpit_health_overlay, receipt)
                self.assertTrue(descriptor.is_file())
                same_process.clear_session(extension)

                first = stage().cockpit_health_overlay
                self.assertIn('cockpit_health=true', descriptor.read_text())
                first_md = md.read_bytes()
                motion_nonce = re.search(r'motion=\{[^}]*nonce="([0-9a-f]{32})"', descriptor.read_text())[1]
                self.assertEqual(first_md, inert.replace(b'__COCKPIT_HEALTH_LEASE__', motion_nonce.encode()))
                same_process.clear_session(extension)
                with self.assertRaisesRegex(ValueError, 'already armed'):
                    stage(health=False)
                same_process.clear_cockpit_health(extension, first)
                self.assertEqual(md.read_bytes(), inert)
                offer.load_generation += 1
                second = stage(preview=True).cockpit_health_overlay
                second_md = md.read_bytes()
                self.assertIn('shield_preview_trial=true', descriptor.read_text())
                self.assertNotEqual(first_md, second_md)
                same_process.clear_session(extension)
                with self.assertRaisesRegex(ValueError, 'another attempt'):
                    same_process.clear_cockpit_health(extension, first)
                self.assertEqual(md.read_bytes(), second_md)
                md.write_bytes(second_md + b'foreign')
                with self.assertRaisesRegex(ValueError, 'modified'):
                    same_process.clear_cockpit_health(extension, second)
                self.assertEqual(md.read_bytes(), second_md + b'foreign')
                witness = root / 'foreign.xml'
                witness.write_bytes(inert)
                md.unlink()
                md.symlink_to(witness)
                with self.assertRaisesRegex(ValueError, 'ordinary file'):
                    stage()
                self.assertEqual(witness.read_bytes(), inert)
                self.assertTrue(md.is_symlink())
                md.unlink()
                md.write_bytes(inert)
                observer = extension / 'ui/combat_observer.lua'
                observer.write_bytes(observer.read_bytes() + b'foreign')
                with self.assertRaisesRegex(ValueError, 'health UI changed'):
                    stage()
                self.assertFalse(descriptor.exists())
                self.assertEqual(md.read_bytes(), inert)

    def test_combat_assets_and_verified_seat_descriptor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            extension = root / same_process.EXTENSION_ID
            source = same_process.ROOT / 'src/authority/extensions' / extension.name
            shutil.copytree(source, extension)
            with self.assertRaises(ValueError):
                same_process.prepare_overlay(extension, combat_enabled=True)
            with self.assertRaises(ValueError):
                same_process.prepare_overlay(extension, motion_enabled=True, private_map_marker=True)
            with self.assertRaises(ValueError):
                same_process.prepare_overlay(extension, motion_enabled=True, cockpit_flight=True)
            same_process.prepare_overlay(extension, motion_enabled=True, cockpit_radar_playback=True,
                                         combat_enabled=True, private_map_marker=True, cockpit_flight=True)
            self.assertIn('ui/company_map_marker.lua', (extension / 'ui.xml').read_text())
            self.assertIn('ui/company_cockpit_velocity.lua', (extension / 'ui.xml').read_text())
            self.assertTrue((extension / 'md/company_cockpit_velocity.xml').is_file())
            self.assertIn('ui/company_gun_source.lua', (extension / 'ui.xml').read_text())
            self.assertTrue((extension / 'md/company_gun_source.xml').is_file())
            self.assertFalse((extension / 'md/company_cockpit_health.xml').exists())

            epoch, marker = 'a' * 32, 'b' * 32
            pinned = dict(epoch=epoch, issued_count=3, binding_bits='111', operational_bits='011', nonce='c' * 32)
            offer = SimpleNamespace(world_epoch='d' * 32, checkpoint_id='checkpoint-1', size=1,
                                    sha256='e' * 64, connection_handle=1, baseline_id=1,
                                    load_generation=1, attempt_id='f' * 32)
            bound = SimpleNamespace(offer=offer, marker=marker)
            motion = object.__new__(CompanyMotionSource)
            settings = dict(index=2, port=47001, lease='1' * 32, generation='2' * 32, nonce='3' * 32,
                            cockpit_radar_playback=True, cockpit_max_pilots=3)
            target = root / '45841/save/save_009.xml.gz'
            options = dict(bound=bound, target=target, index=2, participant_port=47000,
                           participant_lease='4' * 32, menu_nonce='5' * 32, pump=lambda: None,
                           read_log=lambda: b'', motion_source=motion)
            saved = dict(pinned, mapping_sha256='6' * 64)
            with (patch.object(same_process, 'Checkpoint'),
                  patch.object(same_process, 'encode_bound_offer'),
                  patch.object(same_process, 'verify_join_snapshot', return_value=saved),
                  patch.object(same_process, 'validate_full_snapshot', return_value=pinned),
                  patch.object(same_process, 'SessionWatch'),
                  patch.object(CompanyMotionSource, 'configure', return_value=settings)):
                def guard_prepared_view():
                    self.assertFalse(any((extension / 'ui').glob('.session-*')))
                    self.assertEqual(len(list(root.glob('.session-*'))), 1)

                same_process.stage_session(extension, **options, descriptor_temp_dir=root,
                                           before_publish=guard_prepared_view)
                self.assertFalse(any(root.glob('.session-*')))
                path = extension / same_process.SESSION_DESCRIPTOR
                self.assertNotIn('combat=', path.read_text())
                self.assertNotIn('flight_trail_trial=', path.read_text())
                self.assertNotIn('trial_arrival_compensation=', path.read_text())
                self.assertNotIn('sector_visit_trial=', path.read_text())
                same_process.clear_session(extension)
                with self.assertRaisesRegex(ValueError, 'complete cockpit flight descriptor'):
                    same_process.stage_session(extension, **options, trial_native_velocity_5000=True)
                with self.assertRaisesRegex(ValueError, 'complete cockpit flight descriptor'):
                    same_process.stage_session(extension, **options, trial_arrival_compensation=True)
                with self.assertRaisesRegex(ValueError, 'unavailable or inoperable'):
                    same_process.stage_session(extension, **(options | {'index': 1}), combat_enabled=True)
                settings['private_map_marker'] = True
                marker = extension / 'ui/company_map_marker.lua'
                marker.rename(root / marker.name)
                with self.assertRaisesRegex(ValueError, 'map marker'):
                    same_process.stage_session(extension, **options)
                (root / marker.name).rename(marker)
                settings['sector_visit_trial'] = True
                with self.assertRaisesRegex(ValueError, 'sector visit reporting'):
                    same_process.stage_session(extension, **options)
                settings['flight_trail_trial'] = True
                with self.assertRaisesRegex(ValueError, 'prepared native velocity'):
                    same_process.stage_session(extension, **options)
                settings.update(same_process.menu_cockpit_flight_options(True))
                settings['trial_cockpit_native_velocity_5000'] = True
                with self.assertRaisesRegex(ValueError, 'invalid private Company motion'):
                    same_process.stage_session(extension, **options, trial_native_velocity_5000=True)
                settings.pop('trial_cockpit_native_velocity_5000')
                settings['trial_arrival_compensation'] = True
                with self.assertRaisesRegex(ValueError, 'invalid private Company motion'):
                    same_process.stage_session(extension, **options, trial_arrival_compensation=True)
                settings.pop('trial_arrival_compensation')
                with self.assertRaises(ValueError):
                    same_process.stage_session(extension, **options, trial_arrival_compensation=1)
                same_process.stage_session(extension, **options, trial_arrival_compensation=True)
                self.assertIn('trial_arrival_compensation=true', path.read_text())
                self.assertNotIn('trial_arrival_compensation', settings)
                same_process.clear_session(extension)
                settings['sector_visit_trial'] = False
                with self.assertRaisesRegex(ValueError, 'sector visit reporting'):
                    same_process.stage_session(extension, **options)
                settings['sector_visit_trial'] = True
                same_process.stage_session(extension, **options, combat_enabled=True)
                self.assertIn('sector_visit_trial=true', path.read_text())
                for key in same_process.menu_cockpit_flight_options(True):
                    self.assertIn(f'{key}=true', path.read_text())
                self.assertIn('private_map_marker=true', path.read_text())
                self.assertIn(f'combat={{epoch="{epoch}",index=2,shield_burst=true}}', path.read_text())
                self.assertNotIn('trial_cockpit_native_velocity_5000', path.read_text())
                self.assertNotIn('allow_target_component', path.read_text())
                self.assertNotIn('pve_target_index', path.read_text())
                same_process.clear_session(extension)
                with self.assertRaisesRegex(ValueError, 'requires menu Company combat'):
                    same_process.stage_session(extension, **options, trial_pve_target_index=3)
                with self.assertRaisesRegex(ValueError, 'mutually exclusive'):
                    same_process.stage_session(extension, **options, combat_enabled=True,
                                               trial_pve_target_index=3, trial_pvp_target_component=True)
                for invalid in (True, 0, 200001, '3'):
                    with self.subTest(invalid_pve_index=invalid), self.assertRaisesRegex(ValueError, 'between'):
                        same_process.stage_session(extension, **options, combat_enabled=True,
                                                   trial_pve_target_index=invalid)
                for unavailable in (1, 2, 4):
                    with self.subTest(unavailable_pve_index=unavailable), self.assertRaisesRegex(
                            ValueError, 'distinct operational ship'):
                        same_process.stage_session(extension, **options, combat_enabled=True,
                                                   trial_pve_target_index=unavailable)
                self.assertFalse(path.exists())
                same_process.stage_session(extension, **options, combat_enabled=True, trial_pve_target_index=3)
                self.assertIn(f'combat={{epoch="{epoch}",index=2,shield_burst=true,pve_target_index=3}}',
                              path.read_text())
                same_process.clear_session(extension)
                with self.assertRaisesRegex(ValueError, 'requires private Company combat'):
                    same_process.stage_session(extension, **options, trial_pvp_target_component=True)
                same_process.stage_session(extension, **options, combat_enabled=True, trial_pvp_target_component=True)
                self.assertIn('shield_burst=true,allow_target_component=true}', path.read_text())
                same_process.clear_session(extension)
                same_process.stage_session(extension, **options, trial_native_velocity_5000=True)
                self.assertIn('trial_cockpit_native_velocity_5000=true', path.read_text())
                self.assertNotIn('trial_cockpit_native_velocity_5000', settings)
