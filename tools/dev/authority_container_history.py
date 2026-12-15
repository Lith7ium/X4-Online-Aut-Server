"""Validate provider history and reserve consecutive runs under an operator lock."""
import json
import os
from pathlib import Path
import re
import tempfile

# The supervisor adds the unpacked provider's src directory for direct launches.
import authority_recovered_loopback_server as supervisor
import authority_portable_seed as portable
from authority.checkpoints import CheckpointStore

CURSOR = 'latest-run'
PROFILE = Path('case/home/.config/EgoSoft/X4/45841')
CHECKPOINT = re.compile(r'checkpoint-[a-f0-9]{32}')
DIGEST = re.compile(r'[a-f0-9]{64}')


def _directory(path):
    if path.is_symlink() or not path.is_dir():
        raise ValueError(f'run history directory missing or unsafe: {path}')


def _history(runs, cursor):
    _directory(runs)
    history = sorted(runs.iterdir())
    try:
        recorded = supervisor.read_evidence(cursor, 16)
    except FileNotFoundError:
        if history:
            raise ValueError('run cursor missing with existing runs') from None
    else:
        if recorded != f'{len(history)}\n'.encode('ascii'):
            raise ValueError('run cursor and history differ')
    for sequence, run in enumerate(history, start=1):
        if run.name != f'run-{sequence:06d}':
            raise ValueError('ambiguous run history')
        _directory(run)
    if len(history) >= 999999:
        raise ValueError('provider run counter exhausted')
    return history


def _finished_result(world):
    _directory(world)
    try:
        result = json.loads(supervisor.read_evidence(world / 'result.json', 1 << 20),
                            object_pairs_hook=supervisor._pairs, parse_constant=supervisor._reject_constant)
    except (OSError, ValueError, RecursionError) as error:
        raise ValueError('run has no valid finished result') from error
    if (type(result) is not dict or type(result.get('supervisor_version')) is not int
            or result['supervisor_version'] != 1 or result.get('success') is not True
            or result.get('final_world_state') != 'paused'
            or result.get('owned_processes_remaining') != []
            or 'cleanup_error' in result or 'cleanup_errors' in result
            or not {'final_checkpoint_id', 'final_checkpoint_sha256'} <= result.keys()):
        raise ValueError('run did not close cleanly')
    return result


def next_run(initial_source: Path, writable_runs: Path, readonly_runs: Path) -> tuple[Path, Path]:
    """Return a verified source and next run under the caller's exclusive lock."""
    for directory in (initial_source, writable_runs, readonly_runs):
        _directory(directory)
    if not readonly_runs.samefile(writable_runs):
        raise ValueError('read-only history does not match the writable runs directory')
    if any(not os.statvfs(path).f_flag & os.ST_RDONLY for path in (initial_source, readonly_runs)):
        raise ValueError('base source and history must be mounted read-only')
    history = _history(readonly_runs, writable_runs.parent / CURSOR)
    checkpoint = portable.verify(initial_source)
    return _select_successor(initial_source, checkpoint, history, writable_runs)


def _select_successor(initial_source, checkpoint, history, writable_runs):
    """Follow a validated directory sequence, including clean runs with no join."""
    source = initial_source
    for run in history:
        world = run / 'world'
        try:
            result = _finished_result(world)
            if (result.get('source_checkpoint_id'), result.get('source_sha256')) != (
                    checkpoint.checkpoint_id, checkpoint.sha256):
                raise ValueError('source checkpoint differs from the previous confirmed world')
            directory = world / 'checkpoints'
            _directory(directory)
            final_id, final_digest = result['final_checkpoint_id'], result['final_checkpoint_sha256']
            if final_id is None and final_digest is None:
                if any(directory.iterdir()):
                    raise ValueError('unconfirmed checkpoint files')
                continue
            if (not isinstance(final_id, str) or not CHECKPOINT.fullmatch(final_id)
                    or not isinstance(final_digest, str) or not DIGEST.fullmatch(final_digest)):
                raise ValueError('invalid final checkpoint identity')
            store = CheckpointStore(directory)
            checkpoint = store.latest_marked_confirmed()
            if (checkpoint.checkpoint_id, checkpoint.sha256) != (final_id, final_digest):
                raise ValueError('confirmed checkpoint differs from the result')
            supervisor.verify_previous_source(store, checkpoint, world / PROFILE,
                                              require_registry_snapshot=True, require_saved_marker=True)
            source = world
        except (OSError, ValueError, RecursionError) as error:
            raise ValueError(f'{run.name}: {error}. Preserve the run and recover before restarting.') from error
    return source, writable_runs / f'run-{len(history) + 1:06d}'


def native_successor(initial_source, writable_runs):
    """Check a native supervisor seed and the history under the caller's exclusive lock."""
    cursor = writable_runs.parent / CURSOR
    if writable_runs.is_symlink() or writable_runs.exists():
        history = _history(writable_runs, cursor)
    elif cursor.exists() or cursor.is_symlink():
        raise ValueError('recorded provider history missing')
    else:
        history = []
    _directory(initial_source)
    store = CheckpointStore(initial_source / 'checkpoints')
    checkpoint = store.latest_marked_confirmed()
    supervisor.verify_previous_source(store, checkpoint, initial_source / PROFILE,
                                      require_registry_snapshot=True, require_saved_marker=True)
    return _select_successor(initial_source, checkpoint, history, writable_runs)


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def reserve_run(writable_runs: Path, run: Path):
    """Durably reserve the verified path just before launching the provider."""
    cursor = writable_runs.parent / CURSOR
    sequence = len(_history(writable_runs, cursor)) + 1
    if run != writable_runs / f'run-{sequence:06d}':
        raise ValueError('run reservation does not match the next history entry')
    run.mkdir(mode=0o700)
    _sync_directory(writable_runs)
    with tempfile.NamedTemporaryFile(mode='w', encoding='ascii', dir=cursor.parent,
                                     prefix='.latest-run-', delete=False) as pending:
        temp = Path(pending.name)
        try:
            pending.write(f'{sequence}\n')
            pending.flush()
            os.fsync(pending.fileno())
            temp.replace(cursor)
            _sync_directory(cursor.parent)
        finally:
            temp.unlink(missing_ok=True)
