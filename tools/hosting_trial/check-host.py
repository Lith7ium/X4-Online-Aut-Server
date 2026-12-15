#!/usr/bin/env python3
"""Check an extracted X4 hosting kit's Linux dependencies before installing X4."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile


def identify_executable(executable):
    """Report a build fingerprint without loading the game or querying a store."""
    if not executable.is_file():
        raise ValueError('supply the path to the installed native X4 executable')
    with executable.open('rb') as stream:
        header = stream.read(64)
        if (len(header) != 64 or header[:7] != b'\x7fELF\x02\x01\x01'
                or int.from_bytes(header[16:18], 'little') not in (2, 3)
                or int.from_bytes(header[18:20], 'little') != 62):
            raise ValueError('expected a 64-bit little-endian x86-64 ELF executable')
        stream.seek(0)
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    version = None
    version_file = executable.parent / 'version.dat'
    if version_file.is_file():
        with version_file.open('rb') as stream:
            value = stream.read(33)
        if len(value) <= 32 and value.strip().isdigit():
            version = value.strip().decode('ascii')
    return {'executable_format': 'ELF64 x86-64', 'executable_sha256': digest,
            'version_dat': version}


def check(kit, game):
    if sys.platform != 'linux' or platform.machine() != 'x86_64' or os.geteuid() == 0:
        raise ValueError('run as the unprivileged x86-64 Linux hosting user')
    runtime = kit.resolve() / 'x4-authority-test-server'
    if not (runtime / 'src/native/net.c').is_file():
        raise ValueError('supply the extracted kit directory containing x4-authority-test-server')
    sys.path[:0] = [str(runtime / 'tools/dev'), str(runtime / 'src')]
    from authority_provider_net_module import read_prebuilt
    from authority_provider_server import check_preflight, private_display
    from authority_sector_pair_transfer_live import compile_net
    from authority_software_vulkan import display_namespace, verify
    import linux_gate_live as native

    prebuilt = read_prebuilt(runtime)
    names = ('Xvfb', 'xauth', 'xdpyinfo', 'bwrap', 'vulkaninfo', 'openssl')
    if prebuilt is None:
        names += ('cc',)
    executables = {name: shutil.which(name) for name in names}
    missing = [name for name, path in executables.items() if path is None]
    if missing:
        raise ValueError('missing tools on PATH: ' + ', '.join(missing))

    icd = native.lavapipe_icd()
    if icd is None:
        raise ValueError('missing 64-bit Mesa lavapipe Vulkan driver')
    with tempfile.TemporaryDirectory(prefix='x4-host-check-') as scratch:
        output = Path(scratch)
        if prebuilt is None:
            print('Checking the C compiler and libc with the packaged network module.', flush=True)
            compile_net(executables['cc'], output / 'net.so')
        else:
            print('Verified the packaged provider UDP module and source SHA-256.', flush=True)
        print('Checking private X11 and Bubblewrap as the hosting user.', flush=True)
        with private_display(executables['Xvfb'], executables['xauth'], executables['xdpyinfo']) as (
                display, authorization, hostname):
            socket = Path('/tmp/.X11-unix') / ('X' + display[1:])
            # The probe gets its own devices and writable /tmp. Only its X11
            # socket and cookie are mounted into that temporary directory.
            namespace = [
                executables['bwrap'], '--die-with-parent', '--ro-bind', '/', '/',
                '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp',
                '--ro-bind', str(socket), str(socket),
                '--ro-bind', str(authorization), str(authorization),
                *display_namespace(hostname), '--clearenv', '--setenv', 'HOME', '/tmp',
                '--setenv', 'DISPLAY', display, '--setenv', 'XAUTHORITY', str(authorization),
                '--setenv', 'VK_DRIVER_FILES', str(icd), '--setenv', 'VK_ICD_FILENAMES', str(icd),
                '--',
            ]
            print('Checking the Vulkan devices visible inside the probe.', flush=True)
            log = output / 'vulkan.log'
            try:
                verify(namespace, log)
            except RuntimeError as error:
                if not log.is_file():
                    raise
                details = [line.strip() for line in log.read_text(errors='replace').splitlines()
                           if any(word in line for word in ('ERROR', 'deviceType', 'deviceName'))]
                detail = ' / '.join(details[:4])[:400] or 'vulkaninfo failed to identify Mesa llvmpipe'
                raise RuntimeError(f'CPU renderer check failed: {detail}') from error
    print('Host infrastructure passed: private X11, Bubblewrap, CPU-only Mesa Vulkan and provider UDP.', flush=True)
    if game is not None:
        executable = game / 'X4'
        if not executable.is_file() or not os.access(executable, os.X_OK):
            raise ValueError('the game directory must contain the executable Linux X4')
        installation = check_preflight(game)
        distribution = installation['distribution']
        print(f"Verified pinned Linux X4 {distribution.upper()} build {installation['build']} "
              f"(version {installation['version']}, SHA-256 {installation['executable_sha256']}).")
        if distribution == 'steam':
            print('Native Steam process verified for this account.')
    print('A licensed native X4 startup and an external pilot connection still need separate tests.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kit', nargs='?', type=Path, default=Path.cwd(),
                        help='extracted directory containing x4-authority-test-server (default: current directory)')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--game', type=Path, help='also check a supported native Steam or GOG X4 installation')
    modes.add_argument('--identify-x4', type=Path, metavar='EXECUTABLE',
                       help='only report the installed executable fingerprint and version.dat; no hosting kit required')
    args = parser.parse_args()
    if sys.version_info < (3, 11):
        parser.error('Python 3.11 or newer is required')
    sys.dont_write_bytecode = True
    try:
        if args.identify_x4 is not None:
            print(json.dumps(identify_executable(args.identify_x4), indent=2))
        else:
            check(args.kit, args.game)
    except subprocess.CalledProcessError as error:
        detail = error.stderr or b''
        if isinstance(detail, bytes):
            detail = detail.decode(errors='replace')
        print(f'Host check failed: {Path(error.cmd[0]).name} exited with code '
              f'{error.returncode}. {detail.strip()[:400]}', file=sys.stderr)
        return 1
    except (OSError, ValueError, ImportError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'Host check failed: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
