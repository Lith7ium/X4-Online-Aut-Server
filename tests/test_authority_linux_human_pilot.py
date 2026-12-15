"""Test the human Linux pilot entry without starting X4."""
from contextlib import nullcontext
import importlib.util
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import sys


ENTRY = Path(__file__).resolve().parents[1] / 'tools/run_authority_pilot.py'


def load_entry(path):
    spec = importlib.util.spec_from_file_location('authority_human_pilot', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LinuxHumanPilotTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_account_lock_spans_two_extractions_and_is_released_after_interrupt(self):
        left = self.home / 'left.py'
        right = self.home / 'right.py'
        for path in (left, right):
            path.write_bytes(ENTRY.read_bytes())
        first, second = load_entry(left), load_entry(right)
        uid = os.geteuid()
        with self.assertRaises(KeyboardInterrupt), first.pilot_lock(self.home, uid):
            with self.assertRaises(second.PilotAlreadyRunning), second.pilot_lock(self.home, uid):
                self.fail('Duplicate lock was acquired')
            raise KeyboardInterrupt
        with second.pilot_lock(self.home, uid):
            self.assertTrue((self.home / '.local/state/x4-authority/human-pilot.lock').is_file())

    def test_untrusted_lock_link_cannot_be_followed(self):
        state = self.home / '.local/state/x4-authority'
        state.mkdir(mode=0o700, parents=True)
        other = self.home / 'private data'
        other.write_text('leave unchanged')
        (state / 'human-pilot.lock').symlink_to(other)
        with self.assertRaises(OSError), load_entry(ENTRY).pilot_lock(self.home, os.geteuid()):
            self.fail('A linked lock was accepted')
        self.assertEqual(other.read_text(), 'leave unchanged')

    def test_copied_kit_root_resolves_invitation_graphics_and_trial_flags(self):
        for root_entry in (True, False):
            with self.subTest(root_entry=root_entry):
                root = self.home / str(root_entry)
                runtime = root / 'x4-authority-test-server'
                tools = runtime / 'tools'
                (tools / 'dev').mkdir(parents=True)
                (tools / 'dev/authority_linux_player_client.py').touch()
                script = (root if root_entry else tools) / ENTRY.name
                script.write_bytes(ENTRY.read_bytes())
                pilot = load_entry(script)
                client = Mock(return_value=0)
                invitation, game, graphics = 'Private invitation.json', 'Game folder', 'Graphics settings.xml'
                with (patch.object(pilot, 'os', wraps=os) as platform,
                      patch.object(pilot.pwd, 'getpwuid', return_value=SimpleNamespace(pw_dir=self.home)),
                      patch.object(pilot, 'pilot_lock', return_value=nullcontext()),
                      patch.object(pilot.sys, 'path', sys.path.copy()),
                      patch.dict(sys.modules, {'authority_linux_player_client': SimpleNamespace(main=client)})):
                    platform.geteuid.return_value = 1000
                    self.assertEqual(pilot.main(['--connection-file', invitation, '--game', game,
                                                '--graphics-config', graphics]), 0)
                    self.assertEqual(pilot.main(['--connection-file', invitation, '--game', game,
                                                '--graphics-config', graphics, '--company-ship-index', '1077',
                                                '--flight-and-combat']), 0)
                first, second = (call.args[0] for call in client.call_args_list)
                self.assertFalse(set(first) & set(pilot.FLIGHT_AND_COMBAT))
                self.assertEqual(set(second) & set(pilot.FLIGHT_AND_COMBAT), set(pilot.FLIGHT_AND_COMBAT))
                self.assertEqual(second[second.index('--company-ship-index') + 1], '1077')
                for args in (first, second):
                    self.assertEqual(args[args.index('--connection-file') + 1], invitation)
                    self.assertEqual(args[args.index('--game') + 1], game)
                    self.assertEqual(args[args.index('--graphics-config') + 1], graphics)
                    out = Path(args[args.index('--out') + 1])
                    self.assertEqual(out.parent.parent, runtime / '.local')
                    self.assertFalse(out.exists())
                self.assertNotEqual(first[first.index('--out') + 1], second[second.index('--out') + 1])

    def test_company_trial_forwards_trade_fleet_and_undock_only_to_the_menu(self):
        tools = self.home / 'tools'
        (tools / 'dev').mkdir(parents=True)
        (tools / 'dev/authority_linux_player_client.py').touch()
        script = tools / ENTRY.name
        script.write_bytes(ENTRY.read_bytes())
        pilot = load_entry(script)
        client = Mock(return_value=0)
        with (patch.object(pilot, 'os', wraps=os) as platform,
              patch.object(pilot.pwd, 'getpwuid', return_value=SimpleNamespace(pw_dir=self.home)),
              patch.object(pilot, 'pilot_lock', return_value=nullcontext()),
              patch.object(pilot.sys, 'path', sys.path.copy()),
              patch.dict(sys.modules, {'authority_linux_player_client': SimpleNamespace(main=client)})):
            platform.geteuid.return_value = 1000
            with self.assertRaises(SystemExit) as rejection:
                pilot.main(['--trial-menu-company', '--connection-file=invite.json'])
            self.assertEqual(rejection.exception.code, 2)
            client.assert_not_called()
            base = ['--game', str(self.home), '--trial-menu-travel']
            self.assertEqual(pilot.main(base), 0)
            self.assertEqual(pilot.main([*base, '--trial-menu-company']), 0)
            with self.assertRaises(SystemExit):
                pilot.main(['--trial-arrival-compensation'])
            self.assertEqual(pilot.main([*base, '--trial-arrival-compensation']), 0)
            self.assertEqual(pilot.main(['--game', str(self.home), '--menu-cockpit-flight',
                                         '--trial-arrival-compensation']), 0)
            with self.assertRaises(SystemExit):
                pilot.main(['--trial-pvp-target-component'])
            self.assertEqual(pilot.main([*base, '--menu-combat', '--trial-pvp-target-component']), 0)
        ordinary, company, travel, flight, combat = [call.args[0] for call in client.call_args_list]
        self.assertNotIn('--trial-pvp-target-component', ordinary)
        self.assertEqual(combat.count('--trial-pvp-target-component'), 1)
        self.assertIn('--company-combat', combat)
        self.assertNotIn('--trial-arrival-compensation', ordinary)
        self.assertEqual(travel.count('--trial-arrival-compensation'), 1)
        self.assertEqual(flight.count('--trial-arrival-compensation'), 1)
        self.assertIn('--company-flight-trail', flight)
        self.assertNotIn('--trial-menu-travel', flight)
        for flag in ('--company-purchases', '--company-trade-view', '--company-sales',
                     '--company-fleet-orders', '--company-undock-test'):
            self.assertNotIn(flag, ordinary)
            self.assertEqual(company.count(flag), 1)
        self.assertIn('--trial-menu-travel', company)

    def test_default_start_uses_persistent_menu_state_and_no_invitation(self):
        root = self.home / 'kit'
        tools = root / 'x4-authority-test-server/tools'
        (tools / 'dev').mkdir(parents=True)
        (tools / 'dev/authority_linux_player_client.py').touch()
        library = self.home / 'Steam Games'
        game = library / 'steamapps/common/X4 Foundations'
        game.mkdir(parents=True)
        (game / 'X4').touch()
        (library / 'steamapps/appmanifest_392160.acf').touch()
        steamapps = self.home / '.local/share/Steam/steamapps'
        steamapps.mkdir(parents=True)
        (steamapps / 'libraryfolders.vdf').write_text(f'"libraryfolders" {{ "1" {{ "path" "{library}" }} }}')
        script = root / ENTRY.name
        script.write_bytes(ENTRY.read_bytes())
        pilot = load_entry(script)
        client = Mock(return_value=0)
        with (patch.object(pilot, 'os', wraps=os) as platform,
              patch.object(pilot.pwd, 'getpwuid', return_value=SimpleNamespace(pw_dir=self.home)),
              patch.object(pilot, 'pilot_lock', return_value=nullcontext()),
              patch.object(pilot.sys, 'path', sys.path.copy()),
              patch.dict(sys.modules, {'authority_linux_player_client': SimpleNamespace(main=client)})):
            platform.geteuid.return_value = 1000
            self.assertEqual(pilot.main([]), 0)
            self.assertEqual(pilot.main(['--menu-cockpit-playback', '--trial-motion-wake', '--menu-map-marker']), 0)
            self.assertEqual(pilot.main(['--menu-cockpit-flight']), 0)
            self.assertEqual(pilot.main(['--menu-radar-placement']), 0)
            self.assertEqual(pilot.main(['--trial-independent-ship-receipts']), 0)
            self.assertEqual(pilot.main(['--trial-native-motion-wake']), 0)
            self.assertEqual(pilot.main(['--trial-motion-wake', '--trial-native-motion-wake']), 0)
            for args in (['--no-menu-motion'], ['--connection-file=invite.json']):
                with self.subTest(native_wake_refused=args), self.assertRaises(SystemExit) as rejection:
                    pilot.main(['--trial-native-motion-wake', *args])
                self.assertEqual(rejection.exception.code, 2)
            for refused in ('--no-menu-cockpit-playback', '--no-menu-motion', '--connection-file=invite.json'):
                with self.subTest(refused=refused), self.assertRaises(SystemExit) as rejection:
                    pilot.main(['--menu-radar-placement', refused])
                self.assertEqual(rejection.exception.code, 2)
                with self.subTest(receipts_refused=refused), self.assertRaises(SystemExit) as rejection:
                    pilot.main(['--trial-independent-ship-receipts', refused])
                self.assertEqual(rejection.exception.code, 2)
            with self.assertRaises(SystemExit) as rejection:
                pilot.main(['--no-menu-cockpit-playback', '--menu-cockpit-flight'])
            self.assertEqual(rejection.exception.code, 2)
            self.assertEqual(pilot.main(['--no-menu-cockpit-playback']), 0)
            self.assertEqual(pilot.main(['--no-menu-motion']), 0)
            for refused in ('--no-menu-cockpit-playback', '--no-menu-motion', '--connection-file=invite.json'):
                with self.subTest(travel_refused=refused), self.assertRaises(SystemExit):
                    pilot.main(['--trial-menu-travel', refused])
            self.assertEqual(pilot.main(['--trial-menu-travel']), 0)
            with self.assertRaises(SystemExit) as rejection:
                pilot.main(['--trial-coalesced-return'])
            self.assertEqual(rejection.exception.code, 2)
            self.assertEqual(pilot.main(['--trial-menu-travel', '--trial-coalesced-return']), 0)
        calls = [call.args[0] for call in client.call_args_list]
        returning = calls.pop()
        self.assertIn('--trial-coalesced-return', returning)
        self.assertIn('--trial-menu-travel', returning)
        self.assertTrue(all('--trial-coalesced-return' not in flags for flags in calls))
        default, receiver, flight, placement, receipts, native_only, combined, publisher, seat_only, travel = calls
        self.assertIn('--trial-menu-travel', travel)
        self.assertTrue(all('--trial-menu-travel' not in flags for flags in calls[:-1]))
        flight_options = {'--company-cockpit-continuous-playback', '--company-cockpit-native-velocity',
                          '--company-flight-trail'}
        self.assertFalse(flight_options.intersection(default))
        self.assertTrue(flight_options.issubset(flight))
        self.assertIn('--company-cockpit-playback', default)
        self.assertIn('--company-cockpit-playback', placement)
        self.assertIn('--company-radar-placement', placement)
        self.assertNotIn('--trial-independent-ship-receipts', default)
        self.assertIn('--trial-independent-ship-receipts', receipts)
        self.assertIn('--company-cockpit-playback', receipts)
        self.assertNotIn('--company-radar-placement', default)
        self.assertNotIn('--company-map-marker', default)
        self.assertIn('--company-map-marker', receiver)
        self.assertIn('--company-motion', publisher)
        self.assertNotIn('--company-cockpit-playback', publisher)
        self.assertNotIn('--company-motion', seat_only)
        self.assertNotIn('--company-cockpit-playback', seat_only)
        self.assertIn('--company-cockpit-playback', receiver)
        self.assertIn('--company-motion', receiver)
        self.assertIn('--trial-motion-wake', receiver)
        self.assertNotIn('--trial-native-motion-wake', receiver)
        self.assertIn('--trial-native-motion-wake', native_only)
        self.assertNotIn('--trial-motion-wake', native_only)
        self.assertIn('--trial-native-motion-wake', combined)
        self.assertIn('--trial-motion-wake', combined)
        flags = default
        self.assertNotIn('--connection-file', flags)
        self.assertIn('--company-motion', flags)
        self.assertEqual(flags[flags.index('--game') + 1], str(game))
        self.assertEqual(flags[flags.index('--menu-state') + 1],
                         str(self.home / '.local/state/x4-authority'))
