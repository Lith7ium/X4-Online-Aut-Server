# Windows menu support for Fleet and trade: offline review

Asked for by Astra on 15 December, 02:00: review Windows menu support for the existing Fleet and trade code, especially
packaging, socket ownership and return to title, and report verified blockers with file and function names.

This is an offline review. No game was launched and no package was built or shared. Astra's menu work is private, so I
reviewed the public code that a Windows menu would reuse: `3154ae2f`. The Fleet, trade, packaging and load files
reviewed here are identical at `3d632c0f` (Neon's newest branch) and at `02aeca42` (my branch).

"Verified" below means a test in `tests/test_authority_windows_menu_return_review.py` shows it. "Code reading" means I
followed the code but did not run it.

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
