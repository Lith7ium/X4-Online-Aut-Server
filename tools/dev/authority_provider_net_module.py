"""Read the optional Linux provider UDP build sealed by its package manifest."""
import hashlib
import json
import os
import re
import shutil
import stat


def read_regular(path, limit):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError(f'invalid native UDP build file: {path.name}')
        body = stream.read(limit + 1)
        if len(body) > limit:
            raise ValueError(f'native UDP build file is too large: {path.name}')
        return body


def unique_fields(fields):
    result = dict(fields)
    if len(result) != len(fields):
        raise ValueError('duplicate field in native UDP build manifest')
    return result


def read_prebuilt(root, *, require_compiler_if_missing=False):
    """Return verified module bytes and their manifest, or None for a source-only kit.

    The optional runtime files are native/x4lan_net.so and its sibling
    x4lan_net.build.json. The build manifest records module_sha256 and the
    source_sha256 of src/native/net.c. Both files belong to the trusted kit.
    """
    native = root / 'native'
    module = native / 'x4lan_net.so'
    manifest = native / 'x4lan_net.build.json'
    if native.is_symlink():
        raise ValueError('native UDP build directory must not be a symlink')
    present = [os.path.lexists(path) for path in (module, manifest)]
    if not any(present):
        if require_compiler_if_missing and shutil.which('cc') is None:
            raise ValueError('source-only provider needs cc on PATH or a provider build with the prebuilt UDP module')
        return None
    if not all(present):
        raise ValueError('prebuilt native UDP requires both x4lan_net.so and x4lan_net.build.json')

    metadata = json.loads(read_regular(manifest, 4096), object_pairs_hook=unique_fields)
    if (type(metadata) is not dict or set(metadata) != {'module_sha256', 'source_sha256'} or
            any(not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest)
                for digest in metadata.values())):
        raise ValueError('invalid native UDP build manifest')
    module_body = read_regular(module, 2 * 1024 * 1024)
    if hashlib.sha256(module_body).hexdigest() != metadata['module_sha256']:
        raise ValueError('native UDP module SHA-256 differs from its manifest')
    if (len(module_body) < 64 or module_body[:7] != b'\x7fELF\x02\x01\x01' or
            module_body[16:20] != b'\x03\x00\x3e\x00'):
        raise ValueError('native UDP module must be a Linux x86-64 ELF shared object')
    source = read_regular(root / 'src/native/net.c', 2 * 1024 * 1024)
    if hashlib.sha256(source).hexdigest() != metadata['source_sha256']:
        raise ValueError('native UDP source SHA-256 differs from its build manifest')
    return module_body, metadata
