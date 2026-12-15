"""Prepare and arm one verified in-process join in an owned private X4 profile."""
from contextlib import ExitStack
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
from threading import Lock
from types import SimpleNamespace

from authority.checkpoints import Checkpoint, _read_regular
from authority.client_registry_overlay import validate_full_snapshot
from authority.client_seat_overlay import (COMPANY_COCKPIT_HEALTH_MD, COMPANY_COCKPIT_HEALTH_UI,
                                           company_motion_md, company_motion_ui, export_motion_buffer)
from authority.company_combat_source import COMPANY_GUN_MD, COMPANY_GUN_UI
from authority.company_motion_source import CompanyMotionSource
from authority.company_radar_contact_scene import radar_contact_action_template, render_radar_contact_action
from authority.load_observations import BoundReceiptStream
from authority.menu_company import MenuCompanyActions, MenuCompanyOptions
from authority.registry_availability_evidence import verify_join_snapshot
from authority.trusted_load_messages import encode_bound_offer
from lockstep.launcher import extension as base_extension

ROOT = Path(__file__).resolve().parents[2]
EXTENSION_ID = 'x4_authority_multiplayer_menu'
SESSION_DESCRIPTOR = 'ui/session_descriptor.lua'
_COCKPIT_HEALTH_MD = 'md/company_cockpit_health.xml'
_RADAR_PLACEMENT_MD = 'md/company_radar_contact_action.xml'
_RADAR_PLACEMENT_UI = 'ui/company_radar_placement.lua'
_COCKPIT_CROSSING_UI = 'ui/company_cockpit_crossing.lua'
_COCKPIT_CROSSING_MD = 'md/company_cockpit_crossing.xml'
_COCKPIT_CROSSING_NONCE = b'__COCKPIT_CROSSING_NONCE__'
_RADAR_PLACEMENT_KEYS = frozenset(('private_radar_contact', 'private_radar_placement'))
_HEALTH_LEASE_MARKER = b'__COCKPIT_HEALTH_LEASE__'
_MAX_MENU_MD_ASSET = 128 * 1024
_MENU_MD_WRITE_LOCK = Lock()
SLOT = 'save_009'
MAX_DESCRIPTOR = 402048
_HEX32 = re.compile('[0-9a-f]{32}')
_PROFILE = re.compile('45841|4585[01345678]')
_MOTION_KEYS = {'port', 'lease', 'generation', 'nonce', 'index'}
_COCKPIT_KEYS = {'cockpit_radar_playback', 'cockpit_max_pilots'}
_FLIGHT_KEYS = frozenset(('cockpit_continuous_playback', 'cockpit_native_velocity', 'flight_trail_trial'))
_UI = (
    'src/authority/lua/client_load_barrier.lua',
    'src/authority/lua/x4_client_load_engine.lua',
    'src/authority/lua/recovery_registry_status.lua',
    'tools/dev/authority_registry_availability_snapshot.lua',
    'src/authority/lua/registry_checkpoint_gate.lua',
    'src/authority/lua/client_registry_inspect.lua',
    'tools/dev/authority_registry_resolve_string.lua',
    'src/authority/lua/client_seat.lua',
    'src/authority/lua/control_state.lua',
    'src/authority/lua/replica_motion_binding.lua',
    'src/authority/lua/x4_control_engine.lua',
)
_MD = {
    'authority_checkpoint_marker.xml': 'src/authority/md/checkpoint_marker.xml',
    'authority_ship_registry.xml': 'tools/dev/authority_ship_registry.xml',
    'authority_registry_availability_snapshot.xml': 'tools/dev/authority_registry_availability_snapshot.xml',
    'client_seat.xml': 'src/authority/md/client_seat.xml',
}


def menu_cockpit_flight_options(enabled):
    return dict.fromkeys(_FLIGHT_KEYS, enabled)


def menu_cockpit_flight_enabled(continuous, native_velocity, flight_trail):
    values = (continuous, native_velocity, flight_trail)
    if any(type(value) is not bool for value in values) or (any(values) and not all(values)):
        raise ValueError('menu cockpit flight requires continuous playback, native velocity and flight trail together')
    return flight_trail


def validate_private_cockpit_crossing(requested, *, radar, flight, travel=False):
    if type(travel) is not bool or (travel and requested is not True):
        raise ValueError('private 5000 m/s crossing trial requires cockpit crossing')
    if (type(requested) is not bool
            or (requested and (sys.platform not in ('linux', 'win32') or radar is not True or flight is not True))):
        raise ValueError('private cockpit crossing requires a supported menu with complete cockpit radar and flight')


def _extension(path):
    path = Path(path)
    if (path.name != EXTENSION_ID or path.is_symlink() or (path / 'ui').is_symlink()
            or not (path / 'ui').is_dir()):
        raise ValueError('private multiplayer menu extension required')
    return path


def prepare_overlay(extension_dir, *, motion_enabled=False, cockpit_radar_playback=False, combat_enabled=False,
                    private_map_marker=False, cockpit_flight=False, cockpit_health_enabled=False,
                    private_radar_placement=False, private_cockpit_crossing=False, company_options=None):
    """Install reusable authority scripts in a fresh private menu extension."""
    if (type(motion_enabled) is not bool or type(cockpit_radar_playback) is not bool
            or type(combat_enabled) is not bool
            or type(cockpit_flight) is not bool or (cockpit_flight and not cockpit_radar_playback)
            or type(private_map_marker) is not bool or (private_map_marker and not cockpit_radar_playback)
            or type(private_radar_placement) is not bool
            or (private_radar_placement and not cockpit_radar_playback)
            or (cockpit_radar_playback and not motion_enabled)
            or (combat_enabled and not cockpit_radar_playback)
            or type(cockpit_health_enabled) is not bool or (cockpit_health_enabled and not combat_enabled)):
        raise ValueError('invalid private motion option')
    validate_private_cockpit_crossing(private_cockpit_crossing, radar=cockpit_radar_playback, flight=cockpit_flight)
    crossing_assets = _cockpit_crossing_assets() if private_cockpit_crossing else None
    extension = _extension(extension_dir)
    manifest = extension / 'ui.xml'
    text = manifest.read_text(encoding='ascii')
    hook = '  </environment>\n'
    if text.count(hook) != 1 or 'ui/session_gate.lua' in text or (extension / 'md').exists():
        raise ValueError('expected a fresh private menu overlay')
    (extension / 'md').mkdir()
    ui_sources = _UI
    md_sources = _MD
    if motion_enabled:
        options = SimpleNamespace(playback_index=None, cockpit_radar_playback=cockpit_radar_playback,
                                  private_map_marker=private_map_marker, cockpit_native_velocity=cockpit_flight,
                                  private_radar_placement=private_radar_placement)
        ui_sources += tuple(source for source in company_motion_ui(options).values() if source not in _UI)
        md_sources = _MD | company_motion_md(options)
    if combat_enabled:
        ui_sources += (COMPANY_GUN_UI,)
        md_sources = md_sources | {'company_gun_source.xml': COMPANY_GUN_MD}
    if company_options is not None:
        if not isinstance(company_options, MenuCompanyOptions):
            raise ValueError('invalid private Company menu options')
        ui_sources += tuple(company_options.ui.values())
        md_sources = md_sources | company_options.md
    if cockpit_health_enabled:
        ui_sources += tuple(COMPANY_COCKPIT_HEALTH_UI.values())
        md_sources = md_sources | {Path(_COCKPIT_HEALTH_MD).name: COMPANY_COCKPIT_HEALTH_MD}
    for source in ui_sources:
        original = ROOT / source
        target = extension / 'ui' / original.name
        if original.name == 'motion_buffer.lua':
            target.write_bytes(export_motion_buffer(original.read_bytes()))
        else:
            shutil.copyfile(original, target)
    for name, source in md_sources.items():
        shutil.copyfile(ROOT / source, extension / 'md' / name)
    if private_radar_placement:
        (extension / _RADAR_PLACEMENT_MD).write_bytes(radar_contact_action_template())
    # Old saved script data still references the inactive faction pool. Keep
    # those IDs available in this private view; seat ownership stays shared.
    for name in base_extension.FACTION_ASSETS:
        target = extension / name
        target.parent.mkdir(parents=True, exist_ok=True)
        source = base_extension.BASE / name
        if name == 'libraries/icons.xml':
            old_prefix = b'extensions\\x4_lan_lab\\'
            menu_prefix = f'extensions\\{EXTENSION_ID}\\'.encode('ascii')
            target.write_bytes(source.read_bytes().replace(old_prefix, menu_prefix))
        else:
            shutil.copyfile(source, target)
    if crossing_assets is not None:
        for relative, data in zip((_COCKPIT_CROSSING_UI, _COCKPIT_CROSSING_MD), crossing_assets, strict=True):
            with (extension / relative).open('xb') as asset:
                asset.write(data)
    rows = ''.join(f'    <file name="ui/{Path(source).name}" />\n' for source in ui_sources)
    if crossing_assets is not None:
        rows = f'    <file name="{_COCKPIT_CROSSING_UI}" />\n' + rows
    rows += '    <file name="ui/session_gate.lua" />\n'
    manifest.write_text(text.replace(hook, rows + hook), encoding='ascii')


def _lua_data(value):
    if value is True:
        return 'true'
    if type(value) is int:
        return str(value)
    if type(value) is str and re.fullmatch('[a-z0-9_-]+', value):
        return json.dumps(value, ensure_ascii=True)
    if (type(value) is dict and all(isinstance(key, str) and key.isidentifier() and key.isascii()
                                  for key in value)):
        return '{' + ','.join(key + '=' + _lua_data(item) for key, item in value.items()) + '}'
    raise ValueError('invalid private session descriptor field')


def validate_pve_target_index(index):
    if type(index) is not int or not 1 <= index <= 200000:
        raise ValueError('PvE trial target index must be between 1 and 200000')


def stage_session(extension_dir, *, bound, target, index, participant_port,
                  participant_lease, menu_nonce, pump, profile_id=45841, log_path=None, read_log=None,
                  motion_source=None, before_publish=None, combat_enabled=False, descriptor_temp_dir=None,
                  trial_native_velocity_5000=False, windows_menu_workspace=None, trial_pvp_target_component=False,
                  trial_pve_target_index=None, private_cockpit_crossing=False, company_actions=None,
                  trial_arrival_compensation=False, after_verify=None):
    """Reverify the chosen staged save, then publish the same-PID descriptor.

    Returns the ordinary ordered seat/load watcher. The caller must fence the
    owned X4 and retain the same authenticated offer until cooperative admission.
    """
    if type(trial_pvp_target_component) is not bool or (trial_pvp_target_component and not combat_enabled):
        raise ValueError('target component trial requires private Company combat')
    if trial_pve_target_index is not None:
        validate_pve_target_index(trial_pve_target_index)
        if combat_enabled is not True:
            raise ValueError('PvE trial target requires menu Company combat')
        if trial_pvp_target_component:
            raise ValueError('PvE trial target and PvP component inference are mutually exclusive')
    if type(private_cockpit_crossing) is not bool or (private_cockpit_crossing and (
            motion_source is None or (sys.platform == 'win32') != (windows_menu_workspace is not None))):
        raise ValueError('private cockpit crossing requires a menu movement source and the matching workspace')
    if trial_native_velocity_5000 and sys.platform == 'win32' and not private_cockpit_crossing:
        raise ValueError('private Windows 5000 m/s trial requires cockpit crossing')
    extension = _extension(extension_dir)
    encode_bound_offer(bound)
    offer = bound.offer
    target = Path(target)
    profile_id = str(profile_id)
    if (not target.is_absolute() or target.is_symlink() or target.name != SLOT + '.xml.gz'
            or not _PROFILE.fullmatch(profile_id) or target.parent.name != 'save'
            or target.parent.parent.name != profile_id
            or type(combat_enabled) is not bool or type(trial_native_velocity_5000) is not bool
            or type(trial_arrival_compensation) is not bool
            or not callable(pump) or (before_publish is not None and not callable(before_publish))
            or (after_verify is not None and not callable(after_verify))
            or not isinstance(offer.world_epoch, str) or not _HEX32.fullmatch(offer.world_epoch)
            or not isinstance(menu_nonce, str) or not _HEX32.fullmatch(menu_nonce)
            or not isinstance(participant_lease, str) or not _HEX32.fullmatch(participant_lease)
            or menu_nonce == participant_lease
            or type(participant_port) is not int or not 1 <= participant_port <= 65535):
        raise ValueError('invalid same-process private load configuration')
    checkpoint = Checkpoint(offer.checkpoint_id, target, offer.sha256, offer.size, bound.marker)
    saved = verify_join_snapshot(checkpoint, pump=pump)
    if after_verify is not None:
        # A caller sampling expensive workspace checks in pump must recheck
        # the complete workspace before using the verified registry.
        after_verify()
    status = ('ready', saved['epoch'], saved['issued_count'], saved['mapping_sha256'])
    registry_nonce = os.urandom(16).hex()
    pinned = validate_full_snapshot(saved, status, registry_nonce, bound.marker)
    if (type(index) is not int or not 1 <= index <= pinned['issued_count']
            or pinned['operational_bits'][index - 1] != '1'):
        raise ValueError('selected company ship is unavailable or inoperable in staged save')
    if trial_pve_target_index is not None and (
            trial_pve_target_index == index or trial_pve_target_index > pinned['issued_count']
            or pinned['binding_bits'][trial_pve_target_index - 1] != '1'
            or pinned['operational_bits'][trial_pve_target_index - 1] != '1'):
        raise ValueError('PvE trial target must be a distinct operational ship in the staged registry')
    ticket = {name: getattr(offer, name) for name in (
        'world_epoch', 'connection_handle', 'baseline_id', 'load_generation', 'checkpoint_id',
        'sha256', 'attempt_id',
    )}
    ticket['slot'] = SLOT
    descriptor = dict(menu_nonce=menu_nonce, ticket=ticket, pinned=pinned, index=index,
                      participant_port=participant_port, participant_lease=participant_lease)
    health_md = placement_md = crossing_md = None
    if motion_source is not None:
        if (type(motion_source) is not CompanyMotionSource or
                not (extension / 'ui/company_motion_source.lua').is_file()):
            raise ValueError('private Company motion requires a prepared motion source')
        motion = motion_source.configure(pinned['epoch'], index, operational_bits=pinned['operational_bits'])
        if 'private_map_marker' in motion and (motion['private_map_marker'] is not True
                or motion.get('cockpit_radar_playback') is not True
                or not (extension / 'ui/company_map_marker.lua').is_file()):
            raise ValueError('map marker requires a prepared cockpit observer')
        flight_keys = motion.keys() & _FLIGHT_KEYS
        if flight_keys and (flight_keys != _FLIGHT_KEYS
                or any(motion[key] is not True for key in flight_keys)
                or motion.get('cockpit_radar_playback') is not True
                or not (extension / 'ui/company_cockpit_velocity.lua').is_file()
                or not (extension / 'md/company_cockpit_velocity.xml').is_file()):
            raise ValueError('menu cockpit flight requires the prepared native velocity overlay')
        if 'sector_visit_trial' in motion and (motion['sector_visit_trial'] is not True or not flight_keys):
            raise ValueError('sector visit reporting requires the menu flight trial')
        placement_keys = motion.keys() & _RADAR_PLACEMENT_KEYS
        observer_keys = (motion.keys() - {'private_map_marker', 'cockpit_health', 'trace_cockpit_health', 'shield_preview_trial'}
                         - flight_keys - placement_keys - {'sector_visit_trial'})
        if (observer_keys not in (_MOTION_KEYS, _MOTION_KEYS | _COCKPIT_KEYS) or
                type(motion['port']) is not int or not 1 <= motion['port'] <= 65535 or
                motion['port'] == participant_port or type(motion['index']) is not int or motion['index'] != index or
                any(type(motion[key]) is not str or not _HEX32.fullmatch(motion[key])
                    for key in ('lease', 'generation', 'nonce')) or
                len({menu_nonce, participant_lease, registry_nonce, pinned['epoch'], bound.marker,
                     motion['lease'], motion['generation'], motion['nonce']}) != 8):
            raise ValueError('invalid private Company motion descriptor')
        if _COCKPIT_KEYS <= motion.keys() and (
                motion['cockpit_radar_playback'] is not True or
                type(motion['cockpit_max_pilots']) is not int or not 1 <= motion['cockpit_max_pilots'] <= 3 or
                not (extension / 'ui/company_cockpit_observer.lua').is_file() or
                not (extension / 'ui/motion_buffer.lua').is_file() or
                not (extension / 'md/company_cockpit_observer.xml').is_file()):
            raise ValueError('invalid private cockpit playback descriptor or overlay')
        if placement_keys:
            if (placement_keys != _RADAR_PLACEMENT_KEYS or any(motion[key] is not True for key in placement_keys)
                    or not _COCKPIT_KEYS <= motion.keys() or not motion_source.private_radar_placement
                    or motion_source.registry != (pinned['epoch'], index)):
                raise ValueError('radar placement requires the exact automatic cockpit observer')
            placement_md = _prepare_radar_placement(extension, motion_source, motion['nonce'])
        if 'trace_cockpit_health' in motion and (motion['trace_cockpit_health'] is not True
                or motion.get('cockpit_health') is not True):
            raise ValueError('cockpit health trace requires the prepared health overlay')
        if 'shield_preview_trial' in motion and (motion['shield_preview_trial'] is not True
                or motion.get('cockpit_health') is not True or trial_pve_target_index is not None):
            raise ValueError('shield preview requires the prepared PvP cockpit health overlay')
        if 'cockpit_health' in motion:
            if (motion['cockpit_health'] is not True or not combat_enabled
                    or not _COCKPIT_KEYS <= motion.keys() or motion_source.registry != (pinned['epoch'], index)):
                raise ValueError('private cockpit health requires the exact combat seat and cockpit overlay')
            health_md = _prepare_cockpit_health(extension, motion_source, motion['nonce'])
        if private_cockpit_crossing:
            validate_private_cockpit_crossing(private_cockpit_crossing, radar=motion.get('cockpit_radar_playback'),
                                              flight=flight_keys == _FLIGHT_KEYS)
            crossing_md = _prepare_cockpit_crossing(extension, motion['nonce'])
            motion = {**motion, 'private_cockpit_crossing': True}
        descriptor['motion'] = motion
    if trial_native_velocity_5000 or trial_arrival_compensation:
        if 'motion' not in descriptor or not _FLIGHT_KEYS <= descriptor['motion'].keys():
            raise ValueError('private playback trial requires the complete cockpit flight descriptor')
        # Receiver policies come only from the launcher, never from the motion source.
        receiver = descriptor['motion'].copy()
        if trial_native_velocity_5000:
            receiver['trial_cockpit_native_velocity_5000'] = True
        if trial_arrival_compensation:
            receiver['trial_arrival_compensation'] = True
        descriptor['motion'] = receiver
    if windows_menu_workspace is not None and health_md is None and placement_md is None and crossing_md is None:
        raise ValueError('Windows menu MD staging requires a verified source')
    if combat_enabled:
        if ('motion' not in descriptor or _COCKPIT_KEYS - descriptor['motion'].keys()
                or not (extension / 'ui/company_gun_source.lua').is_file()
                or not (extension / 'md/company_gun_source.xml').is_file()):
            raise ValueError('private Company combat requires a prepared cockpit overlay')
        descriptor['combat'] = {'epoch': pinned['epoch'], 'index': index, 'shield_burst': True}
        if trial_pvp_target_component:
            descriptor['combat']['allow_target_component'] = True
        if trial_pve_target_index is not None:
            descriptor['combat']['pve_target_index'] = trial_pve_target_index
    if company_actions is not None:
        if not isinstance(company_actions, MenuCompanyActions):
            raise ValueError('invalid private Company menu actions')
        descriptor.update(company_actions.configure(extension, pinned['epoch'], index))
        endpoints = [descriptor[name] for name in ('purchase', 'fleet', 'motion') if name in descriptor]
        ports = {participant_port, *(item['port'] for item in endpoints)}
        leases = {participant_lease, *(item['lease'] for item in endpoints)}
        if len(ports) != len(endpoints) + 1 or len(leases) != len(endpoints) + 1:
            raise ValueError('private Company menu requires distinct local channels')
    for scene, path, template in (
            (health_md, _COCKPIT_HEALTH_MD, lambda: (ROOT / COMPANY_COCKPIT_HEALTH_MD).read_bytes()),
            (placement_md, _RADAR_PLACEMENT_MD, radar_contact_action_template),
            (crossing_md, _COCKPIT_CROSSING_MD, lambda: _cockpit_crossing_assets()[1])):
        if scene is None and os.path.lexists(extension / path):
            current, _ = _menu_asset_file(extension / path)
            if current != template():
                raise ValueError('private menu MD template changed or is already armed')
    body = ('return ' + _lua_data(descriptor) + '\n').encode('ascii')
    if len(body) > MAX_DESCRIPTOR:
        raise ValueError('private session descriptor is too large')
    if read_log is None:
        from authority_linux_company_seat import SeatWatch

        log_path = target.parent.parent / 'engine-output.log' if log_path is None else Path(log_path)
        if not log_path.is_absolute():
            raise ValueError('private session log path must be absolute')
        watch = SeatWatch(log_path, bound, status, registry_nonce, index)
        watch.registry_status, watch.registry_nonce = status, registry_nonce
    else:
        watch = SessionWatch(read_log, bound, status, registry_nonce, index)
    destination = extension / SESSION_DESCRIPTOR
    if os.path.lexists(destination):
        raise ValueError('private session descriptor already armed')
    pump()
    watch.cockpit_health_overlay = watch.radar_placement_overlay = watch.cockpit_crossing_overlay = None
    temporary_dir = destination.parent if descriptor_temp_dir is None else Path(descriptor_temp_dir)
    directory_info = temporary_dir.lstat()
    if (not stat.S_ISDIR(directory_info.st_mode)
            or getattr(directory_info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or directory_info.st_dev != destination.parent.stat().st_dev):
        raise ValueError('session staging requires an ordinary directory on the same volume')
    with tempfile.NamedTemporaryFile(dir=temporary_dir, prefix='.session-', delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(body)
            stream.flush()
            if hasattr(os, 'fchmod'):
                os.fchmod(stream.fileno(), 0o400)
            os.fsync(stream.fileno())
            stream.close()
            if os.name == 'nt':
                temporary.chmod(stat.S_IREAD)
            if before_publish is not None:
                before_publish()
            with ExitStack() as rollback:
                if health_md is not None:
                    watch.cockpit_health_overlay = _arm_menu_overlay(
                        health_md, destination, extension, clear_cockpit_health, rollback,
                        windows_menu_workspace.arm_menu_cockpit_health if windows_menu_workspace is not None else None,
                        windows_menu_workspace.clear_menu_cockpit_health if windows_menu_workspace is not None else None,
                        motion['nonce'])
                if placement_md is not None:
                    watch.radar_placement_overlay = _arm_menu_overlay(
                        placement_md, destination, extension, clear_radar_placement, rollback,
                        windows_menu_workspace.arm_menu_radar_placement if windows_menu_workspace is not None else None,
                        windows_menu_workspace.clear_menu_radar_placement if windows_menu_workspace is not None else None,
                        motion['nonce'])
                if crossing_md is not None:
                    _verify_cockpit_crossing_ui(extension)
                    watch.cockpit_crossing_overlay = _arm_menu_overlay(
                        crossing_md, destination, extension, clear_cockpit_crossing, rollback,
                        windows_menu_workspace.arm_menu_cockpit_crossing if windows_menu_workspace is not None else None,
                        windows_menu_workspace.clear_menu_cockpit_crossing if windows_menu_workspace is not None else None,
                        motion['nonce'])
                if windows_menu_workspace is None:
                    os.replace(temporary, destination)
                else:
                    windows_menu_workspace.publish_menu_descriptor(temporary, destination)
                rollback.pop_all()
        finally:
            _remove(temporary)
    return watch


@dataclass(frozen=True, repr=False)
class _MenuMdOverlay:
    path: Path
    template: bytes
    armed: bytes
    identity: os.stat_result


def _menu_asset_file(path):
    info = path.lstat()
    if path.parent.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError('private menu asset must be an owned ordinary file')
    data = _read_regular(path, _MAX_MENU_MD_ASSET)
    if _menu_asset_identity(path.lstat()) != _menu_asset_identity(info):
        raise ValueError('private menu asset changed')
    return data, info


def _prepare_cockpit_health(extension, source, nonce):
    for name, original in COMPANY_COCKPIT_HEALTH_UI.items():
        data, _ = _menu_asset_file(extension / 'ui' / name)
        if data != (ROOT / original).read_bytes():
            raise ValueError('private cockpit health UI changed')
    manifest, _ = _menu_asset_file(extension / 'ui.xml')
    if any(f'<file name="ui/{name}" />'.encode('ascii') not in manifest for name in COMPANY_COCKPIT_HEALTH_UI):
        raise ValueError('private cockpit health UI was not installed')
    path = (extension / _COCKPIT_HEALTH_MD).absolute()
    template = (ROOT / COMPANY_COCKPIT_HEALTH_MD).read_bytes()
    current, identity = _menu_asset_file(path)
    if current != template or template.count(_HEALTH_LEASE_MARKER) != 1:
        raise ValueError('private cockpit health template changed or is already armed')
    armed = source.cockpit_health_md(template)
    if armed != template.replace(_HEALTH_LEASE_MARKER, nonce.encode('ascii')):
        raise ValueError('private cockpit health lease does not match the verified motion source')
    return path, template, armed, identity


def _replace_menu_asset(path, identity, body):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.menu-md-', delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            replacement = temporary.lstat()
            with _MENU_MD_WRITE_LOCK:
                if path.parent.is_symlink() or _menu_asset_identity(path.lstat()) != _menu_asset_identity(identity):
                    raise ValueError('private menu asset changed before replacement')
                os.replace(temporary, path)
            return replacement
        finally:
            _remove(temporary)


def _menu_asset_identity(info):
    # X4 can read the overlay during a guarded swap, so atime is not an edit.
    return info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size, info.st_mtime_ns


def _prepare_radar_placement(extension, source, nonce):
    ui_path = extension / _RADAR_PLACEMENT_UI
    ui, _ = _menu_asset_file(ui_path)
    manifest, _ = _menu_asset_file(extension / 'ui.xml')
    if (ui != (ROOT / 'src/authority/lua/company_radar_placement.lua').read_bytes()
            or f'<file name="{_RADAR_PLACEMENT_UI}" />'.encode('ascii') not in manifest):
        raise ValueError('private radar placement UI was not installed or changed')
    path = (extension / _RADAR_PLACEMENT_MD).absolute()
    template = radar_contact_action_template()
    current, identity = _menu_asset_file(path)
    if current != template:
        raise ValueError('private radar placement template changed or is already armed')
    armed = source.radar_placement_scene()
    if armed != render_radar_contact_action(nonce):
        raise ValueError('private radar placement lease differs from the verified motion source')
    return path, template, armed, identity


def _cockpit_crossing_assets():
    ui = _menu_asset_file(ROOT / 'src/authority/lua' / Path(_COCKPIT_CROSSING_UI).name)[0]
    md = _menu_asset_file(ROOT / 'src/authority/md' / Path(_COCKPIT_CROSSING_MD).name)[0]
    if not ui or md.count(_COCKPIT_CROSSING_NONCE) != 1:
        raise ValueError('invalid private cockpit crossing assets')
    return ui, md


def _verify_cockpit_crossing_ui(extension):
    ui, template = _cockpit_crossing_assets()
    installed, _ = _menu_asset_file(extension / _COCKPIT_CROSSING_UI)
    manifest, _ = _menu_asset_file(extension / 'ui.xml')
    row = f'<file name="{_COCKPIT_CROSSING_UI}" />'.encode('ascii')
    motion = b'<file name="ui/company_motion_source.lua" />'
    if installed != ui or manifest.count(row) != 1 or manifest.count(motion) != 1 or manifest.index(row) > manifest.index(motion):
        raise ValueError('private cockpit crossing UI was not installed or changed')
    return template


def _prepare_cockpit_crossing(extension, nonce):
    template = _verify_cockpit_crossing_ui(extension)
    path = (extension / _COCKPIT_CROSSING_MD).absolute()
    current, identity = _menu_asset_file(path)
    if current != template:
        raise ValueError('private cockpit crossing template changed or is already armed')
    return path, template, template.replace(_COCKPIT_CROSSING_NONCE, nonce.encode('ascii')), identity


def _arm_menu_overlay(scene, destination, extension, clear, rollback, arm_windows, clear_windows, nonce):
    path, template, armed, original = scene
    current, identity = _menu_asset_file(path)
    if (current != template or _menu_asset_identity(identity) != _menu_asset_identity(original)
            or os.path.lexists(destination)):
        raise ValueError('private menu template or descriptor changed')
    if arm_windows is not None:
        receipt = arm_windows(nonce)
        rollback.callback(clear_windows, receipt)
        return receipt
    receipt = _MenuMdOverlay(path, template, armed, _replace_menu_asset(path, identity, armed))
    rollback.callback(clear, extension, receipt)
    return receipt


def _clear_menu_md(extension_dir, relative, overlay):
    if overlay is None:
        return
    path = (_extension(extension_dir) / relative).absolute()
    if type(overlay) is not _MenuMdOverlay or path != overlay.path:
        raise ValueError('private menu asset does not belong to this extension')
    current, identity = _menu_asset_file(path)
    if current == overlay.template:
        return
    if current != overlay.armed or _menu_asset_identity(identity) != _menu_asset_identity(overlay.identity):
        raise ValueError('private menu asset belongs to another attempt or was modified')
    _replace_menu_asset(path, identity, overlay.template)


def clear_cockpit_health(extension_dir, overlay):
    """Restore the inert health MD after the matching attempt ends."""
    _clear_menu_md(extension_dir, _COCKPIT_HEALTH_MD, overlay)


def clear_radar_placement(extension_dir, overlay):
    """Withdraw the matching scene's placement lease after the attempt ends."""
    if overlay is not None and os.path.lexists(_extension(extension_dir) / SESSION_DESCRIPTOR):
        raise RuntimeError('withdraw the current menu descriptor before altering radar placement')
    _clear_menu_md(extension_dir, _RADAR_PLACEMENT_MD, overlay)


def clear_cockpit_crossing(extension_dir, overlay):
    """Withdraw the matching Linux scene lease after its descriptor."""
    if overlay is not None and os.path.lexists(_extension(extension_dir) / SESSION_DESCRIPTOR):
        raise RuntimeError('withdraw the current menu descriptor before altering cockpit crossing')
    _clear_menu_md(extension_dir, _COCKPIT_CROSSING_MD, overlay)


def _remove(path):
    if path.is_symlink():
        raise ValueError('private session descriptor must be an ordinary file')
    if os.name == 'nt':
        try:
            path.chmod(stat.S_IREAD | stat.S_IWRITE)
        except FileNotFoundError:
            return
    path.unlink(missing_ok=True)


def clear_session(extension_dir):
    """Withdraw the descriptor after native observation, or before cancellation."""
    _remove(_extension(extension_dir) / SESSION_DESCRIPTOR)


class SessionWatch:
    """Consume only append-only receipts after arming the current attempt."""

    def __init__(self, read_log, bound, status, registry_nonce, index):
        self._read_log = read_log
        self._snapshot = read_log()
        if type(self._snapshot) is not bytes:
            raise ValueError('private session log requires a bytes snapshot')
        self._records = BoundReceiptStream(bound, slot=SLOT, registry_status=status,
                                           registry_nonce=registry_nonce, require_full_inspection=True,
                                           seat_index=index)
        self.registry_status, self.registry_nonce = status, registry_nonce
        self.registry_epoch = status[1]
        self.stage = 0

    def poll(self):
        snapshot = self._read_log()
        if type(snapshot) is not bytes or not snapshot.startswith(self._snapshot):
            raise ValueError('private session log changed')
        complete = self._records.feed(snapshot[len(self._snapshot):])
        self._snapshot = snapshot
        self.stage = 2 if complete else 0
        return complete

    def verify(self):
        if not self.poll():
            raise ValueError('private session log incomplete')

    def allow_seat_handoff(self):
        self._records.allow_seat_handoff()

    @property
    def seat_at_admission(self):
        return self._records.seat_at_admission

    @property
    def seat_status(self):
        return self._records.seat_status
