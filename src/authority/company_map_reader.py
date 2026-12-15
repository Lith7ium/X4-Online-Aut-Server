"""Incremental, read-only discovery feed from one owned provider X4 log.

The provider must keep the profile private, bind a fresh nonce per process
and poll from its running owner loop. Log correlation is not authentication.
Discoveries are additions for this run, not a census of surviving stations.
"""
import os
from pathlib import Path
import re
import stat
from time import monotonic

from .load_observations import MAX_LOG

_TOKEN = re.compile(r'[a-f0-9]{32}')
_STAMP = re.compile(rb'\[=ERROR=\] [0-9]+(?:\.[0-9]+)? ')
_ROW = re.compile(rb'([1-9][0-9]{0,3})\|([A-Za-z0-9_]{1,128}),(?:-,-|([A-Z]{3}-[0-9]{3}),([A-Za-z0-9_]{1,128}))')
_LIMIT = 4096
_CHUNK = 65536


class CompanyMapReader:
    """Return a cached immutable tuple of (sector, code, station macro) rows."""

    def __init__(self, path, *, epoch, nonce):
        if not all(type(t) is str and _TOKEN.fullmatch(t) for t in (epoch, nonce)) or epoch == nonce:
            raise ValueError('distinct map nonce and registry epoch required')
        self._path = Path(path)
        self._tag = f'[X4LAN] AUTH_COMPANY_MAP {nonce}|'.encode('ascii')
        self._epoch = epoch.encode('ascii') + b'|'
        self._identity = None
        self._offset = self._last_size = 0
        self._tail = b''
        self._next_poll = 0
        self._seen = set()
        self._rows = ()
        self.error = None

    def poll(self):
        """Read at most 64 KiB every 250 ms. A fault freezes the last good batch."""
        now = monotonic()
        if self.error is not None or now < self._next_poll:
            return self._rows
        self._next_poll = now + .25
        try:
            self._consume(self._read())
        except (OSError, ValueError) as error:
            self.error = str(error)
        return self._rows

    def _read(self):
        flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
        try:
            fd = os.open(self._path, flags)
        except FileNotFoundError:
            if self._identity is None:
                return b''
            raise
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or not self._last_size <= info.st_size <= MAX_LOG
                    or self._identity is not None and not os.path.samestat(info, self._identity)):
                raise ValueError('map log replaced, truncated or too large')
            if self._identity is not None and info.st_size == self._last_size and (
                    info.st_mtime_ns != self._identity.st_mtime_ns or info.st_ctime_ns != self._identity.st_ctime_ns):
                raise ValueError('map log changed without appending')
            size = min(_CHUNK, info.st_size - self._offset)
            data = os.pread(fd, size, self._offset) if size else b''
            after = self._path.lstat()
            if (len(data) != size or not os.path.samestat(after, info)
                    or not info.st_size <= after.st_size <= MAX_LOG):
                raise ValueError('map log changed while reading')
            self._identity, self._last_size = after, after.st_size
            self._offset += size
            return data
        finally:
            os.close(fd)

    def _consume(self, data):
        if not data:
            return
        *lines, self._tail = (self._tail + data).split(b'\n')
        if len(self._tail) > _CHUNK:
            raise ValueError('map log line too long')
        additions = {}
        for line in lines:
            if len(line) > _CHUNK:
                raise ValueError('map log line too long')
            if self._tag not in line:
                continue
            stamp, _, body = line.removesuffix(b'\r').partition(self._tag)
            if not _STAMP.fullmatch(stamp) or not body.startswith(self._epoch):
                raise ValueError('invalid map source or registry')
            message = body[len(self._epoch):]
            if message == b'STOP':
                raise ValueError('provider map reader stopped')
            match = _ROW.fullmatch(message)
            number = len(self._rows) + len(additions) + 1
            if not match or number > _LIMIT or int(match[1]) != number:
                raise ValueError('invalid or out-of-order discovery')
            row = tuple(value.decode('ascii') for value in match.groups(b'-')[1:])
            if row in self._seen or row in additions:
                raise ValueError('duplicate discovery')
            additions[row] = None
        if additions:
            self._seen.update(additions)
            self._rows = tuple(sorted(self._seen))
