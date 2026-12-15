"""Local backend for the pinned TLS movement service, polled by the world owner."""
from collections import deque
from collections.abc import Callable
import copy
from dataclasses import asdict, dataclass, field
from functools import cached_property
from itertools import islice
import hmac
import math
import re
import secrets
import socket
import threading
import time

from .company_limits import MAX_COCKPIT_PLAYBACK_PILOTS
from .company_motion_timing import MotionTransportTrace
from .company_motion_trail import compact_point, validate_trail
from .company_ships import _DISPLAY_CODE
from .company_npc_measurement import MEASUREMENT_KIND, NpcMeasurementIngress
from .experimental_tcp_motion import REAL_TIME_MOTION_VERSIONS, check_motion_progress, motion_value
from .company_motion_frames import (MAX_PEERS, MAX_COUNTER, MAX_SAMPLE_AGE, OBSERVER_SNAPSHOT_CREDIT, SECTOR, encode_frame,
                                    COMPANY_KNOWLEDGE_BATCH, MAX_COMPANY_KNOWLEDGE, company_knowledge_rows,
                                    normalize_views, npc_health_target, npc_health_value, read_frames, view_matches)

_HEX32 = re.compile(r'[0-9a-f]{32}')
_TICKET = re.compile(r'[0-9a-f]{64}')
_RADAR_QUERY_MAX_WAIT = 1.0
_RADAR_PLACEMENT_MAX_INPUT_AGE = 0.25
# A native ship identity can bridge one sector transfer, never an entire session.
_RADAR_IDENTITY_MAX_AGE = 10.0
_RADAR_MAX_UNEXPLAINED_STEP_M = 50.0


@dataclass
class _MotionTraffic:
    channel_bindings: int = 0
    samples_accepted: int = 0
    samples_with_velocity: int = 0
    max_source_step_metres: float | None = None
    max_reported_speed_mps: float | None = None
    view_updates: int = 0
    nonempty_view_updates: int = 0
    snapshot_receipts: int = 0
    peak_snapshots_awaiting_receipt: int = 0
    last_received_ship_index: int | None = None

    def record_source(self, sample, previous):
        self.samples_accepted += 1
        velocity = sample['real_velocity']
        if velocity is not None:
            self.samples_with_velocity += 1
            speed = math.hypot(velocity['x'], velocity['y'], velocity['z'])
            if self.max_reported_speed_mps is None or speed > self.max_reported_speed_mps:
                self.max_reported_speed_mps = speed

        if previous is not None and previous['sector_macro'] == sample['sector_macro']:
            step = math.hypot(sample['x'] - previous['x'], sample['y'] - previous['y'],
                              sample['z'] - previous['z'])
            if self.max_source_step_metres is None or step > self.max_source_step_metres:
                self.max_source_step_metres = step


@dataclass
class _Grant:
    handle: int
    ticket: str = field(repr=False)
    index: int
    epoch: str
    generation: str
    last_sample: dict | None = None
    last_accepted: dict | None = None
    last_accepted_window: int | None = None
    last_sequence: int = 0
    sector_revision: int = 0
    visit_start_sequence: int | None = None
    helm_continuity: int = 0
    radar_identity: "ConfirmedPilotPose | None" = None
    previous_radar_sample: dict | None = None
    visible_until: float = 0
    stationary_since_sequence: int = 0
    trial_route: tuple | None = None
    cockpit_routes: dict = field(default_factory=dict)
    traffic: _MotionTraffic = field(default_factory=_MotionTraffic)

    @cached_property
    def combat_ticket(self):
        from .company_combat_service import derive_combat_ticket
        return derive_combat_ticket(self.ticket)

    @property
    def combat_binding(self):
        return self.generation, self.epoch, self.index

    def traffic_summary(self):
        position = None
        if self.last_accepted is not None:
            position = {key: self.last_accepted[key] for key in ('sector_macro', 'x', 'y', 'z')}
            position['window'] = self.last_accepted_window
        return {'participant_handle': self.handle, 'ship_index': self.index,
                'last_source_sequence': self.last_sequence, 'last_accepted_position': position,
                **asdict(self.traffic)}


@dataclass
class _Peer:
    connection: socket.socket
    bind_deadline: float
    grant: _Grant | None = None
    incoming: bytearray = field(default_factory=bytearray, repr=False)
    outgoing: bytes = field(default=b'', repr=False)
    notices: deque = field(default_factory=deque)
    latest: dict = field(default_factory=dict)
    delivered: dict = field(default_factory=dict)
    hidden: set = field(default_factory=set)
    trial_index: int | None = None
    cockpit_playback_limit: int = 0
    pilot_roster: bool = False
    route_reset: bool = False
    radar_contact: bool = False
    radar_visit_start: bool = False
    coalesced_return: bool = False
    flight_trail: bool = False
    npc_health_target: tuple[int, str] | None = None
    npc_health_after_view: bool = False
    npc_view_started_at: float | None = None
    trail_anchors: dict = field(default_factory=dict)
    trail_pending: dict[int, dict] = field(default_factory=dict)
    radar_query: tuple | None = None
    radar_request_id: int = 0
    last_pilot_roster: tuple | None = None
    knowledge_sent: set | None = None
    knowledge_due: float = 0.0
    resuming: tuple | None = None
    resuming_routes: dict = field(default_factory=dict)
    snapshot_credit: int = 1
    awaiting_ack: dict[int, tuple[int, int, str, int]] = field(default_factory=dict)
    source_ack: bytes = b''
    view_id: int = 0
    views: dict = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AcceptedCompanyMotion:
    """One accepted real-time pilot sample, in the server's receive clock domain."""

    handle: int
    window: int
    accepted_at: float
    _sample: dict = field(repr=False)
    sector_revision: int = 0

    @property
    def index(self):
        return self._sample['index']

    @property
    def sample(self):
        return copy.deepcopy(self._sample)


@dataclass(frozen=True, slots=True)
class ConfirmedPilotPose:
    """An owned server X4 read, with both times on the provider's monotonic clock."""

    handle: int
    window: int
    epoch: str
    index: int
    generation: str
    sector_macro: str
    sector_revision: int
    sequence: int
    code: str
    position: tuple[float, float, float]
    accepted_at: float
    confirmed_at: float
    radar_range_m: float | None = None  # Same owned native reply as position, timestamped at confirmed_at.


@dataclass(frozen=True, slots=True)
class ProspectiveRadarContact:
    observer: ConfirmedPilotPose
    source: ConfirmedPilotPose
    distance_m: float
    radar_range_m: float
    radar_read_at: float
    placement_sequence: int
    placement_position: tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class NPCMotionBinding:
    """One provider-owned observation lifetime, without pilot authorization."""

    epoch: str
    index: int
    ship_code: str
    generation: str
    window: int


@dataclass
class _NPCObservation:
    binding: NPCMotionBinding
    reservation_guard: Callable[[], bool] = field(repr=False)
    last_sample: dict | None = None
    health: dict | None = None
    visible_until: float = 0
    sector_revision: int = 0


class CompanyMotionService:
    """Authorize a stream for one admitted ship and coalesce unsent views by ship.

    All methods run on the supervisor thread. The TLS gateway on the same public
    port connects only to this loopback listener. Control-session cleanup revokes
    its grant; a movement socket closure cannot remove a player from the world.
    A source acknowledgement confirms transport acceptance. The world owner
    separately takes and settles samples before any native pause and save.
    """
    def __init__(self, *, application_drops=None, npc_measurement=None, radar_contact_trial=False,
                 flight_trail_trial=False, radar_readback_time_trial=False, snapshot_credit_trial=False,
                 radar_pilot_placement_trial=False, live_pilot_radar_trial=False, transport_trace=None,
                 coalesced_return_trial=False, company_knowledge=None):
        if company_knowledge is not None and not callable(company_knowledge):
            raise ValueError('Company knowledge requires a snapshot reader')
        self._company_knowledge = company_knowledge
        self._knowledge_snapshot = ()
        self.company_knowledge_errors = 0
        if type(coalesced_return_trial) is not bool:
            raise ValueError('invalid coalesced return trial setting')
        self._coalesced_return_trial = coalesced_return_trial
        if transport_trace is not None and type(transport_trace) is not MotionTransportTrace:
            raise ValueError('invalid private motion transport trace')
        self._transport_trace = transport_trace
        if npc_measurement is not None and type(npc_measurement) is not NpcMeasurementIngress:
            raise ValueError('invalid private NPC measurement ingress')
        if type(radar_contact_trial) is not bool:
            raise ValueError('invalid radar contact trial setting')
        if type(radar_readback_time_trial) is not bool or (radar_readback_time_trial and not radar_contact_trial):
            raise ValueError('radar readback timing requires the radar contact trial')
        self._radar_readback_time_trial = radar_readback_time_trial
        if (type(radar_pilot_placement_trial) is not bool
                or (radar_pilot_placement_trial and not radar_readback_time_trial)):
            raise ValueError('pilot radar placement requires the native readback timing trial')
        self._radar_pilot_placement_trial = radar_pilot_placement_trial
        if (type(live_pilot_radar_trial) is not bool
                or (live_pilot_radar_trial and not radar_pilot_placement_trial)):
            raise ValueError('live pilot radar requires the pilot placement trial')
        self._live_pilot_radar_trial = live_pilot_radar_trial
        if type(flight_trail_trial) is not bool:
            raise ValueError('invalid flight trail trial setting')
        self._flight_trail_trial = flight_trail_trial
        if type(snapshot_credit_trial) is not bool:
            raise ValueError('invalid snapshot credit trial setting')
        self._snapshot_credit_trial = snapshot_credit_trial
        self._radar_poses = {} if radar_contact_trial else None
        self._npc_measurement = npc_measurement
        self._application_drops = application_drops
        if application_drops is not None:
            application_drops.update(last_reason=None, by_reason={})
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.listener.bind(('127.0.0.1', 0))
            self.listener.listen(MAX_PEERS)
            self.listener.setblocking(False)
        except BaseException:
            self.listener.close()
            raise
        self.port = self.listener.getsockname()[1]
        self._grants = {}
        self._closed_traffic = deque(maxlen=MAX_PEERS)
        self._closed_grants = 0
        self._tickets = {}
        self._peers = {}
        self._owner = threading.current_thread()
        self._application_pending = {}
        self._application_batch = {}
        self._npc_observations: dict[int, _NPCObservation] = {}
        self.running = False
        self.window = 0
        self.accepted_samples = 0
        self.samples_with_velocity = 0
        self.last_ship_position = None

    @property
    def radar_contact_enabled(self):
        return self._radar_poses is not None

    def _radar_grant_current(self, pose, now):
        grant = self._grants.get(pose.handle)
        return (self.running and self.window == pose.window and grant is not None
                and (grant.index, grant.epoch, grant.generation) == (pose.index, pose.epoch, pose.generation)
                and grant.sector_revision == pose.sector_revision and grant.last_sample is not None
                and grant.visible_until > now and grant.last_sample['sector_macro'] == pose.sector_macro)

    def invalidate_radar_pose(self, record, *, moving=False):
        """A possible native write or unavailable native ship invalidates its old proof."""
        self._check_owner()
        if self._radar_poses is None:
            return
        grant = self._grants.get(record.handle)
        if (not moving and grant is not None and grant.generation == record.sample['generation']
                and record.window == self.window):
            grant.radar_identity = None
        proof = self._radar_poses.get(record.handle)
        if (proof is not None and proof.window == record.window and proof.index == record.index
                and proof.generation == record.sample['generation']):
            del self._radar_poses[record.handle]

    def record_confirmed_radar_pose(self, record, *, position, code, radar_range_m=None, native_read_at=None):
        """Accept a successful native read of this application, never a network source ACK."""
        self._check_owner()
        if self._radar_poses is None or not self.running or not self._owns_application(record):
            return
        now = time.monotonic()
        if self._radar_readback_time_trial:
            if (type(native_read_at) not in (int, float) or not record.accepted_at <= native_read_at <= now
                    or now - native_read_at >= MAX_SAMPLE_AGE):
                return
            confirmed_at = native_read_at
        else:
            if not self._fresh(record, now):
                return
            confirmed_at = now
        sample = record.sample
        if (type(position) is not tuple or len(position) != 3 or not all(
                type(value) in (int, float) and -1e7 <= value <= 1e7 for value in position)
                or not isinstance(code, str) or not _DISPLAY_CODE.fullmatch(code)):
            return
        if type(radar_range_m) not in (int, float) or not 0 < radar_range_m < math.inf:
            radar_range_m = None
        proof = ConfirmedPilotPose(
            record.handle, record.window, sample['epoch'], record.index, sample['generation'], sample['sector_macro'],
            record.sector_revision, sample['sequence'], code, position, record.accepted_at, confirmed_at, radar_range_m)
        if self._radar_grant_current(proof, now):
            self._radar_poses[record.handle] = proof
            if self._live_pilot_radar_trial:
                self._grants[record.handle].radar_identity = proof

    def _current_radar_pose(self, handle, now, *, target=False):
        pose = self._radar_poses.get(handle) if self._radar_poses is not None else None
        if (pose is not None and 0 <= now - pose.confirmed_at < MAX_SAMPLE_AGE
                and ((target and self._radar_readback_time_trial) or self._fresh(pose, now))
                and self._radar_grant_current(pose, now)):
            return pose

    def confirmed_radar_pose(self, handle):
        """Return the latest current native proof for the admitted handle."""
        self._check_owner()
        return self._current_radar_pose(handle, time.monotonic())

    def prospective_radar_contact(self, observer, target_handle, *, radar_range_m, radar_read_at):
        """Evaluate a recent owner-verified radius tied to this exact observer pose.

        The radius reader supplies provider-monotonic receipt time and must
        authenticate its own native reading. This function sends nothing.
        """
        self._check_owner()
        now = time.monotonic()
        if (type(observer) is not ConfirmedPilotPose or self._current_radar_pose(observer.handle, now) is not observer
                or observer.radar_range_m is None
                or type(radar_range_m) not in (int, float) or not 0 < radar_range_m < math.inf
                or type(radar_read_at) not in (int, float) or not observer.confirmed_at <= radar_read_at <= now
                or now - radar_read_at >= MAX_SAMPLE_AGE):
            return None
        source = self._current_radar_pose(target_handle, now, target=True) if type(target_handle) is int else None
        if (source is None or source.index == observer.index or source.epoch != observer.epoch
                or source.sector_macro != observer.sector_macro):
            return None
        distance = math.dist(observer.position, source.position)
        effective_range = min(observer.radar_range_m, radar_range_m)
        if distance > effective_range:
            return None
        placement_sequence, placement_position = source.sequence, source.position
        if self._radar_readback_time_trial:
            # The native target position can lag a turning or departing pilot.
            # Compare the live positions as well, including a moving observer.
            target_grant = self._grants[target_handle]
            observer_grant = self._grants[observer.handle]
            latest_target = tuple(target_grant.last_sample[axis] for axis in 'xyz')
            latest_observer = tuple(observer_grant.last_sample[axis] for axis in 'xyz')
            if (not 0 < target_grant.visible_until - now <= MAX_SAMPLE_AGE
                    or target_grant.last_sequence < source.sequence
                    or math.dist(observer.position, latest_target) > effective_range
                    or math.dist(latest_observer, latest_target) > effective_range):
                return None
            if (self._radar_pilot_placement_trial and source.sector_revision > 0
                    and target_grant.last_sequence > source.sequence):
                # Identity and the server ship's location still come from X4. Only
                # the observer's placement advances to the newer in-range pilot row.
                accepted_at = target_grant.visible_until - MAX_SAMPLE_AGE
                sample = target_grant.last_sample
                if (target_grant.last_accepted_window != self.window
                        or not 0 <= now - accepted_at <= _RADAR_PLACEMENT_MAX_INPUT_AGE
                        or sample['sequence'] != target_grant.last_sequence):
                    return None
                placement_sequence, placement_position = sample['sequence'], latest_target
        return ProspectiveRadarContact(observer, source, distance, effective_range, radar_read_at,
                                       placement_sequence, placement_position)

    def install_npc_measurement(self, measurement):
        """Install the private receiver before any participant admission."""
        self._check_owner()
        if (type(measurement) is not NpcMeasurementIngress or self._npc_measurement is not None
                or self.running or self._grants or self._peers):
            raise ValueError('private NPC measurement must be configured before admission')
        self._npc_measurement = measurement

    def admit(self, handle, attempt_id, ship_index, sector_macro, session_epoch, registry_epoch):
        self._check_owner()
        if (type(handle) is not int or handle < 1 or handle in self._grants or
                len(self._grants) >= MAX_PEERS or
                type(ship_index) is not int or not 1 <= ship_index <= 200000 or
                any(not isinstance(token, str) or not _HEX32.fullmatch(token)
                    for token in (attempt_id, session_epoch, registry_epoch)) or
                not isinstance(sector_macro, str) or not SECTOR.fullmatch(sector_macro) or
                any(grant.index == ship_index for grant in self._grants.values())):
            raise ValueError('invalid participant movement grant')
        # A previous source may have left over a failed control link. A new
        # owner ends its remaining route metadata before receiving authority.
        observation = self._npc_observations.get(ship_index)
        if observation is not None:
            self.withdraw_npc_source(observation.binding)
        else:
            self._retire_sample(ship_index)
        grant = _Grant(handle, secrets.token_hex(32), ship_index, registry_epoch, secrets.token_hex(16))
        # A previous grant's sealed sample cannot move a reassigned ship.
        pending = self._application_pending.pop(ship_index, None)
        if pending is not None:
            self._record_drop('queued_reassigned', pending, time.monotonic())
        self._application_batch.pop(ship_index, None)
        self._grants[handle] = self._tickets[grant.ticket] = grant
        return {'ticket': grant.ticket, 'epoch': grant.epoch, 'generation': grant.generation,
                'index': ship_index, 'session_epoch': session_epoch}

    def current_combat_grant(self, ticket):
        """Resolve a combat credential throughout the life of its pilot's admission."""
        self._check_owner()
        if type(ticket) is str and _TICKET.fullmatch(ticket):
            for grant in self._grants.values():
                if hmac.compare_digest(ticket, grant.combat_ticket):
                    return grant.combat_binding
        return None

    def combat_helm_current(self, binding):
        """A running world and a recent controlled-ship sample are required to fire."""
        self._check_owner()
        now = time.monotonic()
        return self.running and any(
            grant.combat_binding == binding and grant.last_sample is not None and now < grant.visible_until
            for grant in self._grants.values()
        )

    def current_pvp_burst_pair(self, binding, target_index):
        """Return the two live helm admissions and the current running window."""
        self._check_owner()
        if not self.running or target_index == binding[2]:
            return None
        now = time.monotonic()
        active = {grant.index: grant for grant in self._grants.values()
                  if grant.epoch == binding[1] and grant.last_sample is not None and now < grant.visible_until}
        shooter, target = active.get(binding[2]), active.get(target_index)
        if shooter is None or shooter.combat_binding != binding or target is None:
            return None
        if shooter.last_sample['sector_macro'] != target.last_sample['sector_macro']:
            return None
        # A ship may leave and return between two combat polls. Its sector revision
        # still distinguishes a new encounter with the same pilot and ship.
        return self.window, binding, target.combat_binding, shooter.sector_revision, target.sector_revision

    def sole_combat_helm(self, binding):
        """Identify the sole pilot's uninterrupted control of this ship in this sector."""
        self._check_owner()
        if not self.running or len(self._grants) != 1:
            return None
        shooter = next(iter(self._grants.values()))
        if (shooter.combat_binding != binding or shooter.last_sample is None
                or shooter.visible_until <= time.monotonic()):
            return None
        return self.window, binding, shooter.sector_revision, shooter.helm_continuity

    def npc_combat_helm(self, binding, target_index):
        """Identify a continuous encounter between a live helm and a provider NPC."""
        self._check_owner()
        if not self.running or type(target_index) is not int:
            return None
        target = self._npc_observations.get(target_index)
        if target is None or target.last_sample is None:
            return None
        shooter = next((grant for grant in self._grants.values() if grant.combat_binding == binding), None)
        now = time.monotonic()
        if (shooter is None or shooter.last_sample is None or shooter.visible_until <= now
                or target.binding.epoch != shooter.epoch or target.visible_until <= now
                or target.last_sample['sector_macro'] != shooter.last_sample['sector_macro']
                or not self._npc_available(target)):
            return None
        return (self.window, binding, shooter.sector_revision, shooter.helm_continuity,
                target.binding, target.sector_revision)

    def combat_grant_current(self, binding):
        """Check pilot generation and ship assignment independently of sample age."""
        self._check_owner()
        return any(grant.combat_binding == binding for grant in self._grants.values())

    def register_npc_source(self, registry_epoch, ship_index, ship_code, *, reservation_guard):
        """Register one trusted local observation for the current running world.

        The provider verifies the registry identity and supplies a read-only
        guard that returns True while the NPC remains verified and unreserved.
        """
        self._check_owner()
        if (not self.running or self.listener.fileno() < 0
                or type(registry_epoch) is not str or not _HEX32.fullmatch(registry_epoch)
                or type(ship_index) is not int or not 1 <= ship_index <= 200000
                or ship_index in self._npc_observations
                or type(ship_code) is not str or not _DISPLAY_CODE.fullmatch(ship_code)
                or not callable(reservation_guard)
                or any(grant.index == ship_index for grant in self._grants.values())
                or ship_index in self._application_pending or ship_index in self._application_batch
                or reservation_guard() is not True):
            raise ValueError('invalid or unavailable provider NPC observation')
        binding = NPCMotionBinding(registry_epoch, ship_index, ship_code, secrets.token_hex(16), self.window)
        # A recently departed pilot may still have a retained visibility route.
        self._retire_sample(ship_index)
        self._npc_observations[ship_index] = _NPCObservation(binding, reservation_guard)
        return binding

    def _npc_available(self, observation):
        try:
            allowed = observation.reservation_guard() is True
        except Exception:
            self.withdraw_npc_source(observation.binding)
            raise
        if not allowed:
            self.withdraw_npc_source(observation.binding)
        return allowed

    def publish_npc_sample(self, binding, sample, *, health=None):
        """Publish an unmodified V3 observation captured on the provider host."""
        self._check_owner()
        if not isinstance(binding, NPCMotionBinding):
            return False
        observation = self._npc_observations.get(binding.index)
        if observation is None or observation.binding is not binding or not self._npc_available(observation):
            return False
        value = motion_value(sample)
        if (value['version'], value['index'], value['epoch'], value['generation']) != (
                3, binding.index, binding.epoch, binding.generation):
            raise ValueError('sample does not match this NPC observation')
        now = time.monotonic()
        previous = observation.last_sample
        if (not 0 <= now - value['capture_time'] < MAX_SAMPLE_AGE
                or (previous is not None and value['sequence'] <= previous['sequence'])):
            return False
        check_motion_progress(value, previous)
        reading = None if health is None else npc_health_value(health)
        if previous is not None:
            changed = previous['sector_macro'] != value['sector_macro']
            if changed:
                self._retire_sample(binding.index, binding.generation)
            # A return or visibility lapse can occur entirely between combat polls.
            if changed or observation.visible_until <= now:
                observation.sector_revision += 1
        observation.last_sample = value
        observation.health = reading
        observation.visible_until = value['capture_time'] + MAX_SAMPLE_AGE
        self._fan_out(value)
        return True

    def withdraw_npc_source(self, binding):
        """Retire this exact observation without touching pilot authority."""
        self._check_owner()
        if not isinstance(binding, NPCMotionBinding):
            return False
        observation = self._npc_observations.get(binding.index)
        if observation is None or observation.binding is not binding:
            return False
        del self._npc_observations[binding.index]
        self._retire_sample(binding.index, binding.generation)
        return True

    def _drop(self, peer, *, transport_lost=True):
        if self._peers.pop(peer.connection, None) is None:
            return
        peer.connection.close()
        if self._npc_measurement is not None and self._npc_measurement.peer is peer:
            self._npc_measurement.retire('socket_closed')
        grant = peer.grant
        if (grant is not None and self._grants.get(grant.handle) is grant
                and (grant.last_sample is not None or not transport_lost)):
            if not transport_lost:
                grant.trial_route = None
                grant.cockpit_routes.clear()
            self._retire_sample(grant.index, grant.generation, transport_lost=transport_lost)
            grant.last_sample = None
            grant.radar_identity = grant.previous_radar_sample = None

    def _notice(self, peer, message):
        if len(peer.notices) >= 2 * MAX_PEERS:
            self._drop(peer, transport_lost=False)
        else:
            peer.notices.append(encode_frame(message))

    def _pilot_still_admitted(self, epoch, index, generation):
        return any(grant.epoch == epoch and grant.index == index and grant.generation == generation
                   for grant in self._grants.values())

    def _retire_sample(self, index, generation=None, *, transport_lost=False, sector_changed=False):
        if self._radar_poses is not None:
            for handle, proof in tuple(self._radar_poses.items()):
                if proof.index == index and (generation is None or proof.generation == generation):
                    del self._radar_poses[handle]
        if not transport_lost:
            for viewer_grant in self._grants.values():
                route = viewer_grant.trial_route
                if route is not None and route[0] == index and (generation is None or route[1] == generation):
                    viewer_grant.trial_route = None
                croute = viewer_grant.cockpit_routes.get(index)
                if croute is not None and (generation is None or croute[1] == generation):
                    del viewer_grant.cockpit_routes[index]
        for viewer in tuple(self._peers.values()):
            viewer.latest.pop(index, None)
            self._forget_trail(viewer, index)
            delivered = viewer.delivered.get(index)
            if delivered is None or (generation is not None and delivered[0] != generation):
                continue
            kind = 'motion_route_reset' if sector_changed and viewer.route_reset else 'motion_end'
            if transport_lost and (viewer.trial_index == index or viewer.cockpit_playback_limit > 0):
                if index in viewer.hidden:
                    continue
                # Retain only the delivered route until the view or authority
                # ends. The receiver independently bounds pose extrapolation.
                viewer.hidden.add(index)
                kind = 'motion_hidden'
            else:
                del viewer.delivered[index]
                viewer.hidden.discard(index)
            self._notice(viewer, {'kind': kind, 'window': self.window, 'view_id': viewer.view_id,
                                  'index': index, 'generation': delivered[0]})

    def revoke(self, handle):
        self._remove_grant(handle, transport_lost=False)

    def transport_lost(self, handle):
        """Immediately release a disconnected control participant's authority."""
        self._remove_grant(handle, transport_lost=True)

    def _remove_grant(self, handle, *, transport_lost):
        self._check_owner()
        grant = self._grants.pop(handle, None)
        if grant is None:
            return
        self._closed_traffic.append(grant.traffic_summary())
        self._closed_grants += 1
        self._tickets.pop(grant.ticket)
        for peer in tuple(self._peers.values()):
            if peer.grant is grant:
                self._drop(peer)
        self._retire_sample(grant.index, grant.generation, transport_lost=transport_lost)

    def participant_traffic(self):
        """Report transport evidence for active grants and the most recent departures.

        The last accepted position belongs to the sample's sector and running
        window, even if the grant has since stopped publishing. It records
        ingress, while native reads and writes have separate evidence.
        """
        self._check_owner()
        return {
            'window': self.window,
            'running': self.running,
            'active': [grant.traffic_summary() for grant in self._grants.values()],
            'recently_closed': [copy.deepcopy(row) for row in self._closed_traffic],
            'older_grants_omitted': self._closed_grants - len(self._closed_traffic),
        }

    def set_running(self, running):
        self._check_owner()
        if type(running) is not bool:
            raise ValueError('invalid movement clock state')
        if self.running == running:
            return
        if not running and self._npc_measurement is not None and self._npc_measurement.peer is not None:
            self._npc_measurement.retire('motion_window_ended')
        self.running = running
        self.window += 1
        if self._radar_poses is not None:
            self._radar_poses.clear()
        self._application_pending.clear()
        self._application_batch.clear()
        self._npc_observations.clear()
        for grant in self._grants.values():
            grant.last_sample = None
            grant.radar_identity = grant.previous_radar_sample = None
            grant.visible_until = 0
            grant.trial_route = None
            grant.cockpit_routes.clear()
        for peer in tuple(self._peers.values()):
            if peer.grant is None:
                continue
            peer.latest.clear()
            peer.trail_anchors.clear()
            peer.trail_pending.clear()
            peer.delivered.clear()
            peer.hidden.clear()
            peer.resuming = None
            peer.resuming_routes.clear()
            peer.views.clear()
            peer.last_pilot_roster, peer.radar_query = None, None
            peer.knowledge_due = 0.0
            peer.awaiting_ack.clear()
            peer.source_ack, peer.view_id = b'', 0
            self._notice(peer, {'kind': 'motion_state', 'window': self.window, 'running': running})

    def _check_owner(self):
        if threading.current_thread() is not self._owner:
            raise RuntimeError('exclusive company motion service owner required')

    @staticmethod
    def _fresh(record, now):
        return 0 <= now - record.accepted_at < MAX_SAMPLE_AGE

    def _record_drop(self, reason, record, now):
        """Keep the last receipt and total per reason in the optional provider result."""
        if self._application_drops is None:
            return
        drops = self._application_drops['by_reason']
        previous = drops.get(reason)
        self._application_drops['last_reason'] = reason
        drops[reason] = {
            'count': previous['count'] + 1 if previous else 1,
            'last_ship_index': record.index, 'last_sequence': record._sample['sequence'],
            'last_age_seconds': now - record.accepted_at,
        }

    def _remember_application(self, record):
        pending = self._application_pending
        if record.index not in pending and len(pending) >= MAX_PEERS:
            # Active grants themselves are bounded. Churn can fill the queue
            # with departed grants, so keep active samples ahead of older ones.
            active = {grant.index for grant in self._grants.values()}
            oldest_departed = next(index for index in pending if index not in active)
            self._record_drop('queued_evicted', pending.pop(oldest_departed), record.accepted_at)
        pending[record.index] = record  # Replacement retains the order of waiting ships.

    def take_application_batch(self, limit=1):
        """Take at most one fresh latest sample per ship while running.

        The synchronous consumer settles this batch before taking another or
        freezing. Revoked grants can contribute only data accepted before EOF.
        """
        self._check_owner()
        if type(limit) is not int or not 1 <= limit <= MAX_PEERS:
            raise ValueError('invalid motion application batch size')
        if not self.running:
            return ()
        pending = self._application_pending
        now = time.monotonic()
        batch = {}
        for index, record in tuple(pending.items()):
            if not self._fresh(record, now):
                self._record_drop('queued_expired', pending.pop(index), now)
            elif len(batch) < limit:
                batch[index] = pending.pop(index)
        self._application_batch = batch
        return tuple(batch.values())

    def freeze_application(self):
        """Fence ingress and return the last fresh pending data before engine pause.

        Call once after settling the running batch, before the native pause or
        save. Only samples previously accepted by this service can survive the
        fence. A subsequent running window invalidates the whole frozen batch.
        """
        self._check_owner()
        if not self.running:
            return ()
        batch = self.take_application_batch(MAX_PEERS)
        self.set_running(False)
        self._application_batch = {record.index: record for record in batch}
        # Updates replace a ship's previous position in its existing queue slot.
        # With ingress closed, inspect the positions nearest their expiry first.
        return tuple(sorted(batch, key=lambda record: record.accepted_at))

    def _owns_application(self, record):
        return (type(record) is AcceptedCompanyMotion and self._application_batch.get(record.index) is record
                and record.window == self.window - int(not self.running))

    def is_application_current(self, record, *, after_inspect=None):
        """Check the running/frozen batch. A pose consumer tags its actual discard point."""
        self._check_owner()
        if type(record) is not AcceptedCompanyMotion:
            return False
        now = time.monotonic()
        if not self._owns_application(record):
            reason = 'invalidated'
        elif not self._fresh(record, now):
            reason = 'expired'
        else:
            return True
        if after_inspect is not None:
            stage = 'after_inspect' if after_inspect else 'before_inspect'
            self._record_drop(f'{stage}_{reason}', record, now)
        return False

    def promote_stationary_successor(self, record):
        """Replace an expired running-batch sample with its fresh stationary successor."""
        self._check_owner()
        if (type(record) is not AcceptedCompanyMotion or not self.running or record.window != self.window
                or self._application_batch.get(record.index) is not record):
            return None
        now = time.monotonic()
        if now - record.accepted_at < MAX_SAMPLE_AGE:
            return None
        successor = self._application_pending.get(record.index)
        grant = self._grants.get(record.handle)
        if successor is None or grant is None or not self._fresh(successor, now):
            return None
        original, latest = record._sample, successor._sample
        if (successor.handle != record.handle or successor.window != record.window
                or successor.sector_revision != record.sector_revision
                or grant.sector_revision != record.sector_revision
                or grant.last_sample is not latest
                or (grant.index, grant.epoch, grant.generation) != (record.index, original['epoch'], original['generation'])
                or not 0 < grant.stationary_since_sequence <= original['sequence'] < latest['sequence']
                or latest['epoch'] != original['epoch'] or latest['generation'] != original['generation']
                or latest['sector_macro'] != original['sector_macro']
                or not self._same_stationary_position(original, latest)):
            return None
        self._application_batch[record.index] = self._application_pending.pop(record.index)
        return successor

    @staticmethod
    def _stationary(sample):
        velocity = sample['real_velocity']
        return velocity is not None and all(velocity[axis] == 0 for axis in ('x', 'y', 'z'))

    @staticmethod
    def _same_stationary_position(first, second):
        return (CompanyMotionService._stationary(first) and CompanyMotionService._stationary(second)
                and all(first[axis] == second[axis] for axis in ('x', 'y', 'z')))

    @staticmethod
    def _stationary_trail_agrees(sample, trail, since_sequence):
        if not trail:
            return True
        stationary = [sample['x'], sample['y'], sample['z'], 0, 0, 0]
        # A later snapshot can fill holes before the latest accepted sequence.
        return all(row[3:9] == stationary for row in trail if row[0] >= since_sequence)

    def _bind(self, peer, message):
        ticket = message.get('ticket')
        fields = set(message)
        allowed = {'kind', 'ticket', 'loss_notifications', 'trial_index', 'resume_route',
                   'cockpit_playback_limit', 'resume_routes', 'pilot_roster', 'radar_contact', 'route_reset',
                   'radar_visit_start', 'flight_trail', 'snapshot_credit', 'coalesced_return',
                   'npc_health', 'npc_health_after_view', 'company_knowledge', MEASUREMENT_KIND}
        if (fields - allowed or message.get('kind') != 'bind_motion'
                or type(ticket) is not str or not _TICKET.fullmatch(ticket)):
            raise ValueError('invalid movement binding')
        grant = self._tickets.get(ticket)
        if grant is None or any(other.grant is grant for other in self._peers.values()):
            raise ValueError('movement ticket unavailable')
        if 'npc_health' in fields:
            peer.npc_health_target = npc_health_target(message['npc_health'], grant.index)
        if 'npc_health_after_view' in fields:
            if peer.npc_health_target is None or message['npc_health_after_view'] is not True:
                raise ValueError('fresh health requires the selected registered NPC')
            peer.npc_health_after_view = True
        trial_index = message.get('trial_index')
        cockpit_limit = message.get('cockpit_playback_limit')
        if (fields & {'trial_index', 'resume_route'}) and (fields & {'cockpit_playback_limit', 'resume_routes'}):
            raise ValueError('cannot combine single trial_index with multi-pilot cockpit playback')
        if 'loss_notifications' in fields and trial_index is None and cockpit_limit is None:
            raise ValueError('loss_notifications requires trial_index or cockpit_playback_limit')
        if fields & {'trial_index'} and (
                message.get('loss_notifications') is not True or type(trial_index) is not int
                or not 1 <= trial_index <= 200000 or trial_index == grant.index):
            raise ValueError('invalid movement trial index')
        if fields & {'cockpit_playback_limit'} and (
                message.get('loss_notifications') is not True or type(cockpit_limit) is not int
                or not 1 <= cockpit_limit <= MAX_COCKPIT_PLAYBACK_PILOTS):
            raise ValueError('invalid cockpit playback limit')
        if 'pilot_roster' in fields and (message['pilot_roster'] is not True or cockpit_limit is None):
            raise ValueError('pilot_roster requires cockpit playback')
        if 'company_knowledge' in fields and (
                message['company_knowledge'] is not True or message.get('pilot_roster') is not True):
            raise ValueError('Company knowledge requires a pilot roster')
        if 'route_reset' in fields and (message['route_reset'] is not True or cockpit_limit is None):
            raise ValueError('route_reset requires cockpit playback')
        if 'coalesced_return' in fields and (
                message['coalesced_return'] is not True or not self._coalesced_return_trial):
            raise ValueError('coalesced return capability unavailable')

        if 'radar_contact' in fields and (message['radar_contact'] is not True
                or message.get('pilot_roster') is not True or not self.radar_contact_enabled):
            raise ValueError('private radar contact capability unavailable')
        if 'radar_visit_start' in fields and (message['radar_visit_start'] is not True
                or message.get('radar_contact') is not True or message.get('route_reset') is not True):
            raise ValueError('radar visit start requires radar contacts and route reset')
        if 'flight_trail' in fields and (message['flight_trail'] is not True or not self._flight_trail_trial):
            raise ValueError('private flight trail capability unavailable')

        if 'snapshot_credit' in fields and (
                not self._snapshot_credit_trial
                or type(message['snapshot_credit']) is not int or message['snapshot_credit'] != OBSERVER_SNAPSHOT_CREDIT):
            raise ValueError('private snapshot credit capability unavailable')

        route = None
        if 'resume_route' in fields:
            claim = message['resume_route']
            if (trial_index is None or type(claim) is not list or len(claim) != 3
                    or type(claim[0]) is not int or claim[0] != trial_index
                    or type(claim[1]) is not str or not _HEX32.fullmatch(claim[1])
                    or type(claim[2]) is not str or not SECTOR.fullmatch(claim[2])):
                raise ValueError('invalid movement resume route')
            if self.running and tuple(claim) == grant.trial_route:
                route = grant.trial_route
        resumed_routes = {}
        reset_indices = []
        if 'resume_routes' in fields:
            claims = message['resume_routes']
            if cockpit_limit is None or type(claims) is not list or len(claims) > cockpit_limit:
                raise ValueError('invalid cockpit resume routes')
            seen_indices = set()
            for claim in claims:
                if (type(claim) is not list or len(claim) != 3
                        or type(claim[0]) is not int or not 1 <= claim[0] <= 200000
                        or claim[0] == grant.index or claim[0] in seen_indices
                        or type(claim[1]) is not str or not _HEX32.fullmatch(claim[1])
                        or type(claim[2]) is not str or not SECTOR.fullmatch(claim[2])):
                    raise ValueError('invalid cockpit resume route entry')
                seen_indices.add(claim[0])
                triple = tuple(claim)
                if self.running and grant.cockpit_routes.get(claim[0]) == triple:
                    resumed_routes[claim[0]] = triple
                elif message.get('route_reset') and self._pilot_still_admitted(grant.epoch, claim[0], claim[1]):
                    # The old sector route ended while disconnected. A new
                    # view is mandatory, even if the ship has since returned.
                    reset_indices.append(claim[0])
        if MEASUREMENT_KIND in fields:
            if message[MEASUREMENT_KIND] is not True or self._npc_measurement is None:
                raise ValueError('private NPC measurement unavailable')
            self._npc_measurement.bind(peer, grant)
        grant.trial_route = peer.resuming = route
        grant.cockpit_routes = dict(resumed_routes)
        peer.resuming_routes = dict(resumed_routes)
        peer.grant = grant
        peer.trial_index = trial_index
        peer.cockpit_playback_limit = cockpit_limit or 0
        peer.pilot_roster = message.get('pilot_roster', False)
        peer.route_reset = message.get('route_reset', False)
        peer.radar_contact = message.get('radar_contact', False)
        peer.radar_visit_start = message.get('radar_visit_start', False)
        peer.coalesced_return = message.get('coalesced_return', False)
        peer.flight_trail = message.get('flight_trail', False)
        grant.traffic.channel_bindings += 1
        bound = {'kind': 'motion_bound', 'window': self.window, 'running': self.running,
                 'last_sequence': grant.last_sequence}
        if trial_index is not None:
            bound.update(loss_notifications=True, trial_index=trial_index)
        if 'resume_route' in fields:
            bound['resume_valid'] = route is not None
        if cockpit_limit is not None:
            bound.update(loss_notifications=True, cockpit_playback_limit=cockpit_limit)
        if 'resume_routes' in fields:
            bound['resume_valid_indices'] = sorted(resumed_routes)
            if peer.route_reset:
                bound['resume_reset_indices'] = sorted(reset_indices)
        if peer.route_reset:
            bound['route_reset'] = True
        if peer.pilot_roster:
            bound['pilot_roster'] = True
        if 'company_knowledge' in fields:
            bound['company_knowledge'] = self._company_knowledge is not None
            if bound['company_knowledge']:
                peer.knowledge_sent = set()
        if peer.radar_contact:
            bound['radar_contact'] = True
        if peer.radar_visit_start:
            bound['radar_visit_start'] = True
        if peer.coalesced_return:
            bound['coalesced_return'] = True
        if peer.flight_trail:
            bound['flight_trail'] = True
        if peer.npc_health_target is not None:
            bound['npc_health'] = list(peer.npc_health_target)
        if peer.npc_health_after_view:
            bound['npc_health_after_view'] = True
        if 'snapshot_credit' in fields:
            peer.snapshot_credit = message['snapshot_credit']
            bound['snapshot_credit'] = peer.snapshot_credit
        if MEASUREMENT_KIND in fields:
            bound[MEASUREMENT_KIND] = True
        self._notice(peer, bound)

    def _view(self, peer, message):
        fields = {'kind', 'window', 'view_id'}
        if message['kind'] == 'motion_view' and set(message) == fields | {'sector_macro', 'indices'}:
            rows = [{'sector_macro': message['sector_macro'], 'indices': message['indices']}]
        elif message['kind'] == 'motion_views' and set(message) == fields | {'views'}:
            rows = message['views']
        else:
            raise ValueError('invalid observed view')
        if type(message['view_id']) is not int or not peer.view_id < message['view_id'] <= MAX_COUNTER:
            raise ValueError('invalid observed view revision')
        views = normalize_views(rows, own_index=peer.grant.index)
        peer.grant.traffic.view_updates += 1
        if views:
            peer.grant.traffic.nonempty_view_updates += 1
        previous = peer.views
        peer.view_id = message['view_id']
        peer.views = views
        if peer.npc_health_after_view:
            # Compare two readings of the provider's monotonic clock. A pose
            # queued before the requested refresh may still carry motion.
            peer.npc_view_started_at = time.monotonic()
        if self._npc_measurement is not None:
            self._npc_measurement.view(peer, self.window, time.monotonic())
        peer.delivered = {index: route for index, route in peer.delivered.items()
                          if view_matches(views, index, route[1])}
        peer.hidden.intersection_update(peer.delivered)
        if peer.resuming is not None:
            index, generation, sector = peer.resuming
            peer.resuming = None
            if view_matches(views, index, sector):
                if (index, generation, sector) == peer.grant.trial_route:
                    peer.delivered[index] = generation, sector
                else:
                    # Authority may have ended after bind, before the view was restored.
                    self._notice(peer, {'kind': 'motion_end', 'window': self.window, 'view_id': peer.view_id,
                                        'index': index, 'generation': generation})
        if peer.resuming_routes:
            resuming_routes, peer.resuming_routes = peer.resuming_routes, {}
            for index, (r_index, generation, sector) in resuming_routes.items():
                if view_matches(views, r_index, sector):
                    if peer.grant.cockpit_routes.get(r_index) == (r_index, generation, sector):
                        peer.delivered[r_index] = generation, sector
                    else:
                        keep_seat = peer.route_reset and self._pilot_still_admitted(
                            peer.grant.epoch, r_index, generation)
                        self._notice(peer, {'kind': 'motion_route_reset' if keep_seat else 'motion_end',
                                            'window': self.window, 'view_id': peer.view_id,
                                            'index': r_index, 'generation': generation})
        route = peer.grant.trial_route
        if route is not None and not view_matches(views, route[0], route[2]):
            peer.grant.trial_route = None
        for r_index, croute in tuple(peer.grant.cockpit_routes.items()):
            if not view_matches(views, croute[0], croute[2]):
                del peer.grant.cockpit_routes[r_index]
        peer.latest = {index: queued for index, queued in peer.latest.items()
                       if view_matches(views, index, queued[0]['sector_macro'])}
        if peer.flight_trail:
            peer.trail_anchors = {index: anchor for index, anchor in peer.trail_anchors.items()
                                  if view_matches(views, index, anchor['sector_macro'])}
            peer.trail_pending = {index: pending for index, pending in peer.trail_pending.items()
                                  if view_matches(views, index, pending['sector_macro'])}
        now = time.monotonic()
        pilots = {grant.index: grant for grant in self._grants.values()}
        for sector, indices in views.items():
            for index in indices.difference(previous.get(sector, ())):
                source = self._npc_observations.get(index) or pilots.get(index)
                if source is None or source.last_sample is None or source.visible_until <= now:
                    continue
                sample = source.last_sample
                if sample['epoch'] == peer.grant.epoch and sample['sector_macro'] == sector:
                    peer.latest[index] = sample, ()

    @staticmethod
    def _forget_trail(peer, index):
        peer.trail_anchors.pop(index, None)
        peer.trail_pending.pop(index, None)

    @staticmethod
    def _trail_for_view(peer, sample, rows):
        anchor = peer.trail_anchors.get(sample['index'])
        if not rows or anchor is None or (anchor['generation'], anchor['sector_macro']) != (
                sample['generation'], sample['sector_macro']):
            return ()
        unseen = [row for row in rows if row[0] > anchor['sequence']]
        if (unseen and unseen[0][1] >= anchor['source_time']
                and unseen[0][2] > anchor['capture_time']):
            return unseen
        return ()

    def _fan_out(self, sample, *, source_peer=None, trail=()):
        index, sector, epoch = sample['index'], sample['sector_macro'], sample['epoch']
        for viewer in self._peers.values():
            if (viewer is not source_peer and viewer.grant is not None and viewer.grant.epoch == epoch
                    and view_matches(viewer.views, index, sector)):
                if viewer.flight_trail and sample['real_velocity'] is None:
                    # A rate-less sample stops the trail even if the view only
                    # receives a newer coalesced sample.
                    self._forget_trail(viewer, index)
                viewer.latest[index] = sample, trail if viewer.flight_trail else ()

    @staticmethod
    def _return_sequence(grant, value, message):
        """Validate a pilot-reported visit between two samples in the same sector."""
        pair = message['coalesced_return']
        previous = grant.last_sample
        if (type(pair) is not list or len(pair) != 2 or any(type(seq) is not int for seq in pair)
                or previous is None or value['sector_macro'] != previous['sector_macro']
                or not previous['sequence'] < pair[0] < pair[1] <= value['sequence']
                or value['real_velocity'] is not None or 'trail' in message):
            raise ValueError('invalid coalesced sector return')
        return pair[1]

    def _sample(self, peer, message):
        fields = {'kind', 'window', 'sample'}
        if 'coalesced_return' in message and peer.coalesced_return:
            fields.add('coalesced_return')
        if 'trail' in message and peer.flight_trail:
            fields.add('trail')
        if set(message) != fields:
            raise ValueError('invalid participant snapshot')
        value = motion_value(message['sample'], allow_v4=True)
        grant = peer.grant
        if (self._grants.get(grant.handle) is not grant or value['version'] not in REAL_TIME_MOTION_VERSIONS
                or (value['index'], value['epoch'], value['generation']) != (grant.index, grant.epoch, grant.generation)
                or value['sequence'] <= grant.last_sequence):
            raise ValueError('snapshot does not match this ship grant')
        if grant.last_sample is None and value['real_velocity'] is not None:
            raise ValueError('initial sample must establish a new motion baseline')
        previous = grant.last_accepted
        check_motion_progress(value, previous)
        trail = validate_trail(value, message['trail']) if 'trail' in message else ()
        if trail and previous is not None:
            for row in trail:
                if row[0] == previous['sequence'] and (
                        previous['real_velocity'] is None or compact_point(previous) != row):
                    raise ValueError('flight trail conflicts with accepted source pose')
        returned = self._return_sequence(grant, value, message) if 'coalesced_return' in message else None
        sector_changed = previous is not None and previous['sector_macro'] != value['sector_macro']
        if returned is not None:
            # The pilot left and returned between acknowledged poses. Invalidate
            # the old route once, without ever placing a ship in the skipped sector.
            grant.radar_identity = None
            sector_changed = True
        if sector_changed:
            self._retire_sample(grant.index, grant.generation, sector_changed=True)
            grant.sector_revision += 2 if returned is not None else 1
            # The visit belongs to the grant, not the current visibility or pause window.
            grant.visit_start_sequence = returned if returned is not None else value['sequence']
            # An inspected pose stops authorizing writes immediately. Removing
            # that entry also keeps it invalid if the grant is later revoked.
            self._application_batch.pop(grant.index, None)
        now = time.monotonic()
        if previous is not None and (grant.last_sample is None or grant.visible_until <= now):
            grant.helm_continuity += 1
            # A highway can stop producing poses for longer than MAX_SAMPLE_AGE.
            # Keep only an independently fresh departure identity across the
            # very next sample of this same stream. Never bridge the motion gap.
            identity = grant.radar_identity
            if not (sector_changed and grant.last_sample is previous
                    and value['sequence'] == previous['sequence'] + 1
                    and identity is not None and identity.window == self.window
                    and identity.sector_macro == previous['sector_macro']
                    and identity.sector_revision + 1 == grant.sector_revision
                    and 0 <= now - identity.confirmed_at <= _RADAR_IDENTITY_MAX_AGE):
                grant.radar_identity = None
        if self._live_pilot_radar_trial:
            prior_age = now - (grant.visible_until - MAX_SAMPLE_AGE)
            grant.previous_radar_sample = (grant.last_sample if returned is None
                                           and 0 <= prior_age <= _RADAR_PLACEMENT_MAX_INPUT_AGE else None)
        same_visit = not sector_changed and grant.visible_until > now
        grant.traffic.record_source(value, grant.last_sample if same_visit else None)
        if not self._stationary(value):
            grant.stationary_since_sequence = 0
        elif not (grant.stationary_since_sequence and grant.last_sample is not None
                  and 0 < grant.visible_until - now <= MAX_SAMPLE_AGE
                  and value['capture_time'] - grant.last_sample['capture_time'] < MAX_SAMPLE_AGE
                  and value['sector_macro'] == grant.last_sample['sector_macro']
                  and self._same_stationary_position(grant.last_sample, value)
                  and self._stationary_trail_agrees(value, trail, grant.stationary_since_sequence)):
            grant.stationary_since_sequence = value['sequence']
        grant.last_accepted = grant.last_sample = value
        grant.last_accepted_window = self.window
        grant.last_sequence = value['sequence']
        grant.visible_until = now + MAX_SAMPLE_AGE
        self._remember_application(AcceptedCompanyMotion(
            grant.handle, self.window, now, value, sector_revision=grant.sector_revision))
        self.accepted_samples += 1
        self.samples_with_velocity += int(value['real_velocity'] is not None)
        self.last_ship_position = {key: value[key] for key in ('index', 'sector_macro', 'sequence')}
        peer.source_ack = encode_frame({'kind': 'motion_sampled', 'window': self.window,
                                   'sequence': grant.last_sequence})
        if self._transport_trace is not None:
            self._transport_trace.record('provider_accepted', value, self.window)
        self._fan_out(value, source_peer=peer, trail=trail)

    def _receive_radar_query(self, peer, message):
        if not peer.radar_contact or set(message) != {'kind', 'window', 'request_id', 'target_index',
                                                       'observer_sequence', 'sector_macro', 'radar_range_m'}:
            raise ValueError('invalid radar contact query')
        request, index, sequence = (message[key] for key in ('request_id', 'target_index', 'observer_sequence'))
        radius, sector = message['radar_range_m'], message['sector_macro']
        if (type(request) is not int or not peer.radar_request_id < request <= MAX_COUNTER
                or type(index) is not int or not 1 <= index <= 200000 or index == peer.grant.index
                or type(sequence) is not int or not 1 <= sequence <= peer.grant.last_sequence
                or not isinstance(sector, str) or not SECTOR.fullmatch(sector)
                or type(radius) not in (int, float) or not 0 < radius <= 1e8):
            raise ValueError('invalid radar contact query scope')
        peer.radar_request_id = request
        peer.radar_query = message, time.monotonic()

    @staticmethod
    def _live_radar_positions(grant, sector, now):
        """Check two successive samples in one frame using each clock only for intervals."""
        previous, current = grant.previous_radar_sample, grant.last_sample
        if (previous is None or current is None or current['real_velocity'] is None
                or current['sequence'] != previous['sequence'] + 1
                or previous['sector_macro'] != sector or current['sector_macro'] != sector
                or not 0 <= now - (grant.visible_until - MAX_SAMPLE_AGE) <= _RADAR_PLACEMENT_MAX_INPUT_AGE):
            return None
        elapsed = current['capture_time'] - previous['capture_time']
        if not 0 < elapsed <= _RADAR_PLACEMENT_MAX_INPUT_AGE:
            return None
        start = tuple(previous[axis] for axis in 'xyz')
        end = tuple(current[axis] for axis in 'xyz')
        expected = tuple(previous[axis] + current['real_velocity'][axis] * elapsed for axis in 'xyz')
        if math.dist(end, expected) > _RADAR_MAX_UNEXPLAINED_STEP_M:
            return None
        return start, end

    def _live_arrival(self, observer, target, query, now):
        """Offer a pilot-only arrival while the native transfer is still catching up.

        X4 supplies the identities and range. Only the two live tracks supply
        positions. Never publish these as native proofs or authorize a world write.
        """
        own, incoming = observer.radar_identity, target.radar_identity
        sector = query['sector_macro']
        if (own is None or incoming is None or own.radar_range_m is None
                or own.window != self.window or incoming.window != self.window
                or own.sector_macro != sector or own.sector_revision != observer.sector_revision
                or incoming.sector_macro == sector or incoming.sector_revision + 1 != target.sector_revision
                or not 0 <= now - own.confirmed_at <= _RADAR_IDENTITY_MAX_AGE
                or not 0 <= now - incoming.confirmed_at <= _RADAR_IDENTITY_MAX_AGE
                or query['observer_sequence'] < own.sequence):
            return None
        viewer = self._live_radar_positions(observer, sector, now)
        arrival = self._live_radar_positions(target, sector, now)
        if viewer is None or arrival is None:
            return None
        radius = min(own.radar_range_m, query['radar_range_m'])
        if any(math.dist(a, b) > radius for a, b in zip(viewer, arrival, strict=True)):
            return None
        return dict(index=target.index, code=incoming.code, generation=target.generation,
                    sector_macro=sector, sector_revision=target.sector_revision,
                    sequence=target.last_sequence, **dict(zip('xyz', arrival[-1], strict=True)))

    def _radar_reply(self, peer, roster):
        query, received_at = peer.radar_query
        now = time.monotonic()
        # Assess live grants/proofs when sending, after the ordinary roster notice.
        # A slow reader cannot retain or revive a contact by queuing requests.
        contact = None
        if (self.running and query['window'] == self.window and 0 <= now - received_at < _RADAR_QUERY_MAX_WAIT
                and query['target_index'] in roster and self._grants.get(peer.grant.handle) is peer.grant):
            target = next(grant for grant in self._grants.values() if grant.index == query['target_index'])
            if self._live_pilot_radar_trial:
                contact = self._live_arrival(peer.grant, target, query, now)
            observer = self._current_radar_pose(peer.grant.handle, now)
            if (contact is None and observer is not None and observer.sector_macro == query['sector_macro']
                    and observer.sequence <= query['observer_sequence']):
                candidate = self.prospective_radar_contact(observer, target.handle,
                    radar_range_m=query['radar_range_m'], radar_read_at=received_at)
                if candidate is not None:
                    source = candidate.source
                    contact = dict(index=source.index, code=source.code, generation=source.generation,
                                   sector_macro=source.sector_macro, sector_revision=source.sector_revision,
                                   sequence=candidate.placement_sequence,
                                   **dict(zip('xyz', candidate.placement_position, strict=True)))
            if contact is not None and peer.radar_visit_start and target.visit_start_sequence is not None:
                contact['visit_start_sequence'] = target.visit_start_sequence
        return encode_frame(dict(kind='radar_contact_result', window=self.window,
                                 request_id=query['request_id'], contact=contact))

    def _receive(self, peer, message):
        if peer.grant is None:
            self._bind(peer, message)
            return
        window = message.get('window')
        if type(window) is not int or not 0 <= window <= self.window:
            raise ValueError('invalid movement window')
        if message.get('kind') == MEASUREMENT_KIND:
            if self._npc_measurement is None or window != self.window or not self.running:
                raise ValueError('private NPC measurement outside active window')
            self._npc_measurement.receive(peer, message, window, time.monotonic())
            return
        if window < self.window or not self.running:
            return
        if message.get('kind') == 'motion_received':
            fields = ('view_id', 'index', 'generation', 'sequence')
            if (set(message) != {'kind', 'window', *fields} or
                    any(type(message[key]) is not int for key in ('view_id', 'index', 'sequence')) or
                    tuple(message[key] for key in fields) != peer.awaiting_ack.get(message['index'])):
                raise ValueError('movement receipt does not match the in-flight snapshot')
            index = message['index']
            del peer.awaiting_ack[index]
            # A hidden or withdrawn route can still owe its exact receipt.
            pending = peer.trail_pending.pop(index, None)
            if pending is not None:
                peer.trail_anchors[index] = pending
            peer.grant.traffic.snapshot_receipts += 1
            peer.grant.traffic.last_received_ship_index = message['index']
        elif message.get('kind') in ('motion_view', 'motion_views'):
            self._view(peer, message)
        elif message.get('kind') == 'motion_sample':
            self._sample(peer, message)
        elif message.get('kind') == 'radar_contact_query':
            self._receive_radar_query(peer, message)
        else:
            raise ValueError('unknown movement message')

    def _knowledge_batch(self, peer):
        """Only select currently known additions for the active cockpit's grant."""
        now = time.monotonic()
        grant, window = peer.grant, self.window
        if (now < peer.knowledge_due or len(peer.knowledge_sent) >= MAX_COMPANY_KNOWLEDGE
                or not self.running or self._grants.get(grant.handle) is not grant):
            return ()
        peer.knowledge_due = now + .25
        try:
            snapshot = self._company_knowledge()
            if snapshot != self._knowledge_snapshot:
                self._knowledge_snapshot = company_knowledge_rows(snapshot)
        except Exception:
            # A failed optional source must neither interrupt movement nor replay
            # a previous snapshot that might no longer describe the world.
            self.company_knowledge_errors += 1
            return ()
        if self.window != window or self._grants.get(grant.handle) is not grant:
            return ()
        limit = min(COMPANY_KNOWLEDGE_BATCH, MAX_COMPANY_KNOWLEDGE - len(peer.knowledge_sent))
        additions = (row for row in self._knowledge_snapshot if row not in peer.knowledge_sent)
        rows = tuple(islice(additions, limit))
        if rows:
            peer.knowledge_due = now + .05
        return rows

    def _write(self, peer):
        roster = None
        if peer.pilot_roster and self.running:
            # The bounded control grants are authoritative across movement socket loss.
            # Diagnostic services can admit more ships than the regular company session.
            # Preserve a stable subset of the lowest same-epoch indices in that case.
            indices = sorted(grant.index for grant in self._grants.values()
                             if grant is not peer.grant and grant.epoch == peer.grant.epoch)
            roster = tuple(indices[:MAX_COCKPIT_PLAYBACK_PILOTS])
        for _ in range(8):
            sending_roster = sending_radar = False
            knowledge = ()
            snapshot = None
            if not peer.outgoing:
                if peer.notices:
                    peer.outgoing = peer.notices.popleft()
                elif peer.source_ack:
                    peer.outgoing, peer.source_ack = peer.source_ack, b''
                elif roster is not None and roster != peer.last_pilot_roster:
                    sending_roster = True
                    peer.outgoing = encode_frame({'kind': 'pilot_roster', 'window': self.window,
                                                  'epoch': peer.grant.epoch, 'ship_indices': roster})
                elif peer.radar_query is not None:
                    sending_radar = True
                    peer.outgoing = self._radar_reply(peer, roster or ())
                elif (peer.latest and len(peer.awaiting_ack) < peer.snapshot_credit
                      and (index := next((i for i in peer.latest if i not in peer.awaiting_ack), None)) is not None):
                    # Updating a queued pose keeps its place. Only a committed
                    # write removes it, so active publishers take turns.
                    snapshot, rows = peer.latest[index]
                    frame = {'kind': 'motion_snapshot', 'window': self.window,
                             'view_id': peer.view_id, 'sample': snapshot}
                    if peer.npc_health_target is not None:
                        # The queued sample must be the same object that supplied
                        # the reading. Never reuse health across a gap or rebind.
                        observation = self._npc_observations.get(index)
                        fresh = (not peer.npc_health_after_view or (peer.npc_view_started_at is not None
                                 and snapshot['capture_time'] > peer.npc_view_started_at))
                        if (fresh and observation is not None and observation.last_sample is snapshot
                                and peer.npc_health_target == (index, observation.binding.ship_code)
                                and observation.health is not None):
                            frame['npc_health'] = observation.health
                    if peer.flight_trail:
                        trail = self._trail_for_view(peer, snapshot, rows)
                        if trail:
                            frame['trail'] = trail
                    peer.outgoing = encode_frame(frame)
                elif peer.knowledge_sent is not None and roster is not None:
                    knowledge = self._knowledge_batch(peer)
                    if not knowledge:
                        return
                    peer.outgoing = encode_frame(dict(kind='company_knowledge', window=self.window,
                        epoch=peer.grant.epoch, index=peer.grant.index, generation=peer.grant.generation,
                        offset=len(peer.knowledge_sent), rows=knowledge))
                else:
                    return
            try:
                sent = peer.connection.send(peer.outgoing)
            except BlockingIOError:
                if sending_roster or sending_radar or snapshot is not None or knowledge:
                    # No bytes entered the stream. Allow a newer pose or a
                    # visibility change to supersede the entire frame.
                    peer.outgoing = b''
                return
            if not sent:
                raise ConnectionError('movement send closed')
            if sending_roster:
                peer.last_pilot_roster = roster
            if sending_radar:
                peer.radar_query = None
            if knowledge:
                # TCP owns the whole frame after its first byte, even on a short write.
                peer.knowledge_sent.update(knowledge)
            if snapshot is not None:
                if self._transport_trace is not None:
                    self._transport_trace.record('provider_write_started', snapshot, self.window, peer.grant.index)
                # Even a partial write commits this particular frame to TCP.
                index = snapshot['index']
                route = (index, snapshot['generation'], snapshot['sector_macro'])
                del peer.latest[index]
                peer.delivered[index] = snapshot['generation'], snapshot['sector_macro']
                peer.hidden.discard(index)
                if index == peer.trial_index:
                    peer.grant.trial_route = route
                if peer.cockpit_playback_limit > 0:
                    peer.grant.cockpit_routes[index] = route
                peer.awaiting_ack[index] = (peer.view_id, index, snapshot['generation'], snapshot['sequence'])
                traffic = peer.grant.traffic
                traffic.peak_snapshots_awaiting_receipt = max(traffic.peak_snapshots_awaiting_receipt,
                                                            len(peer.awaiting_ack))
                if peer.flight_trail:
                    peer.trail_pending[index] = snapshot
            peer.outgoing = peer.outgoing[sent:]

    def bound_input_readers(self, control_handles):
        """Return readable candidates for current grants on admitted control connections."""
        self._check_owner()
        if not self.running:
            return {}
        return {peer.connection: peer.grant.index for peer in self._peers.values()
                if peer.grant is not None and peer.grant.handle in control_handles
                and self._grants.get(peer.grant.handle) is peer.grant
                and peer.connection.fileno() >= 0}

    def poll(self):
        """Bound ingress and egress work per peer so world control can progress."""
        self._check_owner()
        now = time.monotonic()
        if self._npc_measurement is not None:
            self._npc_measurement.check(now)
        for observation in tuple(self._npc_observations.values()):
            if self._npc_available(observation) and 0 < observation.visible_until <= now:
                observation.visible_until = 0
                self._retire_sample(observation.binding.index, observation.binding.generation)
        for grant in self._grants.values():
            if grant.visible_until and grant.visible_until <= now:
                grant.visible_until = 0
                self._retire_sample(grant.index, grant.generation, transport_lost=True)
        for _ in range(MAX_PEERS):
            try:
                connection, _ = self.listener.accept()
            except BlockingIOError:
                break
            if len(self._peers) >= MAX_PEERS:
                connection.close()
                continue
            connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            connection.setblocking(False)
            self._peers[connection] = _Peer(connection, now + 10)
        for peer in tuple(self._peers.values()):
            if peer.connection not in self._peers:
                continue
            try:
                if peer.grant is None and now >= peer.bind_deadline:
                    raise TimeoutError('movement bind expired')
                for message in read_frames(peer.connection, peer.incoming):
                    self._receive(peer, message)
            except OSError:
                self._drop(peer)
            except (ValueError, RecursionError):
                self._drop(peer, transport_lost=False)
        # Stage every pilot's input before selecting snapshots. Otherwise
        # an observer who connected first waits another tick for a later pilot.
        for peer in tuple(self._peers.values()):
            if peer.connection not in self._peers:
                continue
            try:
                self._write(peer)
            except OSError:
                self._drop(peer)
            except (ValueError, RecursionError):
                self._drop(peer, transport_lost=False)

    def close(self):
        self._check_owner()
        self.listener.close()
        for peer in tuple(self._peers.values()):
            self._drop(peer)
        self._grants.clear()
        if self._radar_poses is not None:
            self._radar_poses.clear()
        self._tickets.clear()
        self._application_pending.clear()
        self._application_batch.clear()
        self._npc_observations.clear()
