"""Forward the owned cockpit's gun contacts and optional validated PvP shield bursts."""
from collections import OrderedDict
from contextlib import contextmanager
from copy import deepcopy
import json
import os
import re
import stat
import threading
import time

from .company_cockpit_health import CompanyCockpitHealthBridge
from .company_combat_client import (CombatExchangeCancelled, CompanyCombatClient, ConditionalHealthReadTimeout,
                                    HealthReadDeferred)
from .company_combat_frames import MAX_BATCH, MAX_COUNTER, PVP_BURST_AMOUNT, PVP_BURST_MAX_EXTRAS
from .company_limits import COMPANY_PILOT_LIMIT
from .experimental_tls_tunnel import check_combat_service
from .load_observations import MAX_LOG
from .menu_motion import validate_menu_health_bridge
from .trusted_load_messages import validate_ship_motion_credential


COMPANY_GUN_UI = 'src/authority/lua/company_gun_source.lua'
COMPANY_GUN_MD = 'src/authority/md/company_gun_source.xml'
_CONTACT = b'[X4LAN] AUTH_COMPANY_GUN '
_PVP_CONTACT = b'[X4LAN] AUTH_COMPANY_GUN_PVP '
_PVP_BURST = b'[X4LAN] AUTH_COMPANY_GUN_PVP_BURST '
_NPC_AIM = b'[X4LAN] AUTH_NPC_AIM '
_STATUS = b'[X4LAN] AUTH_COMPANY_GUN_STATUS '
_HEADER = rb'\[=ERROR=\]\s+[0-9.]+\s+'
_EPOCH = re.compile(r'[0-9a-f]{32}')
_SHIP_BINDING = rb'([0-9a-f]{32})\|([1-9][0-9]{0,5})\|([1-9][0-9]{0,5})\|'
_COUNTER = rb'([1-9][0-9]{0,15})'
_NPC_AIM_ROW = re.compile(_HEADER + re.escape(_NPC_AIM) + _SHIP_BINDING + _COUNTER)
_ROW = re.compile(_HEADER + re.escape(_CONTACT) + _SHIP_BINDING + _COUNTER
                  + rb'(?:\|([a-z0-9_]{1,96}))?')
_PVP_ROW = re.compile(_HEADER + re.escape(_PVP_CONTACT) + _SHIP_BINDING + _COUNTER + rb'\|' + _COUNTER)
_PVP_BURST_ROW = re.compile(_HEADER + re.escape(_PVP_BURST) + _SHIP_BINDING + _COUNTER
                            + rb'\|([1-9][0-9]?)')
# The original contact format had no weapon field and was emitted only by the stock Bolt Repeater Mk2.
_BOLT_REPEATER_MK2 = b'weapon_gen_s_gatling_01_mk2_macro'
_STOCK_IMPACT_DAMAGE = {_BOLT_REPEATER_MK2: 26, b'weapon_gen_s_laser_01_mk1_macro': 36}
_STATUS_ROW = re.compile(_HEADER + re.escape(_STATUS) + rb'(.*)')
_BLOCK = 16 * 1024
# The provider serializes up to one full batch per pilot. Allow four seconds
# per native impact even when the other pilots' batches are already queued.
_ACK_TIMEOUT = COMPANY_PILOT_LIMIT * MAX_BATCH * 4 + 30
_INITIAL_RECONNECT_DELAY = .25
_MAX_RECONNECT_DELAY = 5
_RECENT_SHIELD_BURSTS = 32


def company_gun_config(full_registry, index, *, pvp_shield_burst=False, npc_shield_target=None):
    epoch = full_registry['epoch']
    bits = full_registry['operational_bits']
    if (type(epoch) is not str or not _EPOCH.fullmatch(epoch) or type(index) is not int
            or not 1 <= index <= len(bits) or bits[index - 1] != '1'):
        raise ValueError('Company combat needs an operational Company seat')
    if type(pvp_shield_burst) is not bool:
        raise ValueError('invalid Company PvP shield burst mode')
    trial = ',shield_burst=true' if pvp_shield_burst else ''
    if npc_shield_target is not None:
        if (not pvp_shield_burst or type(npc_shield_target) is not int or npc_shield_target == index
                or not 1 <= npc_shield_target <= len(bits) or bits[npc_shield_target - 1] != '1'):
            raise ValueError('NPC shield capture requires an operational target')
        trial += f',pve_target_index={npc_shield_target},sync_npc_shooter=true'
    return f',authority_company_gun={{epoch={json.dumps(epoch)},index={index}{trial}}}'


def _regular(info):
    return (stat.S_ISREG(info.st_mode)
            and not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


@contextmanager
def _open_verified_gun_log(path, identity):
    before = path.lstat()
    if not _regular(before) or (before.st_dev, before.st_ino) != identity:
        raise ValueError('invalid Company combat source log')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    with os.fdopen(os.open(path, flags), 'rb', buffering=0) as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(before, opened):
            raise ValueError('Company combat source log changed')
        yield stream, opened


def _seek_gun_log(stream, offset, size):
    if not 0 <= offset <= size <= MAX_LOG:
        raise ValueError('invalid Company combat source log offset')
    if offset:
        stream.seek(offset - 1)
        if stream.read(1) != b'\n':
            raise ValueError('Company combat source log offset is not a line boundary')


def capture_company_combat_log_offset(path, log_identity):
    """Capture the verified log boundary before publishing a new admission's gun configuration."""
    with _open_verified_gun_log(path, log_identity) as (stream, opened):
        _seek_gun_log(stream, opened.st_size, opened.st_size)
        return opened.st_size


async def menu_combat_available(settings):
    """Check the existing combat service without claiming a company seat."""
    fields = ('server_host', 'server_port', 'server_fingerprint', 'shared_key')
    return await check_combat_service(**{field: settings[field] for field in fields}) == 'ready'


def attach_menu_combat(owner, path, *, log_identity, log_start_offset, world_epoch, registry_epoch, ship_index,
                       health_bridge=None, npc_shield_target=None):
    """Forward contacts only for the current authenticated menu seat."""
    credential = validate_ship_motion_credential(owner.ship_motion_credential, index=ship_index,
                                                  session_epoch=world_epoch, registry_epoch=registry_epoch)
    if health_bridge is not None:
        validate_menu_health_bridge(owner, credential, health_bridge)
    return CompanyCombatSender(path, owner.combat_port, credential, epoch=registry_epoch, index=ship_index,
                               log_identity=log_identity, log_start_offset=log_start_offset, pvp_shield_burst=True,
                               health_bridge=health_bridge, npc_shield_target=npc_shield_target)


class _GunLogError(Exception):
    """A source failure must propagate past the transport's recoverable read errors."""


class _ShieldBurstHistory:
    """Relate a shooter's observed burst to the provider orders returned during this admission."""

    def __init__(self, credential):
        self.binding = dict(generation=credential['generation'], registry_epoch=credential['epoch'],
                            shooter_index=credential['index'])
        self.by_anchor = OrderedDict()
        self.omitted = 0
        self.last_direct = None
        self.direct_read_at = None
        self.compact_read_times = {}

    def observe(self, anchor, target_index, last_id, *, closed_at=None):
        burst = self.by_anchor.get(anchor)
        if burst is None:
            if len(self.by_anchor) == _RECENT_SHIELD_BURSTS:
                evicted_anchor, _ = self.by_anchor.popitem(last=False)
                self.compact_read_times.pop(evicted_anchor, None)
                self.omitted += 1
            burst = self.by_anchor[anchor] = dict(anchor_id=anchor, target_index=target_index,
                                                  confirmed=0, rejected=0, unknown=0,
                                                  first_server_order=None, last_receipt=None)
            # The direct contact may have been acknowledged before X4 closed its window.
            if self.last_direct is not None and self.last_direct['id'] == anchor:
                self.record(self.last_direct)
        burst['last_observed_id'] = last_id
        # Legacy per-hit rows do not say when the native window ended.
        if closed_at is not None and self.direct_read_at is not None:
            self.compact_read_times[anchor] = (self.direct_read_at, closed_at)

    def record(self, receipt, *, received_at=None):
        if 'pvp_anchor' not in receipt:
            self.last_direct = receipt
        anchor = receipt.get('pvp_anchor', receipt['id'])
        burst = self.by_anchor.get(anchor)
        if burst is None or burst['target_index'] != receipt['target_index']:
            return
        burst[receipt['status']] += 1
        if burst['first_server_order'] is None:
            burst['first_server_order'] = receipt['order']
        burst['last_receipt'] = receipt
        if receipt['id'] == burst.get('last_observed_id') and received_at is not None:
            read_times = self.compact_read_times.pop(anchor, None)
            if read_times is not None and burst['confirmed'] == receipt['id'] - anchor + 1:
                direct_at, extras_at = read_times
                burst['direct_to_extras_seconds'] = extras_at - direct_at
                burst['direct_to_last_receipt_seconds'] = received_at - direct_at

    def result(self):
        return dict(self.binding, omitted=self.omitted, recent=deepcopy(list(self.by_anchor.values())))


class _GunLog:
    """Single reader shared by the normal tail and the health wait callback."""

    def __init__(self, path, stream, identity, *, time_rows=False, npc_aim=False):
        self.path = path
        self.stream = stream
        self.identity = identity
        self.last_size = stream.tell()
        self.partial_line = b''
        self.pending_rows = []
        self.time_rows = time_rows
        self.npc_aim = npc_aim
        self.rows_read_at = None

    def _read_block(self, size=_BLOCK):
        try:
            info = self.path.lstat()
            if (not _regular(info) or not os.path.samestat(info, self.identity)
                    or not self.last_size <= info.st_size <= MAX_LOG):
                raise _GunLogError('Company combat source log changed')
            self.last_size = info.st_size
            chunk = self.stream.read(size)
        except OSError as error:
            raise _GunLogError('Company combat source log unavailable') from error
        if not chunk:
            return False
        *lines, self.partial_line = (self.partial_line + chunk).split(b'\n')
        if len(self.partial_line) > _BLOCK * 4:
            raise _GunLogError('Company combat source log line exceeds limit')
        self.pending_rows.extend(line.rstrip(b'\r') for line in lines
                                 if _STATUS in line or _CONTACT in line
                                 or _PVP_CONTACT in line or _PVP_BURST in line
                                 or (self.npc_aim and _NPC_AIM in line))
        if self.time_rows and self.pending_rows:
            self.rows_read_at = time.monotonic()
        return True

    def take_rows(self):
        if not self.pending_rows and not self._read_block():
            return None
        rows, self.pending_rows = self.pending_rows, []
        return rows

    def impact_waiting_at_admission(self):
        """Retain the arming row and let any queued shot interrupt the optional capability query."""
        end = os.fstat(self.stream.fileno()).st_size
        if end > MAX_LOG:
            raise _GunLogError('Company combat source log exceeds limit')
        while self.stream.tell() < end:
            if not self._read_block(min(_BLOCK, end - self.stream.tell())):
                break
        return any(_CONTACT in line or _PVP_CONTACT in line or _PVP_BURST in line for line in self.pending_rows)

    def take_ready_burst(self, epoch, shooter_index, target_index, anchor):
        """Take only the next matching complete row already present in the admitted log."""
        if not self.pending_rows:
            # Stop at the current end even if X4 keeps logging while we scan.
            # Ordinary engine messages between the contact and its burst can span blocks.
            end = os.fstat(self.stream.fileno()).st_size
            while not self.pending_rows:
                remaining = end - self.stream.tell()
                if remaining <= 0 or not self._read_block(min(_BLOCK, remaining)):
                    return None
        match = _PVP_BURST_ROW.fullmatch(self.pending_rows[0])
        if (match is None or match[1] != epoch or int(match[2]) != shooter_index
                or int(match[3]) != target_index or int(match[4]) != anchor):
            return None
        self.pending_rows.pop(0)
        return int(match[5])

    def has_events(self):
        if not self.pending_rows:
            self._read_block()
        return bool(self.pending_rows)

    def direct_contact_waiting(self):
        """Peek at the next complete row. The normal sender still validates and numbers it."""
        return self.has_events() and _ROW.fullmatch(self.pending_rows[0]) is not None


class CompanyCombatSender:
    """Tail one private native log in a dedicated worker bound to one admission."""

    def __init__(self, path, port, credential, *, epoch, index, log_identity, health_bridge=None,
                 pvp_shield_burst=False, log_start_offset=0, npc_shield_target=None, sync_npc_shooter=False):
        if (type(epoch) is not str or not _EPOCH.fullmatch(epoch) or type(index) is not int
                or not 1 <= index <= 200000 or type(credential) is not dict
                or credential.get('epoch') != epoch or credential.get('index') != index):
            raise ValueError('Company combat admission does not match the local seat')
        if (type(log_identity) is not tuple or len(log_identity) != 2
                or any(type(part) is not int or part < 0 for part in log_identity) or not log_identity[1]):
            raise ValueError('Company combat requires the verified native log identity')
        if type(pvp_shield_burst) is not bool:
            raise ValueError('invalid Company PvP shield burst mode')
        if npc_shield_target is not None and (not pvp_shield_burst or type(npc_shield_target) is not int
                or not 1 <= npc_shield_target <= 200000 or npc_shield_target == index):
            raise ValueError('NPC shield trial requires a different registered target and shield burst observation')
        if type(sync_npc_shooter) is not bool or (sync_npc_shooter and (
                npc_shield_target is None or health_bridge is not None)):
            raise ValueError('NPC shooter sync requires an exclusive NPC shield target')
        self._npc_shield_target = npc_shield_target
        self._npc_receipt_lock = threading.Lock()
        self._npc_grant = dict(credential) if sync_npc_shooter else None
        self._last_npc_aim = 0
        self._confirmed_npc_id = 0
        self._npc_tail_limit = MAX_BATCH
        if type(log_start_offset) is not int or not 0 <= log_start_offset <= MAX_LOG:
            raise ValueError('invalid Company combat source log offset')
        self._log_start_offset = log_start_offset
        self._direct_anchor = None
        self._damage_subscription = pvp_shield_burst and isinstance(health_bridge, CompanyCockpitHealthBridge)
        if self._damage_subscription:
            self._client = CompanyCombatClient(port, credential, health_bridge=health_bridge)
        else:
            self._client = CompanyCombatClient(port, credential)
        self._bursts = _ShieldBurstHistory(credential) if pvp_shield_burst else None
        self._health_bridge = health_bridge
        self._finish_next_health_read = False
        self._path = path
        self._identity = log_identity
        self._epoch = epoch.encode('ascii')
        self._index = index
        self._stop = threading.Event()
        self._counts = dict(armed=False, observed=0, confirmed=0, rejected=0, unknown=0, retries=0,
                            coverage='throttled_direct_primary_gun_notifications')
        if pvp_shield_burst:
            self._counts.update(coverage='direct_contacts_and_bounded_pvp_shield_debits',
                                inferred_observed=0, inferred_confirmed=0)
        if npc_shield_target is not None:
            self._counts.update(coverage='direct_contacts_and_isolated_npc_shield_debits',
                                npc_shield_target=npc_shield_target)
        if sync_npc_shooter:
            self._counts.update(npc_aim_sent=0, npc_aim_dropped=0, npc_aim_ignored=0)
        self._last_confirmed_receipt = None
        self._failure = None
        self._thread = threading.Thread(target=self._run, name='authority-company-combat', daemon=True)
        self._thread.start()

    def npc_receipt_reader(self, credential, target_index):
        """Return a read-only progress callback scoped to this admission and NPC."""
        if self._npc_grant is None or credential != self._npc_grant or target_index != self._npc_shield_target:
            raise ValueError('NPC receipts belong to a different pilot or target')

        def confirmed_through():
            with self._npc_receipt_lock:
                if self._stop.is_set() or not self._thread.is_alive():
                    return None
                return self._confirmed_npc_id
        return confirmed_through

    def _record_npc_receipts(self, receipts):
        # A partial or ambiguous salvo cannot authorize a later shield write.
        with self._npc_receipt_lock:
            for receipt in receipts:
                if (self._confirmed_npc_id is None or receipt['status'] != 'confirmed'
                        or receipt['target_index'] != self._npc_shield_target
                        or receipt['id'] != self._confirmed_npc_id + 1):
                    self._confirmed_npc_id = None
                    return
                self._confirmed_npc_id = receipt['id']

    def close(self):
        self._stop.set()
        self._thread.join(2)
        if self._thread.is_alive():
            raise RuntimeError('company_combat_sender_cleanup_failed')
        result = dict(self._counts, failure=self._failure)
        # This sender numbers contacts from one and writes batches in order.
        # A compact burst can span two frames when the pilot exits mid-burst.
        settled = result['confirmed'] + result['rejected'] + result['unknown']
        written = self._client.last_written_impact_id
        result['observed_not_written'] = result['observed'] - written
        result['written_without_receipt'] = written - settled
        result['observed_without_receipt'] = result['observed'] - settled
        if self._damage_subscription:
            result['damage_updates'] = self._client.damage_update_stats()
        if self._bursts is not None:
            result['shield_bursts'] = self._bursts.result()
        if self._last_confirmed_receipt is not None:
            result['last_confirmed_receipt'] = self._last_confirmed_receipt.copy()
        return result

    def _run(self):
        try:
            with _open_verified_gun_log(self._path, self._identity) as (stream, opened):
                _seek_gun_log(stream, self._log_start_offset, opened.st_size)
                log = _GunLog(self._path, stream, opened, time_rows=self._bursts is not None,
                              npc_aim=self._npc_grant is not None)
                if self._npc_shield_target is not None:
                    def interrupt_probe():
                        return self._stop.is_set() or log.impact_waiting_at_admission()
                    try:
                        self._npc_tail_limit = self._client.negotiate_npc_tail(self._npc_shield_target,
                                                                              cancelled=interrupt_probe)
                    except CombatExchangeCancelled:
                        if self._stop.is_set():
                            return
                        # The capability query cannot apply damage. The first shot
                        # remains buffered and can use the ordinary 32-hit limit.
                    self._counts.update(npc_tail_limit=self._npc_tail_limit,
                                        npc_tail_negotiation=self._client.npc_tail_negotiation)
                self._tail(log)
        except (OSError, ValueError, _GunLogError):
            self._failure = 'source_unavailable'
        finally:
            self._client.close()

    def _tail(self, log):
        armed = b'armed|' + self._epoch + b'|' + str(self._index).encode('ascii')
        while not self._stop.is_set():
            if self._damage_subscription:
                self._client.poll_updates()
            lines = log.take_rows()
            if lines is None:
                if not self._read_requested_health(log):
                    self._stop.wait(.05)
                continue
            impacts = []
            rows_read_at = log.rows_read_at
            for line in lines:
                if _STATUS in line:
                    status = _STATUS_ROW.fullmatch(line)
                    if not status or status[1] != armed:
                        raise ValueError('Company gun observer unavailable')
                    self._counts['armed'] = True
                    continue
                if self._npc_grant is not None and _NPC_AIM in line:
                    self._report_npc_aim(line)
                    continue
                parsed = self._parse_impacts(line, read_at=rows_read_at)
                if self._npc_shield_target is not None and parsed[0]['target_index'] == self._npc_shield_target:
                    # Send the direct hit immediately, even when X4 has already logged its
                    # complete tail in this read. Only a compact, closed salvo can use the larger group.
                    if _CONTACT in line or _PVP_BURST in line:
                        if impacts and not self._send(impacts):
                            return
                        impacts = []
                        if not self._send_shield_group(parsed):
                            return
                        continue
                for impact in parsed:
                    impacts.append(impact)
                    if len(impacts) == MAX_BATCH:
                        if not self._send(impacts):
                            return
                        impacts = []
            if impacts and not self._send(impacts):
                return
            if self._damage_subscription and not self._send_ready_shield_burst(log):
                return
            self._read_requested_health(log)

    def _report_npc_aim(self, line):
        """Consume an advisory once, independently of contact IDs and their retries."""
        row = _NPC_AIM_ROW.fullmatch(line)
        outcome = 'npc_aim_ignored'
        if (row and self._counts['armed'] and row[1] == self._epoch and int(row[2]) == self._index
                and int(row[3]) == self._npc_shield_target and self._last_npc_aim < int(row[4]) <= MAX_COUNTER):
            self._last_npc_aim = int(row[4])
            try:
                sent = self._client.report_npc_aim(self._npc_shield_target, self._last_npc_aim,
                                                   cancelled=self._stop.is_set)
            except (CombatExchangeCancelled, OSError, ValueError):
                sent = False
            outcome = 'npc_aim_sent' if sent else 'npc_aim_dropped'
        self._counts[outcome] = min(MAX_COUNTER, self._counts[outcome] + 1)

    def _send_ready_shield_burst(self, log):
        """Give one completed salvo its turn before the next routine cockpit read."""
        direct = self._last_confirmed_receipt
        if direct is None or self._direct_anchor != (direct['id'], direct['target_index']):
            return True
        anchor, target = self._direct_anchor
        if self._counts['observed'] != anchor:
            return True
        count = log.take_ready_burst(self._epoch, self._index, target, anchor)
        if count is None:
            return True
        impacts = self._expand_burst(target, anchor, count, read_at=log.rows_read_at)
        return self._send_shield_group(impacts)

    def _send_shield_group(self, impacts):
        size = self._npc_tail_limit if impacts[0]['target_index'] == self._npc_shield_target else MAX_BATCH
        for start in range(0, len(impacts), size):
            if not self._send(list(impacts[start:start + size])):
                return False
        return True

    def _parse_impacts(self, line, *, read_at=None):
        compact = _PVP_BURST in line
        inferred = _PVP_CONTACT in line
        if compact:
            row = _PVP_BURST_ROW.fullmatch(line)
        else:
            row = (_PVP_ROW if inferred else _ROW).fullmatch(line)
        if not row or not self._counts['armed']:
            raise ValueError('invalid Company gun contact record')
        epoch, shooter, target, counter, detail = row.groups()
        sequence = int(counter)
        target_index = int(target)
        if (epoch != self._epoch or int(shooter) != self._index or not 1 <= target_index <= 200000
                or target_index == self._index):
            raise ValueError('Company gun contact does not match the active seat')
        if self._npc_grant is not None and target_index != self._npc_shield_target:
            raise ValueError('NPC contact outside the isolated shooter trial')
        if compact:
            return self._expand_burst(target_index, sequence, int(detail), read_at=read_at)
        if sequence != self._counts['observed'] + 1 or sequence > MAX_COUNTER:
            raise ValueError('Company gun contact does not match the active sequence')
        if inferred:
            anchor = int(detail)
            if (self._bursts is None or self._direct_anchor != (anchor, target_index)
                    or not 1 <= sequence - anchor <= PVP_BURST_MAX_EXTRAS):
                raise ValueError('Company PvP shield debit lacks its direct Bolt contact')
            impact = dict(id=sequence, target_index=target_index, amount=PVP_BURST_AMOUNT, pvp_anchor=anchor)
            self._bursts.observe(anchor, target_index, sequence)
            self._counts['inferred_observed'] += 1
        else:
            weapon = detail or _BOLT_REPEATER_MK2
            amount = _STOCK_IMPACT_DAMAGE.get(weapon)
            if amount is None:
                raise ValueError('unrecognized Company gun contact weapon')
            self._direct_anchor = (sequence, target_index) if weapon == _BOLT_REPEATER_MK2 else None
            if self._bursts is not None:
                self._bursts.direct_read_at = read_at
            impact = dict(id=sequence, target_index=target_index, amount=amount)
        self._counts['observed'] = sequence
        return (impact,)

    def _expand_burst(self, target_index, anchor, count, *, read_at=None):
        last = anchor + count
        if (self._bursts is None or self._direct_anchor != (anchor, target_index)
                or self._counts['observed'] != anchor or not 1 <= count <= PVP_BURST_MAX_EXTRAS
                or last > MAX_COUNTER):
            raise ValueError('Company PvP burst does not match a fresh direct Bolt contact')
        # A compact row closes this anchor to any subsequent legacy debits.
        self._direct_anchor = None
        self._counts['observed'] = last
        self._counts['inferred_observed'] += count
        self._bursts.observe(anchor, target_index, last, closed_at=read_at)
        return [dict(id=sequence, target_index=target_index, amount=PVP_BURST_AMOUNT, pvp_anchor=anchor)
                for sequence in range(anchor + 1, last + 1)]

    def _send(self, impacts):
        deadline = time.monotonic() + _ACK_TIMEOUT
        reconnect_delay = _INITIAL_RECONNECT_DELAY
        while not self._stop.is_set():
            try:
                receipts = self._client.exchange(impacts, deadline=deadline, cancelled=self._stop.is_set)
            except CombatExchangeCancelled:
                return False
            except OSError as error:
                # A dropped reply can follow a successful X4 write. Reuse its
                # impact IDs and the original deadline across reconnects.
                remaining = deadline - time.monotonic()
                if self._stop.wait(min(reconnect_delay, max(0, remaining))):
                    return False
                if time.monotonic() >= deadline:
                    self._failure = 'receipt_timeout' if isinstance(error, TimeoutError) else 'transport_unavailable'
                    return False
                self._counts['retries'] += 1
                reconnect_delay = min(_MAX_RECONNECT_DELAY, reconnect_delay * 2)
                continue
            except ValueError:
                self._failure = 'invalid_receipt'
                return False
            received_at = time.monotonic() if self._bursts is not None else None
            if self._npc_grant is not None:
                self._record_npc_receipts(receipts)
            for receipt in receipts:
                self._counts[receipt['status']] += 1
                if self._bursts is not None:
                    self._bursts.record(receipt, received_at=received_at)
                if receipt['status'] == 'confirmed':
                    # The receiver reports its sampled authority order as its
                    # health revision. Keep one validated receipt for comparison.
                    self._last_confirmed_receipt = receipt
                    if 'pvp_anchor' in receipt:
                        self._counts['inferred_confirmed'] += 1
            return True
        return False

    def _read_requested_health(self, log):
        """Read cockpit health without interrupting an active damage subscription."""
        if self._health_bridge is None or self._stop.is_set():
            return False
        request = self._health_bridge.take_request()
        if request is None:
            return False

        def cancelled():
            # Only a plain read may release the socket to make room for a shot.
            return self._stop.is_set() or (
                not self._damage_subscription and not self._finish_next_health_read and log.has_events())

        # A buffered later salvo already yielded to this read for fairness.
        # Only a new direct contact may overlap it on the subscribed PvP stream.
        impact_waiting = None
        if self._damage_subscription and self._npc_shield_target is None and not log.pending_rows:
            impact_waiting = log.direct_contact_waiting
        window, sequence, _ = request
        try:
            health = self._client.read_health(*request, cancelled=cancelled, impact_waiting=impact_waiting)
        except HealthReadDeferred:
            # The next exchange delivers this pending cockpit reply in order.
            self._counts['deferred_health_reads'] = self._counts.get('deferred_health_reads', 0) + 1
            return True
        except ConditionalHealthReadTimeout:
            # There is no fresh reply. A damage push on this stream can still
            # refer to the full read already confirmed in the same cockpit.
            self._health_bridge.accept_reply(window, sequence, None)
            preempted = False
        except (CombatExchangeCancelled, OSError, ValueError) as error:
            if self._stop.is_set():
                return False
            preempted = isinstance(error, CombatExchangeCancelled)
            self._health_bridge.accept_reply(window, sequence, None, interrupted=True)
        else:
            preempted = False
            self._health_bridge.accept_reply(window, sequence, health)
        self._finish_next_health_read = preempted
        return preempted
