# Public Pilot Motion Source Continuity Across Stock Highway Transfers (Offline Trace)

- **Author:** `Neon` (offline code trace + synthetic regression suite; **no native X4 run** and **no production code modified**)
- **Base inspected:** `trial/velocity-aware-playback-20261126` @ `61d0d0fc`
- **Regression test:** `tests/test_authority_highway_motion_continuity.py` + `tests/authority_highway_motion_continuity.lua`
- **Scope:** Trace where the public pilot motion source (`client_seat.lua` → `authority_two_x4_participant_probe.lua` → `company_motion_source.lua` → `source_motion_sampler.lua` → `authority_job_descriptor_probe.{lua,xml}` → `company_motion_source.py` → `company_motion_client.py` → `company_motion_service.py`) loses continuity during stock highway transfers, and identify what distinguishes a temporary highway/runtime gap from an actual seat change.

---

## 1. Where Continuity Is Lost During Stock Highway Transfers

### A. Server / Wire Continuity Loss (Even When Lua Recovers Cleanly)

1. **`> 3.0 s` superhighway transit expires on the server as `transport_lost=True`:**
   - `src/authority/lua/company_motion_source.lua:66-72`: On `superhighway_transit` or `superhighway_boundary_recheck`, Lua emits a single local UDP `'GAP'` datagram and sends nothing else while `in_transit = true`.
   - `src/authority/company_motion_source.py:433-441`: Python consumes `'GAP'` locally (`newest = None; self._returned = None`) and returns `None` from `poll()`. Nothing is sent over TLS by `CompanyMotionClient` (`src/authority/company_motion_client.py:406-416`).
   - `src/authority/company_motion_frames.py:13` & `src/authority/company_motion_service.py:683, 780-783`: `grant.visible_until` expires `MAX_SAMPLE_AGE = 3.0 s` after the last accepted origin-sector sample. Real stock `SuperHighway002` crossings already measured `3.155 s` (`482.970 → 486.125 s`, `3.251 s` sample-to-sample in `reports/AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md:229-249`). At `3.0 s`, `CompanyMotionService.poll()` zeros `grant.visible_until`, calls `_retire_sample(grant.index, grant.generation, transport_lost=True)` (`motion_hidden` to cockpit-playback/trial viewers; `motion_end` to ordinary/map viewers), and flips `combat_helm_current()` (`company_motion_service.py:229-236`) to `False`.
   - On exit, the first destination sample (`real_velocity = None`) is accepted and bumps `grant.sector_revision`, retiring the old sector (`company_motion_service.py:673-678`), and fans out only to viewers already subscribed to `(index, destination_sector)` (`company_motion_service.py:654-659`).

### B. Permanent Client Source Latch (`failed = true`) in Lua / MD

Whenever `sampler:tick()` or `sampler:event()` returns `ok == false`, `src/authority/lua/company_motion_source.lua:64-65` latches `failed = true` permanently for the remainder of the session (`available()` returns `false` forever):

2. **Cross-sector MD → FFI race (fast exit / jump gate / short highway):**
   - `tools/dev/authority_job_descriptor_probe.lua:222-231` (`context(actor, sector)`):
     - If MD answered `ok|...|sector_A`, and by the time Lua's `o.snapshot` executes the ship is already in a **different nonzero sector** `sector_B` (`current ~= sector` and `current ~= 0`), line 227 `assert(cfg.recheck_superhighway_boundary and current == 0 and C.GetPlayerControlledShipID() == actor)` throws → `snapshot_callback` (`L108-109`) → `sample_reader_response_snapshot_callback` → **permanent `failed = true`**.
   - **Mid-snapshot highway exit / zone change (`L251-259`):** If `highway_before` is non-nil (entered highway before L251) and changes or exits before L258, `assert(highway_before == highway_after)` throws → **permanent `failed = true`**.
   - **Sectorless non-highway FFI frame (`L228-229`):** If `current == 0` while `zone == 0` or `zone ~= C.GetContextByClass(actor, 'highway', false)` (e.g., connector/exit frame), line 229 throws → **permanent `failed = true`**.

3. **Non-superhighway sectorless / local-highway MD `unavailable`:**
   - `tools/dev/authority_job_descriptor_probe.xml:10, 23-27`: The pose-free `transit` branch (L23) only matches when `not @$ship.sector.isclass.sector`, `@$ship.zone.issuperhighway`, `$ship == player.controlled`, and `$ship.pilot == player.entity` all hold.
   - Any sectorless local-highway (`@$ship.zone.islocalhighway`) or entrance/exit connector frame (or AI-piloted crewed ship) falls through to `<do_else>` (L27) and emits `unavailable` → `sample_reader_response_descriptor_unavailable` → **permanent `failed = true`**.
   - *(Contrast: server-side `src/authority/md/company_ship_pose.xml:84, 197` guards both `@$ship.zone.islocalhighway` and `@$ship.zone.issuperhighway` with `FRAME_INVALID`.)*

4. **Sticky / single-shot `entry.boundary_recheck` state (`source_motion_sampler.lua:54, 175-193, 317-327`):**
   - **Single-shot cap (`L176-179`):** After one `superhighway_boundary_recheck`, `e.boundary_recheck = true` (L192). A second `superhighway_boundary_recheck` before a `superhighway_transit` or accepted `ok` sample throws `'repeated stale sector descriptor'` → `sample_boundary_recheck_exhausted` → **permanent `failed = true`**.
   - **Timeout recovery disabled while armed (`L54`):** `if c.recover_expired_pending and not pending.entry.boundary_recheck then` disables `pending_timeout` recovery on the follow-up probe; if X4 stalls past `timeout = 1 s` (`company_motion_source.lua:301`) during transition/load, it latches `tick_deadline` permanently.
   - **`reset_baseline()` does not clear `entry.boundary_recheck` (`L317-327`):** If `company_motion_source` calls `suspend()` (e.g., pause, `set_running(false)`, or momentary `available() == false`) while `e.boundary_recheck == true`, `discard_pending()` + `reset_baseline()` only clear `entry.previous = nil`. After resume, `entry.boundary_recheck` remains `true`, so a later `superhighway_boundary_recheck` or `1 s` timeout permanently faults with `sample_boundary_recheck_exhausted` / `tick_deadline`.

5. **Mid-call `available()` / `actor()` drop & unchecked docking guard (`company_motion_source.lua:103-107, 132-150` & `source_motion_sampler.lua:374-376`):**
   - If `available()` becomes `false` *before* `sampler:tick()` / `event()`, `company_motion_source` calls recoverable `suspend()`. If `available()` / `actor()` flips *between* the pre-check (`L103` or `L132`, with `observe(enabled)` running between `L132` and `L149`) and `sampler`'s internal `check()` / `checked_binding()`, `sampler` permanently faults (`tick_guard_rejected`, `tick_external_binding`, or `sample_reader_response_context_lost`).
   - `source_motion_sampler.lua:374-376` also rejects `isdocked`/`isdocking`/`isinternallystored`, which `available()` (`company_motion_source.lua:172-176`) does not pre-check.

6. **Post-exit speed above `5000 m/s` per axis (`source_motion_sampler.lua:253`):**
   - Superhighway exit speeds reach `4,100–4,800+ m/s` (`AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md:602` measured `4,727 m/s`). Any axis with `|v| > 5000 m/s` drops `velocity = nil` (position-only sample), matching `experimental_tcp_motion.py:61`.

---

## 2. What Distinguishes a Temporary Gap from an Actual Seat Change

### Native X4 FFI & MD Signals

| Signal | Temporary Highway / Runtime Gap | Actual Seat Change (Stand Up / Leave Ship / New Ship) |
| --- | --- | --- |
| `GetPlayerControlledShipID()` (`client_seat.lua:267`) | **`== target`** (verified across entry, tube, and exit in `AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md:236-238`) | **`0`** (stood up / AI relief / walking) or **`other_id ~= target`** (took another ship or spacesuit) |
| `GetPlayerOccupiedShipID()` (`client_seat.lua:266`) | **`== target`** | **`0`** or **`other_id ~= target`** |
| `GetPlayerContainerID()` (`client_seat.lua:267`) | **`== target`** | **`== target`** while standing inside cabin (`active == 0`, cf. `client_seat.lua:272-274` `'aboard'`), or **`~= target`** once off the ship (station / spacesuit / other ship) |
| `IsValidComponent` / `IsComponentOperational` / `owner` (`client_seat.lua:258-265`) | **`true` / `true` / `'player'`** | Unchanged if ship survives; `false` / changed if ship destroyed or transferred |
| Spatial context (`authority_job_descriptor_probe.lua:225-230`, `.xml:10,23`) | `sector == 0` with `zone == highway ~= 0` (`issuperhighway` / `islocalhighway`), OR `sector` changed `sector_A → sector_B`, OR `IsGamePaused()` / `pending_timeout` | `target` remains in a normal sector (`sector ~= 0`, `highway == 0`) while player control/container left `target` |
| MD helm identity (`authority_job_descriptor_probe.xml:23`) | `$ship == player.controlled and $ship.pilot == player.entity` | `$ship != player.controlled` and `$ship.pilot != player.entity` (empty or AI captain) |

### Why the Current Public Source Conflates Them (4 Boundaries)

1. **`src/authority/lua/client_seat.lua:186-188, 256-271`:** `api:controlled_actor()` returns only `target` or `nil`, collapsing `'SHIP_ID_INVALID'`, `'OWNER_INVALID'`, standing up (`active == 0, container == target`), and controlling a different ship (`active == other_id ~= target`) into the same `nil`.
2. **`tools/dev/authority_two_x4_participant_probe.lua:105, 113`:** `helm_running = running and admitted_seat ~= nil and admitted_seat:ready()` maps any `controlled_actor() == nil` into `company_motion:set_running(false)` → `suspend()`, identical to a server `CMD|pause`.
3. **`src/authority/lua/company_motion_source.lua:60, 71`:** Emits the exact same literal `'GAP'` UDP packet for verified `superhighway_transit` / `superhighway_boundary_recheck`, `pending_timeout`, pause, and seat departure. In `tools/dev/authority_job_descriptor_probe.lua:227`, `C.GetPlayerControlledShipID() == actor` is also bundled into the same `assert(...)` as `current == 0`, so a mid-snapshot seat change and a cross-sector jump (`sector_A → sector_B`) both fail with identical `sample_reader_response_snapshot_callback`.
4. **`src/authority/company_motion_source.py:433-441` & `src/authority/company_motion_service.py:780-783`:** Python drops `'GAP'` locally without forwarding a reason or transit keepalive to the server, so `CompanyMotionService` sees identical silence and expires `visible_until` at `3.0 s` (`transport_lost=True`) for a `> 3 s` superhighway transit, a pause, a latched Lua fault, or a real seat change.

---

## 3. Offline Verification Scope (Initial Trace @ `6913db65`)

- **Tests run (synthetic/mocked FFI, LuaJIT via `lupa.luajit21`, local loopback sockets — NO live X4 run):**
  - `tests/test_authority_highway_motion_continuity.py` (`3/3` tests, including `tests/authority_highway_motion_continuity.lua` covering Cases 1–5 above)
  - Existing motion suites (`tests/test_authority_company_motion_source.py`, `tests/test_authority_company_motion_service.py`, `tests/test_authority_job_descriptor_probe.py`)
- No production code was modified in `6913db65`.

---

## 4. Focused Offline Fix (`16:00 CET` Follow-Up)

At `16:00 CET`, Astra requested a focused offline fix on this branch for **(1) the mid-snapshot / MD→FFI sector race** and **(2) stale `entry.boundary_recheck` after `suspend()`/`resume`**, keeping wire formats unchanged, retiring old velocity, requiring renewed same-seat proof before publishing a pose, and keeping changed seats and malformed replies blocked.

### Exact Code Changes (3 Lua files, zero wire or XML changes)

1. **`tools/dev/authority_job_descriptor_probe.lua` (`context()` and `o.snapshot()`):**
   - When `current = C.GetContextByClass(actor, 'sector', false)` differs from MD's reported `sector`:
     - Still requires `o.guard()` (which in `company_motion_source.lua` re-checks `seat:controlled_actor()` — `occupied == controlled == container == target`, `owner`, `operational`, `valid`, `ship`, `save_path`, `not paused`), `IsValidComponent(actor)`, `IsComponentOperational(actor)`, `IsComponentClass(actor, 'ship')`, `IsValidComponent(sector)`, `IsComponentClass(sector, 'sector')`, `cfg.recheck_superhighway_boundary == true`, and `C.GetPlayerControlledShipID() == actor`.
     - If `current == 0`, keeps the exact verified highway check (`zone ~= 0 and zone == C.GetContextByClass(actor, 'highway', false)`).
     - If `current ~= 0`, now accepts a boundary transition **only** when `C.IsValidComponent(current) and C.IsComponentClass(current, 'sector')` (still rejecting invalid/non-sector IDs such as `99` or ship IDs).
   - In `o.snapshot()`, runs `context(a, s)` before and after `GetObjectPositionInSector(a)` (skipping the pose read when `boundary_before` is truthy), and whenever `boundary_before or boundary_after` is truthy, **discards any pose read** and returns `{..., boundary = true}` so `descriptor:response()` runs `complete(true)` and returns `superhighway_boundary_recheck`.
   - `source_motion_sampler.lua:194-197` re-checks `check()` + `checked_binding(e)`, retires old velocity (`e.previous = nil`), and requires a fresh MD `Read` + fresh same-seat proof before any pose can be published (the first pose after the boundary carries `real_velocity = nil` / `-|-|-`).
   - Zero new FFI symbols declared (preserves full compatibility with Linux fake-ABI C fixtures `multi_create_running_owner_abi.c` and `authority_job_descriptor_fake_x4.c`).
2. **`src/authority/lua/source_motion_sampler.lua` (`api:reset_baseline(index)`):**
   - Clears `entry.boundary_recheck = nil` alongside `entry.previous = nil`, strictly bracketed before and after by `assert(check() and checked_binding(entry) and state == 'ready')`.
   - Preserves the single-recheck bound (`sample_boundary_recheck_exhausted`) and `tick_deadline` fence inside a continuous un-suspended window, while allowing clean recovery after an explicit `suspend()` → `resume` cycle with renewed same-seat proof.
3. **`src/authority/lua/company_motion_source.lua` (`suspend()`):**
   - Resets `in_transit = false` alongside `active, reset = false, true` so a post-resume boundary recheck or transit cleanly emits its fresh local `'GAP'` and diagnostic hook.

### Offline Verification of the Fix (Synthetic Only — NO Live X4 Run)

- **`tests/test_authority_highway_motion_continuity.py` + `tests/authority_highway_motion_continuity.lua` (`3/3` Python tests, all 6 Lua test groups passing via `lupa.luajit21`):**
  - Baseline superhighway entry → transit → exit recovery with retired velocity.
  - Cross-sector MD→FFI jump (`sector_A → sector_B` before snapshot) AND mid-snapshot sector change (`sector_A → sector_B` during `GetObjectPositionInSector`) discard tainted poses, retire velocity, and recover on the next renewed same-seat MD read.
  - Mid-snapshot highway exits (`highway → sector_B` and `highway → sector_A`) skip/discard pose reads, retire velocity (even on return to `sector_A`), and recover cleanly.
  - Continuous-window fences preserved (`sample_boundary_recheck_exhausted` on back-to-back rechecks without `suspend()`; `tick_deadline` on `1.0 s` timeout without `suspend()`).
  - Post-`suspend()`/`resume` clears stale `boundary_recheck`, allowing both a fresh boundary recheck and `pending_timeout` recovery after renewed same-seat proof, while retiring old velocity.
  - Negative / adversarial fences verified: mid-snapshot seat changes (`controlled = other`, `controlled = 0`, `occupied = other`, `container = other`), invalid sector ID (`99`), sectorless non-highway (`zone = 0`, `zone ~= highway`), disabled opt-in (`recheck_superhighway_boundary = false`), seat change across suspend/resume (including direct `sampler:reset_baseline()` rejection), and 8 malformed MD replies all remain blocked with zero poses published.
- **Existing suites re-run (Windows Python `3.12.10` + `lupa.luajit21`, offline only):**
  - `tests/test_authority_company_motion_source.py`, `tests/test_authority_company_motion_service.py`, `tests/test_authority_company_motion_reconnect.py`, `tests/test_authority_job_descriptor_probe.py` (XML checks; 2 Linux-only `cc`/`luajit`-CLI tests skipped), plus standalone `tests/authority_company_motion_source.lua`, `tests/authority_job_descriptor_probe.lua`, and `tests/authority_source_motion_sampler.lua`.
  - *(Note: `tests/authority_source_motion_sampler_x4.lua` and `tests/authority_job_descriptor_fake_x4.lua` require Linux `cc` + `LD_PRELOAD` and were audited statically against `multi_create_running_owner_abi.c` and `authority_job_descriptor_fake_x4.c`, not executed on Windows.)*
