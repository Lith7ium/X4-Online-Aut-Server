"""Publish the selected cockpit and receive explicitly observed ships over the TLS bridge."""
from copy import deepcopy
from dataclasses import dataclass
import re
import socket
import time

from .company_limits import MAX_COCKPIT_PLAYBACK_PILOTS
from .company_flight_path import assess_flight_path
from .company_motion_timing import MotionTransportTrace
from .company_motion_trail import validate_trail
from .company_motion_frames import (BIND_TIMEOUT, MAX_COUNTER, OBSERVER_SNAPSHOT_CREDIT, SECTOR as MOTION_SECTOR, encode_frame,
                                    MAX_COMPANY_KNOWLEDGE, company_knowledge_rows,
                                    normalize_views, npc_health_target, npc_health_value, read_frames,
                                    validate_pilot_roster, validate_radar_contact, view_matches)
from .company_npc_measurement import (MEASUREMENT_KIND, NPC_CODE, NPC_INDEX, PILOT_INDEX,
                                      RADAR_ENDED, REGISTRY_EPOCH, SECTOR, measurement_value, native_capture_now)
from .experimental_tcp_motion import REAL_TIME_MOTION_VERSIONS, motion_value
from .trusted_load_messages import validate_ship_motion_credential

_HEX32 = re.compile(r'[0-9a-f]{32}')
_RADAR_SCOPE_LIFETIME = 1.0
_FLIGHT_ANCHOR_LIFETIME = 5.0


@dataclass(slots=True)
class _RadarRequest:
    target: int
    window: int
    request_id: int
    sector: str
    radius: float
    scope_revision: int
    observer_sequence: int
    local_generation: str
    deadline: float
    sent: bool = False


def validate_coalesced_return_trial(requested, source):
    if type(requested) is not bool or (requested and not callable(getattr(source, 'coalesced_return', None))):
        raise ValueError('coalesced returns require local sector observations')


class CompanyMotionClient:
    """Poll on the player owner thread with bounded publisher and observer receipts."""

    def __init__(self, port, credential, source, validate_peer, *, on_snapshot=None, on_end=None,
                 on_view_reset=None, on_transport_lost=None, on_route_reset=None, on_clock=None, trial_index=None,
                 resume_route=None, cockpit_playback_limit=None, resume_routes=None,
                 on_pilot_roster=None, on_company_knowledge=None, _latest_seen=None, npc_measurement_source=None,
                 radar_contact_scope=None, on_radar_contact=None, radar_visit_start=False, on_flight_trail=None,
                 snapshot_credit_trial=False, transport_trace=None, coalesced_return_trial=False):
        if transport_trace is not None and type(transport_trace) is not MotionTransportTrace:
            raise ValueError('invalid private motion transport trace')
        self._transport_trace = transport_trace
        validate_coalesced_return_trial(coalesced_return_trial, source)
        self._coalesced_return_trial = coalesced_return_trial
        if type(snapshot_credit_trial) is not bool:
            raise ValueError('invalid snapshot credit trial setting')
        self._snapshot_credit = OBSERVER_SNAPSHOT_CREDIT if snapshot_credit_trial else 1
        epoch, index = source.registry
        self._npc_health_sink = getattr(source, 'npc_health_sink', None)
        self._npc_health_after_view = getattr(source, 'sync_npc_shield', False) is True
        if self._npc_health_after_view and self._npc_health_sink is None:
            raise ValueError('NPC shield sync requires observed NPC health')
        self._npc_health_target = None
        if self._npc_health_sink is not None:
            target = getattr(source, 'observed_npc', None)
            if not (callable(self._npc_health_sink) and callable(on_snapshot) and type(target) is tuple):
                raise ValueError('NPC health requires a registered NPC observer')
            self._npc_health_target = npc_health_target(list(target), index)
        if on_flight_trail is not None and not (callable(on_flight_trail) and callable(on_snapshot) and callable(on_end)):
            raise ValueError('flight trail requires a snapshot observer')
        self._source_trail = getattr(source, 'flight_trail', None)
        self._trail_baseline_sequence = 0
        self._on_flight_trail = on_flight_trail
        self._flight_anchors = {}
        self._flight_trail_enabled = self._source_trail is not None or on_flight_trail is not None
        if any(callback is not None and not callable(callback)
               for callback in (on_view_reset, on_transport_lost, on_route_reset, on_clock, on_pilot_roster)):
            raise ValueError('invalid movement observation callback')
        if on_route_reset is not None and cockpit_playback_limit is None:
            raise ValueError('route reset requires automatic cockpit playback')
        if npc_measurement_source is not None and (
                not callable(npc_measurement_source) or (epoch, index) != (REGISTRY_EPOCH, PILOT_INDEX)
                or getattr(source, 'observed_npc', None) != (NPC_INDEX, NPC_CODE)
                or getattr(source, 'registered_npc_hold_trial', False)
                or trial_index is not None or cockpit_playback_limit is not None):
            raise ValueError('private NPC measurement requires the designated radar-only pilot')
        if ((radar_contact_scope is not None or on_radar_contact is not None)
                and not (callable(radar_contact_scope) and callable(on_radar_contact) and on_pilot_roster is not None)):
            raise ValueError('radar contact requires a local scope, result observer and negotiated roster')
        if type(radar_visit_start) is not bool or radar_visit_start and (
                on_route_reset is None or radar_contact_scope is None):
            raise ValueError('radar visit start requires radar contacts and route reset')
        self._radar_visit_start = radar_visit_start
        if on_pilot_roster is not None and cockpit_playback_limit is None:
            raise ValueError('pilot roster requires cockpit playback')
        if on_company_knowledge is not None and (not callable(on_company_knowledge) or on_pilot_roster is None):
            raise ValueError('Company knowledge requires a cockpit observer with a pilot roster')
        if (trial_index is not None or resume_route is not None) and (
                cockpit_playback_limit is not None or resume_routes is not None):
            raise ValueError('cannot combine single trial_index with multi-pilot cockpit playback')
        if cockpit_playback_limit is not None:
            if (on_transport_lost is None or type(cockpit_playback_limit) is not int
                    or not 1 <= cockpit_playback_limit <= MAX_COCKPIT_PLAYBACK_PILOTS):
                raise ValueError('invalid cockpit playback limit')
        elif (trial_index is not None or on_transport_lost is not None) and (
                on_transport_lost is None or type(trial_index) is not int
                or not 1 <= trial_index <= 200000 or trial_index == index):
            raise ValueError('invalid movement trial index')
        if resume_route is not None and (
                trial_index is None or type(resume_route) is not tuple or len(resume_route) != 3
                or resume_route[0] != trial_index):
            raise ValueError('movement resume route does not match trial index')
        normalized_resume_routes = None
        if resume_routes is not None:
            if cockpit_playback_limit is None or type(resume_routes) not in (list, tuple) or len(resume_routes) > cockpit_playback_limit:
                raise ValueError('invalid cockpit resume routes')
            seen_r = set()
            normalized_resume_routes = []
            for item in resume_routes:
                if (type(item) not in (list, tuple) or len(item) != 3
                        or type(item[0]) is not int or not 1 <= item[0] <= 200000
                        or item[0] == index or item[0] in seen_r):
                    raise ValueError('invalid cockpit resume route entry')
                seen_r.add(item[0])
                normalized_resume_routes.append(tuple(item))
        if type(credential) is not dict or not callable(validate_peer):
            raise ValueError('movement admission and local source validator required')
        credential = validate_ship_motion_credential(credential, index=index, registry_epoch=epoch,
                                                     session_epoch=credential.get('session_epoch'))
        if not (type(port) is int and 1 <= port <= 65535):
            raise ValueError('local movement bridge required')
        self._connection = socket.create_connection(('127.0.0.1', port), timeout=2)
        try:
            self._connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self._connection.setblocking(False)
            bind = {'kind': 'bind_motion', 'ticket': credential['ticket']}
            if self._npc_health_target is not None:
                bind['npc_health'] = list(self._npc_health_target)
            if self._npc_health_after_view:
                bind['npc_health_after_view'] = True
            if coalesced_return_trial:
                bind['coalesced_return'] = True
            if snapshot_credit_trial:
                bind['snapshot_credit'] = self._snapshot_credit
            if self._flight_trail_enabled:
                bind['flight_trail'] = True
            if trial_index is not None:
                bind.update(loss_notifications=True, trial_index=trial_index)
            if resume_route is not None:
                bind['resume_route'] = resume_route
            if cockpit_playback_limit is not None:
                bind.update(loss_notifications=True, cockpit_playback_limit=cockpit_playback_limit)
            if on_route_reset is not None:
                bind['route_reset'] = True
            if normalized_resume_routes:
                bind['resume_routes'] = [list(item) for item in normalized_resume_routes]
            if on_pilot_roster is not None:
                bind['pilot_roster'] = True
            if on_company_knowledge is not None:
                bind['company_knowledge'] = True
            if npc_measurement_source is not None:
                bind[MEASUREMENT_KIND] = True
            if radar_contact_scope is not None:
                bind['radar_contact'] = True
            if radar_visit_start:
                bind['radar_visit_start'] = True
            self._outgoing = encode_frame(bind)
        except BaseException:
            self._connection.close()
            raise
        self._source = source
        self._motion_gap_count = getattr(source, 'motion_gap_count', 0)
        self._discard_pending_motion = getattr(source, 'discard_pending_motion', None)
        self._source_filters_prior_samples = False
        self._validate_peer = validate_peer
        self._on_snapshot = on_snapshot
        self._on_end = on_end
        self._on_route_reset = on_route_reset
        self._on_view_reset = on_view_reset
        self._on_transport_lost = on_transport_lost
        self._on_clock = on_clock
        self._on_pilot_roster = on_pilot_roster
        self._on_company_knowledge = on_company_knowledge
        self._knowledge_registry = (epoch, index) if on_company_knowledge is not None else None
        self._knowledge_seen = None
        self._pilot_roster = None
        self._radar_contact_scope, self._on_radar_contact = radar_contact_scope, on_radar_contact
        self._radar_request_id = 0
        self._radar_request = self._radar_result = None
        self._latest_native_generation = self._awaiting_native_generation = self._acked_native_generation = None
        self._trial_index = trial_index
        self._resume_route = resume_route
        self._cockpit_playback_limit = cockpit_playback_limit
        self._resume_routes = normalized_resume_routes if normalized_resume_routes else None
        self._generation = credential['generation']
        self._npc_measurement_source = npc_measurement_source
        self._npc_measurement_sequence = 0
        self._npc_measurement_seen_view = False
        self._incoming = bytearray()
        self._bind_deadline = time.monotonic() + BIND_TIMEOUT
        self.disconnected_before_bind = False
        self._window = None
        self._running = False
        self._last_sequence = 0
        self._last_sector = None
        self._awaiting_sample = self._latest = None
        # Preserve receipt order and hold each ship slot until its full acknowledgement is sent.
        self._receipts = {}
        self._sending_receipt = None
        self._desired_view = None
        self._sent_view = None
        self._visible = {}
        self._hidden = set()
        # Retained pairs can receive a frame already in flight on an older
        # revision. Removed pairs cannot resume on that revision if reselected.
        self._route_revisions = {}
        # Keep watermarks across clear, clock changes, and optional link replacement.
        self._latest_seen = {} if _latest_seen is None else _latest_seen
        self._view_id = 0
        self._stats = dict(samples_acknowledged=0, velocity_samples_acknowledged=0,
                           snapshots_received=0, visibility_ends=0)

    def stats(self):
        return deepcopy(self._stats)

    def _current_radar_scope(self):
        try:
            scope = self._radar_contact_scope()
        except (OSError, ValueError):
            return None
        if type(scope) is not tuple or len(scope) != 4:
            return None
        sector, radius, observed_at, revision = scope
        now = native_capture_now()
        if (isinstance(sector, str) and MOTION_SECTOR.fullmatch(sector)
                and type(radius) in (int, float) and 0 < radius <= 1e8
                and type(observed_at) in (int, float) and 0 <= observed_at <= now
                and now - observed_at < _RADAR_SCOPE_LIFETIME
                and type(revision) is int and 0 < revision <= MAX_COUNTER):
            return scope
        return None

    def request_radar_contact(self, target_index):
        """Schedule one query for a rostered pilot. No view is opened by the result.

        The scope callback returns (sector, range_metres, local monotonic receipt
        time in X4's local capture clock domain, scope revision) or None.
        The revision changes on scope/seat reset.
        """
        if (self._radar_contact_scope is None or not self._running or type(target_index) is not int
                or target_index not in (self._pilot_roster or ())):
            return False
        now = time.monotonic()
        if self._radar_request is not None and now < self._radar_request.deadline:
            return False
        scope = self._current_radar_scope()
        ack = self._stats.get('last_acknowledged_sample')
        if (scope is None or ack is None or ack['window'] != self._window or ack['sector_macro'] != scope[0]
                or ack['generation'] != self._generation or self._acked_native_generation != self._source.local_generation
                or self._radar_request_id == MAX_COUNTER):
            return False
        sector, radius, observed_at, revision = scope
        remaining = _RADAR_SCOPE_LIFETIME - (native_capture_now() - observed_at)
        if remaining <= 0:
            return False
        self._radar_request_id += 1
        self._radar_request = _RadarRequest(target_index, self._window, self._radar_request_id, sector, radius,
                                            revision, ack['sequence'], self._source.local_generation,
                                            time.monotonic() + remaining)
        return True

    def _receive_radar_contact(self, message):
        request_id = message.get('request_id')
        if (self._radar_contact_scope is None or set(message) != {'kind', 'window', 'request_id', 'contact'}
                or type(request_id) is not int or not 0 < request_id <= self._radar_request_id):
            raise ValueError('invalid radar contact result')
        request = self._radar_request
        if request is None or request.request_id != request_id or not request.sent:
            return
        self._radar_request = None
        contact = message['contact']
        if contact is None or time.monotonic() >= request.deadline:
            return
        validate_radar_contact(contact)
        if ('visit_start_sequence' in contact) != (self._radar_visit_start and contact['sector_revision'] > 0):
            raise ValueError('radar contact differs from negotiated sector visit proof')
        if contact['index'] != request.target or contact['sector_macro'] != request.sector:
            raise ValueError('radar contact differs from the requested pilot or sector')
        self._radar_result = request, contact

    def _radar_scope_matches(self, request):
        if (not self._running or self._window != request.window or time.monotonic() >= request.deadline
                or request.target not in (self._pilot_roster or ()) or self._last_sector != request.sector
                or self._source.local_generation != request.local_generation
                or (self._latest is not None and self._latest['sector_macro'] != request.sector)):
            return False
        scope = self._current_radar_scope()
        return scope is not None and scope[0] == request.sector and scope[1] >= request.radius and scope[3] == request.scope_revision

    def _deliver_radar_contact(self):
        result, self._radar_result = self._radar_result, None
        if result is not None:
            request, contact = result
            if self._radar_scope_matches(request):
                self._on_radar_contact(contact)

    def set_view(self, sector, indices):
        """Replace the local observation set. Callers own game visibility and rendering."""
        self.set_views([{'sector_macro': sector, 'indices': indices}])

    def set_views(self, views):
        """Replace all observed sectors at once. An empty list clears the view."""
        desired = normalize_views(views, own_index=self._source.registry[1])
        if not callable(self._on_snapshot) or not callable(self._on_end):
            raise ValueError('an observed view needs snapshot and visibility callbacks')
        if desired == self._desired_view:
            return
        self._desired_view = desired
        self._route_revisions = {
            (index, sector): revision for (index, sector), revision in self._route_revisions.items()
            if view_matches(desired, index, sector)
        }
        self._retire_outside(desired)

    def request_fresh_npc_health(self):
        """Invalidate only the selected NPC's old route and reissue its current view."""
        if not self._npc_health_after_view or not self._running or not self._desired_view:
            return False
        index = self._npc_health_target[0]
        selected = False
        for sector, indices in self._desired_view.items():
            if index in indices:
                # Until the replacement view is sent, the old in-flight frames
                # are still acknowledged but cannot reach the observation sink.
                self._route_revisions.pop((index, sector), None)
                selected = True
        return selected

    def _retire_outside(self, views, *, transport_lost=False):
        failure = None
        for index, (sector, generation) in tuple(self._visible.items()):
            if view_matches(views, index, sector):
                continue
            try:
                self._end(index, generation, transport_lost=transport_lost)
            except Exception as error:
                failure = error
        if failure is not None:
            raise failure

    def _end(self, index, generation, *, transport_lost=False, reset_route=False):
        visible = self._visible.get(index)
        if visible is not None and visible[1] == generation:
            del self._visible[index]
            self._hidden.discard(index)
            self._flight_anchors.pop(index, None)
            self._stats['visibility_ends'] += 1
            if transport_lost and (self._trial_index == index or getattr(self, '_cockpit_playback_limit', None) is not None):
                self._on_transport_lost(index, generation)
            elif reset_route and self._on_route_reset is not None:
                self._on_route_reset(index, generation)
            else:
                self._on_end(index, generation)

    def _snapshot(self, sample, trail=None, health=None):
        index, sector = sample['index'], sample['sector_macro']
        generation, sequence = sample['generation'], sample['sequence']
        previous = self._latest_seen.get(index)
        if previous is not None and generation == previous[0] and sequence <= previous[1]:
            return
        visible = self._visible.get(index)
        if visible is not None and visible != (sector, generation):
            self._end(index, visible[1], reset_route=visible[1] == generation)
        self._latest_seen[index] = generation, sequence
        self._hidden.discard(index)
        self._visible[index] = sector, generation
        if self._on_flight_trail is not None:
            now = time.monotonic()
            prior = self._flight_anchors.get(index)
            anchor = prior[0] if prior is not None and now - prior[1] < _FLIGHT_ANCHOR_LIFETIME else None
            if anchor is None:
                # Arrival time is local. Old source clocks and history carried
                # by a late frame cannot revive an expired observer track.
                trail = []
            elif trail and trail[0][0] <= anchor['sequence']:
                raise ValueError('flight trail predates the observed route')
            assessment = assess_flight_path(anchor, sample, trail or [])
            self._flight_anchors[index] = deepcopy(sample), now
            # The trial callback handles this same newest snapshot, including
            # an empty history after a stop. Each pose has one local delivery.
            self._on_flight_trail(dict(sample), trail or [], assessment)
        else:
            self._on_snapshot(dict(sample))
        if health is not None:
            self._npc_health_sink(dict(sample), health)

    def _reset_local_pose(self):
        """Invalidate unsent movement and radar references without truncating a started frame."""
        self._latest = self._last_sector = None
        self._radar_request = self._radar_result = None
        self._latest_native_generation = self._awaiting_native_generation = self._acked_native_generation = None

    def _clock(self, message, binding):
        fields = {'kind', 'window', 'running'}
        reset_indices = ()
        if binding:
            fields.add('last_sequence')
            if self._npc_health_target is not None:
                fields.add('npc_health')
                if npc_health_target(message.get('npc_health'), self._source.registry[1]) != self._npc_health_target:
                    raise ValueError('NPC health binding changed')
            if self._npc_health_after_view:
                fields.add('npc_health_after_view')
                if message.get('npc_health_after_view') is not True:
                    raise ValueError('provider did not confirm fresh NPC health')
            if self._coalesced_return_trial:
                fields.add('coalesced_return')
                if message.get('coalesced_return') is not True:
                    raise ValueError('movement bind lacks negotiated coalesced returns')
            if self._snapshot_credit > 1:
                fields.add('snapshot_credit')
                if (type(message.get('snapshot_credit')) is not int
                        or message['snapshot_credit'] != self._snapshot_credit):
                    raise ValueError('movement bind lacks negotiated snapshot credit')
            if self._flight_trail_enabled:
                fields.add('flight_trail')
                if message.get('flight_trail') is not True:
                    raise ValueError('movement bind lacks requested flight trail')
            if getattr(self, '_npc_measurement_source', None) is not None:
                fields.add(MEASUREMENT_KIND)
                if message.get(MEASUREMENT_KIND) is not True:
                    raise ValueError('private NPC measurement not negotiated')
            if self._trial_index is not None:
                fields.update(('loss_notifications', 'trial_index'))
                if (message.get('loss_notifications') is not True or type(message.get('trial_index')) is not int
                        or message['trial_index'] != self._trial_index):
                    raise ValueError('movement bind lacks negotiated trial capability')
            if self._resume_route is not None:
                fields.add('resume_valid')
                if type(message.get('resume_valid')) is not bool:
                    raise ValueError('movement bind lacks a resume verdict')
            if self._cockpit_playback_limit is not None:
                fields.update(('loss_notifications', 'cockpit_playback_limit'))
                if (message.get('loss_notifications') is not True
                        or type(message.get('cockpit_playback_limit')) is not int
                        or message['cockpit_playback_limit'] != self._cockpit_playback_limit):
                    raise ValueError('movement bind lacks negotiated cockpit playback capability')
            if self._on_route_reset is not None:
                fields.add('route_reset')
                if message.get('route_reset') is not True:
                    raise ValueError('movement bind lacks negotiated route reset')
            if self._resume_routes is not None:
                fields.add('resume_valid_indices')
                valid_indices = message.get('resume_valid_indices')
                if type(valid_indices) is not list or any(type(item) is not int for item in valid_indices):
                    raise ValueError('movement bind lacks cockpit resume verdicts')
                if self._on_route_reset is not None:
                    fields.add('resume_reset_indices')
                    reset_indices = message.get('resume_reset_indices')
                    if type(reset_indices) is not list or any(type(item) is not int for item in reset_indices):
                        raise ValueError('invalid route reset verdicts')
                verdicts = (*valid_indices, *reset_indices)
                requested = {route[0] for route in self._resume_routes}
                if len(set(verdicts)) != len(verdicts) or not set(verdicts) <= requested:
                    raise ValueError('ambiguous or unrequested cockpit resume verdict')
            if self._on_pilot_roster is not None:
                fields.add('pilot_roster')
                if message.get('pilot_roster') is not True:
                    raise ValueError('movement bind lacks negotiated pilot roster')
            if self._on_company_knowledge is not None:
                fields.add('company_knowledge')
                if type(message.get('company_knowledge')) is not bool:
                    raise ValueError('movement bind lacks Company knowledge verdict')
            if self._radar_contact_scope is not None:
                fields.add('radar_contact')
                if message.get('radar_contact') is not True:
                    raise ValueError('movement bind lacks negotiated radar contact')
            if self._radar_visit_start:
                fields.add('radar_visit_start')
                if message.get('radar_visit_start') is not True:
                    raise ValueError('movement bind lacks negotiated radar visit start')
        window = message.get('window')
        if (set(message) != fields or type(window) is not int or not 0 <= window <= MAX_COUNTER or
                type(message['running']) is not bool or binding != (self._window is None)):
            raise ValueError('invalid movement clock receipt')
        if binding:
            sequence = message['last_sequence']
            if type(sequence) is not int or not 0 <= sequence <= MAX_COUNTER:
                raise ValueError('invalid movement bind sequence')
            self._last_sequence = sequence
            if message.get('company_knowledge'):
                self._knowledge_seen = set()
            if self._on_snapshot is not None:
                self._stats['last_bound_snapshot_credit'] = self._snapshot_credit
        elif window != self._window + 1 or message['running'] == self._running:
            raise ValueError('movement clock transition out of order')
        self._window, self._running = window, message['running']
        self._reset_local_pose()
        if self._discard_pending_motion is not None:
            self._source_filters_prior_samples = self._discard_pending_motion() is True
        if not binding and not self._running:
            self._npc_measurement_source = None
        self._awaiting_sample = None
        self._receipts.clear()
        self._sent_view = None
        self._view_id = 0
        self._route_revisions.clear()
        self._clear_pilot_roster()
        # A pause ends the playback window, not the seat grant. Let observers
        # detach temporary views before retiring the previous routes.
        try:
            if self._on_clock is not None:
                self._on_clock(window, self._running)
        finally:
            self._retire_outside({})
        if binding and self._resume_route is not None:
            index, generation, sector = self._resume_route
            self._resume_route = None
            if message['resume_valid'] and self._running:
                if view_matches(self._desired_view or {}, index, sector):
                    self._visible[index] = sector, generation
            else:
                self._on_end(index, generation)
        if binding and self._resume_routes is not None:
            routes, self._resume_routes = self._resume_routes, None
            valid_set = set(message['resume_valid_indices'])
            for index, generation, sector in routes:
                if index in valid_set and self._running:
                    if view_matches(self._desired_view or {}, index, sector):
                        self._visible[index] = sector, generation
                elif index in reset_indices:
                    self._on_route_reset(index, generation)
                else:
                    self._on_end(index, generation)
        if not binding and self._on_view_reset is not None:
            self._on_view_reset()

    def _receive(self, message):
        kind = message.get('kind')
        if kind in ('motion_bound', 'motion_state'):
            self._clock(message, kind == 'motion_bound')
            return
        window = message.get('window')
        if self._window is None or type(window) is not int or window != self._window or not self._running:
            raise ValueError('received movement outside the running window')
        if kind == 'radar_contact_result':
            self._receive_radar_contact(message)
            return
        if kind == 'pilot_roster' and self._on_pilot_roster is not None:
            epoch, own_index = self._source.registry
            roster = validate_pilot_roster(message, epoch=epoch, own_index=own_index)
            if roster != self._pilot_roster:
                self._pilot_roster = roster
                self._on_pilot_roster(roster)
            return
        if kind == 'company_knowledge':
            seen = self._knowledge_seen
            if (seen is None or self._pilot_roster is None
                    or set(message) != {'kind', 'window', 'epoch', 'generation', 'index', 'offset', 'rows'}
                    or self._source.registry != self._knowledge_registry
                    or type(message['index']) is not int or message['generation'] != self._generation
                    or (message['epoch'], message['index']) != self._knowledge_registry
                    or type(message['offset']) is not int or message['offset'] != len(seen)):
                raise ValueError('unexpected Company knowledge frame')
            rows = company_knowledge_rows(message['rows'], batch=True)
            if len(seen) + len(rows) > MAX_COMPANY_KNOWLEDGE or not seen.isdisjoint(rows):
                raise ValueError('duplicate or excessive Company knowledge')
            self._on_company_knowledge(rows)
            seen.update(rows)
            return
        if kind == 'motion_sampled':
            sequence = message.get('sequence')
            if (set(message) != {'kind', 'sequence', 'window'} or type(sequence) is not int or
                    self._awaiting_sample is None or sequence != self._awaiting_sample['sequence']):
                raise ValueError('unexpected source receipt')
            sample = self._awaiting_sample
            velocity = sample['real_velocity']
            self._stats['samples_acknowledged'] += 1
            self._stats['velocity_samples_acknowledged'] += int(velocity is not None)
            # Keep exactly what went on the wire, including stripped baseline rates.
            receipt = dict(sample, window=window)
            self._stats['last_acknowledged_sample'] = receipt
            if velocity is not None and any(component != 0 for component in velocity.values()):
                self._stats['last_nonzero_velocity_acknowledged'] = receipt
            self._awaiting_sample = None
            self._acked_native_generation = self._awaiting_native_generation
            return
        view_id = message.get('view_id')
        if type(view_id) is not int or not 1 <= view_id <= self._view_id:
            raise ValueError('unexpected movement view')
        current_view = view_id == self._view_id
        snapshot_fields = {'kind', 'window', 'view_id', 'sample'}
        if self._npc_health_target is not None and 'npc_health' in message:
            snapshot_fields.add('npc_health')
        if self._flight_trail_enabled and 'trail' in message:
            snapshot_fields.add('trail')
        if kind == 'motion_snapshot' and set(message) == snapshot_fields:
            sample = motion_value(message['sample'], allow_v4=True)
            index, sector = sample['index'], sample['sector_macro']
            health = None
            if 'npc_health' in message:
                if sample['version'] != 3 or index != self._npc_health_target[0]:
                    raise ValueError('NPC health outside the selected target')
                health = npc_health_value(message['npc_health'])
            if (sample['version'] not in REAL_TIME_MOTION_VERSIONS or sample['epoch'] != self._source.registry[0]
                    or index in self._receipts or len(self._receipts) >= self._snapshot_credit):
                raise ValueError('invalid remote movement snapshot')
            if index == self._source.registry[1] or (
                current_view and not view_matches(self._sent_view, index, sector)
            ):
                raise ValueError('remote ship outside selected view')
            if view_id >= self._route_revisions.get((index, sector), MAX_COUNTER + 1):
                self._stats['snapshots_received'] += 1
                trail = validate_trail(sample, message['trail']) if 'trail' in message else None
                if self._transport_trace is not None:
                    self._transport_trace.record('observer_decoded', sample, window, self._source.registry[1])
                self._snapshot(sample, trail, health)
            self._receipts[index] = {'kind': 'motion_received', 'view_id': view_id, 'index': index,
                                     'sequence': sample['sequence'], 'generation': sample['generation']}
        elif kind in ('motion_end', 'motion_route_reset', 'motion_hidden') and (
                set(message) == {'kind', 'window', 'view_id', 'index', 'generation'}):
            if kind == 'motion_route_reset' and self._on_route_reset is None:
                raise ValueError('unnegotiated motion route reset')
            if kind == 'motion_hidden' and self._trial_index is None and self._cockpit_playback_limit is None:
                raise ValueError('unnegotiated movement loss notification')
            index, generation = message['index'], message['generation']
            if (type(index) is not int or not 1 <= index <= 200000 or
                    type(generation) is not str or not _HEX32.fullmatch(generation)):
                raise ValueError('invalid movement visibility end')
            if kind == 'motion_hidden' and self._trial_index is not None and index != self._trial_index:
                raise ValueError('remote disappearance outside trial index')
            visible = self._visible.get(index)
            if (visible is not None and visible[1] == generation
                    and view_id >= self._route_revisions.get((index, visible[0]), MAX_COUNTER + 1)):
                if kind != 'motion_hidden':
                    self._end(index, generation, reset_route=kind == 'motion_route_reset')
                elif index not in self._hidden:
                    self._hidden.add(index)
                    self._flight_anchors.pop(index, None)
                    self._on_transport_lost(index, generation)
        else:
            raise ValueError('unknown remote movement frame')

    def _next_frame(self):
        if not self._running:
            return None
        if self._receipts:
            return next(iter(self._receipts.values()))
        if self._desired_view is not None and (
            self._sent_view != self._desired_view
            or len(self._route_revisions) != sum(map(len, self._desired_view.values()))
        ):
            if self._view_id == MAX_COUNTER:
                raise ValueError('movement view revision exhausted')
            self._sent_view = self._desired_view
            self._view_id += 1
            for sector, indices in self._sent_view.items():
                for index in indices:
                    self._route_revisions.setdefault((index, sector), self._view_id)
            rows = [{'sector_macro': sector, 'indices': sorted(indices)}
                    for sector, indices in self._sent_view.items()]
            if len(rows) <= 1:
                row = rows[0] if rows else {'sector_macro': 'none', 'indices': []}
                return {'kind': 'motion_view', 'view_id': self._view_id, **row}
            return {'kind': 'motion_views', 'view_id': self._view_id, 'views': rows}
        radar = self._radar_request
        if radar is not None and not radar.sent:
            if self._radar_scope_matches(radar):
                radar.sent = True
                return dict(kind='radar_contact_query', request_id=radar.request_id, target_index=radar.target,
                            observer_sequence=radar.observer_sequence, sector_macro=radar.sector, radar_range_m=radar.radius)
            self._radar_request = None
        if self._awaiting_sample is not None or self._latest is None:
            return self._next_npc_measurement()
        sample = self._latest
        returned = None
        if self._coalesced_return_trial:
            previous = self._stats.get('last_acknowledged_sample')
            if previous is not None and previous['window'] == self._window:
                returned = self._source.coalesced_return(previous, sample)
        if returned or sample['sector_macro'] != self._last_sector:
            sample = dict(sample, real_velocity=None)
        frame = {'kind': 'motion_sample', 'sample': sample}
        if returned:
            frame['coalesced_return'] = returned
        if self._source_trail is not None and sample['real_velocity'] is not None:
            native_pose = dict(sample, generation=self._latest_native_generation)
            # Do not carry history past the last rate-less wire baseline.
            trail = [row for row in self._source_trail.previous_points(native_pose)
                     if row[0] > self._trail_baseline_sequence]
            if trail:
                frame['trail'] = trail
        return frame

    def _start_sample(self, sample):
        self._latest = None
        self._last_sector, self._last_sequence = sample['sector_macro'], sample['sequence']
        self._awaiting_sample = sample
        self._awaiting_native_generation = self._latest_native_generation
        if self._source_trail is not None and sample['real_velocity'] is None:
            self._trail_baseline_sequence = sample['sequence']

    def _next_npc_measurement(self):
        source = getattr(self, '_npc_measurement_source', None)
        if source is None:
            return None
        if not view_matches(self._desired_view or {}, NPC_INDEX, SECTOR):
            if self._npc_measurement_seen_view:
                self._npc_measurement_source = None
            return None
        self._npc_measurement_seen_view = True
        raw = source()
        if raw is None:
            return None
        if raw is RADAR_ENDED:
            self._npc_measurement_source = None
            return {'kind': MEASUREMENT_KIND, 'generation': self._generation,
                    'view_id': self._view_id, 'sample': None}
        sample = measurement_value(raw)
        if sample['sequence'] <= self._npc_measurement_sequence:
            return None
        if not 0 <= native_capture_now() - sample['capture_time'] <= 1:
            return None
        self._npc_measurement_sequence = sample['sequence']
        return {'kind': MEASUREMENT_KIND, 'generation': self._generation,
                'view_id': self._view_id, 'sample': sample}

    @property
    def wake_reader(self):
        """Current movement connection, for readiness monitoring only."""
        return self._connection if self._connection.fileno() >= 0 else None

    @property
    def native_motion_wake_reader(self):
        """A live, running link can service local native movement readiness."""
        if self._running and self.wake_reader is not None:
            return getattr(self._source, 'native_motion_wake_reader', None)
        return None

    def poll(self):
        try:
            if self._window is None and time.monotonic() > self._bind_deadline:
                raise TimeoutError('movement stream did not bind to admitted player')
            old_window = self._window
            try:
                for message in read_frames(self._connection, self._incoming):
                    self._receive(message)
            except ConnectionError:
                self.disconnected_before_bind = self._window is None and not self._incoming
                raise
            sample = self._source.poll(self._validate_peer)
            gap_count = getattr(self._source, 'motion_gap_count', 0)
            if gap_count != self._motion_gap_count:
                # Discard only unsent poses. A started TCP frame must finish,
                # but its receipt cannot establish a fresh radar position.
                self._motion_gap_count = gap_count
                self._reset_local_pose()
            # A timestamp-aware source already removed poses from before the transition.
            if (sample is not None and self._running
                    and (old_window == self._window or self._source_filters_prior_samples)):
                sample = motion_value(sample, allow_v4=True)
                if (sample['version'] not in REAL_TIME_MOTION_VERSIONS or
                        (sample['epoch'], sample['index'], sample['generation']) !=
                        (*self._source.registry, self._source.local_generation)):
                    raise ValueError('source does not match the selected local cockpit')
                if sample['sequence'] > self._last_sequence:
                    self._latest = dict(sample, generation=self._generation)
                    if self._transport_trace is not None:
                        self._transport_trace.record('source_selected', self._latest, self._window)
                    self._latest_native_generation = sample['generation']
            self._deliver_radar_contact()
            for _ in range(4):
                sample = None
                if not self._outgoing:
                    frame = self._next_frame()
                    if frame is None:
                        break
                    if frame['kind'] == 'motion_sample':
                        sample = frame['sample']
                    elif frame['kind'] == 'motion_received':
                        self._sending_receipt = frame
                    self._outgoing = encode_frame(dict(frame, window=self._window))
                try:
                    sent = self._connection.send(self._outgoing)
                except BlockingIOError:
                    if sample is not None:
                        # No byte entered TCP. Re-select the latest pose after
                        # processing new clock, source and control events.
                        self._outgoing = b''
                    break
                except ConnectionError:
                    self.disconnected_before_bind = self._window is None and not self._incoming
                    raise
                if not sent:
                    self.disconnected_before_bind = self._window is None and not self._incoming
                    raise ConnectionError('movement stream closed on write')
                if sample is not None:
                    if self._transport_trace is not None:
                        self._transport_trace.record('source_write_started', sample, self._window)
                    self._start_sample(sample)
                self._outgoing = self._outgoing[sent:]
                if not self._outgoing and self._sending_receipt is not None:
                    receipt, self._sending_receipt = self._sending_receipt, None
                    index = receipt['index']
                    # A clock transition can replace the queued receipt while
                    # the old frame still has bytes left to send.
                    if self._receipts.get(index) is receipt:
                        del self._receipts[index]
        except OSError:
            self.close(transport_lost=True)
            raise
        except BaseException:
            self.close()
            raise

    def close(self, *, transport_lost=False):
        self._outgoing = b''
        self._receipts.clear()
        self._sending_receipt = None
        self._radar_request = self._radar_result = None
        self._connection.close()
        discard = getattr(self, '_discard_pending_motion', None)
        try:
            if discard is not None:
                discard()
        finally:
            try:
                self._clear_pilot_roster()
            finally:
                self._retire_outside({}, transport_lost=transport_lost)

    def _clear_pilot_roster(self):
        previous, self._pilot_roster = self._pilot_roster, None
        if previous is not None:
            self._on_pilot_roster(None)
