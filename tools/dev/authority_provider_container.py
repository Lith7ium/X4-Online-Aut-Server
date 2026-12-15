"""Use an already isolated OCI container for one native GOG provider."""
import os
from pathlib import Path
import re
import shutil
import stat

import authority_software_vulkan as software
import linux_gate_live as live
import linux_snapshot_capture as snapshot


def mounts():
    for line in Path('/proc/self/mountinfo').read_text().splitlines():
        details, filesystem = line.split(' - ', 1)
        fields = details.split()
        name = re.sub(r'\\([0-7]{3})', lambda match: chr(int(match.group(1), 8)), fields[4])
        yield Path(name), set(fields[5].split(',')), filesystem.split()[0]


def require_readonly(path, label):
    path = path.resolve(strict=True)
    if not os.statvfs(path).f_flag & os.ST_RDONLY or any(
            mount.is_relative_to(path) and 'ro' not in options for mount, options, _ in mounts()):
        raise ValueError(f'container {label} must be mounted read-only')
    return path


def verify_provider(game, installation, prebuilt):
    if installation['distribution'] != 'gog' or prebuilt is None:
        raise ValueError('container provider requires pinned GOG X4 and the prebuilt UDP module')

    status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines())
    if (os.geteuid() == 0 or status['NoNewPrivs'].strip() != '1' or
            int(status['CapEff'], 16) != 0):
        raise ValueError('container provider requires a nonroot OCI user with no capabilities and no-new-privileges')
    if not (Path('/.dockerenv').exists() or Path('/run/.containerenv').exists()):
        raise ValueError('container provider requires a Docker or Podman container')
    mount_table = tuple(mounts())
    if not any(path == Path('/tmp') and filesystem == 'tmpfs' and
               {'rw', 'nodev', 'nosuid'} <= options for path, options, filesystem in mount_table):
        raise ValueError('container provider requires a private writable nodev,nosuid /tmp tmpfs')
    if any(path.is_relative_to(Path('/tmp/.X11-unix')) for path, _, _ in mount_table):
        raise ValueError('container provider cannot use an externally mounted X11 socket')
    if os.path.lexists('/dev/dri') or os.environ.get('LD_PRELOAD'):
        raise ValueError('container provider requires no GPU devices or LD_PRELOAD')
    if not os.statvfs('/').f_flag & os.ST_RDONLY:
        raise ValueError('container provider requires a read-only container root filesystem')
    require_readonly(game, 'GOG installation')


def renderer_env(display, auth, icd):
    if re.fullmatch(r':[0-9]+', display) is None:
        raise ValueError('container provider requires the private local Xvfb socket')
    socket = (Path('/tmp/.X11-unix') / ('X' + display[1:])).lstat()
    if not stat.S_ISSOCK(socket.st_mode) or socket.st_uid != os.geteuid():
        raise ValueError('container provider requires the owned local Xvfb socket')
    info = auth.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError('container Xauthority must be a private regular file')
    icd = str(icd.resolve(strict=True))
    return {'DISPLAY': display, 'XAUTHORITY': str(auth), 'SDL_VIDEODRIVER': 'x11',
            'VK_DRIVER_FILES': icd, 'VK_ICD_FILENAMES': icd}


def verify_rendering(display, auth, icd, report=None):
    env = renderer_env(display, auth, icd)
    software.verify(None, report, env={'PATH': '/usr/bin:/bin', 'HOME': '/tmp', **env})
    return env


def private_game(case, game, executable_sha256):
    view = case / 'game'
    for entry in game.iterdir():
        if entry.name in ('extensions', 'X4'):
            continue
        if not entry.resolve(strict=True).is_relative_to(game):
            raise ValueError(f'container GOG game entry escapes installation: {entry.name}')
        (view / entry.name).symlink_to(entry)
    (view / 'extensions').symlink_to(case / 'extensions', target_is_directory=True)
    executable = view / 'X4'
    installed_executable = (game / 'X4').resolve(strict=True)
    if not installed_executable.is_relative_to(game):
        raise ValueError('container X4 executable escapes the read-only installation')
    with installed_executable.open('rb') as source, executable.open('xb') as target:
        shutil.copyfileobj(source, target)
    executable.chmod(0o500)
    if live.sha(executable) != executable_sha256:
        raise ValueError('private container X4 executable differs from the verified installation')
    return view


def protect_files(files):
    for path in files:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
            raise ValueError('container protected input must be an owned regular file')
        path.chmod(0o400)


def verify_protected(files):
    for path, digest in files.items():
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or
                stat.S_IMODE(info.st_mode) != 0o400 or live.sha(path) != digest):
            raise ValueError('container protected input changed')


def prepare_command(case, game, installation, display, auth, icd, username, seed, report, *,
                    worker_count=None, no_raster=False):
    overrides = software.renderer_environment(worker_count=worker_count, no_raster=no_raster)
    render = verify_rendering(display, auth, icd, report)
    view = private_game(case, game, installation['executable_sha256'])
    env, program = snapshot.launch_parts(case, display, auth, username, seed, steam=False)
    env.update(render)
    env.update(overrides)
    command = ['/usr/bin/env', '-i', '-C', str(view),
               *(f'{name}={value}' for name, value in env.items()), *program]
    return command, view
