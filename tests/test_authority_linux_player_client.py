"""Player CLI, isolated command and owned seat-log binding. No X4 launches."""
from contextlib import ExitStack, nullcontext, redirect_stderr, redirect_stdout
from dataclasses import replace
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

from authority.client_seat_overlay import COMPANY_PLAYBACK_UI
from authority.company_motion_client import CompanyMotionClient
from authority.company_motion_frames import encode_frame
from authority.company_motion_source import CompanyMotionSource
from authority.company_purchase_source import CompanyPurchaseSource
from authority.load_messages import Offer
from authority.trusted_marker_load_session import MarkerBoundOffer
import authority_client_native as native
import authority_linux_player_client as cli
from authority_client_options import read_connection_settings
import authority_linux_company_seat as company_seat
from authority_linux_company_seat import SeatWatch
from authority_linux_player_namespace import command_with_private_lock, command_with_private_session_bus

MARKER = '0' * 32
NONCE = 'e' * 32
STATUS = ('ready', 'd' * 32, 2000, 'f' * 64)
INDEX = 1970
OFFER = Offer(world_epoch='a' * 32, connection_handle=1, baseline_id=2, load_generation=3,
              attempt_id='b' * 32, checkpoint_id='checkpoint-' + 'c' * 32,
              sha256='a' * 64, size=128, name='j1.xml.gz')


def receipt_lines(offer=OFFER):
    ticket = native.ticket_for(MarkerBoundOffer(offer, MARKER))
    load = native.download.ReceiptWatch(None, ticket)
    return [
        native.download.TAG + load.expected[0],
        b'AUTH_MARKER load INSPECTED ' + MARKER.encode(),
        b'[X4LAN] AUTH_REGISTRY_FULL_INSPECT ' + MARKER.encode() + b' 2000',
        f'[X4LAN] AUTH_RECOVERY_REGISTRY {NONCE}|startup|{STATUS[1]}|2000'.encode(),
        f'[X4LAN] AUTH_CLIENT_SEAT {NONCE}|{STATUS[1]}|{INDEX}|controlled'.encode(),
        native.download.TAG + load.expected[1],
    ]


class SeatLogTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('luajit'), 'LuaJIT required')
    def test_participant_only_activates_sources_with_confirmed_resume_and_helm(self):
        root = Path(__file__).resolve().parents[1]
        subprocess.run(['luajit', 'tests/authority_participant_seat_lifecycle.lua'],
                       cwd=root, check=True, timeout=5)

    def test_installs_real_seat_overlay_in_disposable_case(self):
        bound = MarkerBoundOffer(OFFER, MARKER)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game, home = root / 'game', root / 'home'
            (game / 'extensions').mkdir(parents=True)
            home.mkdir()
            case, profile, _, _ = native.snapshot.prepare_case(root / 'run', game, home)
            native.download.install_probe(case, profile, native.ticket_for(bound))
            participant = native.NativeParticipant(Mock(), 100, Mock())
            self.addCleanup(participant.close)
            participant.server_library = root / 'x4lan_net.so'
            participant.server_library.write_bytes(b'synthetic library')
            participant.install(case, include_identity=False)
            native.marked.install_marked_load_probe(case)
            snapshot = {'format': 3, 'source_registry_checked': True,
                        'evidence_scope': 'saved checkpoint bytes only', 'run_id': MARKER,
                        'epoch': STATUS[1], 'issued_count': STATUS[2], 'mapping_sha256': STATUS[3],
                        'availability_bits': '1' * STATUS[2], 'operational_bits': '1' * STATUS[2],
                        'available_count': STATUS[2], 'unavailable_count': 0, 'operational_count': STATUS[2]}
            target = profile / 'save/save_009.xml.gz'
            keepalive = Mock()
            source = CompanyPurchaseSource(expected_epoch=STATUS[1])
            self.addCleanup(source.close)
            with patch.object(company_seat, 'verify_join_snapshot', return_value=snapshot) as read, \
                    patch.object(company_seat.secrets, 'token_hex', return_value=NONCE):
                paths, watch = company_seat.install(case, profile, bound, target, INDEX, keepalive,
                                                    company_purchase=source, combat_capture=True)
            self.assertEqual(read.call_args.args[0].path, target)
            self.assertIs(read.call_args.kwargs['pump'], keepalive)
            lab = case / 'extensions/x4_lan_lab'
            manifest = (lab / 'ui.xml').read_text()
            self.assertLess(manifest.index('ui/client_seat.lua'), manifest.index('ui/authority_download_load_probe.lua'))
            self.assertIn(lab / 'md/client_seat.xml', paths)
            self.assertIn(lab / 'md/client_combat_capture.xml', paths)
            self.assertIn(lab / 'ui/client_combat_capture.lua', paths)
            self.assertLess(manifest.index('ui/client_combat_capture.lua'),
                            manifest.index('ui/authority_two_x4_participant_probe.lua'))
            self.assertEqual(watch.registry_epoch, STATUS[1])
            config = (lab / 'ui/config.lua').read_text()
            self.assertIn(f'authority_combat_capture={{epoch="{STATUS[1]}",index={INDEX},'
                          f'checkpoint="{OFFER.checkpoint_id}",sha256="{OFFER.sha256}"}}', config)
            self.assertIn(lab / 'ui/company_trade_capture.lua', paths)
            self.assertIn(lab / 'ui/company_purchase_source.lua', paths)
            self.assertLess(manifest.index('ui/company_purchase_source.lua'),
                            manifest.index('ui/authority_two_x4_participant_probe.lua'))
            self.assertIn('authority_company_purchase={', (lab / 'ui/config.lua').read_text())
            self.assertIn('cfg.authority_registry_snapshot,1970', (lab / 'ui/authority_download_load_probe.lua').read_text())
            self.assertIn('authority_registry_snapshot={', (lab / 'ui/config.lua').read_text())
            watch.path.write_bytes(b'\n'.join(receipt_lines()) + b'\n')
            watch.verify()
            participant.redact()
            self.assertNotIn('authority_company_purchase={', (lab / 'ui/config.lua').read_text())

    def test_company_playback_modules_only_in_opted_in_private_overlay(self):
        bound = MarkerBoundOffer(OFFER, MARKER)
        snapshot = {'format': 3, 'source_registry_checked': True,
                    'evidence_scope': 'saved checkpoint bytes only', 'run_id': MARKER,
                    'epoch': STATUS[1], 'issued_count': STATUS[2], 'mapping_sha256': STATUS[3],
                    'availability_bits': '1' * STATUS[2], 'operational_bits': '1' * STATUS[2],
                    'available_count': STATUS[2], 'unavailable_count': 0, 'operational_count': STATUS[2]}
        for target, radar in ((None, False), (INDEX + 1, False), (INDEX + 1, True)):
            with self.subTest(target=target, radar=radar), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'game/extensions').mkdir(parents=True)
                (root / 'home').mkdir()
                case, profile, _, _ = native.snapshot.prepare_case(root / 'run', root / 'game', root / 'home')
                native.download.install_probe(case, profile, native.ticket_for(bound))
                native.marked.install_marked_load_probe(case)
                source = CompanyMotionSource(playback_index=target, cockpit_radar_playback=radar)
                self.addCleanup(source.close)
                with patch.object(company_seat, 'verify_join_snapshot', return_value=snapshot):
                    paths, _ = company_seat.install(case, profile, bound, profile / 'save/save_009.xml.gz',
                                                    INDEX, Mock(), company_motion=source)
                lab = case / 'extensions/x4_lan_lab'
                config = (lab / 'ui/config.lua').read_text()
                manifest = (lab / 'ui.xml').read_text()
                self.assertEqual('playback_index=' in config, target is not None)
                self.assertIn('ui/company_observer_stream.lua', manifest)
                self.assertEqual('cockpit_radar_playback=true' in config, radar)
                self.assertEqual(lab / 'md/company_cockpit_observer.xml' in paths, radar)
                for name in ('company_cockpit_observer.lua', 'company_cockpit_playback.lua'):
                    asset = lab / 'ui' / name
                    self.assertEqual(asset in paths, radar)
                    self.assertEqual(asset.exists(), radar)
                    if radar:
                        self.assertLess(manifest.index('ui/' + name), manifest.index('ui/company_motion_source.lua'))
                for name in COMPANY_PLAYBACK_UI:
                    asset = lab / 'ui' / name
                    self.assertEqual(asset.exists(), target is not None)
                    self.assertEqual(asset in paths, target is not None)
                    if target is not None:
                        self.assertLess(manifest.index('ui/' + name), manifest.index('ui/company_motion_source.lua'))
                if target is not None:
                    self.assertIn(f'playback_index={target}', config)
                    self.assertIn('X4LAN_MOTION_BUFFER=M', (lab / 'ui/motion_buffer.lua').read_text())

    def test_missing_radar_template_fails_before_writing_the_seat_overlay(self):
        bound = MarkerBoundOffer(OFFER, MARKER)
        snapshot = {'epoch': STATUS[1], 'issued_count': STATUS[2], 'mapping_sha256': STATUS[3],
                    'operational_bits': '1' * STATUS[2]}
        source = CompanyMotionSource(cockpit_radar_playback=True, private_radar_placement=True)
        self.addCleanup(source.close)
        with tempfile.TemporaryDirectory() as temp:
            case = Path(temp)
            with (patch.object(company_seat, 'verify_join_snapshot', return_value=snapshot),
                  patch.object(company_seat, 'validate_full_snapshot', return_value=snapshot),
                  patch('authority.company_radar_contact_scene._ACTION', case / 'missing.xml'),
                  self.assertRaises(FileNotFoundError) as failure):
                company_seat.install(case, case, bound, case / 'staged.xml.gz', INDEX, Mock(), company_motion=source)
            self.assertEqual(Path(failure.exception.filename), case / 'missing.xml')
            self.assertEqual(list(case.iterdir()), [])

    def test_company_overlay_stages_opt_in_health_and_placement_and_redacts_motion(self):
        bound = MarkerBoundOffer(OFFER, MARKER)
        snapshot = {'format': 3, 'source_registry_checked': True,
                    'evidence_scope': 'saved checkpoint bytes only', 'run_id': MARKER,
                    'epoch': STATUS[1], 'issued_count': STATUS[2], 'mapping_sha256': STATUS[3],
                    'availability_bits': '1' * STATUS[2], 'operational_bits': '1' * STATUS[2],
                    'available_count': STATUS[2], 'unavailable_count': 0, 'operational_count': STATUS[2]}
        modes = ((False, False, False, False, False), (False, True, False, False, False),
                 (True, False, False, False, False), (True, True, False, False, False),
                 (True, False, True, False, False), (True, False, False, True, False),
                 (False, False, False, True, True))
        for combat, capture, radar_contact, placement, velocity in modes:
            with self.subTest(combat=combat, capture=capture, radar_contact=radar_contact,
                              placement=placement, velocity=velocity), \
                    tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'game/extensions').mkdir(parents=True)
                (root / 'home').mkdir()
                case, profile, _, _ = native.snapshot.prepare_case(root / 'run', root / 'game', root / 'home')
                native.download.install_probe(case, profile, native.ticket_for(bound))
                participant = native.NativeParticipant(Mock(), 100, Mock())
                self.addCleanup(participant.close)
                participant.server_library = root / 'x4lan_net.so'
                participant.server_library.write_bytes(b'synthetic library')
                participant.install(case, include_identity=False)
                native.marked.install_marked_load_probe(case)
                source = CompanyMotionSource(cockpit_radar_playback=radar_contact or placement,
                                             cockpit_continuous_playback=placement,
                                             cockpit_native_velocity=velocity,
                                             private_radar_contact=radar_contact, private_radar_placement=placement)
                self.addCleanup(source.close)
                with patch.object(company_seat, 'verify_join_snapshot', return_value=snapshot):
                    paths, _ = company_seat.install(case, profile, bound, profile / 'save/save_009.xml.gz',
                                                    INDEX, Mock(), company_motion=source, company_combat=combat,
                                                    combat_capture=capture)
                lab = case / 'extensions/x4_lan_lab'
                config = (lab / 'ui/config.lua').read_text()
                motion = config.split('authority_company_motion={', 1)[1].split('}', 1)[0]
                cue = lab / 'md/company_cockpit_health.xml'
                self.assertEqual('cockpit_health=true' in motion, combat)
                self.assertEqual('private_radar_contact=true' in motion, radar_contact or placement)
                self.assertEqual('private_radar_placement=true' in motion, placement)
                self.assertEqual('cockpit_native_velocity=true' in motion, velocity)
                for asset in ('ui/company_cockpit_velocity.lua', 'md/company_cockpit_velocity.xml'):
                    self.assertEqual(lab / asset in paths, velocity)
                    self.assertEqual((lab / asset).exists(), velocity)
                action, module = lab / 'md/company_radar_contact_action.xml', lab / 'ui/company_radar_placement.lua'
                for asset in (action, module):
                    self.assertEqual(asset in paths, placement)
                    self.assertEqual(asset.exists(), placement)
                manifest = (lab / 'ui.xml').read_text()
                self.assertEqual('ui/company_radar_placement.lua' in manifest, placement)
                if placement:
                    self.assertEqual(action.read_bytes(), source.radar_placement_scene())
                    scene = ET.parse(action)
                    self.assertIsNotNone(scene.find("./cues/library[@name='CheckContact']"))
                    self.assertLess(manifest.index('ui/company_radar_placement.lua'),
                                    manifest.index('ui/company_motion_source.lua'))
                self.assertEqual(cue in paths, combat)
                self.assertEqual(cue.exists(), combat)
                self.assertEqual((lab / 'md/client_combat_capture.xml').exists(), capture)
                if combat:
                    nonce = re.search(r'\bnonce="([0-9a-f]{32})"', motion).group(1)
                    self.assertIn(f"@$args.$lease == '{nonce}'", cue.read_text())
                    self.assertEqual(manifest.count('ui/combat_observer.lua'), 1)
                    self.assertLess(manifest.index('ui/combat_observer.lua'), manifest.index('ui/company_cockpit_health.lua'))
                    self.assertLess(manifest.index('ui/company_cockpit_health.lua'),
                                    manifest.index('ui/authority_two_x4_participant_probe.lua'))
                participant.redact()
                redacted = (lab / 'ui/config.lua').read_text()
                self.assertIn('authority_participant_lease="redacted"', redacted)
                self.assertNotIn('authority_company_motion={', redacted)
                self.assertNotIn(participant.lease, redacted)
                for name in ('lease', 'nonce', 'generation'):
                    token = re.search(rf'\b{name}="([0-9a-f]{{32}})"', motion).group(1)
                    self.assertNotIn(token, redacted)

    def test_playback_target_must_be_operational_and_distinct_in_verified_register(self):
        for target, bits in ((INDEX, '1' * STATUS[2]), (INDEX + 1, '1' * INDEX),
                             (INDEX + 1, '1' * INDEX + '0')):
            with self.subTest(target=target, count=len(bits)):
                source = CompanyMotionSource(playback_index=target)
                self.addCleanup(source.close)
                with self.assertRaises(ValueError):
                    source.configure(STATUS[1], INDEX, operational_bits=bits)
                self.assertIsNone(source.registry)

    def test_no_admission_receipt_until_exact_same_offer_seat_and_pause(self):
        lines = receipt_lines()
        with tempfile.TemporaryDirectory() as out:
            path = Path(out) / 'engine-output.log'
            log = SeatWatch(path, MarkerBoundOffer(OFFER, MARKER), STATUS, NONCE, INDEX)
            self.assertFalse(log.poll())
            for line in lines[:-1]:
                with path.open('ab') as output:
                    output.write(line + b'\n')
                self.assertFalse(log.poll())
            with path.open('ab') as output:
                output.write(lines[-1])
            self.assertFalse(log.poll())
            with path.open('ab') as output:
                output.write(b'\n')
            self.assertTrue(log.poll())
            self.assertEqual(log.stage, 2)
            with path.open('ab') as output:
                output.write(lines[-2] + b'\n')
            with self.assertRaises(ValueError):
                log.verify()

    def test_refusal_and_cross_attempt_fail_before_a_claim(self):
        for replacement in (receipt_lines(replace(OFFER, attempt_id='2' * 32)),
                [*receipt_lines()[:4], receipt_lines()[4].replace(b'1970', b'1971')],
                [*receipt_lines()[:4], receipt_lines()[4].replace(b'AUTH_CLIENT_SEAT ', b'AUTH_CLIENT_SEAT_REFUSED ')
                 .replace(b'controlled', b'PILOT_PRESENT')]):
            with self.subTest(replacement=replacement), tempfile.TemporaryDirectory() as out:
                path = Path(out) / 'engine-output.log'
                path.write_bytes(b'\n'.join(replacement) + b'\n')
                gate = SeatWatch(path, MarkerBoundOffer(OFFER, MARKER), STATUS, NONCE, INDEX)
                owner, participant = Mock(), Mock()
                with self.assertRaises(ValueError):
                    native.observe_and_activate(owner, participant, gate, native.ticket_for(
                        MarkerBoundOffer(OFFER, MARKER)), MARKER, Mock(), Mock(), {})
                owner.activate.assert_not_called()
                participant.enroll.assert_not_called()

    def test_replaced_engine_log_with_same_contents_is_rejected(self):
        with tempfile.TemporaryDirectory() as out:
            path = Path(out) / 'engine-output.log'
            bound = MarkerBoundOffer(OFFER, MARKER)
            path.write_bytes(b'\n'.join(receipt_lines()) + b'\n')
            gate = SeatWatch(path, bound, STATUS, NONCE, INDEX)
            gate.verify()
            other = path.with_suffix('.new')
            other.write_bytes(path.read_bytes())
            other.replace(path)
            with self.assertRaisesRegex(ValueError, 'log changed'):
                gate.verify()


class PlayerClientTests(unittest.TestCase):
    def test_versioned_private_invitation_reaches_linux_player(self):
        with tempfile.TemporaryDirectory() as folder:
            connection = Path(folder) / 'invite.json'
            connection.write_text(json.dumps(dict(version=2, server_host='127.0.0.1',
                server_port=47050, server_fingerprint='a' * 64, shared_key='b' * 64)))
            connection.chmod(0o600)
            argv = ['--connection-file', str(connection), '--display', ':1', '--out', '.local/run',
                    '--game', '/licensed/X4 Foundations', '--company-ship-index', str(INDEX)]
            with (patch.object(native, 'run', return_value={'success': True}) as run,
                  redirect_stdout(io.StringIO()) as output):
                self.assertEqual(cli.main(argv), 0)
            settings = run.call_args.kwargs['player_settings']
            self.assertEqual(settings['shared_key'], b'\xbb' * 32)
            self.assertIsNone(settings['file_token'])
            self.assertIsNone(settings['file_slot'])
            self.assertNotIn('b' * 64, output.getvalue())

    def test_independent_ship_receipts_reach_native_menu_configuration_only_with_observation(self):
        base = ['--display', ':1', '--out', '.local/run', '--game', '/licensed/X4 Foundations']
        flag = '--trial-independent-ship-receipts'
        observation = ['--company-motion', '--company-cockpit-playback']
        with (patch.object(native, 'run', return_value={'success': True}) as run,
              redirect_stdout(io.StringIO()), patch('sys.stderr', new_callable=io.StringIO)):
            for mode in (['--menu-state', '.local/menu'], ['--connection-file', 'invite.json', *observation]):
                with self.subTest(mode=mode), self.assertRaises(SystemExit) as rejection:
                    cli.main([*base, *mode, flag])
                self.assertEqual(rejection.exception.code, 2)
            run.assert_not_called()
            self.assertEqual(cli.main([*base, '--menu-state', '.local/menu', *observation, flag]), 0)
            self.assertTrue(run.call_args.args[0].trial_independent_ship_receipts)

    def test_route_reset_is_private_to_an_observing_menu_join(self):
        base = ['--display', ':1', '--out', '.local/run', '--game', '/licensed/X4 Foundations']
        menu = ['--menu-state', '.local/menu', '--company-motion']
        observer = [*menu, '--company-cockpit-playback']
        invite = ['--connection-file', 'invite.json', '--company-motion', '--company-cockpit-playback']
        with (patch.object(native, 'run', return_value={'success': True}) as run,
              redirect_stdout(io.StringIO()), patch('sys.stderr', new_callable=io.StringIO)):
            for mode, value in ((menu, True), (invite, True), (observer, 1)):
                with self.subTest(mode=mode, value=value), self.assertRaises(SystemExit):
                    cli.main([*base, *mode], route_reset_trial=value)
            with self.assertRaises(SystemExit):
                cli.main([*base, *observer, '--trial-route-reset'])
            run.assert_not_called()
            self.assertEqual(cli.main([*base, *observer], route_reset_trial=True), 0)
            self.assertIs(run.call_args.args[0].route_reset_trial, True)
            self.assertEqual(cli.main([*base, *observer]), 0)
            self.assertIs(run.call_args.args[0].route_reset_trial, False)

    def test_pvp_trials_are_explicit_menu_options(self):
        base = ['--display', ':1', '--out', '.local/run', '--game', '/licensed/X4 Foundations',
                '--company-motion', '--company-cockpit-playback']
        with (patch.object(native, 'run', return_value={'success': True}) as run,
              redirect_stdout(io.StringIO()), patch('sys.stderr', new_callable=io.StringIO)):
            for mode in (['--menu-state', '.local/menu'],
                         ['--connection-file', 'invite.json', '--company-combat'],
                         ['--menu-state', '.local/menu', '--company-combat', '--trial-pve-target-index', '943']):
                for flag in ('--trial-shield-preview', '--trial-pvp-target-component'):
                    with self.subTest(mode=mode, flag=flag), self.assertRaises(SystemExit) as rejection:
                        cli.main([*base, *mode, flag])
                    self.assertEqual(rejection.exception.code, 2)
            run.assert_not_called()
            for selected in ([], ['--trial-shield-preview'], ['--trial-pvp-target-component'],
                             ['--trial-shield-preview', '--trial-pvp-target-component']):
                self.assertEqual(cli.main([*base, '--menu-state', '.local/menu', '--company-combat', *selected]), 0)
                args = run.call_args.args[0]
                self.assertIs(args.trial_shield_preview, '--trial-shield-preview' in selected)
                self.assertIs(args.trial_pvp_target_component, '--trial-pvp-target-component' in selected)

    def test_travel_trial_only_expands_for_a_base_game_menu_observer(self):
        base = ['--display', ':1', '--out', '.local/run', '--game', '/licensed/X4 Foundations',
                '--trial-menu-travel', '--base-game-only', '--company-motion', '--company-cockpit-playback']
        menu = [*base, '--menu-state', '.local/menu']
        with (patch.object(native, 'run', return_value={'success': True}) as run,
              redirect_stdout(io.StringIO()), patch('sys.stderr', new_callable=io.StringIO)):
            for missing in ('--base-game-only', '--company-motion', '--company-cockpit-playback'):
                with self.subTest(missing=missing), self.assertRaises(SystemExit):
                    cli.main([arg for arg in menu if arg != missing])
            with self.assertRaises(SystemExit):
                cli.main([*base, '--connection-file', 'invite.json'])
            with self.assertRaises(SystemExit):
                cli.main(menu, route_reset_trial=True)
            with self.assertRaises(SystemExit):
                cli.main([arg for arg in menu if arg != '--trial-menu-travel'] + ['--trial-coalesced-return'])
            with self.assertRaises(SystemExit):
                cli.main([arg for arg in menu if arg != '--trial-menu-travel'] + ['--trial-arrival-compensation'])
            run.assert_not_called()
            self.assertEqual(cli.main(menu), 0)
            args = run.call_args.args[0]
            self.assertFalse(args.trial_coalesced_return)
            self.assertFalse(args.trial_arrival_compensation)
            self.assertEqual(cli.main([*menu, '--trial-arrival-compensation']), 0)
            self.assertTrue(run.call_args.args[0].trial_arrival_compensation)
            self.assertEqual(cli.main([*menu, '--trial-coalesced-return']), 0)
            self.assertTrue(run.call_args.args[0].trial_coalesced_return)
            for option in ('trial_motion_wake', 'trial_native_motion_wake', 'route_reset_trial'):
                self.assertIs(getattr(args, option), True, option)
            for option in ('cockpit_continuous_playback', 'cockpit_native_velocity', 'flight_trail_trial',
                           'private_radar_placement', 'private_cockpit_crossing', 'trial_menu_cockpit_native_velocity_5000'):
                self.assertIs(run.call_args.kwargs[option], True, option)

    def test_individual_crossing_options_are_programmatic_only(self):
        base = ['--display', ':1', '--out', '.local/run', '--game', '/licensed/X4 Foundations',
                '--company-motion', '--company-cockpit-playback', '--company-cockpit-continuous-playback',
                '--company-cockpit-native-velocity', '--company-flight-trail']
        menu = [*base, '--menu-state', '.local/menu']
        with (patch.object(native, 'run', return_value={'success': True}) as run,
              redirect_stdout(io.StringIO()), patch('sys.stderr', new_callable=io.StringIO)):
            with self.assertRaises(SystemExit):
                cli.main([*menu, '--private-cockpit-crossing'])
            with self.assertRaises(SystemExit):
                cli.main([*base, '--connection-file', 'invite.json'], private_cockpit_crossing=True)
            run.assert_not_called()
            self.assertEqual(cli.main(menu), 0)
            self.assertNotIn('private_cockpit_crossing', run.call_args.kwargs)
            self.assertEqual(cli.main(menu, private_cockpit_crossing=True), 0)
            self.assertIs(run.call_args.kwargs['private_cockpit_crossing'], True)
            self.assertNotIn('trial_menu_cockpit_native_velocity_5000', run.call_args.kwargs)
            for mode in ({'trial_native_velocity_5000': True},
                         {'private_cockpit_crossing': True, 'trial_native_velocity_5000': 1}):
                with self.subTest(mode=mode), self.assertRaises(SystemExit):
                    cli.main(menu, **mode)
            for flag in ('--company-motion', '--company-cockpit-playback', '--company-cockpit-continuous-playback',
                         '--company-cockpit-native-velocity', '--company-flight-trail'):
                with self.subTest(missing=flag), self.assertRaises(SystemExit):
                    cli.main([arg for arg in menu if arg != flag],
                             private_cockpit_crossing=True, trial_native_velocity_5000=True)
            self.assertEqual(cli.main(menu, private_cockpit_crossing=True, trial_native_velocity_5000=True), 0)
            self.assertIs(run.call_args.kwargs['private_cockpit_crossing'], True)
            self.assertIs(run.call_args.kwargs['trial_menu_cockpit_native_velocity_5000'], True)
        with self.assertRaisesRegex(ValueError, 'requires automatic Linux menu'):
            native.run(SimpleNamespace(), private_cockpit_crossing=True)

    def test_local_namespace_keeps_only_client_lock_and_explicit_x_socket(self):
        lock = '/tmp/EGOSOFT_X4.lock'
        command = ['bwrap', '--ro-bind', '/', '/', '--bind', '/tmp/private-case', '/tmp/private-case',
                   '--bind', '/tmp/private-case/x4.lock', lock, '--die-with-parent', '--', 'X4']
        with patch.object(Path, 'is_socket', return_value=True):
            local = command_with_private_lock(command, display=':12.0', authorization=Path('/tmp/test-auth'))
        self.assertEqual(local[:7], ['bwrap', '--ro-bind', '/', '/', '--tmpfs', '/tmp', '--ro-bind'])
        self.assertEqual(local[7:12], ['/tmp/.X11-unix/X12', '/tmp/.X11-unix/X12',
                                      '--ro-bind', '/tmp/test-auth', '/tmp/test-auth'])
        position = local.index(lock)
        self.assertEqual(local[position - 2:position + 1], ['--bind', '/tmp/private-case/x4.lock', lock])
        self.assertEqual(command[4:7], ['--bind', '/tmp/private-case', '/tmp/private-case'])
        with patch.object(Path, 'is_socket', return_value=False), self.assertRaisesRegex(ValueError, 'socket'):
            command_with_private_lock(command, display=':12', authorization=Path('/tmp/test-auth'))

    def test_interactive_player_restores_sound_without_sharing_runtime_directory(self):
        from authority_linux_player_namespace import interactive_player_command
        command = ['bwrap', '--clearenv', '--setenv', 'SDL_AUDIODRIVER', 'dummy',
                   '--setenv', 'ALSOFT_DRIVERS', 'null', '--', 'X4']
        with patch.object(Path, 'is_socket', return_value=True):
            player = interactive_player_command(command)
        self.assertEqual(player[-2:], ['--', 'X4'])
        self.assertEqual(player[8:12], ['--unsetenv', 'SDL_AUDIODRIVER', '--unsetenv', 'ALSOFT_DRIVERS'])
        self.assertEqual(player[player.index('SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS') + 1], '0')
        self.assertTrue(player[player.index('PULSE_SERVER') + 1].endswith('/pulse/native'))
        self.assertNotIn('XDG_RUNTIME_DIR', player)
        with patch.object(Path, 'is_socket', return_value=False):
            self.assertNotIn('PULSE_SERVER', interactive_player_command(command))
        self.assertNotIn('--unsetenv', command)

    def test_menu_session_bus_wraps_game_inside_cleared_namespace(self):
        command = ['bwrap', '--clearenv', '--', 'X4', '-skipintro']
        with patch('authority_linux_player_namespace.shutil.which', side_effect=lambda path: path):
            wrapped = command_with_private_session_bus(command)
            self.assertEqual(wrapped, ['bwrap', '--clearenv', '--', '/usr/bin/dbus-run-session',
                                      '--dbus-daemon=/usr/bin/dbus-daemon', '--', 'X4', '-skipintro'])
            with self.assertRaisesRegex(ValueError, 'unexpected Linux game namespace'):
                command_with_private_session_bus(['bwrap', '--', 'X4'])
        self.assertEqual(command, ['bwrap', '--clearenv', '--', 'X4', '-skipintro'])
        with patch('authority_linux_player_namespace.shutil.which', return_value=None):
            self.assertEqual(command_with_private_session_bus(command), command)

    @unittest.skipUnless(all(shutil.which(f'/usr/bin/{name}') for name in
                             ('dbus-run-session', 'dbus-daemon', 'dbus-send')),
                         'private D-Bus tools required')
    def test_private_session_bus_stops_with_successful_or_failed_owned_child(self):
        child = """
import os
from pathlib import Path
import subprocess
import sys
import time

ready, release, code = sys.argv[1:]
assert os.environ['DBUS_SESSION_BUS_ADDRESS'] != 'unix:path=/missing-test-session'
subprocess.run(['/usr/bin/dbus-send', '--session', '--print-reply',
    '--dest=org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus.ListNames'],
    check=True, stdout=subprocess.DEVNULL, timeout=2)
Path(ready).touch()
until = time.monotonic() + 5
while not Path(release).is_file() and time.monotonic() < until:
    time.sleep(.01)
sys.exit(int(code) if Path(release).is_file() else 91)
"""
        for status in (0, 23):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                ready, release = root/'ready', root/'release'
                wrapped = command_with_private_session_bus(
                    ['bwrap', '--clearenv', '--', sys.executable, '-c', child, str(ready), str(release), str(status)])
                # Exercise the actual bus wrapper in a cleared environment, inside the real
                # launch gate and process group. Neither a game nor a display is needed.
                command = ['/usr/bin/env', '-i', 'DBUS_SESSION_BUS_ADDRESS=unix:path=/missing-test-session',
                           *wrapped[wrapped.index('--')+1:]]
                processes, result, errors = [], {}, []
                process, started = native.load.spawn_owned_gated(command, root/'process.log', processes)
                try:
                    until = time.monotonic() + 3
                    while not ready.is_file() and process.poll() is None and time.monotonic() < until:
                        time.sleep(.01)
                    self.assertTrue(ready.is_file(), (root/'process.log').read_text())
                    self.assertIsNone(process.poll())
                    self.assertEqual(native.live.start_ticks(process.pid), started)
                    members = native.snapshot.owned_group_members(process.pid, started)
                    self.assertTrue(any(Path(f'/proc/{pid}/comm').read_text().strip() == 'dbus-daemon'
                                        for pid in members))
                    release.touch()
                    self.assertEqual(process.wait(timeout=3), status)
                finally:
                    self.assertTrue(native.download.stop_owned_resources([], processes, result, errors), errors)
                    self.assertEqual(result['owned_processes_remaining'], [])
                    self.assertEqual(errors, [])

    def test_player_preflight_does_not_query_running_foreign_x4(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            game, authorization = root / 'game', root / 'auth'
            (game / 'extensions').mkdir(parents=True)
            authorization.touch()
            args = SimpleNamespace(internal_native_client=True, out=root/'run', game=game,
                                   display=':1', timeout=None, seed=42, archived_identity_fixture=None,
                                   archived_identity_fixture_sha256=None, expected_content_sha256=None)
            user = SimpleNamespace(pw_dir=scratch, pw_uid=1000)
            with (patch.object(native.os, 'geteuid', return_value=1000),
                  patch.dict(native.os.environ, {'XAUTHORITY': str(authorization)}),
                  patch.object(native.snapshot, 'output_path', return_value=args.out),
                  patch.object(native.pwd, 'getpwuid', return_value=user),
                  patch.object(native.shutil, 'which', return_value='/usr/bin/tool'),
                  patch.object(native.live, 'sha', return_value=native.live.EXE_SHA) as executable_hash,
                  patch.object(native.live, 'steam_identity', return_value='steam') as steam_identity,
                  patch.object(native.live, 'x4_executables', return_value=[(123, '/other/X4')]) as running):
                self.assertEqual(native.validate_environment(args, player_mode=True)[:3],
                                 (args.out, game, authorization))
                running.assert_not_called()
                with self.assertRaisesRegex(ValueError, 'another_x4_running'):
                    native.validate_environment(args)

                executable_hash.return_value = 'f7e9f8f2035506d64fcefa535a72424a32cfeeb9078f529d7affe118c36e97df'
                self.assertEqual(native.validate_environment(args, player_mode=True)[:3],
                                 (args.out, game, authorization))
                with self.assertRaisesRegex(ValueError, 'pinned_game_or_namespace_unavailable'):
                    native.validate_environment(args)

                executable_hash.return_value = '0' * 64
                with self.assertRaisesRegex(ValueError, 'pinned_game_or_namespace_unavailable'):
                    native.validate_environment(args, player_mode=True)
                from authority_recovered_loopback_server import GOG_EXE_SHA256
                executable_hash.return_value = GOG_EXE_SHA256
                steam_identity.reset_mock()
                (game / 'extensions').rmdir()
                with (
                    patch.object(native.shutil, 'which', side_effect=lambda name: '/usr/bin/bwrap'
                                 if name == 'bwrap' else None),
                    patch('authority_provider_net_module.read_prebuilt', return_value=(b'prebuilt', {})),
                ):
                    result = native.validate_environment(args, player_mode=True, menu_mode=True)
                    self.assertEqual(result[3], b'prebuilt')
                    self.assertIsNone(result[-1])
                    steam_identity.assert_not_called()
                    with self.assertRaisesRegex(ValueError, 'pinned_game_or_namespace_unavailable'):
                        native.validate_environment(args, player_mode=True)
                    (game / 'extensions').symlink_to(game / 'missing')
                    with self.assertRaisesRegex(ValueError, 'extensions directory missing or invalid'):
                        native.validate_environment(args, player_mode=True, menu_mode=True)

                self.assertEqual(native.live.EXE_SHA,
                                 '113f73d74570084f6ce18a659b365009eccf579fb66dbabb5dad2b1718045f20')

    def test_cli_uses_private_pinned_settings_and_selected_index(self):
        with tempfile.TemporaryDirectory() as temp:
            connection = Path(temp) / 'connection.json'
            connection.write_text(json.dumps(dict(server_host='example.invalid', server_port=4433,
                server_fingerprint='a' * 64, shared_key='b' * 64, file_token='c' * 32, file_slot=1)))
            connection.chmod(0o600)
            args = ['--connection-file', str(connection), '--display', ':1', '--out', '.local/run',
                    '--game', '/licensed/X4 Foundations', '--company-ship-index', str(INDEX)]
            with patch.object(native, 'run', return_value={'success': True}) as run, \
                    redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(args), 0)
            self.assertIsNone(run.call_args.args[0].timeout)
            options = run.call_args.kwargs
            self.assertEqual(options['player_settings']['shared_key'], bytes.fromhex('b' * 64))
            self.assertEqual(options['player_settings']['server_fingerprint'], 'a' * 64)
            self.assertEqual(options['select_ship']([], None), INDEX)
            self.assertNotIn('b' * 64, stdout.getvalue())
            features = ('company_motion', 'company_combat', 'combat_capture', 'company_purchases',
                        'company_fleet_orders', 'company_trade_view', 'company_sales', 'company_undock_test')
            self.assertTrue(set(features).isdisjoint(options))
            self.assertNotIn('cockpit_continuous_playback', options)
            self.assertNotIn('private_map_marker', options)
            self.assertNotIn('private_radar_placement', options)
            self.assertNotIn('trial_motion_wake', options)
            with patch.object(native, 'run', return_value={'success': True}) as wake_run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', '--trial-motion-wake']), 0)
            self.assertIs(wake_run.call_args.kwargs['trial_motion_wake'], True)
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                cli.main([*args, '--trial-motion-wake'])
            marker = '--company-map-marker'
            with patch.object(native, 'run', return_value={'success': True}) as marker_run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', marker]), 0)
            self.assertIs(marker_run.call_args.kwargs['private_map_marker'], True)
            self.assertNotIn('cockpit_radar_playback', marker_run.call_args.kwargs)
            for extra in ([marker], ['--company-motion', marker, '--observe-registered-npc', '42', 'NPC-042']):
                with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()) as error:
                    cli.main([*args, *extra])
                self.assertIn('--company-map-marker requires --company-motion', error.getvalue())
            burst = '--company-pvp-shield-burst'
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', '--company-combat',
                                           '--company-cockpit-playback', burst]), 0)
                self.assertIs(run.call_args.kwargs['company_pvp_shield_burst'], True)
            for missing in ('--company-combat', '--company-cockpit-playback'):
                with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()) as error:
                    cli.main([*args, '--company-motion', missing, burst])
                self.assertIn('--company-pvp-shield-burst requires', error.getvalue())
            recovery = '--company-cockpit-continuous-playback'
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', '--company-cockpit-playback', recovery]), 0)
            self.assertIs(run.call_args.kwargs['cockpit_continuous_playback'], True)
            self.assertNotIn('flight_trail_trial', run.call_args.kwargs)
            trail = '--company-flight-trail'
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', '--company-cockpit-playback', recovery, trail]), 0)
                self.assertIs(run.call_args.kwargs['flight_trail_trial'], True)
                self.assertNotIn('cockpit_native_velocity', run.call_args.kwargs)
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()) as error:
                cli.main([*args, '--company-motion', '--company-cockpit-playback', trail])
            self.assertIn('--company-flight-trail requires --company-cockpit-continuous-playback', error.getvalue())
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                cli.main([*args, '--company-motion', '--company-cockpit-playback-index', str(INDEX + 1), recovery, trail])
            velocity = '--company-cockpit-native-velocity'
            automatic = ['--company-motion', '--company-cockpit-playback']
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, *automatic]), 0)
                self.assertNotIn('cockpit_native_velocity', run.call_args.kwargs)
                self.assertEqual(cli.main([*args, *automatic, recovery, velocity]), 0)
                self.assertIs(run.call_args.kwargs['cockpit_native_velocity'], True)
                self.assertNotIn('flight_trail_trial', run.call_args.kwargs)
                self.assertNotIn('private_radar_placement', run.call_args.kwargs)
                for extra in ([], ['--company-cockpit-playback'], ['--company-motion'],
                              ['--company-motion', '--company-cockpit-playback-index', str(INDEX + 1)],
                              ['--company-motion', '--observe-registered-npc', '42', 'NPC-042']):
                    with self.subTest(extra=extra), self.assertRaises(SystemExit), redirect_stderr(io.StringIO()) as error:
                        cli.main([*args, *extra, velocity])
                    self.assertIn('--company-cockpit-native-velocity requires', error.getvalue())
                self.assertEqual(run.call_count, 2)
            placement = '--company-radar-placement'
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', '--company-cockpit-playback']), 0)
                self.assertNotIn('private_radar_placement', run.call_args.kwargs)
                self.assertEqual(cli.main([*args, '--company-motion', '--company-cockpit-playback', placement]), 0)
                self.assertIs(run.call_args.kwargs['private_radar_placement'], True)
                for extra in ([], ['--company-motion'],
                              ['--company-motion', '--company-cockpit-playback-index', str(INDEX + 1)]):
                    with self.subTest(extra=extra), self.assertRaises(SystemExit), redirect_stderr(io.StringIO()) as error:
                        cli.main([*args, *extra, placement])
                    self.assertIn('--company-radar-placement requires', error.getvalue())
                self.assertEqual(run.call_count, 2)
            flags = ['--' + name.replace('_', '-') for name in features]
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, *flags, '--company-cockpit-playback-index', str(INDEX + 1)]), 0)
            forwarded = run.call_args.kwargs
            self.assertEqual({name: forwarded[name] for name in features}, dict.fromkeys(features, True))
            self.assertIs(forwarded['cockpit_radar_playback'], True)
            self.assertEqual(forwarded['company_hull_playback_index'], INDEX + 1)
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--combat-capture']), 0)
            self.assertIs(run.call_args.kwargs['combat_capture'], True)
            self.assertNotIn('company_purchases', options)
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-purchases']), 0)
            self.assertTrue(run.call_args.kwargs['company_purchases'])
            self.assertNotIn('company_fleet_orders', run.call_args.kwargs)
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-purchases', '--company-fleet-orders']), 0)
            self.assertIs(run.call_args.kwargs['company_fleet_orders'], True)
            self.assertNotIn('company_trade_view', run.call_args.kwargs)
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                cli.main([*args, '--company-fleet-orders'])
            self.assertNotIn('company_trade_view', run.call_args.kwargs)
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-purchases', '--company-trade-view']), 0)
            self.assertIs(run.call_args.kwargs['company_trade_view'], True)
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                cli.main([*args, '--company-trade-view'])
            self.assertNotIn('company_sales', run.call_args.kwargs)
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-purchases', '--company-trade-view', '--company-sales']), 0)
            self.assertIs(run.call_args.kwargs['company_sales'], True)
            for prerequisite in ([], ['--company-purchases'], ['--company-trade-view']):
                with self.subTest(prerequisite=prerequisite), self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                    cli.main([*args, '--company-sales', *prerequisite])
            self.assertNotIn('company_undock_test', run.call_args.kwargs)
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-purchases', '--company-undock-test']), 0)
            self.assertTrue(run.call_args.kwargs['company_undock_test'])
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                cli.main([*args, '--company-undock-test'])
            with patch.object(native, 'run', return_value={'success': True}) as run, \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', '--timeout', '45']), 0)
            self.assertEqual(run.call_args.args[0].timeout, 45)
            self.assertTrue(run.call_args.kwargs['company_motion'])
            self.assertNotIn('company_hull_playback_index', run.call_args.kwargs)
            self.assertNotIn('company_combat', run.call_args.kwargs)
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', '--company-combat', '--combat-capture']), 0)
            self.assertTrue(run.call_args.kwargs['company_combat'])
            self.assertTrue(run.call_args.kwargs['combat_capture'])
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                cli.main([*args, '--company-combat'])
            option = ['--company-hull-playback-index', str(INDEX + 1)]
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', *option]), 0)
            self.assertEqual(run.call_args.kwargs['company_hull_playback_index'], INDEX + 1)

            self.assertNotIn('cockpit_radar_playback', run.call_args.kwargs)
            cockpit = ['--company-cockpit-playback-index', str(INDEX + 1)]
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', *cockpit]), 0)
            self.assertEqual(run.call_args.kwargs['company_hull_playback_index'], INDEX + 1)
            self.assertIs(run.call_args.kwargs['cockpit_radar_playback'], True)
            npc = ['--observe-registered-npc', '42', 'NPC-042']
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', *npc]), 0)
            self.assertEqual(run.call_args.kwargs['observed_npc'], (42, 'NPC-042'))
            self.assertNotIn('observe_npc_health', run.call_args.kwargs)
            for incomplete in (npc, ['--base-game-only']):
                with patch.object(native, 'run') as run, redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        cli.main([*args, '--company-motion', *incomplete, '--trial-npc-health'])
                    run.assert_not_called()
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', *npc, '--base-game-only', '--trial-npc-health']), 0)
                self.assertIs(run.call_args.kwargs['observe_npc_health'], True)
            hold = ['--company-motion', '--observe-registered-npc', '943', 'MFQ-419',
                    '--company-ship-index', '1073', '--trial-registered-npc-hold']
            with patch.object(native, 'run') as run, redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    cli.main([*args, *hold])
                run.assert_not_called()
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--base-game-only', *hold]), 0)
                self.assertTrue(run.call_args.kwargs['registered_npc_hold_trial'])
                measure = [*hold[:-1], '--trial-registered-npc-measurement']
                self.assertEqual(cli.main([*args, '--base-game-only', *measure]), 0)
                self.assertTrue(run.call_args.kwargs['registered_npc_local_measurement'])
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                cli.main([*args, *measure])
            multi = ['--company-cockpit-playback']
            with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main([*args, '--company-motion', *multi]), 0)
            self.assertNotIn('company_hull_playback_index', run.call_args.kwargs)
            self.assertIs(run.call_args.kwargs['cockpit_radar_playback'], True)
            with patch.object(native, 'run') as run, redirect_stderr(io.StringIO()):
                for invalid in (
                    option, cockpit, multi, npc, ['--company-motion', *npc, *multi],
                    ['--company-motion', *option, *cockpit],
                    ['--company-motion', *option, *multi],
                    ['--company-motion', *cockpit, *multi],
                    ['--company-motion', '--company-hull-playback-index', str(INDEX)],
                    ['--company-motion', '--company-cockpit-playback-index', str(INDEX)],
                ):
                    with self.assertRaises(SystemExit):
                        cli.main([*args, *invalid])
            run.assert_not_called()

            connection.chmod(0o644)
            with self.assertRaisesRegex(ValueError, 'owner-only'):
                read_connection_settings(connection, require_private=True)
            with patch.object(native, 'run') as run, redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(cli.main(args), 1)
            run.assert_not_called()
            self.assertNotIn('b' * 64, stdout.getvalue())

    def test_npc_shield_sync_requires_isolated_linux_observer(self):
        base = ['--connection-file', 'private.json', '--display', ':1', '--out', '.local/run',
                '--game', '/licensed/X4 Foundations']
        required = ['--company-motion', '--base-game-only', '--trial-npc-health']
        pilot = ['--company-ship-index', '1073']
        npc = ['--observe-registered-npc', '943', 'MFQ-419']
        flag = '--trial-npc-shield-sync'
        with (patch.object(cli, 'read_connection_settings', return_value={}) as settings,
              patch.object(native, 'run', return_value={'success': True}) as run,
              redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO())):
            args = [*base, *required, *pilot, *npc]
            self.assertEqual(cli.main(args), 0)
            self.assertNotIn('sync_npc_shield', run.call_args.kwargs)
            self.assertEqual(cli.main([*args, flag]), 0)
            options = run.call_args.kwargs
            self.assertIs(options['sync_npc_shield'], True)
            self.assertIs(options['observe_npc_health'], True)
            self.assertEqual(options['observed_npc'], (943, 'MFQ-419'))
            self.assertEqual(options['select_ship']([], None), 1073)
            self.assertNotIn('company_combat', options)
            self.assertNotIn('combat_capture', options)
            self.assertEqual(cli.main([*base, *required, pilot[0], '1074', *npc, flag]), 0)
            self.assertEqual(run.call_args.kwargs['select_ship']([], None), 1074)
            settings.reset_mock()
            run.reset_mock()
            for missing in required:
                with self.subTest(missing=missing), self.assertRaises(SystemExit):
                    cli.main([*(value for value in args if value != missing), flag])
            for target in (pilot, npc, [*pilot, *npc[:-1], 'MFQ-420'], [*pilot, npc[0], '944', npc[2]],
                           [pilot[0], '1075', *npc]):
                with self.subTest(target=target), self.assertRaises(SystemExit):
                    cli.main([*base, *required, *target, flag])
            for extra in ('--company-combat', '--combat-capture', '--trial-registered-npc-measurement',
                          '--trial-registered-npc-hold', '--trial-registered-npc-align', '--company-cockpit-playback'):
                with self.subTest(extra=extra), self.assertRaises(SystemExit):
                    cli.main([*args, flag, extra])
            settings.assert_not_called()
            run.assert_not_called()

    def test_native_npc_shield_sync_rejects_conflicts_before_environment_setup(self):
        args = SimpleNamespace(base_game_only=True, company_ship_index=1073)
        options = dict(player_settings={}, select_ship=Mock(), on_admitted=Mock(), company_motion=True,
                       observed_npc=(943, 'MFQ-419'), observe_npc_health=True, sync_npc_shield=True)
        with patch.object(native, 'validate_environment') as environment:
            for override in (
                dict(sync_npc_shield=1), dict(observe_npc_health=False), dict(observed_npc=(944, 'MFQ-419')),
                dict(company_motion=False), dict(company_combat=True), dict(combat_capture=True),
                dict(registered_npc_hold_trial=True), dict(registered_npc_alignment_trial=True),
                dict(registered_npc_local_measurement=True), dict(cockpit_radar_playback=True),
                dict(company_hull_playback_index=42), dict(menu_state=Path('.local/menu'), player_settings=None),
            ):
                with self.subTest(override=override), self.assertRaises(ValueError):
                    native.run(args, **(options | override))
            for change in (dict(company_ship_index=None), dict(company_ship_index=1075), dict(base_game_only=False)):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    native.run(SimpleNamespace(**(vars(args) | change)), **options)
            environment.assert_not_called()

    def test_npc_shooter_requires_an_explicit_isolated_combat_observer(self):
        trial = '--trial-npc-shooter-sync'
        flags = ['--base-game-only', '--company-motion', '--company-combat', '--trial-npc-health']
        args = ['--connection-file', 'private.json', '--display', ':1', '--out', '.local/run',
                '--game', '/licensed/X4 Foundations', '--company-ship-index', '1073',
                '--observe-registered-npc', '943', 'MFQ-419', *flags]
        with (patch.object(cli, 'read_connection_settings', return_value={}),
              patch.object(native, 'run', return_value={'success': True}) as run,
              redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO())):
            self.assertEqual(cli.main(args), 0)
            self.assertNotIn('sync_npc_shooter', run.call_args.kwargs)
            self.assertEqual(cli.main([*args, trial]), 0)
            options = run.call_args.kwargs
            self.assertIs(options['sync_npc_shooter'], True)
            self.assertIs(options['company_combat'], True)
            self.assertNotIn('sync_npc_shield', options)
            self.assertNotIn('company_pvp_shield_burst', options)
            for missing in flags:
                with self.subTest(missing=missing), self.assertRaises(SystemExit):
                    cli.main([*(arg for arg in args if arg != missing), trial])
            for extra in ('--trial-npc-shield-sync', '--combat-capture', '--company-pvp-shield-burst',
                          '--trial-registered-npc-hold', '--trial-registered-npc-align',
                          '--trial-registered-npc-measurement', '--trial-motion-wake'):
                with self.subTest(extra=extra), self.assertRaises(SystemExit):
                    cli.main([*args, trial, extra])
            self.assertEqual(run.call_count, 2)
            parsed = run.call_args.args[0]
        with patch.object(native, 'validate_environment') as environment:
            for override in (dict(company_combat=False), dict(sync_npc_shield=True), dict(sync_npc_shooter=1),
                             dict(company_pvp_shield_burst=True), dict(combat_capture=True),
                             dict(observe_npc_health=False), dict(observed_npc=(943, 'MFQ-420')),
                             dict(registered_npc_hold_trial=True), dict(trial_motion_wake=True),
                             dict(menu_state=Path('.local/menu'), player_settings=None)):
                with self.subTest(override=override), self.assertRaises(ValueError):
                    native.run(parsed, **(options | override))
            parsed.company_ship_index = 1075
            with self.assertRaises(ValueError):
                native.run(parsed, **options)
            environment.assert_not_called()

    def test_pve_trial_requires_base_game_linux_menu_with_combat_and_radar(self):
        menu = ['--menu-state', '.local/menu']
        base = ['--display', ':1', '--out', '.local/run', '--game', '/licensed/X4 Foundations']
        combat = ['--base-game-only', '--company-motion', '--company-combat', '--company-cockpit-playback']
        option = '--trial-pve-target-index'
        with patch.object(native, 'run', return_value={'success': True}) as run, redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main([*menu, *base, *combat]), 0)
            self.assertNotIn('trial_pve_target_index', run.call_args.kwargs)
            self.assertEqual(cli.main([*menu, *base, *combat, option, '943']), 0)
            self.assertEqual(run.call_args.kwargs['trial_pve_target_index'], 943)
            self.assertTrue(run.call_args.kwargs['cockpit_radar_playback'])
            for missing in combat:
                with self.subTest(missing=missing), self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                    cli.main([*menu, *base, *(flag for flag in combat if flag != missing), option, '943'])
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                cli.main(['--connection-file', 'unused-connection.json', *base, *combat, option, '943'])
            for invalid in ('0', '200001'):
                with self.subTest(index=invalid), self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                    cli.main([*menu, *base, *combat, option, invalid])
            self.assertEqual(run.call_count, 2)

    def test_cli_accepts_graphics_config_in_interactive_mode(self):
        arguments = ['--connection-file', 'private.json', '--display', ':1', '--out', '.local/run',
                     '--game', '/licensed/X4 Foundations', '--graphics-config', 'my-config.xml']
        with (patch.object(cli, 'read_connection_settings', return_value={}),
              patch.object(native, 'run', return_value={'success': True}) as run,
              redirect_stdout(io.StringIO())):
            self.assertEqual(cli.main(arguments), 0)
            self.assertEqual(run.call_args.args[0].graphics_config, Path('my-config.xml'))
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            cli.main([*arguments, '--timeout', '15'])

    def test_cli_reports_session_full_from_native_client(self):
        self.assertNotEqual(native.error_code(RuntimeError('session_full')), 'session_full')
        error_code = native.error_code(cli.SessionFull('private detail'))
        self.assertEqual(error_code, 'session_full')
        result = {'success': False, 'error_code': error_code}
        arguments = ['--connection-file', 'private.json', '--display', ':1', '--out', '.local/run',
                     '--game', '/licensed/X4 Foundations', '--company-ship-index', str(INDEX)]
        with (patch.object(cli, 'read_connection_settings', return_value={}),
              patch.object(native, 'run', return_value=result),
              redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr):
            self.assertEqual(cli.main(arguments), 1)
        self.assertEqual(stderr.getvalue(), 'Session Full\n')
        self.assertEqual(stdout.getvalue(), '')

    def test_cli_reports_fixed_checkpoint_refusal_from_native_client(self):
        error = native.CheckpointLoadRefused('checkpoint_version_unsupported')
        self.assertEqual(native.error_code(error), 'checkpoint_version_unsupported')
        self.assertEqual(native.error_code(ValueError(error.code)), 'operation_failed')
        arguments = ['--connection-file', 'private.json', '--display', ':1', '--out', '.local/run',
                     '--game', '/licensed/X4 Foundations']
        result = {'success': False, 'error_code': native.error_code(error), 'error_message': str(error)}
        with (patch.object(cli, 'read_connection_settings', return_value={}),
              patch.object(native, 'run', return_value=result),
              redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr):
            self.assertEqual(cli.main(arguments), 1)
        self.assertEqual(stderr.getvalue(), 'This version of X4 cannot load the downloaded checkpoint.\n')
        self.assertEqual(json.loads(stdout.getvalue()), result)

    def test_private_cockpit_native_velocity_requires_automatic_company_player(self):
        cases = (
            {'cockpit_native_velocity': True},
            {'player_settings': {}, 'cockpit_native_velocity': True},
            {'player_settings': {}, 'company_motion': True, 'cockpit_native_velocity': True},
            {'player_settings': {}, 'company_motion': True, 'cockpit_radar_playback': True,
             'company_hull_playback_index': 7, 'cockpit_native_velocity': True},
            {'player_settings': {}, 'company_motion': True, 'cockpit_radar_playback': True,
             'cockpit_native_velocity': 1},
        )
        with patch.object(native, 'validate_environment') as environment:
            for options in cases:
                with self.subTest(options=options), self.assertRaisesRegex(ValueError, 'cockpit native velocity'):
                    native.run(SimpleNamespace(), **options)
        environment.assert_not_called()

    def test_admitted_player_uses_optional_total_budget_and_keeps_commands_bounded(self):
        cases = ((None, None, INDEX), (15, None, INDEX), (15, 'pilot', INDEX),
                 (15, 'shooter', 1073), (15, 'shooter', 1074))
        for timeout, combat, pilot in cases:
            with (self.subTest(timeout=timeout, combat=combat, pilot=pilot),
                  tempfile.TemporaryDirectory() as temp, ExitStack() as stack):
                clock = 100
                deadline = clock + (3600 if timeout is None else timeout)
                root = Path(temp)
                out, game, home = (root / name for name in ('run', 'game', 'home'))
                (game / 'extensions').mkdir(parents=True)
                home.mkdir()
                config_home = root / 'preferences'
                stack.enter_context(patch.dict(os.environ, {'XDG_CONFIG_HOME': str(config_home)}))
                profile_source = config_home / 'EgoSoft/X4/123456789/config.xml'
                profile_source.parent.mkdir(parents=True)
                saved_config = ('<root><fullscreen>true</fullscreen><res_width>2560</res_width>'
                                '<res_height>1440</res_height><autosave>true</autosave>'
                                '<stopshipinmenu>true</stopshipinmenu><autoroll>false</autoroll></root>')
                profile_source.write_text(saved_config, encoding='utf-8')
                inputmap = profile_source.with_name('inputmap.xml')
                bindings = b'<inputmap version="1"><action id="1" source="keyboard" code="2"/></inputmap>'
                inputmap.write_bytes(bindings)
                private_config = out / 'case/home/.config/EgoSoft/X4/45841/config.xml'
                private_map = private_config.with_name('inputmap.xml')
                player = SimpleNamespace(pw_uid=os.getuid(), pw_name='test')
                args = SimpleNamespace(timeout=timeout, display=':1', seed=1, keepalive_interval=None,
                    archived_identity_fixture=None, expected_content_sha256=None)
                save = b'fixture'
                owner = Mock()
                owner.request_offer.return_value = MarkerBoundOffer(
                    replace(OFFER, size=len(save), sha256=hashlib.sha256(save).hexdigest()), MARKER)
                owner.copy_to_new_slot.side_effect = lambda _source, target: target.write_bytes(save)

                process = Mock()
                command_budgets = []

                def stop_resources(*_args):
                    process.poll.return_value = -15
                    return True

                def spawn(command, _log, processes):
                    split = command.index('--')
                    self.assertEqual(command[split+1:],
                        ['/usr/bin/dbus-run-session', '--dbus-daemon=/usr/bin/dbus-daemon', '--', 'X4'])
                    bind = command.index(str(private_config))
                    self.assertEqual(command[bind - 1:bind + 2],
                                     ['--ro-bind', str(private_config), str(private_config)])
                    processes.append((process, 1))

                def activate(_attempt, participant, *, participant_timeout):
                    self.assertEqual(participant.deadline, deadline)
                    self.assertEqual(participant_timeout, 30 if timeout is None else 14)
                    owner.poll.side_effect = lambda interval: active_poll(participant, interval)

                def active_poll(participant, interval):
                    nonlocal clock
                    self.assertEqual(interval, .1)
                    participant.request('resume')
                    clock = deadline + 1
                    if owner.poll.call_count == 2:
                        process.poll.return_value = 0

                owner.activate.side_effect = activate
                process.poll.return_value = None
                watch = SimpleNamespace(stage=2, path=None, poll=Mock(return_value=True), verify=Mock(),
                    seat_at_admission='controlled', seat_status='controlled', allow_seat_handoff=Mock())
                def install_seat(*args, **options):
                    if timeout is not None:
                        return [], watch
                    snapshot = {'format': 3, 'source_registry_checked': True,
                        'evidence_scope': 'saved checkpoint bytes only', 'run_id': MARKER,
                        'epoch': STATUS[1], 'issued_count': STATUS[2], 'mapping_sha256': STATUS[3],
                        'availability_bits': '1' * STATUS[2], 'operational_bits': '1' * STATUS[2],
                        'available_count': STATUS[2], 'unavailable_count': 0, 'operational_count': STATUS[2]}
                    with patch.object(company_seat, 'verify_join_snapshot', return_value=snapshot):
                        paths, _ = install_overlay(*args, **options)
                    config = (out / 'case/extensions/x4_lan_lab/ui/config.lua').read_text()
                    self.assertIn('cockpit_native_velocity=true', config)
                    self.assertIn('private_radar_placement=true', config)
                    return paths, watch

                install_overlay = company_seat.install
                for target, name, effect in (
                    (native, 'validate_environment', lambda *args, **kwargs:
                        (out, game, root / 'auth', None, player, home, 'steam')),
                    (native, 'compile_net', lambda _compiler, library: library.write_bytes(b'net')),
                    (native.load, 'readonly_save_command',
                        lambda *args: ['bwrap', '--die-with-parent', '--clearenv', '--', 'X4']),
                    (native, 'command_with_private_lock', lambda command, **kwargs: command),
                    (native.load, 'spawn_owned_gated', spawn),
                    (native, 'reserve_company_ship', lambda *args: pilot),
                    (native.company_seat, 'install', install_seat),
                    (native, 'verify_receipts', lambda *args: None),
                    (native.download, 'game_identity', lambda *args: (os.getpid(), 1)),
                    (native.download, 'stop_owned_resources', stop_resources),
                    (native.live, 'steam_identity', lambda *args: 'steam'),
                    (native.time, 'monotonic', lambda: clock),
                ):
                    stack.enter_context(patch.object(target, name, side_effect=effect))
                stack.enter_context(patch('authority_linux_player_namespace.shutil.which', side_effect=lambda path: path))
                connection = stack.enter_context(patch.object(native, 'client_connection', return_value=nullcontext(owner)))
                stack.enter_context(patch.object(native.NativeParticipant, 'enroll', autospec=True))
                stack.enter_context(patch.object(native.NativeParticipant, '_peer_guard', autospec=True))
                stack.enter_context(patch.object(native.Participant, 'request', autospec=True,
                    side_effect=lambda participant, operation: command_budgets.append((operation, participant.timeout))))

                motion_options = {}
                if timeout is None:
                    def observe(_port, _credential, source, validate_peer):
                        source.observe(validate_peer)
                        return Mock(failure=None, stats=Mock(return_value={}))

                    stack.enter_context(patch(
                        'authority.company_motion_reconnect.ReconnectingCompanyMotionClient.observing',
                        side_effect=observe))
                    motion_options.update(company_motion=True, cockpit_radar_playback=True,
                                          cockpit_native_velocity=True, private_radar_placement=True)
                elif combat:
                    watch.registry_epoch, watch.log_identity = STATUS[1], (1, 2)
                    motion_options.update(company_motion=True, company_combat=True)
                    if combat == 'shooter':
                        args.base_game_only, args.company_ship_index = True, pilot
                        motion_options.update(observed_npc=(943, 'MFQ-419'), observe_npc_health=True, sync_npc_shooter=True)
                    factory = stack.enter_context(patch.object(native, 'CompanyMotionSource'))
                    source = factory.return_value
                    source.observer_stats.return_value = {}
                    bridge = source.bind_cockpit_health.return_value
                    bridge.stats.return_value = {}
                    sender = stack.enter_context(patch('authority.company_combat_source.CompanyCombatSender'))
                    sender.return_value.close.return_value = {}
                    link = stack.enter_context(patch(
                        'authority.company_motion_reconnect.ReconnectingCompanyMotionClient.observing'))
                    link.return_value = Mock(failure=None, stats=Mock(return_value={}))
                    order = []
                    sender.side_effect = lambda *a, **kw: order.append('sender') or sender.return_value
                    link.side_effect = lambda *a, **kw: order.append('motion') or link.return_value
                result = native.run(args, player_settings={}, select_ship=Mock(), on_admitted=Mock(),
                                    **motion_options)

                self.assertEqual(connection.call_args.kwargs['deadline'], deadline)
                self.assertTrue(result['success'], result)
                if combat:
                    sender.return_value.close.assert_called_once_with()
                    self.assertNotIn('sync_npc_shield', factory.call_args.kwargs)
                    if combat == 'shooter':
                        self.assertEqual(order, ['sender', 'motion'])
                        self.assertIs(factory.call_args.kwargs['sync_npc_shooter'], True)
                        source.bind_cockpit_health.assert_not_called()
                        self.assertEqual(link.call_args.kwargs, {'npc_shooter': sender.return_value})
                        self.assertIsNone(sender.call_args.kwargs['health_bridge'])
                        self.assertEqual(sender.call_args.kwargs['index'], pilot)
                        self.assertIs(sender.call_args.kwargs['pvp_shield_burst'], True)
                        self.assertEqual(sender.call_args.kwargs['npc_shield_target'], 943)
                        self.assertIs(sender.call_args.kwargs['sync_npc_shooter'], True)
                    else:
                        self.assertEqual(order, ['motion', 'sender'])
                        self.assertNotIn('sync_npc_shooter', factory.call_args.kwargs)
                        self.assertEqual(link.call_args.kwargs, {'on_clock': bridge.on_clock})
                        self.assertIs(sender.call_args.kwargs['health_bridge'], bridge)
                        self.assertNotIn('npc_shield_target', sender.call_args.kwargs)
                graphics = ET.parse(private_config).getroot()
                self.assertEqual(graphics.findtext('autosave'), 'false')
                self.assertEqual(profile_source.read_text(encoding='utf-8'), saved_config)
                self.assertEqual(inputmap.read_bytes(), bindings)
                if timeout is None:
                    self.assertEqual(private_map.read_bytes(), bindings)
                    self.assertFalse(private_map.samefile(inputmap))
                    self.assertEqual(graphics.findtext('autoroll'), 'false')
                    self.assertEqual(graphics.findtext('stopshipinmenu'), 'false')
                    self.assertEqual(graphics.findtext('fullscreen'), 'true')
                    self.assertEqual(graphics.findtext('res_width'), '2560')
                    self.assertEqual(graphics.findtext('res_height'), '1440')
                    self.assertEqual(result['session_end'], 'game_closed')
                    self.assertEqual(result['launcher_returncode'], 0)
                    self.assertEqual(command_budgets, [('pause', 30), ('resume', 30), ('resume', 30)])
                else:
                    self.assertFalse(private_map.exists())
                    self.assertIsNone(graphics.find('autoroll'))
                    self.assertIsNone(graphics.find('stopshipinmenu'))
                    self.assertEqual(graphics.findtext('fullscreen'), 'false')
                    self.assertEqual(graphics.findtext('res_width'), '800')
                    self.assertEqual(graphics.findtext('res_height'), '600')
                    self.assertEqual(result['session_end'], 'session_limit')
                    self.assertNotIn('launcher_returncode', result)
                    self.assertEqual(command_budgets, [('pause', 14), ('resume', 14)])

    def test_player_polls_company_client_only_during_the_active_run(self):
        calls = []
        owner = Mock()
        owner.poll.side_effect = lambda _: calls.append('control')
        process = Mock()
        process.poll.side_effect = [None, 0]
        company_client = Mock()
        company_client.poll.side_effect = lambda: calls.append('motion')
        self.assertEqual(native.poll_player(owner, process, Mock(), None, lambda: False,
                                            result={}, company_client=company_client), 'game_closed')
        self.assertEqual(calls, ['control', 'motion'])

    def test_motion_wake_uses_the_current_connection_after_each_control_poll(self):
        process, owner, motion = Mock(), Mock(), Mock()
        process.poll.side_effect = [None, None, 0]
        first_connection = object()
        motion.wake_reader = first_connection
        order = []
        owner.poll.side_effect = lambda timeout, *, wake_reader: order.append(('control', wake_reader))

        def lose_link():
            order.append(('motion', None))
            motion.wake_reader = None

        motion.poll.side_effect = lose_link
        self.assertEqual(native.poll_player(owner, process, Mock(), None, lambda: False,
                                            result={}, company_client=motion, trial_motion_wake=True), 'game_closed')
        self.assertEqual(order, [('control', first_connection), ('motion', None),
                                 ('control', None), ('motion', None)])

    def test_player_loop_closes_only_its_confirmed_process_and_propagates_unrelated_errors(self):
        owner = Mock()
        process = Mock()
        guard = Mock()
        process.poll.side_effect = [None, 0]
        self.assertEqual(native.poll_player(owner, process, guard, None, lambda: False, result={}), 'game_closed')
        owner.poll.assert_called_once_with(.1)
        process.reset_mock()
        result = {}
        self.assertEqual(native.poll_player(owner, process, guard, None, lambda: True, result=result), 'user_left')
        process.poll.assert_not_called()
        self.assertNotIn('launcher_returncode', result)
        process.poll.side_effect = None
        process.poll.return_value = None
        guard.side_effect = RuntimeError('protected_configuration_changed')
        with self.assertRaisesRegex(RuntimeError, 'protected_configuration_changed'):
            native.poll_player(owner, process, guard, None, lambda: False, result={})
        process.wait.assert_not_called()

    def test_player_loop_records_raw_launcher_failure_status(self):
        for status in (139, -11):
            with self.subTest(status=status):
                process = Mock()
                process.poll.return_value = status
                guard = Mock(side_effect=RuntimeError('owned_launcher_stopped'))
                process.wait.return_value = status
                result = {}

                with self.assertRaisesRegex(RuntimeError, 'owned_launcher_stopped'):
                    native.poll_player(Mock(), process, guard, None, lambda: False, result=result)

                self.assertEqual(result['launcher_returncode'], status)



class MotionClientSnapshotCreditTests(unittest.TestCase):
    epoch = 'a' * 32
    generation = 'b' * 32

    def open(self, **options):
        source = SimpleNamespace(registry=(self.epoch, 1), poll=Mock(return_value=None),
                                 local_generation=self.generation)
        self.received = Mock()
        self.ended = Mock()
        self.connection = Mock()
        self.connection.send.side_effect = len
        self.connection.recv.side_effect = BlockingIOError
        credential = dict(ticket='f' * 64, generation=self.generation, epoch=self.epoch,
                          index=1, session_epoch='e' * 32)
        with patch('authority.company_motion_client.socket.create_connection', return_value=self.connection):
            client = CompanyMotionClient(40000, credential, source, Mock(), on_snapshot=self.received,
                                         on_end=self.ended, **options)
        self.addCleanup(client.close)
        client.poll()
        return client

    def exchange(self, client, *messages):
        self.connection.recv.side_effect = [b''.join(map(encode_frame, messages)), BlockingIOError()]
        self.connection.send.reset_mock()
        client.poll()

    def sent(self):
        return [json.loads(payload.args[0]) for payload in self.connection.send.call_args_list]

    @staticmethod
    def bound(**fields):
        return dict(kind='motion_bound', window=1, running=True, last_sequence=0, **fields)

    def bind_view(self, client, **fields):
        client.set_view('sector_a', [2, 3, 4, 5])
        self.exchange(client, self.bound(**fields))
        self.assertEqual(self.sent()[0]['kind'], 'motion_view')

    def snapshot(self, index, sequence=1, *, window=1, view_id=1, generation=None):
        sample = dict(version=3, epoch=self.epoch, generation=generation or self.generation, index=index,
                      sequence=sequence, sector_macro='sector_a', source_time=sequence,
                      capture_time=sequence, x=10, y=20, z=30, real_velocity=None)
        return dict(kind='motion_snapshot', window=window, view_id=view_id, sample=sample)

    def test_credit_is_explicit_and_echo_must_be_exact(self):
        client = self.open()
        self.assertEqual(self.sent(), [dict(kind='bind_motion', ticket='f' * 64)])
        self.bind_view(client)
        with self.assertRaisesRegex(ValueError, 'invalid remote movement snapshot'):
            self.exchange(client, self.snapshot(2), self.snapshot(3))
        client = self.open()
        with self.assertRaisesRegex(ValueError, 'invalid movement clock receipt'):
            self.bind_view(client, snapshot_credit=3)
        for fields in ({}, *({'snapshot_credit': value} for value in (True, 1, 2, 4, 3.0, '3'))):
            with self.subTest(fields=fields):
                client = self.open(snapshot_credit_trial=True)
                self.assertEqual(self.sent(), [dict(kind='bind_motion', ticket='f' * 64, snapshot_credit=3)])
                with self.assertRaisesRegex(ValueError, 'lacks negotiated snapshot credit'):
                    self.bind_view(client, **fields)

    def test_three_distinct_snapshots_acknowledged_in_fifo_order(self):
        client = self.open(snapshot_credit_trial=True)
        self.bind_view(client, snapshot_credit=3)
        self.exchange(client, *(self.snapshot(index, index + 10) for index in (4, 2, 3)))
        self.assertEqual([call.args[0]['index'] for call in self.received.call_args_list], [4, 2, 3])
        self.assertEqual(self.sent(), [
            dict(kind='motion_received', window=1, view_id=1, index=index, sequence=index + 10,
                 generation=self.generation) for index in (4, 2, 3)
        ])
        self.exchange(client, self.snapshot(4, 15))
        self.assertEqual(self.sent()[0]['sequence'], 15)

    def test_fourth_or_repeated_ship_is_refused_before_ack_commit(self):
        for prohibited in (self.snapshot(5), self.snapshot(2, 2, generation='c' * 32)):
            with self.subTest(index=prohibited['sample']['index']):
                client = self.open(snapshot_credit_trial=True)
                self.bind_view(client, snapshot_credit=3)
                self.connection.send.side_effect = [5, BlockingIOError()]
                self.exchange(client, *(self.snapshot(index) for index in (2, 3, 4)))
                first, remaining = [call.args[0] for call in self.connection.send.call_args_list]
                self.assertEqual(remaining, first[5:])
                with self.assertRaisesRegex(ValueError, 'invalid remote movement snapshot'):
                    self.exchange(client, prohibited)
                self.assertEqual(self.received.call_count, 3)
                self.connection.send.assert_not_called()

    def test_pause_discards_queued_receipts_but_finishes_the_partial_frame(self):
        client = self.open(snapshot_credit_trial=True)
        self.bind_view(client, snapshot_credit=3)
        self.connection.send.side_effect = [5, BlockingIOError()]
        self.exchange(client, self.snapshot(2), self.snapshot(3))
        partial = self.connection.send.call_args.args[0]
        self.connection.send.side_effect = len
        self.exchange(client, dict(kind='motion_state', window=2, running=False))
        self.assertEqual([call.args[0] for call in self.connection.send.call_args_list], [partial])
        self.assertEqual(self.ended.call_count, 2)
        self.exchange(client, dict(kind='motion_state', window=3, running=True))
        self.assertEqual(self.sent()[0]['kind'], 'motion_view')
        self.exchange(client, self.snapshot(2, 2, window=3))
        self.assertEqual(self.sent(), [dict(kind='motion_received', window=3, view_id=1, index=2, sequence=2,
                                            generation=self.generation)])


if __name__ == '__main__':
    unittest.main()
