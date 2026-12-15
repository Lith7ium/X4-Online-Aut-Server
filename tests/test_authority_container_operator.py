from contextlib import contextmanager, redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from authority.direct_join_security import derive_shared_key

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('container_operator', ROOT / 'tools/run_authority_container.py')
OPERATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(OPERATOR)


class ContainerOperatorTests(unittest.TestCase):
    def test_environment_requires_explicit_password_or_open_mode(self):
        endpoint = {'X4_PUBLIC_HOST': 'EXAMPLE.com', 'X4_PORT': '24444'}
        protected = OPERATOR.settings_from_env({**endpoint, 'X4_PASSWORD': 'é' * 64})
        self.assertEqual((protected.public_host, protected.port, protected.public_port), ('example.com', 24444, 24444))
        self.assertNotIn('é', repr(protected))
        open_settings = OPERATOR.settings_from_env({**endpoint, 'X4_ALLOW_OPEN': '1', 'X4_PUBLIC_PORT': '34444'})
        self.assertTrue(open_settings.open_server)
        self.assertEqual(open_settings.public_port, 34444)
        for credentials in ({}, {'X4_PASSWORD': ''}, {'X4_PASSWORD': 'é' * 65},
                            {'X4_ALLOW_OPEN': '1', 'X4_PASSWORD': 'bad'},
                            {'X4_ALLOW_OPEN': 'true'}, {'X4_PASSWORD': 'ok', 'X4_PUBLIC_PORT': '0'}):
            with self.subTest(keys=tuple(credentials)), self.assertRaises(ValueError):
                OPERATOR.settings_from_env({**endpoint, **credentials})

    def test_identity_survives_restart_and_password_change(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            with OPERATOR.state_lock(state):
                cert, key, fingerprint = OPERATOR.stable_identity(state)
                original = {path: hashlib.sha256(path.read_bytes()).digest() for path in (cert, key)}
                first = derive_shared_key('old password', fingerprint)
            with OPERATOR.state_lock(state):
                self.assertEqual(OPERATOR.stable_identity(state), (cert, key, fingerprint))
                self.assertTrue(all(hashlib.sha256(path.read_bytes()).digest() == original[path] for path in original))
                self.assertEqual(derive_shared_key('old password', fingerprint), first)
                self.assertNotEqual(derive_shared_key('changed password', fingerprint), first)

    def test_existing_world_cannot_silently_create_a_new_tls_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / '.local/state'
            runs = state / 'runs'
            runs.mkdir(parents=True, mode=0o700)
            state.chmod(0o700)
            source = root / '.local/history/run-000001/world'
            settings = OPERATOR.settings_from_env({
                'X4_PUBLIC_HOST': 'example.com', 'X4_PORT': '24444', 'X4_ALLOW_OPEN': '1',
            })
            with (patch.object(OPERATOR, 'RUNTIME', root),
                  patch.object(OPERATOR, 'next_run', return_value=(source, runs / 'run-000002')),
                  patch.object(OPERATOR.subprocess, 'run') as openssl,
                  patch.object(OPERATOR.subprocess, 'Popen') as launch,
                  patch.object(OPERATOR, 'reserve_run') as reserve):
                with self.assertRaisesRegex(ValueError, 'restore it before restarting'):
                    OPERATOR.run(settings)
            openssl.assert_not_called()
            launch.assert_not_called()
            reserve.assert_not_called()
            self.assertFalse((state / 'identity').exists())

    def test_preflight_before_reservation_and_optional_invitation(self):
        endpoint = {'X4_PUBLIC_HOST': 'example.com', 'X4_PORT': '24444', 'X4_PASSWORD': 'test password'}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / '.local/state'
            runs = state / 'runs'
            runs.mkdir(parents=True, mode=0o700)
            state.chmod(0o700)
            source = root / '.local/source'
            run = runs / 'run-000001'
            fingerprint = '0' * 64
            observations = []
            key_path = None
            expected_key = derive_shared_key(endpoint['X4_PASSWORD'], fingerprint)

            @contextmanager
            def foreground():
                def invoke(command):
                    nonlocal key_path
                    key_path = Path(command[command.index('--tls-shared-key-file') + 1])
                    self.assertEqual(key_path.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(bytes.fromhex(key_path.read_text()), expected_key)
                    self.assertNotIn(endpoint['X4_PASSWORD'], command)
                    self.assertNotIn(expected_key.hex(), command)
                    self.assertIn('--no-tls-connection-file', command)
                    observations.append('preflight' if '--preflight' in command else 'start')
                    return preflight if '--preflight' in command else 0
                yield invoke, lambda: False

            def reserve(parent, path):
                self.assertEqual((parent, path), (runs, run))
                observations.append('reserve')
                path.mkdir(mode=0o700)

            with (patch.object(OPERATOR, 'RUNTIME', root),
                  patch.object(OPERATOR, 'next_run', return_value=(source, run)),
                  patch.object(OPERATOR, 'stable_identity', return_value=(state/'cert', state/'key', fingerprint)),
                  patch.object(OPERATOR, 'reserve_run', side_effect=reserve),
                  patch.object(OPERATOR, 'stop_forwarder', foreground), redirect_stdout(io.StringIO()) as output):
                preflight = 7
                self.assertEqual(OPERATOR.run(OPERATOR.settings_from_env(endpoint)), 7)
                self.assertEqual(observations, ['preflight'])
                self.assertFalse(key_path.exists())
                self.assertFalse(run.exists())

                observations.clear()
                preflight = 0
                settings = OPERATOR.settings_from_env({**endpoint, 'X4_WRITE_INVITATION': '1'})
                self.assertEqual(OPERATOR.run(settings), 0)
                self.assertEqual(observations, ['preflight', 'reserve', 'start'])
                self.assertFalse(key_path.exists())
                invitation = run / 'invitation-v2.json'
                self.assertEqual(invitation.stat().st_mode & 0o777, 0o600)
                self.assertEqual(json.loads(invitation.read_text()), {
                    'version': 2, 'server_host': 'example.com', 'server_port': 24444,
                    'server_fingerprint': fingerprint, 'shared_key': expected_key.hex(),
                })
                self.assertNotIn(expected_key.hex(), output.getvalue())
                self.assertNotIn(endpoint['X4_PASSWORD'], output.getvalue())
