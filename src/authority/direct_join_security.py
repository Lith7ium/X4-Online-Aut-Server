"""Common endpoint, trust and key handling for the existing V2 join."""
from contextlib import closing
import hashlib
import ipaddress
import os
from pathlib import Path
import re
import sqlite3
import stat

from .experimental_tls_tunnel import _client_context, _close_writer, _open_client_stream

MAX_PASSWORD_BYTES = 128
_LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')
_FINGERPRINT = re.compile(r'[0-9a-f]{64}')
_CREATE_PINS = (
    'CREATE TABLE IF NOT EXISTS trusted_hosts ('
    'host TEXT NOT NULL, port INTEGER NOT NULL, fingerprint TEXT NOT NULL, PRIMARY KEY (host, port))'
)
_SELECT_PIN = 'SELECT fingerprint FROM trusted_hosts WHERE host = ? AND port = ?'


class PinChangedError(ValueError):
    """The stored pin differs from the one involved in the user's confirmation."""


def normalize_endpoint(host, port):
    """Return one canonical TLS endpoint for dialing and pin storage."""
    if type(host) is not str or len(host) > 253:
        raise ValueError('invalid server host')
    if type(port) is str and re.fullmatch(r'[0-9]{1,5}', port.strip()):
        port = int(port)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('invalid server port')
    host = host.strip()
    address = host[1:-1] if host.startswith('[') and host.endswith(']') and ':' in host else host
    if '%' in address:
        raise ValueError('invalid server host')
    try:
        value = ipaddress.ip_address(address)
    except ValueError:
        pass
    else:
        if value.is_unspecified or value.is_multicast:
            raise ValueError('invalid server host')
        return str(value), port
    try:
        hostname = host.removesuffix('.').encode('idna').decode('ascii').lower()
    except UnicodeError:
        raise ValueError('invalid server host') from None
    labels = hostname.split('.')
    if (len(hostname) > 253 or not all(_LABEL.fullmatch(label) for label in labels) or
            all(re.fullmatch(r'[0-9]+|0x[0-9a-f]+', label) for label in labels)):
        raise ValueError('invalid server host')
    return hostname, port


def _fingerprint_bytes(fingerprint):
    if type(fingerprint) is not str or _FINGERPRINT.fullmatch(fingerprint) is None:
        raise ValueError('invalid server certificate fingerprint')
    return bytes.fromhex(fingerprint)


async def probe_certificate(host, port):
    """Read the offered leaf before trust is established. Send no join credentials."""
    host, port = normalize_endpoint(host, port)
    _, writer = await _open_client_stream(host, port, _client_context())
    try:
        der = writer.get_extra_info('ssl_object').getpeercert(binary_form=True)
        if not der:
            raise ValueError('server returned no TLS certificate')
        return hashlib.sha256(der).hexdigest()
    finally:
        await _close_writer(writer)


def password_bytes(password):
    if type(password) is not str or not password or len(password) > MAX_PASSWORD_BYTES:
        raise ValueError('server password is required and must fit the input limit')
    try:
        secret = password.encode('utf-8')
    except UnicodeError:
        raise ValueError('invalid server password text') from None
    if len(secret) > MAX_PASSWORD_BYTES:
        raise ValueError('server password exceeds 128 UTF-8 bytes')
    return secret


def derive_shared_key(password, fingerprint, *, open_server=False):
    """Produce the 32-byte V2 tunnel key from a nonempty password or an explicit open mode."""
    digest = _fingerprint_bytes(fingerprint)
    if type(open_server) is not bool:
        raise ValueError('invalid open-server mode')
    if open_server:
        if password not in (None, ''):
            raise ValueError('open-server mode cannot use a password')
        label = b'X4 authority direct join open v1\0'
        secret = b''
    else:
        secret = password_bytes(password)
        label = b'X4 authority direct join password v1\0'
    return hashlib.scrypt(secret, salt=label + digest, n=2**15, r=8, p=3,
                          maxmem=64 * 1024 * 1024, dklen=32)


def _check_store(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('trusted hosts store must be a regular file')
    if os.name == 'posix' and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
        raise ValueError('trusted hosts store must be owner-only')
    return True


def _stored_pin(database, endpoint):
    row = database.execute(_SELECT_PIN, endpoint).fetchone()
    if row is None:
        return None
    _fingerprint_bytes(row[0])
    return row[0]


def load_trusted_pin(path, host, port):
    """Return a previously confirmed leaf pin, without creating an entry."""
    endpoint = normalize_endpoint(host, port)
    path = Path(path).absolute()
    if not _check_store(path):
        return None
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as database:
            return _stored_pin(database, endpoint)
    except sqlite3.DatabaseError:
        raise ValueError('could not read trusted hosts store') from None


def confirm_trusted_pin(path, host, port, fingerprint, *, expected_previous):
    """Record an explicit user confirmation against the pin shown in the UI."""
    endpoint = normalize_endpoint(host, port)
    _fingerprint_bytes(fingerprint)
    if expected_previous is not None:
        _fingerprint_bytes(expected_previous)
    path = Path(path).absolute()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not _check_store(path):
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            _check_store(path)
    try:
        with closing(sqlite3.connect(path)) as database, database:
            database.execute('BEGIN IMMEDIATE')
            database.execute(_CREATE_PINS)
            if _stored_pin(database, endpoint) != expected_previous:
                raise PinChangedError('stored server fingerprint changed since confirmation')
            database.execute(
                'INSERT INTO trusted_hosts (host, port, fingerprint) VALUES (?, ?, ?) '
                'ON CONFLICT (host, port) DO UPDATE SET fingerprint = excluded.fingerprint',
                (*endpoint, fingerprint))
    except sqlite3.DatabaseError:
        raise ValueError('could not save trusted hosts store') from None
