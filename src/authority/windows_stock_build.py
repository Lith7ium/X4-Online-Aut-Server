"""Verify the opt-in Steam executable used by stock Windows authority clients."""
import hashlib
import os
from pathlib import Path


STOCK_STEAM_BUILD = '27093066'
STOCK_X4_EXE_SIZE = 55_413_280
STOCK_X4_EXE_SHA256 = '747d79777ff60cea1b426be565d139acb1483a6e8ae0f2b1b28d9f3b47bda5cd'


class WindowsExecutableMismatch(ValueError):
    """The executable cannot be verified against the selected Windows build."""


def verify_stock_steam_build(game_directory, build):
    if build != STOCK_STEAM_BUILD:
        raise WindowsExecutableMismatch('unsupported stock Steam build')
    try:
        with (Path(game_directory) / 'X4.exe').open('rb') as image:
            size = os.fstat(image.fileno()).st_size
            if size != STOCK_X4_EXE_SIZE:
                raise WindowsExecutableMismatch(
                    f'X4.exe size does not match stock Steam build {build}: '
                    f'found {size} bytes, expected {STOCK_X4_EXE_SIZE}')
            digest = hashlib.file_digest(image, 'sha256').hexdigest()
    except OSError:
        raise WindowsExecutableMismatch(f'Could not read X4.exe for stock Steam build {build}.') from None
    if digest != STOCK_X4_EXE_SHA256:
        raise WindowsExecutableMismatch(f'X4.exe SHA-256 does not match stock Steam build {build}: {digest}')
    return digest
