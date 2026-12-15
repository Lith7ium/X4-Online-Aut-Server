"""Own the loopback receive side of the selected X4 player's read-only sampler."""
import os
import re
import secrets
import select
import socket
import threading
import time

from .company_cockpit_health import CompanyCockpitHealthBridge
from .company_motion_frames import MAX_COUNTER, MAX_SAMPLE_AGE, validate_radar_contact
from .company_motion_trail import FlightTrail
from .company_motion_observer import (MAX_COCKPIT_PILOTS, MAX_OBSERVER_DATAGRAM, MAX_NPC_HEALTH_DATAGRAM,
                                      MAX_NATIVE_DATAGRAM, MAX_ORIENTED_OBSERVER_DATAGRAM,
                                      MAX_ROSTER_SUFFIX_BYTES, MAX_TRAIL_SUFFIX_BYTES,
                                      ROSTER_SAMPLE_SUFFIX, TRAIL_SAMPLE_SUFFIX, CompanyMotionObserver)
from .company_npc_measurement import (NPC_CODE, NPC_INDEX, PILOT_INDEX, RADAR_ENDED,
                                      REGISTRY_EPOCH, SHIELD_PILOTS, measurement_value, native_capture_now)
from .experimental_tcp_motion import ORIENTATION_AXES, check_motion_progress, motion_value


_MAX_SAMPLER_DATAGRAM = 512
_MAX_ORIENTED_SAMPLER_DATAGRAM = 576
_MAX_NPC_AGE = 1.0
_MAX_RADAR_SCOPE_AGE = 0.25
_MAX_RADAR_RANGE = 100_000_000
_RADAR_SECTOR = re.compile(r'[A-Za-z0-9_]{1,128}')
_NATIVE_NUMBER = re.compile(r'-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?')


def _decode_npc_point(fields):
    if len(fields) != 15:
        raise ValueError('malformed local NPC point')
    _, index, code, sector, actor, sequence, attention, *numbers = fields
    if (index != str(NPC_INDEX) or not re.fullmatch(r'[1-9][0-9]{0,2}', sequence)
            or any(len(number) > 30 or not _NATIVE_NUMBER.fullmatch(number) for number in numbers)):
        raise ValueError('invalid local NPC point fields')
    capture_time, game_time, x, y, z, vx, vy, vz = map(float, numbers)
    return measurement_value({
        'epoch': REGISTRY_EPOCH, 'index': NPC_INDEX, 'code': code, 'sector_macro': sector,
        'actor': actor, 'sequence': int(sequence), 'attention': attention,
        'capture_time': capture_time, 'game_time': game_time, 'position': [x, y, z],
        'velocity_m_per_game_second': [vx, vy, vz],
    })


def _npc_progress(sample):
    return sample['actor'], sample['sequence'], sample['capture_time'], sample['game_time']


def validate_playback_index(index, *, company_motion, own_index=None, cockpit_radar_playback=False):
    if type(cockpit_radar_playback) is not bool:
        raise ValueError('cockpit_radar_playback must be a boolean')
    if cockpit_radar_playback and company_motion is not True:
        raise ValueError('cockpit playback requires company motion')
    if index is not None and (
        company_motion is not True or type(index) is not int or not 1 <= index <= 200000 or index == own_index
    ):
        raise ValueError('hull playback requires company motion and a different valid registry index')


def validate_map_marker(enabled, *, company_motion, observed_npc):
    if type(enabled) is not bool or (enabled and (company_motion is not True or observed_npc is not None)):
        raise ValueError('--company-map-marker requires --company-motion and a Company pilot view')


def validate_npc_observation(target, *, company_motion, playback_index=None, cockpit_radar_playback=False,
                             own_index=None):
    """Read one registered NPC while the pilot is in a read-only observation mode."""
    if target is None:
        return None
    if company_motion is not True or playback_index is not None or cockpit_radar_playback:
        raise ValueError('registered NPC observation requires Company motion with ship playback disabled')
    if not isinstance(target, (list, tuple)) or len(target) != 2:
        raise ValueError('registered NPC observation requires an index and ship code')
    index, code = target
    if type(index) is str and re.fullmatch(r'[1-9][0-9]{0,5}', index):
        index = int(index)
    if (type(index) is not int or not 1 <= index <= 200000 or index == own_index
            or type(code) is not str or not re.fullmatch(r'[A-Z0-9]{3}-[A-Z0-9]{3}', code)):
        raise ValueError('invalid registered NPC index or ship code')
    return index, code


class CompanyMotionSource:
    """Poll the latest authenticated sample on the same thread as the game owner."""

    def __init__(self, *, playback_index=None, on_stage=None, cockpit_radar_playback=False, cockpit_max_pilots=None,
                 cockpit_continuous_playback=False, cockpit_native_velocity=False,
                 observed_npc=None, registered_npc_hold_trial=False, registered_npc_alignment_trial=False,
                 registered_npc_local_measurement=False, private_map_marker=False, private_radar_contact=False,
                 private_radar_placement=False, flight_trail_trial=False, sector_visit_trial=False,
                 observe_npc_health=False, sync_npc_shield=False, sync_npc_shooter=False):
        validate_playback_index(playback_index, company_motion=True,
                                cockpit_radar_playback=cockpit_radar_playback)
        if type(cockpit_continuous_playback) is not bool or (cockpit_continuous_playback and
                (not cockpit_radar_playback or playback_index is not None)):
            raise ValueError('Company continuous playback requires automatic cockpit playback')
        if type(cockpit_native_velocity) is not bool or (cockpit_native_velocity and not cockpit_radar_playback):
            raise ValueError('Company native velocity requires cockpit playback')
        if type(private_radar_placement) is not bool or type(private_radar_contact) is not bool:
            raise ValueError('invalid private radar option')
        if (private_radar_contact or private_radar_placement) and (not cockpit_radar_playback or playback_index is not None):
            raise ValueError('private radar contact requires automatic cockpit observation')
        if cockpit_radar_playback:
            if cockpit_max_pilots is None:
                cockpit_max_pilots = 1 if playback_index is not None else MAX_COCKPIT_PILOTS
            if type(cockpit_max_pilots) is not int or not 1 <= cockpit_max_pilots <= MAX_COCKPIT_PILOTS:
                raise ValueError('cockpit_max_pilots must be between 1 and 3')
            if playback_index is not None and cockpit_max_pilots != 1:
                raise ValueError('single playback_index requires cockpit_max_pilots=1')
        else:
            if cockpit_max_pilots is not None:
                raise ValueError('cockpit_max_pilots requires cockpit_radar_playback')
            cockpit_max_pilots = 0
        if on_stage is not None and not callable(on_stage):
            raise ValueError('invalid company motion stage reporter')
        self._on_stage = on_stage
        self._reported_stages = set()
        self._observed_npc = validate_npc_observation(
            observed_npc, company_motion=True, playback_index=playback_index, cockpit_radar_playback=cockpit_radar_playback)
        if type(observe_npc_health) is not bool or (observe_npc_health and self._observed_npc is None):
            raise ValueError('NPC health requires a registered NPC')
        self.npc_health_sink = self._record_npc_health if observe_npc_health else None
        self._npc_health_count = 0
        self._npc_health_last = None
        if type(registered_npc_alignment_trial) is not bool or (registered_npc_alignment_trial and not registered_npc_hold_trial):
            raise ValueError('NPC alignment trial requires its reversible hold')
        self._registered_npc_alignment_trial = registered_npc_alignment_trial
        if type(registered_npc_hold_trial) is not bool or (registered_npc_hold_trial and
                self._observed_npc != (943, 'MFQ-419')):
            raise ValueError('NPC hold trial requires observation of MFQ-419 at index 943')
        self._registered_npc_hold_trial = registered_npc_hold_trial
        if type(registered_npc_local_measurement) is not bool or (registered_npc_local_measurement and (
                self._observed_npc != (NPC_INDEX, NPC_CODE) or registered_npc_hold_trial
                or registered_npc_alignment_trial)):
            raise ValueError('NPC local measurement requires read-only observation of MFQ-419 at index 943')
        self._registered_npc_local_measurement = registered_npc_local_measurement
        if (type(sync_npc_shield) is not bool or type(sync_npc_shooter) is not bool
                or (sync_npc_shield and sync_npc_shooter)):
            raise ValueError('choose exactly one NPC shield trial')
        self._sync_npc_shooter = sync_npc_shooter
        self._sync_npc_shield = sync_npc_shield or sync_npc_shooter
        if self._sync_npc_shield and (
                not observe_npc_health or self._observed_npc != (NPC_INDEX, NPC_CODE)
                or registered_npc_hold_trial or registered_npc_local_measurement):
            raise ValueError('NPC shield sync requires exclusive observation of MFQ-419 with health')
        validate_map_marker(private_map_marker, company_motion=True, observed_npc=self._observed_npc)
        self._private_map_marker = private_map_marker
        self._playback_index = playback_index
        self._cockpit_radar_playback = cockpit_radar_playback
        self._cockpit_max_pilots = cockpit_max_pilots
        self._cockpit_continuous_playback = cockpit_continuous_playback
        self._cockpit_native_velocity = cockpit_native_velocity
        self._private_radar_contact = private_radar_contact or private_radar_placement
        self._private_radar_placement = private_radar_placement
        if type(flight_trail_trial) is not bool:
            raise ValueError('invalid flight trail option')
        if type(sector_visit_trial) is not bool:
            raise ValueError('invalid sector visit option')
        self._sector_visit_trial = sector_visit_trial
        self._visit_start = None
        self.flight_trail = FlightTrail() if flight_trail_trial else None
        self.render_flight_trail = flight_trail_trial and cockpit_continuous_playback and playback_index is None
        self._thread = threading.get_ident()
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            self._socket.bind(('127.0.0.1', 0))
            self._socket.setblocking(False)
            self._lease = secrets.token_hex(16)
            self._generation = secrets.token_hex(16)
            self._nonce = secrets.token_hex(16)
        except BaseException:
            self._socket.close()
            raise
        self._registry = None
        self._previous = self._returned = None
        self._sector_entry = None
        self._motion_gap_count = 0
        self._deferred_motion_sample = None
        self._discard_captured_through = None
        self._peer = None
        self._observer = None
        self._cockpit_health_enabled = False
        self._shield_preview_trial = False
        self._trace_cockpit_health = os.environ.get("X4_AUTHORITY_TRACE_COCKPIT_HEALTH") == "1"
        self._cockpit_health = None
        self._cockpit_health_peer = None
        self._npc_latest = self._npc_accepted = None
        self._npc_ended = False
        self._npc_seat_gap = False
        self._radar_scope = None
        self._radar_scope_through = -1.0
        self._radar_scope_revision = 0
        self._radar_native_revision = 0
        self._radar_native_sector = None
        self._radar_withdrawn = False

    @property
    def socket(self):
        """Pass the bound socket to the platform's owned-X4 peer validator."""
        return self._socket

    @property
    def native_motion_wake_reader(self):
        """Expose readiness only after the normal process peer check has succeeded."""
        self._owner()
        if self._peer is not None and self._socket.fileno() >= 0:
            return self._socket
        return None

    @property
    def native_health_wake_reader(self):
        """Expose the owned UDP socket for readiness during a live health write."""
        self._owner()
        bridge = self._cockpit_health
        if (bridge is not None and self._peer is not None and self._socket.fileno() >= 0
                and bridge.awaiting_native_receipt()):
            return self._socket
        return None

    @property
    def preview_wake_reader(self):
        self._owner()
        bridge = self._cockpit_health
        return bridge.preview_wake_reader if bridge is not None else None

    @property
    def local_generation(self):
        return self._generation

    @property
    def motion_gap_count(self):
        """Local interruptions, including one followed by a pose in the same drain."""
        return self._motion_gap_count

    @property
    def playback_index(self):
        return self._playback_index

    @property
    def private_radar_placement(self):
        return self._private_radar_placement

    @property
    def private_map_marker(self):
        return self._private_map_marker

    @property
    def registered_npc_hold_trial(self):
        return self._registered_npc_hold_trial

    @property
    def registered_npc_alignment_trial(self):
        return self._registered_npc_alignment_trial

    @property
    def registered_npc_local_measurement(self):
        return self._registered_npc_local_measurement

    @property
    def sync_npc_shield(self):
        return self._sync_npc_shield

    @property
    def sync_npc_shooter(self):
        return self._sync_npc_shooter

    @property
    def observed_npc(self):
        return self._observed_npc

    @property
    def cockpit_radar_playback(self):
        return self._cockpit_radar_playback

    @property
    def cockpit_max_pilots(self):
        return self._cockpit_max_pilots

    @property
    def cockpit_native_velocity(self):
        return self._cockpit_native_velocity

    @property
    def registry(self):
        """Verified (registry epoch, selected index), populated by the installer."""
        return self._registry

    def _owner(self):
        if threading.get_ident() != self._thread:
            raise RuntimeError('exclusive company motion owner thread required')

    def enable_cockpit_health(self, *, shield_preview_trial=False):
        self._owner()
        if self.sync_npc_shield:
            raise ValueError('NPC shield sync requires an observer without Company combat')
        if type(shield_preview_trial) is not bool:
            raise ValueError('invalid cockpit shield preview trial setting')
        if self._registry is not None:
            raise ValueError('cockpit health must be staged before Company motion configuration')
        self._cockpit_health_enabled = True
        self._shield_preview_trial = shield_preview_trial

    def npc_shield_md(self, data):
        self._owner()
        marker = b'__NPC_SHIELD_LEASE__'
        pilot = b'__NPC_SHIELD_PILOT__'
        code = b'__NPC_SHIELD_CODE__'
        if (not self.sync_npc_shield or not self._registry or self._registry[0] != REGISTRY_EPOCH
                or self._registry[1] not in SHIELD_PILOTS
                or any(data.count(key) != 1 for key in (marker, pilot, code))):
            raise ValueError('unexpected NPC shield MD source or configuration')
        # A passive observer has no gun script. For a shooter, recheck the closed
        # salvo in both MD phases in case a new hit overtakes the Lua callback.
        start, end = b'<!-- NPC_SHOOTER_ONLY', b'END_NPC_SHOOTER_ONLY -->'
        before, _, remaining = data.partition(start)
        guard, _, after = remaining.partition(end)
        if data.count(start) != 1 or data.count(end) != 1 or not after or not guard.strip():
            raise ValueError('unexpected NPC shooter guard')
        rendered = before + (guard if self.sync_npc_shooter else b'') + after
        index = self._registry[1]
        rendered = rendered.replace(pilot, str(index).encode('ascii')).replace(code, SHIELD_PILOTS[index].encode('ascii'))
        return rendered.replace(marker, self._nonce.encode('ascii'))

    def cockpit_health_md(self, data):
        self._owner()
        marker = b'__COCKPIT_HEALTH_LEASE__'
        if not self._cockpit_health_enabled or self._registry is None or data.count(marker) != 1:
            raise ValueError('unexpected cockpit health MD source or configuration')
        return data.replace(marker, self._nonce.encode('ascii'))

    def bind_cockpit_health(self, credential, *, wake_on_shield_preview=False):
        self._owner()
        if (not self._cockpit_health_enabled or self._registry is None or self._cockpit_health is not None
                or type(credential) is not dict or (credential.get('epoch'), credential.get('index')) != self._registry):
            raise ValueError('cockpit health requires the configured admitted seat')
        preview = {'shield_preview_trial': True} if self._shield_preview_trial else {}
        if wake_on_shield_preview is not False:
            preview['wake_on_shield_preview'] = wake_on_shield_preview
        self._cockpit_health = CompanyCockpitHealthBridge(
            (credential.get('generation'), credential['epoch'], credential['index']),
            trace=self._trace_cockpit_health, **preview)
        return self._cockpit_health

    def configure(self, epoch, index, *, operational_bits=None):
        """Bind this source once to the installed overlay's verified selection."""
        self._owner()
        if (self._registry is not None or self._socket.fileno() < 0 or
                type(epoch) is not str or not re.fullmatch(r'[0-9a-f]{32}', epoch) or
                type(index) is not int or not 1 <= index <= 200000):
            raise ValueError('invalid selected company motion configuration')
        if len({epoch, self._generation, self._lease, self._nonce}) != 4:
            raise RuntimeError('company motion tokens overlap')
        playback_index = self._playback_index
        validate_playback_index(playback_index, company_motion=True, own_index=index)
        if playback_index is not None and (
            type(operational_bits) is not str or playback_index > len(operational_bits)
            or operational_bits[playback_index - 1] != '1'
        ):
            raise ValueError('hull playback target is unavailable in the verified register')
        if self._observed_npc:
            target_index = self._observed_npc[0]
            if (target_index == index or type(operational_bits) is not str
                    or target_index > len(operational_bits) or operational_bits[target_index - 1] != '1'):
                raise ValueError('registered NPC must be a distinct operational entry in the offered checkpoint')
        if self._registered_npc_hold_trial and (epoch, index) != ('26a1a365c66788aa06f0aeb9e18ff62e', 1073):
            raise ValueError('NPC hold trial requires the verified HVC-420 seat in the MFQ-419 test world')
        if self._registered_npc_local_measurement and (epoch, index) != (REGISTRY_EPOCH, PILOT_INDEX):
            raise ValueError('NPC local measurement requires the verified HVC-420 seat in the MFQ-419 test world')
        if self.sync_npc_shield and (epoch != REGISTRY_EPOCH or index not in SHIELD_PILOTS
                                     or operational_bits[index - 1:index] != '1'):
            raise ValueError('NPC shield sync requires an operational test pilot in the MFQ-419 world')
        self._registry = (epoch, index)
        config = {'port': self._socket.getsockname()[1], 'lease': self._lease,
                  'generation': self._generation, 'nonce': self._nonce, 'index': index}
        if self._cockpit_health_enabled:
            config['cockpit_health'] = True
            if self._shield_preview_trial:
                config['shield_preview_trial'] = True
            if self._trace_cockpit_health:
                config['trace_cockpit_health'] = True
        if self._private_map_marker:
            config['private_map_marker'] = True
        if self._observed_npc:
            config['observed_npc_index'], config['observed_npc_code'] = self._observed_npc
        if self.npc_health_sink is not None:
            config['observe_npc_health'] = True
        if self.sync_npc_shield:
            config['sync_npc_shield'] = True
            if self.sync_npc_shooter:
                config['sync_npc_shooter'] = True
        if self._registered_npc_hold_trial:
            config['registered_npc_hold_trial'] = True
        if self.registered_npc_alignment_trial:
            config['registered_npc_alignment_trial'] = True
        if self._registered_npc_local_measurement:
            config['registered_npc_local_measurement'] = True
        if playback_index is not None:
            config['playback_index'] = playback_index
        if self._cockpit_radar_playback:
            config['cockpit_radar_playback'] = True
            config['cockpit_max_pilots'] = self._cockpit_max_pilots
        if self._cockpit_continuous_playback:
            config['cockpit_continuous_playback'] = True
        if self._cockpit_native_velocity:
            config['cockpit_native_velocity'] = True
        if self._private_radar_contact:
            config['private_radar_contact'] = True
        if self._private_radar_placement:
            config['private_radar_placement'] = True
        if self.render_flight_trail:
            config['flight_trail_trial'] = True
        if self._sector_visit_trial:
            config['sector_visit_trial'] = True
        return config

    def _prefix(self):
        return f'C|{self._lease}|{self._generation}|'.encode('ascii')

    def _send_to_peer(self, validate_peer, message):
        self._owner()
        packet = self._prefix() + message.encode('ascii')
        limit = MAX_ORIENTED_OBSERVER_DATAGRAM if message.startswith('REMOTE4|') else MAX_OBSERVER_DATAGRAM
        envelope, history_marker, history = packet.partition(TRAIL_SAMPLE_SUFFIX.encode('ascii'))
        if history_marker and (not self.render_flight_trail or not message.startswith(('REMOTE|', 'REMOTE4|'))
                               or len(packet) > MAX_NATIVE_DATAGRAM or not history
                               or len(history_marker) + len(history) > MAX_TRAIL_SUFFIX_BYTES):
            return False
        base, marker, roster = envelope.partition(ROSTER_SAMPLE_SUFFIX.encode('ascii'))
        if (self._peer is None or len(base) > limit or (marker and (
                not message.startswith(('REMOTE|', 'REMOTE4|'))
                or len(marker) + len(roster) > MAX_ROSTER_SUFFIX_BYTES))):
            return False
        try:
            return (validate_peer(self._peer) is True
                    and self._socket.sendto(packet, self._peer) == len(packet))
        except Exception:
            return False

    def observe(self, validate_peer):
        """Attach the optional observer to this source's authenticated X4 peer."""
        self._owner()
        if self._registry is None or self._observer is not None or not callable(validate_peer):
            raise ValueError('configured company motion source and validator required')
        if self._cockpit_health_enabled:
            self._cockpit_health_peer = validate_peer

        cockpit_slots = self._cockpit_max_pilots if self._cockpit_radar_playback and self._playback_index is None else 0
        timed_npc = self.registered_npc_alignment_trial or self.sync_npc_shield
        timed_index = self._observed_npc[0] if timed_npc else self.playback_index
        self._observer = CompanyMotionObserver(self._registry, lambda message: self._send_to_peer(validate_peer, message),
                                               trial_index=timed_index,
                                               sync_npc_shield=self.sync_npc_shield,
                                               cockpit_playback_slots=cockpit_slots,
                                               private_map_marker=self._private_map_marker,
                                               roster_with_samples=self._cockpit_continuous_playback,
                                               flight_trail_trial=self.render_flight_trail)
        return self._observer

    def observer_stats(self):
        self._owner()
        result = self._observer.stats()
        if self.npc_health_sink is not None:
            result['npc_health_samples'] = self._npc_health_count
            result['last_received_npc_health'] = self._npc_health_last and self._npc_health_last.copy()
        return result

    def _record_npc_health(self, sample, health):
        """Record server evidence only. Never feed an NPC reading to the pilot cockpit."""
        self._owner()
        if self._observer is not None:
            self._observer.correlate_npc_health(sample, self._observed_npc[1], health)
        self._npc_health_count += 1
        self._npc_health_last = dict(health, index=sample['index'], code=self._observed_npc[1],
                                     generation=sample['generation'], sequence=sample['sequence'],
                                     sector_macro=sample['sector_macro'], capture_time=sample['capture_time'])

    def _report_once(self, stage):
        if stage not in self._reported_stages:
            self._reported_stages.add(stage)
            self._on_stage(stage)

    @staticmethod
    def _npc_binding(sample):
        return sample['sector_macro'], sample['index'], sample['actor'], sample['code']

    def _receive_npc_measurement(self, body):
        if not self._registered_npc_local_measurement or self._npc_ended or self._observer is None:
            return
        try:
            fields = body.decode('ascii').split('|')
            if fields[0] == 'NPC_END':
                if fields == ['NPC_END', str(NPC_INDEX), NPC_CODE]:
                    self._npc_latest = RADAR_ENDED
                    self._npc_ended = True
                return
            sample = _decode_npc_point(fields)
        except (UnicodeError, ValueError):
            return  # Malformed diagnostic data cannot stop pilot motion.

        if self._npc_seat_gap or not 0 <= native_capture_now() - sample['capture_time'] <= _MAX_NPC_AGE:
            return
        binding = self._observer.cockpit_binding()
        if binding is not None:
            if binding != self._npc_binding(sample):
                return
            if self._npc_latest is not None and binding != self._npc_binding(self._npc_latest):
                self._npc_latest = None
        actor, sequence, captured, game_time = _npc_progress(sample)
        previous = self._npc_accepted
        if self._npc_latest is not None:
            previous = _npc_progress(self._npc_latest)
        if previous is not None and (actor != previous[0] or sequence <= previous[1]
                                     or captured <= previous[2] or game_time < previous[3]):
            return
        self._npc_latest = sample
        if binding is not None:
            self._npc_accepted = (actor, sequence, captured, game_time)

    def take_npc_measurement(self):
        """Take the latest fresh local radar measurement or its one-shot end."""
        self._owner()
        sample, self._npc_latest = self._npc_latest, None
        if self._observer is None:
            return None
        if sample is None or sample is RADAR_ENDED:
            return sample
        now = native_capture_now()
        if not 0 <= now - sample['capture_time'] <= _MAX_NPC_AGE:
            return None
        if self._observer.cockpit_binding() != self._npc_binding(sample):
            return None
        self._npc_accepted = _npc_progress(sample)
        return sample

    def radar_contact_scope(self):
        """Return the current private cockpit range in the game owner's local clock."""
        self._owner()
        scope = self._radar_scope
        if scope is not None and not 0 <= native_capture_now() - scope[2] <= _MAX_RADAR_SCOPE_AGE:
            self._radar_scope = None
        return self._radar_scope

    def _clear_radar_scope(self, through):
        self._radar_scope = None
        self._radar_scope_through = max(self._radar_scope_through, through)

    def radar_placement_scene(self):
        from .company_radar_contact_scene import render_radar_contact_action
        self._owner()
        if not self.private_radar_placement or self._registry is None:
            raise ValueError('radar placement requires a configured test cockpit')
        return render_radar_contact_action(self._nonce)

    def forward_radar_contact(self, contact, validate_peer):
        """Deliver a verified result to the X4 cockpit that supplied the current scope."""
        self._owner()
        if not self.private_radar_placement or self._observer is None:
            return False
        validate_radar_contact(contact)
        scope = self.radar_contact_scope()
        index = contact['index']
        roster_revision = self._observer.placement_roster_revision(index)
        if scope is None or scope[0] != contact['sector_macro'] or roster_revision is None:
            return False
        epoch, own_index = self._registry
        if own_index == index:
            return False
        # X4 and its launcher share the same native clock on this machine.
        expires_at = native_capture_now() + 0.5
        fields = ('RADAR_CONTACT', epoch, index, contact['code'], contact['generation'], scope[0],
                  contact['sector_revision'], contact['sequence'], contact['x'], contact['y'], contact['z'],
                  self._radar_native_revision, format(expires_at, '.17g'), roster_revision)
        if 'visit_start_sequence' in contact:
            fields += (contact['visit_start_sequence'],)
        return self._send_to_peer(validate_peer, '|'.join(map(str, fields)))

    def _receive_radar_scope(self, body):
        if not self._private_radar_contact or self._observer is None:
            return
        fields = body.decode('ascii').split('|') if body.isascii() else ()
        if len(fields) != 8:
            return
        _, nonce, epoch, index, revision, sector, radius, stamp = fields
        if ((nonce, epoch, index) != (self._nonce, self._registry[0], str(self._registry[1]))
                or not re.fullmatch(r'[1-9][0-9]{0,15}', revision)
                or any(len(value) > 30 or not _NATIVE_NUMBER.fullmatch(value) for value in (radius, stamp))):
            return
        revision, radius, stamp = int(revision), float(radius), float(stamp)
        now = native_capture_now()
        if (not self._radar_native_revision <= revision <= MAX_COUNTER
                or not 0 <= stamp <= 1e12 or stamp <= self._radar_scope_through
                or not 0 <= now - stamp <= _MAX_RADAR_SCOPE_AGE):
            return
        if sector == '-' and radius == 0:
            self._clear_radar_scope(stamp)
            self._radar_native_revision, self._radar_native_sector = revision, None
            self._radar_withdrawn = True
            return
        if not _RADAR_SECTOR.fullmatch(sector) or not 0 < radius <= _MAX_RADAR_RANGE:
            return
        if revision == self._radar_native_revision and (self._radar_withdrawn or sector != self._radar_native_sector):
            return
        if (self._previous is not None and stamp <= self._previous['capture_time']
                and sector != self._previous['sector_macro']):
            return
        if self.radar_contact_scope() is None or revision != self._radar_native_revision:
            self._radar_scope_revision += 1
        self._radar_scope = (sector, radius, stamp, self._radar_scope_revision)
        self._radar_scope_through = stamp
        self._radar_native_revision, self._radar_native_sector = revision, sector
        self._radar_withdrawn = False

    def discard_pending_motion(self):
        """Drop the held pose and ignore queued samples captured at or before this transition."""
        self._owner()
        self._deferred_motion_sample = self._returned = None
        self._sector_entry = None
        if self.flight_trail is not None:
            self.flight_trail.clear()
        self._discard_captured_through = native_capture_now()
        if self._private_radar_contact:
            self._clear_radar_scope(self._discard_captured_through)
        return True

    def coalesced_return(self, acknowledged, latest):
        """Identify a return even if the other sector never reached the wire.

        A pause, a GAP or a missing velocity alone cannot prove a sector visit.
        Only retain the sequence numbers on either side of the last observed
        change. No intermediate position is replayed.
        """
        self._owner()
        if self._sector_entry is None or latest['sector_macro'] != acknowledged['sector_macro']:
            return None
        sector, away, returned = self._sector_entry
        if sector == latest['sector_macro'] and acknowledged['sequence'] < away < returned <= latest['sequence']:
            return [away, returned]
        return None

    def _read_visit_start(self, field, sample):
        """Check the Lua measurement boundary before changing local history."""
        if not re.fullmatch(r'[1-9][0-9]{0,15}', field):
            raise ValueError('invalid local sector visit start')
        start = int(field)
        if start > sample['sequence']:
            raise ValueError('local sector visit starts after the sample')
        previous = self._previous
        if previous is not None:
            same_sector = previous['sector_macro'] == sample['sector_macro']
            if start == self._visit_start:
                if not same_sector:
                    raise ValueError('local sector changed without a new visit')
            elif start <= previous['sequence']:
                raise ValueError('impossible local sector visit boundary')
            elif same_sector and start == previous['sequence'] + 1:
                raise ValueError('return visit requires an intervening measurement')
        return start

    def poll(self, validate_peer):
        """Return the latest new real-time sample, or None. validate_peer takes (IPv4, port)."""
        self._owner()
        if self._registry is None or not callable(validate_peer):
            raise ValueError('configured company motion source and validator required')
        if self._cockpit_health is not None:
            self._cockpit_health.drain_preview_wake()
        deferred, self._deferred_motion_sample = self._deferred_motion_sample, None
        newest = deferred
        checked_peer = None
        prefix = self._prefix()
        packet_limit = (MAX_ORIENTED_OBSERVER_DATAGRAM if self._observer is not None
                        else _MAX_ORIENTED_SAMPLER_DATAGRAM)
        if self.npc_health_sink is not None:
            packet_limit = MAX_NPC_HEALTH_DATAGRAM
        if self._observer is not None:
            self._observer.expire()
        drain_limit = 64 if self._cockpit_max_pilots > 1 else 32
        for _ in range(drain_limit):
            try:
                raw, address = self._socket.recvfrom(packet_limit + 1)
            except BlockingIOError:
                break
            except OSError as error:
                if ((self._observer is not None or self._registered_npc_local_measurement)
                        and getattr(error, 'winerror', None) == 10040):
                    continue  # An oversized datagram is discarded by Winsock.
                raise
            if not raw.startswith(prefix) or address[0] != '127.0.0.1':
                continue
            if self._on_stage is not None:
                self._report_once('first_local_motion_datagram_matched')
            if checked_peer != address:
                if self._peer is not None and address != self._peer:
                    continue
                if validate_peer(address) is not True:
                    continue
                checked_peer = self._peer = address
                if self._on_stage is not None:
                    self._report_once('first_local_motion_peer_verified')
            body = raw[len(prefix):]
            kind = body.partition(b'|')[0]
            if self._private_radar_contact and kind == b'RADAR_SCOPE':
                if len(raw) <= MAX_OBSERVER_DATAGRAM:
                    self._receive_radar_scope(body)
                continue
            if self._cockpit_health is not None and kind == b'HEALTH_RESULT':
                if len(raw) <= MAX_OBSERVER_DATAGRAM and body.isascii():
                    self._cockpit_health.native_result(body.decode('ascii').split('|'))
                continue
            if kind in (b'NPC_POINT', b'NPC_END'):
                if len(raw) <= MAX_OBSERVER_DATAGRAM:
                    self._receive_npc_measurement(body)
                continue
            if self._observer is not None and kind not in (b'GAP', b'SAMPLE3', b'SAMPLE4'):
                limit = MAX_ORIENTED_OBSERVER_DATAGRAM if kind == b'SEEN4' else MAX_OBSERVER_DATAGRAM
                if kind == b'SEENHP' and self.npc_health_sink is not None:
                    limit = MAX_NPC_HEALTH_DATAGRAM
                elif kind not in (b'VIEW', b'SEEN', b'SEEN4', b'MAP_RESULT'):
                    continue
                if len(raw) <= limit:
                    try:
                        fields = body.decode('ascii').split('|')
                    except UnicodeDecodeError:
                        continue
                    self._observer.receive(fields)
                continue
            fields = body.decode('ascii').split('|')
            if fields == ['GAP']:
                self._motion_gap_count += 1
                if self.flight_trail is not None:
                    self.flight_trail.clear()
                if self._cockpit_health is not None:
                    self._cockpit_health.on_gap()
                newest = None
                self._returned = None
                self._npc_seat_gap = True
                if self._private_radar_contact:
                    self._clear_radar_scope(native_capture_now())
                if self._npc_latest is not RADAR_ENDED:
                    self._npc_latest = None
                continue
            oriented = kind == b'SAMPLE4'
            limit = _MAX_ORIENTED_SAMPLER_DATAGRAM if oriented else _MAX_SAMPLER_DATAGRAM
            expected_fields = (17 if oriented else 14) + int(self._sector_visit_trial)
            if kind not in (b'SAMPLE3', b'SAMPLE4') or len(raw) > limit or len(fields) != expected_fields:
                raise ValueError('invalid local company motion packet')
            _, epoch, index, sequence, sector, source_time, capture_time, x, y, z, vx, vy, vz = fields[:13]
            if (fields[-1] != '' or not re.fullmatch(r'[1-9][0-9]{0,15}', sequence)
                    or not re.fullmatch(r'[1-9][0-9]{0,5}', index)
                    or (epoch, int(index)) != self._registry):
                raise ValueError('foreign local company motion sample')
            rate = None if (vx, vy, vz) == ('-', '-', '-') else dict(zip('xyz', map(float, (vx, vy, vz))))
            sample = {
                'version': 4 if oriented else 3, 'epoch': epoch, 'generation': self._generation,
                'index': int(index), 'sequence': int(sequence), 'sector_macro': sector,
                'source_time': float(source_time), 'capture_time': float(capture_time),
                'x': float(x), 'y': float(y), 'z': float(z), 'real_velocity': rate,
            }
            if oriented:
                angles = fields[13:16]
                if any(not _NATIVE_NUMBER.fullmatch(angle) for angle in angles):
                    raise ValueError('invalid local company motion orientation')
                sample['orientation'] = dict(zip(ORIENTATION_AXES, map(float, angles)))
            sample = motion_value(sample, allow_v4=True)
            if (self._discard_captured_through is not None
                    and sample['capture_time'] <= self._discard_captured_through):
                continue
            if self._previous is not None and sample['sequence'] <= self._previous['sequence']:
                continue
            visit_start = self._read_visit_start(fields[-2], sample) if self._sector_visit_trial else None
            if self._previous is not None:
                new_visit = visit_start != self._visit_start
                changed_sector = sample['sector_macro'] != self._previous['sector_macro']
                if changed_sector or new_visit:
                    sample['real_velocity'] = None
                check_motion_progress(sample, self._previous)
                if new_visit:
                    # The immediately preceding measurement belongs to the
                    # previous sector, even when both datagrams were lost.
                    self._sector_entry = (sample['sector_macro'], visit_start - 1, visit_start)
                elif changed_sector:
                    self._sector_entry = (sample['sector_macro'], self._previous['sequence'], sample['sequence'])
            self._visit_start = visit_start
            if (self._radar_scope is not None and sample['capture_time'] >= self._radar_scope[2]
                    and sample['sector_macro'] != self._radar_scope[0]):
                self._clear_radar_scope(sample['capture_time'])
            self._previous = newest = sample
            if self.flight_trail is not None:
                self.flight_trail.record(sample)
            self._npc_seat_gap = False
            if self._on_stage is not None:
                self._report_once('first_local_own_pose_validated')
        if newest is not None:
            if select.select([self._socket], [], [], 0)[0]:
                self._deferred_motion_sample = newest
                return None  # Later datagrams may supersede this pose or contain GAP.
            if newest is deferred and (
                    not 0 <= native_capture_now() - newest['capture_time'] < MAX_SAMPLE_AGE
                    or checked_peer is None and validate_peer(self._peer) is not True):
                newest = None
        if newest is not None:
            # A coalesced first sample or sector transition has no rate in the
            # receiver's frame until a preceding observation in that frame.
            frame = (newest['sector_macro'], self._visit_start)
            if self._returned != frame:
                newest = dict(newest, real_velocity=None)
            self._returned = frame
        if self._cockpit_health is not None:
            if newest is not None:
                self._cockpit_health.on_sample(newest)
            self._cockpit_health.deliver(lambda message: self._send_to_peer(validate_peer, message))
        return newest

    def close(self):
        self._owner()
        self._deferred_motion_sample = None
        self._npc_latest = None
        self._radar_scope = None
        if self._cockpit_health is not None:
            self._cockpit_health.close()
            if self._cockpit_health_peer is not None:
                self._cockpit_health.deliver(lambda message: self._send_to_peer(self._cockpit_health_peer, message))
        self._socket.close()
