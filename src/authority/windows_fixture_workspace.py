"""Private, disposable filesystem workspace for an opt-in Windows X4 fixture.

``view_directory`` is a new private container. The linked game view lives at
``view_directory / 'game'`` so its hardlinked files never receive ACL edits.
The run directory and profile are also new and retained after close. This
class does not start X4, remove profiles/views, or prevent a malicious local
process from racing path checks. Its checks are sampled observations for an
isolated workstation, not an atomic filesystem transaction.

ACL setup uses ``icacls`` on owned empty roots (without /T); the Windows
command syntax is documented at:
https://learn.microsoft.com/windows-server/administration/windows-commands/icacls
The preflight process inventory uses tasklist CSV:
https://learn.microsoft.com/windows-server/administration/windows-commands/tasklist
"""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time

from authority.file_fingerprints import fingerprint
from authority.client_seat_overlay import COMPANY_COCKPIT_HEALTH_MD
from authority.company_radar_contact_scene import radar_contact_action_template, render_radar_contact_action
from authority.windows_stock_build import WindowsExecutableMismatch, verify_stock_steam_build
from lockstep.launcher import game, profile, steam


PROFILE_ID = profile.CAPTURE_PROFILE
MAX_LOG_BYTES = 8 << 20
_EXTENSION_ID = 'x4_lan_lab'
_MENU_EXTENSION_ID = 'x4_authority_multiplayer_menu'
_MENU_DESCRIPTOR = Path('ui/session_descriptor.lua')
_MENU_HEALTH = Path('md/company_cockpit_health.xml')
_MENU_RADAR_PLACEMENT = Path('md/company_radar_contact_action.xml')
_MENU_COCKPIT_CROSSING = Path('md/company_cockpit_crossing.xml')
_HEALTH_LEASE = b'__COCKPIT_HEALTH_LEASE__'
_COCKPIT_CROSSING_NONCE = b'__COCKPIT_CROSSING_NONCE__'
_SAVE_NAME = 'save_009.xml.gz'
_SID = re.compile(r'S-1-(?:[0-9]+-){1,14}[0-9]+\Z', re.IGNORECASE)


def verify_windows_executable(game_directory, stock_steam_build=None):
    """Check the selected stock build or use the legacy launcher's exact pin."""
    if stock_steam_build is not None:
        return verify_stock_steam_build(game_directory, stock_steam_build)
    try:
        game.verify_exe(game_directory)
    except SystemExit:
        executable = game_directory / 'X4.exe'
        try:
            with executable.open('rb') as stream:
                size = os.fstat(stream.fileno()).st_size
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            installed = f'The installed X4.exe is {size} bytes with SHA-256 {digest}.'
        except OSError:
            installed = 'Could not read the installed executable size and SHA-256.'
        raise WindowsExecutableMismatch(
            'This kit requires the pinned Windows X4.exe from Steam build 23660954. '
            'The X4 9.00 version label alone is insufficient. '
            f'{installed} Ask the test organizer for a kit verified with your installed build.'
        ) from None
    return game.EXE_SHA256


def _is_windows():
    return sys.platform == 'win32'


def _active_steam_account_id():
    """Read Steam's active local account ID under the current Windows user."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, steam.KEY) as key:
            account_id, value_type = winreg.QueryValueEx(key, 'ActiveUser')
    except FileNotFoundError:
        return None
    if value_type == winreg.REG_DWORD and type(account_id) is int and 0 < account_id <= 0xffffffff:
        return account_id
    return None


def _ordinary(path, *, directory):
    """Return a like-for-like lstat fingerprint for an ordinary path."""
    info = Path(path).lstat()
    expected = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not expected:
        raise ValueError('ordinary directory or file required')
    if os.name == 'nt':
        attributes = getattr(info, 'st_file_attributes', None)
        if type(attributes) is not int or attributes < 0 or attributes & 0x400:
            raise ValueError('Windows reparse point not permitted')
    return fingerprint(info)


def _directory_identity(path):
    _ordinary(path, directory=True)
    info = Path(path).lstat()
    if type(info.st_ino) is not int or info.st_ino == 0:
        raise ValueError('directory identity unavailable')
    return info.st_dev, info.st_ino


def _file_identity(info):
    if type(info.st_ino) is not int or info.st_ino == 0:
        raise ValueError('file identity unavailable')
    return info.st_dev, info.st_ino


def _read_small_file(path, *, maximum=1 << 20):
    before = Path(path).lstat()
    _ordinary(path, directory=False)
    if before.st_size > maximum:
        raise ValueError('workspace settings file exceeds its bound')
    with Path(path).open('rb') as source:
        data = source.read(maximum + 1)
    after = Path(path).lstat()
    _ordinary(path, directory=False)
    if (len(data) != before.st_size or len(data) > maximum or
            fingerprint(before) != fingerprint(after)):
        raise RuntimeError('workspace settings changed while reading')
    return data


def _directory_pins(paths):
    pins = {}
    for path in paths:
        for directory in (Path(path), *Path(path).parents):
            if directory not in pins:
                pins[directory] = _directory_identity(directory)
    return pins


def _exists(path):
    try:
        Path(path).lstat()
        return True
    except FileNotFoundError:
        return False


def _directory_chain(path):
    """Check existing ancestors without traversing links or reparse points."""
    path = Path(path)
    if not path.is_absolute():
        raise ValueError('absolute Windows paths required')
    chain = list(reversed((path, *path.parents)))
    for component in chain:
        _ordinary(component, directory=True)
    return path


def _normal_path(path):
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def _overlap(first, second):
    first, second = _normal_path(first), _normal_path(second)
    try:
        return os.path.commonpath((first, second)) in (first, second)
    except ValueError:  # Different Windows drives.
        return False


def _check_disjoint(paths):
    for index, first in enumerate(paths):
        for second in paths[index + 1:]:
            if _overlap(first, second):
                raise ValueError('workspace paths must be disjoint')


def _run(command):
    return subprocess.run(command, check=True, capture_output=True, text=True)


def _current_sid():
    result = _run(['whoami', '/user', '/fo', 'csv', '/nh'])
    rows = list(csv.reader(io.StringIO(result.stdout)))
    if len(rows) != 1 or len(rows[0]) < 2 or not _SID.fullmatch(rows[0][1].strip()):
        raise RuntimeError('could not read current Windows user SID')
    return rows[0][1].strip()


def _assert_no_x4_process():
    result = _run(['tasklist', '/fo', 'csv', '/nh'])
    for row in csv.reader(io.StringIO(result.stdout)):
        if row and row[0].strip().casefold() == 'x4.exe':
            raise RuntimeError('X4.exe is already running')


def _restrict_directory(path, sid):
    _run(['icacls', str(path), '/inheritancelevel:r', '/grant:r', f'*{sid}:(OI)(CI)F'])


def _restrict_file(path, sid):
    _run(['icacls', str(path), '/inheritancelevel:r', '/grant:r', f'*{sid}:F'])


def _entry_observation(path):
    """Pin a view entry, accepting only expected game junctions as reparse points."""
    path = Path(path)
    info = path.lstat()
    attributes = getattr(info, 'st_file_attributes', 0)
    is_reparse = bool(type(attributes) is int and attributes & 0x400)
    if is_reparse:
        if not _is_windows() or not stat.S_ISDIR(info.st_mode):
            raise ValueError('unexpected reparse point in game view')
        target = os.path.normcase(os.path.realpath(path))
        target_identity = _ordinary(target, directory=True)
        return ('junction', (info.st_dev, info.st_ino), target,
                target_identity[:2])
    kind = 'directory' if stat.S_ISDIR(info.st_mode) else 'file'
    if kind == 'file' and not stat.S_ISREG(info.st_mode):
        raise ValueError('unexpected special file in game view')
    identity = ((info.st_dev, info.st_ino) if kind == 'directory' else fingerprint(info))
    return (kind, identity)


class WindowsFixtureWorkspace:
    """Own only the paths and log handle created for one private fixture run."""

    def __init__(self, game_directory, view_directory, run_directory, *,
                 base_game_only=False, fresh_company_profile=False,
                 use_pilot_graphics=False, graphics_config=None, menu_profile=False, stock_steam_build=None):
        if stock_steam_build is not None and not menu_profile:
            raise ValueError('a stock Steam build selection requires a multiplayer menu profile')
        self.stock_steam_build = stock_steam_build
        self.base_game_only = base_game_only
        self.menu_profile = menu_profile
        self.extension_id = _MENU_EXTENSION_ID if menu_profile else _EXTENSION_ID
        self._menu_inputs = {}
        self._menu_health = self._menu_radar_placement = None
        self._menu_cockpit_crossing = None
        self.fresh_company_profile = fresh_company_profile
        self.use_pilot_graphics = use_pilot_graphics
        self.graphics_config = graphics_config
        self.game_directory = Path(game_directory)
        self.view_directory = Path(view_directory)
        self.run_directory = Path(run_directory)
        self.profile_root = None
        self.profile_directory = None
        self.profile_id = None
        self.view = self.view_directory / 'game'
        self.save_dir = None
        self.download_dir = self.run_directory / 'download'
        self.log_path = None
        self._state = 'new'
        self._sid = None
        self._directory_pins = {}
        self._file_pins = {}
        self._overlay_directory_pins = {}
        self._view_entries = {}
        self._manifest = None
        self._initial_settings = {}
        self._log_file = None
        self._log_identity = None
        self._log_snapshot = b''

    def prepare(self):
        """Preflight every path/process before creating private directories."""
        if self._state != 'new':
            raise RuntimeError('workspace prepare is one-shot')
        if not _is_windows():
            raise RuntimeError('Windows fixture workspace requires Windows')
        game_root = _directory_chain(self.game_directory)
        _directory_chain(self.view_directory.parent)
        _directory_chain(self.run_directory.parent)
        documents_root = _directory_chain(profile.documents())
        # The owned container paths must be absent before any filesystem change.
        if _exists(self.view_directory):
            raise FileExistsError(str(self.view_directory))
        if _exists(self.run_directory):
            raise FileExistsError(str(self.run_directory))
        capture_directory = documents_root / str(PROFILE_ID)
        if not self.fresh_company_profile and _exists(capture_directory):
            raise FileExistsError(str(capture_directory))
        _check_disjoint((game_root, documents_root, self.view_directory, self.run_directory))
        verify_windows_executable(game_root, self.stock_steam_build)
        game_drive = os.path.splitdrive(str(game_root))[0].casefold()
        view_drive = os.path.splitdrive(str(self.view_directory))[0].casefold()
        if game_drive != view_drive:
            raise ValueError('view container must be on the game drive')
        _assert_no_x4_process()
        sid = _current_sid()
        profile_options = {}
        if self.use_pilot_graphics:
            account_id = _active_steam_account_id() if self.graphics_config is None else None
            profile_options = profile.human_pilot_options(
                documents_root, source=self.graphics_config, account_id=account_id)

        # From here onward, failures intentionally leave owned partial artifacts.
        self._state = 'preparing'
        extension_ids = {self.extension_id}
        if not self.base_game_only:
            extension_ids.update(game.dlc_ids(game_root))
        extension_ids = sorted(extension_ids)
        if self.fresh_company_profile:
            self._prepare_fresh_profile(documents_root, extension_ids, **profile_options)
        self.view_directory.mkdir()
        _restrict_directory(self.view_directory, sid)
        self.run_directory.mkdir()
        _restrict_directory(self.run_directory, sid)
        if not self.fresh_company_profile:
            self.profile_directory = profile.prepare_fresh(
                PROFILE_ID, extension_ids, root=documents_root, **profile_options)
            self.profile_id = PROFILE_ID
        self.save_dir = self.profile_directory / 'save'
        _ordinary(self.profile_directory, directory=True)
        _ordinary(self.save_dir, directory=True)
        settings = ['config.xml', 'content.xml']
        if 'inputmap_xml' in profile_options:
            settings.append('inputmap.xml')
        for name in settings:
            _ordinary(self.profile_directory / name, directory=False)
        _restrict_directory(self.profile_directory, sid)
        _restrict_directory(self.save_dir, sid)
        for name in settings:
            _restrict_file(self.profile_directory / name, sid)
        self._initial_settings = {
            self.profile_directory / name: _read_small_file(self.profile_directory / name)
            for name in settings
        }

        view_options = {'base_game_only': True} if self.base_game_only else {}
        game.create_view(game_root, self.view, **view_options)
        self.profile_root = documents_root
        self.log_path = self.profile_directory / 'x4authority.log'
        self._sid = sid
        self._directory_pins = _directory_pins((game_root, self.view, self.run_directory,
                                                self.profile_directory, self.save_dir))
        marker = self.view / '.x4ls-view'
        self._file_pins = {marker: _ordinary(marker, directory=False)}
        self._view_entries = self._capture_view_entries(game_root, allow_fixture=False)
        self._state = 'prepared'
        return self

    def _prepare_fresh_profile(self, documents_root, extension_ids, **profile_options):
        for profile_id in (PROFILE_ID, *profile.PROFILES):
            candidate = documents_root / str(profile_id)
            if _exists(candidate):
                continue
            try:
                self.profile_directory = profile.prepare_fresh(
                    profile_id, extension_ids, root=documents_root, **profile_options)
            except FileExistsError as error:
                # Retry only if the exclusive profile mkdir lost a race.
                if error.filename != str(candidate):
                    raise
                continue
            except SystemExit:
                # prepare_fresh rejects a link appearing before its mkdir.
                if not game.is_link_or_reparse(candidate):
                    raise
                continue
            self.profile_id = profile_id
            return
        raise FileExistsError('all reserved Windows Company profiles are occupied')

    def _capture_view_entries(self, game_root, *, allow_fixture):
        expected = {entry.name for entry in game_root.iterdir() if entry.name != 'extensions'}
        expected.update(('extensions', '.x4ls-view'))
        actual = {entry.name for entry in self.view.iterdir()}
        if actual != expected:
            raise ValueError('game view entries differ from source')
        entries = {}
        for entry in self.view.iterdir():
            if entry.name == 'extensions':
                children = {child.name: _entry_observation(child) for child in entry.iterdir()}
                expected_dlcs = set()
                if not self.base_game_only and (game_root / 'extensions').is_dir():
                    expected_dlcs.update(child.name for child in (game_root / 'extensions').glob('ego_dlc_*')
                                         if child.is_dir())
                allowed = expected_dlcs | ({self.extension_id} if allow_fixture else set())
                if set(children) != allowed:
                    raise ValueError('game DLC links differ from source')
                if allow_fixture:
                    _directory_identity(self.view / 'extensions' / self.extension_id)
                entries['extensions'] = (_entry_observation(entry), children)
            else:
                entries[entry.name] = _entry_observation(entry)
        return entries

    def _check_view(self):
        current = self._capture_view_entries(self.game_directory,
                                             allow_fixture=self._manifest is not None)
        if current != self._view_entries:
            raise RuntimeError('game view identity changed')

    def _check_pins(self):
        for path, expected in self._directory_pins.items():
            if _directory_identity(path) != expected:
                raise RuntimeError('workspace directory identity changed')
        for path, expected in self._file_pins.items():
            if _ordinary(path, directory=False) != expected:
                raise RuntimeError('workspace file identity changed')
        if _exists(self.download_dir):
            if self.download_dir not in self._directory_pins:
                self._directory_pins[self.download_dir] = _directory_identity(self.download_dir)
            elif _directory_identity(self.download_dir) != self._directory_pins[self.download_dir]:
                raise RuntimeError('download directory identity changed')
        self._check_view()

    def register_overlay(self, hashes):
        """Validate the installed fixture manifest once and pin its files/save."""
        if self._state != 'prepared' or self._manifest is not None or type(hashes) is not dict:
            raise RuntimeError('prepared workspace and one overlay manifest required')
        if _exists(self.log_path):
            raise ValueError('unexpected X4 log before process start')
        extension_root = self.view / 'extensions' / self.extension_id
        manifest = {}
        for relative, expected_hash in hashes.items():
            if (type(relative) is not str or not relative or '\\' in relative or
                    relative.startswith('/') or any(part in ('', '.', '..') for part in relative.split('/')) or
                    type(expected_hash) is not str or not re.fullmatch(r'[0-9a-f]{64}', expected_hash)):
                raise ValueError('invalid fixture overlay manifest')
            path = extension_root.joinpath(*relative.split('/'))
            identity = _ordinary(path, directory=False)
            if identity[2] > 8 << 20:
                raise ValueError('fixture overlay file exceeds its size bound')
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != expected_hash:
                raise ValueError('fixture overlay file differs from manifest')
            manifest[path] = (identity, expected_hash)
        config_name = 'controller_config.lua' if self.menu_profile else 'config.lua'
        config = extension_root / 'ui' / config_name
        if config not in manifest:
            raise ValueError('fixture config is missing from overlay manifest')
        save_files = list(self.save_dir.iterdir())
        if self.menu_profile:
            if save_files:
                raise ValueError('private menu profile must start without saves')
        elif len(save_files) != 1 or save_files[0].name != _SAVE_NAME:
            raise ValueError('exactly one staged fixture save is required')
        overlay_directory_pins = self._capture_fixture_tree(extension_root, manifest)
        view_entries = self._capture_view_entries(self.game_directory, allow_fixture=True)
        old_extensions, current_extensions = self._view_entries['extensions'], view_entries['extensions']
        if old_extensions[0] != current_extensions[0]:
            raise ValueError('pre-existing extension directory changed')
        for name, old_entry in old_extensions[1].items():
            if current_extensions[1].get(name) != old_entry:
                raise ValueError('pre-existing game extension changed')
        for name, old_entry in self._view_entries.items():
            if name != 'extensions' and view_entries.get(name) != old_entry:
                raise ValueError('pre-existing game view entry changed')
        for path, expected in self._initial_settings.items():
            if _read_small_file(path) != expected:
                raise ValueError('profile settings changed before launch')
        if save_files:
            self._file_pins[save_files[0]] = _ordinary(save_files[0], directory=False)
        self._overlay_directory_pins = overlay_directory_pins
        self._manifest = manifest
        self._view_entries = view_entries
        self._state = 'registered'
        self.guard()
        return True

    def menu_descriptor_temp_directory(self, destination):
        """Return the pinned same-volume container outside the game's manifest."""
        if not self.menu_profile or self._state != 'registered':
            raise RuntimeError('registered menu workspace required')
        expected = self.view / 'extensions' / self.extension_id / _MENU_DESCRIPTOR
        if destination != expected or destination in self._manifest or _exists(destination):
            raise ValueError('unexpected private menu descriptor destination')
        self.guard()
        container = self.view_directory
        if (self.view != container / 'game' or container not in self._directory_pins
                or self._directory_pins[container][0] != self._overlay_directory_pins[expected.parent][0]):
            raise RuntimeError('private menu descriptor requires a pinned same-volume container')
        return container

    def register_menu_input(self, path):
        """Pin one sidecar-created save or session descriptor in the already owned view."""
        if not self.menu_profile or self._state != 'registered':
            raise RuntimeError('registered menu workspace required')
        self._check_pins()
        descriptor = self.view / 'extensions' / self.extension_id / _MENU_DESCRIPTOR
        if path not in (self.save_dir / _SAVE_NAME, descriptor) or path in self._menu_inputs:
            raise ValueError('unexpected private menu input')
        identity = _ordinary(path, directory=False)
        if path == descriptor:
            data = _read_small_file(path)
            self._manifest[path] = (identity, hashlib.sha256(data).hexdigest())
        else:
            path.chmod(stat.S_IREAD)
            observed = _ordinary(path, directory=False)
            if identity[:2] != observed[:2]:
                raise RuntimeError('private staged save was replaced')
            identity = observed
            self._file_pins[path] = identity
        self._menu_inputs[path] = identity
        self.guard()

    def publish_menu_descriptor(self, temporary, destination):
        """Publish the staged descriptor and undo our publication if pinning fails."""
        if (temporary.parent != self.menu_descriptor_temp_directory(destination)
                or not temporary.name.startswith('.session-') or temporary.lstat().st_nlink != 1):
            raise ValueError('unexpected private menu descriptor staging path')
        identity = _ordinary(temporary, directory=False)
        body = _read_small_file(temporary)
        os.replace(temporary, destination)
        self._verify_menu_replacement(destination, identity, body)
        try:
            self.register_menu_input(destination)
        except BaseException:
            try:
                self._check_pins()
                self._verify_menu_replacement(destination, identity, body)
                destination.chmod(stat.S_IREAD | stat.S_IWRITE)
                destination.unlink()
                self._menu_inputs.pop(destination, None)
                self._manifest.pop(destination, None)
            except BaseException:
                self._state = 'poisoned'
                raise
            raise

    def _verify_menu_replacement(self, path, identity, expected):
        """Reopen only our renamed file, allowing a brief Windows sharing lock."""
        try:
            for attempt in range(3):
                try:
                    if _directory_identity(path.parent) != self._overlay_directory_pins[path.parent]:
                        raise RuntimeError('private menu replacement directory changed')
                    observed = _ordinary(path, directory=False)
                    if (observed[:2] != identity[:2] or path.lstat().st_nlink != 1
                            or _read_small_file(path) != expected or _ordinary(path, directory=False) != observed):
                        raise RuntimeError('private menu replacement changed')
                    return observed
                except OSError as error:
                    if (attempt == 2 or not (isinstance(error, PermissionError)
                                             or getattr(error, 'winerror', None) in (32, 33))):
                        raise
                    time.sleep(.05)
        except BaseException as error:
            self._state = 'poisoned'
            if not isinstance(error, Exception):
                raise
            raise RuntimeError('private menu replacement could not be verified; workspace locked') from error

    def arm_menu_cockpit_health(self, nonce):
        """Replace only the registered canonical health MD for this admission."""
        if not self.menu_profile or self._state != 'registered' or self._menu_health is not None:
            raise RuntimeError('unarmed registered menu workspace required')
        if type(nonce) is not str or not re.fullmatch(r'[0-9a-f]{32}', nonce):
            raise ValueError('invalid private cockpit health nonce')
        template = (Path(__file__).resolve().parents[2] / COMPANY_COCKPIT_HEALTH_MD).read_bytes()
        if template.count(_HEALTH_LEASE) != 1:
            raise ValueError('unexpected private cockpit health template')
        armed = template.replace(_HEALTH_LEASE, nonce.encode('ascii'))
        receipt = object()
        self._replace_menu_md(_MENU_HEALTH, template, armed)
        self._menu_health = receipt, template, armed
        return receipt

    def clear_menu_cockpit_health(self, receipt):
        if self._menu_health is None or self._menu_health[0] is not receipt:
            raise ValueError('private cockpit health belongs to another attempt')
        _, template, armed = self._menu_health
        self._replace_menu_md(_MENU_HEALTH, armed, template)
        self._menu_health = None

    def arm_menu_radar_placement(self, nonce):
        """Arm only the registered canonical radar MD for this admission."""
        if not self.menu_profile or self._state != 'registered' or self._menu_radar_placement is not None:
            raise RuntimeError('unarmed registered menu workspace required')
        template = radar_contact_action_template()
        armed = render_radar_contact_action(nonce)
        receipt = object()
        self._replace_menu_md(_MENU_RADAR_PLACEMENT, template, armed)
        self._menu_radar_placement = receipt, template, armed
        return receipt

    def clear_menu_radar_placement(self, receipt):
        if self._menu_radar_placement is None or self._menu_radar_placement[0] is not receipt:
            raise ValueError('private radar placement belongs to another attempt')
        _, template, armed = self._menu_radar_placement
        self._replace_menu_md(_MENU_RADAR_PLACEMENT, armed, template)
        self._menu_radar_placement = None

    def arm_menu_cockpit_crossing(self, nonce):
        """Bind the registered crossing MD to this admission's motion nonce."""
        if not self.menu_profile or self._state != 'registered' or self._menu_cockpit_crossing is not None:
            raise RuntimeError('unarmed registered menu workspace required')
        if type(nonce) is not str or not re.fullmatch(r'[0-9a-f]{32}', nonce):
            raise ValueError('invalid private cockpit crossing nonce')
        template = (Path(__file__).resolve().parent / _MENU_COCKPIT_CROSSING).read_bytes()
        if template.count(_COCKPIT_CROSSING_NONCE) != 1:
            raise ValueError('unexpected private cockpit crossing template')
        armed = template.replace(_COCKPIT_CROSSING_NONCE, nonce.encode('ascii'))
        receipt = object()
        self._replace_menu_md(_MENU_COCKPIT_CROSSING, template, armed)
        self._menu_cockpit_crossing = receipt, template, armed
        return receipt

    def clear_menu_cockpit_crossing(self, receipt):
        if self._menu_cockpit_crossing is None or self._menu_cockpit_crossing[0] is not receipt:
            raise ValueError('private cockpit crossing belongs to another attempt')
        _, template, armed = self._menu_cockpit_crossing
        self._replace_menu_md(_MENU_COCKPIT_CROSSING, armed, template)
        self._menu_cockpit_crossing = None

    def _replace_menu_md(self, relative, expected, replacement):
        if relative not in (_MENU_HEALTH, _MENU_RADAR_PLACEMENT, _MENU_COCKPIT_CROSSING):
            raise ValueError('unsupported private menu MD asset')
        self.guard()
        extension = self.view / 'extensions' / self.extension_id
        if _exists(extension / _MENU_DESCRIPTOR):
            raise RuntimeError('withdraw the current menu descriptor before altering private menu MD')
        path = extension / relative
        pin = self._manifest.get(path)
        if (pin is None or path.lstat().st_nlink != 1 or pin[1] != hashlib.sha256(expected).hexdigest()
                or _read_small_file(path) != expected):
            raise ValueError('private menu MD differs from its manifest')
        if self._directory_pins[self.view_directory][0] != self._overlay_directory_pins[path.parent][0]:
            raise RuntimeError('private menu MD requires a pinned same-volume container')
        with tempfile.NamedTemporaryFile(dir=self.view_directory, prefix='.menu-md-', delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(replacement)
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                _restrict_file(temporary, self._sid)
                identity = _ordinary(temporary, directory=False)
                self.guard()
                if _read_small_file(path) != expected or _read_small_file(temporary) != replacement:
                    raise ValueError('private menu MD changed before replacement')
                os.replace(temporary, path)
                installed = self._verify_menu_replacement(path, identity, replacement)
                self._manifest[path] = installed, hashlib.sha256(replacement).hexdigest()
            finally:
                temporary.unlink(missing_ok=True)

    def remove_menu_input(self, path):
        """Withdraw only an input installed for this attempt."""
        if not self.menu_profile or self._state != 'registered':
            raise RuntimeError('registered menu workspace required')
        if path not in self._menu_inputs:
            return
        self.guard()
        if _ordinary(path, directory=False) != self._menu_inputs[path]:
            raise RuntimeError('private menu input changed')
        # Windows opens staged data read-only. Only remove the private known inode.
        path.chmod(stat.S_IREAD | stat.S_IWRITE)
        path.unlink()
        self._menu_inputs.pop(path)
        self._manifest.pop(path, None)
        self._file_pins.pop(path, None)
        self.guard()

    def guard(self):
        """Check sampled directory, view, manifest, and staged-save identities."""
        if self._state == 'poisoned':
            raise RuntimeError('workspace locked after an unverifiable menu replacement')
        if self._state not in ('prepared', 'registered'):
            raise RuntimeError('workspace is not guardable')
        self._check_pins()
        if self._manifest is not None:
            current_directories = self._capture_fixture_tree(
                self.view / 'extensions' / self.extension_id, self._manifest)
            if current_directories != self._overlay_directory_pins:
                raise RuntimeError('fixture overlay tree changed')
            for path, expected in self._overlay_directory_pins.items():
                if _directory_identity(path) != expected:
                    raise RuntimeError('fixture overlay directory identity changed')
            for path, (expected_identity, _) in self._manifest.items():
                if _ordinary(path, directory=False) != expected_identity:
                    raise RuntimeError('fixture overlay file identity changed')
        return True

    @property
    def log_identity(self):
        return self._log_identity

    def read_log(self):
        """Return one bounded complete-prefix snapshot from the retained log handle."""
        if self._state not in ('prepared', 'registered'):
            raise RuntimeError('workspace log is unavailable')
        self.guard()
        return self._read_log_snapshot()

    def read_menu_log(self):
        """Check the retained log and all its ancestors between scheduled menu tree inspections."""
        if not self.menu_profile or self._state != 'registered':
            raise RuntimeError('registered menu workspace required')
        if self._log_file is None:
            return self.read_log()
        for directory in self.log_path.parents:
            if _directory_identity(directory) != self._directory_pins.get(directory):
                raise RuntimeError('workspace log directory identity changed')
        return self._read_log_snapshot()

    def _read_log_snapshot(self):
        if self._log_file is None:
            try:
                path_info = self.log_path.lstat()
                _ordinary(self.log_path, directory=False)
            except FileNotFoundError:
                return self._log_snapshot
            self._log_file = self.log_path.open('rb', buffering=0)
            descriptor_info = os.fstat(self._log_file.fileno())
            opened_path_info = self.log_path.lstat()
            if (not stat.S_ISREG(descriptor_info.st_mode) or
                    _file_identity(path_info) != _file_identity(descriptor_info) or
                    _file_identity(opened_path_info) != _file_identity(descriptor_info)):
                self._log_file.close()
                self._log_file = None
                raise RuntimeError('X4 log path changed while opening')
            self._log_identity = _file_identity(descriptor_info)

        _ordinary(self.log_path, directory=False)
        path_info = self.log_path.lstat()
        descriptor_before = os.fstat(self._log_file.fileno())
        if (not stat.S_ISREG(path_info.st_mode) or not stat.S_ISREG(descriptor_before.st_mode) or
                _file_identity(path_info) != self._log_identity or
                _file_identity(descriptor_before) != self._log_identity or
                descriptor_before.st_size < len(self._log_snapshot) or
                descriptor_before.st_size > MAX_LOG_BYTES):
            raise RuntimeError('X4 log was replaced, shrunk, or exceeded its bound')
        self._log_file.seek(0)
        remaining = descriptor_before.st_size
        chunks = []
        while remaining:
            block = self._log_file.read(remaining)
            if not block:
                break
            chunks.append(block)
            remaining -= len(block)
        snapshot = b''.join(chunks)
        descriptor_after = os.fstat(self._log_file.fileno())
        _ordinary(self.log_path, directory=False)
        path_after = self.log_path.lstat()
        if (len(snapshot) != descriptor_before.st_size or
                descriptor_after.st_size < descriptor_before.st_size or
                _file_identity(descriptor_after) != self._log_identity or
                _file_identity(path_after) != self._log_identity or
                not snapshot.startswith(self._log_snapshot)):
            raise RuntimeError('X4 log changed or shrunk while reading')
        # The complete retained prefix has already matched above.
        if len(snapshot) == len(self._log_snapshot):
            return self._log_snapshot
        self._log_snapshot = snapshot
        return snapshot

    def _capture_fixture_tree(self, extension_root, manifest):
        _directory_identity(extension_root)
        expected_files = {path.relative_to(extension_root).as_posix() for path in manifest}
        expected_directories = set()
        for relative in expected_files:
            parts = relative.split('/')[:-1]
            for length in range(1, len(parts) + 1):
                expected_directories.add('/'.join(parts[:length]))
        found_files, found_directories = set(), set()

        def visit(directory, prefix=''):
            for child in directory.iterdir():
                relative = f'{prefix}/{child.name}' if prefix else child.name
                info = child.lstat()
                attributes = getattr(info, 'st_file_attributes', 0)
                if type(attributes) is int and attributes & 0x400:
                    raise ValueError('fixture overlay reparse point not permitted')
                if stat.S_ISDIR(info.st_mode):
                    found_directories.add(relative)
                    visit(child, relative)
                elif stat.S_ISREG(info.st_mode):
                    found_files.add(relative)
                else:
                    raise ValueError('unexpected fixture overlay file type')

        visit(extension_root)
        if found_files != expected_files or found_directories != expected_directories:
            raise ValueError('fixture overlay tree differs from manifest')
        pins = {extension_root: _directory_identity(extension_root)}
        for relative in expected_directories:
            directory = extension_root.joinpath(*relative.split('/'))
            pins[directory] = _directory_identity(directory)
        return pins

    def redact_config(self):
        """Remove only the registered, still-pinned ticket-bearing config.lua.

        The caller must invoke this only after X4 never started or its owned
        process cleanup was confirmed. This method cannot prove that condition.
        """
        if self._state in ('prepared', 'poisoned'):
            return False
        if self._state != 'registered':
            raise RuntimeError('registered workspace required')
        config_name = 'controller_config.lua' if self.menu_profile else 'config.lua'
        config = self.view / 'extensions' / self.extension_id / 'ui' / config_name
        expected = self._manifest.get(config)
        if expected is None:
            raise RuntimeError('pinned fixture config missing')
        self.guard()
        if _ordinary(config, directory=False) != expected[0]:
            raise RuntimeError('fixture config identity changed')
        config.unlink()
        self._manifest.pop(config)
        self._state = 'redacted'
        return True

    def write_pilot_result(self, result):
        """Publish the complete pilot result only in the retained owned run directory."""
        if self._state != 'closed' or self.run_directory not in self._directory_pins:
            raise RuntimeError('closed owned pilot run directory required')
        directories = (self.run_directory, *self.run_directory.parents)
        if any(_directory_identity(path) != self._directory_pins[path] for path in directories):
            raise RuntimeError('pilot run directory identity changed')
        report = self.run_directory / 'result.json'
        with tempfile.TemporaryDirectory(dir=self.run_directory) as staging:
            candidate = Path(staging) / 'result.json'
            with candidate.open('x', encoding='utf-8') as output:
                json.dump(result, output, indent=2, allow_nan=False)
                output.write('\n')
            if any(_directory_identity(path) != self._directory_pins[path] for path in directories):
                raise RuntimeError('pilot run directory identity changed')
            # Publish atomically and fail if a file already occupies the name.
            if os.name == 'nt':
                candidate.rename(report)
            else:
                os.link(candidate, report)

    def close(self):
        """Close only this workspace's retained log handle; preserve all artifacts."""
        if self._log_file is not None:
            self._log_file.close()
            self._log_file = None
        if self._state != 'closed':
            self._state = 'closed'
