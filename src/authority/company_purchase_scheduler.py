"""Schedule Company trades on admitted control peers and a serial native provider."""

from collections import deque
from dataclasses import dataclass, field
import secrets
import time

from .company_purchase_control import (
    CompanyPurchasePeerLost, deliver_company_purchase_statement_result, poll_company_purchase,
    poll_company_sale, purchase_receipt, request_company_purchase_statement, supports_sales, supports_trade_view,
)
from .company_ships import SavedStationBerth

from .company_trade_messages import sale_receipt
from .company_trade_view import CompanyTradeViews
from .company_fleet_dispatch import CompanyFleetDispatch

_PEER_POLL_INTERVAL = 0.5
_EXTRA_PAGE_DELAY = 0.25
_SLOW_MARKET_EXCHANGE = 0.125
_SLOW_MARKET_COOLDOWN = 4.0


@dataclass(frozen=True)
class _Binding:
    handle: int
    attempt_id: str
    registry_epoch: str
    world_epoch: str
    ship_index: int
    ship_code: str
    conn: object
    reservation_identity: int
    reservation: object = field(compare=False, repr=False)

    def native_value(self):
        return dict(registry_epoch=self.registry_epoch, ship_index=self.ship_index,
                    ship_code=self.ship_code)


@dataclass(frozen=True)
class _QueuedCommand:
    pilot: _Binding
    kind: str
    request: dict


@dataclass
class _ActiveTrade:
    binding: _Binding
    kind: str
    request: dict
    deadline: float


@dataclass
class _ReportSearch:
    """Per-connection cursors. A later seat may be on the original buyer's device."""
    next_check: float = 0.
    report_cursor: str | None = None
    notice_cursor: str | None = None
    prefer_notice: bool = False
    recognized: dict | None = None
    regular_poll_due: bool = False


class CompanyPurchaseScheduler:
    """Serialize native bookings and departures for admitted pilots."""

    def __init__(self, participants, native, ledger, *, guard=None, clock=time.monotonic,
                 verify_timeout=50, undock=None, market=None, fleet=None, sales=False):
        if not 0 < verify_timeout <= 60:
            raise ValueError('company purchase verify timeout must be in (0, 60]')
        if type(sales) is not bool or (sales and market is None):
            raise ValueError('Company sales require a market provider')
        self._sales = sales
        self._participants = participants
        self._native = native
        self._ledger = ledger
        self._guard = guard
        self._clock = clock
        self._verify_timeout = verify_timeout
        self._active = None
        self._queue = deque()
        self._receipts = {}
        self._sale_receipts = {}
        self._report_search = {}
        self._last_handle = 0
        self._next_poll = float('-inf')
        self._next_market_poll = float('inf')
        self._last_market_handle = 0
        self._market_backoff = {}
        self._market = None if market is None else CompanyTradeViews(market)
        self._fleet = (CompanyFleetDispatch(participants, fleet, guard, clock, verify_timeout)
                      if fleet is not None else None)
        self._undock = undock
        self._active_undock = None
        self._undock_uncertain = False
        self._undock_turn = set()
        self._undock_receipts = {}
        self._purchased_docks = {}
        self._departed = set()


    def _check(self):
        self._participants._host._check()
        if self._guard is not None and self._guard() is not True:
            raise RuntimeError('company purchase world guard failed')

    def _bindings(self):
        host = self._participants._host
        world = host._world.session
        if world.state != 'running' or world.pending is not None:
            raise RuntimeError('company purchases require an idle running world')
        control = host._control
        control._reader_free()
        session = control._session
        session._live()
        ready = {handle for handle, _ in world.ready_players}
        bindings = {}
        for conn, peer in control._peers.items():
            handle = peer['handle']
            epoch = peer.get('company_purchase_epoch')
            index = peer.get('company_purchase_ship')
            if (handle not in ready or peer['stage'] != 'admitted'
                    or type(index) is not int or epoch != self._ledger.registry_epoch
                    or peer.get('company_purchase_statement_version') != 1):
                continue
            reservation = session._admitted_ships.get(session._peer(conn))
            if reservation is not None and reservation.ship_index == index:
                bindings[handle] = _Binding(handle, peer['attempt_id'], epoch, world.world_epoch,
                                            index, reservation.code, conn, id(reservation),
                                            reservation)
        return bindings

    def _finish(self, receipt):
        active = self._active
        binding, request = active.binding, active.request
        if active.kind == 'sale':
            durable = self._ledger.record_sale_result(binding.ship_index, binding.ship_code, receipt)
            if durable['outcome'] == 'confirmed':
                self._native.confirm_sale_persisted(durable)
            self._sale_receipts[binding] = durable
        else:
            durable = self._ledger.finish(request['purchase_id'], receipt)
            if durable['outcome'] == 'confirmed':
                self._native.confirm_persisted(durable)
            self._receipts[binding.handle] = (binding, durable)
        if durable['outcome'] == 'confirmed' and self._undock is not None:
            self._purchased_docks[binding] = (request['sector'], request['station_code'])
        self._active = None

    def _advance_native(self, *, begin=False):
        active = self._active
        self._check()
        try:
            if begin:
                start = self._native.begin_sale if active.kind == 'sale' else self._native.begin
                receipt = start(active.binding.native_value(), dict(active.request))
            else:
                receipt = self._native.poll()
            if receipt is not None:
                validate = sale_receipt if active.kind == 'sale' else purchase_receipt
                receipt = validate(receipt)
                if (receipt['outcome'] not in ('confirmed', 'refused', 'unknown')
                        or any(receipt[field] != value for field, value in active.request.items())
                        or (receipt['outcome'] == 'confirmed'
                            and receipt['ship_code'] != active.binding.ship_code)):
                    raise ValueError('native Company trade receipt binding changed')
            if receipt is None and self._clock() >= active.deadline:
                receipt = dict(active.request, outcome='unknown')
        except Exception:
            receipt = dict(active.request, outcome='unknown')
        if receipt is not None:
            self._finish(receipt)
        self._check()

    def _native_busy(self):
        return (self._active is not None or self._active_undock is not None
                or (self._fleet is not None and self._fleet.active_pilot is not None))

    def _begin_one(self, bindings):
        if self._native_busy():
            return
        while self._queue:
            command = self._queue.popleft()
            binding = command.pilot
            if bindings.get(binding.handle) != binding:
                continue
            self._check()
            if command.kind == 'fleet':
                self._fleet.start(binding, command.request)
                return
            if command.kind == 'undock':
                self._begin_undock(binding, command.request)
                return
            request = command.request
            if command.kind == 'sale':
                existing = self._ledger.reserve_sale(binding.ship_index, binding.ship_code, request)
                if existing is not None:
                    self._sale_receipts[binding] = existing
                    continue
            elif not self._ledger.begin(binding.ship_index, binding.ship_code, request):
                self._receipts[binding.handle] = (
                    binding, dict(request, outcome='refused', reason='request_replayed'))
                continue
            self._active = _ActiveTrade(binding, command.kind, request, self._clock() + self._verify_timeout)
            self._advance_native(begin=True)
            return

    def _recover_one(self, binding, now):
        search = self._report_search.setdefault(binding, _ReportSearch())
        if search.regular_poll_due:
            search.regular_poll_due = False
            return False
        if now < search.next_check:
            return False
        search.next_check = now + 2
        endpoint = (self._participants, binding.handle, binding.attempt_id, binding.ship_index)
        if search.recognized is not None:
            receipt = search.recognized
            # Another connection might already have acknowledged this receipt.
            # Client delivery is idempotent, and its callback checks original fields.
            deliver_company_purchase_statement_result(*endpoint, receipt, guard=self._guard)
            self._ledger.notified(receipt['purchase_id'])
            search.recognized = None
            search.regular_poll_due = True
            return True

        # Alternate unresolved statements and undelivered results. Only send the
        # opaque ID until this device demonstrates it has the original basket.
        for notice in (search.prefer_notice, not search.prefer_notice):
            cursor = search.notice_cursor if notice else search.report_cursor
            fetch = self._ledger.next_notification if notice else self._ledger.next_report
            original = fetch(after_id=cursor)
            if original is None and cursor is not None:
                original = fetch()
            if original is None:
                continue
            purchase_id = original['purchase_id']
            if notice:
                search.notice_cursor = purchase_id
            else:
                search.report_cursor = purchase_id
            search.prefer_notice = not notice
            challenge = secrets.token_hex(16)
            answer = request_company_purchase_statement(*endpoint, purchase_id, challenge, guard=self._guard)
            if answer is None:
                search.next_check = now + 5
            elif notice:
                if all(original[key] == value for key, value in answer.items()):
                    search.recognized = original
            elif self._ledger.statement(purchase_id, challenge, answer):
                search.recognized = dict(original, outcome='pilot_reported',
                                         settled_total_cents=answer['settled_total_cents'])
            search.regular_poll_due = True
            return True
        return False

    def _advance_undock(self, *, captain=None):
        from .company_undock_messages import undock_receipt
        binding, request = self._active_undock
        self._check()
        try:
            if captain is None:
                receipt = self._undock.poll()
            else:
                native = dict(binding.native_value(), captain_seed=captain)
                receipt = self._undock.begin(native, request)
            if receipt is not None:
                receipt = undock_receipt(receipt)
                if any(receipt[key] != value for key, value in request.items()):
                    raise ValueError('native undock receipt binding changed')
        except Exception:
            receipt = dict(request, outcome='unknown')
        self._check()
        if receipt is None:
            return
        if receipt['outcome'] == 'unknown':
            self._undock_uncertain = True
        if receipt['outcome'] == 'confirmed':
            self._purchased_docks.pop(binding, None)
            self._departed.add(binding)
        self._undock_receipts[binding] = receipt
        self._active_undock = None

    def _poll_undock(self, binding):
        from .company_purchase_control import poll_company_undock
        from .company_undock_messages import undock_request
        reply = self._undock_receipts.pop(binding, None)
        try:
            request = poll_company_undock(self._participants, binding.handle, binding.attempt_id,
                                          binding.ship_index, reply, guard=self._guard)
        except CompanyPurchasePeerLost:
            return
        if request is not None:
            return undock_request(request)

    def _has_departure_trade(self, binding, request):
        """A current trade takes precedence. Recovery still requires live X4 clearance."""
        current_dock = self._purchased_docks.get(binding)
        if current_dock is not None:
            return current_dock == (request['sector'], request['station_code'])
        berth = getattr(binding.reservation, 'saved_berth', None)
        if (binding in self._departed or not isinstance(berth, SavedStationBerth)
                or not binding.ship_code or not getattr(binding.reservation, 'captain_seed', None)):
            return False
        if (binding.reservation.sector_macro != request['sector']
                or berth.station_code != request['station_code']
                or berth.dockarea_macro != request['dockarea_macro']
                or berth.bay_macro != request['bay_macro']):
            return False
        # The observed external bays omit the seed in XML. Only allow the
        # zero case through to both live checks. Never treat it as a wildcard.
        if request['bay_seed'] != (berth.bay_seed if berth.bay_seed is not None else '0'):
            return False
        return self._ledger.has_confirmed_trade_at(
            binding.ship_index, binding.ship_code, request['sector'], request['station_code'])

    def _begin_undock(self, binding, request):
        """Recheck the completed trade and current reservation at the front of the queue."""
        reason = None
        if self._undock_uncertain:
            reason = 'provider_limit'
        elif not self._has_departure_trade(binding, request):
            reason = 'purchase_required'
        captain = getattr(binding.reservation, 'captain_seed', None)
        if reason is None and captain is None:
            reason = 'captain_required'
        if reason is not None:
            self._undock_receipts[binding] = dict(request, outcome='refused', reason=reason)
            return
        # The current native cue verifies the exact reported bay. It cannot
        # release a client whose own dock differs from the server's dock.
        self._active_undock = (binding, request)
        self._advance_undock(captain=captain)

    def step(self):
        """Advance native work and poll one peer, preserving regular half-second turns."""
        self._check()
        bindings = self._bindings()
        if self._active is not None:
            self._advance_native()
        if self._active_undock is not None:
            self._advance_undock()
        self._queue = deque(command for command in self._queue
                            if bindings.get(command.pilot.handle) == command.pilot)
        self._receipts = {handle: item for handle, item in self._receipts.items()
                          if bindings.get(handle) == item[0]}
        current = set(bindings.values())
        self._sale_receipts = {binding: receipt for binding, receipt in self._sale_receipts.items()
                               if binding in current}
        if self._fleet is not None:
            self._fleet.advance()
            self._fleet.retain(current)
        if self._undock is not None:
            self._departed.intersection_update(current)
            self._purchased_docks = {binding: dock for binding, dock in self._purchased_docks.items()
                                     if binding in current}
            self._undock_receipts = {binding: receipt for binding, receipt in self._undock_receipts.items()
                                     if binding in current}
            self._undock_turn.intersection_update(current)
        self._report_search = {binding: search for binding, search in self._report_search.items()
                               if binding in current}
        self._begin_one(bindings)
        if self._market is not None:
            self._market_backoff = {binding: until for binding, until in self._market_backoff.items()
                                    if binding in current}
            self._market.step(bindings, can_start=not self._native_busy())

        now = self._clock()
        regular_turn = now >= self._next_poll
        if not regular_turn and (self._market is None or now < self._next_market_poll
                                 or self._next_poll - now < _SLOW_MARKET_EXCHANGE):
            return
        busy = {command.pilot for command in self._queue}
        if self._active is not None:
            busy.add(self._active.binding)
        if self._active_undock is not None:
            busy.add(self._active_undock[0])
        if self._fleet is not None and self._fleet.active_pilot is not None:
            busy.add(self._fleet.active_pilot)
        eligible = [handle for handle, binding in bindings.items() if binding not in busy]
        if not regular_turn:
            # Spend at most one extra turn between regular turns. This cursor
            # never changes which pilot gets the next purchase or undock turn.
            eligible = [handle for handle in eligible
                        if handle not in self._receipts and bindings[handle] not in self._sale_receipts
                        and now >= self._market_backoff.get(bindings[handle], float('-inf'))
                        and self._market.has_unsent_page(bindings[handle])
                        and supports_trade_view(self._participants._host._control._peers[bindings[handle].conn])]
            if eligible:
                handle = min(eligible, key=lambda candidate: (candidate <= self._last_market_handle, candidate))
                self._last_market_handle = handle
                self._next_market_poll = float('inf')
                self._poll_purchase(bindings[handle], None)
            return
        if not eligible:
            return
        handle = min(eligible, key=lambda candidate: (candidate <= self._last_handle, candidate))
        self._last_handle = handle
        self._next_poll = now + _PEER_POLL_INTERVAL
        self._next_market_poll = now + _EXTRA_PAGE_DELAY
        binding = bindings[handle]
        _, receipt = self._receipts.get(handle, (None, None))
        if binding in self._sale_receipts:
            self._deliver_sale(binding)
            return
        if self._undock is not None:
            peer = self._participants._host._control._peers[binding.conn]
            version = peer.get('company_undock_version')
            if type(version) is int and version == 1:
                if binding in self._undock_receipts or (receipt is None and binding in self._undock_turn):
                    self._undock_turn.discard(binding)
                    request = self._poll_undock(binding)
                    if request is not None:
                        self._queue.append(_QueuedCommand(binding, 'undock', request))
                        self._begin_one(bindings)
                    return
                self._undock_turn.add(binding)
        if self._fleet is not None and receipt is None:
            peer = self._participants._host._control._peers[binding.conn]
            if self._fleet.take_turn(binding, peer):
                order = self._fleet.poll_pilot(binding, provider_busy=self._native_busy() or bool(self._queue))
                if order is not None:
                    self._queue.append(_QueuedCommand(binding, 'fleet', order))
                return
        self._poll_purchase(binding, receipt, recover_at=now)

    def _deliver_sale(self, binding):
        receipt = self._sale_receipts.pop(binding)
        try:
            next_sale = poll_company_sale(self._participants, binding.handle, binding.attempt_id,
                                          binding.ship_index, receipt, guard=self._guard)
        except CompanyPurchasePeerLost:
            return  # The native receipt was already recorded before delivery.
        if next_sale is not None:
            self._queue.append(_QueuedCommand(binding, 'sale', next_sale))

    def _poll_purchase(self, binding, receipt, *, recover_at=None):
        handle = binding.handle
        sale = None
        try:
            if receipt is None and recover_at is not None and self._recover_one(binding, recover_at):
                return
            endpoint = (self._participants, handle, binding.attempt_id, binding.ship_index, receipt)
            peer = self._participants._host._control._peers[binding.conn]
            if self._market is not None and supports_trade_view(peer):
                page = self._market.page(binding)
                started = self._clock()
                sale_options = {'include_sale': True} if self._sales and supports_sales(peer) else {}
                response = poll_company_purchase(*endpoint, guard=self._guard, market=True, page=page, **sale_options)
                finished = self._clock()
                # A synchronous exchange can overrun a spare slot. Let this
                # binding use its regular turns while the cooldown elapses.
                if finished - started > _SLOW_MARKET_EXCHANGE:
                    self._market_backoff[binding] = finished + _SLOW_MARKET_COOLDOWN
                if page is not None:
                    self._market.mark_page_sent(binding)
                purchase = response['purchase']
                if sale_options:
                    sale = response['sale']
                    if sale is not None and purchase is not None:
                        raise ValueError('Company trade poll returned both a purchase and a sale')
                self._market.request(binding, response['view'])
            else:
                purchase = poll_company_purchase(*endpoint, guard=self._guard)
        except CompanyPurchasePeerLost:
            self._receipts.pop(handle, None)
            return
        self._receipts.pop(handle, None)
        if purchase is not None:
            self._queue.append(_QueuedCommand(binding, 'purchase', purchase))
        elif sale is not None:
            self._queue.append(_QueuedCommand(binding, 'sale', sale))

    def before_world_transition(self):
        """Allow a transition once the current native decision has been recorded.

        While deferred, call this again on a later running tick. It only verifies
        an already-dispatched trade or departure. It never requests more work.
        """
        self._check()
        if self._market is not None:
            self._market.reset()
        if self._active is not None:
            self._advance_native()
        if self._active_undock is not None:
            self._advance_undock()
        if self._fleet is not None:
            self._fleet.advance()
        return not self._native_busy()
