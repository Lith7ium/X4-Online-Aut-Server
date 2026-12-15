#!/usr/bin/env python3
"""Start a private X4 authority server and preserve its confirmed world chain."""
import argparse
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile

KIT = Path(__file__).resolve().parent
RUNTIME = KIT / 'x4-authority-test-server'
STATE = RUNTIME / '.local' / '4np-operator'
SEED = KIT / 'seed/base-four-fighters-seed.zip'
SEED_SHA = '2139fdb7ba217f8fb9cf8d8739be018c69c26c3474d8f8a86751a4a8c4143f47'
SEED_ID = 'checkpoint-4184bc8dbb414f188d96b7e7caf08918'
SEED_SAVE_SHA = '88f9f8ffba964a1da47761dac1a1ddd6e319ecd0d3d3d5b5afca813bc76d1f19'
RUN_NAME = re.compile(r'run-[0-9]{6}')
SHA = re.compile(r'[a-f0-9]{64}')
CHECKPOINT = re.compile(r'checkpoint-[a-f0-9]{32}')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    require(path.is_dir() and not path.is_symlink() and info.st_uid == os.geteuid()
            and info.st_mode & 0o077 == 0, f'owner-only directory required: {path}')


def result_at(run):
    world = run / 'world'
    require(world.is_dir() and not world.is_symlink(), f'run output missing or unsafe: {run.name}')
    result_path = world / 'result.json'
    require(result_path.is_file() and not result_path.is_symlink(),
            f'run has no finished result: {run.name}. Preserve it and recover before restarting.')
    with result_path.open('rb') as stream:
        raw = stream.read((1 << 20) + 1)
    require(len(raw) <= 1 << 20, f'result is too large: {run.name}')
    result = json.loads(raw)
    require(isinstance(result, dict) and result.get('success') is True
            and result.get('final_world_state') == 'paused' and result.get('owned_processes_remaining') == []
            and 'cleanup_error' not in result and 'cleanup_errors' not in result,
            f'run did not close cleanly: {run.name}. Preserve it and recover before restarting.')
    return result


def confirmed_source(runs, seed_dir, cursor, portable, supervisor, store_class):
    history = sorted(runs.iterdir())
    if cursor.exists() or cursor.is_symlink():
        require(cursor.is_file() and not cursor.is_symlink() and cursor.stat().st_size <= 16,
                'invalid run cursor. Preserve the existing world before recovery.')
        require(cursor.read_text() == f'{len(history)}\n',
                'run cursor and history differ. Restore the original state from backup.')
    else:
        require(not history, 'run cursor missing with existing runs. Restore the original state from backup.')
    if not seed_dir.exists():
        require(not history, 'seed source absent with existing runs. Restore the original state from backup.')
        with SEED.open('rb') as stream:
            require(hashlib.file_digest(stream, 'sha256').hexdigest() == SEED_SHA, 'bundled seed hash differs')
        portable.restore(SEED, seed_dir)
    private_directory(seed_dir)
    candidate = seed_dir
    expected = SEED_ID, SEED_SAVE_SHA
    for number, run in enumerate(history, start=1):
        require(run.name == f'run-{number:06d}' and RUN_NAME.fullmatch(run.name) and run.is_dir()
                and not run.is_symlink(), 'ambiguous run history. Preserve it and recover before restarting.')
        result = result_at(run)
        require((result.get('source_checkpoint_id'), result.get('source_sha256')) == expected,
                f'world history diverges at {run.name}. Preserve it and recover before restarting.')
        checkpoint, digest = result.get('final_checkpoint_id'), result.get('final_checkpoint_sha256')
        if checkpoint is None and digest is None:
            checkpoints = run / 'world/checkpoints'
            require(checkpoints.is_dir() and not checkpoints.is_symlink() and not any(checkpoints.iterdir()),
                    f'unconfirmed checkpoint files in {run.name}. Preserve them and recover before restarting.')
        else:
            require(isinstance(checkpoint, str) and CHECKPOINT.fullmatch(checkpoint)
                    and isinstance(digest, str) and SHA.fullmatch(digest),
                    f'invalid final checkpoint in {run.name}')
            candidate = run / 'world'
            expected = checkpoint, digest
    if candidate == seed_dir:
        checkpoint = portable.verify(candidate)
    else:
        store = store_class(candidate / 'checkpoints')
        checkpoint = store.latest_marked_confirmed()
        supervisor.verify_previous_source(store, checkpoint,
                                          candidate / 'case/home/.config/EgoSoft/X4/45841',
                                          require_registry_snapshot=True)
    require((checkpoint.checkpoint_id, checkpoint.sha256) == expected, 'latest confirmed checkpoint differs')
    return candidate, expected[0], len(history) + 1


def prepare_tls(tls):
    private_directory(tls)
    key, cert, shared = (tls / name for name in ('server-key.pem', 'server-cert.pem', 'shared-key.hex'))
    subprocess.run(['openssl', 'req', '-new', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '7',
                    '-subj', '/CN=X4-Authority-Private', '-keyout', str(key), '-out', str(cert)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    with shared.open('xb') as stream:
        stream.write(subprocess.check_output(['openssl', 'rand', '-hex', '32']))


def network_args(args, tls):
    flags = ['--company-ship-positions', '--tls-bind', args.bind, '--tls-port', str(args.port),
             '--tls-advertise', args.advertise, '--tls-certificate', str(tls / 'server-cert.pem'),
             '--tls-private-key', str(tls / 'server-key.pem'), '--tls-shared-key-file', str(tls / 'shared-key.hex')]
    if args.advertise_port is not None:
        flags.extend(['--tls-advertise-port', str(args.advertise_port)])
    if getattr(args, 'trace_motion_transport', False):
        flags.append('--trace-motion-transport')
    if getattr(args, 'trial_provider_motion_wake', False):
        flags.append('--trial-provider-motion-wake')
    if getattr(args, 'trial_independent_ship_receipts', False):
        flags.append('--trial-independent-ship-receipts')
    if args.flight_and_combat:
        flags.extend(['--radar-contact-trial', '--flight-trail-trial', '--company-combat',
                      '--trial-ordered-gun-hits', '--company-pvp-shield-burst'])
    if getattr(args, 'trial_shield_preview', False):
        flags.append('--trial-shield-preview')
    return flags


def foreground(command):
    child = None
    requested = False

    def request_stop(_signum, _frame):
        nonlocal requested
        if not requested:
            requested = True
            if child is not None and child.poll() is None:
                child.send_signal(signal.SIGTERM)

    handlers = {sig: signal.signal(sig, request_stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        if requested:
            return 130
        child = subprocess.Popen(command, cwd=RUNTIME, start_new_session=True)
        if requested and child.poll() is None:
            child.send_signal(signal.SIGTERM)
        return child.wait()
    finally:
        for sig, previous in handlers.items():
            signal.signal(sig, previous)


def start(args):
    os.umask(0o077)
    require(sys.platform == 'linux' and os.geteuid() != 0, 'use an unprivileged Linux user')
    require(RUNTIME.is_dir() and not RUNTIME.is_symlink(), 'missing extracted x4-authority-test-server directory')
    game = Path(args.game).resolve(strict=True)
    require((game / 'X4').is_file(), 'installed Linux X4 executable missing')
    launcher = RUNTIME / 'tools/run_authority_server.sh'
    require(launcher.is_file(), 'provider launcher missing')
    sys.path[:0] = [str(RUNTIME / 'src'), str(RUNTIME / 'tools/dev')]
    import authority_portable_seed as portable
    import authority_recovered_loopback_server as supervisor
    from authority.checkpoints import CheckpointStore

    private_directory(STATE.parent)
    private_directory(STATE)
    lock = os.open(STATE / 'operator.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock, 'rb+') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        runs = STATE / 'runs'
        private_directory(runs)
        cursor = STATE / 'latest-run'
        source, checkpoint, sequence = confirmed_source(runs, STATE / 'source-seed', cursor,
                                                       portable, supervisor, CheckpointStore)
        require(sequence <= 999999, 'operator run counter exhausted')
        run = runs / f'run-{sequence:06d}'
        command = [str(launcher), '--game', str(game), '--store', str(source / 'checkpoints'),
                   '--out', str(run / 'world'), '--timeout', '1800', '--base-game-only',
                   '--require-registry-snapshot', '--persistent']
        if getattr(args, 'trial_llvmpipe_four_workers', False):
            command.append('--trial-llvmpipe-four-workers')
        if getattr(args, 'provider_time_witness', False):
            command.append('--provider-time-witness')
        preflight = subprocess.run([*command, '--preflight'], cwd=RUNTIME)
        if preflight.returncode != 0:
            return preflight.returncode
        if args.action == 'start-network':
            with tempfile.TemporaryDirectory(prefix='prepare-', dir=STATE) as scratch:
                prepared = Path(scratch) / 'tls'
                prepare_tls(prepared)
                run.mkdir(mode=0o700)
                prepared.rename(run / 'tls')
            command.extend(network_args(args, run / 'tls'))
        else:
            run.mkdir(mode=0o700)
        pending_cursor = run / 'latest-run.pending'
        with pending_cursor.open('x') as stream:
            stream.write(f'{sequence}\n')
            stream.flush()
            os.fsync(stream.fileno())
        pending_cursor.replace(cursor)
        print(f'Source checkpoint: {checkpoint}\nPrivate output: {run / "world"}', flush=True)
        return foreground(command)


def valid_port(value):
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError('port must be between 1 and 65535')
    return port


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest='action', required=True)
    for name in ('start-smoke', 'start-network'):
        action = actions.add_parser(name, allow_abbrev=False)
        action.add_argument('--game', required=True, help='installed pinned Linux X4 directory')
        action.add_argument('--trial-llvmpipe-four-workers', action='store_true',
                            help='limit Mesa software Vulkan to four rendering workers for provider X4')
        action.add_argument('--provider-time-witness', action='store_true',
                            help='log paired server X4 game and host-monotonic times while unpaused')
        if name == 'start-network':
            action.add_argument('--bind', required=True, type=lambda value: str(ipaddress.IPv4Address(value)))
            action.add_argument('--port', required=True, type=valid_port)
            action.add_argument('--advertise', required=True, help='reachable IPv4 address or DNS name')
            action.add_argument('--advertise-port', type=valid_port)
            action.add_argument('--trace-motion-transport', action='store_true',
                                help='include movement relay timing in the private network test result')
            action.add_argument('--trial-provider-motion-wake', action='store_true',
                                help='process incoming pilot movement before the next control tick')
            action.add_argument('--trial-independent-ship-receipts', action='store_true',
                                help='negotiate up to three independent ship receipts per Company motion viewer')
            action.add_argument('--trial-shield-preview', action='store_true',
                                help='enable cockpit shield preview with the protected PvP trial')
            action.add_argument('--flight-and-combat', action='store_true',
                                help='enable the paired flight, radar and PvP shield-burst trials')
    args = parser.parse_args()
    if args.action == 'start-network':
        if args.trial_shield_preview and not args.flight_and_combat:
            parser.error('--trial-shield-preview requires --flight-and-combat')
        advertise = args.advertise.lower().rstrip('.')
        if (not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?', advertise)
                or advertise in ('localhost', '0.0.0.0') or advertise.startswith('127.')):
            parser.error('--advertise requires a client-reachable IPv4 address or DNS name')
    try:
        return start(args)
    except BlockingIOError:
        print('Provider operator already holds the run lock.', file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'Operator stopped: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
