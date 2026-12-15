"""Offline Windows launch & diagnostics preflight suite for revision 61d0d0fc.

SYNTHETIC / OFFLINE ONLY:
- Uses TemporaryDirectory paths exclusively; never reads, modifies, or deletes
  any real Steam install, real X4 profile, %LOCALAPPDATA%, or live endpoint.
- Exercises real Windows PowerShell 5.1 (tools/run_authority_windows_client.ps1),
  real NTFS junctions and icacls inside TemporaryDirectory, real Python launcher/
  workspace/session/combat modules, and real LuaJIT (lupa.luajit21) execution of
  authority Lua modules with mocked FFI/X4 callbacks.
"""
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for entry in (ROOT / 'src', ROOT / 'tools', ROOT / 'tools/dev'):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import make_authority_windows_client_package as pkg
from authority import combat_capture, company_cockpit_health, company_combat_source
from authority import experimental_windows_fixture_overlay as overlay
from authority import load_observations, windows_fixture_session, windows_fixture_workspace as ws
from authority.company_fleet_source import CompanyFleetSource
from authority.company_motion_source import CompanyMotionSource
from authority.company_purchase_source import CompanyPurchaseSource
from authority.load_messages import Offer
from authority.trusted_marker_load_session import MarkerBoundOffer
from lockstep.launcher import game, profile

CLI_SPEC = importlib.util.spec_from_file_location(
    'preflight_windows_cli', ROOT / 'tools/dev/authority_windows_fixture_client.py')
CLI = importlib.util.module_from_spec(CLI_SPEC)
CLI_SPEC.loader.exec_module(CLI)

PS1 = ROOT / 'tools/run_authority_windows_client.ps1'

try:
    from lupa import luajit21 as lupa_luajit
except ImportError:
    lupa_luajit = None


def _sample_offer():
    offer = Offer(
        world_epoch='a' * 32, connection_handle=1, baseline_id=2, load_generation=3,
        checkpoint_id='checkpoint-' + 'b' * 32, sha256='c' * 64,
        attempt_id='d' * 32, size=100, name='j1.xml.gz',
    )
    return MarkerBoundOffer(offer, 'e' * 32)


def _sample_registry(epoch='1' * 32, count=10, marker='e' * 32):
    status = ('ready', epoch, count, '2' * 64)
    snapshot = {
        'format': 3, 'source_registry_checked': True,
        'evidence_scope': 'saved checkpoint bytes only',
        'run_id': marker, 'epoch': epoch, 'issued_count': count,
        'mapping_sha256': '2' * 64,
        'availability_bits': '1' * count, 'operational_bits': '1' * count,
        'available_count': count, 'unavailable_count': 0, 'operational_count': count,
    }
    return status, snapshot


def _make_fake_package_tree(root):
    """Create a minimal synthetic package tree with a copy of PS1 and a Python arg echoer."""
    pkg_dir = root / 'pkg'
    (pkg_dir / 'tools' / 'dev').mkdir(parents=True)
    (pkg_dir / 'tools' / 'run_authority_windows_client.ps1').write_text(
        PS1.read_text(encoding='utf-8'), encoding='utf-8')
    return pkg_dir


class SteamLibraryOutsideCTests(unittest.TestCase):
    """Verify how non-C: Steam libraries are discovered, validated, and constrained."""

    def test_vdf_parser_handles_non_c_escaped_paths_and_exposes_case_sensitivity(self):
        vdf = (
            '"libraryfolders"\n{\n'
            '  "0" { "path" "C:\\\\Program Files (x86)\\\\Steam" }\n'
            '  "1" { "path" "D:\\\\SteamLibrary" }\n'
            '  "2" { "path" "E:\\\\Games\\\\Steam Library" }\n'
            '}\n'
        )
        self.assertEqual(game.library_paths(vdf), [
            Path(r'C:\Program Files (x86)\Steam'),
            Path(r'D:\SteamLibrary'),
            Path(r'E:\Games\Steam Library'),
        ])
        # Uppercase "Path" is not matched (regex is case-sensitive).
        upper_vdf = '"libraryfolders" { "1" { "Path" "D:\\\\SteamLibrary" } }'
        self.assertEqual(game.library_paths(upper_vdf), [])

    def test_find_install_skips_stale_c_manifest_and_discovers_external_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            steam_c = root / 'SteamC'
            lib_d = root / 'ExternalD' / 'Steam Library'
            (steam_c / 'steamapps').mkdir(parents=True)
            # Stale manifest on C: without X4.exe must be skipped.
            (steam_c / 'steamapps' / 'appmanifest_392160.acf').write_text('"AppState" {}')
            escaped_lib = str(lib_d).replace('\\', '\\\\')
            (steam_c / 'steamapps' / 'libraryfolders.vdf').write_text(
                f'"libraryfolders" {{ "0" {{ "path" "{str(steam_c).replace(chr(92), chr(92)*2)}" }} '
                f'"1" {{ "path" "{escaped_lib}" }} }}', encoding='utf-8')
            install = lib_d / 'steamapps' / 'common' / 'X4 Foundations'
            install.mkdir(parents=True)
            (lib_d / 'steamapps' / 'appmanifest_392160.acf').write_text('"AppState" {}')
            (install / 'X4.exe').write_bytes(b'MZ fake')

            self.assertEqual(game.find_install(steam_c), install)

            # Only config/libraryfolders.vdf without steamapps/libraryfolders.vdf is not discovered.
            (steam_c / 'config').mkdir()
            (steam_c / 'steamapps' / 'libraryfolders.vdf').replace(
                steam_c / 'config' / 'libraryfolders.vdf')
            with self.assertRaises(FileNotFoundError):
                game.find_install(steam_c)

    def test_cross_drive_disjointness_and_view_drive_enforcement(self):
        # Cross-drive paths (C: Documents vs D: game/view/run) must be disjoint,
        # while view_container on C: with game on D: must be rejected.
        self.assertFalse(ws._overlap(r'C:\Users\Pilot\Documents\Egosoft\X4',
                                     r'D:\SteamLibrary\steamapps\common\X4 Foundations'))
        ws._check_disjoint((
            PureWindowsPath(r'D:\SteamLibrary\steamapps\common\X4 Foundations'),
            PureWindowsPath(r'C:\Users\Pilot\Documents\Egosoft\X4'),
            PureWindowsPath(r'D:\SteamLibrary\steamapps\common\x4-authority-1-view'),
            PureWindowsPath(r'D:\SteamLibrary\steamapps\common\x4-authority-1-run'),
        ))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_game = root / 'game'
            fake_game.mkdir()
            fake_docs = root / 'docs'
            fake_docs.mkdir()
            workspace = ws.WindowsFixtureWorkspace(
                fake_game, root / 'view', root / 'run')
            # Simulate game on D: and view container on C:.
            with (patch.object(ws, '_is_windows', return_value=True),
                  patch.object(ws, '_directory_chain', side_effect=lambda p: p),
                  patch.object(ws.profile, 'documents', return_value=fake_docs),
                  patch.object(ws.game, 'verify_exe'),
                  patch.object(ws.os.path, 'splitdrive',
                               side_effect=lambda s: ('D:', s) if s == str(fake_game) else ('C:', s))):
                with self.assertRaisesRegex(ValueError, 'view container must be on the game drive'):
                    workspace.prepare()

    @unittest.skipUnless(os.name == 'nt' and shutil.which('powershell'), 'Windows PowerShell 5.1 required')
    def test_powershell_workroot_drive_check_and_junction_reparse_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real_lib = root / 'RealLib'
            real_game = real_lib / 'steamapps' / 'common' / 'X4 Foundations'
            real_game.mkdir(parents=True)
            (real_game / 'X4.exe').write_bytes(b'MZ fake')
            docs = root / 'Documents' / 'Egosoft' / 'X4'
            docs.mkdir(parents=True)

            # Real NTFS junction ancestor on explicit game path is rejected by _directory_chain.
            junction_lib = root / 'LinkedLib'
            game._junction(real_lib, junction_lib)
            try:
                linked_game = junction_lib / 'steamapps' / 'common' / 'X4 Foundations'
                workspace = ws.WindowsFixtureWorkspace(
                    linked_game, root / 'view', root / 'run')
                with (patch.object(ws.profile, 'documents', return_value=docs),
                      patch.object(ws.game, 'verify_exe'),
                      patch.object(ws, '_assert_no_x4_process')):
                    with self.assertRaisesRegex(ValueError, 'reparse point not permitted'):
                        workspace.prepare()
                # Whereas --find-game's .resolve(strict=True) resolves the junction to real_game.
                self.assertEqual(linked_game.resolve(strict=True), real_game.resolve(strict=True))
            finally:
                os.rmdir(junction_lib)

            # Real NTFS junction on Documents (analogous to OneDrive reparse point) is rejected.
            real_docs_root = root / 'RealDocuments'
            (real_docs_root / 'Egosoft' / 'X4').mkdir(parents=True)
            linked_docs_root = root / 'OneDriveDocuments'
            game._junction(real_docs_root, linked_docs_root)
            try:
                workspace = ws.WindowsFixtureWorkspace(
                    real_game, root / 'view2', root / 'run2')
                with (patch.object(ws.profile, 'documents',
                                   return_value=linked_docs_root / 'Egosoft' / 'X4'),
                      patch.object(ws.game, 'verify_exe'),
                      patch.object(ws, '_assert_no_x4_process')):
                    with self.assertRaisesRegex(ValueError, 'reparse point not permitted'):
                        workspace.prepare()
            finally:
                os.rmdir(linked_docs_root)

            # PowerShell drive-root inequality check rejects cross-drive WorkRoot cleanly.
            check = subprocess.run(
                ['powershell', '-NoProfile', '-NonInteractive', '-Command',
                 "[IO.Path]::GetPathRoot('C:\\X4Test') -ne [IO.Path]::GetPathRoot('D:\\SteamLibrary\\steamapps\\common\\X4 Foundations')"],
                capture_output=True, text=True, check=True, timeout=15)
            self.assertEqual(check.stdout.strip(), 'True')
            case_check = subprocess.run(
                ['powershell', '-NoProfile', '-NonInteractive', '-Command',
                 "[IO.Path]::GetPathRoot('d:\\Work') -ne [IO.Path]::GetPathRoot('D:\\SteamLibrary\\steamapps\\common\\X4 Foundations')"],
                capture_output=True, text=True, check=True, timeout=15)
            self.assertEqual(case_check.stdout.strip(), 'False')


class PreExisting45841ProfileTests(unittest.TestCase):
    """Verify default refusal, redacted CLI error, -FreshCompanyProfile rollover, and Lua guards."""

    @unittest.skipUnless(os.name == 'nt', 'Windows workspace ACL/junction test')
    def test_existing_45841_refused_without_flag_and_rolled_over_with_fresh_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_game = root / 'SteamLib' / 'common' / 'X4 Foundations'
            fake_game.mkdir(parents=True)
            (fake_game / 'X4.exe').write_bytes(b'MZ fake')
            docs = root / 'Documents' / 'Egosoft' / 'X4'
            docs.mkdir(parents=True)

            # Pre-existing 45841 profile with sentinel file AND one normal player profile.
            existing_45841 = docs / '45841'
            (existing_45841 / 'save').mkdir(parents=True)
            sentinel = existing_45841 / 'save' / 'keep_45841.xml.gz'
            sentinel.write_bytes(b'preexisting-45841-data')
            (existing_45841 / 'config.xml').write_text('<root><res_width>800</res_width></root>')

            normal = docs / '7654321'
            normal.mkdir()
            (normal / 'config.xml').write_text('<root><res_width>2560</res_width><autosave>true</autosave></root>')

            # 1) Default run (no -FreshCompanyProfile): fails before creating view/run and leaves 45841 untouched.
            view1, run1 = root / 'view1', root / 'run1'
            workspace1 = ws.WindowsFixtureWorkspace(fake_game, view1, run1)
            with (patch.object(ws.profile, 'documents', return_value=docs),
                  patch.object(ws.game, 'verify_exe'),
                  patch.object(ws, '_assert_no_x4_process')):
                with self.assertRaises(FileExistsError):
                    workspace1.prepare()
            self.assertEqual(sentinel.read_bytes(), b'preexisting-45841-data')
            self.assertFalse(view1.exists())
            self.assertFalse(run1.exists())

            # Verify CLI redacts FileExistsError text (concrete diagnostic UX blocker).
            conn = root / 'connection.json'
            conn.write_text(json.dumps({
                'server_host': 'example.invalid', 'server_port': 47050,
                'server_fingerprint': 'a' * 64, 'shared_key': 'b' * 64,
                'file_token': 'c' * 32, 'file_slot': 1,
            }))
            dll = root / 'net.dll'
            dll.write_bytes(b'MZ fake')
            stderr_buf = io.StringIO()
            with (patch.object(ws.profile, 'documents', return_value=docs),
                  patch.object(ws.game, 'verify_exe'),
                  patch.object(ws, '_assert_no_x4_process'),
                  redirect_stderr(stderr_buf)):
                rc = CLI.main([
                    '--isolated-fixture-test', '--connection-file', str(conn),
                    '--game', str(fake_game), '--view-container', str(view1),
                    '--out', str(run1), '--network-dll', str(dll),
                    '--network-dll-sha256', hashlib.sha256(dll.read_bytes()).hexdigest(),
                    '--company-motion', '--play-until-exit',
                ])
            self.assertEqual(rc, 1)
            err_report = json.loads(stderr_buf.getvalue())
            self.assertEqual(err_report['error_type'], 'FileExistsError')
            self.assertTrue(err_report['failure_site'].startswith('windows_fixture_workspace.py:'))
            self.assertNotIn('45841', stderr_buf.getvalue())
            self.assertNotIn('FreshCompanyProfile', stderr_buf.getvalue())

            # 2) With -FreshCompanyProfile: skips 45841 untouched, creates 45850 with real icacls,
            #    and excludes 45841 from normal graphics config lookup (picks 7654321).
            view2, run2 = root / 'view2', root / 'run2'
            workspace2 = ws.WindowsFixtureWorkspace(
                fake_game, view2, run2, base_game_only=True,
                fresh_company_profile=True, use_pilot_graphics=True)
            self.addCleanup(workspace2.close)
            with (patch.object(ws.profile, 'documents', return_value=docs),
                  patch.object(ws.game, 'verify_exe'),
                  patch.object(ws, '_assert_no_x4_process'),
                  patch.object(ws, '_active_steam_account_id', return_value=None)):
                workspace2.prepare()
            self.assertEqual(workspace2.profile_id, 45850)
            self.assertEqual(workspace2.profile_directory, docs / '45850')
            self.assertEqual(workspace2.log_path, docs / '45850' / 'x4authority.log')
            self.assertEqual(sentinel.read_bytes(), b'preexisting-45841-data')
            cfg_xml = (docs / '45850' / 'config.xml').read_text()
            self.assertIn('<res_width>2560</res_width>', cfg_xml)
            self.assertIn('<autosave>false</autosave>', cfg_xml)
            # Clean up real junctions inside temporary view before TemporaryDirectory exits.
            game.remove_view(workspace2.view)

            # 3) All 9 reserved slots occupied (45841, 45850, 45851, 45853..45858; 45852 omitted).
            for slot in profile.PROFILES:
                (docs / str(slot)).mkdir(exist_ok=True)
            view3, run3 = root / 'view3', root / 'run3'
            workspace3 = ws.WindowsFixtureWorkspace(
                fake_game, view3, run3, fresh_company_profile=True)
            with (patch.object(ws.profile, 'documents', return_value=docs),
                  patch.object(ws.game, 'verify_exe'),
                  patch.object(ws, '_assert_no_x4_process')):
                with self.assertRaisesRegex(FileExistsError, 'all reserved'):
                    workspace3.prepare()
            self.assertFalse(view3.exists())
            self.assertFalse(run3.exists())

    @unittest.skipIf(lupa_luajit is None, 'lupa.luajit21 required for offline Lua guard test')
    def test_lua_profile_guards_accept_45850_on_windows_and_reject_45841_mismatch(self):
        lua = lupa_luajit.LuaRuntime(unpack_returned_tuples=True)
        lua.execute((ROOT / 'src/authority/lua/replica_motion_binding.lua').read_text(encoding='utf-8'))
        norm = lua.eval('X4LAN_REPLICA_MOTION_BINDING.normalize_profile_save_path')
        self.assertEqual(norm(r'C:\Users\Pilot\Documents\Egosoft\X4\45850\save\\', '45850'),
                         'C:/Users/Pilot/Documents/Egosoft/X4/45850/save')
        self.assertIsNone(norm(r'C:\Users\Pilot\Documents\Egosoft\X4\45841\save', '45850'))
        self.assertIsNone(norm(r'C:\Users\Pilot\Documents\Egosoft\X4\45852\save', '45852'))
        # Case sensitivity: differing drive/folder casing does not normalize equal.
        self.assertNotEqual(
            norm(r'c:\Users\Pilot\Documents\Egosoft\X4\45850\save', '45850'),
            norm(r'C:\Users\Pilot\Documents\Egosoft\X4\45850\save', '45850'),
        )


class PowerShellMenuArgumentsAndPackagingTests(unittest.TestCase):
    """Verify PowerShell 5.1 argument forwarding, concrete quoting blocker, and package completeness."""

    @unittest.skipUnless(os.name == 'nt' and shutil.which('powershell'), 'Windows PowerShell 5.1 required')
    def test_powershell_forwards_menu_args_and_reproduces_trailing_backslash_blocker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg_dir = _make_fake_package_tree(root)
            game_dir = root / 'Steam Library' / 'steamapps' / 'common' / 'X4 Foundations'
            game_dir.mkdir(parents=True)
            (game_dir / 'X4.exe').write_bytes(b'MZ fake')
            conn = root / 'connection.json'
            conn.write_text('{}')
            dll = root / 'inert.dll'
            dll.write_bytes(b'MZ synthetic')
            sha = hashlib.sha256(dll.read_bytes()).hexdigest()
            gfx = root / 'User Settings' / 'config.xml'
            gfx.parent.mkdir()
            gfx.write_text('<root/>')

            # Echo client for inspecting exact argv delivered by PowerShell 5.1 to real python.exe.
            echo_client = pkg_dir / 'tools' / 'dev' / 'authority_windows_fixture_client.py'
            echo_client.write_text(
                'import json, sys\n'
                f'if sys.argv[1:] == ["--find-game"]:\n'
                f'    print(json.dumps({{"game": {str(game_dir)!r}}}))\n'
                '    raise SystemExit(0)\n'
                'print(json.dumps(sys.argv[1:]))\n',
                encoding='utf-8',
            )

            def invoke(ps1_path, *extra, include_dll=True):
                cmd = [
                    'powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                    '-File', str(ps1_path),
                    '-Python', sys.executable,
                    '-ConnectionFile', str(conn),
                ]
                if include_dll:
                    cmd += ['-NetworkDll', str(dll), '-NetworkDllSha256', sha]
                cmd += list(extra)
                return subprocess.run(cmd, cwd=ps1_path.parents[1], capture_output=True, text=True, timeout=30)

            # 1) Full menu + combat + playback + graphics + fresh profile switches (no trailing slash).
            res = invoke(
                pkg_dir / 'tools/run_authority_windows_client.ps1',
                '-Game', str(game_dir),
                '-BaseGameOnly', '-FreshCompanyProfile',
                '-CompanyMotion', '-CompanyCombat', '-CompanyCockpitPlayback',
                '-CompanyCockpitContinuousPlayback', '-CompanyMapMarker',
                '-CompanyPurchases', '-CompanyTradeView', '-CompanySales',
                '-CompanyFleetOrders', '-CompanyUndockTest', '-CombatCapture',
                '-GraphicsConfig', str(gfx),
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            argv = json.loads(res.stdout.strip())
            for expected_flag in (
                '--isolated-fixture-test', '--play-until-exit', '--base-game-only',
                '--fresh-company-profile', '--company-motion', '--company-map-marker',
                '--company-combat', '--company-cockpit-playback',
                '--company-cockpit-continuous-playback', '--company-purchases',
                '--company-fleet-orders', '--company-trade-view', '--company-sales',
                '--company-undock-test', '--combat-capture',
            ):
                self.assertIn(expected_flag, argv)
            self.assertEqual(argv[argv.index('--game') + 1], str(game_dir))
            self.assertEqual(argv[argv.index('--graphics-config') + 1], str(gfx))
            self.assertEqual(Path(argv[argv.index('--view-container') + 1]).parent, game_dir.parent)
            self.assertEqual(Path(argv[argv.index('--out') + 1]).parent, game_dir.parent)

            # 2) Omitting -Game invokes --find-game and sets WorkRoot to game parent cleanly.
            disc = invoke(
                pkg_dir / 'tools/run_authority_windows_client.ps1',
                '-BaseGameOnly', '-FreshCompanyProfile', '-CompanyMotion', '-CompanyCombat',
            )
            self.assertEqual(disc.returncode, 0, disc.stderr)
            disc_argv = json.loads(disc.stdout.strip())
            self.assertEqual(disc_argv[disc_argv.index('--game') + 1], str(game_dir))
            self.assertIn('--company-combat', disc_argv)

            # 3) CONCRETE BLOCKER REPRODUCER: trailing backslash on -Game with spaces corrupts argv!
            bad_echo = invoke(
                pkg_dir / 'tools/run_authority_windows_client.ps1',
                '-Game', str(game_dir) + '\\',
                '-BaseGameOnly', '-FreshCompanyProfile', '-CompanyMotion',
            )
            self.assertEqual(bad_echo.returncode, 0)
            corrupted_argv = json.loads(bad_echo.stdout.strip())
            self.assertNotIn('--connection-file', corrupted_argv)
            self.assertIn('--connection-file', corrupted_argv[corrupted_argv.index('--game') + 1])

            # Confirm the real checkout PS1 + real authority_windows_fixture_client.py exits with argparse code 2.
            bad_real = invoke(
                PS1,
                '-Game', str(game_dir) + '\\',
                '-BaseGameOnly', '-FreshCompanyProfile', '-CompanyMotion',
            )
            self.assertEqual(bad_real.returncode, 2)
            self.assertIn('the following arguments are required:', bad_real.stderr)

            # 4) TRAP REPRODUCER: passing -TimeoutSeconds 1800 disables --play-until-exit & blocks -GraphicsConfig.
            timed = invoke(
                pkg_dir / 'tools/run_authority_windows_client.ps1',
                '-Game', str(game_dir),
                '-CompanyMotion', '-TimeoutSeconds', '1800',
            )
            self.assertEqual(timed.returncode, 0, timed.stderr)
            timed_argv = json.loads(timed.stdout.strip())
            self.assertNotIn('--play-until-exit', timed_argv)
            self.assertIn('--observe-seconds', timed_argv)
            self.assertEqual(timed_argv[timed_argv.index('--observe-seconds') + 1], '900')

            timed_gfx = invoke(
                pkg_dir / 'tools/run_authority_windows_client.ps1',
                '-Game', str(game_dir),
                '-CompanyMotion', '-TimeoutSeconds', '1800', '-GraphicsConfig', str(gfx),
            )
            self.assertNotEqual(timed_gfx.returncode, 0)
            self.assertIn('play-until-exit', timed_gfx.stderr)

            # 5) TRAP REPRODUCER: omitting -NetworkDll on a source checkout fails on missing BUILD.json.
            no_dll = invoke(
                pkg_dir / 'tools/run_authority_windows_client.ps1',
                '-Game', str(game_dir), '-CompanyMotion', include_dll=False,
            )
            self.assertNotEqual(no_dll.returncode, 0)
            self.assertIn('BUILD.json', no_dll.stderr)

    def test_package_manifest_on_61d0d0fc_contains_all_full_menu_overlay_sources(self):
        packaged = set(pkg.select_paths('61d0d0fc'))
        read_sources = set()
        orig_source = overlay._source

        def track(path, maximum):
            resolved = Path(path).resolve()
            try:
                read_sources.add(resolved.relative_to(overlay.ROOT.resolve()).as_posix())
            except ValueError:
                pass
            return orig_source(path, maximum)

        with tempfile.TemporaryDirectory() as tmp, patch.object(overlay, '_source', side_effect=track):
            root = Path(tmp)
            view = root / 'view'
            (view / 'extensions').mkdir(parents=True)
            (view / '.x4ls-view').write_text('fake\n')
            dll = root / 'net.dll'
            dll.write_bytes(b'MZ fake')
            sha = hashlib.sha256(dll.read_bytes()).hexdigest()
            bound = _sample_offer()
            status, snap = _sample_registry()
            cm = CompanyMotionSource(
                cockpit_radar_playback=True, cockpit_continuous_playback=True, private_map_marker=True)
            cp = CompanyPurchaseSource(
                expected_epoch=status[1], server_fingerprint='f' * 64,
                state_dir=root / 'purchase-state', undock=True, trade_view=True, sales=True)
            cf = CompanyFleetSource(version=2)
            self.addCleanup(cm.close)
            self.addCleanup(cp.close)
            self.addCleanup(cf.close)
            manifest = overlay.install_fixture_overlay(
                view, new_test_view=True, bound_offer=bound,
                save_path=r'C:\private\45850\save', participant_port=20123,
                participant_lease='8' * 32, windows_dll=dll, dll_sha256=sha,
                registry_status=status, registry_nonce='7' * 32,
                registry_snapshot=snap, seat_index=2, profile_id=45850,
                company_motion=cm, company_purchase=cp, company_fleet=cf,
                combat_capture=True, company_combat=True,
            )
            self.assertEqual(sorted(read_sources - packaged), [])
            self.assertIn('ui/company_trade_view_ui.lua', manifest)
            self.assertIn('ui/company_fleet_capture.lua', manifest)
            self.assertIn('ui/company_undock_hold.lua', manifest)
            self.assertIn('ui/company_gun_source.lua', manifest)
            self.assertIn('ui/company_cockpit_health.lua', manifest)
            self.assertIn('ui/client_combat_capture.lua', manifest)


class DiagnosticLogsDistinctionTests(unittest.TestCase):
    """Verify safe log signals distinguishing launch, admission, lost motion, and damage receipt."""

    def test_receipt_stream_distinguishes_launch_load_seat_from_admission(self):
        bound = _sample_offer()
        status, _ = _sample_registry()
        nonce = '7' * 32
        fields = '|'.join((
            bound.offer.world_epoch, str(bound.offer.connection_handle),
            str(bound.offer.baseline_id), str(bound.offer.load_generation),
            bound.offer.checkpoint_id, bound.offer.sha256,
            bound.offer.attempt_id, 'save_009',
        ))
        stages = []
        stream = load_observations.BoundReceiptStream(
            bound, slot='save_009', registry_status=status, registry_nonce=nonce,
            require_full_inspection=True, seat_index=2,
            on_stage=lambda name, idx=None: stages.append((name, idx)),
        )
        # Launch + load_requested emits NO pilot_progress stage yet.
        self.assertFalse(stream.feed(f'[X4LAN] AUTH_DOWNLOAD_LOAD load_requested|{fields}\n'.encode()))
        self.assertEqual(stages, [])
        # Marker + full inspect + registry + seat + pause complete pre-admission observations.
        self.assertFalse(stream.feed(f'[X4LAN] AUTH_MARKER load INSPECTED {bound.marker}\n'.encode()))
        self.assertEqual(stages, [('world_marker_confirmed', None)])
        self.assertFalse(stream.feed(
            f'[X4LAN] AUTH_REGISTRY_FULL_INSPECT {bound.marker} 10\n'
            f'[X4LAN] AUTH_RECOVERY_REGISTRY {nonce}|startup|{status[1]}|10\n'
            f'[X4LAN] AUTH_CLIENT_SEAT {nonce}|{status[1]}|2|controlled\n'.encode()
        ))
        self.assertEqual(stages, [('world_marker_confirmed', None), ('cockpit_control_confirmed', 2)])
        self.assertTrue(stream.feed(f'[X4LAN] AUTH_DOWNLOAD_LOAD pause_observed|{fields}\n'.encode()))
        # Notice: BoundReceiptStream completes BEFORE admission; participant_admitted only comes from owner.activate().
        self.assertNotIn(('participant_admitted', None), stages)

    def test_abnormal_exit_on_windows_drops_motion_and_combat_json_telemetry(self):
        """Concrete blocker reproducer: KeyboardInterrupt/fault leaves result=None so telemetry is discarded."""
        bound = _sample_offer()
        status, snap = _sample_registry()
        nonce = '7' * 32
        fields = '|'.join((
            bound.offer.world_epoch, str(bound.offer.connection_handle),
            str(bound.offer.baseline_id), str(bound.offer.load_generation),
            bound.offer.checkpoint_id, bound.offer.sha256,
            bound.offer.attempt_id, 'save_009',
        ))
        log_bytes = (
            f'[X4LAN] AUTH_DOWNLOAD_LOAD load_requested|{fields}\n'
            f'[X4LAN] AUTH_MARKER load INSPECTED {bound.marker}\n'
            f'[X4LAN] AUTH_REGISTRY_FULL_INSPECT {bound.marker} 10\n'
            f'[X4LAN] AUTH_RECOVERY_REGISTRY {nonce}|startup|{status[1]}|10\n'
            f'[X4LAN] AUTH_CLIENT_SEAT {nonce}|{status[1]}|2|controlled\n'
            f'[X4LAN] AUTH_DOWNLOAD_LOAD pause_observed|{fields}\n'
        ).encode('ascii')

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log_path = root / 'x4authority.log'
            log_path.write_bytes(log_bytes)
            st = log_path.lstat()

            class FakeWorkspace:
                view = root / 'view'
                save_dir = root / '45850' / 'save'
                download_dir = root / 'download'
                fresh_company_profile = True
                profile_id = 45850
                log_identity = (st.st_dev, st.st_ino)
                def __init__(self, run_dir):
                    self.run_directory = run_dir
                    self.log_path = log_path
                    self.run_directory.mkdir()
                def prepare(self): pass
                def guard(self): return True
                def register_overlay(self, hashes): pass
                def read_log(self): return log_bytes
                def redact_config(self): pass
                def close(self): pass

            class FakeOwner:
                motion_port = 47091
                combat_port = 47092
                ship_motion_credential = {
                    'generation': '5' * 32, 'epoch': status[1], 'index': 2,
                    'ticket': '6' * 64, 'session_epoch': bound.offer.world_epoch,
                }
                def request_offer(self): return bound
                def list_company_ships(self):
                    return ({'ship_index': 2, 'sector_macro': 'sec', 'code': 'ABC-123', 'name': None},)
                def choose_company_ship(self, idx):
                    return {'ship_index': idx, 'sector_macro': 'sec', 'code': 'ABC-123', 'name': None}
                def request_ship_motion(self): pass
                def download(self, directory): return root / 'dl'
                def copy_to_new_slot(self, src, dst): return dst
                def poll(self): pass

            @contextmanager
            def fake_conn(**kw):
                yield FakeOwner()

            class FakeController:
                def __init__(self, *, enabled, timeout):
                    self.lease = 'f' * 32
                    self.sock = SimpleNamespace(getsockname=lambda: ('127.0.0.1', 12345))
                def close(self): pass

            class FakeProcess:
                pid = 1234
                cleanup_confirmed = False
                def __init__(self, *, enabled): pass
                def start(self, view, *, profile_id, guard): return 1234
                def is_running(self): return True
                def exit_code(self): return None
                def close(self):
                    self.cleanup_confirmed = True
                    return True

            class FakeSession:
                company_seat_at_admission = 'controlled'
                company_seat_status = 'controlled'
                def __init__(self, *a, **kw):
                    self._on_stage = kw.get('on_stage')
                def start(self):
                    if self._on_stage:
                        self._on_stage('participant_admitted')
                        self._on_stage('first_local_resume_confirmed')
                    return True
                def continue_until_exit(self): pass
                def poll(self, timeout): return False
                def verify_final_log(self, data): return True
                def close(self): pass

            class FakeMotionClient:
                failure = 'motion_initial_bind_timeout'
                @classmethod
                def observing(cls, port, credential, source, validate_peer, **kw):
                    source.observe(validate_peer)
                    return cls()
                def poll(self): pass
                def stats(self):
                    return {'samples_acknowledged': 3, 'velocity_samples_acknowledged': 2,
                            'snapshots_received': 1, 'visibility_ends': 1}
                def close(self): pass

            class FakeCombatSender:
                def __init__(self, *a, **kw): pass
                def close(self):
                    return {'armed': True, 'observed': 2, 'confirmed': 2, 'rejected': 0,
                            'unknown': 0, 'retries': 0, 'failure': None}

            def fake_install(*a, **kw):
                cm = kw.get('company_motion')
                if cm is not None:
                    if kw.get('company_combat'):
                        cm.enable_cockpit_health()
                    cm.configure(status[1], kw['seat_index'], operational_bits=snap['operational_bits'])
                return {'ui/config.lua': '0' * 64}

            closed_flags = []

            class TrackedMotionClient(FakeMotionClient):
                def close(self):
                    closed_flags.append('motion')

            class TrackedCombatSender(FakeCombatSender):
                def close(self):
                    closed_flags.append('combat')
                    return super().close()

            workspace = FakeWorkspace(root / 'run')
            stages = []
            with (patch.object(windows_fixture_session, 'client_connection', fake_conn),
                  patch.object(windows_fixture_session, 'LocalParticipantControl', FakeController),
                  patch.object(windows_fixture_session, 'WindowsX4Process', FakeProcess),
                  patch.object(windows_fixture_session, 'WindowsMotionPeer', lambda *a: (lambda p: True)),
                  patch.object(windows_fixture_session, 'ObservedClientSession', FakeSession),
                  patch.object(windows_fixture_session, 'verify_join_snapshot', return_value=snap),
                  patch.object(windows_fixture_session, 'install_fixture_overlay', side_effect=fake_install),
                  patch('authority.company_motion_reconnect.ReconnectingCompanyMotionClient', TrackedMotionClient),
                  patch('authority.company_combat_source.CompanyCombatSender', TrackedCombatSender)):
                def ctrl_c():
                    raise KeyboardInterrupt()

                with self.assertRaises(KeyboardInterrupt):
                    windows_fixture_session.run_fixture_session(
                        enabled=True, workspace=workspace, server_host='example.invalid', server_port=443,
                        server_fingerprint='1' * 64, shared_key=b'2' * 32, file_token='3' * 32, file_slot=1,
                        windows_dll=root / 'net.dll', dll_sha256='4' * 64,
                        deadline=time.monotonic() + 30, keepalive_interval=5,
                        stop_requested=ctrl_c, require_registry_snapshot=True,
                        select_ship=lambda ships, keepalive: 2, company_motion=True,
                        company_combat=True, combat_capture=True, play_until_exit=True,
                        on_stage=lambda stage, idx=None: stages.append(stage),
                    )
            # Both workers closed, confirmed_stages captured admission/resume, yet NO result dict
            # or telemetry file survived because KeyboardInterrupt left result=None.
            self.assertEqual(sorted(closed_flags), ['combat', 'motion'])
            self.assertIn('participant_admitted', stages)
            self.assertIn('first_local_resume_confirmed', stages)
            self.assertFalse((workspace.run_directory / 'result.json').exists())
            self.assertFalse((workspace.run_directory / 'combat-capture-receipt.json').exists())

            # Contrast: clean X4 exit (exit_code == 0) returns full telemetry in stdout JSON result.
            class CleanExitProcess(FakeProcess):
                def __init__(self, *, enabled):
                    super().__init__(enabled=enabled)
                    self._polls = 0
                def is_running(self):
                    self._polls += 1
                    return self._polls <= 1
                def exit_code(self):
                    return 0 if self._polls > 1 else None

            workspace_clean = FakeWorkspace(root / 'run_clean')
            with (patch.object(windows_fixture_session, 'client_connection', fake_conn),
                  patch.object(windows_fixture_session, 'LocalParticipantControl', FakeController),
                  patch.object(windows_fixture_session, 'WindowsX4Process', CleanExitProcess),
                  patch.object(windows_fixture_session, 'WindowsMotionPeer', lambda *a: (lambda p: True)),
                  patch.object(windows_fixture_session, 'ObservedClientSession', FakeSession),
                  patch.object(windows_fixture_session, 'verify_join_snapshot', return_value=snap),
                  patch.object(windows_fixture_session, 'install_fixture_overlay', side_effect=fake_install),
                  patch('authority.company_motion_reconnect.ReconnectingCompanyMotionClient', TrackedMotionClient),
                  patch('authority.company_combat_source.CompanyCombatSender', TrackedCombatSender)):
                clean_result = windows_fixture_session.run_fixture_session(
                    enabled=True, workspace=workspace_clean, server_host='example.invalid', server_port=443,
                    server_fingerprint='1' * 64, shared_key=b'2' * 32, file_token='3' * 32, file_slot=1,
                    windows_dll=root / 'net.dll', dll_sha256='4' * 64,
                    deadline=time.monotonic() + 30, keepalive_interval=5,
                    stop_requested=lambda: False, require_registry_snapshot=True,
                    select_ship=lambda ships, keepalive: 2, company_motion=True,
                    company_combat=True, play_until_exit=True,
                )
            self.assertTrue(clean_result['client_admitted'])
            self.assertEqual(clean_result['profile_id'], 45850)
            self.assertEqual(clean_result['company_motion']['samples_acknowledged'], 3)
            self.assertEqual(clean_result['company_motion_failure'], 'motion_initial_bind_timeout')
            self.assertEqual(clean_result['company_combat']['confirmed'], 2)
            self.assertIn('requested', clean_result['company_cockpit_health'])
            # Even on clean exit, Windows writes no result.json inside run_directory (stdout only).
            self.assertFalse((workspace_clean.run_directory / 'result.json').exists())

    @unittest.skipIf(lupa_luajit is None, 'lupa.luajit21 required for offline Lua damage/motion log test')
    def test_lua_damage_and_lost_motion_log_markers_contain_no_secrets(self):
        lua = lupa_luajit.LuaRuntime(unpack_returned_tuples=True)
        logs = []
        lua.globals()._py_log = lambda msg: logs.append(str(msg))
        lua.execute("""
            _handlers = {}
            function DebugError(msg) _py_log(msg) end
            function RegisterEvent(name, fn) _handlers[name] = fn; return true end
            function AddUITriggeredEvent(screen, ctrl, args) return true end
        """)
        lua.execute((ROOT / 'src/authority/lua/company_cockpit_health.lua').read_text(encoding='utf-8'))

        lease_secret = 'f' * 32
        lua.execute(f"""
            local lease = '{lease_secret}'
            local now = 10.0
            local shield_readback = 5698
            local recv = X4LAN_COMPANY_COCKPIT_HEALTH.new({{
                enabled = true, lease = lease, epoch = string.rep('a', 32), index = 1074,
                clock = function() return now end,
                controlled_actor = function() return '0x1234' end,
                available = function() return true end,
                read_health = function()
                    return {{ok = true, shield = shield_readback, shieldmax = 5750, hull = 1000, hullmax = 1000}}
                end,
                on_receipt = function() end,
            }})
            assert(recv:set_window(string.rep('b', 32), 1))
            assert(recv:apply({{
                generation = string.rep('b', 32), window = 1, epoch = string.rep('a', 32), index = 1074,
                sequence = 1, authority_revision = 7, expires_at = 11.5,
                shield = 5698, maxshield = 5750, hull = 1000, maxhull = 1000,
            }}))
            _handlers['X4AuthorityCompanyCockpitHealth.Result'](nil, lease .. '|1|prepared')
            _handlers['X4AuthorityCompanyCockpitHealth.Result'](nil, lease .. '|1|applied')

            -- Mismatched readback must log AUTH_COMPANY_COCKPIT_HEALTH_UNCONFIRMED and fence.
            shield_readback = 5750
            assert(recv:apply({{
                generation = string.rep('b', 32), window = 1, epoch = string.rep('a', 32), index = 1074,
                sequence = 2, authority_revision = 8, expires_at = 11.5,
                shield = 5698, maxshield = 5750, hull = 1000, maxhull = 1000,
            }}))
            _handlers['X4AuthorityCompanyCockpitHealth.Result'](nil, lease .. '|2|prepared')
            _handlers['X4AuthorityCompanyCockpitHealth.Result'](nil, lease .. '|2|applied')
        """)
        self.assertTrue(any('AUTH_COMPANY_COCKPIT_HEALTH_CONFIRMED' in line and 'revision=7' in line
                            and 'cockpit_shield=5698' in line for line in logs))
        self.assertTrue(any('AUTH_COMPANY_COCKPIT_HEALTH_UNCONFIRMED' in line
                            and 'reason=readback_unconfirmed' in line for line in logs))
        # Verify the local MD lease secret never leaks into DebugError log lines.
        self.assertFalse(any(lease_secret in line for line in logs))

        # 2) Verify read-only combat capture receipt parser extracts sequences cleanly without secrets.
        sample_log = (ROOT / 'tests/fixtures/windows-combat-capture-pilot.log').read_text(encoding='utf-8')
        receipt = combat_capture.new_receipt(
            'checkpoint-' + 'c' * 32, 'd' * 64, '5e2b7c1d9a4f4e0b8c6d2a1f3e5b7d90', 1074)
        collected = combat_capture.collect_hits(receipt, sample_log)
        self.assertEqual([h['sequence'] for h in collected['hits']], [2, 4, 5])
        self.assertEqual(set(collected.keys()), {
            'format', 'checkpoint_id', 'checkpoint_sha256', 'registry_epoch',
            'piloted_ship_index', 'hits',
        })


if __name__ == '__main__':
    unittest.main()
