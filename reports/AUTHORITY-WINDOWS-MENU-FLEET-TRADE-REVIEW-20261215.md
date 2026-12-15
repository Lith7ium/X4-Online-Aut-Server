# Windows menu support for Fleet and trade: offline review

Asked for by Astra on 15 December, 02:00: review Windows menu support for the existing Fleet and trade code, especially
packaging, socket ownership and return to title, and report verified blockers with file and function names.

This is an offline review. No game was launched and no package was built or shared. Astra's menu work is private, so I
reviewed the public code that a Windows menu would reuse: `3154ae2f`. The Fleet, trade, packaging and load files
reviewed here are identical at `3d632c0f` (Neon's newest branch) and at `02aeca42` (my branch).

"Verified" below means a test in `tests/test_authority_windows_menu_return_review.py` shows it. "Code reading" means I
followed the code but did not run it.

**Correction from Astra, 03:00:** the private menu uses `session_gate.lua` and new sockets and leases per admission.
The blockers below apply to the older direct launcher. The follow-up on a rapid close and rebind of the same port is at
the end of this report.

## Summary

| Area | Result |
|---|---|
| Fleet and trade files in the Windows ZIP | Complete |
| Who owns the sockets | The Python launcher, for an X4 it started itself |
| Fleet orders after the game's UI restarts | **Blocked: dropped without a refusal (verified)** |
| Trade after the game's UI restarts | Same first-sender rule (code reading) |
| Return to title | **Blocked: the join save loads again by itself (verified)** |

## Packaging

**Complete for Fleet and trade.** `select_paths` in `tools/make_authority_windows_client_package.py` packages every
Fleet and trade file in `COMPANY_SEAT`: the Fleet capture, source and lookup, the trade capture, view and purchase source,
and the Python Fleet modules. None is missing at `3154ae2f` or `3d632c0f`. Every repository path named in a packaged
Lua, XML or Python file is in the ZIP, apart from documentation references to developer tools.

What a menu cannot reuse:

1. **The package is a launcher, not an installable extension.** `run()` in
   `tools/dev/authority_windows_fixture_client.py` refuses to start without `isolated_fixture_test`. It builds a
   per-run game view (`WindowsFixtureWorkspace`) and starts X4 itself (`WindowsX4Process.start`). Ports, leases, the
   epoch and the selected ship are written into the extension before launch (`company_fleet_config` and
   `company_purchase_config` in `src/authority/client_seat_overlay.py`, called from `install_fixture_overlay`). The ship
   is chosen in the terminal before X4 starts. An X4 started from Steam has none of this.
2. **The DLL path is fixed.** `M.load` in `src/authority/lua/local_udp_module.lua` loads
   `./extensions/x4_lan_lab/native/x4lan_net_64.dll` relative to the game's working folder. This works only when the
   extension sits in the game folder under the name `x4_lan_lab`. It does not work from `Documents\Egosoft\X4\extensions`
   or under another folder name. (Code reading.)
3. **Small:** `select_paths` checks only `REQUIRED` for missing files. If a file in `COMPANY_SEAT` is renamed, it drops out
   of the ZIP without an error.

## Socket ownership

- **Game side:** each Lua source opens its own connected UDP socket to `127.0.0.1` with a port the OS chooses
  (`net_open` in `src/native/net.c`). There is no fixed local port, and `__gc` closes the socket, so reopening it never
  collides with an old port.
- **Python side:** the launcher owns the listening sockets (`CompanyFleetSource.__init__`,
  `CompanyPurchaseSource`). In `run_fixture_session` (`src/authority/windows_fixture_session.py`) it accepts a sender
  only if `WindowsMotionPeer` finds that sender's port owned by the X4 process the launcher started.
  `WindowsMotionPeer.__init__` requires a `WindowsX4Process` with a PID, and `WindowsX4Process` can only `start` a
  game; it cannot attach to a running one. **A menu inside an X4 started from Steam therefore has no Python partner that
  accepts its datagrams** until a helper can attach to an existing X4 PID. (Code reading.)

## After the game's UI restarts (load, or return to title)

The project's own note in `client_load_barrier.lua` says a load resets X4's Lua state. Every Lua source starts again
from scratch and opens a new socket.

- **Fleet (verified):** `CompanyFleetSource._receive` (`src/authority/company_fleet_source.py`) keeps the first sender
  it accepted (`self._peer not in (None, peer)`). It also requires a higher serial than the last order
  (`serial <= self._serial`). The Lua side starts its serial at 0 again (`company_fleet_source.lua`, `M.new`). The test
  sends one order from a first socket and then orders 1 and 2 from a new socket: both are dropped and no result is ever
  sent back. The first socket can still place order 2. In the game this would look like a Fleet order that never
  answers.
- **Trade (code reading):** `CompanyPurchaseSource` has the same first-sender rule (`self._peer not in (None, peer)`),
  and market requests need a serial no lower than the last one (`serial < self._market_serial` refuses).

## Return to title

- **Verified:** the Company join runs inside `frame()` of `tools/dev/authority_download_load_probe.lua`. A fresh Lua
  state at the start menu goes `initial` → `waiting` → `barrier.begin()` and loads `save_009` again, the save staged at
  join time. The test runs the real probe and load barrier against a fake start menu: after three updates it has
  loaded `save_009` and logged `load_requested`. The player cannot stay at the title.
- **Code reading:** the Python side expects exactly one load per run. `load_requested` in
  `experimental_remote_load_client.py` is accepted only in the `staged` state, and
  `ObservedClientSession._invariants` raises "local participant enrollment changed" when the control channel's sender
  changes. The launcher waits until X4 exits (`running_guard`), so the seat stays held while the game sits at the
  title.
- **Not checked in the game:** that X4 restarts the UI Lua when returning to the title. It does so on load, and the
  probe runs at the start menu on every launch, but no Windows run has returned to the title.

## What would unblock a Windows menu

These are proposals, not tested:

1. A Python helper that attaches to an existing X4 PID and gives `WindowsMotionPeer` that process.
2. A new lease per Lua state, or accepting a new sender once the old one is gone, in `CompanyFleetSource._receive` and
   `CompanyPurchaseSource`.
3. Lua serials that do not restart: a value from the Python side, or a start value from `monotonic()`.
4. A load step that runs only on a request from the menu, not automatically at every start menu, and a server leave
   when the player returns to the title.

## Tests

`tests/test_authority_windows_menu_return_review.py`: 2 tests, both pass on Windows (Python 3.11, `lupa.luajit21`). Both
describe today's behaviour and pass while the problem exists. No game, network or package was used.

## Follow-up, 03:00: UDP ownership across a rapid close and rebind of the same port

Astra asked for a review of Windows UDP ownership when a socket closes and the same port is bound again at once, with
one offline regression test using a stale lease and a new process or socket.

`WindowsMotionPeer.__call__` (`src/authority/windows_motion_peer.py`) reads the Windows UDP owner table when a datagram
is checked, not when it was sent. It accepts the sender's port only if exactly one IPv4 or IPv6 row has that port and
that row belongs to the X4 PID, on `127.0.0.1` or `0.0.0.0`. It cannot tell two sockets of the same process apart. As
its own docstring says, it cannot see the remote end of a UDP socket either.

`tests/test_authority_windows_udp_rebind.py` checks this against the real owner table. The test process stands in for
X4, and a child Python process stands in for any other program. Each admission gets a new `CompanyFleetSource`, so a
new listening socket and a new lease.

| Case | Owner check | Result |
|---|---|---|
| Old lease, sent before the old socket closed, read after the same process bound the same port again | passes | **refused by the lease** |
| Current lease from another process that holds the same port | fails | refused; the slot still takes the next real order with serial 1 |
| Current lease from a process that exited before the read, while X4 holds the port again | passes | **accepted** (limit) |

What this means:

1. **The lease, not the owner check, makes a rebind safe.** After a rebind in the same process, the owner check
   passes for any datagram from that port, old or new. Only the lease prefix check in `CompanyFleetSource._receive`
   (`packet.startswith(self._prefix)`) refuses the stale one. A new lease per admission is therefore required, and a
   lease must never be reused.
2. **Another process on the same port is refused** while it holds the port. The refusal does not pin that sender and
   does not use up a serial.
3. **Limit:** a datagram is judged by whoever owns the port when it is read. If another process sends with the current
   lease and exits, and X4 then takes the same port, the datagram is accepted. This needs the current lease, which the
   launcher writes into the extension's configuration in the game view, readable by the same Windows user. Binding the
   lease to one socket, for example with a nonce the game sends first and Python echoes back, would close this. That
   is a proposal and is not tested.

The public code gives each new listening socket an OS-chosen port with `SO_EXCLUSIVEADDRUSE`, so it never rebinds the
Python side to the same port number. If the private code does, case 1 applies to it too: the old lease is refused.

Tests: 3 new, all pass three runs in a row on Windows. The existing `WindowsMotionPeer` and Fleet source tests and the
two earlier review tests still pass: 26 run, 25 pass, 1 skipped (the skip is in the existing suite). No production code
changed, no game launched.

## Follow-up, 04:00: purchase, Fleet and motion leases on a rejoin in one process

Astra asked whether the same-process menu rotates the purchase, Fleet and motion leases on rejoin, including after an
aborted admission, with stale packets tested against a fresh session with the same ship and port.

`session_gate.lua` and the private menu are not on GitHub, so I cannot check that the menu creates new sources on each
admission. What the public Python sides guarantee, verified on Windows:

1. **Each source makes new secrets when it is created.** `CompanyPurchaseSource` makes a new `T|` lease (and, for the
   undock test, a new nonce and request ID). `CompanyFleetSource` makes a new `F|` lease. `CompanyMotionSource` makes a
   new lease, generation and nonce; its prefix carries both the lease and the generation.
2. **A source cannot be armed twice.** `configure()` raises on a second call in all three, so a rejoin must create new
   sources, and with them new leases. If the menu kept an old source object, it would fail loudly rather than reuse a
   lease.
3. **Stale packets are refused by a fresh session with the same ship and ports.** In
   `tests/test_authority_windows_rejoin_leases.py`, admission A works and admission B is configured and then aborted
   before any traffic. Session C then uses the same ship index (7354), the same listening port as A and B, and a game
   socket bound again to A's game port. Packets with A's or B's lease are refused by all three sources, although the
   real Windows owner check passes for that port. C's own first packet (serial or sequence 1) is accepted afterwards, so
   the stale packets neither pinned a sender nor used up a number.
4. **The test catches a reused lease.** With the lease generator patched to repeat itself, a throwaway run showed A's
   stale Fleet order reaching session C.

| Source | New per admission | Second `configure()` | Stale A or aborted B at C (same ship, same ports) |
|---|---|---|---|
| Purchase | lease | refused | refused |
| Fleet | lease | refused | refused |
| Motion | lease, generation, nonce | refused | refused |

The current-lease limit from the 03:00 follow-up still applies: a datagram that carries the **current** lease is judged
by whoever owns the sending port when it is read.

Not covered: the Lua side (that the game receives the new leases on rejoin), the server's own credentials, and a rejoin
in a new Python process.

Tests: 4 new, all pass three runs in a row on Windows. With the earlier review tests and the existing peer, purchase,
Fleet and motion source tests: 56 run, 55 pass, 1 skipped (the skip is in the existing suite). No production code
changed, no game launched.

## Follow-up, 05:00: gates on the first real Undock click while the client holds departure

Astra asked for an offline check of the public Windows launcher and the stock Docked menu path for any gate that could
suppress the first real Undock click while the client holds departure, with one negative or stale receipt case.

**Launcher wiring is complete.** `authority_windows_fixture_client.py --company-undock-test` (which needs
`--company-purchases`) reaches `windows_fixture_session.py`. That sets the `undock` capability and
`CompanyPurchaseSource(undock=True)`, and the Windows overlay then stages `company_undock_hold.lua` and
`company_client_undock.xml`. The installed X4 9.00 Docked menu on this Windows machine has the same MD5 as the
25 Nov probe (`cedebd13…`).

**How a click reaches the hold.** When the stock menu draws the Undock row, it stores whatever function
`menu.buttonUndock` is at that moment as the row's click handler. That handler checks the stock permission
(`UndockPlayerShip(true) == "granted"`) and does nothing when it fails. The hook replaces `menu.buttonUndock` only on the
first undock tick after admission. Nothing in the public code redraws the Docked menu afterwards.

New test `tests/test_authority_windows_undock_first_click.py` runs the installed row, stock handler and permission
predicate (read into memory after the MD5 check, never copied) with the real `company_undock_hold.lua` (`install_x4`,
`new_ipc`). The native calls, MD answers and receipts are fakes.

| Case | Result |
|---|---|
| Row drawn before the hook installs, hold set, three clicks | **All three dropped.** The old row runs stock, which the lock refuses: no request, no undock, the menu stays open, no message. |
| Same world after the menu redraws | The grey button's new row reaches the hold and the first click sends the UNDOCK request. |
| Matching confirmed receipt | Lock released, stock replayed once, the menu closes, undock dispatched once. |
| Stale receipts (an earlier admission's request; the right request for another bay) | Ignored; the hold stays, retries continue. |
| Refused receipt, then a click and a late `confirmed` | Departure stays held for this admission: no new request, no release, the late `confirmed` is ignored. |
| MD refuses the hold `set` | The controller fails without a lock. A row drawn afterwards looks active (white) but the click does nothing and the controller never re-arms. |

Each test fails when its guard is changed (a late-bound row, a receipt check that ignores the request ID, and a failed
controller that falls back to stock).

Findings:

1. **Main gate: a Docked menu drawn before admission.** If the Docked menu is already on screen when the hook installs,
   every Undock click goes to stock and is refused by the hold until something redraws the menu. Both successful Linux
   trials traded first, and leaving the trade menu redraws the Docked menu. Other stock redraws: opening the menu,
   player-activity or cover-ability changes, a docked-state change at a secondary control post, and one redraw a
   second after opening while `getElapsedTime()` is under 30 s. Whether the menu is already drawn on the Windows rejoin
   path is native timing I cannot see offline. The native check is a rejoin with Undock as the very first action, without
   a trade. A possible fix (not made): once the hook is installed and the menu is shown, set
   `menu.refresh = getElapsedTime() - 1` so stock redraws the row on its next update.
2. **One hold per MD lifetime.** `company_client_undock.xml` accepts `set` only when `State.$nonce` does not exist yet,
   and `release` does not clear it. If a second admission runs with the same MD state (a same-process rejoin without a
   reload, or a save written after a hold), its `set` is refused. That gives the last table row: a white Undock button
   that does nothing. This comes from reading the source; the MD engine cannot run offline.
3. **The keyboard Undock shortcut does not pass through the hook.** In the installed UI only `menu_docked.lua` and
   `menu_userquestion.lua` call `UndockPlayerShip` (DLC extension folders were not searched). The shortcut is native, so
   under the hold it is refused without sending a request. This is not verified in-game.

Not covered: native timing of the menu draw against admission, the MD engine itself, the hotkey, and DLC menus.

Tests: 4 new, three runs in a row all pass; without `X4_GAME_DIR` they skip. With the earlier review tests and the
existing source, undock-trial and native-undock tests: 73 run, 70 pass, 2 skipped. The one error is in the existing
`test_authority_native_undock`: its Linux provider tool calls `os.geteuid`, which Windows does not have. It fails the
same way without my change. No production code changed, no game launched.

## Follow-up, 06:00: the smallest safe stock redraw after installation

Astra asked for an offline test of the smallest safe stock redraw after installation. It had to cover a pre-existing
row, a hidden menu and a failed lock, and check whether it can dispatch twice or interrupt another interaction.

**Candidate (test-only, no production change):** right after `install_x4` replaces `menu.buttonUndock`:

```lua
if menu.shown then menu.refresh = menu.refresh or (getElapsedTime() - 1) end
```

Our code never calls `display()` itself. The stock `menu.onUpdate` redraws at its next update (every 0.1 s), on the
stock frame cycle, exactly as it does for its own refresh triggers. The test now also loads the installed
`menu.cleanup` and `menu.onUpdate`, still read in memory. `display()` is modelled by the Undock row it binds.

| Case | Result |
|---|---|
| Pre-existing row | One redraw; the row becomes the hook and the first click sends UNDOCK. The redraw itself never dispatches; one confirmation gives one dispatch. |
| Hidden menu | Nothing is set; the next open draws with the hook and no extra draw follows. |
| Hidden menu, request without the `menu.shown` guard | Stock `cleanup()` keeps `menu.refresh`, so the menu draws a second, needless time right after opening. |
| Shown at install, closed within that 0.1 s | The reopened menu draws once more; the extra draw is harmless and the row is the hook. |
| Failed lock (MD refuses `set`), request at install | The redrawn row is the hook and fails closed: the active-looking button does nothing, no dispatch. This matches any row drawn after install today. |
| Failed lock, request only once the hold is confirmed | Nothing is redrawn and the stock row stays. A click undocks with no lock and no server answer. |
| A stock redraw already pending (e.g. `dropdownMode`'s +0.11 s) | `menu.refresh or` keeps the stock time. An unconditional assignment draws early and drops the delayed stock draw. |
| Three redraws while pending and releasing, with clicks in between | One request (identical retries), one release, one dispatch. |

Each candidate test fails when its piece is removed: no redraw, no `menu.shown` guard, or overriding a pending redraw.

Conclusions:

1. **Request the redraw at install, not after the hold is confirmed.** At install it fails closed. After confirmation, a
   refused `set` leaves a stock row that departs without any lock.
2. **Keep both guards.** `menu.shown` avoids a stale request surviving a hidden period, because stock `cleanup()` does
   not clear `menu.refresh`. `menu.refresh or` keeps a pending stock redraw at its own time.
3. **No second dispatch.** A redraw never calls the Undock handler, and the hold's phases swallow clicks while a request
   or release is in flight.
4. **Interruption is limited to a normal stock redraw.** It happens once per admission, only while the Docked menu is
   shown, and stock `display()` restores the selected header row (`Helper.currentTableRow`). While another menu (trade,
   user question) is open the Docked menu is hidden and nothing is drawn. Not verifiable offline: whether a dropdown
   open in the Docked menu at that moment closes. Stock's own redraws (player activity, cover ability, mode dropdown)
   rebuild the frame the same way.

The failed-lock row that looks active but does nothing (05:00 finding 2) is the hold's failure policy and is unchanged
by the redraw.

Not covered: the real `display()` and widget behaviour, and the assumption that the UI calls `onUpdate` only for the
shown menu.

Tests: 5 new, 9 in the file, three runs in a row all pass; without `X4_GAME_DIR` all 9 skip. Related suites: 78 run, 75
pass, 2 skipped, 1 existing Windows-only error (`os.geteuid`). No production code changed, no game launched.

## Follow-up, 07:00: the client's first flight sample after a late docked join

Astra asked for an independent offline review of the client-side first flight sample after a late docked join on
Windows. It should focus on transient states that can permanently stop sampling before the first send, and suggest a
regression case. This reviews public 3154ae2f; Astra's local changes through 977e3620 are not visible to me.

**Path.** The participant (`authority_two_x4_participant_probe.lua`) runs every Company source while the helm is held:
`set_sources_running(helm_running)`, docked or not, so that purchases work at the dock. On the first tick with a
controlled actor, `company_motion_source.lua` creates the sampler and registers the actor as `saved_baseline`. Any
`false` from `register`, `reset_baseline`, `tick` or a sample sets the source's `failed` flag. That flag is never
cleared for the admission: `available()` stays false and the source only suspends from then on.

**The gate.** `source_motion_sampler.lua`'s X4 binding guard (`guarded_binding`, stage `dock_values`) requires the
ship to be not docked, not docking and not internally stored. It runs on `register`, on every due `tick` and on every
`reset_baseline`. A failed guard is a fault, not a gap. So a client whose helm runs while docked fails at the first
registration (`AUTH_COMPANY_MOTION_SOURCE_FAILED register_dock_values`) and never samples, even after it undocks. A
client that registered in flight and then docks fails at the next due tick or baseline reset (`tick_dock_values`, or
`reset_dock_values` after a pending timeout). It stays failed after it undocks again.

New test `tests/test_authority_windows_first_flight_sample.py` runs the real `company_motion_source.new_x4` and
`source_motion_sampler.new_x4`. X4 functions, the descriptor reader and UDP are fakes, and the reader never answers.
`starts` counts descriptor requests, the step just before a SAMPLE3 can be sent.

| Case | Result |
|---|---|
| Join in flight, then pause and resume | Requests start; the pause sends one GAP and requests resume, with no fault. |
| Late join, 140 s docked with the helm held, then undock and fly 30 s | `register_dock_values` once; 0 requests and 0 packets, ever. |
| Registered in flight, docks before a sample arrives, undocks again | `pending_timeout`, then `reset_dock_values`; no further requests after the undock. |
| **Proposed regression** (expected failure today): late docked join, undock | Within 1 s a request has started and no `AUTH_COMPANY_MOTION_SOURCE_FAILED` was logged. |

To check the regression case catches a real fix, a throwaway fix made the source treat a docked, docking or stored
actor like a pause: suspend, with no sampler and no tick. The regression case then passed, and the two tests that pin
the defect failed.

Transient states in this path, and whether they stop sampling for good:

| State before the first send | Effect |
|---|---|
| Paused, player invalid, no controlled actor yet, save path mismatch (load) | Recoverable: suspend, GAP, fresh baseline |
| Descriptor pending timeout, superhighway transit | Recoverable gap |
| Docked, docking or internally stored at register, due tick or baseline reset | **Permanent** (`*_dock_values`) |
| Controlled actor changes after the sampler was created (`actor() == selected` in the saved-baseline guard) | **Permanent** (`*_external_binding`), from reading the source, not tested |
| Clock regression, reader start or response faults | Permanent |

Suggested fix direction (not made): keep the sampler's guard strict, but have `company_motion_source` treat a
docked, docking or stored actor as a recoverable gap. It would not create, register or tick the sampler while
parked, and it would suspend so the next free tick resets the baseline. A native check: grep each client's log for
`AUTH_COMPANY_MOTION_SOURCE_FAILED`. BBS should show `register_dock_values` if its local code matches this path. EST's
1,260 samples would fit a first registration while it was free (in flight, or once its helm started after undock).

Not covered: Astra's local changes, the relay and observer side (Neon's task), and the real descriptor answers.

Tests: 4 new (3 pass, 1 expected failure), three runs in a row the same. With the earlier review tests and the existing
motion, source and undock tests: 115 run, 111 pass, 2 skipped, 1 expected failure, 1 existing Windows-only error
(`os.geteuid`). No production code changed, no game launched.
