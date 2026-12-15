"""Give the Linux player a private game lock while retaining one X11 display."""
from pathlib import Path
import os
import re
import shutil
import subprocess

_LOCK = '/tmp/EGOSOFT_X4.lock'


def record_launcher_returncode(launcher, result, *, error=None):
    """Record the supervisor's status and return it for close classification when applicable."""
    may_confirm_close = True
    if error is None:
        status = launcher.poll()
    elif isinstance(error, RuntimeError) and error.args in (('owned_x4_disappeared',), ('owned_launcher_stopped',)):
        # X4 can disappear briefly before the namespace supervisor returns.
        try:
            status = launcher.wait(timeout=.25)
        except subprocess.TimeoutExpired:
            return None
    else:
        # Discovery may have already observed launcher exit. Preserve its
        # status without treating unrelated failures as a normal game close.
        status = launcher.returncode
        may_confirm_close = False
    if type(status) is int:
        result['launcher_returncode'] = status
        if may_confirm_close:
            return status
    return None


def interactive_player_command(command):
    """Keep focus changes and audio local to the interactive multiplayer client."""
    split = command.index('--')
    if '--clearenv' not in command[:split]:
        raise ValueError('unexpected Linux game namespace')
    # The snapshot harness deliberately mutes unattended captures. Let the
    # player's SDL and OpenAL choose their real backends inside the namespace.
    options = ['--unsetenv', 'SDL_AUDIODRIVER', '--unsetenv', 'ALSOFT_DRIVERS',
               '--setenv', 'SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS', '0']
    # bwrap already mounts /run read-only. Point libpulse at just the user's
    # socket, keeping X4's XDG_RUNTIME_DIR, bus and profile private.
    pulse = Path('/run/user') / str(os.getuid()) / 'pulse/native'
    if pulse.is_socket():
        options += ['--setenv', 'PULSE_SERVER', f'unix:{pulse}']
    return [*command[:split], *options, *command[split:]]


def command_with_private_session_bus(command):
    """Keep the player's session bus inside its namespace and child lifetime."""
    split = command.index('--')
    if '--clearenv' not in command[:split] or split == len(command) - 1:
        raise ValueError('unexpected Linux game namespace')
    runner = shutil.which('/usr/bin/dbus-run-session')
    daemon = shutil.which('/usr/bin/dbus-daemon')
    if runner is None or daemon is None:
        # Preserve the existing isolated launch on systems without the private bus tools.
        return command
    return [*command[:split + 1], runner, f'--dbus-daemon={daemon}', '--', *command[split + 1:]]


def command_with_private_lock(command, *, display, authorization):
    """Mount the case's lock at the engine path in this private /tmp only."""
    number = re.fullmatch(r':([0-9]+)(?:\.[0-9]+)?', display)
    if number is None:
        raise ValueError('local_x11_display_required')
    socket = Path('/tmp/.X11-unix') / ('X' + number[1])
    if not socket.is_socket():
        raise ValueError('local_x11_socket_unavailable')
    args = list(command)
    # Place /tmp before the case mounts, including when the checkout is in /tmp.
    root = args.index('--ro-bind')
    if args[root:root + 3] != ['--ro-bind', '/', '/']:
        raise ValueError('unexpected Linux game namespace')
    position = root + 3
    args[position:position] = ['--tmpfs', '/tmp', '--ro-bind', str(socket), str(socket)]
    if authorization.is_relative_to('/tmp'):
        args[position + 5:position + 5] = ['--ro-bind', str(authorization), str(authorization)]
    namespace = args[:args.index('--')]
    if namespace.count(_LOCK) != 1 or namespace[namespace.index(_LOCK) - 2] != '--bind':
        raise ValueError('unexpected Linux game lock')
    return args
