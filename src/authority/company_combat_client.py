"""Exchange confirmed pilot impacts through an established loopback TLS bridge."""
import errno
import os
import select
import socket
import struct
import time
from typing import NamedTuple

from .company_combat_frames import (BINDING_FIELDS, HEALTH_SUBSCRIPTION_SECONDS, MAX_BATCH, MAX_COUNTER,
                                    PVP_BURST_MAX_EXTRAS, decode_health_reply, decode_health_update,
                                    decode_npc_tail_limit_reply, decode_receipts, decode_shield_preview,
                                    decode_shield_burst_preview, derive_combat_ticket, encode_frame, read_frame,
                                    validate_health_request, validate_impacts)
from .trusted_load_messages import validate_ship_motion_credential


_CONNECT_TIMEOUT = 2
# A cold relay connection and the world owner's first service turn share this
# budget. A ready local hit can cancel the capability query at any socket wait.
_NPC_TAIL_LIMIT_TIMEOUT = 4
_HEALTH_TIMEOUT = 2
_DAMAGE_LIFETIME = 2.0
_DAMAGE_CLOCK_SLACK = .020
_IDLE_FRAME_LIMIT = 32
_CANCEL_POLL = .05
# Winsock uses two unsigned shorts for linger; Linux uses two native ints.
_ABORT_LOCAL_STREAM = struct.pack('HH' if os.name == 'nt' else 'ii', 1, 0)
_MAX_EXCHANGE_TIMEOUT = 600
_CONNECTING = {getattr(errno, name) for name in (
    'EINPROGRESS', 'EWOULDBLOCK', 'EALREADY', 'EINTR',
) if hasattr(errno, name)} | {10035, 10036, 10037}  # WinSock progress codes.


class CombatExchangeCancelled(Exception):
    """The owner stopped waiting for the outstanding combat receipt."""


class _ReceiptDeadlineExpired(TimeoutError):
    """The local deadline elapsed, independently of any socket error."""


class ConditionalHealthReadTimeout(TimeoutError):
    """The stream is still open; this fully sent read could not renew its subscription."""


class HealthReadDeferred(Exception):
    """Send the ready impacts next. Their exchange will finish the earlier read first."""


class _HealthRead(NamedTuple):
    window: int
    sequence: int
    subscribe: bool
    sent_at: float
    deadline: float


class CompanyCombatClient:
    """Send one batch at a time from the admitted pilot's combat worker.

    `exchange([{id, target_index, amount}, ...])` blocks for validated receipts.
    Number confirmed primary-gun impacts from 1 in capture order for this
    admission and submit contiguous batches. On I/O failure retry the same
    batch with this object. A retry may return earlier, versioned receipts.
    `order` is global to the provider lifetime and is retained across retries.
    Share an absolute monotonic `deadline` across retry calls, or pass a per-call
    `timeout` in seconds.
    A supplied `cancelled` callback can stop connection, write, or receipt waits.
    """

    def __init__(self, port, credential, *, health_bridge=None):
        if type(port) is not int or not 1 <= port <= 65535 or type(credential) is not dict:
            raise ValueError('invalid Company combat bridge or admission')
        credential = validate_ship_motion_credential(credential, index=credential.get('index'),
                                                     session_epoch=credential.get('session_epoch'))
        self._port = port
        self._binding = credential['generation'], credential['epoch'], credential['index']
        self._ticket = derive_combat_ticket(credential['ticket'])
        self._connection = None
        self._incoming = bytearray()
        self._late_health = None
        self._deferred_health = None
        self._health_bridge = health_bridge
        self._request_shield_preview = getattr(health_bridge, 'shield_preview_trial', False) is True
        self._request_burst_preview = (self._request_shield_preview
                                       and getattr(health_bridge, 'shield_burst_preview_trial', False) is True)
        self._damage_baseline = None
        self._last_damage_sequence = 0
        self._subscription_understood = False
        self._legacy_health_stream = False
        self._damage_update_stats = dict(decoded=0, baseline_mismatch=0, outside_lifetime=0,
                                         bridge_refused=0, staged=0, bridge_outcome_unreported=0)
        self._last_baseline_mismatch = None
        self._pending = None
        self._pending_frame = None
        self._npc_tail_target = None
        self._npc_tail_ready = False
        self._npc_aim_enabled = False
        self._unacknowledged_aim = None
        self.npc_tail_negotiation = None
        # Retain this across reconnects. A complete write to the local TLS
        # bridge can still be followed by a lost request or a lost receipt.
        self.last_written_impact_id = 0

    def negotiate_npc_tail(self, target_index, *, cancelled=None):
        """Check the provider's limit for this NPC before combat or health use."""
        if (type(target_index) is not int or not 1 <= target_index <= 200000
                or target_index == self._binding[2] or (cancelled is not None and not callable(cancelled))):
            raise ValueError('invalid Company NPC tail target or cancellation callback')
        if self._connection is not None or self._pending is not None:
            raise ValueError('negotiate Company NPC tail limit before using the combat stream')
        self._npc_tail_target = None
        started = time.monotonic()
        outcome = 'cancelled'
        try:
            limit = self._request_npc_tail_limit(target_index, started + _NPC_TAIL_LIMIT_TIMEOUT, cancelled)
            outcome = 'provider_reply'
            return limit
        except CombatExchangeCancelled:
            self._disconnect(notify_bridge=False)
            raise
        except (OSError, ValueError, RecursionError) as error:
            outcome = type(error).__name__
            self._disconnect(notify_bridge=False)
            return MAX_BATCH
        finally:
            self.npc_tail_negotiation = dict(outcome=outcome, elapsed_s=time.monotonic() - started)

    def _request_npc_tail_limit(self, target_index, deadline, cancelled):
        request = dict(zip(BINDING_FIELDS, self._binding), kind='combat_npc_tail_limit',
                       ticket=self._ticket, target_index=target_index)
        self._send_request(encode_frame(request), deadline, cancelled)
        reply = self._read_reply(deadline, cancelled)
        limit = decode_npc_tail_limit_reply(reply, self._binding, target_index)
        self._npc_aim_enabled = reply.get('accepts_npc_aim', False)
        if limit == PVP_BURST_MAX_EXTRAS:
            self._npc_tail_target = target_index
            self._npc_tail_ready = True
        return limit

    def report_npc_aim(self, target_index, sequence, *, cancelled=None):
        """Report a firing group without waiting for a round trip or assigning a hit ID."""
        if (type(target_index) is not int or type(sequence) is not int or not 1 <= sequence <= MAX_COUNTER
                or (cancelled is not None and not callable(cancelled))):
            raise ValueError('invalid Company NPC aim report')
        if (not self._npc_aim_enabled or target_index != self._npc_tail_target or self._pending is not None
                or self._late_health is not None or self._deferred_health is not None):
            return False
        # A long join pause can leave the local relay at EOF. Consume that
        # close before handing a new advisory to a dead connection.
        self.poll_updates()
        request = dict(zip(BINDING_FIELDS, self._binding), kind='combat_npc_aim',
                       ticket=self._ticket, target_index=target_index, sequence=sequence)
        self._unacknowledged_aim = encode_frame(request)
        try:
            self._send_request(self._unacknowledged_aim, time.monotonic() + .05, cancelled)
        except CombatExchangeCancelled:
            self._disconnect(notify_bridge=False)
            raise
        except OSError:
            self._disconnect(notify_bridge=False)
            return False
        return True

    def exchange(self, impacts, *, timeout=None, deadline=None, cancelled=None):
        now = time.monotonic()
        if deadline is None:
            timeout = 5 if timeout is None else timeout
            if type(timeout) not in (float, int) or not 0 < timeout <= _MAX_EXCHANGE_TIMEOUT:
                raise ValueError('invalid Company combat exchange timeout')
            deadline = now + timeout
        elif (timeout is not None or type(deadline) not in (float, int)
              or not now - _MAX_EXCHANGE_TIMEOUT <= deadline <= now + _MAX_EXCHANGE_TIMEOUT):
            raise ValueError('invalid Company combat exchange deadline')
        if cancelled is not None and not callable(cancelled):
            raise ValueError('invalid Company combat cancellation callback')
        impacts = [dict(impact) for impact in validate_impacts(
            impacts, self._binding[2], npc_tail_target=self._npc_tail_target)]
        long_tail = len(impacts) > MAX_BATCH
        if self._pending is None:
            self._pending_frame = encode_frame(dict(zip(BINDING_FIELDS, self._binding), kind='combat_impacts',
                                                    ticket=self._ticket, impacts=impacts))
            self._pending = impacts
        elif self._pending != impacts:
            raise ValueError('retry the pending Company combat batch unchanged')
        try:
            if self._late_health is not None:
                # An impact must not wait for an expired read on this stream.
                self._abandon_health_stream()
            if self._connection is None and self._unacknowledged_aim is not None:
                # A local write does not prove delivery upstream. Reuse the
                # same aim sequence on retry, independently of the hit IDs.
                self._send_request(self._unacknowledged_aim, deadline, cancelled)
            if long_tail and not self._npc_tail_ready:
                probe_deadline = min(deadline, time.monotonic() + _NPC_TAIL_LIMIT_TIMEOUT)
                if self._request_npc_tail_limit(self._npc_tail_target, probe_deadline, cancelled) != PVP_BURST_MAX_EXTRAS:
                    raise ConnectionError('Company NPC tail capability expired on reconnect')
            self._send_request(self._pending_frame, deadline, cancelled)
            self.last_written_impact_id = impacts[-1]['id']
            if self._deferred_health is not None:
                # The server replies in request order. Keep the original read
                # deadline and switch baselines only at its validated reply.
                read = self._deferred_health
                health = self._finish_health_read(read, min(read.deadline, deadline), cancelled)
                self._deferred_health = None
                self._health_bridge.accept_reply(read.window, read.sequence, health)
            frame = self._read_reply(deadline, cancelled, allow_following=long_tail)
            receipts = decode_receipts(frame, self._binding, impacts[:MAX_BATCH])
            if long_tail:
                tail = decode_receipts(self._read_reply(deadline, cancelled), self._binding, impacts[MAX_BATCH:])
                if tail[0]['order'] <= receipts[-1]['order']:
                    raise ValueError('Company combat receipt order differs across frames')
                receipts.extend(tail)
            # The ordered stream carried the advisory before these receipts.
            self._unacknowledged_aim = None
            self._pending = self._pending_frame = None
            return receipts
        except BaseException:
            self.close()
            raise

    def read_health(self, window, sequence, after_revision=None, *, cancelled=None, impact_waiting=None):
        """Read the pilot's health. Only an established stream may yield to a ready impact."""
        validate_health_request(window, sequence)
        if self._pending is not None or self._deferred_health is not None:
            raise ValueError('resolve pending combat exchange before reading cockpit health')
        request = dict(zip(BINDING_FIELDS, self._binding), kind='combat_health_read', ticket=self._ticket,
                       window=window, sequence=sequence, after_revision=after_revision)
        subscribe = self._health_bridge is not None and not self._legacy_health_stream and after_revision is None
        if subscribe:
            request['subscribe_damage'] = True
            if self._request_shield_preview:
                request['shield_preview'] = True
                if self._request_burst_preview:
                    request['shield_burst_preview'] = True
        deadline = time.monotonic() + _HEALTH_TIMEOUT
        request_sent = False

        def check_wait():
            if cancelled is not None and cancelled():
                return True
            if impact_waiting():
                raise HealthReadDeferred
            return False

        try:
            if self._damage_baseline is not None and window != self._damage_baseline[0]:
                self._damage_baseline = None
            if self._late_health is not None:
                # Validate and discard the complete old reply before sending another request.
                stale = self._read_reply(deadline, cancelled)
                decode_health_reply(stale, self._binding, *self._late_health)
                self._late_health = None
            if subscribe and sequence <= self._last_damage_sequence:
                raise ValueError('Company damage subscription sequence must advance')
            while True:
                sent_at = self._send_request(encode_frame(request), deadline, cancelled)
                request_sent = True
                if subscribe:
                    self._last_damage_sequence = sequence
                read = _HealthRead(window, sequence, subscribe, sent_at, deadline)
                can_defer = self._damage_baseline is not None and impact_waiting is not None
                try:
                    return self._finish_health_read(read, deadline, check_wait if can_defer else cancelled)
                except ConnectionError:
                    if not subscribe or self._subscription_understood or self._incoming:
                        raise
                    # Keep this read and progressively remove unknown options.
                    # A provider may support confirmed pushes without preview.
                    self._disconnect(notify_bridge=False)
                    request_sent = False
                    if 'shield_burst_preview' in request:
                        del request['shield_burst_preview']
                        self._request_burst_preview = False
                    elif 'shield_preview' in request:
                        del request['shield_preview']
                        self._request_shield_preview = False
                    else:
                        self._legacy_health_stream = True
                        del request['subscribe_damage']
                        subscribe = False
        except HealthReadDeferred:
            self._deferred_health = read
            raise
        except _ReceiptDeadlineExpired:
            # Only a fully written read can safely leave a response pending.
            if request_sent:
                self._late_health = window, sequence
                if after_revision is not None and self._damage_baseline is not None:
                    # The provider only changes the subscription on a full read.
                    # Keep the original timestamp and validate the late reply before reuse.
                    raise ConditionalHealthReadTimeout('conditional cockpit read timed out') from None
                # A full read might have installed a different server subscription.
                self._damage_baseline = None
            else:
                self.close()
            raise
        except CombatExchangeCancelled:
            self._abandon_health_stream()
            raise
        except BaseException:
            self.close()
            raise

    def _finish_health_read(self, read, deadline, cancelled):
        reply = self._read_reply(deadline, cancelled)
        health = decode_health_reply(reply, self._binding, read.window, read.sequence)
        if read.subscribe:
            self._subscription_understood = True
            if health is not None:
                # A push before this reply still belongs to the previous baseline.
                self._damage_baseline = read.window, read.sequence, read.sent_at
        return health

    def _abandon_health_stream(self):
        # A normal half-close keeps the local TLS relay waiting for the old
        # health response. Reset this read-only stream to release its slot.
        if self._connection is not None:
            try:
                self._connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, _ABORT_LOCAL_STREAM)
            except OSError:
                pass  # Still release the socket if the platform declines the option.
        self.close()

    def _send_request(self, request, deadline, cancelled):
        self._remaining(deadline, cancelled)
        if self._connection is None:
            self._connect(min(deadline, time.monotonic() + _CONNECT_TIMEOUT), cancelled)
        outgoing = memoryview(request)
        sent_at = None
        while outgoing:
            self._wait_socket(deadline, cancelled, write=True)
            try:
                attempt_at = time.monotonic() if sent_at is None else sent_at
                sent = self._connection.send(outgoing)
            except BlockingIOError:
                continue
            if not sent:
                raise ConnectionError('Company combat stream closed while sending')
            sent_at = attempt_at
            outgoing = outgoing[sent:]
        return sent_at

    def _read_reply(self, deadline, cancelled, *, allow_following=False):
        while True:
            if b'\n' not in self._incoming:
                self._wait_socket(deadline, cancelled, write=False)
            else:
                self._remaining(deadline, cancelled)
            reply = read_frame(self._connection, self._incoming)
            if reply is None or self._receive_update(reply):
                continue
            if not allow_following and (self._health_bridge is None or self._legacy_health_stream) and self._incoming:
                raise ValueError('unexpected trailing data in Company combat stream')
            return reply

    def _preview_lifetime(self, window, sequence, elapsed_ms):
        baseline = self._damage_baseline
        if baseline is None or (window, sequence) != baseline[:2]:
            return None
        return self._remaining_damage_lifetime(baseline, elapsed_ms)

    def _receive_shield_preview(self, frame):
        window, sequence, elapsed_ms, revision, amount = decode_shield_preview(frame, self._binding)
        remaining = self._preview_lifetime(window, sequence, elapsed_ms)
        if remaining is not None:
            self._health_bridge.accept_shield_preview(window, sequence, revision, amount, remaining)
        return True

    def _receive_burst_preview(self, frame):
        window, sequence, elapsed_ms, revision, base_revision, hit_count = decode_shield_burst_preview(
            frame, self._binding)
        remaining = self._preview_lifetime(window, sequence, elapsed_ms)
        if remaining is not None:
            self._health_bridge.accept_shield_burst_preview(
                window, sequence, revision, base_revision, hit_count, remaining)
        return True

    @staticmethod
    def _remaining_damage_lifetime(baseline, elapsed_ms):
        elapsed = time.monotonic() - baseline[2]
        # The provider receives the subscription after the client's first write.
        # Subtracting the provider interval gives an upper bound on the update's age.
        age = elapsed - elapsed_ms / 1000
        remaining = _DAMAGE_LIFETIME - age - _DAMAGE_CLOCK_SLACK
        if 0 <= age and elapsed < HEALTH_SUBSCRIPTION_SECONDS and remaining > 0:
            return remaining
        return None

    def _receive_update(self, frame):
        if self._health_bridge is None or self._legacy_health_stream:
            return False
        kind = frame.get('kind')
        if kind == 'combat_shield_preview' and self._request_shield_preview:
            return self._receive_shield_preview(frame)
        if kind == 'combat_shield_burst_preview' and self._request_burst_preview:
            return self._receive_burst_preview(frame)
        if kind != 'combat_health_update':
            return False
        window, sequence, elapsed_ms, state = decode_health_update(frame, self._binding)
        self._count_damage_update('decoded')
        baseline = self._damage_baseline
        if baseline is None or (window, sequence) != baseline[:2]:
            self._count_damage_update('baseline_mismatch')
            self._last_baseline_mismatch = dict(
                update_window=window, update_sequence=sequence, damage_revision=state['revision'],
                baseline_window=baseline[0] if baseline else None,
                baseline_sequence=baseline[1] if baseline else None,
                last_subscription_requested=self._last_damage_sequence)
            return True

        remaining = self._remaining_damage_lifetime(baseline, elapsed_ms)
        if remaining is not None:
            staged = self._health_bridge.accept_update(window, sequence, state, remaining)
            if staged is True:
                self._count_damage_update('staged')
            elif staged is False:
                self._count_damage_update('bridge_refused')
            else:
                self._count_damage_update('bridge_outcome_unreported')
        else:
            self._count_damage_update('outside_lifetime')
        return True

    def _count_damage_update(self, key):
        self._damage_update_stats[key] = min(MAX_COUNTER, self._damage_update_stats[key] + 1)

    def damage_update_stats(self):
        """Return admission totals, retained across local combat stream reconnects."""
        result = dict(self._damage_update_stats)
        if self._last_baseline_mismatch is not None:
            result['last_baseline_mismatch'] = self._last_baseline_mismatch.copy()
        return result

    def poll_updates(self):
        """Drain available pushes while the worker has no request to send."""
        if (self._health_bridge is None and not self._npc_aim_enabled
                or self._connection is None or self._deferred_health is not None):
            return
        try:
            for _ in range(_IDLE_FRAME_LIMIT):
                frame = read_frame(self._connection, self._incoming)
                if frame is None:
                    return
                if self._receive_update(frame):
                    continue
                if self._late_health is None:
                    raise ValueError('unexpected Company combat reply while idle')
                decode_health_reply(frame, self._binding, *self._late_health)
                self._late_health = None
        except (OSError, ValueError):
            # An idle transport failure leaves no in-flight impacts to retry.
            self.close()

    def _connect(self, deadline, cancelled):
        conn = self._connection = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        conn.setblocking(False)
        status = conn.connect_ex(('127.0.0.1', self._port))
        if status in _CONNECTING:
            self._wait_socket(deadline, cancelled, write=True)
            status = conn.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        if status:
            raise OSError(status, 'Company combat bridge connection failed')
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def _wait_socket(self, deadline, cancelled, *, write):
        conn = self._connection
        while True:
            remaining = self._remaining(deadline, cancelled)
            wait = remaining if cancelled is None else min(remaining, _CANCEL_POLL)
            readable, writable, exceptional = select.select(
                [] if write else [conn], [conn] if write else [], [conn], wait)
            if exceptional:
                raise ConnectionError('Company combat socket failed')
            if readable or writable:
                self._remaining(deadline, cancelled)
                return

    @staticmethod
    def _remaining(deadline, cancelled):
        if cancelled is not None and cancelled():
            raise CombatExchangeCancelled
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _ReceiptDeadlineExpired('Company combat receipt deadline expired')
        return remaining

    def close(self):
        """Release the socket, preserving any uncertain batch for an exact retry."""
        self._disconnect(notify_bridge=True)

    def _disconnect(self, *, notify_bridge):
        if self._connection is not None:
            self._connection.close()
            self._connection = None
            if notify_bridge and self._health_bridge is not None:
                self._health_bridge.on_combat_disconnect()
        self._incoming.clear()
        self._npc_tail_ready = False
        self._late_health = None
        self._deferred_health = None
        self._damage_baseline = None
        self._last_damage_sequence = 0
        self._subscription_understood = False
        self._legacy_health_stream = False
