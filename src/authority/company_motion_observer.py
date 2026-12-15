"""Correlate local native view claims with deliveries from the admitted motion stream."""
from base64 import b64encode
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field
import re
import struct
import sys
import time

from . import company_npc_measurement as npc_fixture
from .company_cockpit_health import matches_health_points
from .company_limits import MAX_COCKPIT_PLAYBACK_PILOTS as MAX_COCKPIT_PILOTS
from .company_motion_frames import MAX_COUNTER, SECTOR, decode_npc_health_fields
from .company_motion_trail import MAX_TRAIL_POINTS, validate_trail
from .experimental_tcp_motion import ORIENTATION_AXES, REAL_TIME_MOTION_VERSIONS, motion_value

_TOKEN = re.compile(r'[0-9a-f]{32}')
_COUNTER = re.compile(r'[1-9][0-9]{0,15}')
_ACTOR = re.compile(r'(?:0[xX][0-9a-fA-F]{1,16}|[1-9][0-9]{0,19})')
_CODE = re.compile(r'[A-Z0-9]{3}-[A-Z0-9]{3}')
_STATION_CODE = re.compile(r'[A-Z]{3}-[0-9]{3}')
_TTL = 3.0
_SHIELD_OFFER_TTL = 0.25
_ROSTER_HEARTBEAT = 0.5
_MAX_PENDING = 4
_SLOTS = ('cockpit', 'map')
COCKPIT_SLOTS = ('cockpit', 'cockpit2', 'cockpit3')
# A full SEEN can reach 544 bytes with the lease/generation prefix,
# cockpit2/cockpit3 slot name, a 128-byte sector macro and eight round-trippable doubles.
MAX_OBSERVER_DATAGRAM = 576
# SEEN4 adds three round-trippable angles.
MAX_ORIENTED_OBSERVER_DATAGRAM = 640
# SEENHP adds four local measurements to a version 3 pose.
MAX_NPC_HEALTH_DATAGRAM = 704
ROSTER_SAMPLE_SUFFIX = '|@roster|'
TRAIL_SAMPLE_SUFFIX = '|@trail|'
MAX_NATIVE_DATAGRAM = 768
_NATIVE_PREFIX_BYTES = 68   # "C|" plus the 32-byte lease, generation and delimiters.
_TRAIL_POINT = struct.Struct('<9d')
MAX_TRAIL_SUFFIX_BYTES = len(TRAIL_SAMPLE_SUFFIX) + (_TRAIL_POINT.size * 4 // 3) * MAX_TRAIL_POINTS
# A revision has at most 16 digits and each of three indices uses up to 7
# bytes including the separator. The native UDP module allows 768 bytes.
MAX_ROSTER_SUFFIX_BYTES = len(ROSTER_SAMPLE_SUFFIX) + 16 + MAX_COCKPIT_PILOTS * 7


def _counter(text, limit=MAX_COUNTER):
    if _COUNTER.fullmatch(text):
        number = int(text)
        if number <= limit:
            return number
    return None


def _valid_actor(actor):
    if not _ACTOR.fullmatch(actor):
        return False
    base = 16 if actor[:2].lower() == '0x' else 10
    return 0 < int(actor, base) < 2**64


def _discovery(row):
    if type(row) is not tuple or len(row) != 3 or not all(type(value) is str for value in row):
        return False
    sector, code, macro = row
    return bool(SECTOR.fullmatch(sector) and ((code, macro) == ('-', '-') or
                (_STATION_CODE.fullmatch(code) and SECTOR.fullmatch(macro))))


class _CompanyKnowledge:
    """Deliver one discovery at a time without waiting on the flight loop."""

    LIMIT = 4096
    RETRIES = 3
    RETRY_INTERVAL = 0.5
    INTERVAL = 0.05

    def __init__(self, epoch, index):
        self._identity = (epoch, str(index))
        self._queue = deque()
        self._seen = set()
        self._serial = self._attempts = 0
        self._next = 0
        self.counts = dict(applied=0, known=0, refused=0, unconfirmed=0, timed_out=0)

    def add(self, rows):
        for row in rows:
            if row in self._seen:
                continue
            # The provider publishes at most this many distinct discoveries.
            # A rejected or ambiguous target stays retired for this session.
            if len(self._seen) == self.LIMIT:
                break
            self._seen.add(row)
            self._queue.append(row)

    def _finish(self, result, now):
        self._queue.popleft()
        self.counts[result] += 1
        self._attempts = 0
        self._next = now + self.INTERVAL

    def tick(self, send, now):
        if not self._queue or now < self._next:
            return
        if self._attempts > self.RETRIES:
            self._finish('timed_out', now)
            return
        if not self._attempts:
            if self._serial == MAX_COUNTER:
                return
            self._serial += 1
        self._attempts += 1
        self._next = now + self.RETRY_INTERVAL
        try:
            send('|'.join(('MAP_APPLY', *self._identity, str(self._serial), *self._queue[0])))
        except OSError:
            pass  # The same bounded retry handles a failed local send.

    def result(self, fields):
        if (not self._attempts or tuple(fields[1:4]) != (*self._identity, str(self._serial))):
            return
        result = 'refused'
        if (len(fields) == 8 and tuple(fields[4:7]) == self._queue[0]
                and fields[7] in ('APPLIED', 'KNOWN', 'UNCONFIRMED', 'REFUSED')):
            result = fields[7].lower()
        self._finish(result, time.monotonic())

    def stats(self):
        return dict(self.counts, queued=len(self._queue))

    def clear(self):
        self._queue.clear()
        self._seen.clear()
        self._attempts = 0


@dataclass(slots=True)
class _PendingPose:
    sample: dict
    expected_values: tuple
    sent_at: float
    server_npc_health: dict | None = None


@dataclass
class _View:
    serial: int = 0
    renewal: str | None = None
    binding: tuple | None = None
    active: tuple | None = None
    deadline: float = 0
    pending: deque[_PendingPose] = field(default_factory=lambda: deque(maxlen=_MAX_PENDING))
    samples_confirmed: int = 0
    velocity_samples_confirmed: int = 0
    last_confirmed: dict | None = None
    last_nonzero_velocity_confirmed: dict | None = None

    def replace(self, binding):
        self.active = binding
        self.pending.clear()


class CompanyMotionObserver:
    """Keep one observed hull per native slot (up to 3 cockpit slots plus independent map) and a bounded receipt history."""

    def __init__(self, registry, send, *, trial_index=None, cockpit_playback_slots=0, private_map_marker=False,
                 roster_with_samples=False, flight_trail_trial=False, sync_npc_shield=False):
        self._epoch, self._own_index = registry
        if type(sync_npc_shield) is not bool or (sync_npc_shield and (
                self._epoch != npc_fixture.REGISTRY_EPOCH or type(self._own_index) is not int
                or self._own_index not in npc_fixture.SHIELD_PILOTS
                or trial_index != npc_fixture.NPC_INDEX or cockpit_playback_slots)):
            raise ValueError('NPC shield sync requires the isolated radar observer')
        self._sync_npc_shield = sync_npc_shield
        self._npc_receipt_reader = None
        self._refresh_npc_view = None
        self._refresh_after_hit = 0
        if trial_index is not None and (type(trial_index) is not int or not 1 <= trial_index <= 200000
                                        or trial_index == self._own_index):
            raise ValueError('invalid local cockpit trial index')
        if type(cockpit_playback_slots) is not int or not 0 <= cockpit_playback_slots <= MAX_COCKPIT_PILOTS:
            raise ValueError('invalid cockpit playback slot count')
        if trial_index is not None and cockpit_playback_slots > 1:
            raise ValueError('cannot combine single trial_index with multi-pilot cockpit slots')
        if type(flight_trail_trial) is not bool or (flight_trail_trial and (
                not cockpit_playback_slots or trial_index is not None)):
            raise ValueError('flight trail requires automatic cockpit playback')
        self._flight_trail_trial = flight_trail_trial
        self._private_map_marker = private_map_marker
        self._roster_with_samples = roster_with_samples
        self._trial_index = trial_index
        self._cockpit_playback_slots = frozenset(COCKPIT_SLOTS[:cockpit_playback_slots])
        slot_names = (*COCKPIT_SLOTS[:cockpit_playback_slots], 'map') if cockpit_playback_slots > 1 else _SLOTS
        self._active_tracks = {}
        self._send = send
        self._set_views = None
        self._slots = {name: _View() for name in slot_names}
        self._subscribed = ()
        self._last_confirmed = None
        self._npc_comparisons = 0
        self._largest_shield_gap = None
        self._pilot_roster = None
        self._roster_revision = 0
        self._next_roster_heartbeat = 0
        self.company_knowledge_enabled = bool(private_map_marker is True and self._cockpit_playback_slots
                                             and trial_index is None and type(self._epoch) is str
                                             and _TOKEN.fullmatch(self._epoch) and type(self._own_index) is int
                                             and 1 <= self._own_index <= 200000)
        self._knowledge = None

    def set_company_knowledge(self, rows):
        """Queue one validated batch from the authenticated Company stream."""
        if (not self.company_knowledge_enabled or type(rows) not in (tuple, list)
                or not 1 <= len(rows) <= 8 or not all(_discovery(row) for row in rows)):
            return
        if self._knowledge is None:
            self._knowledge = _CompanyKnowledge(self._epoch, self._own_index)
        self._knowledge.add(rows)

    def set_pilot_roster(self, indices):
        """Publish the current authenticated roster or withdraw it with None."""
        if self._npc_receipt_reader is None and (not self._cockpit_playback_slots or self._trial_index is not None):
            return
        if indices is not None and (type(indices) is not tuple or len(indices) > MAX_COCKPIT_PILOTS
                or any(type(index) is not int or not 1 <= index <= 200000
                       or index == self._own_index for index in indices)
                or tuple(sorted(set(indices))) != indices):
            return
        if indices != self._pilot_roster and self._roster_revision < MAX_COUNTER:
            self._pilot_roster = indices
            self._roster_revision += 1
            self._send_roster(time.monotonic())

    def _send_roster(self, now):
        self._next_roster_heartbeat = now + _ROSTER_HEARTBEAT
        indices = ('-',) if self._pilot_roster is None else self._pilot_roster
        self._send('|'.join(map(str, ('ROSTER', self._epoch, self._roster_revision, *indices))))

    def bind_views(self, set_views):
        self._set_views = set_views

    def _sync_views(self):
        sectors = {}
        for view in self._slots.values():
            if view.active is not None:
                sector, index, _, _ = view.active
                sectors.setdefault(sector, set()).add(index)
        subscribed = tuple((sector, tuple(sorted(indices))) for sector, indices in sorted(sectors.items()))
        if subscribed != self._subscribed:
            self._subscribed = subscribed
            self._set_views([{'sector_macro': sector, 'indices': list(indices)} for sector, indices in subscribed])

    def _end_slot(self, slot):
        track = self._active_tracks.pop(slot, None)
        if track is None:
            return
        serial, index, generation, sector = track
        # A still-queued native SEEN must not certify a pose after revocation.
        self._slots[slot].pending.clear()
        self._send(f'END|{slot}|{serial}|{self._epoch}|{index}|{generation}|{sector}')

    def _suspend_slot(self, slot):
        """Stop an automatic cockpit track without revoking its pilot."""
        if slot not in self._cockpit_playback_slots or self._trial_index is not None:
            self._end_slot(slot)
            return
        serial, index, generation, sector = self._active_tracks.pop(slot)
        view = self._slots[slot]
        view.replace(None)
        # A fresh native serial fences queued local packets in both directions.
        # Retry on an old heartbeat if this loopback datagram gets lost.
        view.renewal = f'RESET_VIEW|{slot}|{serial}|{self._epoch}|{index}|{generation}|{sector}'
        self._send(view.renewal)

    def expire(self):
        now = time.monotonic()
        if self._roster_revision and now >= self._next_roster_heartbeat:
            # The local UDP peer may bind after admission, and datagrams may be lost.
            self._send_roster(now)
        for slot, view in self._slots.items():
            if view.active is not None and now >= view.deadline:
                if slot in self._active_tracks:
                    self._suspend_slot(slot)
                view.replace(None)
        self._sync_views()
        if self._knowledge is not None and self._pilot_roster is not None:
            self._knowledge.tick(self._send, now)

    def cockpit_binding(self):
        """Return the current immutable native cockpit binding, separate from map interest."""
        view = self._slots['cockpit']
        return view.active if time.monotonic() < view.deadline else None

    def placement_roster_revision(self, index):
        """Return the current bounded native roster proof for one eligible pilot."""
        if 0 < self._roster_revision < MAX_COUNTER and index in (self._pilot_roster or ()):
            return self._roster_revision
        return None

    def missing_radar_pilots(self, sector):
        """Find rostered pilots without a current cockpit view in this sector."""
        now = time.monotonic()
        visible = set()
        for slot in self._cockpit_playback_slots:
            view = self._slots[slot]
            if view.active is not None and now < view.deadline and view.active[0] == sector:
                visible.add(view.active[1])
        return tuple(index for index in (self._pilot_roster or ()) if index not in visible)

    def _view(self, slot, view, serial, sector, index_text, actor, code):
        if (sector, index_text, actor, code) == ('-', '0', '-', '-'):
            binding = None
        else:
            index = _counter(index_text, 200000)
            if (index is None or index == self._own_index or not SECTOR.fullmatch(sector)
                    or not _valid_actor(actor) or not _CODE.fullmatch(code)):
                return
            binding = (sector, index, actor, code)
        if serial < view.serial or (serial == view.serial and binding != view.binding):
            return
        new_serial = serial != view.serial
        if not new_serial and view.renewal is not None:
            self._send(view.renewal)
            return
        view.renewal = None
        view.serial, view.binding = serial, binding
        view.deadline = time.monotonic() + _TTL
        if new_serial or binding != view.active:
            if slot in self._active_tracks:
                self._end_slot(slot)
            view.replace(binding)
            self._sync_views()

    def receive(self, fields):
        """Receive only from the source's authenticated, process-owned peer."""
        if fields and fields[0] == 'MAP_RESULT':
            if self._knowledge is not None and self._pilot_roster is not None:
                self._knowledge.result(fields)
            return
        if self._set_views is None or len(fields) not in (8, 18, 21, 22):
            return
        kind, slot, serial_text, epoch, *body = fields
        view = self._slots.get(slot)
        serial = _counter(serial_text)
        if view is None or serial is None or epoch != self._epoch:
            return
        self.expire()
        if kind == 'VIEW' and len(body) == 4:
            self._view(slot, view, serial, *body)
        elif kind == 'SEENHP' and len(body) == 18 and serial == view.serial and view.active is not None:
            try:
                health = decode_npc_health_fields(body[14:])
            except ValueError:
                return
            self._seen(slot, view, *body[:6], tuple(body[6:14]), local_health=health)
        elif (kind, len(body)) in (('SEEN', 14), ('SEEN4', 17)) and serial == view.serial and view.active is not None:
            self._seen(slot, view, *body[:6], tuple(body[6:]))

    def _seen(self, slot, view, index_text, generation, sequence_text, sector, actor, code, values, *, local_health=None):
        index, sequence = _counter(index_text, 200000), _counter(sequence_text)
        if ((sector, index, actor, code) != view.active or sequence is None
                or not _TOKEN.fullmatch(generation)):
            return
        now = time.monotonic()
        for offset, pending in enumerate(view.pending):
            sample = pending.sample
            if generation != sample['generation'] or sequence != sample['sequence']:
                continue
            if values != pending.expected_values:
                return
            for _ in range(offset + 1):
                view.pending.popleft()
            if now - pending.sent_at >= _TTL:
                return
            velocity = sample['real_velocity']
            view.samples_confirmed += 1
            view.velocity_samples_confirmed += int(velocity is not None)
            view.last_confirmed = self._last_confirmed = {
                'slot': slot, 'serial': view.serial, 'epoch': self._epoch, 'index': index,
                'generation': generation, 'sequence': sequence, 'sector_macro': sector,
                'code': code, 'position': {axis: sample[axis] for axis in 'xyz'},
                'real_velocity': velocity, 'source_time': sample['source_time'],
                'capture_time': sample['capture_time'],
            }
            if sample['version'] == 4:
                view.last_confirmed['orientation'] = sample['orientation']
            if pending.server_npc_health is not None:
                # SEEN confirms the local pose binding only. The attached
                # reading is evidence from the provider, never local health.
                view.last_confirmed['server_npc_health'] = pending.server_npc_health
                if local_health is not None:
                    self._compare_npc_health(view.last_confirmed, local_health)
                    if self._sync_npc_shield and slot == 'cockpit' and not view.pending:
                        self._offer_npc_shield(view.last_confirmed, pending.sent_at, now)
            if velocity is not None and any(component != 0 for component in velocity.values()):
                view.last_nonzero_velocity_confirmed = view.last_confirmed
            return

    def bind_npc_shooter(self, confirmed_through, refresh_view):
        """Attach before processing the first pose. Never switch existing observers into shooter mode."""
        if (not self._sync_npc_shield or self._npc_receipt_reader is not None
                or self._last_confirmed is not None or not callable(confirmed_through) or not callable(refresh_view)):
            raise ValueError('NPC shooter requires an unused shield observer')
        self._npc_receipt_reader = confirmed_through
        self._refresh_npc_view = refresh_view

    def _offer_npc_shield(self, pose, sent_at, now):
        """Only the newest, locally acknowledged radar pose can start an MD check."""
        if (pose['index'], pose['code'], pose['sector_macro']) != (
                npc_fixture.NPC_INDEX, npc_fixture.NPC_CODE, npc_fixture.SECTOR):
            return
        receipt = ()
        if self._npc_receipt_reader is not None:
            confirmed = self._npc_receipt_reader()
            if type(confirmed) is not int or not 1 <= confirmed <= MAX_COUNTER:
                return
            if confirmed != self._refresh_after_hit:
                # This very pose could predate the final hit. Only the next
                # server-side capture on the replacement view can be used.
                if confirmed > self._refresh_after_hit and self._refresh_npc_view():
                    self._refresh_after_hit = confirmed
                return
            receipt = (confirmed,)
        server = pose['server_npc_health']
        local = pose['local_npc_health']
        if (not 0 <= now - sent_at < _SHIELD_OFFER_TTL
                or min(server['shield'], local['shield'], server['hull']) <= 0
                or matches_health_points(server['shield'], local['shield'])
                or any(server[key] != local[key] for key in ('shieldmax', 'hull', 'hullmax'))):
            return
        values = (format(server[key], '.17g') for key in ('shield', 'shieldmax', 'hull', 'hullmax'))
        self._send('|'.join(map(str, (
            'NPC_SHIELD', 'cockpit', pose['serial'], self._epoch, pose['index'], pose['generation'],
            pose['sequence'], pose['sector_macro'], *values, *receipt,
        ))))

    def _compare_npc_health(self, pose, local_health):
        """These samples share a pose receipt, not a synchronized game clock."""
        self._npc_comparisons += 1
        pose['local_npc_health'] = local_health
        gap = abs(pose['server_npc_health']['shield'] - local_health['shield'])
        if self._largest_shield_gap is None or gap > self._largest_shield_gap['difference']:
            self._largest_shield_gap = dict(difference=gap, pose=pose)

    def correlate_npc_health(self, sample, code, health):
        """Associate a reading only with the pose just forwarded to this exact slot."""
        for view in self._slots.values():
            if not view.pending or view.active is None or view.active[3] != code:
                continue
            latest = view.pending[-1]
            if latest.sample == sample and latest.server_npc_health is None:
                latest.server_npc_health = health.copy()

    def snapshot(self, sample):
        self._snapshot(sample)

    def snapshot_with_trail(self, sample, rows):
        """Send a bounded history only with this newest cockpit snapshot."""
        self._snapshot(sample, rows if self._flight_trail_trial else None)

    def _snapshot(self, sample, rows=None):
        # The X4 UDP module uses QPC on Windows, including with Python 3.11/3.12
        # where time.monotonic uses GetTickCount64 instead.
        received_at = time.perf_counter() if sys.platform == 'win32' else time.monotonic()
        self.expire()
        sample = motion_value(sample, allow_v4=True)
        if sample['version'] not in REAL_TIME_MOTION_VERSIONS or sample['epoch'] != self._epoch:
            return
        trailer = ''
        if rows is not None:
            try:
                points = validate_trail(sample, rows)
            except ValueError:
                points = []
            if points:
                trailer = TRAIL_SAMPLE_SUFFIX + b64encode(
                    b''.join(_TRAIL_POINT.pack(*point) for point in points)).decode('ascii')
        rate = sample['real_velocity']
        position = tuple(format(sample[axis], '.17g') for axis in 'xyz')
        velocity = ('-', '-', '-') if rate is None else tuple(format(rate[axis], '.17g') for axis in 'xyz')
        clocks = tuple(format(sample[key], '.17g') for key in ('source_time', 'capture_time'))
        values = (*position, *velocity, *clocks)
        angles = ()
        if sample['version'] == 4:
            angles = tuple(format(sample['orientation'][axis], '.17g') for axis in ORIENTATION_AXES)
        for slot, view in self._slots.items():
            if view.active is None or (sample['sector_macro'], sample['index']) != view.active[:2]:
                continue
            track = None
            is_timed = (
                (slot == 'map' and self._private_map_marker)
                or (slot == 'cockpit' and sample['index'] == self._trial_index)
                or (self._trial_index is None and slot in self._cockpit_playback_slots)
            )
            if is_timed:
                track = view.serial, sample['index'], sample['generation'], sample['sector_macro']
                if self._active_tracks.get(slot) != track:
                    self._end_slot(slot)
            local_clock = ()
            if track is not None:
                # The opt-in local consumer needs the original launcher
                # timestamp. The remote sender clock is a separate domain.
                local_clock = (format(received_at, '.17g'),)
            message = '|'.join(map(str, (
                'REMOTE4' if angles else 'REMOTE', slot, view.serial, self._epoch, sample['index'],
                sample['generation'], sample['sequence'], sample['sector_macro'], *values, *local_clock, *angles,
            )))
            if ((self._roster_with_samples or trailer) and slot in self._cockpit_playback_slots
                    and sample['index'] in (self._pilot_roster or ())):
                roster = ROSTER_SAMPLE_SUFFIX + '|'.join(map(str, (self._roster_revision, *self._pilot_roster)))
                if trailer and _NATIVE_PREFIX_BYTES + len(message) + len(roster) + len(trailer) <= MAX_NATIVE_DATAGRAM:
                    message += roster + trailer
                elif self._roster_with_samples:
                    message += roster
            if self._send(message):
                view.pending.append(_PendingPose(sample, (*values, *angles), time.monotonic()))
                if track is not None:
                    self._active_tracks[slot] = track

    def resume_route(self):
        """The single previously forwarded trial route, without pose or clocks."""
        if self._sync_npc_shield:
            return None
        track = self._active_tracks.get('cockpit')
        return track[1:] if track is not None else None

    def resume_routes(self):
        """All active cockpit playback routes, deduplicated by ship index."""
        if self._sync_npc_shield:
            return []
        by_index = {}
        for slot in COCKPIT_SLOTS:
            track = self._active_tracks.get(slot)
            if track is not None:
                by_index[track[1]] = track[1:]
        return [by_index[index] for index in sorted(by_index)]

    def transport_lost(self, index, generation):
        """Clear old receipts and revoke the optional map display on transport loss."""
        if self._sync_npc_shield:
            track = self._active_tracks.get('cockpit')
            if track is not None and track[1:3] == (index, generation):
                self._end_slot('cockpit')
        map_track = self._active_tracks.get('map')
        if map_track is not None and map_track[1:3] == (index, generation):
            self._end_slot('map')
        for view in self._slots.values():
            if view.active is not None and view.active[1] == index:
                view.pending = deque((item for item in view.pending if item.sample['generation'] != generation),
                                     maxlen=_MAX_PENDING)

    def end(self, index, generation):
        for slot, track in tuple(self._active_tracks.items()):
            if track[1:3] == (index, generation):
                self._end_slot(slot)
        self.transport_lost(index, generation)

    def reset_route(self, index, generation):
        """Only this pilot changed sector. Other cockpit tracks remain live."""
        for slot, track in tuple(self._active_tracks.items()):
            if track[1:3] == (index, generation):
                self._suspend_slot(slot)
        self.transport_lost(index, generation)

    def reset_window(self):
        """A world pause or resume preserves the existing pilots' grants."""
        for slot in tuple(self._active_tracks):
            self._suspend_slot(slot)
        for view in self._slots.values():
            view.pending.clear()

    def reset_world(self):
        self.company_knowledge_enabled = False
        if self._knowledge is not None:
            self._knowledge.clear()
        for slot in tuple(self._active_tracks):
            self._end_slot(slot)
        for view in self._slots.values():
            view.pending.clear()

    def stats(self):
        slots = {
            name: {'samples_confirmed': slot.samples_confirmed,
                   'velocity_samples_confirmed': slot.velocity_samples_confirmed,
                   'last_confirmed': slot.last_confirmed,
                   'last_nonzero_velocity_confirmed': slot.last_nonzero_velocity_confirmed}
            for name, slot in self._slots.items()
        }
        comparisons = {}
        if self._npc_comparisons:
            comparisons = dict(npc_comparisons=self._npc_comparisons, largest_npc_shield_gap=self._largest_shield_gap)
        if self._knowledge is not None:
            comparisons['company_knowledge'] = self._knowledge.stats()
        return deepcopy({
            **comparisons,
            'samples_confirmed': sum(slot.samples_confirmed for slot in self._slots.values()),
            'velocity_samples_confirmed': sum(slot.velocity_samples_confirmed for slot in self._slots.values()),
            'last_confirmed': self._last_confirmed,
            'slots': slots,
        })
