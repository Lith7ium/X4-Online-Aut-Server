"""Capture one checked prefix of a growing, private X4 diagnostic log."""
import errno
import hashlib
import os
from pathlib import Path
import stat


class PrefixCaptureError(ValueError):
    """A fixed-size prefix or its file identity could not be verified."""

    def __init__(self, reason, detail):
        super().__init__('engine log: ' + detail)
        self.reason = reason


def _digest_prefix(contents, previous):
    digest = hashlib.sha256()
    if previous is None:
        digest.update(contents)
    else:
        old_size, old_digest = previous[1:]
        view = memoryview(contents)
        digest.update(view[:old_size])
        if digest.digest() != old_digest:
            raise PrefixCaptureError('log_prior_prefix_changed', 'previously observed prefix changed')
        digest.update(view[old_size:])
    return digest.digest()


def _retain_contents(contents, previous):
    if previous is None:
        return contents
    _, size, old_contents = previous
    if not contents.startswith(old_contents):
        raise PrefixCaptureError('log_prior_prefix_changed', 'previously observed prefix changed')
    return old_contents if len(contents) == size else contents


def capture(path, previous, limit):
    """Return checked bytes, a continuity token with their hash, and whether the reader caught up."""
    return _capture(path, previous, limit, _digest_prefix)


def capture_contents(path, previous, limit):
    """Return (file identity, size, bytes) for readers already retaining the verified bytes."""
    captured = _capture(path, previous, limit, _retain_contents)
    if captured is not None:
        return captured[1]


def _capture(path, previous, limit, verify_prefix):
    """Read the initial prefix twice, checking continuity and path identity.

    An append can proceed while reading. The caller receives only the prefix
    visible at the first stat and must poll again if the file has grown. This
    samples file identity and contents; it cannot exclude adversarial ABA edits.
    """
    path = Path(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except FileNotFoundError:
        if previous is None:
            return None
        raise PrefixCaptureError('log_disappeared', 'previously observed file disappeared') from None
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise PrefixCaptureError('log_symlink', 'symlink cannot be opened') from error
        raise OSError('engine log: cannot open evidence file') from error
    try:
        before = os.fstat(fd)
        identity = (before.st_dev, before.st_ino)
        size = before.st_size
        if not stat.S_ISREG(before.st_mode):
            raise PrefixCaptureError('log_not_regular', 'invalid file')
        if size > limit:
            raise PrefixCaptureError('log_size_limit', 'size bound exceeded')
        if previous is not None:
            if identity != previous[0]:
                raise PrefixCaptureError('log_replaced', 'file replaced or truncated')
            if size < previous[1]:
                raise PrefixCaptureError('log_truncated', 'file replaced or truncated')

        def prefix_chunks():
            os.lseek(fd, 0, os.SEEK_SET)
            remaining = size
            while remaining:
                part = os.read(fd, min(1 << 20, remaining))
                if not part:
                    raise PrefixCaptureError('log_short_read', 'file truncated during capture')
                remaining -= len(part)
                yield part

        first = b''.join(prefix_chunks())
        middle = os.fstat(fd)
        if not size <= middle.st_size <= limit:
            reason = 'log_truncated' if middle.st_size < size else 'log_size_limit'
            raise PrefixCaptureError(reason, 'size changed outside capture bounds')
        offset = 0
        matching = True
        for part in prefix_chunks():
            if not first.startswith(part, offset):
                matching = False
            offset += len(part)
        after = os.fstat(fd)
        if after.st_size < middle.st_size:
            raise PrefixCaptureError('log_truncated', 'file shrank during capture')
        if not matching:
            raise PrefixCaptureError('log_prefix_mismatch', 'captured prefix changed')
        continuity = verify_prefix(first, previous)
        try:
            current = path.lstat()
        except FileNotFoundError:
            raise PrefixCaptureError('log_disappeared', 'file disappeared during capture') from None
        if (not stat.S_ISREG(current.st_mode) or
                (current.st_dev, current.st_ino) != identity):
            raise PrefixCaptureError('log_replaced', 'file replaced during capture')
        if current.st_size < after.st_size:
            raise PrefixCaptureError('log_truncated', 'file shrank during capture')
        if max(after.st_size, current.st_size) > limit:
            raise PrefixCaptureError('log_size_limit', 'size bound exceeded')
        snapshot = (identity, size, continuity)
        caught_up = middle.st_size == after.st_size == current.st_size == size
        return first, snapshot, caught_up
    except OSError as error:
        raise OSError('engine log: cannot capture evidence file') from error
    finally:
        os.close(fd)
