"""Reliable Company combat ingress, pumped by the authoritative world owner."""
from collections import OrderedDict, deque
from dataclasses import dataclass, field, replace
from typing import Callable
import logging
import socket
import threading
import time

from .company_combat_frames import (BINDING_FIELDS, HEALTH_SUBSCRIPTION_SECONDS, MAX_BATCH, MAX_COUNTER,
                                    PVP_BURST_AMOUNT, PVP_BURST_MAX_EXTRAS,
                                    decode_health_request, decode_npc_aim, decode_npc_tail_limit_request,
                                    decode_request, encode_frame, number, read_frame, validate_live_health)
from .company_combat_frames import derive_combat_ticket as derive_combat_ticket
from .company_motion_frames import MAX_PEERS

RECEIPT_HISTORY = 128
IO_TIMEOUT = 15
IDLE_TIMEOUT = 60
HEALTH_READ_TIMEOUT = 2
SHIELD_PREVIEW_BASELINE_SECONDS = 5.0
MAX_HEALTH_READS = 4
_LOG = logging.getLogger(__name__)


class CombatImpactRejected(Exception):
    """The adapter refused the impact before issuing any native damage call."""


@dataclass(frozen=True)
class NpcShieldTrial:
    """One registered NPC and a native shield-only write for each pilot's salvo."""

    target_index: int
    current_encounter: Callable
    apply_direct_hit: Callable
    apply_tail: Callable
    independent_shooters: bool = False

    def __post_init__(self):
        if (type(self.independent_shooters) is not bool
                or type(self.target_index) is not int or not 1 <= self.target_index <= 200000
                or not all(map(callable, (self.current_encounter, self.apply_direct_hit, self.apply_tail)))):
            raise ValueError('invalid registered NPC shield trial')


@dataclass(frozen=True)
class _DamageSubscription:
    window: int
    sequence: int
    received_at: float
    preview_shield: float | None = None
    preview_sampled_at: float | None = None
    preview_revision: int = 0
    burst_preview: bool = False


@dataclass(frozen=True)
class _DamageUpdate:
    subscription: _DamageSubscription
    shooter: tuple
    pair: object
    observed_since: float
    revision: int
    health: dict


@dataclass
class _Peer:
    connection: socket.socket
    deadline: float
    ticket: str | None = None
    binding: tuple | None = None
    npc_tail_target: int | None = None
    incoming: bytearray = field(default_factory=bytearray)
    deferred_frame: dict | None = None
    outgoing: bytes = b''
    push_bytes_remaining: int = 0
    request_pending: bool = False
    last_health_window: int | None = None
    last_health_reply_revision: int = 0
    last_possible_damage_order: int = 0
    subscription: _DamageSubscription | None = None
    latest_update: _DamageUpdate | None = None
    burst_base: _DamageUpdate | None = None
    previewed_subscription: _DamageSubscription | None = None
    retired_subscription_reason: str | None = None

    def clear_subscription(self):
        self.subscription = None
        self.latest_update = None
        self.previewed_subscription = None
        self.burst_base = None


@dataclass
class _History:
    binding: tuple
    last_id: int = 0
    npc_aim_enabled: bool = False
    last_aim_sequence: int = 0
    receipts: OrderedDict = field(default_factory=OrderedDict)

    def add(self, receipt):
        self.last_id = receipt['id']
        self.receipts[self.last_id] = receipt
        if len(self.receipts) > RECEIPT_HISTORY:
            self.receipts.popitem(last=False)

    def match_retries(self, impacts):
        if impacts[0]['id'] > self.last_id + 1:
            raise ValueError('gap in combat impact ids')
        receipts = []
        for impact in impacts:
            if impact['id'] > self.last_id:
                break
            receipt = self.receipts.get(impact['id'])
            if (receipt is None or receipt.get('pvp_anchor') != impact.get('pvp_anchor')
                    or any(receipt.get(key) != value for key, value in impact.items())):
                raise ValueError('expired or changed combat impact retry')
            receipts.append(receipt)
        return receipts


@dataclass
class _Batch:
    peer: _Peer
    impacts: list
    receipts: list | None = None
    # A group proven to have made zero writes may be checked one hit at a time.
    single_fallback: deque = field(default_factory=deque)
    received_at: float | None = None
    refused_shield_tail: tuple = ()
    preview_first_write_at: float | None = None
    preview_revision: int | None = None
    reserved_preview: "_PendingImpacts | None" = None


@dataclass
class _PendingImpacts:
    batch: _Batch
    receipts: tuple
    operation: object | None = None
    direct_pairs: dict = field(default_factory=dict)
    started_at: float = 0.0
    subscribers: list = field(default_factory=list)
    combined_shield_salvo: bool = False
    pre_write_recipients: dict | None = None
    direct_fallback: bool = False
    npc_shield_command: bool = False


@dataclass
class _PendingOpposite:
    rows: tuple[_PendingImpacts, _PendingImpacts]
    operation: object | None = None


@dataclass
class _BurstAnchor:
    binding: tuple
    pair: object
    impact_id: int
    next_id: int
    expires_at: float | None = None


@dataclass
class _HealthRead:
    peer: _Peer
    window: int
    sequence: int
    after_revision: int | None
    received_at: float
    deadline: float
    subscribe_damage: bool = False
    shield_preview: bool = False
    burst_preview: bool = False
    operation: object | None = None
    started_at: float | None = None
    sampled_revision: int = 0


class CompanyCombatService:
    """Run all methods on the owner thread, behind the experimental TLS gateway.

    lookup_current(ticket) returns (generation, registry_epoch, shooter_index),
    or None for permanently revoked or unknown tickets. The adapter begins
    one command and returns confirmed native (shield, hull) or an operation
    with a nonblocking poll() that returns None until confirmation. It raises
    CombatImpactRejected if it can prove that no damage was applied. A pending
    operation owns its native receipt timeout.

    The trial pair callback identifies two active piloting admissions in a
    running world window. A separate one-pilot trial pins a checkpoint NPC
    and uses an independently verified shield-only command for its inferred hits.

    An optional group adapter accepts the remaining impacts of one pilot frame
    in arrival order and returns one native health pair per impact. A group
    refusal guarantees zero native writes. An uncertain group is never replayed.

    Optional cockpit reads sample the current pilot ship in X4. The backend
    can opt into concurrent reads of distinct seats. Its cancel() must release
    the operation before any native damage write can begin.

    A native outcome that cannot be confirmed closes the write path for this
    service. Orders increase across all shooters for one service lifetime.
    Restarting the service requires fresh admission tickets.
    """

    def __init__(self, lookup_current, apply_impact, *, apply_impacts=None, begin_health_read=None,
                 health_window=None, max_health_reads=1, pvp_burst_pair=None, capture_damage_timing=False,
                 apply_shield_salvo=None, paired_shield_session=None, npc_shield_trial=None,
                 apply_opposite_directs=None, shield_preview_trial=False, apply_opposite_bursts=None):
        if not callable(lookup_current) or (apply_impact is not None and not callable(apply_impact)):
            raise ValueError('invalid combat admission lookup or impact adapter')
        if apply_impacts is not None and not (callable(apply_impact) and callable(apply_impacts)):
            raise ValueError('group combat adapter also requires single-impact support')
        if ((begin_health_read is None) != (health_window is None)
                or (begin_health_read is not None and not all(map(callable, (begin_health_read, health_window))))):
            raise ValueError('cockpit health requires an in-game reader and a current window')
        if type(max_health_reads) is not int or not 1 <= max_health_reads <= MAX_HEALTH_READS:
            raise ValueError('invalid cockpit health read capacity')
        if pvp_burst_pair is not None and not callable(pvp_burst_pair):
            raise ValueError('invalid Company PvP burst admission lookup')
        if type(shield_preview_trial) is not bool or (shield_preview_trial and (
                npc_shield_trial is not None or not all(map(callable, (
                    apply_impact, begin_health_read, paired_shield_session, pvp_burst_pair))))):
            raise ValueError('shield preview requires the live two-pilot trial and native health')
        self._shield_preview_trial = shield_preview_trial
        if apply_shield_salvo is not None or (paired_shield_session is not None and apply_opposite_directs is None
                                             and not shield_preview_trial):
            if not all(map(callable, (apply_shield_salvo, paired_shield_session, pvp_burst_pair, apply_impacts))):
                raise ValueError('combined shield salvos require the ordered PvP adapters and a two-pilot roster')
        if npc_shield_trial is not None and (not isinstance(npc_shield_trial, NpcShieldTrial)
                or not callable(apply_impacts) or pvp_burst_pair is not None):
            raise ValueError('the isolated NPC shield trial requires ordered hits and one NPC encounter')
        if apply_opposite_directs is not None and (npc_shield_trial is not None or not all(map(callable, (
                apply_opposite_directs, apply_impact, paired_shield_session, pvp_burst_pair)))):
            raise ValueError('opposite directs require single impacts and a live two-pilot roster')
        self._apply_opposite_directs = apply_opposite_directs
        if apply_opposite_bursts is not None and not all(map(callable, (
                apply_opposite_bursts, apply_opposite_directs, apply_impacts))):
            raise ValueError('opposite bursts require ordered groups and reciprocal two-pilot admission')
        self._apply_opposite_bursts = apply_opposite_bursts
        self._pending_opposite = None
        self._npc_shield_trial = npc_shield_trial
        self._apply_shield_salvo = apply_shield_salvo
        self._paired_shield_session = paired_shield_session
        self._pvp_burst_pair = pvp_burst_pair
        self._recent_damage_timings = deque(maxlen=32) if capture_damage_timing else None
        self._burst_anchors = {}
        self._lookup_current = lookup_current
        self._apply_impact = apply_impact
        self._apply_impacts = apply_impacts
        self._begin_health_read = begin_health_read
        self._health_window = health_window
        self._max_health_reads = max_health_reads
        self._health_reads = deque()
        self._health_stats = dict(
            unchanged=0, confirmed=0, unavailable=0, preempted=0, deadline_exceeded=0, not_started=0,
            native_started=0, last_queue_wait_ms=None, max_queue_wait_ms=None,
            last_confirmed_native_ms=None, max_confirmed_native_ms=None)
        self._damage_push_stats = dict(
            native_operation_attempts=0, pre_write_recipient_bindings=0,
            independent_readback_pushes_staged=0, pushes_with_native_capture_time=0,
            fresh_readbacks_after_slow_operation=0, pushes_expired_before_first_byte=0,
            pushes_first_byte_sent=0, pushes_fully_written_to_local_relay=0)
        self._owner = threading.current_thread()
        self._peers = {}
        self._history = {}
        self._batches = deque()
        self._order = 0
        self._settled_order = 0
        self._poisoned = False
        self._pending_impacts = None
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self._listener.bind(('127.0.0.1', 0))
            self._listener.listen(MAX_PEERS)
            self._listener.setblocking(False)
        except BaseException:
            self._listener.close()
            raise
        self.port = self._listener.getsockname()[1]

    @property
    def pending(self):
        return bool(self._batches)

    @property
    def poisoned(self):
        return self._poisoned

    @property
    def native_pending(self):
        return self._pending_impacts is not None or self._pending_opposite is not None

    def _check_owner(self):
        if threading.current_thread() is not self._owner:
            raise RuntimeError('Company combat service must run on the world owner thread')

    def _accept(self, now):
        for _ in range(MAX_PEERS):
            try:
                connection, _ = self._listener.accept()
            except BlockingIOError:
                return
            if len(self._peers) >= MAX_PEERS:
                connection.close()
                continue
            try:
                connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                connection.setblocking(False)
            except OSError:
                connection.close()
                continue
            self._peers[connection] = _Peer(connection, now + IO_TIMEOUT)

    def _drop(self, peer):
        self._peers.pop(peer.connection, None)
        peer.connection.close()

    def _admitted(self, peer):
        return peer.ticket is not None and self._lookup_current(peer.ticket) == peer.binding

    def bound_input_readers(self):
        """Return only established streams that can supply work on the next poll."""
        self._check_owner()
        if self.native_pending or self.pending or self._poisoned:
            return ()
        renewing = {query.peer.connection for query in self._health_reads
                    if query.peer.subscription is not None}
        return tuple(peer.connection for peer in self._peers.values()
                     if not peer.outgoing and peer.deferred_frame is None
                     and (not peer.request_pending or peer.connection in renewing)
                     and self._admitted(peer))

    def _receive(self, peer, *, renewal=None):
        frame = peer.deferred_frame
        if frame is None:
            frame = read_frame(peer.connection, peer.incoming)
        if frame is None:
            return
        kind = frame.get('kind')
        if renewal is not None and kind != 'combat_impacts':
            # Keep the next ordinary request in order, without reading past it.
            peer.deferred_frame = frame
            return
        peer.deferred_frame = None
        if kind == 'combat_npc_aim':
            ticket, binding, target, aim_sequence = decode_npc_aim(frame)
        elif kind == 'combat_npc_tail_limit':
            ticket, binding, target = decode_npc_tail_limit_request(frame)
        elif kind == 'combat_health_read':
            ticket, binding, window, sequence, after_revision, subscribe, preview, burst_preview = decode_health_request(frame)
            received_at = time.monotonic()
            request = _HealthRead(peer, window, sequence, after_revision, received_at,
                                  received_at + HEALTH_READ_TIMEOUT, subscribe, preview, burst_preview)
            queue = self._health_reads
        else:
            ticket, binding, impacts = decode_request(frame, npc_tail_target=peer.npc_tail_target)
            request = _Batch(peer, impacts)
            if self._recent_damage_timings is not None:
                request.received_at = time.monotonic()
            queue = self._batches
        if (self._lookup_current(ticket) != binding
                or (peer.ticket is not None and (peer.ticket, peer.binding) != (ticket, binding))):
            raise ValueError('inactive or mismatched combat admission')
        if renewal is not None:
            # Only a fresh batch can interrupt the read. Retries and gaps wait
            # for the ordinary FIFO history check, including any earlier writes.
            history = self._history.get(ticket)
            if impacts[0]['id'] != (1 if history is None else history.last_id + 1):
                peer.deferred_frame = frame
                return
            self._complete_health_read(renewal, outcome='preempted')
        peer.ticket, peer.binding = ticket, binding
        if kind == 'combat_npc_aim':
            history = self._get_history(ticket, binding)
            if not history.npc_aim_enabled or not self._independent_npc(target):
                raise ValueError('unnegotiated Company NPC aim target')
            # Advisory only. It never advances an impact ID, opens a burst
            # or changes the shield, even when received just before a hit.
            if aim_sequence > history.last_aim_sequence:
                history.last_aim_sequence = aim_sequence
                stats = self._damage_push_stats
                stats['npc_aim_reports'] = min(MAX_COUNTER, stats.get('npc_aim_reports', 0) + 1)
                stats.update(last_aim_shooter=binding[2], last_aim_target=target)
            peer.deadline = time.monotonic() + IO_TIMEOUT
            return
        if kind == 'combat_npc_tail_limit':
            trial = self._npc_shield_trial
            peer.npc_tail_target = target if trial is not None and target == trial.target_index else None
            capabilities = {}
            if self._independent_npc(target):
                # Aim is advisory for this admission. Large impact batches
                # still need an explicit limit on each new connection.
                self._get_history(ticket, binding).npc_aim_enabled = True
                capabilities['accepts_npc_aim'] = True
            self._queue_reply(peer, kind, target_index=target,
                              max_hits=PVP_BURST_MAX_EXTRAS if peer.npc_tail_target is not None else MAX_BATCH,
                              **capabilities)
            return
        if (isinstance(request, _HealthRead) and peer.subscription is not None
                and (request.window != peer.subscription.window
                     or (request.after_revision is None and not request.subscribe_damage))):
            peer.clear_subscription()
            if self._recent_damage_timings is not None:
                peer.retired_subscription_reason = 'noncurrent_subscription'
        peer.request_pending = True
        queue.append(request)
        if isinstance(request, _HealthRead):
            return request

    def _queue_reply(self, peer, kind, **fields):
        peer.request_pending = False
        if not self._admitted(peer):
            self._drop(peer)
            return
        # A partial unsolicited update may already occupy the stream. Its
        # remaining bytes must precede replies, in request order.
        peer.outgoing += encode_frame(dict(zip(BINDING_FIELDS, peer.binding), kind=kind, **fields))
        peer.deadline = time.monotonic() + IO_TIMEOUT

    def _health_read_current(self, query):
        peer = query.peer
        try:
            return (self._begin_health_read is not None and time.monotonic() < query.deadline
                    and self._peers.get(peer.connection) is peer and self._admitted(peer)
                    and self._health_window(peer.binding) == query.window)
        except (OSError, ValueError):
            return False

    def _health_peer_connected(self, peer):
        # A pending request is normally skipped by the frame reader. Detect
        # a disconnected worker without consuming any queued follow-up bytes.
        try:
            if peer.connection.recv(1, socket.MSG_PEEK):
                return True
        except BlockingIOError:
            return True
        except OSError:
            pass
        self._drop(peer)
        return False

    def health_read_stats(self):
        """Summarize queue waits and validated native reads in milliseconds.

        Queue waits end at native start or disposal without a start. Cached
        replies do not sample the queue, and failed reads do not sample native time.
        """
        self._check_owner()
        return dict(self._health_stats)

    def damage_push_stats(self):
        """Count adapter calls (one per group), recipient bindings, and push frames."""
        self._check_owner()
        stats = dict(self._damage_push_stats)
        if self._recent_damage_timings is not None:
            stats['recent_confirmed_operations'] = [
                dict(row, pre_write_recipients=row['pre_write_recipients'].copy())
                for row in self._recent_damage_timings
            ]
        return stats

    def _record_health_duration(self, name, elapsed):
        milliseconds = round(elapsed * 1000, 3)
        maximum = f'max_{name}_ms'
        self._health_stats[f'last_{name}_ms'] = milliseconds
        previous = self._health_stats[maximum]
        self._health_stats[maximum] = milliseconds if previous is None else max(previous, milliseconds)

    def _record_health_outcome(self, query, outcome):
        now = time.monotonic()
        if outcome == 'confirmed':
            self._health_stats['confirmed'] += 1
            self._record_health_duration('confirmed_native', now - query.started_at)
        elif outcome == 'unchanged':
            self._health_stats['unchanged'] += 1
        else:
            self._health_stats['unavailable'] += 1
            if query.started_at is None:
                self._health_stats['not_started'] += 1
                self._record_health_duration('queue_wait', now - query.received_at)
            self._health_stats['preempted'] += outcome == 'preempted'
            self._health_stats['deadline_exceeded'] += outcome == 'unavailable' and now >= query.deadline

    def _renew_burst_base(self, peer, subscription, health):
        """Carry the same verified hit across a matching read on this stream."""
        base = peer.burst_base
        previous = peer.subscription
        if (base is None or previous is None or base.subscription is not previous
                or not previous.burst_preview or not subscription.burst_preview
                or subscription.window != previous.window or subscription.sequence <= previous.sequence
                or base.health != health or base.revision != peer.last_possible_damage_order
                or subscription.preview_revision < base.revision):
            return None
        now = time.monotonic()
        if (not 0 <= now - base.observed_since < SHIELD_PREVIEW_BASELINE_SECONDS
                or not self._subscription_current(peer, now)):
            return None
        # Keep the original damage order, shooter, pair and expiry. The next
        # burst still has to match this hit's anchor and first unused ID.
        return replace(base, subscription=subscription)

    def _complete_health_read(self, query, health=None, *, outcome='unavailable'):
        if query.operation is not None:
            query.operation.cancel()
        self._health_reads.remove(query)
        self._record_health_outcome(query, 'confirmed' if health is not None else outcome)
        if health is not None:
            query.peer.last_health_window = query.window
            query.peer.last_health_reply_revision = query.sampled_revision
            if query.subscribe_damage and self._pvp_burst_pair is not None:
                preview = self._shield_preview_trial and query.shield_preview
                subscription = _DamageSubscription(query.window, query.sequence, query.received_at,
                    health['shield'] if preview else None, query.started_at if preview else None,
                    query.sampled_revision, burst_preview=preview and query.burst_preview)
                query.peer.burst_base = self._renew_burst_base(query.peer, subscription, health)
                query.peer.subscription = subscription
                query.peer.previewed_subscription = None
                query.peer.retired_subscription_reason = None
        if self._peers.get(query.peer.connection) is query.peer:
            self._queue_reply(query.peer, 'combat_health', window=query.window, sequence=query.sequence,
                              health=health, revision=query.sampled_revision if health is not None else None)

    def _poll_health_read(self, query):
        health = None
        try:
            if query.operation is None:
                started_at = time.monotonic()
                query.operation = self._begin_health_read(query.peer.binding)
                query.started_at = started_at
                self._health_stats['native_started'] += 1
                self._record_health_duration('queue_wait', started_at - query.received_at)
                query.sampled_revision = self._settled_order
            result = query.operation.poll()
            if result is None:
                return True
            if (self._health_read_current(query) and self._health_peer_connected(query.peer)
                    and query.peer.last_possible_damage_order <= query.sampled_revision):
                health = validate_live_health(result)
        except (OSError, ValueError):
            pass  # A missed read cannot change the game or invalidate impact receipts.
        self._complete_health_read(query, health)
        return False

    def _yield_queued_subscribed_health(self):
        # A deque entry or a reserved order alone does not own the native adapter.
        if not any(pending is not None and pending.operation is not None
                   for pending in (self._pending_impacts, self._pending_opposite)):
            return
        try:
            if self._paired_shield_session() is not True:
                return
        except (OSError, ValueError):
            return
        now = time.monotonic()
        for query in tuple(self._health_reads):
            peer = query.peer
            baseline = peer.subscription
            if (query.operation is None and query.after_revision is not None
                    and baseline is not None and baseline.window == query.window == peer.last_health_window
                    and 0 <= now - baseline.received_at < HEALTH_SUBSCRIPTION_SECONDS
                    and query.after_revision == peer.last_health_reply_revision
                    and max(baseline.preview_revision, peer.last_possible_damage_order)
                    <= query.after_revision <= self._settled_order
                    and (peer.latest_update is None or peer.latest_update.revision <= query.after_revision)):
                # Empty means no new confirmed data. Do not refresh or retire the
                # subscription, claim unchanged, or discard a queued health push.
                self._complete_health_read(query, outcome='native_damage_pending')

    def _advance_health_reads(self):
        for query in tuple(self._health_reads):
            if not self._health_read_current(query) or not self._health_peer_connected(query.peer):
                self._complete_health_read(query)
        if self.native_pending:
            if self._shield_preview_trial and self._health_reads:
                self._yield_queued_subscribed_health()
            return

        active_seats = {query.peer.binding[1:] for query in self._health_reads if query.operation is not None}
        for query in tuple(self._health_reads):
            peer = query.peer
            seat = peer.binding[1:]
            if not self._health_read_current(query):
                if query.operation is not None:
                    active_seats.remove(seat)
                self._complete_health_read(query)
            elif query.operation is not None:
                if not self._poll_health_read(query):
                    active_seats.remove(seat)
            else:
                required_revision = max(peer.last_health_reply_revision, peer.last_possible_damage_order)
                if (peer.last_health_window == query.window and query.after_revision is not None
                        and required_revision <= query.after_revision <= self._settled_order):
                    self._complete_health_read(query, outcome='unchanged')
                elif seat not in active_seats and len(active_seats) < self._max_health_reads:
                    if self._poll_health_read(query):
                        active_seats.add(seat)

    def _preempt_health_reads(self):
        for query in tuple(self._health_reads):
            if query.operation is not None:
                self._complete_health_read(query, outcome='preempted')

    def _get_history(self, ticket, binding):
        history = self._history.get(ticket)
        if history is None:
            if len(self._history) >= MAX_PEERS:
                for previous in tuple(self._history):
                    if self._lookup_current(previous) is None:
                        del self._history[previous]
                if len(self._history) >= MAX_PEERS:
                    raise ValueError('combat admission history is full')
            history = self._history[ticket] = _History(binding)
        if history.binding != binding:
            raise ValueError('combat admission binding changed')
        return history

    def _reserve_impacts(self, history, impacts):
        if len(impacts) > MAX_COUNTER - self._order:
            raise ValueError('combat order exhausted')
        receipts = []
        for impact in impacts:
            self._order += 1
            receipt = dict(impact, order=self._order, status='unknown', shield=None, hull=None)
            history.add(receipt)
            receipts.append(receipt)
        return tuple(receipts)

    def _invalidate_older_health(self, binding, receipt):
        target = binding[1], receipt['target_index']
        for peer in self._peers.values():
            if peer.binding is not None and peer.binding[1:] == target:
                peer.last_possible_damage_order = receipt['order']
                peer.latest_update = peer.burst_base = None

    def _subscription_current(self, peer, now):
        subscription = peer.subscription
        if subscription is None:
            return False
        within_lifetime = now - subscription.received_at < HEALTH_SUBSCRIPTION_SECONDS
        try:
            if within_lifetime and self._admitted(peer) and self._health_window(peer.binding) == subscription.window:
                return True
        except (OSError, ValueError):
            pass  # The independent cockpit read will re-establish the subscription.
        peer.clear_subscription()
        if self._recent_damage_timings is not None:
            peer.retired_subscription_reason = 'noncurrent_subscription' if within_lifetime else 'expired_subscription'
        return False

    def _damage_pair(self, shooter, target):
        try:
            return self._burst_pair(shooter, target)
        except (OSError, ValueError):
            # Optional display delivery must not change a native impact outcome.
            return None

    def _record_damage_subscribers(self, pending):
        """Bind the final readback to pilots present before the native write."""
        shooter = pending.batch.peer.binding
        targets = {receipt['target_index'] for receipt in pending.receipts}
        pending.started_at = time.monotonic()
        counts = None
        if self._recent_damage_timings is not None:
            counts = dict(targets_without_peer=0, no_subscription=0, expired_subscription=0,
                          noncurrent_subscription=0, ineligible_pair=0, active_binding=0)
            targets_without_peer = targets.copy()
        for peer in self._peers.values():
            current = self._subscription_current(peer, pending.started_at)
            if peer.binding is None or peer.binding[1] != shooter[1] or peer.binding[2] not in targets:
                continue
            target = peer.binding[2]
            if counts is not None:
                targets_without_peer.discard(target)
            if not current:
                if counts is not None:
                    counts[peer.retired_subscription_reason or 'no_subscription'] += 1
                continue
            pair = self._damage_pair(shooter, target)
            if pair is not None:
                pending.subscribers.append((peer, peer.subscription, pair))
            elif counts is not None:
                counts['ineligible_pair'] += 1
        if counts is not None:
            counts['targets_without_peer'] = len(targets_without_peer)
            counts['active_binding'] = len(pending.subscribers)
            pending.pre_write_recipients = counts

    def _stage_damage_updates(self, pending):
        if not pending.subscribers:
            return
        # Older adapters only supply the per-hit receipt. A cockpit update
        # also needs each target's independently verified final native read.
        observed = getattr(pending.operation, 'confirmed_health_by_target', None)
        if not isinstance(observed, dict):
            return
        capture_times = getattr(pending.operation, 'confirmed_health_capture_times', None)
        shooter = pending.batch.peer.binding
        now = time.monotonic()
        for peer, subscription, pair in pending.subscribers:
            target = peer.binding[2]
            if (self._peers.get(peer.connection) is not peer or peer.subscription is not subscription
                    or not self._subscription_current(peer, now) or self._damage_pair(shooter, target) != pair
                    or target not in observed):
                continue
            try:
                health = validate_live_health(observed[target])
            except ValueError:
                continue
            observed_since = pending.started_at
            captured_at = capture_times.get(target) if isinstance(capture_times, dict) else None
            if type(captured_at) in (float, int) and pending.started_at <= captured_at <= now:
                # The native adapter sampled the same host clock before reading this target.
                observed_since = captured_at
                self._damage_push_stats['pushes_with_native_capture_time'] += 1
                if now - captured_at < HEALTH_READ_TIMEOUT <= now - pending.started_at:
                    self._damage_push_stats['fresh_readbacks_after_slow_operation'] += 1
            peer.latest_update = _DamageUpdate(subscription, shooter, pair, observed_since,
                                              peer.last_possible_damage_order, health.copy())
            self._damage_push_stats['independent_readback_pushes_staged'] += 1

    def _record_confirmed_damage_timing(self, pending, companion=None):
        """Record confirmed operation boundaries on the provider's monotonic clock."""
        if self._recent_damage_timings is None:
            return
        operation = pending.operation
        settled_at = time.monotonic()
        preflight_done = getattr(operation, 'started_at', None)
        if not number(preflight_done) or not pending.started_at <= preflight_done <= settled_at:
            preflight_done = None
        earliest_read = pending.started_at if preflight_done is None else preflight_done
        captured = getattr(operation, 'confirmed_health_capture_times', None)
        final = pending if companion is None else companion
        read_times = []
        if isinstance(captured, dict):
            target_indices = {receipt['target_index'] for row in (pending, final) for receipt in row.receipts}
            read_times = [at for index, at in captured.items() if index in target_indices
                          and number(at) and earliest_read <= at <= settled_at]
        serial = getattr(operation, 'native_serial', None)
        row = dict(first_order=pending.receipts[0]['order'], last_order=final.receipts[-1]['order'],
            native_serial=serial if type(serial) is int else None, frame_received_s=pending.batch.received_at,
            operation_started_s=pending.started_at, native_preflight_done_s=preflight_done,
            last_native_read_s=max(read_times, default=None), confirmed_s=settled_at,
            pre_write_recipients=pending.pre_write_recipients)
        send_window = getattr(operation, 'native_send_window', None)
        # The receiver can run before sendto returns. Do not assume the
        # native read followed the end of the sender's scheduling interval.
        if (preflight_done is not None and type(send_window) is tuple and len(send_window) == 2
                and all(map(number, send_window)) and preflight_done <= send_window[0] <= send_window[1] <= settled_at):
            row['native_send_started_s'], row['native_send_returned_s'] = send_window
        if companion is not None:
            row['opposite_frames_received_s'] = (pending.batch.received_at, companion.batch.received_at)
            row['pre_write_recipients'] = {key: count + companion.pre_write_recipients[key]
                                          for key, count in pending.pre_write_recipients.items()}
        # A refused paired operation may settle serially. The original socket
        # write still belongs to that hit, even if it predates the serial retry.
        operations = (pending,) if companion is None else (pending, companion)
        preview_writes = tuple((item.batch.preview_revision, item.batch.preview_first_write_at)
                               for item in operations if item.batch.preview_revision == item.receipts[-1]['order'])
        if preview_writes:
            row['preview_first_writes_s'] = preview_writes
        self._recent_damage_timings.append(row)

    def _finish_impacts(self, batch, receipts):
        # A native preflight refusal can leave higher orders reserved for the
        # serial path. Health reads must only advertise work already settled.
        batch.receipts.extend(receipts)
        if batch.refused_shield_tail:
            # Only the direct hit was issued after native preflight refused
            # this salvo. Its individually numbered extras never touched X4.
            batch.receipts.extend(batch.refused_shield_tail)
            batch.refused_shield_tail = ()
        self._settled_order = batch.receipts[-1]['order']
        self._pending_impacts = None

    def _burst_pair(self, binding, target):
        if self._npc_shield_trial is not None and target == self._npc_shield_trial.target_index:
            return self._npc_shield_trial.current_encounter(binding, target)
        if self._pvp_burst_pair is not None:
            return self._pvp_burst_pair(binding, target)
        return None

    def _independent_npc(self, target):
        trial = self._npc_shield_trial
        return trial is not None and trial.independent_shooters and target == trial.target_index

    def _anchor_key(self, binding, target):
        # A local hit ID has meaning only within one admission. For shared
        # NPC fire both shooters can have an outstanding hit numbered 1.
        return (binding if self._independent_npc(target) else binding[1], target)

    def _competing_report(self, binding, target):
        if self._independent_npc(target):
            return False
        for batch in self._batches:
            peer = batch.peer
            if peer.binding == binding or peer.binding[1] != binding[1] or not self._admitted(peer):
                continue
            history = self._history.get(peer.ticket)
            last_id = history.last_id if history is not None else 0
            if any(hit['id'] > last_id and hit['target_index'] == target for hit in batch.impacts):
                return True
        return False

    def _current_anchor(self, binding, target):
        key = self._anchor_key(binding, target)
        anchor = self._burst_anchors.get(key)
        if anchor is not None and (anchor.binding != binding or self._competing_report(binding, target)
                                   or (anchor.expires_at is not None and time.monotonic() >= anchor.expires_at)
                                   or self._burst_pair(binding, target) != anchor.pair):
            del self._burst_anchors[key]
            return None
        return anchor

    def _prepare_burst(self, pending):
        binding = pending.batch.peer.binding
        first = pending.receipts[0]
        if 'pvp_anchor' in first:
            anchor = self._current_anchor(binding, first['target_index'])
            if anchor is None:
                raise CombatImpactRejected()
            if first['pvp_anchor'] != anchor.impact_id or first['id'] != anchor.next_id:
                del self._burst_anchors[self._anchor_key(binding, first['target_index'])]
                raise CombatImpactRejected()
            return
        if self._pvp_burst_pair is not None or self._npc_shield_trial is not None:
            direct_hits = (first,) if pending.combined_shield_salvo else pending.receipts
            for receipt in direct_hits:
                target = receipt['target_index']
                self._burst_anchors.pop(self._anchor_key(binding, target), None)
                if receipt['amount'] == PVP_BURST_AMOUNT and not pending.direct_fallback:
                    pair = self._burst_pair(binding, target)
                    if pair is not None:
                        pending.direct_pairs[receipt['order']] = pair

    def _confirm_burst(self, pending):
        binding = pending.batch.peer.binding
        for receipt in pending.receipts:
            target = receipt['target_index']
            key = self._anchor_key(binding, target)
            if 'pvp_anchor' in receipt:
                anchor = self._current_anchor(binding, target)
                if anchor is not None:
                    anchor.next_id = receipt['id'] + 1
                    if receipt['id'] - anchor.impact_id == PVP_BURST_MAX_EXTRAS:
                        del self._burst_anchors[key]
            else:
                self._burst_anchors.pop(key, None)
                pair = pending.direct_pairs.get(receipt['order'])
                if (pair is not None and self._burst_pair(binding, target) == pair
                        and not self._competing_report(binding, target)
                        and len(self._burst_anchors) < MAX_PEERS):
                    deadline = time.monotonic() + IO_TIMEOUT if self._npc_shield_trial is not None else None
                    self._burst_anchors[key] = _BurstAnchor(binding, pair, receipt['id'], receipt['id'] + 1, deadline)

    def _expire_bursts(self):
        for (_, target), anchor in tuple(self._burst_anchors.items()):
            self._current_anchor(anchor.binding, target)
        if self._pending_opposite is not None:
            groups = self._pending_opposite.rows
            if self._paired_shield_session() is not True:
                for group in groups:
                    group.direct_pairs.clear()
                return
        elif self._pending_impacts is not None:
            groups = (self._pending_impacts,)
        else:
            return
        for pending in groups:
            binding = pending.batch.peer.binding
            for receipt in pending.receipts:
                target, order = receipt['target_index'], receipt['order']
                pair = pending.direct_pairs.get(order)
                if pair is not None and (self._competing_report(binding, target)
                                         or self._burst_pair(binding, target) != pair):
                    del pending.direct_pairs[order]

    def _begin_damage_write(self, pending):
        first = pending.receipts[0]
        binding = pending.batch.peer.binding
        trial = self._npc_shield_trial
        if (trial is not None and first['target_index'] == trial.target_index
                and ('pvp_anchor' in first or first['order'] in pending.direct_pairs)):
            pending.npc_shield_command = True
            apply = trial.apply_tail if 'pvp_anchor' in first else trial.apply_direct_hit
        elif len(pending.receipts) == 1:
            return self._apply_impact(binding, first['target_index'], first['amount'])
        elif pending.combined_shield_salvo:
            apply = self._apply_shield_salvo
        else:
            apply = self._apply_impacts
        return apply(binding, tuple((item['target_index'], item['amount']) for item in pending.receipts))

    def _advance_impacts(self, pending):
        batch, receipts = pending.batch, pending.receipts
        binding = batch.peer.binding
        grouped = len(receipts) > 1
        try:
            if pending.operation is None:
                self._prepare_burst(pending)
                if pending.combined_shield_salvo and not pending.direct_pairs:
                    raise CombatImpactRejected('pilot encounter expired before shield salvo dispatch')
                self._record_damage_subscribers(pending)
                self._damage_push_stats['native_operation_attempts'] += 1
                self._damage_push_stats['pre_write_recipient_bindings'] += len(pending.subscribers)
                result = self._begin_damage_write(pending)
                if callable(getattr(result, 'poll', None)):
                    pending.operation = result
                    self._pending_impacts = pending
                    return
            else:
                result = pending.operation.poll()
                if result is None:
                    return
            values = result if grouped or pending.npc_shield_command else (result,)
            # Check the entire reply before publishing even the first health revision.
            if (type(values) is not tuple or len(values) != len(receipts)
                    or any(type(health) is not tuple or len(health) != 2 or not all(map(number, health))
                           for health in values)):
                raise ValueError('invalid native combat health confirmation')
        except CombatImpactRejected:
            for receipt in receipts:
                receipt['status'] = 'rejected'
            if pending.combined_shield_salvo:
                # The adapter proved zero writes. Only the directly reported
                # hit qualifies for the ordinary damage path, including hull.
                batch.single_fallback.append(receipts[0])
                batch.refused_shield_tail = receipts[1:]
                self._pending_impacts = None
                return
            if self._npc_shield_trial is not None and receipts[0]['target_index'] == self._npc_shield_trial.target_index:
                # A proven zero-write refusal releases only the direct hit to
                # ordinary X4 damage. Inferred hits never use that adapter.
                self._burst_anchors.pop(self._anchor_key(binding, receipts[0]['target_index']), None)
                if pending.npc_shield_command and 'pvp_anchor' not in receipts[0]:
                    batch.single_fallback.append(receipts[0])
                    self._pending_impacts = None
                    return
            elif grouped:
                # No hit was dispatched. Retain the reserved orders so an invalid
                # target does not also discard its valid neighbours.
                batch.single_fallback.extend(receipts)
                self._pending_impacts = None
                return
            if 'pvp_anchor' in receipts[0]:
                self._burst_anchors.pop(self._anchor_key(binding, receipts[0]['target_index']), None)
        except BaseException as exc:
            self._poisoned = True
            self._burst_anchors.clear()
            self._finish_impacts(batch, receipts)
            for receipt in receipts:
                # A native prefix may have changed the target. Only a fresh
                # stock read can tell its pilot what health to display.
                self._invalidate_older_health(binding, receipt)
            if not isinstance(exc, Exception):
                raise
            _LOG.exception('Native combat outcome unknown for orders %d through %d',
                           receipts[0]['order'], receipts[-1]['order'])
            return
        else:
            self._record_confirmed_damage_timing(pending)
            for receipt, health in zip(receipts, values, strict=True):
                receipt.update(status='confirmed', shield=health[0], hull=health[1])
                self._invalidate_older_health(binding, receipt)
            self._finish_impacts(batch, receipts)
            self._confirm_burst(pending)
            self._stage_damage_updates(pending)
            return
        self._finish_impacts(batch, receipts)

    def _can_combine_shield_salvo(self, binding, remaining):
        if self._apply_shield_salvo is None or len(remaining) < 2:
            return False
        direct = remaining[0]
        target = direct['target_index']
        return ('pvp_anchor' not in direct and direct['amount'] == PVP_BURST_AMOUNT
                and all(hit.get('pvp_anchor') == direct['id'] and hit['target_index'] == target
                        for hit in remaining[1:])
                and self._paired_shield_session() is True and self._burst_pair(binding, target) is not None
                and not self._competing_report(binding, target))

    def _reserve_queued_reciprocal_preview(self, pending, now):
        """Preview the next reciprocal report without starting a second native write."""
        if (not self._shield_preview_trial or self._poisoned or len(self._batches) != 2
                or len(pending.batch.impacts) != len(pending.receipts) or pending.operation is None):
            return
        first, queued = self._batches
        if (first is not pending.batch or queued.receipts is not None
                or queued.reserved_preview is not None or len(queued.impacts) > MAX_COUNTER - self._order):
            return
        left, right = first.peer, queued.peer
        if not all(self._peers.get(peer.connection) is peer and self._admitted(peer) for peer in (left, right)):
            return
        outgoing, reply = pending.receipts[0], queued.impacts[0]
        if (left.binding[1] != right.binding[1] or left.binding[0] == right.binding[0]
                or left.binding[2] == right.binding[2] or outgoing['target_index'] != right.binding[2]
                or reply['target_index'] != left.binding[2] or reply['amount'] != PVP_BURST_AMOUNT):
            return
        burst = 'pvp_anchor' in reply
        if burst:
            if ('pvp_anchor' not in outgoing or self._apply_impacts is None
                    or not self._single_shield_tail(queued.impacts)):
                return
        elif (len(pending.receipts) != 1 or len(queued.impacts) != 1
              or outgoing['order'] not in pending.direct_pairs):
            return
        try:
            if self._paired_shield_session() is not True:
                return
            pair = self._damage_pair(right.binding, left.binding[2])
            if pair is None:
                return
            history = self._get_history(right.ticket, right.binding)
            if history.match_retries(queued.impacts):
                return
            subscribers = []
            for peer in self._peers.values():
                if peer.binding != left.binding:
                    continue
                if burst:
                    base = self._current_burst_base(peer, right.binding, queued.impacts, now)
                    if base is None or base.pair != pair:
                        continue
                elif not self._preview_baseline_current(peer, now):
                    continue
                subscribers.append((peer, peer.subscription, pair))
        except (OSError, ValueError):
            return
        if not subscribers:
            return

        receipts = self._reserve_impacts(history, queued.impacts)
        queued.receipts = []  # This is reserved work, not an already completed retry.
        queued.reserved_preview = _PendingImpacts(
            queued, receipts, started_at=now, subscribers=subscribers,
            direct_pairs={} if burst else {receipts[0]['order']: pair})

    @staticmethod
    def _single_shield_tail(impacts):
        if not 1 <= len(impacts) <= MAX_BATCH or 'pvp_anchor' not in impacts[0]:
            return False
        first = impacts[0]
        return all(hit.get('pvp_anchor') == first['pvp_anchor']
                   and hit['target_index'] == first['target_index']
                   and hit['amount'] == PVP_BURST_AMOUNT and hit['id'] == first['id'] + offset
                   for offset, hit in enumerate(impacts))

    def _dispatch_remaining(self, batch, history):
        can_dispatch = not self._poisoned and self._apply_impact is not None
        if can_dispatch:
            self._preempt_health_reads()
        combined_shield_salvo = False
        direct_fallback = bool(batch.single_fallback) and self._npc_shield_trial is not None
        if batch.single_fallback:
            receipt = batch.single_fallback.popleft()
            receipt['status'] = 'unknown'
            receipts = (receipt,)
        elif batch.reserved_preview is not None:
            receipts = batch.reserved_preview.receipts
            batch.reserved_preview = None
        else:
            remaining = batch.impacts[len(batch.receipts):]
            first = remaining[0]
            count = 1
            combined_shield_salvo = can_dispatch and self._can_combine_shield_salvo(batch.peer.binding, remaining)
            if combined_shield_salvo:
                count = len(remaining)
            elif self._apply_impacts and (self._npc_shield_trial is None or 'pvp_anchor' in first):
                # In the NPC trial each direct hit gets its own shield proof.
                for impact in remaining[1:]:
                    if impact.get('pvp_anchor') != first.get('pvp_anchor'):
                        break
                    if 'pvp_anchor' in first and impact['target_index'] != first['target_index']:
                        break
                    count += 1
            receipts = self._reserve_impacts(history, remaining[:count])
        if not can_dispatch:
            for receipt in receipts:
                receipt['status'] = 'rejected'
            self._finish_impacts(batch, receipts)
        else:
            self._advance_impacts(_PendingImpacts(batch, receipts, combined_shield_salvo=combined_shield_salvo,
                                                  direct_fallback=direct_fallback))

    def _start_opposite(self):
        # Never wait for another report. Both batches must be new and
        # complete, either two direct hits or two anchored shield groups.
        if (self._apply_opposite_directs is None or self._poisoned or len(self._batches) != 2
                or self._paired_shield_session() is not True):
            return False
        first, second = self._batches
        peers = (first.peer, second.peer)
        if (any(batch.receipts is not None or batch.reserved_preview is not None for batch in (first, second))
                or self._order > MAX_COUNTER - len(first.impacts) - len(second.impacts)):
            return False
        burst = 'pvp_anchor' in first.impacts[0]
        if burst and self._apply_opposite_bursts is None:
            return False
        if not all(self._peers.get(peer.connection) is peer and self._admitted(peer) for peer in peers):
            return False
        left, right = (peer.binding for peer in peers)
        if left[1] != right[1] or left[0] == right[0] or left[2] == right[2]:
            return False
        try:
            candidates = []
            for batch, other in ((first, right), (second, left)):
                peer = batch.peer
                impact = batch.impacts[0]
                if impact['target_index'] != other[2] or impact['amount'] != PVP_BURST_AMOUNT:
                    return False
                history = self._get_history(peer.ticket, peer.binding)
                if history.match_retries(batch.impacts):
                    return False
                if burst:
                    if not self._single_shield_tail(batch.impacts):
                        return False
                    anchor = self._current_anchor(peer.binding, other[2])
                    if (anchor is None or anchor.impact_id != impact['pvp_anchor']
                            or anchor.next_id != impact['id']):
                        return False
                    pair = anchor.pair
                else:
                    if len(batch.impacts) != 1 or 'pvp_anchor' in impact:
                        return False
                    pair = self._burst_pair(peer.binding, other[2])
                    if pair is None:
                        return False
                candidates.append((batch, history, pair))
        except (OSError, ValueError):
            return False
        self._preempt_health_reads()
        rows = []
        for batch, history, pair in candidates:
            batch.receipts = []
            row = _PendingImpacts(batch, self._reserve_impacts(history, batch.impacts))
            if not burst:
                receipt, = row.receipts
                self._burst_anchors.pop(self._anchor_key(batch.peer.binding, receipt['target_index']), None)
                row.direct_pairs[receipt['order']] = pair
            self._record_damage_subscribers(row)
            rows.append(row)
        self._pending_opposite = _PendingOpposite(tuple(rows))
        self._damage_push_stats['native_operation_attempts'] += 1
        self._damage_push_stats['pre_write_recipient_bindings'] += sum(len(row.subscribers) for row in rows)
        self._advance_opposite()
        self._flush_opposite(rows)
        return True

    def _advance_opposite(self):
        pending = self._pending_opposite
        first, second = pending.rows
        burst = 'pvp_anchor' in first.receipts[0]
        try:
            if pending.operation is None:
                commands = tuple((row.batch.peer.binding, hit['target_index'], hit['amount'], hit['order'])
                                 for row in pending.rows for hit in row.receipts)
                dispatch = self._apply_opposite_bursts if burst else self._apply_opposite_directs
                result = dispatch(commands)
                if callable(getattr(result, 'poll', None)):
                    pending.operation = first.operation = second.operation = result
                    return
            else:
                result = pending.operation.poll()
                if result is None:
                    return
            if (type(result) is not tuple or len(result) != len(first.receipts) + len(second.receipts)
                    or any(type(health) is not tuple or len(health) != 2 or not all(map(number, health))
                           or (burst and min(health) <= 0)
                           for health in result)):
                raise ValueError('invalid native opposite-impact confirmation')
        except CombatImpactRejected:
            # The native adapter proved neither combat write ran. Reuse the
            # reserved orders if normal admission still permits serial dispatch.
            for row in pending.rows:
                if burst:
                    # Preserve each group and its original orders. The normal
                    # dispatch path checks its anchor again before writing.
                    row.batch.reserved_preview = row
                else:
                    row.batch.single_fallback.extend(row.receipts)
            self._pending_opposite = None
            return
        except BaseException as exc:
            self._pending_opposite = None
            self._poisoned = True
            self._burst_anchors.clear()
            for row in pending.rows:
                self._invalidate_older_health(row.batch.peer.binding, row.receipts[-1])
                self._finish_impacts(row.batch, row.receipts)
            if not isinstance(exc, Exception):
                raise
            _LOG.exception('Native opposite combat outcome unknown for orders %d through %d',
                           first.receipts[0]['order'], second.receipts[-1]['order'])
            return
        self._pending_opposite = None
        self._record_confirmed_damage_timing(first, second)
        health_rows = iter(result)
        for row in pending.rows:
            for hit in row.receipts:
                shield, hull = next(health_rows)
                hit.update(status='confirmed', shield=shield, hull=hull)
            self._invalidate_older_health(row.batch.peer.binding, row.receipts[-1])
            self._finish_impacts(row.batch, row.receipts)
        for row in pending.rows:
            self._confirm_burst(row)
            self._stage_damage_updates(row)

    def _flush_opposite(self, rows):
        if self.native_pending:
            return
        for row in rows:
            if not self._batches or self._batches[0] is not row.batch or not row.batch.receipts:
                break
            self._advance_batch(allow_dispatch=False)

    def settle_pending(self):
        """Check only the dispatched command. Return True once no native work remains."""
        self._check_owner()
        pending = self._pending_impacts
        if self._pending_opposite is not None:
            self._advance_opposite()
        elif pending is not None:
            # A command already dispatched must settle even after the pilot is gone.
            self._advance_impacts(pending)
        return not self.native_pending

    def _advance_batch(self, *, allow_dispatch=True):
        if not self._batches:
            return
        batch = self._batches[0]
        if not allow_dispatch and (batch.receipts is None or len(batch.receipts) < len(batch.impacts)):
            return
        peer = batch.peer
        try:
            if not self._admitted(peer):
                raise ValueError('combat admission changed before applying impact')
            history = self._get_history(peer.ticket, peer.binding)
            if batch.receipts is None:
                batch.receipts = history.match_retries(batch.impacts)
            if len(batch.receipts) < len(batch.impacts):
                self._dispatch_remaining(batch, history)
            if len(batch.receipts) < len(batch.impacts):
                return
            for offset in range(0, len(batch.receipts), MAX_BATCH):
                self._queue_reply(peer, 'combat_receipts', receipts=batch.receipts[offset:offset + MAX_BATCH])
        except ValueError:
            self._drop(peer)
        self._batches.popleft()

    def _preview_baseline_current(self, peer, now):
        subscription = peer.subscription
        return (subscription is not None and peer.previewed_subscription is not subscription
                and subscription.preview_sampled_at is not None
                and 0 <= now - subscription.preview_sampled_at < SHIELD_PREVIEW_BASELINE_SECONDS
                and subscription.preview_shield > PVP_BURST_AMOUNT
                and subscription.preview_revision >= peer.last_possible_damage_order
                and self._subscription_current(peer, now))

    def _current_burst_base(self, peer, shooter, impacts, now):
        """Inspect the last independent push without consuming or changing its anchor."""
        base = peer.burst_base
        first = impacts[0]
        if (base is None or base.subscription is not peer.subscription
                or base.shooter != shooter or base.revision != peer.last_possible_damage_order
                or not 0 <= now - base.observed_since < SHIELD_PREVIEW_BASELINE_SECONDS
                or base.health['shield'] <= len(impacts) * PVP_BURST_AMOUNT
                or not self._subscription_current(peer, now)):
            return None
        target = first['target_index']
        anchor = self._burst_anchors.get(self._anchor_key(shooter, target))
        if (anchor is None or anchor.pair != base.pair or anchor.binding != shooter
                or anchor.impact_id != first['pvp_anchor'] or anchor.next_id != first['id']
                or self._competing_report(shooter, target)):
            return None
        return base

    def _burst_preview_fields(self, peer, pending, now):
        receipts = pending.receipts
        if pending.operation is None and pending.batch.reserved_preview is not pending:
            return None
        if len(receipts) != len(pending.batch.impacts) or not self._single_shield_tail(receipts):
            return None
        base = self._current_burst_base(peer, pending.batch.peer.binding, receipts, now)
        if base is None:
            return None
        # A renewal can confirm the same health at a later global order
        # because the other pilot took a hit. Use the cockpit's newer read.
        confirmed_revision = max(base.revision, base.subscription.preview_revision)
        return dict(kind='combat_shield_burst_preview', base_revision=confirmed_revision,
                    hit_count=len(receipts), revision=receipts[-1]['order'])

    def _shield_preview_frame(self, peer, now):
        if not self._shield_preview_trial:
            return None
        pending = self._pending_impacts
        opposite = self._pending_opposite
        if opposite is not None and opposite.operation is not None:
            pending = next((row for row in opposite.rows if row.receipts[0]['target_index'] == peer.binding[2]), None)
        elif pending is not None and len(self._batches) == 2:
            queued = self._batches[1].reserved_preview
            if (queued is not None and queued.receipts[0]['target_index'] == peer.binding[2]
                    and self._admitted(pending.batch.peer)):
                pending = queued
        if (pending is None or pending.batch.receipts
                or pending.batch.preview_first_write_at is not None or pending.direct_fallback
                or not self._admitted(pending.batch.peer)):
            return None
        receipt = pending.receipts[0]
        subscription = peer.subscription
        if receipt['target_index'] != peer.binding[2]:
            return None
        if 'pvp_anchor' in receipt:
            fields = self._burst_preview_fields(peer, pending, now)
            if fields is None:
                return None
            pair = peer.burst_base.pair
        else:
            if (len(pending.receipts) != 1 or len(pending.batch.impacts) != 1
                    or not self._preview_baseline_current(peer, now)):
                return None
            fields = dict(kind='combat_shield_preview', revision=receipt['order'], amount=PVP_BURST_AMOUNT)
            pair = pending.direct_pairs.get(receipt['order'])
        if pair is None or not any(bound_peer is peer and baseline is subscription and bound_pair == pair
                                   for bound_peer, baseline, bound_pair in pending.subscribers):
            return None
        try:
            if self._paired_shield_session() is not True or self._damage_pair(pending.batch.peer.binding, peer.binding[2]) != pair:
                return None
        except (OSError, ValueError):
            return None
        frame = encode_frame(dict(zip(BINDING_FIELDS, peer.binding), **fields,
            window=subscription.window, subscription_sequence=subscription.sequence,
            elapsed_ms=int((pending.started_at - subscription.received_at) * 1000)))
        return frame, pending.batch, fields['revision']

    def _damage_update_frame(self, peer, now):
        update = peer.latest_update
        if update is None or peer.subscription is not update.subscription or not self._subscription_current(peer, now):
            peer.latest_update = None
            return None
        if now - update.observed_since >= HEALTH_READ_TIMEOUT:
            self._damage_push_stats['pushes_expired_before_first_byte'] += 1
            peer.latest_update = None
            return None
        if self._damage_pair(update.shooter, peer.binding[2]) != update.pair:
            peer.latest_update = None
            return None
        baseline = update.subscription
        return encode_frame(dict(zip(BINDING_FIELDS, peer.binding), kind='combat_health_update',
                                 window=baseline.window, sequence=baseline.sequence, revision=update.revision,
                                 health=update.health, elapsed_ms=int((update.observed_since - baseline.received_at) * 1000)))

    def _write(self, peer, now):
        if not self._admitted(peer):
            raise ConnectionError('Company combat admission expired')
        if now >= peer.deadline:
            raise TimeoutError('Company combat send timed out')
        outgoing = peer.outgoing or self._damage_update_frame(peer, now)
        preview_batch = None
        if not outgoing:
            preview = self._shield_preview_frame(peer, now)
            if preview is None:
                return
            outgoing, preview_batch, preview_revision = preview
        try:
            sent = peer.connection.send(outgoing)
        except BlockingIOError:
            # Until the first byte leaves, a newer update can supersede this one.
            return
        if not sent:
            raise ConnectionError('Company combat send closed')
        if preview_batch is not None:
            # The batch survives a proven zero-write refusal and serial fallback.
            preview_batch.preview_first_write_at = time.monotonic()
            preview_batch.preview_revision = preview_revision
            peer.previewed_subscription = peer.subscription
            peer.burst_base = None
            peer.deadline = now + IO_TIMEOUT
        elif not peer.outgoing:
            self._damage_push_stats['pushes_first_byte_sent'] += 1
            peer.push_bytes_remaining = len(outgoing)
            # A partial push remains ahead of any preview on this stream.
            if peer.latest_update.subscription.burst_preview:
                peer.burst_base = peer.latest_update
            peer.latest_update = None
            peer.deadline = now + IO_TIMEOUT
        if peer.push_bytes_remaining:
            # The outgoing buffer can also contain a subsequently queued reply.
            # Only the push prefix needs to leave this local socket.
            peer.push_bytes_remaining = max(0, peer.push_bytes_remaining - sent)
            if not peer.push_bytes_remaining:
                key = 'pushes_fully_written_to_local_relay'
                self._damage_push_stats[key] = min(MAX_COUNTER, self._damage_push_stats[key] + 1)
        peer.outgoing = outgoing[sent:]
        if not peer.outgoing:
            peer.deadline = now + IDLE_TIMEOUT

    def poll(self, *, report_ready_after_confirmation=False):
        """Pump one pass and optionally report a ready batch behind a flushed confirmation."""
        self._check_owner()
        now = time.monotonic()
        self._accept(now)
        reads = {query.peer.connection: query for query in self._health_reads}
        for peer in tuple(self._peers.values()):
            self._subscription_current(peer, now)
            try:
                if peer.request_pending:
                    query = reads.get(peer.connection)
                elif now >= peer.deadline:
                    raise TimeoutError('Company combat peer timed out')
                elif peer.outgoing:
                    continue
                else:
                    query = self._receive(peer)
                    # A one-way aim may share the same socket read as a hit.
                    # Read at most one more buffered frame per peer for fairness.
                    if not peer.request_pending and not peer.outgoing and b'\n' in peer.incoming:
                        query = self._receive(peer)
                # Check once per peer, in normal ingress order, including a
                # second frame already buffered alongside this renewal.
                if (query is not None and peer.subscription is not None and peer.deferred_frame is None
                        and query.window == peer.subscription.window and now < query.deadline):
                    self._receive(peer, renewal=query)
            except (OSError, ValueError, RecursionError):
                self._drop(peer)
        self._expire_bursts()
        pending = self._pending_impacts
        opposite = self._pending_opposite
        if opposite is not None:
            self._advance_opposite()
            self._flush_opposite(opposite.rows)
        elif pending is None:
            if not self._start_opposite():
                self._advance_batch()
        else:
            self._reserve_queued_reciprocal_preview(pending, now)
            if self.settle_pending() and all(receipt['status'] == 'confirmed' for receipt in pending.receipts):
                # Flush a completed request without advancing another native command.
                self._advance_batch(allow_dispatch=False)
        self._advance_health_reads()
        now = time.monotonic()
        for peer in tuple(self._peers.values()):
            preview_possible = self._shield_preview_trial and self.native_pending and peer.subscription is not None
            push_pending = peer.latest_update is not None or preview_possible
            if peer.outgoing or push_pending:
                try:
                    push_behind_reply = bool(peer.outgoing) and push_pending
                    self._write(peer, now)
                    if push_behind_reply and not peer.outgoing:
                        # A receipt or preempted renewal can precede a shield
                        # preview or confirmation. Recheck eligibility and try
                        # one more nonblocking write only after the reply drains.
                        self._write(peer, time.monotonic())
                except OSError:
                    self._drop(peer)

        if not report_ready_after_confirmation:
            return
        if (pending is None or self.native_pending or self._poisoned
                or not self._batches or self._batches[0] is pending.batch
                or not all(receipt['status'] == 'confirmed' for receipt in pending.receipts)):
            return False
        completed = pending.batch.peer
        queued = self._batches[0].peer
        # This is a wake hint only. The next regular pass checks live admission
        # again before dispatch. An owed but unwritten reply cannot trigger it.
        return (self._peers.get(completed.connection) is completed and not completed.outgoing
                and self._peers.get(queued.connection) is queued
                and queued.request_pending and now < queued.deadline)

    def close(self):
        """Close ingress. The owner can still settle a dispatched native command."""
        self._check_owner()
        self._listener.close()
        for peer in tuple(self._peers.values()):
            self._drop(peer)
        self._batches.clear()
        self._history.clear()
        self._burst_anchors.clear()
        self._pvp_burst_pair = None
        self._npc_shield_trial = None
        for query in self._health_reads:
            self._record_health_outcome(query, 'shutdown')
            if query.operation is not None:
                query.operation.cancel()
        self._health_reads.clear()
