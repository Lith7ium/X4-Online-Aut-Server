"""Check hosted kit retries before the provider starts a world."""
from contextlib import redirect_stderr
import importlib.util
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('hosting_trial_operator', ROOT / 'tools/hosting_trial/run-operator.py')
OPERATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(OPERATOR)


class HostingTrialOperatorTest(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(scratch)
        runtime = root / 'x4-authority-test-server'
        self.state = runtime / '.local/4np-operator'
        (runtime / 'tools').mkdir(parents=True)
        (runtime / 'tools/run_authority_server.sh').touch()
        self.game = root / 'X4 Foundations'
        self.game.mkdir()
        (self.game / 'X4').touch()

        def private_directory(path):
            path.mkdir(mode=0o700, exist_ok=True)

        self.enterContext(patch.object(OPERATOR, 'RUNTIME', runtime))
        self.enterContext(patch.object(OPERATOR, 'STATE', self.state))
        self.enterContext(patch.object(OPERATOR, 'private_directory', side_effect=private_directory))
        if os.geteuid() == 0:
            fake_os = self.enterContext(patch.object(OPERATOR, 'os', wraps=os))
            fake_os.geteuid.return_value = 1000
        self.enterContext(patch.object(OPERATOR.sys, 'path', sys.path.copy()))
        self.enterContext(patch.dict(sys.modules, {
            'authority_portable_seed': Mock(),
            'authority_recovered_loopback_server': Mock(),
            'authority.checkpoints': SimpleNamespace(CheckpointStore=Mock()),
        }))
        self.latest = self.state / 'source-seed', 'checkpoint-' + 'e' * 32, 1
        self.choose = OPERATOR.confirmed_source
        self.source = self.enterContext(patch.object(OPERATOR, 'confirmed_source', return_value=self.latest))
        self.preflight = self.enterContext(patch.object(OPERATOR.subprocess, 'run', return_value=SimpleNamespace(returncode=0)))
        self.launch = self.enterContext(patch.object(OPERATOR, 'foreground', return_value=0))

    def test_provider_preflight_failure_and_retry_never_reserve_a_world(self):
        self.preflight.return_value.returncode = 2
        args = SimpleNamespace(action='start-smoke', game=self.game)
        self.assertEqual(OPERATOR.start(args), 2)
        self.assertEqual(OPERATOR.start(args), 2)
        self.assertEqual(self.source.call_count, 2)
        self.assertEqual(list((self.state / 'runs').iterdir()), [])
        self.assertFalse((self.state / 'latest-run').exists())
        self.launch.assert_not_called()
        for call in self.preflight.call_args_list:
            self.assertEqual(call.args[0][-1], '--preflight')

    def test_tls_failure_removes_only_temporary_keys_and_allows_clean_retry(self):
        args = SimpleNamespace(action='start-network', game=self.game, bind='192.0.2.1', port=47110,
                               advertise='test.example', advertise_port=None, flight_and_combat=False)
        self.preflight.side_effect = [
            SimpleNamespace(returncode=0), subprocess.CalledProcessError(1, ['openssl']),
            SimpleNamespace(returncode=0), SimpleNamespace(returncode=0),
        ]
        with self.assertRaises(subprocess.CalledProcessError):
            OPERATOR.start(args)
        self.assertEqual(list((self.state / 'runs').iterdir()), [])
        self.assertEqual(list(self.state.glob('prepare-*')), [])
        self.assertFalse((self.state / 'latest-run').exists())
        self.launch.assert_not_called()
        with patch.object(OPERATOR.subprocess, 'check_output', return_value=b'a' * 64 + b'\n'):
            self.assertEqual(OPERATOR.start(args), 0)
        run = self.state / 'runs/run-000001'
        self.assertEqual((self.state / 'latest-run').read_text(), '1\n')
        self.assertEqual((run / 'tls/shared-key.hex').read_bytes(), b'a' * 64 + b'\n')
        launched = self.launch.call_args.args[0]
        self.assertEqual(launched[launched.index('--tls-shared-key-file') + 1], str(run / 'tls/shared-key.hex'))
        self.assertNotIn('--preflight', launched)
        self.assertNotIn('--provider-time-witness', launched)
        self.assertNotIn('--trial-llvmpipe-four-workers', launched)
        self.assertNotIn('--trial-independent-ship-receipts', launched)

    def assert_network_only_option(self, option, *extra_flags):
        network = ['run-operator.py', 'start-network', '--game', str(self.game),
                   '--bind', '192.0.2.1', '--port', '47110', '--advertise', 'test.example']
        with (patch.object(OPERATOR.sys, 'argv', [*network, option, *extra_flags]),
              patch.object(OPERATOR.subprocess, 'check_output', return_value=b'a' * 64 + b'\n')):
            self.assertEqual(OPERATOR.main(), 0)
        launched = self.launch.call_args.args[0]
        self.assertIn('--company-ship-positions', launched)
        for flag in (option, *extra_flags):
            self.assertEqual(launched.count(flag), 1)
            self.assertNotIn(flag, self.preflight.call_args.args[0])

        smoke = ['run-operator.py', 'start-smoke', '--game', str(self.game), option]
        with (patch.object(OPERATOR.sys, 'argv', smoke),
              redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit) as refused):
            OPERATOR.main()
        self.assertEqual(refused.exception.code, 2)
        self.assertIn(option, error.getvalue())
        self.launch.assert_called_once()
        return launched

    def test_independent_ship_receipts_only_on_network_and_forwarded_to_provider(self):
        launched = self.assert_network_only_option('--trial-independent-ship-receipts', '--trace-motion-transport')
        self.assertNotIn('--trial-provider-motion-wake', launched)

    def test_provider_motion_wake_is_an_explicit_network_option(self):
        launched = self.assert_network_only_option('--trial-provider-motion-wake')
        self.assertNotIn('--trace-motion-transport', launched)
        self.assertNotIn('--trial-independent-ship-receipts', launched)

    def test_time_witness_is_only_forwarded_when_requested(self):
        args = SimpleNamespace(action='start-smoke', game=self.game, provider_time_witness=True,
                               trial_llvmpipe_four_workers=True)
        self.assertEqual(OPERATOR.start(args), 0)
        self.assertEqual(self.launch.call_args.args[0].count('--provider-time-witness'), 1)
        self.assertIn('--provider-time-witness', self.preflight.call_args.args[0])
        self.assertIn('--trial-llvmpipe-four-workers', self.launch.call_args.args[0])

    def test_missing_world_after_real_launch_keeps_history_fenced(self):
        self.launch.return_value = 1
        self.assertEqual(OPERATOR.start(SimpleNamespace(action='start-smoke', game=self.game)), 1)
        self.assertEqual((self.state / 'latest-run').read_text(), '1\n')
        seed = self.state / 'source-seed'
        seed.mkdir(mode=0o700)
        with self.assertRaisesRegex(ValueError, 'run output missing'):
            self.choose(self.state / 'runs', seed, self.state / 'latest-run', Mock(), Mock(), Mock())
