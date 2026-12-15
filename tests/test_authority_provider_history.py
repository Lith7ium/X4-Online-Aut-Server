"""Exercise native world selection independently of a running X4 process."""
from contextlib import nullcontext, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools/dev'))
import authority_provider_server as provider


class NativeProviderHistoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        local = root / '.local'
        self.seed = local / 'seed' / 'checkpoints'
        self.seed.mkdir(parents=True)
        self.state = local / 'private-world'
        self.state.mkdir(mode=0o700)
        self.args = SimpleNamespace(world_directory=self.state, store=self.seed, preflight=False)
        self.runs = self.state / 'runs'
        self.first = self.runs / 'run-000001' / 'world'
        self.initial = self.checkpoint('1')
        self.saved = self.checkpoint('2')
        self.enterContext(patch.object(provider.supervisor.load, 'REPO', root))
        self.stores = self.enterContext(patch.object(provider.history, 'CheckpointStore'))
        self.stores.return_value.latest_marked_confirmed.side_effect = self.current_checkpoint
        self.verify_source = self.enterContext(patch.object(provider.supervisor, 'verify_previous_source'))

    @staticmethod
    def checkpoint(digit):
        return SimpleNamespace(checkpoint_id='checkpoint-' + digit * 32, sha256=digit * 64, marker='a' * 32)

    def current_checkpoint(self):
        directory = self.stores.call_args.args[0]
        return self.initial if directory == self.seed else self.saved

    def finish(self, world, source, final=None):
        (world / 'checkpoints').mkdir(parents=True)
        result = dict(supervisor_version=1, success=True, final_world_state='paused',
                      owned_processes_remaining=[], source_checkpoint_id=source.checkpoint_id,
                      source_sha256=source.sha256, final_checkpoint_id=final.checkpoint_id if final else None,
                      final_checkpoint_sha256=final.sha256 if final else None)
        (world / 'result.json').write_text(json.dumps(result), encoding='utf-8')

    def test_preflight_leaves_no_reservation_and_run_keeps_exclusive_lock(self):
        self.args.preflight = True
        with provider.provider_paths(self.args) as paths:
            self.assertEqual(paths, (self.seed, self.first))
        self.assertEqual(list(self.state.iterdir()), [])
        self.args.preflight = False
        with provider.provider_paths(self.args) as paths:
            self.assertEqual(paths, (self.seed, self.first))
            self.assertTrue(self.first.parent.is_dir())
            self.assertFalse(self.first.exists())
            with self.assertRaisesRegex(ValueError, 'another provider'), provider.provider_paths(self.args):
                self.fail('second provider must not enter')
        with self.assertRaisesRegex(ValueError, 'run-000001'), provider.provider_paths(self.args):
            self.fail('empty reservation is not a clean shutdown')

    def test_restart_uses_latest_confirmed_world_even_after_an_empty_run(self):
        with provider.provider_paths(self.args) as (_, world):
            self.finish(world, self.initial, self.saved)
        with provider.provider_paths(self.args) as (store, world):
            self.assertEqual((store, world), (self.first / 'checkpoints', self.runs / 'run-000002' / 'world'))
            self.finish(world, self.saved)
        with provider.provider_paths(self.args) as (store, world):
            self.assertEqual((store, world), (self.first / 'checkpoints', self.runs / 'run-000003' / 'world'))
        self.verify_source.assert_called_with(self.stores.return_value, self.saved,
                                              self.first / provider.history.PROFILE,
                                              require_registry_snapshot=True, require_saved_marker=True)

    def test_rejects_mutated_source_unconfirmed_tail_and_lost_history(self):
        with provider.provider_paths(self.args) as (_, world):
            self.finish(world, self.initial, self.saved)
        self.initial = self.checkpoint('3')
        with self.assertRaisesRegex(ValueError, 'source checkpoint differs'), provider.provider_paths(self.args):
            self.fail('changed seed')
        self.initial = self.checkpoint('1')
        self.saved = self.checkpoint('4')
        with self.assertRaisesRegex(ValueError, 'differs from the result'), provider.provider_paths(self.args):
            self.fail('changed tail')
        self.runs.rename(self.state.parent / 'removed')
        with self.assertRaisesRegex(ValueError, 'history missing'), provider.provider_paths(self.args):
            self.fail('missing history')
        self.assertFalse(self.runs.exists())

    def test_invalid_marker_cannot_reserve_a_run(self):
        self.verify_source.side_effect = ValueError('marker mismatch')
        with self.assertRaisesRegex(ValueError, 'marker mismatch'), provider.provider_paths(self.args):
            self.fail('bad seed')
        self.verify_source.assert_called_once_with(self.stores.return_value, self.initial,
                                                   self.seed.parent / provider.history.PROFILE,
                                                   require_registry_snapshot=True, require_saved_marker=True)
        self.assertEqual(list(self.state.iterdir()), [])

    def test_unsafe_storage_is_rejected_before_selecting_a_checkpoint(self):
        alias = self.state.parent / 'alias'
        alias.symlink_to(self.state, target_is_directory=True)
        self.state.chmod(0o755)
        for directory in (alias, self.state, self.seed.parent, self.seed, self.state.parent.parent):
            self.args.world_directory = directory
            with self.subTest(directory=directory), self.assertRaises(ValueError), provider.provider_paths(self.args):
                self.fail('unsafe state directory')
        self.state.chmod(0o700)
        (self.state / 'other-game').touch()
        self.args.world_directory = self.state
        with self.assertRaisesRegex(ValueError, 'dedicated'), provider.provider_paths(self.args):
            self.fail('unrelated state')
        self.stores.assert_not_called()

    def test_cli_passes_fresh_world_path_and_requires_saved_registry(self):
        args = ['--game', '/private/game', '--store', str(self.seed), '--world-directory', str(self.state)]
        for extra in ([], ['--persistent', '--container-runtime'], ['--persistent', '--registry-status'],
                      ['--persistent', '--out', '/private/out']):
            with self.subTest(extra=extra), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                provider.main([*args, *extra])
        with (patch.object(provider.shutil, 'which', side_effect=lambda name: name),
              patch.object(provider, 'lavapipe_icd', return_value=Path(__file__)),
              patch.object(provider, 'private_display', return_value=nullcontext((':99', 'auth', 'private'))),
              patch.object(provider, '_display_environment', return_value=nullcontext()),
              patch.object(provider.supervisor, 'main', return_value=0) as start):
            self.assertEqual(provider.main([*args, '--persistent']), 0)
        command = start.call_args.args[0]
        self.assertIn('--require-registry-snapshot', command)
        self.assertEqual(command[command.index('--store') + 1], str(self.seed))
        self.assertEqual(command[command.index('--out') + 1], str(self.first))
