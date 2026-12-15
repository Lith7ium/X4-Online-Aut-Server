import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tools/dev')]
import authority_container_history as history


class ContainerHistoryTests(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        root = Path(state.name)
        self.seed = root / 'source'
        self.runs = root / 'runs'
        self.seed.mkdir()
        self.runs.mkdir()
        self.base = self.checkpoint('a', 'b')
        self.final = self.checkpoint('c', 'd')
        for target, name, value in (
            (history.portable, 'verify', self.base),
            (history.supervisor, 'verify_previous_source', None),
            (history.os, 'statvfs', SimpleNamespace(f_flag=os.ST_RDONLY)),
        ):
            mock = patch.object(target, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    @staticmethod
    def checkpoint(name, digest):
        return SimpleNamespace(checkpoint_id='checkpoint-' + name * 32, sha256=digest * 64, marker='marker')

    def next_run(self):
        return history.next_run(self.seed, self.runs, self.runs)

    def complete_run(self, source, final=None):
        _, run = self.next_run()
        history.reserve_run(self.runs, run)
        world = run / 'world'
        (world / 'checkpoints').mkdir(parents=True)
        result = dict(supervisor_version=1, success=True, final_world_state='paused',
                      owned_processes_remaining=[], source_checkpoint_id=source.checkpoint_id,
                      source_sha256=source.sha256, final_checkpoint_id=final.checkpoint_id if final else None,
                      final_checkpoint_sha256=final.sha256 if final else None)
        (world / 'result.json').write_text(json.dumps(result), encoding='utf-8')
        return world

    def test_selects_confirmed_source_across_clean_no_join(self):
        self.assertEqual(self.next_run(), (self.seed, self.runs / 'run-000001'))
        world = self.complete_run(self.base, self.final)
        with patch.object(history, 'CheckpointStore') as store:
            store.return_value.latest_marked_confirmed.return_value = self.final
            self.assertEqual(self.next_run(), (world, self.runs / 'run-000002'))
            self.complete_run(self.final)
            self.assertEqual(self.next_run(), (world, self.runs / 'run-000003'))
            history.supervisor.verify_previous_source.assert_called_with(
                store.return_value, self.final, world / history.PROFILE,
                require_registry_snapshot=True, require_saved_marker=True)

    def test_refuses_unfinished_run_and_missing_tail(self):
        _, run = self.next_run()
        history.reserve_run(self.runs, run)
        with self.assertRaisesRegex(ValueError, 'run-000001'):
            self.next_run()
        run.rmdir()
        with self.assertRaisesRegex(ValueError, 'cursor and history differ'):
            self.next_run()

    def test_refuses_different_mount_and_writable_history(self):
        with self.assertRaisesRegex(ValueError, 'does not match'):
            history.next_run(self.seed, self.runs, self.seed)
        with patch.object(history.os, 'statvfs', return_value=SimpleNamespace(f_flag=0)):
            with self.assertRaisesRegex(ValueError, 'mounted read-only'):
                self.next_run()

    def test_refuses_broken_source_chain_and_nonempty_no_join_store(self):
        world = self.complete_run(self.final)
        with self.assertRaisesRegex(ValueError, 'source checkpoint differs'):
            self.next_run()
        result_path = world / 'result.json'
        result = json.loads(result_path.read_text(encoding='utf-8'))
        result.update(source_checkpoint_id=self.base.checkpoint_id, source_sha256=self.base.sha256)
        result_path.write_text(json.dumps(result), encoding='utf-8')
        (world / 'checkpoints' / 'CURRENT').touch()
        with self.assertRaisesRegex(ValueError, 'unconfirmed checkpoint files'):
            self.next_run()


if __name__ == '__main__':
    unittest.main()
