"""Constrain a recovered server's stock renderer to Mesa software Vulkan."""
import re
import shutil
import subprocess
from pathlib import Path


# Size requested for the private display and provider profile. X4 can open a larger window.
PROVIDER_RENDER_SIZE = (640, 360)
TRIAL_WORKER_COUNTS = (4, 8)


def add_renderer_options(parser):
    """Keep rendering experiments local to the software Vulkan provider."""
    parser.add_argument('--trial-llvmpipe-no-raster', action='store_true',
                        help='ask Mesa to skip rasterization for an isolated server trial')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--trial-llvmpipe-workers', type=int, choices=TRIAL_WORKER_COUNTS,
                       help='override the Mesa rendering worker count only for server X4')
    group.add_argument('--trial-llvmpipe-four-workers', dest='trial_llvmpipe_workers',
                       action='store_const', const=4, help='alias for --trial-llvmpipe-workers 4')


def worker_setting(worker_count):
    if worker_count is None:
        return None
    if type(worker_count) is not int or worker_count not in TRIAL_WORKER_COUNTS:
        raise ValueError('unsupported trial llvmpipe worker count')
    return str(worker_count)


def renderer_environment(*, worker_count, no_raster):
    """Return overrides for the server X4 process tree, leaving preflight and parent unchanged."""
    if type(no_raster) is not bool:
        raise ValueError('invalid llvmpipe rasterization trial setting')
    overrides = {}
    threads = worker_setting(worker_count)
    if threads is not None:
        overrides['LP_NUM_THREADS'] = threads
    if no_raster:
        overrides['LP_NO_RAST'] = '1'
    return overrides


def display_namespace(hostname):
    """Select the same local X11 identity that was written to private Xauthority."""
    if not isinstance(hostname, str) or re.fullmatch(r'x4-private-[a-f0-9]{16}', hostname) is None:
        raise ValueError('invalid private X11 hostname')
    return ['--unshare-uts', '--hostname', hostname, '--unsetenv', 'XAUTHLOCALHOSTNAME']


def constrain(command, *, display, authorization, icd, display_hostname=None):
    """Keep Steam shared memory and mount only the chosen X11 pathname."""
    number = re.fullmatch(r':([0-9]+)(?:\.0)?', display)
    if number is None:
        raise ValueError('software Vulkan requires a local screen-zero X11 display')
    display_socket = Path('/tmp/.X11-unix') / ('X' + number[1])
    if not display_socket.is_socket():
        raise ValueError('private X11 socket unavailable')
    if not icd.is_absolute() or not icd.is_file():
        raise ValueError('absolute Mesa software Vulkan ICD required')
    icd = icd.resolve(strict=True)
    result = command.copy()
    devices = result.index('--dev-bind')
    result[devices:devices + 3] = ['--dev', '/dev', '--bind', '/dev/shm', '/dev/shm']
    lock = result.index('/tmp/EGOSOFT_X4.lock') - 2
    result[lock:lock] = [
        '--tmpfs', '/tmp', '--ro-bind', str(display_socket), str(display_socket),
        '--ro-bind', str(authorization), str(authorization),
    ]
    boundary = result.index('--')
    identity = [] if display_hostname is None else display_namespace(display_hostname)
    result[boundary:boundary] = [
        *identity, '--setenv', 'VK_DRIVER_FILES', str(icd), '--setenv', 'VK_ICD_FILENAMES', str(icd),
        '--setenv', 'SDL_VIDEODRIVER', 'x11',
    ]
    return result


def provider_command(command, *, display, authorization, icd, display_hostname, report,
                     worker_count=None, no_raster=False):
    """Verify the ordinary software namespace before adding the trial settings."""
    overrides = renderer_environment(worker_count=worker_count, no_raster=no_raster)
    command = constrain(command, display=display, authorization=authorization, icd=icd,
                        display_hostname=display_hostname)
    verify(command, report)
    boundary = command.index('--')
    settings = []
    for name, value in overrides.items():
        settings.extend(('--setenv', name, value))
    return [*command[:boundary], *settings, *command[boundary:]]


def verify(command, output=None, *, env=None):
    """Verify the game's namespace and optionally retain the full device report."""
    vulkaninfo = shutil.which('vulkaninfo')
    if vulkaninfo is None:
        raise ValueError('vulkaninfo required to verify software Vulkan')
    prefix = [] if command is None else command[:command.index('--') + 1]
    devices = subprocess.run(
        prefix + ['/usr/bin/find', '/dev', '-path', '/dev/shm', '-prune', '-o',
                  '-type', 'c', '-print', '-o', '-type', 'b', '-print'],
        capture_output=True, text=True, timeout=10, check=True, env=env)
    standard = {'/dev/full', '/dev/null', '/dev/random', '/dev/tty', '/dev/urandom', '/dev/zero',
                '/dev/pts/ptmx', '/dev/ptmx'}
    if set(devices.stdout.splitlines()) - standard:
        raise RuntimeError('unexpected device in software Vulkan namespace')
    result = subprocess.run(prefix + [vulkaninfo, '--summary'], capture_output=True,
                            text=True, timeout=45, env=env)
    if output is not None:
        output.write_text(result.stdout + result.stderr, encoding='utf-8')
    types = re.findall(r'^\s*deviceType\s*=\s*(\S+)\s*$', result.stdout, re.MULTILINE)
    if result.returncode or types != ['PHYSICAL_DEVICE_TYPE_CPU'] or 'llvmpipe' not in result.stdout:
        if output is not None:
            raise RuntimeError('Mesa software Vulkan verification failed; see ' + output.name)
        errors = result.stderr.strip().splitlines()
        detail = errors[-1][:400] if errors else f"expected Mesa llvmpipe, reported device types {types}"
        raise RuntimeError(f'Mesa software Vulkan verification failed (exit {result.returncode}): {detail}')
