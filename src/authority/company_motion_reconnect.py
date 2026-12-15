"""Keep the optional movement stream scoped to one already-admitted player."""
from copy import deepcopy
import time

from .company_limits import MAX_COCKPIT_PLAYBACK_PILOTS
from .company_motion_client import CompanyMotionClient, validate_coalesced_return_trial
from .company_motion_frames import BIND_TIMEOUT, normalize_views
from .company_motion_timing import MotionTransportTrace

_INITIAL_DELAY = .25
_MAX_DELAY = 5
_RADAR_QUERY_INTERVAL = .5
_COUNTERS = ('samples_acknowledged', 'velocity_samples_acknowledged',
             'snapshots_received', 'visibility_ends')


class _LocalSource:
    """Keep local X4 socket failures distinct from retryable TCP failures."""
    def __init__(self, source):
        self._source = source

    @property
    def registry(self):
        return self._source.registry

    @property
    def local_generation(self):
        return self._source.local_generation

    @property
    def motion_gap_count(self):
        return getattr(self._source, 'motion_gap_count', 0)

    @property
    def flight_trail(self):
        return getattr(self._source, 'flight_trail', None)

    @property
    def observed_npc(self):
        return getattr(self._source, 'observed_npc', None)

    @property
    def npc_health_sink(self):
        return getattr(self._source, 'npc_health_sink', None)

    @property
    def sync_npc_shield(self):
        return getattr(self._source, 'sync_npc_shield', False) is True

    @property
    def registered_npc_hold_trial(self):
        return getattr(self._source, 'registered_npc_hold_trial', False)

    @property
    def native_motion_wake_reader(self):
        return getattr(self._source, 'native_motion_wake_reader', None)

    @property
    def native_health_wake_reader(self):
        return getattr(self._source, 'native_health_wake_reader', None)

    @property
    def preview_wake_reader(self):
        return getattr(self._source, 'preview_wake_reader', None)

    def poll(self, validate_peer):
        try:
            return self._source.poll(validate_peer)
        except OSError:
            raise ValueError('local movement source unavailable') from None

    def coalesced_return(self, acknowledged, latest):
        try:
            return self._source.coalesced_return(acknowledged, latest)
        except OSError:
            raise ValueError('local sector observations unavailable') from None

    def discard_pending_motion(self):
        discard = getattr(self._source, 'discard_pending_motion', None)
        if discard is not None:
            try:
                return discard()
            except OSError:
                raise ValueError('local movement source unavailable') from None


class ReconnectingCompanyMotionClient:
    """Retry only the movement socket. The caller owns control and the local source.

    Construction is inert. Poll after pumping the admitted control connection;
    close before releasing that connection or its source. Never transfer this
    owner to a later admission. The optional observation callbacks run on this
    same thread. An explicit view survives a link reset without retaining poses.
    """
    def __init__(self, port, credential, source, validate_peer, *, on_snapshot=None, on_end=None,
                 on_transport_lost=None, on_world_reset=None, on_window_change=None, on_route_reset=None,
                 trial_index=None, resume_route=None,
                 cockpit_playback_limit=None, resume_routes=None, on_pilot_roster=None, on_clock=None,
                 on_company_knowledge=None,
                 on_radar_contact=None, _missing_radar_pilots=None, on_flight_trail=None,
                 snapshot_credit_trial=False, transport_trace=None, coalesced_return_trial=False):
        validate_coalesced_return_trial(coalesced_return_trial, source)
        if transport_trace is not None and type(transport_trace) is not MotionTransportTrace:
            raise ValueError('invalid private motion transport trace')
        if ((on_snapshot is not None or on_end is not None)
                and not (callable(on_snapshot) and callable(on_end))):
            raise ValueError('an observed view needs snapshot and visibility callbacks')
        if on_clock is not None and not callable(on_clock):
            raise ValueError('invalid movement clock observer')
        if on_window_change is not None and not callable(on_window_change):
            raise ValueError('invalid movement window observer')
        if on_route_reset is not None and (not callable(on_route_reset) or cockpit_playback_limit is None):
            raise ValueError('invalid automatic cockpit route reset')
        if type(snapshot_credit_trial) is not bool or (snapshot_credit_trial and on_snapshot is None):
            raise ValueError('snapshot credits require a movement observer')
        if on_flight_trail is not None and not (callable(on_flight_trail) and callable(on_snapshot)):
            raise ValueError('flight trail requires a snapshot observer')
        if (trial_index is not None or resume_route is not None) and (
                cockpit_playback_limit is not None or resume_routes is not None):
            raise ValueError('cannot combine single trial_index with multi-pilot cockpit playback')
        if on_pilot_roster is not None and (cockpit_playback_limit is None or not callable(on_pilot_roster)):
            raise ValueError('pilot roster requires automatic cockpit playback')
        if on_company_knowledge is not None and (not callable(on_company_knowledge) or on_pilot_roster is None):
            raise ValueError('Company knowledge requires a cockpit observer with a pilot roster')
        if on_radar_contact is not None and (not callable(on_radar_contact) or on_pilot_roster is None
                                              or not callable(getattr(source, 'radar_contact_scope', None))):
            raise ValueError('radar contacts require a cockpit radar reader and pilot roster')
        if cockpit_playback_limit is not None:
            if (type(cockpit_playback_limit) is not int or not 1 <= cockpit_playback_limit <= MAX_COCKPIT_PLAYBACK_PILOTS
                    or not callable(resume_routes) or not callable(on_transport_lost)):
                raise ValueError('cockpit playback needs recovery callbacks')
        elif (trial_index is not None or on_transport_lost is not None) and (
                trial_index is None or not callable(resume_route) or not callable(on_transport_lost)):
            raise ValueError('a movement trial needs recovery callbacks')
        self._port = port
        self._credential = dict(credential) if type(credential) is dict else credential
        self._source = _LocalSource(source)
        self._npc_measurement_source = (source.take_npc_measurement
                                        if getattr(source, 'registered_npc_local_measurement', False) is True else None)
        self._validate_peer = validate_peer
        self._on_snapshot, self._on_end = on_snapshot, on_end
        self._on_flight_trail = on_flight_trail
        self._snapshot_credit_trial = snapshot_credit_trial
        self._coalesced_return_trial = coalesced_return_trial
        self._transport_trace = transport_trace
        self._on_transport_lost = on_transport_lost
        self._on_route_reset = on_route_reset
        self._on_world_reset = on_world_reset
        self._on_window_change = on_window_change if on_window_change is not None else on_world_reset
        self._on_clock = on_clock
        self._trial_index = trial_index
        self._resume_route = resume_route
        self._cockpit_playback_limit = cockpit_playback_limit
        self._resume_routes = resume_routes
        self._on_pilot_roster = on_pilot_roster
        self._on_company_knowledge = on_company_knowledge
        self._on_radar_contact = on_radar_contact
        self._radar_scope = source.radar_contact_scope if on_radar_contact is not None else None
        self._missing_radar_pilots = _missing_radar_pilots
        self._radar_visit_start = _missing_radar_pilots is not None and on_route_reset is not None
        self._next_radar_query = 0.0
        self._last_radar_target = 0
        self._retry_without_roster = False
        self._initial_bind_until = (None if trial_index is None and cockpit_playback_limit is None
                                    else time.monotonic() + BIND_TIMEOUT)
        self._clock = None
        self._view = None
        self._latest_seen = {}
        self._client = None
        self._closed = False
        self._retry_at = 0.0
        self._retry_delay = _INITIAL_DELAY
        self._finished_stats = dict.fromkeys(_COUNTERS, 0)
        self.failure = None

    @property
    def wake_reader(self):
        """Only expose the current movement link during its lifetime."""
        if self._client is not None and not self._closed and self.failure is None:
            return self._client.wake_reader
        return None

    @property
    def native_motion_wake_reader(self):
        if self._client is not None and not self._closed and self.failure is None:
            return self._client.native_motion_wake_reader
        return None

    @property
    def native_health_wake_reader(self):
        if self.wake_reader is not None:
            return self._source.native_health_wake_reader
        return None

    @property
    def preview_wake_reader(self):
        if not self._closed and self.failure is None:
            return self._source.preview_wake_reader
        return None

    def set_view(self, sector, indices):
        """Set the effective observation scope for the current or next link."""
        self.set_views([{'sector_macro': sector, 'indices': indices}])

    def set_views(self, views):
        """Replace the observation scope for the current or next link."""
        view = normalize_views(views, own_index=self._source.registry[1])
        if self._on_snapshot is None:
            raise ValueError('an observed view needs snapshot and visibility callbacks')
        if self._closed or self.failure is not None:
            raise RuntimeError('movement stream unavailable')
        if view == self._view:
            return
        self._view = view
        try:
            self._apply_view()
        except ValueError:
            self._fail()
            self._finish_link()

    def _apply_view(self):
        if self._client is not None and self._view is not None:
            self._client.set_views([{'sector_macro': sector, 'indices': sorted(indices)}
                                    for sector, indices in self._view.items()])

    def request_fresh_npc_health(self):
        """Retire old local receipts at the same time as the remote view."""
        if (self._client is None or self._on_window_change is None
                or not self._client.request_fresh_npc_health()):
            return False
        self._notify(self._on_window_change)
        return True

    def request_radar_contact(self, target_index):
        """A disconnected observer must request a fresh contact after reconnecting."""
        if self._client is None or self._radar_scope is None:
            return False
        return self._client.request_radar_contact(target_index)

    def _poll_missing_radar_pilots(self):
        if self._radar_scope is None or self._missing_radar_pilots is None:
            return
        now = time.monotonic()
        if now < self._next_radar_query:
            return
        self._next_radar_query = now + _RADAR_QUERY_INTERVAL
        scope = self._radar_scope()
        if scope is None:
            return
        candidates = self._missing_radar_pilots(scope[0])
        if candidates:
            target = next((index for index in candidates if index > self._last_radar_target), candidates[0])
            self._last_radar_target = target
            self.request_radar_contact(target)

    @staticmethod
    def _notify(callback, *args):
        try:
            callback(*args)
        except Exception:
            # Local callback errors must never cause a transport retry.
            raise ValueError('local movement observer failed') from None

    def _bound_clock(self, window, running):
        self._initial_bind_until = None
        self._retry_without_roster = False
        clock = (window, running)
        if self._on_window_change is not None and self._clock is not None and clock != self._clock:
            self._notify(self._on_window_change)
        self._clock = clock
        if self._on_clock is not None:
            self._notify(self._on_clock, window, running)

    def _fail(self, reason='motion_local_or_protocol_failure'):
        self.failure = reason
        self._credential = None
        self._view = None
        self._latest_seen.clear()
        if self._on_world_reset is not None:
            try:
                self._notify(self._on_world_reset)
            except ValueError:
                pass

    def _finish_link(self):
        client, self._client = self._client, None
        if client is not None:
            try:
                client.close()
            except OSError:
                pass  # The link is already discarded; control stays with the caller.
            except ValueError:
                self._fail()
            finally:
                self._merge_link_stats(self._finished_stats, client)
        if self._on_clock is not None:
            try:
                self._notify(self._on_clock, None, False)
            except ValueError:
                self._fail()

    @staticmethod
    def _merge_link_stats(totals, client):
        link = client.stats()
        for key in _COUNTERS:
            totals[key] += link[key]
        for key in ('last_acknowledged_sample', 'last_nonzero_velocity_acknowledged', 'last_bound_snapshot_credit'):
            if key in link:
                totals[key] = link[key]

    def poll(self):
        if self._closed or self.failure is not None:
            return
        if self._initial_bind_until is not None and time.monotonic() >= self._initial_bind_until:
            self._finish_link()
            self._fail('motion_initial_bind_timeout')
            return
        try:
            if self._client is None:
                # Consume pre-bind observations without retaining them. The new
                # client's bind reply carries the service's accepted sequence.
                self._source.poll(self._validate_peer)
                if time.monotonic() < self._retry_at:
                    return
                observer = {}
                if self._coalesced_return_trial:
                    observer['coalesced_return_trial'] = True
                if self._snapshot_credit_trial:
                    observer['snapshot_credit_trial'] = True
                if self._on_flight_trail is not None:
                    observer['on_flight_trail'] = lambda *args: self._notify(self._on_flight_trail, *args)
                if self._on_snapshot is not None:
                    observer.update(
                        on_snapshot=lambda sample: self._notify(self._on_snapshot, sample),
                        on_end=lambda index, generation: self._notify(self._on_end, index, generation),
                        _latest_seen=self._latest_seen,
                    )
                    if self._on_transport_lost is not None:
                        observer['on_transport_lost'] = lambda index, generation: self._notify(
                            self._on_transport_lost, index, generation)
                    if self._on_transport_lost is not None or self._on_window_change is not None:
                        observer['on_clock'] = self._bound_clock
                    if self._trial_index is not None:
                        observer['trial_index'] = self._trial_index
                        observer['resume_route'] = self._resume_route()
                    elif self._cockpit_playback_limit is not None:
                        observer['cockpit_playback_limit'] = self._cockpit_playback_limit
                        if self._on_route_reset is not None:
                            observer['on_route_reset'] = lambda index, generation: self._notify(
                                self._on_route_reset, index, generation)
                        if self._on_pilot_roster is not None and not self._retry_without_roster:
                            observer['on_pilot_roster'] = lambda indices: self._notify(self._on_pilot_roster, indices)
                            if self._on_company_knowledge is not None:
                                observer['on_company_knowledge'] = lambda rows: self._notify(
                                    self._on_company_knowledge, rows)
                            if self._radar_scope is not None:
                                observer['radar_contact_scope'] = self._radar_scope
                                if self._radar_visit_start:
                                    observer['radar_visit_start'] = True
                                observer['on_radar_contact'] = lambda contact: self._notify(self._on_radar_contact, contact)
                        routes = self._resume_routes()
                        if routes:
                            observer['resume_routes'] = routes
                if self._npc_measurement_source is not None:
                    observer['npc_measurement_source'] = self._npc_measurement_source
                if self._on_clock is not None:
                    observer['on_clock'] = self._bound_clock
                if self._transport_trace is not None:
                    observer['transport_trace'] = self._transport_trace
                self._client = CompanyMotionClient(self._port, self._credential,
                                                   self._source, self._validate_peer, **observer)
                # The receiver binds this trial once. A later link carries ordinary pilot motion.
                self._npc_measurement_source = None
                self._apply_view()
            self._client.poll()
            self._poll_missing_radar_pilots()
            if self._retry_delay > _INITIAL_DELAY and self._client.stats()['samples_acknowledged']:
                self._retry_delay = _INITIAL_DELAY
        except OSError:
            # Older providers close a bind that requests an unknown capability.
            # Retry one capability at a time using this pilot's existing grant.
            if self._client is not None and self._client.disconnected_before_bind:
                if self._on_company_knowledge is not None:
                    self._on_company_knowledge = None
                elif self._coalesced_return_trial:
                    self._coalesced_return_trial = False
                elif self._radar_visit_start:
                    self._radar_visit_start = False
                elif self._on_route_reset is not None:
                    self._on_route_reset = None
                elif self._snapshot_credit_trial:
                    self._snapshot_credit_trial = False
                elif self._on_pilot_roster is not None and self._radar_scope is not None:
                    self._radar_scope = None
                elif self._on_pilot_roster is not None:
                    self._retry_without_roster = True
            self._finish_link()
            self._retry_at = time.monotonic() + self._retry_delay
            self._retry_delay = min(_MAX_DELAY, self._retry_delay * 2)
        except Exception:
            self._finish_link()
            self._fail()

    @classmethod
    def observing(cls, port, credential, source, validate_peer, *, on_clock=None, on_radar_contact=None,
                  snapshot_credit_trial=False, route_reset_trial=False, transport_trace=None,
                  coalesced_return_trial=False, npc_shooter=None):
        validate_coalesced_return_trial(coalesced_return_trial, source)
        if (npc_shooter is not None) != (getattr(source, 'sync_npc_shooter', False) is True):
            raise ValueError('NPC shooter requires a matching combat sender')
        if npc_shooter is not None:
            confirmed = npc_shooter.npc_receipt_reader(credential, source.observed_npc[0])
        observer = source.observe(validate_peer)
        trial = {}
        trial_index = getattr(source, 'playback_index', None)
        cockpit_radar = getattr(source, 'cockpit_radar_playback', False)
        if type(route_reset_trial) is not bool or (route_reset_trial and (
                not cockpit_radar or trial_index is not None or getattr(source, 'registered_npc_alignment_trial', False))):
            raise ValueError('route reset trial requires automatic cockpit playback')
        if getattr(source, 'sync_npc_shield', False) is True:
            trial = dict(on_window_change=observer.reset_window, on_world_reset=observer.reset_world)
            if npc_shooter is not None:
                trial.update(on_transport_lost=observer.end, cockpit_playback_limit=1,
                             resume_routes=observer.resume_routes, on_pilot_roster=observer.set_pilot_roster)
        elif getattr(source, 'registered_npc_alignment_trial', False) is True:
            # A disconnected cockpit must retire this one-shot placement, including a reconnect on the same seat.
            trial = dict(on_transport_lost=observer.end, on_world_reset=observer.reset_world,
                         trial_index=source.observed_npc[0], resume_route=observer.resume_route)
        elif trial_index is not None:
            trial = dict(on_transport_lost=observer.transport_lost, on_world_reset=observer.reset_world,
                         trial_index=trial_index, resume_route=observer.resume_route)
        elif cockpit_radar:
            trial = dict(on_transport_lost=observer.transport_lost, on_world_reset=observer.reset_world,
                         on_window_change=observer.reset_window,
                         on_route_reset=observer.reset_route if route_reset_trial else None,
                         cockpit_playback_limit=getattr(source, 'cockpit_max_pilots', MAX_COCKPIT_PLAYBACK_PILOTS),
                         resume_routes=observer.resume_routes, on_pilot_roster=observer.set_pilot_roster)
            if getattr(observer, 'company_knowledge_enabled', False) is True:
                trial['on_company_knowledge'] = observer.set_company_knowledge
        if getattr(source, 'render_flight_trail', False) is True:
            def deliver_flight_snapshot(sample, rows, assessment):
                if (rows and assessment.coverage == 'consecutive' and assessment.first_excess is None
                        and assessment.indeterminate_steps == 0):
                    observer.snapshot_with_trail(sample, rows)
                else:
                    observer.snapshot(sample)

            trial['on_flight_trail'] = deliver_flight_snapshot
        missing_radar_pilots = None
        if getattr(source, 'private_radar_placement', False) is True:
            if on_radar_contact is not None and not callable(on_radar_contact):
                raise ValueError('invalid radar contact observer')
            forward = getattr(source, 'forward_radar_contact', None)
            if 'on_pilot_roster' not in trial or not callable(forward):
                raise ValueError('radar placement requires automatic cockpit playback and a local receiver')
            missing_radar_pilots = observer.missing_radar_pilots
            report_contact = on_radar_contact

            def on_radar_contact(contact):
                if contact['index'] in missing_radar_pilots(contact['sector_macro']):
                    forward(contact, validate_peer)
                if report_contact is not None:
                    report_contact(contact)

        if transport_trace is not None:
            trial['transport_trace'] = transport_trace
        client = cls(port, credential, source, validate_peer, on_snapshot=observer.snapshot, on_end=observer.end,
                     on_clock=on_clock, on_radar_contact=on_radar_contact,
                     _missing_radar_pilots=missing_radar_pilots, snapshot_credit_trial=snapshot_credit_trial,
                     coalesced_return_trial=coalesced_return_trial, **trial)
        observer.bind_views(client.set_views)
        if npc_shooter is not None:
            observer.bind_npc_shooter(confirmed, client.request_fresh_npc_health)
        return client

    def stats(self):
        result = deepcopy(self._finished_stats)
        if self._client is not None:
            self._merge_link_stats(result, self._client)
        return result

    def close(self):
        self._closed = True
        self._credential = None
        self._view = None
        self._latest_seen.clear()
        try:
            self._finish_link()
        finally:
            if self._on_world_reset is not None:
                self._notify(self._on_world_reset)
