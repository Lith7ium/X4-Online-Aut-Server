"""Admission-bound health snapshots between the combat worker and owned X4 UDP."""
import re
import socket
import sys
import threading
from copy import deepcopy
from math import isclose
from typing import NamedTuple

from .company_combat_frames import MAX_BATCH, PVP_BURST_AMOUNT
from .company_motion_frames import MAX_COUNTER
from .company_npc_measurement import native_capture_now

_FIELDS = ('shield', 'maxshield', 'hull', 'maxhull')
_TOKEN = re.compile(r'[0-9a-f]{32}')
_LIFETIME = 2.0
_SAMPLE_AGE = 1.0
_INTERVAL = 1.0
_NATIVE_REFRESH_INTERVAL = 5.0
_MAX_WINDOW = 2**31 - 1


def _safe_health(state):
    return (type(state) is dict and state.keys() == {*_FIELDS, 'revision'}
            and type(state['revision']) is int and 0 <= state['revision'] <= MAX_COUNTER
            and all(type(state[key]) in (int, float) and 0 <= state[key] <= MAX_COUNTER for key in _FIELDS)
            and state['shield'] <= state['maxshield'] and 0 < state['hull'] <= state['maxhull'])


def matches_health_points(expected, actual):
    """X4 applies percentages but returns absolute points. Zero must stay exact."""
    tolerance = 0 if expected == 0 else max(.0001, expected * 2e-7)
    return isclose(actual, expected, rel_tol=0, abs_tol=tolerance)


def _matches_readback(server, cockpit):
    if (server['maxshield'], server['maxhull']) != (cockpit['maxshield'], cockpit['maxhull']):
        return False
    return all(matches_health_points(server[key], cockpit[key]) for key in ('shield', 'hull'))


def _confirmed_decrease(previous, current):
    before, after = previous['server'], current['server']
    if any(before[key] != after[key] for key in ('maxshield', 'maxhull')):
        return False
    for key in ('shield', 'hull'):
        lower_before = min(before[key], previous['cockpit'][key])
        upper_after = max(after[key], current['cockpit'][key])
        if lower_before - upper_after > max(.0001, before[key] * 2e-7):
            return True
    return False


class _Read(NamedTuple):
    window: int
    sequence: int
    deadline: float
    sample: int
    full: bool


class _Write(NamedTuple):
    window: int
    sequence: int
    deadline: float
    sample: int
    revision: int
    values: tuple
    baseline: int | None
    source: str
    received_monotonic_s: float

    @property
    def preview_base_deadline(self):
        # A push's write deadline already accounts for transport time. Extend
        # only the allowed age of its visual base, never the write itself.
        return self.deadline - _LIFETIME + _NATIVE_REFRESH_INTERVAL


class _ShieldPreview(NamedTuple):
    window: int
    sample: int
    order: int
    deadline: float
    shield: float
    maxshield: float
    base_revision: int | None = None
    hit_count: int | None = None


class CompanyCockpitHealthBridge:
    """The motion owner stages fresh requests and delivers responses to its X4 peer."""

    def __init__(self, binding, *, clock=native_capture_now, trace=False, shield_preview_trial=False,
                 wake_on_shield_preview=False):
        self.generation, self.epoch, self.index = binding
        if (not all(type(token) is str and _TOKEN.fullmatch(token) for token in binding[:2])
                or type(self.index) is not int or not 1 <= self.index <= 200000):
            raise ValueError('invalid cockpit health grant')
        if type(wake_on_shield_preview) is not bool or (wake_on_shield_preview and shield_preview_trial is not True):
            raise ValueError('shield preview wake requires the opt-in preview')
        self._clock = clock
        self.shield_preview_trial = shield_preview_trial is True
        self.shield_burst_preview_trial = self.shield_preview_trial
        self._shield_preview = self._waiting_burst = self._preview_clear = None
        self._preview_sent = False
        self._last_preview_order = self._last_preview_subscription = 0
        self._trace_remaining = 128 if trace is True else 0
        self._lock = threading.Lock()
        self._window = self._sample = self._pending = self._ready = self._sent = None
        self._confirmed_revision = self._last_dispatched = self._dispatched_revision = None
        self._baseline = self._latest_update = None
        self._last_native_sequence = 0
        self._needs_fresh_read = True
        self._last_confirmed = None
        self._last_decrease = None
        self._revision = self._sequence = 0
        self._next_request = self._active_since = 0.0
        self._next_native_refresh = 0.0
        self._confirmed_base_deadline = 0.0
        self._clear = self._closed = False
        self._counts = dict(requested=0, delivered=0, confirmed=0, rejected=0, unknown=0, expired=0)
        if self.shield_preview_trial:
            self._counts.update(shield_previews_staged=0, shield_previews_sent=0)

        self._preview_wake = None
        self._preview_wake_pending = False
        if wake_on_shield_preview:
            pair = ()
            try:
                pair = socket.socketpair()
                for endpoint in pair:
                    endpoint.setblocking(False)
            except OSError:
                # The regular control poll still delivers previews if a local wake cannot be installed.
                for endpoint in pair:
                    endpoint.close()
            else:
                self._preview_wake = pair

    @property
    def preview_wake_reader(self):
        with self._lock:
            return self._preview_wake[0] if self._preview_wake is not None else None

    def drain_preview_wake(self):
        # Drain before pumping the owner, so a newly staged row either reaches this pump
        # or leaves a byte for the next one. Serialize the single outstanding byte with staging.
        with self._lock:
            if self._preview_wake_pending:
                try:
                    self._preview_wake[0].recv(1)
                except OSError:
                    pass
                self._preview_wake_pending = False

    def _trace(self, phase, window, sequence, now, deadline=None):
        # Only bounded protocol counters, never raw packets or binding fields.
        if self._trace_remaining == 0:
            return
        self._trace_remaining -= 1
        left = f' left={deadline - now:.6f}' if deadline is not None else ''
        try:
            print(f'AUTH_HEALTH_TRACE_PY phase={phase} window={window} sequence={sequence}'
                  f' mono={now:.6f}{left}', file=sys.stderr, flush=True)
        except (OSError, ValueError):
            self._trace_remaining = 0

    def _invalidate(self, reason):
        if self._sent is not None and self._trace_remaining:
            sent = self._sent
            self._trace(reason, sent.window, sent.sequence, self._clock(), sent.deadline)
        self._sample = self._pending = self._ready = self._sent = None
        self._confirmed_revision = self._dispatched_revision = None
        self._confirmed_base_deadline = 0.0
        self._baseline = self._latest_update = None
        # HEALTH_CLEAR invalidates every display belonging to the previous scope.
        self._shield_preview = self._waiting_burst = self._preview_clear = None
        self._preview_sent = False
        self._needs_fresh_read = True
        self._revision += 1
        self._clear = True
        self._next_request = self._active_since = self._clock()

    def on_clock(self, window, running):
        current = window if running and type(window) is int and 1 <= window <= _MAX_WINDOW else None
        with self._lock:
            if not self._closed and current != self._window:
                self._window = current
                self._invalidate('window_changed')

    def on_gap(self):
        with self._lock:
            if self._sample is not None:
                self._invalidate('gap')

    def on_sample(self, sample):
        with self._lock:
            now = self._clock()
            self._expire(now)
            if self._window is not None and self._active_since <= sample['capture_time'] <= now:
                self._sample = sample['sequence'], sample['capture_time']

    def _lose_combat_baseline(self):
        self._withdraw_preview()
        self._waiting_burst = None
        self._pending = self._ready = None
        self._baseline = self._latest_update = None
        self._needs_fresh_read = True
        if self._sent is not None:
            # Keep awaiting the native receipt, but it can no longer establish a stream baseline.
            self._sent = self._sent._replace(baseline=None)

    def on_combat_disconnect(self):
        with self._lock:
            self._lose_combat_baseline()

    def _expire(self, now):
        if self._shield_preview is not None and now >= self._shield_preview.deadline:
            self._withdraw_preview()
        if self._waiting_burst is not None and now >= self._waiting_burst.deadline:
            self._waiting_burst = None
        if self._sample is not None and now - self._sample[1] > _SAMPLE_AGE:
            self._invalidate('sample_expired')
            return
        if self._pending is not None and now >= self._pending.deadline:
            if self._pending.full:
                # Only a full request could have replaced the confirmed subscription.
                self._baseline = None
            self._pending = None
            self._needs_fresh_read = True
            self._counts['expired'] += 1
        for slot in ('_ready', '_sent'):
            write = getattr(self, slot)
            if write is not None and now >= write.deadline:
                if slot == '_sent':
                    self._trace('sent_expired', write.window, write.sequence, now, write.deadline)
                setattr(self, slot, None)
                self._needs_fresh_read = True
                self._counts['expired'] += 1
        if self._needs_fresh_read:
            self._drop_burst_preview()

    def take_request(self):
        """Called by the combat worker. Take at most one live request per second."""
        with self._lock:
            now = self._clock()
            self._expire(now)
            if (self._sample is None or self._pending is not None or now < self._next_request
                    or self._sequence >= MAX_COUNTER):
                return None
            # A full reply establishes the subscription when X4 confirms it.
            # Until then a duplicate query can occupy the shooter's combat connection.
            if any(write is not None and write.baseline is not None for write in (self._ready, self._sent)):
                return None
            self._sequence += 1
            self._next_request = now + _INTERVAL
            # NPC fire and shield recharge can change health at the same damage order.
            # Push confirmations must not defer an independent full read.
            full = self._needs_fresh_read or now >= self._next_native_refresh
            if self.shield_preview_trial:
                # Renew one ordinary poll early. A slow read may still leave
                # a gap. Never use the old base beyond its absolute expiry.
                full = full or now + _INTERVAL >= self._next_native_refresh
            self._pending = _Read(self._window, self._sequence, now + _LIFETIME, self._sample[0], full)
            self._counts['requested'] += 1
            return self._window, self._sequence, None if full else self._confirmed_revision

    def _latest_revision(self):
        return max((revision for revision in (
            self._dispatched_revision,
            self._ready.revision if self._ready else None,
            self._latest_update[0] if self._latest_update else None,
        ) if revision is not None), default=-1)

    def _renew_after_confirmed_hit(self, pending, state, update_sequence):
        """Follow the server's new subscription without replaying an older health read."""
        confirmed = self._last_confirmed
        if (not pending.full or self._baseline is None or self._needs_fresh_read
                or self._ready is not None or self._sent is not None
                or confirmed is None or confirmed['source'] != 'damage_update'
                or confirmed['window'] != pending.window or confirmed['sequence'] != update_sequence
                or confirmed['revision'] != state['revision']
                or any(confirmed['server'][key] != state[key] for key in _FIELDS)):
            return
        # X4 already confirmed this exact state. Only the subscription number
        # changed. Keep the original deadlines for previews and the next read.
        self._baseline = pending.sequence

    def accept_reply(self, window, sequence, state, *, interrupted=False):
        """An empty server reply confirms no update. An interrupted read confirms nothing."""
        with self._lock:
            now = self._clock()
            self._expire(now)
            pending = self._pending
            if pending is None or pending[:2] != (window, sequence):
                return False
            self._pending = None
            if interrupted:
                self._lose_combat_baseline()
                return False
            if state is None and not pending.full:
                return False
            if (state is None and self.shield_burst_preview_trial and self._baseline is not None
                    and not self._needs_fresh_read and self._ready is None and self._sent is None):
                # An explicit empty renewal keeps the same stream subscription.
                # Retire the old estimate base. Only a newer damage update can
                # supply another one before the next (still due) full read.
                self._drop_burst_preview()
                self._confirmed_base_deadline = 0.0
                return False
            if not _safe_health(state) or state['revision'] < self._latest_revision():
                self._needs_fresh_read = True
                return False
            revision = state['revision']
            if self._latest_update is not None:
                update_revision, update_sequence = self._latest_update
                if revision == update_revision and sequence < update_sequence:
                    self._renew_after_confirmed_hit(pending, state, update_sequence)
                    return False
            if pending.full:
                self._needs_fresh_read = True
            # Even an equal-order read can include regeneration and replace the base.
            self._drop_burst_preview()
            self._ready = _Write(window, sequence, pending.deadline, pending.sample, revision,
                                 tuple(state[key] for key in _FIELDS), sequence if pending.full else None,
                                 'health_read', now)
            return True

    def accept_update(self, window, baseline_sequence, state, remaining_lifetime):
        """Stage a newer confirmed hit from the current combat stream."""
        with self._lock:
            now = self._clock()
            self._expire(now)
            if (type(window) is not int or type(baseline_sequence) is not int
                    or self._sample is None or window != self._window or baseline_sequence != self._baseline
                    or type(remaining_lifetime) not in (int, float) or not 0 < remaining_lifetime <= _LIFETIME
                    or not _safe_health(state) or state['revision'] <= self._latest_revision()
                    or self._sequence >= MAX_COUNTER):
                return False
            self._sequence += 1
            self._drop_burst_preview()
            self._latest_update = state['revision'], self._sequence
            self._ready = _Write(window, self._sequence, now + remaining_lifetime, self._sample[0],
                                 state['revision'], tuple(state[key] for key in _FIELDS), None,
                                 'damage_update', now)
            return True

    def _withdraw_preview(self):
        preview = self._shield_preview
        if preview is not None and self._preview_sent:
            self._preview_clear = (f'SHIELD_PREVIEW_CLEAR|{self._revision}|{self.generation}|{self.epoch}|'
                                   f'{self.index}|{preview.window}|{preview.order}')
        self._shield_preview = None
        self._preview_sent = False

    def _drop_burst_preview(self):
        self._waiting_burst = None
        if self._shield_preview is not None and self._shield_preview.base_revision is not None:
            self._withdraw_preview()

    def _stage_preview(self, preview, baseline_sequence, *, wait_for_push=False):
        self._last_preview_order, self._last_preview_subscription = preview.order, baseline_sequence
        if wait_for_push:
            # Keep any direct preview until its native receipt. Never extend the burst deadline.
            self._waiting_burst = preview
        else:
            self._shield_preview = preview
        self._counts['shield_previews_staged'] += 1
        if self._preview_wake is not None and not self._preview_wake_pending:
            try:
                self._preview_wake_pending = self._preview_wake[1].send(b'P') == 1
            except OSError:
                pass

    def accept_shield_preview(self, window, baseline_sequence, revision, amount, remaining_lifetime):
        """Stage a display-only estimate for one direct Bolt hit on a protected shield."""
        with self._lock:
            now = self._clock()
            self._expire(now)
            if (not self.shield_preview_trial or self._closed or self._sample is None
                    or type(window) is not int or window != self._window
                    or type(baseline_sequence) is not int or baseline_sequence != self._baseline
                    or baseline_sequence == self._last_preview_subscription
                    or type(revision) is not int or not self._last_preview_order < revision <= MAX_COUNTER
                    or revision <= self._latest_revision() or self._ready is not None or self._sent is not None
                    or type(amount) is not int or amount != PVP_BURST_AMOUNT
                    or type(remaining_lifetime) not in (int, float) or not 0 < remaining_lifetime <= _LIFETIME
                    or now >= self._next_native_refresh or self._last_confirmed is None):
                return False
            health = self._last_confirmed['server']
            if health['shield'] <= amount:
                return False
            preview = _ShieldPreview(window, self._sample[0], revision, now + remaining_lifetime,
                                     health['shield'] - amount, health['maxshield'])
            self._stage_preview(preview, baseline_sequence)
            return True

    def accept_shield_burst_preview(self, window, baseline_sequence, revision, base_revision, hit_count,
                                    remaining_lifetime):
        """Preview only the follow-ups after the target's exact confirmed damage revision."""
        with self._lock:
            now = self._clock()
            self._expire(now)
            if (not self.shield_burst_preview_trial or self._closed or self._sample is None
                    or type(window) is not int or window != self._window
                    or type(baseline_sequence) is not int or baseline_sequence != self._baseline
                    or type(hit_count) is not int or not 1 <= hit_count <= MAX_BATCH
                    or type(base_revision) is not int or base_revision <= 0
                    or type(revision) is not int or not base_revision + hit_count <= revision <= MAX_COUNTER
                    or base_revision < self._last_preview_order or base_revision != self._latest_revision()
                    or type(remaining_lifetime) not in (int, float) or not 0 < remaining_lifetime <= _LIFETIME
                    or self._needs_fresh_read):
                return False
            # Orders for other targets can intervene. Only the stated group size is a debit.
            push = self._ready or self._sent
            if push is not None:
                if push.source != 'damage_update' or push.revision != base_revision:
                    return False
                base_deadline = push.preview_base_deadline
                shield, maximum = push.values[:2]
            else:
                if self._confirmed_revision != base_revision:
                    return False
                base_deadline = self._confirmed_base_deadline
                health = self._last_confirmed['server']
                shield, maximum = health['shield'], health['maxshield']
            amount = PVP_BURST_AMOUNT * hit_count
            if shield <= amount or now >= base_deadline:
                return False
            preview = _ShieldPreview(window, self._sample[0], revision, min(now + remaining_lifetime, base_deadline),
                                     shield - amount, maximum, base_revision, hit_count)
            self._stage_preview(preview, baseline_sequence, wait_for_push=push is not None)
            return True

    def _deliver_preview(self, send):
        with self._lock:
            clear = self._preview_clear
            self._preview_clear = None
            preview = self._shield_preview
            show = (preview is not None and not self._preview_sent and not self._clear
                    and preview.order > self._latest_revision())
            if show:
                # Claim before unlocking so a concurrent disconnect can schedule a matching clear.
                self._preview_sent = True
                body = (f'SHIELD_PREVIEW|{self._revision}|{self.generation}|{self.epoch}|{self.index}|'
                        f'{preview.window}|{preview.sample}|{preview.order}|{preview.deadline:.17g}|'
                        f'{preview.shield:.17g}|{preview.maxshield:.17g}')
                if preview.base_revision is not None:
                    body += f'|{preview.base_revision}|{preview.hit_count}'
        if clear is not None:
            send(clear)
        if show and send(body):
            with self._lock:
                self._counts['shield_previews_sent'] += 1
                self._trace('shield_preview_sent', preview.window, preview.order, self._clock(), preview.deadline)

    def deliver(self, send):
        """Called on the motion owner thread, after draining the native UDP input."""
        with self._lock:
            self._expire(self._clock())
            clear = self._revision if self._clear else None
            ready = self._ready
        if clear is not None:
            if not send(f'HEALTH_CLEAR|{clear}'):
                return
            with self._lock:
                if self._revision == clear:
                    self._clear = False
        if self.shield_preview_trial:
            self._deliver_preview(send)
        if ready is None:
            return
        with self._lock:
            self._expire(self._clock())
            if self._ready is not ready or self._sent is not None or self._clear:
                return
            window, sequence, deadline, sample, revision, values, *_ = ready
            # A push may have overtaken this poll while it awaited its network reply.
            if sequence <= self._last_native_sequence:
                if self._sequence >= MAX_COUNTER:
                    return
                self._sequence += 1
                sequence = self._sequence
            self._last_native_sequence = sequence
            self._dispatched_revision = revision
            fields = '|'.join(format(value, '.17g') for value in (deadline, *values))
            body = (f'HEALTH|{self._revision}|{self.generation}|{self.epoch}|{self.index}|'
                    f'{window}|{sequence}|{sample}|{fields}|{revision}')
            # Keep the send one-shot. A fresh read is needed after a lost native receipt.
            self._ready, self._sent = None, ready._replace(sequence=sequence)
        sent = send(body)
        with self._lock:
            if sent:
                self._last_dispatched = str(window), str(sequence)
                self._counts['delivered'] += 1
            if self._trace_remaining:
                self._trace('write_sent' if sent else 'write_send_failed',
                            window, sequence, self._clock(), deadline)

    def awaiting_native_receipt(self):
        """Report a successfully sent, still-live write without expiring state."""
        with self._lock:
            sent = self._sent
            if (self._closed or sent is None or self._window != sent.window or self._sample is None
                    or self._last_dispatched != (str(sent.window), str(sent.sequence))):
                return False
            now = self._clock()
            return now < sent.deadline and now - self._sample[1] <= _SAMPLE_AGE

    def native_result(self, fields):
        """Consume a receipt from the unchanged, verified owned X4 UDP peer."""
        if len(fields) not in (7, 11):
            return
        _, generation, epoch, index, window, sequence, status = fields[:7]
        with self._lock:
            traced = (self._trace_remaining and window.isascii() and window.isdecimal() and len(window) <= 10
                      and sequence.isascii() and sequence.isdecimal() and len(sequence) <= 16)
            if traced:
                self._trace('udp_received', window, sequence, self._clock())
            if ((generation, epoch, index) != (self.generation, self.epoch, str(self.index))
                    or status not in ('confirmed', 'rejected', 'unknown')
                    or (status == 'confirmed') != (len(fields) == 11)):
                if traced and self._trace_remaining:
                    self._trace('receipt_invalid', window, sequence, self._clock())
                return
            if status == 'unknown' and not self._closed and (window, sequence) == self._last_dispatched:
                self._counts['unknown'] += 1
                self._window = None
                self._closed = True
                self._invalidate('unknown')
                return
            now = self._clock()
            self._expire(now)
            if self._sent is not None and (window, sequence) == tuple(map(str, self._sent[:2])):
                if status == 'confirmed':
                    revision, expected_values = self._sent.revision, self._sent.values
                    server = dict(zip(_FIELDS, expected_values))
                    try:
                        cockpit = dict(zip(_FIELDS, map(float, fields[7:])))
                    except ValueError:
                        self._trace('readback_invalid', self._sent.window, self._sent.sequence, now)
                        return
                    if not _safe_health(dict(cockpit, revision=revision)) or not _matches_readback(server, cockpit):
                        self._trace('readback_mismatch', self._sent.window, self._sent.sequence, now)
                        return
                    readback = dict(window=int(window), sequence=int(sequence), revision=revision,
                                    server=server, cockpit=cockpit, source=self._sent.source,
                                    received_monotonic_s=self._sent.received_monotonic_s,
                                    confirmed_monotonic_s=now)
                    # A full shield at departure can follow a real decrease and recharge.
                    # Only compare consecutive confirmed reads within the same uninterrupted seat.
                    if self._confirmed_revision is not None and _confirmed_decrease(self._last_confirmed, readback):
                        self._last_decrease = dict(before=self._last_confirmed, after=readback)
                    self._last_confirmed = readback
                    self._confirmed_revision = revision
                    self._confirmed_base_deadline = self._sent.preview_base_deadline
                    preview = self._shield_preview
                    if preview is not None and (revision >= preview.order or self._sent.baseline is not None):
                        self._withdraw_preview()
                    if self._sent.baseline is not None:
                        self._drop_burst_preview()
                        self._baseline = self._sent.baseline
                        self._needs_fresh_read = False
                        if self.shield_preview_trial:
                            self._next_native_refresh = self._sent.preview_base_deadline
                        else:
                            self._next_native_refresh = self._clock() + _NATIVE_REFRESH_INTERVAL
                    elif (self._waiting_burst is not None and self._sent.source == 'damage_update'
                          and self._waiting_burst.base_revision == revision):
                        self._shield_preview, self._waiting_burst = self._waiting_burst, None
                else:
                    self._drop_burst_preview()
                    self._needs_fresh_read = True
                self._trace(status, self._sent.window, self._sent.sequence, now, self._sent.deadline)
                self._sent = None
                self._counts[status] += 1
            elif traced:
                self._trace('no_live_write', window, sequence, now)

    def stats(self):
        with self._lock:
            result = dict(self._counts)
            if self._last_confirmed is not None:
                result['last_confirmed_readback'] = deepcopy(self._last_confirmed)
            if self._last_decrease is not None:
                result['last_confirmed_decrease'] = deepcopy(self._last_decrease)
            return result

    def close(self):
        with self._lock:
            self._closed = True
            self._window = None
            self._invalidate('closed')
            if self._preview_wake is not None:
                for endpoint in self._preview_wake:
                    endpoint.close()
                self._preview_wake = None
                self._preview_wake_pending = False
