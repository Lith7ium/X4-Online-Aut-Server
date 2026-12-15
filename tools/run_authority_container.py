#!/usr/bin/env python3
"""Start one private, persistent GOG authority world in an OCI container."""
from contextlib import contextmanager
from dataclasses import dataclass, field
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import ssl
import stat
import subprocess
import sys
import tempfile

RUNTIME = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RUNTIME / 'src'), str(RUNTIME / 'tools/dev')]
from authority.direct_join_security import derive_shared_key, normalize_endpoint, password_bytes
from authority.experimental_tls_tunnel import create_server_context
from authority_container_history import next_run, reserve_run

GAME = Path('/game')


@dataclass(frozen=True)
class Settings:
    port: int
    public_host: str
    public_port: int
    password: str | None = field(repr=False)
    open_server: bool
    write_invitation: bool


def enabled(environment, name):
    value = environment.get(name, '0')
    if value not in ('0', '1'):
        raise ValueError(f'{name} must be 0 or 1')
    return value == '1'


def settings_from_env(environment):
    host, port = normalize_endpoint(environment.get('X4_PUBLIC_HOST'), environment.get('X4_PORT'))
    if ':' in host:
        raise ValueError('X4_PUBLIC_HOST must be an IPv4 address or DNS hostname')
    _, public_port = normalize_endpoint(host, environment.get('X4_PUBLIC_PORT', port))
    password = environment.get('X4_PASSWORD')
    open_server = enabled(environment, 'X4_ALLOW_OPEN')
    if open_server == (password is not None):
        raise ValueError('set either X4_PASSWORD or X4_ALLOW_OPEN=1')
    if not open_server:
        password_bytes(password)
    return Settings(port, host, public_port, password, open_server, enabled(environment, 'X4_WRITE_INVITATION'))


def private(path, *, directory=False):
    info = path.lstat()
    correct_kind = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not correct_kind or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError(f'owner-only operator state required at {path.name}')


@contextmanager
def state_lock(state):
    private(state, directory=True)
    path = state / 'operator.lock'
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        private(path)
        if not os.path.samestat(path.lstat(), os.fstat(fd)):
            raise ValueError('operator lock changed while opening')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def stable_identity(state, *, allow_create=True):
    identity = state / 'identity'
    if not identity.exists() and not identity.is_symlink():
        if not allow_create:
            raise ValueError('world TLS identity is missing; restore it before restarting')
        with tempfile.TemporaryDirectory(prefix='.identity-', dir=state) as directory:
            generated = Path(directory)
            subprocess.run(['openssl', 'req', '-new', '-x509', '-newkey', 'rsa:2048', '-nodes',
                            '-days', '3650', '-subj', '/CN=X4-Authority',
                            '-keyout', str(generated / 'server-key.pem'),
                            '-out', str(generated / 'server-cert.pem')],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=True, timeout=30)
            for name in ('server-cert.pem', 'server-key.pem'):
                path = generated / name
                path.chmod(0o600)
                sync(path)
            sync(generated)
            generated.rename(identity)
            sync(state)
    private(identity, directory=True)
    certificate, key = identity / 'server-cert.pem', identity / 'server-key.pem'
    private(certificate)
    private(key)
    pem = certificate.read_text(encoding='ascii')
    fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
    create_server_context(certificate, key, password='')
    return certificate, key, fingerprint


@contextmanager
def stop_forwarder():
    child = None
    stopped = False

    def request_stop(_number, _frame):
        nonlocal stopped
        if not stopped:
            stopped = True
            if child is not None and child.poll() is None:
                child.send_signal(signal.SIGTERM)

    def invoke(command):
        nonlocal child
        if stopped:
            return 130
        child = subprocess.Popen(command, cwd=RUNTIME, start_new_session=True)
        if stopped and child.poll() is None:
            child.send_signal(signal.SIGTERM)
        return child.wait()

    previous = {number: signal.signal(number, request_stop) for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield invoke, lambda: stopped
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def private_write(path, text):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w', encoding='ascii') as stream:
        stream.write(text)


def run(settings):
    local = RUNTIME / '.local'
    state = local / 'state'
    runs = state / 'runs'
    with stop_forwarder() as (invoke, stopped), state_lock(state):
        private(runs, directory=True)
        source, run_path = next_run(local / 'source', runs, local / 'history')
        certificate, private_key, fingerprint = stable_identity(
            state, allow_create=run_path.name == 'run-000001')
        shared_key = derive_shared_key(settings.password, fingerprint, open_server=settings.open_server)
        with tempfile.TemporaryDirectory(prefix='x4-operator-key-', dir='/tmp') as scratch:
            shared = Path(scratch) / 'shared-key.hex'
            private_write(shared, shared_key.hex() + '\n')
            command = [
                str(RUNTIME / 'tools/run_authority_server.sh'), '--container-runtime', '--base-game-only',
                '--require-registry-snapshot', '--company-ship-positions', '--persistent',
                '--game', str(GAME), '--store', str(source / 'checkpoints'), '--out', str(run_path / 'world'),
                '--tls-bind', '0.0.0.0', '--tls-port', str(settings.port),
                '--tls-advertise', settings.public_host, '--tls-advertise-port', str(settings.public_port),
                '--tls-certificate', str(certificate), '--tls-private-key', str(private_key),
                '--tls-shared-key-file', str(shared), '--no-tls-connection-file',
            ]
            status = invoke([*command, '--preflight'])
            if status or stopped():
                return status or 130
            reserve_run(runs, run_path)
            if settings.write_invitation:
                invite = {
                    'version': 2, 'server_host': settings.public_host, 'server_port': settings.public_port,
                    'server_fingerprint': fingerprint, 'shared_key': shared_key.hex(),
                }
                private_write(run_path / 'invitation-v2.json', json.dumps(invite) + '\n')
            print(f'X4 server {settings.public_host}:{settings.public_port}', flush=True)
            print(f'TLS certificate SHA-256 {fingerprint}', flush=True)
            return invoke(command)


def main():
    os.umask(0o077)
    if sys.platform != 'linux' or os.geteuid() == 0:
        print('Run as an unprivileged Linux OCI user.', file=sys.stderr)
        return 2
    environment = dict(os.environ)
    os.environ.pop('X4_PASSWORD', None)
    try:
        return run(settings_from_env(environment))
    except BlockingIOError:
        print('Container operator state is already in use.', file=sys.stderr)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'Container operator failed: {error}', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
