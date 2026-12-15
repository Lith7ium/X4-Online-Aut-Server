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

---

## 5. Combined Suspend/Resume + Valid Sector Change + Stale Late MD Reply Verification (`17:00 CET` Follow-Up)

At `17:00 CET`, Astra asked Neon to independently test one combined **suspend/resume + valid sector change + stale late MD reply** sequence on `work/neon-highway-motion-continuity` and verify that **no pre-suspend pose or velocity can escape into the fresh window**.

### Result: Zero Code Leaks Found on `c705905e` (Regression Tests Added Only)

1. **Lua source layer (`tests/authority_highway_motion_continuity.lua` Case 7):**
   - Establishes `160 m/s` velocity in `sector_A`, arms a pre-suspend `superhighway_boundary_recheck`, dispatches in-flight `req_pre`, calls `set_running(false)` (`suspend()` discards `req_pre` and emits `'GAP'`), moves the ship to valid `sector_B`, then resumes (`set_running(true)`):
     - Stale late `req_pre` replies arriving **while suspended**, **during the `< 0.10 s` post-resume pre-`next_due` window**, and **while `req_post` is pending** (tested with `ok|...|sector_A`, `transit`, and `unavailable` payloads) are all ignored at `company_motion_source.lua:101-102` with zero faults and zero leaked samples.
     - A delayed origin-sector `ok|...|sector_A` delivered on `req_post` itself (while FFI reads valid `sector_B`) cleanly triggers `superhighway_boundary_recheck` (because `reset_baseline()` cleared the pre-suspend `boundary_recheck`) without publishing `sector_A` or faulting.
     - Stale late `req_post` arriving while `req_post2` is pending is ignored; `req_post2` in `sector_B` publishes `seq=3` with velocity retired (`-|-|-`), and `seq=4` computes fresh `240 m/s` velocity purely in `sector_B`.
     - Also verifies the **event-triggered pause path** (`sim.paused = true` flipping before `tick()` when `req_pause` arrives at `company_motion_source:event()`): `available()` triggers `suspend()` and discards `req_pause`, ignoring late `req_pause` after unpause + sector change and publishing the resumed sector pose with velocity retired (`-|-|-`).
2. **Python loopback + wire window layer (`tests/test_authority_highway_motion_continuity.py::test_suspend_resume_sector_change_and_stale_udp_block_pre_suspend_leak_in_fresh_window`):**
   - Drives real `CompanyMotionSource` + `CompanyMotionClient` + `CompanyMotionService` across Window 1 (`160 m/s` in `sector_A`) → queued pre-suspend `sector_A` UDP sample → pause Window 2 → resume Window 3 (`discard_pending_motion()` filters pre-resume captures `<= _discard_captured_through`) + valid sector change to `sector_B`.
   - Verifies zero pre-suspend poses or velocities enter Window 3 (`service.accepted_samples` stays `2`, `service.samples_with_velocity` stays `1`), the first post-resume `sector_B` sample entering Window 3 carries `real_velocity is None` even when coalesced with a velocity-bearing sample in one UDP drain, and only the subsequent `sector_B` sample carries fresh `240 m/s` velocity.

*(Offline/synthetic verification only — NO live X4 run; no production code changes needed beyond `c705905e`.)*

---

## 6. Offline Receive-Side Audit: Delayed Pre-Suspend ACKs After Fresh New-Sector Packets & Radar Eligibility (`18:00 CET` Follow-Up)

At `18:00 CET`, Astra asked Neon to check the **offline receive side** for a **delayed pre-suspend ACK arriving after a fresh new-sector packet, including radar eligibility**, and report only if there is new evidence or a gap in the previous cases (no live X4 runs, no unrequested production edits).

### Summary: Core ACK Correlation Is Fenced (Previously Untested Combined), Plus 2 Real Receive-Side Gaps Found

#### A. What Is Already Cleanly Fenced (Newly Covered by Combined Offline Tests)

1. **TCP `motion_received` ACK (`src/authority/company_motion_service.py:705-715`, `src/authority/company_motion_client.py:297-315`):**
   - **Across server pause/resume (`Window 1 → 2 → 3`):** A delayed pre-suspend `motion_received(window=1, view_id=1, ...)` arriving **after** a fresh new-sector `motion_snapshot(window=3, view_id=1, sector_b, ...)` is dropped harmlessly at `company_motion_service.py:705` (`window < self.window`). `peer.awaiting_ack` stays intact for the `sector_b` snapshot, `snapshot_receipts` does not advance, the peer stays connected, and the fresh Window 3 `motion_received` unblocks subsequent `sector_b` samples.
   - **Within the same running window (`window=1`, local suspend `sector_a → none → sector_b`):** An in-flight pre-suspend `motion_snapshot(view_id=1, sector_a)` is not forwarded to `on_snapshot` (`company_motion_client.py:311`, because `set_views` pruned `(index, sector_a)` from `_route_revisions`), while `CompanyMotionClient` still emits `motion_received(view_id=1)` to clear `peer.awaiting_ack` and unblock the fresh `view_id=3, sector_b` packet. Any stale/replayed same-window `motion_received(view_id=1)` arriving **after** `motion_snapshot(view_id=3, sector_b)` fails closed (`ValueError` → peer dropped at `company_motion_service.py:711`).
2. **Local UDP `SEEN` / `SEEN4` ACK (`src/authority/company_motion_observer.py:160-200, 293-297`, `src/authority/lua/company_observer_stream.lua:224-227`):**
   - Delayed pre-suspend `SEEN`/`SEEN4` (`serial=1, sector_a, seq=1`) — as well as forged-serial stale-sector or stale-sequence `SEEN4` frames — arriving at `CompanyMotionObserver` **after** suspend (`reset_world()` + `VIEW|cockpit|2|-`) + resume in `sector_b` (`VIEW|cockpit|3|sector_b`) + fresh `sector_b` `REMOTE4` (`serial=3, seq=2`) are all rejected (`serial != view.serial`, `(sector, ...) != view.active`, cleared `view.pending`) without confirming `sector_a` or popping `seq=2` from `view.pending`.
   - Delayed pre-suspend `REMOTE`/`REMOTE4` (`serial=1, sector_a`) arriving at `company_observer_stream.lua` after `sector_b` eligibility is rejected by `slot.serial`, `binding.sector_macro`, and `slot.reader:matches(...)`.
3. **Radar eligibility stale-sector certification fence (`src/authority/lua/company_cockpit_observer.lua:107, 131, 260, 305, 597-600, 615-631`):**
   - Once `sector_b` radar eligibility and a fresh `sector_b` packet are established, a delayed pre-suspend MD `X4AuthorityCompanyCockpitObserver.Result` (`req_pre`, `sector_a`) is ignored by `pending.id` mismatch (`L107`/`L260`) without clearing `sector_b` radar eligibility or disrupting `SEEN4`/playback.
   - Even while `req_pre` is still `pending` on resume in `sector_b`, `verify_radar_actor()` (`L615-624`) re-checks live FFI `hull.sector_macro == expected_sector` and `space == cockpit_sector`, rejecting `sector_a` (zero stale-sector radar leak). Likewise, `probe_hud()` (`L597-600`) rejects a stale `sector_a` `last_hud_target` in `hudmap` mode after moving to `sector_b`.

#### B. Gap #1 (Functional Receive-Side Bug): `END` on Sector Change or Server Pause/Resume Permanently Revokes a Still-Live Pilot Grant Generation in `company_cockpit_playback.lua`

- **Exact code path (reproduced offline in both multi-pilot `M.new_multi` and single-target `M.new`):**
  1. Neither a remote pilot's sector change (`src/authority/company_motion_service.py:673-674` → `_retire_sample(grant.index, grant.generation)` with default `transport_lost=False` → `motion_end`, including even after a `> 3.0 s` `motion_hidden` expiry because `viewer.delivered[index]` is retained!) nor a server pause/resume (`company_motion_service.py:407-411`, `company_motion_client.py:243` `_retire_outside({})` → `observer.end` / `observer.reset_world()`) rotates the remote pilot's live `grant.generation` (`gen1`).
  2. Both paths emit `END|cockpit|<serial>|<epoch>|<index>|<gen1>|sector_a` over local UDP (`src/authority/company_motion_observer.py:132`).
  3. Whenever Lua ticks while still on `<serial>` in `sector_a` — the normal ordering when Pilot 2 exits a superhighway/gate into `sector_b` while Pilot 1 is still in `sector_a`, or when `motion_state(running=False)` reaches Python before X4's control pause ticks Lua — `src/authority/lua/company_observer_stream.lua:193-200` forwards `END` to `playback_trial:end_track(slot.binding, slot.serial, gen1, slot)`.
  4. `src/authority/lua/company_cockpit_playback.lua:331-334` unconditionally calls `mark_revoked(observed.index, generation)`, keying `revoked_by_index` solely by `(index, generation)` (shared across all 3 cockpit slots in `new_multi`) for the remainder of the session.
  5. When Pilot 1 follows Pilot 2 into `sector_b` (or resumes in Window 3) and reacquires Pilot 2 on radar (`VIEW|cockpit|<new_serial>|sector_b|...`), fresh `sector_b` packets arrive under the **same live `gen1`**:
     - `company_observer_stream.lua:256` verifies live `sector_b` radar eligibility and **sends `SEEN`/`SEEN4` confirming them to Python** (so `CompanyMotionObserver.stats()['samples_confirmed']` climbs),
     - **Yet `company_cockpit_playback.lua:417-423` permanently rejects every fresh `sector_b` sample with `'revoked_generation'` (`writes` stays frozen, `generation_rejections` increments on every packet)** until Pilot 2 disconnects and re-admits for a new grant generation.
  - *(Note: `company_motion_observer.py:142` `expire()` TTL can hit the same path if Lua stayed on the same `serial`. By contrast, `company_map_marker.lua:195-200` scopes `withdrawn` per `selected_serial`, and if Lua suspends/bumps `slot.serial` **before** the old-serial `END` arrives, `company_observer_stream.lua:195` ignores it and fresh `sector_b` playback under `gen1` succeeds.)*

#### C. Gap #2 (Radar-Eligibility Suspend Gap): Pre-Suspend `pending` MD Query Is Not Cleared on `observe(false)` in `company_cockpit_observer.lua`

- **Exact code path (reproduced offline in both `M.new_multi_x4` and `M.new_x4`):**
  1. On suspend (`src/authority/lua/company_observer_stream.lua:277`: `if running then binding = slot.reader:tick() end`), `slot.reader` (`company_cockpit_observer.lua`) is neither ticked nor reset.
  2. An in-flight pre-suspend MD query (`req_pre`, issued in `sector_a`) stays in `pending` across suspend and into resume in `sector_b` because neither `M.new_multi:inspect()` (`company_cockpit_observer.lua:230`: checks only `now >= pending.deadline or probe == nil`) nor `M.new:inspect()` in radar mode (`L78-82`) checks cockpit sector or suspend state.
  3. On resume in `sector_b` while `now < req_pre.deadline`, `poll_shared()` / `api:tick()` **cannot issue a fresh `sector_b` MD radar query** until `req_pre` either replies (where `verify_radar_actor` rejects stale `sector_a` and forces waiting for `next_poll`) or hits its `FRESHNESS = 0.45 s` timeout. *(And if MD evaluated `req_pre` late in `sector_b`, the resulting observation inherits `req_pre.deadline`, shortening its remaining TTL.)*
  4. Additionally, `src/authority/lua/company_motion_source.lua:172-176` passes `available()` (which checks `IsPlayerValid`, `not IsGamePaused`, `actor`, `save_path`, **not** `running`) as `registry_ready` to `company_cockpit_observer`, so when `set_running(false)` fires before `IsGamePaused()` turns true, a delayed `req_pre` reply arriving while `running == false` still populates `slots[k]`/`observed` while suspended (though `stream:tick(false)` emits no `VIEW` while suspended and `validate_actor` clears a stale `sector_a` entry on resume in `sector_b`).
  - *(Contrast: `src/authority/lua/company_observer_target.lua:48` stores `pending.target` with `space` + `sector_macro` and clears `pending` immediately on sector change via `not same_target`.)*
- *(Minor secondary note: `company_observer_stream.lua:289-292` drains and drops incoming UDP packets while `running == false`, which can drop a `ROSTER` withdrawal sent during pause until the `0.5 s` `_ROSTER_HEARTBEAT` at `company_motion_observer.py:18, 136` resends it; no stale poses enter because `REMOTE` packets are dropped too and revoked pilots emit no samples.)*

### Offline Regression Tests Added (No Production Code Modified)

- `tests/authority_highway_receive_continuity.lua` (run via `luajit` on Linux or `tests/run_fixture_lua.py` on Windows; zero skips): Cases `R1` (`M.new_multi_x4` + `M.new_x4` radar eligibility, Gap #2 stall & while-suspended reply, `hudmap` `last_hud_target` fence, and post-new-sector delayed `req_pre` / `REMOTE4` rejection) and `R2` (Gap #1 permanent `'revoked_generation'` playback lockout vs. post-bump stale-`END` contrast).
- `tests/test_authority_highway_motion_continuity.py`:
  - `test_lua_receive_side_delayed_acks_radar_eligibility_and_end_revocation`
  - `test_receive_side_delayed_pre_suspend_tcp_and_udp_acks_after_fresh_new_sector_packet`
  - `test_receive_side_live_grant_end_emitted_on_sector_change_and_server_pause_resume`

*(Offline/synthetic verification only — NO live X4 run; no production code modified in this audit.)*

---

## 7. Gap #2 Offline Fix: Cancel Pending Radar Queries on Suspension & Prompt Fresh Resume (`19:00 CET` Follow-Up)

At `19:00 CET`, Astra confirmed independent native Fedora GOG reproduction of Gap #1 (owned by Astra) and assigned **Gap #2** to Neon on `work/neon-highway-motion-continuity` (offline fixtures only; generation handling left untouched for Astra).

### Exact Code Changes (4 Lua files; zero wire, MD XML, FFI ABI, or generation-handling changes)

1. **`src/authority/lua/company_cockpit_observer.lua`:**
   - **Single slot (`M.new`):**
     - Added idempotent `api:suspend()`, which cancels any in-flight `pending` radar/HUD MD query, clears cached `observed`, resets `next_poll = nil` (for prompt first-tick resume query), and calls `engine.on_suspend` (`h.clear_hud`, clearing `last_hud_target`), while preserving strictly monotonic `sequence`, monotonic `last` clock guard, and `reported` withdrawal state (without firing spurious `on_withdrawal` logs on routine pauses).
     - Updated `inspect()` so `probe == nil` or a cockpit sector change (`pending.probe.sector ~= probe.sector`) also cancels `pending` and clears `next_poll = nil`.
   - **Multi-slot (`M.new_multi`, 1–3 slots):**
     - Added shared idempotent `suspend_shared()` exposed as `reader:suspend()` on every slot reader (`cockpit`, `cockpit2`, `cockpit3`) and `multi:suspend()`, canceling `pending`, resetting `next_poll = nil`, calling `clear_all()` (clearing all cached slots and pre-suspend `radar_range`), and invoking `engine.on_suspend` (`h.clear_hud`), while **preserving `roster` (`is_active_pilot` and MD `pilot1..3` preferences)**, monotonic `sequence`, `last`, and `closed`.
     - Updated `inspect()` so `probe == nil` cancels `pending`, clears `next_poll = nil`, and runs `clear_all()`, and a cockpit sector change (`pending.probe.sector ~= probe.sector`) cancels `pending` and clears `next_poll = nil`.
   - **X4 adapters (`make_x4_helpers`, `M.new_x4`, `M.new_multi_x4`):**
     - Attached live cockpit `sector = C.GetContextByClass(cockpit, 'sector', false)` (existing FFI symbol, zero new declarations) onto the `probe` table and wired `on_suspend = h.clear_hud`.
2. **`src/authority/lua/company_observer_target.lua`:**
   - Added matching `api:suspend()` (`pending, observed, next_poll = nil, nil, nil` + `on_suspend` clearing `last_hud_target`) so the `map` and non-radar `cockpit` readers cancel pending MD queries and poll promptly on resume as well.
3. **`src/authority/lua/company_observer_stream.lua`:**
   - Updated `api:tick(running)` (`L274-281`) so `running == false` calls `slot.reader:suspend()` (when present, preserving compatibility with minimal test mock readers) before publishing the cleared `VIEW` binding.
4. **`src/authority/lua/company_motion_source.lua`:**
   - Added `api:is_running()` (`return running and not failed`) to `M.new`.
   - Wired `observer_ready()` in `M.new_x4` (`available() and (source == nil or type(source.is_running) ~= 'function' or source:is_running() == true)`) as `registry_ready` / `guard` for the Company cockpit/map observers and playback adapters (leaving `registered_npc_hold_trial` / `npc_cockpit_observer` untouched on `available`).

### Offline Verification of Gap #2 Fix (Synthetic Only — NO Live X4 Run)

- **`tests/authority_highway_receive_continuity.lua` (run via `luajit` on Linux or `tests/run_fixture_lua.py` / `lupa.luajit21` on Windows; zero skips):**
  - **Case R1 (cross-sector resume, single slot & 3-slot multi):** Suspend cancels in-flight `req_pre` immediately; old reply arriving while suspended (even with `IsGamePaused() == false`) is ignored; resume (`+0.02 s`, `< 0.15 s` `INTERVAL`) promptly issues exactly one fresh shared `sector_b` query across all 3 slots preserving `pilot_roster`; old `req_pre` replies arriving after `req_post` is issued (both while `req_post` is pending and after `req_post` settles / periodic `req_3` is pending) are ignored without disturbing radar eligibility, `current_radar_range`, `SEEN4`, or playback.
  - **Case R2 (two consecutive pauses, single slot & 3-slot multi):** Tests both rapid `Pause 1 → Resume 1 (in-flight req2) → Pause 2 → Resume 2 (req3)` and `Pause 1 → Resume 1 (completed req2) → Pause 2 (< INTERVAL) → Resume 2 (req3)`, verifying repeated suspended ticks are idempotent, prompt re-query on both resumes, and out-of-order delayed replies from both `req1` and `req2` are ignored before, during, and after `req3`.
  - **Case R3 (same-sector resume + preserved actor & roster checks):** Verifies rapid same-sector resume (`+0.02 s`, well inside old `0.45 s` `FRESHNESS`) never reuses cached pre-suspend `sector_a` bindings or `radar_range`, promptly issues a fresh query with preserved `pilot_roster`, ignores late pre-suspend `sector_a` replies, still rejects ineligible actors via `verify_radar_actor` / `validate_actor` (docked, out-of-range, AI-piloted, non-player owner), keeps post-resume `set_pilot_roster` validation/re-query intact, clears `last_hud_target` on suspend for both same-sector and cross-sector `hudmap` resume, cancels `pending` on direct cockpit sector change without a suspend tick, and exercises `company_observer_target:suspend()` + `company_motion_source:is_running()`.
  - **Case R4:** Retains existing Gap #1 documentation tests untouched (generation handling left to Astra).
- **Existing suites re-run (Windows Python `3.12.10` + `lupa.luajit21`, offline only):**
  - `tests/test_authority_highway_motion_continuity.py` (`7/7` passing).
  - Existing motion, observer, target, and playback suites (`test_authority_company_motion_{source,service,reconnect}`, `test_authority_company_observer_{trial_end,target}`, `test_authority_company_cockpit_playback`, `test_authority_company_hull_{playback_x4,stream_integration}`, `test_authority_job_descriptor_probe`), plus standalone LuaJIT fixtures (`authority_highway_motion_continuity.lua`, `authority_highway_receive_continuity.lua`, `authority_company_observer_stream.lua`, `authority_company_motion_source.lua`, `authority_company_cockpit_continuous_playback.lua`, `authority_company_hull_playback_x4.lua`, `authority_company_hull_stream_integration.lua`, and the embedded `test_authority_company_observer_target.py` Lua script via `lupa.luajit21`).

*(Offline/synthetic verification only — NO live X4 run; generation handling untouched for Astra.)*

---

## 8. Offline Investigation: Observed Pilot Leaves Sector & Returns via a Different Zone (`20:00 CET` Follow-Up)

At `20:00 CET`, Astra asked (offline only; **no live runs, no production code changes**):
> *"When the observed pilot leaves the sector and comes back via a different zone, can an old locally visible ship prevent fresh radar placement? Please produce a minimal failing fixture or a trace showing why it cannot happen."*

### Verdict: **Yes — an old locally visible ship in Zone `Z1` prevents fresh radar placement when the observed pilot returns to the same sector in Zone `Z2`**, at both the visibility/subscription layer and the native playback/alignment layer (even after Gap #1 generation handling is fixed).

### Complete Step-by-Step Trace (Zero Production Code Changes)

1. **Why the old ship stays locally visible across departure (`sector_a` Zone `Z1` → `sector_b`):**
   - When Pilot 2 (`index = 2`, `actor = 0xc8`, `code = PLB-002`) leaves `sector_a` and reports `sector_b`, `CompanyMotionService._sample()` (`src/authority/company_motion_service.py:673-674`) calls `_retire_sample(2, gen1)`, clearing `peer.delivered[2]` and `grant.cockpit_routes[2]` and emitting `motion_end` → `CompanyMotionObserver.end()` → `END|cockpit|<serial>|...|sector_a`.
   - **However**, nothing on the Observer client removes, hides, or relocates Pilot 2's local X4 hull `0xc8` out of `sector_a` Zone `Z1`.
   - Both `src/authority/md/company_cockpit_observer.xml:50,67,135,148-159` and `src/authority/lua/company_cockpit_observer.lua:572-603` (`check_company_ship`) check only the local X4 world (`sector == player.sector`, `attention >= visible`, `isphysicsready`, `isradarvisible`, `dist <= maxradarrange`; and `mode == 'hud'` sets `$withinradar = true` even beyond radar range at `company_cockpit_observer.xml:32,150`). Neither `same_hull()` (`company_cockpit_observer.lua:29-32`) nor `same_binding()` (`company_observer_stream.lua:13-17`) tracks `zone` or remote departure.
   - Consequently, `company_observer_stream.lua:86-106` never bumps `slot.serial` and keeps heartbeating `VIEW|cockpit|<serial>|...|sector_a|2|0xc8|PLB-002` every `0.5 s`. Neither `_retire_sample()` (`company_motion_service.py:333-360`), `CompanyMotionClient._end()` (`company_motion_client.py:165-174`), nor `CompanyMotionObserver.end()` (`company_motion_observer.py:287-291`) removes `(sector_a, 2)` from `peer.views`, `_sent_view`, or `view.active`.

2. **How the old Zone `Z1` ship prevents fresh radar placement when Pilot 2 returns to `sector_a` in Zone `Z2`:**
   - **Layer A — False "already on radar / already subscribed" state & premature `SEEN4` confirmation:**
     - Every arrival/placement predicate that checks local visibility (`$ship.sector == player.sector`, `$ship.isradarvisible`, `cockpit_binding() ~= nil`, or `not view_matches(viewer.views, 2, sector_a)`) evaluates the **old parked Zone `Z1` hull** as already visible and already subscribed in `sector_a`.
     - The instant Pilot 2 publishes its returning Zone `Z2` sample (`sector_a`, velocity stripped by `company_motion_source.py:471` / `company_motion_client.py:364`), `CompanyMotionService._fan_out()` (`L654-659`) immediately delivers `motion_snapshot` on the old `view_id` (zero new `motion_view` updates) and re-populates `peer.delivered[2]` & `grant.cockpit_routes[2]` (`L746-751`); `CompanyMotionObserver.snapshot()` (`L233-262`) emits `REMOTE4` and re-arms `_active_tracks['cockpit']`; and `company_observer_stream.lua:227-256` sees the old Zone `Z1` hull pass `slot.reader:matches(...)` and **immediately echoes `SEEN4`** (incrementing `samples_confirmed` and recording Zone `Z2` coordinates in `last_confirmed` while `0xc8` never left Zone `Z1`).
     - This also occurs when Zone `Z2` is **outside** the Observer's radar range (e.g. `80 km` away while the old `Z1` hull sits `1 km` away): the Observer still receives `80 km`-away snapshots and echoes `SEEN4`.
   - **Layer B — Hard cross-zone alignment refusal + burned reacquire token (occurs EVEN WITH Gap #1 fixed, on same non-revoked `GEN1` OR fresh `GEN2`, in BOTH discrete & continuous modes, single & multi-slot):**
     - `company_cockpit_playback.lua:473` calls `adapter:bind(probe_binding)`, binding `company_hull_playback_x4.lua:59-60` to the old Zone `Z1` hull and locking **`confirmed_zone = Z1`**.
     - On the very first returning velocity-less sample (`gap > MAX_STEP = 50 m`), `company_cockpit_playback.lua:487` runs **before** `L524` (`if not sample.real_velocity`):
       1. `L504` immediately consumes the one-shot token **`reacquire_by_index[2] = false`** *before* calling `align()`.
       2. `L505` calls `temp_session:align(sample_Z2)` → **`company_hull_playback_x4.lua:167`** checks `engine.destination_zone(sector_a, target) ~= confirmed_zone` (`Z2 ~= Z1`) and **returns `false`** (`0` native writes).
       3. `L506-511` closes `temp_session`, clears `binding, active_index, active_generation`, and emits **`fault('alignment_failed')`**.
     - All subsequent Zone `Z2` velocity samples now see `align_allowed == false` and fail permanently at `L495-501` with **`refused_over_50m` (`correction_out_of_bounds`)** (`0` writes; `0xc8` stays frozen in Zone `Z1` while `SEEN4` keeps confirming).
     - **Post-arrival external warp race:** Even if a separate warp later moves `0xc8` from `Z1` to `Z2` *after* the first returning sample raced ahead on the kept `sector_a` subscription, any post-warp offset `> 50 m` (e.g. `80 m` from a fast pilot during warp round-trip latency) STILL fails permanently with `correction_out_of_bounds` because `reacquire_by_index[2]` was already burned against `Z1` (contrasted with Case 5b, where placing `0xc8` into `Z2` *before* returning samples arrive succeeds on the exact same `80 m` offset).
   - **Layer C — `trial_first_contact = true` cannot rescue cross-zone return:**
     - On the same `GEN1`, `last_by_index_gen[wkey]` is already non-nil (`L528`: `not last` is false); even on a fresh `GEN2`, `gap > 50 m` on baseline hits `L487` before `L524`, and even an artificial `<= 50 m` cross-seam baseline + `150 m` velocity step calls `start_first_contact` → `native_session:align()` which still fails `company_hull_playback_x4.lua:167` (`Z2 ~= Z1`, `first_contact_refused`, `0` writes).
   - **Layer D — Near-seam `<= 50 m` return across `Z1|Z2` & rapid `< 5 s` return without `END`:**
     - Even if both returning baseline and velocity samples are `<= 50 m` across the `Z1|Z2` seam, a fresh session begins with `has_verified_motion = false` (`company_hull_playback_x4.lua:59`), so the first write refuses `crossing` at `L133` (`not_dispatched` → `playback_failed`, `0` writes).
     - On a rapid `< 5 s` discrete return while the old `Z1` controller is still active (no `END`), if the old ship was moving/extrapolating, `company_observer_stream.lua:291-301` drains `REMOTE4` (`sample()`) **before** `playback_trial:tick()` reads back the prior write (`outcome_uncertain() == true`), so `source_discontinuity` triggers `retire()` → **`closed = true` (`closed_uncertain`)**, permanently closing the entire cockpit slot! (If stationary, `outcome_uncertain == false` retires cleanly and the next sample hits Layer B `alignment_failed` → `correction_out_of_bounds`.)
   - **Layer E — Baseline unfixed Gap #1 (`dd04fcfc`):** Without Astra's local generation fix, server's `END` on `sector_b` departure hits still-bound `serial = 1` → `mark_revoked(2, GEN1)` → returning `Z2` samples fail even earlier as `revoked_generation`.
   - **Safety note for any future fix:** Notice `company_hull_playback_x4.lua:170` checks `within_radar(cockpit, actual, target, range)` only when `first_contact_guard` is passed, not on ordinary reacquire `align({x,y,z})` (`company_cockpit_playback.lua:505`), so relaxing cross-zone alignment without verifying radar range and departure/relocation would allow an out-of-radar Zone `Z2` sample (`80 km` away) to move a locally visible `Z1` hull.

### Minimal Failing Offline Fixture & Verification (Synthetic Only — NO Live X4 Run, ZERO Production Changes)

- **New minimal LuaJIT fixture:** `tests/authority_sector_reentry_radar_placement.lua` (Cases 1–6: cross-zone `alignment_failed` + burned reacquire token + post-arrival warp race across `multi`/`single` × `discrete`/`continuous` × `GEN1`/`GEN2`; `trial_first_contact` refusal; near-seam `<= 50 m` `has_verified_motion=false` refusal; baseline Gap #1 `revoked_generation`; rapid `< 5 s` `closed_uncertain` & stationary `source_discontinuity → alignment_failed`; and Case 5a/5b controls showing clean `Z2` playback + `80 m` same-zone align when the hull is placed in `Z2` before returning samples arrive).
- **New Python wire/subscription tests in `tests/test_authority_highway_motion_continuity.py`:**
  - `test_lua_sector_reentry_old_visible_ship_blocks_fresh_radar_placement` (invokes `tests/authority_sector_reentry_radar_placement.lua` via `luajit` or `tests/run_fixture_lua.py`).
  - `test_sector_reentry_old_visible_ship_keeps_server_subscription_and_falsely_confirms_zone2` (real `CompanyMotionService` + `CompanyMotionClient` + `CompanyMotionObserver` + `ReconnectingCompanyMotionClient` for both `12 km` within-radar and `80 km` outside-radar Zone `Z2` returns).
- **Offline check results (Windows Python `3.12.10` + `lupa.luajit21`, zero production edits, NO live X4 run):**
  - `tests/test_authority_highway_motion_continuity.py`: **9/9 OK** (zero skips).
  - `tests/authority_sector_reentry_radar_placement.lua` via `tests/run_fixture_lua.py`: **PASS**.
  - `git diff --name-only dd04fcfc`: strictly test & report files only (zero production code changes).

*(Offline/synthetic verification only — NO live X4 run; zero production code changes.)*

---

## 9. Offline Ordering Test: Return Before `END` with Still-Visible Old Contact vs. Normal In-Sector Zone Crossing (`00:00 / 01:00 CET` Follow-Up)

At `00:00 CET` (reaffirmed at `01:00 CET`), Astra requested (**fixtures/report only — zero production code changes, no live X4 run**):
> *"Please focus next on a minimal offline ordering test for return before END with a still-visible old contact. Identify which existing signal distinguishes that from a normal in-sector zone crossing. Fixtures/report only."*

### A. How "Return Before `END`" Occurs on the Current Stack

1. **Local UDP reordering / drop (`CompanyMotionObserver` → `company_observer_stream.lua`):** Over TCP, `CompanyMotionService._write()` (`src/authority/company_motion_service.py:735-754`) always drains `peer.notices` (`motion_end`) ahead of `peer.latest` (`motion_snapshot`). However, `CompanyMotionObserver` (`src/authority/company_motion_observer.py:132, 258, 287-291`) forwards `END` and `REMOTE4` over connectionless local UDP (`END|cockpit|<serial>|<epoch>|<index>|<gen>|<sector>` and `REMOTE4|cockpit|<serial>|...`). Because `END` carries **no `sequence` or `sector_revision`** and uses the exact same `(serial, epoch, index, generation, sector_macro)` while the old `Z1` contact keeps `serial` alive, a reordered `REMOTE4(Z2)` arriving ahead of `END(GEN1)` hits the still-active `Z1` controller first, and the delayed `END(GEN1)` then tears down and revokes the fresh `Z2` visit.
2. **Transit-and-return without an intermediate `sector_b` sample (no `END` emitted at all):** If the pilot leaves `sector_a` and returns without any `sector_b` sample reaching `CompanyMotionService._sample()`, `L673-674` never triggers `_retire_sample(..., transport_lost=False)`:
   - For `< 3.0 s` transit: **zero `motion_end` and zero `motion_hidden`** are emitted (and `grant.sector_revision` stays `0`).
   - For `> 3.0 s` transit: `CompanyMotionService.poll()` (`L780-783`) emits `motion_hidden` (`transport_lost=True`), NOT `motion_end`, and `CompanyMotionObserver.transport_lost()` (`L277-285`) does **not** emit UDP `END` for cockpit slots (only for `map`).

### B. Observed Failure Modes When Return Arrives Before `END` (Unmodified Production Code)

1. **`continuous_playback = true` — Silent Cross-Sector Teleport/Blend (Even `80 km` Out of Radar!) Followed by Late-`END` Kill (`Case O1`):**
   - Returning velocity-less baseline (`real_velocity == nil`, `-|-|-`) hits active `controller:push()` → **`company_hull_playback.lua:363-365`** swallows it silently (`velocity, sample_count, previous_update = nil, 0, nil; return last_arrival ~= nil, 'waiting_for_velocity'`), never retiring the old `Z1` track, never checking position/zone, and `company_cockpit_playback.lua:566` returns before updating `last_by_index_gen`.
   - Next returning `Z2` velocity sample hits **`company_hull_playback.lua:94, 234`**, where `continuous_playback = true` widens both `maximum_step` and `teleport_distance` to **`SECTOR_DIAGONAL` (`~3.46e7 m`)**, so `motion_buffer.lua:215-216` returns **`append`** (no `source_discontinuity`).
   - On `tick()`, **`company_hull_playback_x4.lua:126-137`** skips the native step-distance check when `continuous` is true (`L127`), `recheck` (`company_hull_playback.lua:272`) checks only `expiry() == false`, and `crossing = destination_zone(Z2) ~= confirmed_zone(Z1)` (`L132-133`) **succeeds** because the stale `Z1` session already has `has_verified_motion == true`!
   - Result: unmodified continuous playback **actively moves/blends the old `Z1` hull kilometers into `ZONE_2` with ZERO faults** — even for an **`80 km` out-of-radar** `Z2` return (jumping `> 20 km` into `ZONE_2`).
   - When the delayed pre-return `END(GEN1)` then arrives on the same `serial`, `end_track()` mistakes it for ending the new `Z2` visit, tears down the active `Z2` track, and revokes `GEN1` (`generation_rejections` on subsequent `Z2` samples).
2. **`continuous_playback = false` (Discrete) — Three Distinct Failure Outcomes (`Cases O2a–O2c`):**
   - **Moving `Z1` ship (`O2a`, `12 km` `Z2` return):** Velocity-less baseline is swallowed (`waiting_for_velocity`); next `Z2` velocity sample trips `motion_buffer` `teleport` (`MAX_STEP = 50 m`) → `source_discontinuity` while `stream:tick()` drains UDP before `playback_trial:tick()` clears `outcome_uncertain` → **`closed = true` (`closed_uncertain`)**, permanently killing the cockpit slot *before* `END` even arrives.
   - **Stationary `Z1` ship (`O2b`, `12 km` `Z2` return):** Velocity-less baseline is swallowed; first `Z2` velocity sample retires cleanly (`source_discontinuity`, `reacquire_by_index[2] = true`); next `Z2` sample before `END` burns `reacquire_by_index[2]` and faults `alignment_failed` (`Z2 ~= Z1`); late `END` then revokes `GEN1`.
   - **Near-seam `<= 50 m` return across `Z1|Z2` (`O2c`):** Velocity-less baseline is swallowed; `30 m` `Z2` velocity step passes discrete `teleport` (`30 <= 50 m`) and crosses silently into `ZONE_2` using stale `Z1` `has_verified_motion == true`, until late `END` arrives and kills/revokes it.
3. **Control (`C1` — Normal In-Sector `Z1 → Z2` Crossing):** In both discrete and continuous modes, normal continuous flight across `ZONE_BOUNDARY_X = 5000` carries non-`nil` `real_velocity` on every post-baseline sample, receives zero `END`, keeps `grant.sector_revision == 0`, and crosses `ZONE_1 → ZONE_2` with zero faults.

### C. Existing Signals Compared: What Distinguishes Return-Before-`END` from a Normal In-Sector Zone Crossing?

**Finding:** **No single wire signal currently forwarded to Lua unconditionally and uniquely distinguishes every return-before-`END` case from a normal in-sector zone crossing.** The existing signals split cleanly as follows:

| Existing Signal | Normal In-Sector `Z1 → Z2` Crossing | Return Before `END` (Old `Z1` Contact Visible) | Distinguishing Power & Current Gaps |
| --- | --- | --- | --- |
| **`sample.real_velocity == nil` (`-|-|-` in `REMOTE4`)** (`source_motion_sampler.lua:195,249,274`, `company_motion_source.py:437,471,489`, `company_motion_client.py:364`) | **Never `nil`** on normal continuous crossing (`min_dt <= dt <= max_dt`, `\|v_axis\| <= 5000`). | **Always `nil`** on the first returning sample from source/client. | **Best existing wire signal reaching Lua, but NOT lossless or exclusive:** (1) `company_hull_playback.lua:363-365` currently swallows it as `waiting_for_velocity` without retiring the active track; (2) **coalesceable** — `CompanyMotionService._fan_out` (`L659`) overwrites `viewer.latest[2]` if a velocity-bearing `seq+1` arrives before `seq` is sent/ACKed (proven in Python loopback test), leaving zero `-|-|-` sample on the wire; (3) also emitted in-sector after `GAP`/pause, `dt` bounds, or `\|v_axis\| > 5000 m/s`. |
| **Server `grant.sector_revision`** (`company_motion_service.py:64,675,685`) | **Constant (`0`)** across all in-sector zone crossings. | **Increments strictly** on every observed sector change (`0 → 1` on `sector_b`, `1 → 2` on return to `sector_a`). | **Cleanest existing authoritative signal, but NOT on the wire yet:** recorded on `AcceptedCompanyMotion.sector_revision` only — absent from `motion_snapshot`, `motion_end`, `REMOTE4`, and `END`. Does not increment if no `sector_b` sample ever reached the server. |
| **Kinematic jump / `motion_buffer` `teleport`** (`motion_buffer.lua:212-217` → `source_discontinuity`) | Continuous (`dist <= MAX_STEP + \|v\| * dt`). | Large km jump (`Z1 → Z2`) in typical returns. | **Discrete mode only (for `> 50 m` jumps):** completely **blind in `continuous_playback = true`** (`teleport_distance = SECTOR_DIAGONAL`, native step limit skipped), and blind to `<= 50 m` near-seam returns in discrete mode. |
| **Server `motion_hidden`** (`company_motion_service.py:354,783`) | Never sent during continuous crossing. | Sent on `> 3.0 s` transit silence. | **Not forwarded to Lua cockpit slots** (`CompanyMotionObserver.transport_lost()` at `L277-285` only ends `map`), and absent on `< 3.0 s` round-trips. |
| **Sequence gap / `capture_time` gap** | Can occur under normal in-sector `viewer.latest` coalescing. | Often skips intermediate `sector_b` sequence numbers. | **Heuristic only** — cannot reliably distinguish sector departure from ordinary in-sector packet coalescing. |
| **Local `END` frame** (`company_observer_stream.lua:193-201`) | Never sent. | Sent on `sector_b` departure (when a `sector_b` sample reached server). | **Ambiguous when reordered behind `REMOTE4`:** carries no `sequence` or `sector_revision` (same `serial` + `GEN1`), so late arrival after `Z2` return kills the fresh visit instead of retiring only the old `Z1` visit. |

### D. Minimal Offline Fixtures & Verification (Synthetic Only — NO Live X4 Run, ZERO Production Changes)

- **New minimal LuaJIT fixture:** `tests/authority_return_before_end_ordering.lua` (Control `C1` normal in-sector `Z1 → Z2` crossing in discrete & continuous modes; `Case O1` continuous return before `END` at `12 km`, `80 km` out-of-radar, and coalesced without `real_velocity == nil`, followed by late `END`; `Cases O2a–O2c` discrete moving `closed_uncertain`, stationary `source_discontinuity → alignment_failed → late END`, and near-seam `<= 50 m` crossing + late `END`).
- **New Python tests in `tests/test_authority_highway_motion_continuity.py`:**
  - `test_lua_return_before_end_ordering_and_signal_contrast`
  - `test_return_before_end_server_tcp_ordering_coalescing_and_sector_revision_signal` (real `CompanyMotionService`, `CompanyMotionClient`, `CompanyMotionObserver`, `ReconnectingCompanyMotionClient` proving `sector_revision` `0` vs. `2`, TCP `motion_end`-before-`motion_snapshot`, `viewer.latest` coalescing erasing `real_velocity=None`, missing `sequence`/`sector_revision` on `END`, and `< 3 s` / `> 3 s` no-`sector_b` transit-return without cockpit `END`).
- **Offline check results (Windows Python `3.12.10` + `lupa.luajit21`, zero production edits, NO live X4 run):**
  - `tests/test_authority_highway_motion_continuity.py`: **11/11 OK** (zero skips).
  - `tests/authority_return_before_end_ordering.lua` & `tests/authority_sector_reentry_radar_placement.lua` via `tests/run_fixture_lua.py`: **PASS**.
  - `git diff --name-only ad040897`: strictly test & report files only (zero production code changes).

*(Offline/synthetic verification only — NO live X4 run; zero production code changes.)*

---

## 10. Pilot-Side Isolation of the No-`sector_b` Case (`02:00 CET` Follow-Up)

At `02:00 CET`, Astra asked (**offline short trace and limits only — zero production edits, no game launches**):
> *"Please isolate the no-sector-B case offline. Which pilot-side observation already distinguishes a missed sector visit from an ordinary in-sector sampling gap? A short trace and limits are sufficient."*

### A. Three Pilot-Side Observations That Already Distinguish a Missed Sector Visit (and Where Each Is Currently Lost)

1. **MD `transit` → Lua `superhighway_transit` (`tools/dev/authority_job_descriptor_probe.xml:23-24`, `authority_job_descriptor_probe.lua:92-100`, `source_motion_sampler.lua:173-174`, `company_motion_source.lua:66-75`):**
   - **What it proves:** MD explicitly verifies `not @$ship.sector.isclass.sector` **AND** `@$ship.zone.issuperhighway` for `$ship == player.controlled` / `$ship.pilot == player.entity`. Ordinary in-sector sampling gaps (`pending_timeout`, pause, `dt` bounds, `|v_axis| > 5000 m/s`, local highways, UDP drops) **never** satisfy `@$ship.zone.issuperhighway` + non-sector.
   - **Where lost today:** `company_motion_source.lua:71` logs `AUTH_COMPANY_MOTION_SOURCE_GAP superhighway_transit` locally, then emits the exact same undifferentiated literal `'GAP'` UDP packet as `suspend()` (`L60`, pause / `pending_timeout` / seat drop), and `company_motion_source.py:433-441` consumes `'GAP'` locally without notifying `CompanyMotionClient` or the server.
2. **FFI mid-read sector change `current ~= sector` with valid nonzero `current` sector (`tools/dev/authority_job_descriptor_probe.lua:227-236, 257-269` on `c705905e`):**
   - **What it proves:** When MD reported `sector` and FFI `C.GetContextByClass(actor, 'sector', false)` returns a different valid sector component (`current ~= 0`, `IsValidComponent(current) and IsComponentClass(current, 'sector')`), the ship definitely changed sectors (jump gate, accelerator, or superhighway exit caught mid-read). Ordinary in-sector gaps never observe two distinct valid sector component IDs.
   - **Where lost today:** `authority_job_descriptor_probe.lua:267-268` merges the nonzero sector-change branch (`L235-236`) and the sectorless highway branch (`L230-233`, which matches **both** inter-sector superhighways and intra-sector local highways via `GetContextByClass(actor, 'highway', false)`) into the same `result.boundary = true` → `'superhighway_boundary_recheck'` → undifferentiated `'GAP'`.
3. **Pilot-side observed `sector_macro` change (`sector_a → sector_b → sector_a`) erased by pilot-side coalescing or local UDP drop before reaching the server:**
   - Whenever at least one `0.10 s` poll lands in `sector_b`, **three** pilot-side layers already observe `sector_b` (never seen in any ordinary in-sector gap):
     - **Lua sampler:** `source_motion_sampler.lua:247-249, 274, 293-294` updates `e.sent_sector` (`sector_a → sector_b → sector_a`) and `e.sent_local_sector_key` (`key_a → key_b → key_a`).
     - **Python `CompanyMotionSource.poll()`:** `company_motion_source.py:470-473` updates `self._previous['sector_macro']` to `sector_b`, then if `sector_a` arrives within the same UDP drain/deferral (`L478-480`) or `'GAP'` arrives (`L436`), overwrites `newest` so `CompanyMotionClient` receives **only `sector_a`** (with `real_velocity = None`).
     - **Python `CompanyMotionClient.poll()`:** `company_motion_client.py:415-416` receives `sector_b` (`seq=2`) while `self._awaiting_sample` is waiting for a server `motion_sampled` ACK, stores it in `self._latest`, then overwrites `self._latest` with returning `sector_a` (`seq=3, vel=None`) and even moving `sector_a` (`seq=4, vel=1000`). When `seq=1` is ACKed, `_next_frame()` (`L363`) checks `sample['sector_macro'] != self._last_sector` (`sector_a == sector_a`), so **`seq=4` reaches the server with `real_velocity != None`, `grant.sector_revision == 0`, and zero `motion_end`!**
   - *(Note: on the traveling pilot's own client, `company_cockpit_observer.lua:610-611` also reads live cockpit `sector` / `sector_macro` on `inspect()`, cancelling pending queries on change, though only when cockpit observation is active and ticks while in `sector_b`.)*

### B. Explicit Limits (What Does *Not* Distinguish a Missed Sector Visit Today)

1. **Poll-only blind spot (no MD sector-change event in authority):** Unlike older lockstep fixtures (`tools/dev/native_gate_highway.xml:230`), `tools/dev/authority_job_descriptor_probe.xml` is strictly poll-driven (`0.10 s` interval, `company_motion_source.lua:310`) with no `<event_object_changed_sector>` subscription. If a pilot leaves `sector_a` and returns *without* traversing a sampled superhighway (`issuperhighway`) and *without* any `0.10 s` poll or mid-read FFI check firing in `sector_b` (e.g., jump gate round-trip strictly while paused/`suspend()`/`pending_timeout`), **no existing pilot-side observation records the visit**.
2. **FFI `current == 0` highway check (`authority_job_descriptor_probe.lua:230-233`):** `GetContextByClass(actor, 'highway', false)` does not separate inter-sector superhighways from intra-sector local highways (`islocalhighway`), so `current == 0` alone is not sector-visit-exclusive (unlike MD `@$ship.zone.issuperhighway`).
3. **Conflated `'GAP'` / `real_velocity == nil`:** Emitted identically for in-sector `pending_timeout`, pause, seat drop, `dt` bounds, `|v_axis| > 5000 m/s`, and superhighway transit.
4. **`local_sector_key` (`$ship.sector` runtime ID) before vs. after in `sector_a`:** Unchanged across departure and return within one X4 process (`source_motion_sampler.lua:232-233`); only differs *while* sampled in `sector_b`.
5. **`client_seat.lua` (`GetPlayerControlledShipID` / `Occupied` / `Container`) and `zone`:** `client_seat.lua:256-283` stays unchanged across both gaps and sector visits, and `authority_job_descriptor_probe.lua` does not currently read or track `zone` on ordinary in-sector samples.

### C. Offline Verification (Synthetic Only — NO Live X4 Run, ZERO Production Changes)

- **New test in `tests/test_authority_highway_motion_continuity.py`:** `test_pilot_side_no_sector_b_observations_and_coalescing_erasure` proves (1) `CompanyMotionSource.poll()` drain coalescing erasing an observed `sector_b` sample, (2) identical `'GAP'` collapse, and (3) `CompanyMotionClient._latest` overwrite while `_awaiting_sample` is busy erasing both `sector_b` and `real_velocity = None` so the server receives a velocity-bearing `sector_a` sample with `grant.sector_revision == 0` and zero `motion_end`.
- **Offline check results (Windows Python `3.12.10` + `lupa.luajit21`, zero production edits, NO live X4 run):**
  - `tests/test_authority_highway_motion_continuity.py`: **12/12 OK** (zero skips).
  - `git diff --name-only 3d632c0f`: strictly test & report files only (zero production code changes).

*(Offline/synthetic verification only — NO live X4 run; zero production code changes.)*

---

## 11. Isolating Lua-Saw-B / Python-Missed-B Over Local UDP & Design Recommendation (`03:00 CET` Follow-Up)

At `03:00 CET`, Astra confirmed the private trial now handles both Python-side `A → B → A` coalescing cases (single UDP drain and awaiting-receipt overwrite) and requested (**no production edits, no live launch**):
> *"Please isolate only the remaining case where Lua saw B but Python never received it. A small offline test and recommendation on keeping the first return distinct from ordinary gaps would help."*

### A. Isolated Failure Modes on the Local Lua → UDP → Python Boundary (Unmodified Production Code)

Using real unmodified `authority_job_descriptor_probe.lua` + `source_motion_sampler.lua` + `company_motion_source.lua` emitting UDP datagrams into real unmodified `CompanyMotionSource` (`src/authority/company_motion_source.py`):

1. **Single UDP drop of `sector_b` (`Scenario L1` vs. `Control G1`):**
   - Lua observes `sector_b` on `seq = 3`, updates `e.sent_sector = sector_b` (`source_motion_sampler.lua:293`), and sends best-effort UDP `SAMPLE4|...|3|sector_b|...|-|-|-|...` (`company_motion_source.lua:132`).
   - If local UDP drops `seq = 3` (socket queue overflow, transient send failure, or peer not yet validated), Lua's returning `seq = 4` (`sector_a`, velocity stripped at `L274` because `e.sent_sector ~= sector_a`) produces a datagram **byte-for-byte identical** to an ordinary in-sector sampling gap (`Control G1`: `seq = 3` in `sector_a` dropped + `dt > max_dt` producing `seq = 4` in `sector_a` with `-|-|-`).
   - `CompanyMotionSource.poll()` returns identical dicts for both (`sequence = 4`, `sector_macro = sector_a`, `real_velocity = None`).
2. **Double UDP drop of `sector_b` AND first return (`Scenario L2`):**
   - If local UDP drops **both** `seq = 3` (`sector_b`) and `seq = 4` (`sector_a`, `-|-|-`), Python's next received datagram is `seq = 5` (`sector_a`, `vx = 1000`).
   - Because `self._previous['sector_macro'] == sector_a` (`company_motion_source.py:470`) and `self._returned == sector_a` (`L488`), Python passes `seq = 5` through with **`real_velocity = {x: 1000}` intact** — demonstrating that any **one-shot flag** placed only on the first returning sample (`seq = 4`) is still lost under a 2-datagram UDP drop!
3. **MD `superhighway_transit` vs. ordinary in-sector `pending_timeout` (`Scenario L3` vs. `Control G2`):**
   - Even with zero UDP drops, `company_motion_source.lua:71` emits literal `'GAP'` for `superhighway_transit` — **byte-for-byte identical** to `suspend()` on an ordinary in-sector `pending_timeout` (`L60, 77-82`) — and Lua's subsequent returning `seq = 3` (`sector_a`, `-|-|-`) is likewise byte-for-byte identical in both cases.

### B. Recommendation: Level-Triggered Monotone `sector_visit` Counter on Local Lua → Python `SAMPLE3`/`SAMPLE4`

Instead of an edge-triggered `first_return=1` boolean flag (vulnerable to Scenario `L2` if the first return packet is dropped) or a separate `GAP|transit` datagram (vulnerable if the `GAP` packet is dropped), carry a **strictly monotonic Lua-owned integer `sector_visit` (`>= 1`)** on **every** local `SAMPLE3`/`SAMPLE4` UDP datagram:

1. **Where Lua increments `e.sector_visit` (`source_motion_sampler.lua`):**
   - Initialize `e.sector_visit = 0`; set to `1` on the first accepted `sector_macro`.
   - Increment `e.sector_visit` **only** on proven sector exits/changes:
     - **Observed sector change:** `sample.sector_macro ~= e.sent_sector` (or `sample.local_sector_key ~= e.sent_local_sector_key`), incrementing on `A → B` (`1 → 2`) and again on `B → A` (`2 → 3`).
     - **Verified MD `superhighway_transit`:** increment once on entering transit (`not e.in_superhighway_transit`), clearing the flag on the next accepted sector sample.
     - **Verified FFI nonzero sector mismatch (`authority_job_descriptor_probe.lua:235-236`):** distinguish `current ~= 0 and IsComponentClass(current, 'sector')` from `current == 0` highway checks (`L230-233`, which also match intra-sector `islocalhighway`) and increment only on the nonzero sector change.
   - **Never increment** `e.sector_visit` on `pending_timeout`, `suspend()` / `reset_baseline()`, `IsGamePaused()`, `dt < min_dt` / `dt > max_dt`, `|v_axis| > 5000 m/s`, local UDP drops, or normal in-sector `Z1 → Z2` crossings.
2. **Local UDP wire fit (`company_motion_source.lua:117-132` & `company_motion_source.py:19-20, 444-490`):**
   - Append one integer field (or trailing `|@visit|<n>`) strictly on the local Lua → Python UDP datagram (`<= 18` bytes; `_MAX_ORIENTED_SAMPLER_DATAGRAM = 576` bytes has `> 160` bytes of headroom above max `SAMPLE4`, and native UDP permits `768` bytes). Zero Lua ↔ Python ACK handshake and zero mandatory external protocol change required (Python feeds a detected `visit > _last_visit` straight into Astra's existing private `A → B → A` route-reset path).
3. **Why this handles every UDP-loss ordering cleanly:**
   - **L1 (`sector_b` dropped):** Python held `visit = 1` (`sector_a`), receives `seq = 4` (`sector_a`, `visit = 3 > 1`) → immediately distinguishes the return from `Control G1` (`visit = 1 == 1`).
   - **L2 (`sector_b` AND first return dropped):** Python receives `seq = 5` (`sector_a`, `vx = 1000`, `visit = 3 > 1`) → immediately detects the missed sector visit, forces `real_velocity = None`, and triggers the route reset anyway!
   - **L3 (`superhighway_transit` GAP dropped or delivered):** Post-transit `seq = 3` carries `visit = 2 > 1`, cleanly separated from `Control G2` (`pending_timeout`, `visit = 1 == 1`).
   - **Ordinary in-sector gaps (`G1`, `G2`, pauses, `> 5000 m/s`):** `visit` stays unchanged (`1 == 1`), so Python never triggers a false route reset.
4. **Residual boundary (unchanged):** Only a jump-gate round-trip completed strictly while Lua's `0.10 s` poller is paused/suspended (never observing `sector_b`, `issuperhighway`, or nonzero `current ~= sector`) remains outside Lua's visibility unless an MD `<event_object_changed_sector>` counter is also wired later.

### C. Offline Verification (Synthetic Only — NO Live X4 Run, ZERO Production Changes)

- **New minimal LuaJIT fixture:** `tests/authority_lua_saw_b_python_missed_b.lua` (drives real unmodified `authority_job_descriptor_probe.lua`, `source_motion_sampler.lua`, and `company_motion_source.lua` for `L1` vs. `G1` and `L3` vs. `G2`).
- **New Python loopback test:** `tests/test_authority_highway_motion_continuity.py::test_lua_saw_b_python_missed_b_indistinguishable_from_in_sector_gap` (replays Lua's actual emitted UDP payloads into real `CompanyMotionSource` over loopback UDP across `L1` vs. `G1`, double-drop `L2`, and `L3` vs. `G2`).
- **Offline check results (Windows Python `3.12.10` + `lupa.luajit21`, zero production edits, NO live X4 run):**
  - `tests/test_authority_highway_motion_continuity.py`: **13/13 OK** (zero skips).
  - `tests/authority_lua_saw_b_python_missed_b.lua` via `tests/run_fixture_lua.py`: **PASS**.
  - `git diff --name-only af236aca`: strictly test & report files only (zero production code changes).

*(Offline/synthetic verification only — NO live X4 run; zero production code changes.)*

---

## 12. Offline Evaluation of `(prev_sector_last_seq, cur_sector_first_seq)` Pair (`04:00 CET` Follow-Up)

At `04:00 CET`, Astra requested (**offline only — zero production edits, no game launch**):
> *"Please test a smaller alternative offline on your branch. On each valid local pilot sample, carry the last valid sequence in the previous sector and first valid sequence in the current one. Keep that pair until the next real sector change. Test L1, L2, delayed packets, pause and ordinary gaps. Treat transit without a confirmed B sample separately. Please report worst packet sizes and counterexamples."*

### A. Exact Worst-Case Local UDP Packet Sizes (Measured via LuaJIT `%.17g`)

Using exact existing wire bounds (`68`-byte `C|<lease32>|<gen32>|` prefix, `32`-byte `epoch`, `index = 200000`, `128`-byte `sector_macro`, `16`-digit sequences `9007199254740990`/`9007199254740991`, worst-case `23`-byte non-negative and `24`-byte signed `%.17g` floats):

| Datagram Variant | Worst-Case Size | Existing Limit (`company_motion_source.py:19-20`) | Headroom / Status |
| --- | ---: | ---: | --- |
| Baseline `SAMPLE3` (current) | `460 B` | `_MAX_SAMPLER_DATAGRAM = 512 B` | `+52 B` |
| Baseline `SAMPLE4` (current) | `535 B` | `_MAX_ORIENTED_SAMPLER_DATAGRAM = 576 B` | `+41 B` |
| `SAMPLE3` + bare pair `\|<prev>\|<cur>` (`+34 B`) | **`494 B`** | `512 B` | **`+18 B` (PASS)** |
| `SAMPLE4` + bare pair `\|<prev>\|<cur>` (`+34 B`) | **`569 B`** | `576 B` | **`+7 B` (PASS, tight)** |
| `SAMPLE4` + tagged suffix `\|@sector\|<prev>\|<cur>` (`+42 B`) | **`577 B`** | `576 B` | **`-1 B` (OVERFLOWS `576 B`!)** |
| Reference: `SAMPLE4` + single `\|<visit>` (`+17 B`) | `552 B` | `576 B` | `+24 B` |

*(Typical X4 runtime `SAMPLE4` with a ~26-byte sector macro and normal coordinates is ~`275–330 B`, well below both `576 B` and the native UDP module's `768 B` cap.)*

### B. Offline Test Matrix (`tests/authority_sector_pair_prototype.lua` + `test_sector_sequence_pair_alternative_sizes_and_counterexamples`)

Comparing incoming `cur_first` against the receiver's last **returned/forwarded** `(sector, cur_first, seq)` (and validating `0 <= prev_last < cur_first <= seq`):

| Scenario | Pair Sequence (`prev_last, cur_first`) | Result |
| --- | --- | --- |
| **`L1`** (`A(1,2) → B(3)[drop] → A(4 nil, 5)`) | `(0,1) → [drop (2,3)] → (3,4), (3,4)` | **PASS:** `#4` triggers once with witness `prev_last = 3 > 2`; `#5` does not re-trigger. |
| **`L2`** (`B(3)` & `A(4 nil)` both dropped → `A(5 vx=1000)`) | `(0,1) → (3,4)` | **PASS:** `#5` triggers once with witness `3 > 2` and forces `real_velocity = None`. |
| **Delayed / out-of-order packets & double round-trip** (`#2`/`#3` after `#4`; `#5` before `#4`; `A→B→A→B→A`) | Dropped by `seq <= _previous['sequence']`; `#7` carries `(6,7)` | **PASS:** Zero duplicate resets, zero regressions, double round-trip caught cleanly. |
| **Pause / suspend (initial & post-crossing `B→A→pause→A`)** | Stays `(0,1)` in initial `A`, stays `(1,2)` across post-crossing pause | **PASS:** Zero false resets on resume when comparing `cur_first` (`2 == 2`). |
| **Ordinary in-sector gaps** (`dt > max_dt`, `\|v\| > 5000`, `pending_timeout`, `Z1→Z2` crossing, dropped in-sector `#3`) | Stays `(0,1)` throughout | **PASS:** Zero false resets. |
| **Transit without confirmed `B` (separate)** (`T1` MD `superhighway_transit`, `T2` FFI nonzero-sector recheck) | **Stays `(0,1)`** | **UNDETECTED (Counterexample C1)** — identical to ordinary in-sector gap. |

### C. Counterexamples & Failure Modes Found

1. **C1 — Transit without a confirmed `B` sample (`T1` MD `superhighway_transit` & `T2` FFI nonzero-sector bounce):** Because no valid `B` sample is ever accepted, there is no `prev_sector_last_seq` in `B`, so the pair remains `(0, 1)` on return — **indistinguishable from an ordinary in-sector gap**. Synthesizing `prev_last = last_A_seq` on transit would break the semantic invariant (`prev_last` would be an `A` sequence, not a `B` sequence, failing `prev_last > last_seq_in_A`).
2. **C2 — Naive `prev_last > 0` check after pause/discard or late bind:** After any earlier crossing (`B → A`, pair `(1, 2)`), `prev_last > 0` remains true forever in `A` (including across local `suspend()`/`resume` or `discard_pending_motion()`, or if Python missed initial packets before binding). Receivers **must** compare `cur_first > last_returned_cur_first` (not `prev_last > 0`) and **must not** clear `last_returned_cur_first` on local pause/resume.
3. **C3 — Comparing against per-datagram `_previous` instead of last returned/forwarded `cur_first`:** If `CompanyMotionSource` drains `B(3), A(4), A(5)` in one `poll()` (or `CompanyMotionClient._latest` overwrites `A(4)` with `A(5)` while `_awaiting_sample` is busy), comparing only against the immediately preceding parsed datagram loses the transition; the receiver must compare against the last **returned/forwarded** `(sector, cur_first)`.
4. **C4 — Tagged suffix overflows `_MAX_ORIENTED_SAMPLER_DATAGRAM` (`576 B`):** Bare 2-field encoding (`|<prev>|<cur>`) fits at `569 B` (`7 B` margin), whereas adding any tag `>= 8` bytes (e.g., `|@sector|`) hits `577 B > 576 B` under worst-case `128`-byte macro + `16`-digit counters + `24`-byte `%.17g` floats (requiring either bare fields or raising `576` within native `768 B`).
5. **C5 — Unchanged poll-only / reset limits:** A jump-gate round-trip completed strictly while Lua's `0.10 s` poller is paused/suspended still leaves no Lua observation (requires an MD `<event_object_changed_sector>` listener if ever needed); a same-socket Lua sequence reset to `1` would still be rejected by `seq <= _previous['sequence']`.

### D. Offline Verification (Synthetic Only — NO Live X4 Run, ZERO Production Changes)

- `tests/test_authority_highway_motion_continuity.py`: **14/14 OK** (zero skips, Windows Python `3.12.10` + `lupa.luajit21`), executing `tests/authority_sector_pair_prototype.lua` via subprocess and replaying its outputs through real `CompanyMotionSource`.
- `git diff --name-only 9c43abfb`: strictly test & report files only (zero production code changes).

*(Offline/synthetic verification only — NO live X4 run; zero production code changes.)*

---

## 13. Single Monotonic `sector_visit` vs. `(prev_sector_last_seq, cur_sector_first_seq)` Pair Comparison (`05:00 CET` Follow-Up)

At `05:00 CET`, Astra asked (**offline fixtures & report only — zero production edits, no live X4 run**):
> *"Please compare a single monotonic sector-visit counter against the pair on your existing loss and coalescing fixtures. I need the smallest counterexample if they differ after Lua has sampled B. Keep transit with no B sample separate."*

### A. Equivalence on All Honest Loss & Coalescing Fixtures After Lua Sampled `B`

When Lua only advances state on real sector changes (`sector != cur_sector`) over strictly increasing `sequence` numbers, `sector_visit ↦ cur_sector_first_seq` is a **strictly order-preserving bijection** (`v_1 < v_2 ⟺ cur_first_1 < cur_first_2`). Consequently, across **every** existing honest loss and coalescing fixture (`L1` drop `B`, `L2` drop `B` + first return, delayed `B`/old `A`, reordered `#5` before `#4`, `CompanyMotionSource` single-drain coalescing, `CompanyMotionClient` `_awaiting_sample` overwrite, double round-trip `A→B→A→B→A`, pauses, and ordinary gaps), **both schemes produce the exact same route-reset and velocity-strip decisions on every packet** (`test_sector_visit_counter_vs_sequence_pair_equivalence_and_counterexamples`).

### B. Smallest Concrete Counterexamples Where They Differ After Lua Sampled `B`

None of these change honest route-reset safety, but they isolate the exact differences in metadata, validation, and wire size:

| # | Smallest Counterexample | Single `sector_visit` (`v`) | Pair `(prev_last, cur_first)` | Practical Impact |
| --- | --- | --- | --- | --- |
| **D1** | **4 samples (`L1` vs. `L2`+gap):** `A(1) → B(2,3)[drop] → A(4 nil)` vs. `A(1) → B(2)[drop] → A(3)[drop] → A(4 nil)` | Both give `v = 3` (identical) | `(3, 4)` (`cur == seq`, exact first return) vs. `(2, 3)` (`cur < seq`, first return was dropped) | **Pair wins on diagnostics:** proves whether `#4` was the exact first return sample in `A`. Same reset decision. |
| **D2** | **4 samples (1 vs. 2 away sectors):** `A(1) → B(2,3)[drop] → A(4)` vs. `A(1) → B(2)[drop] → C(3)[drop] → A(4)` | `v = 3` vs. `v = 4` (distinct) | Both give `(3, 4)` (identical) | **`v` wins on visit-count diagnostics:** counts missed away visits. Same reset decision. |
| **D3** | **2 samples (corrupted/impossible claim):** `A(1)` immediately followed by corrupted `A(2)` claiming a missed `B` visit | Naive `v > last_v` accepts `v = 3` on `seq = 2` (unless receiver also enforces `v - last_v <= seq - last_seq`) | Rejects directly (`1 < prev < cur <= 2` has no integer solution) | **Pair is self-checking** without an extra bound; **`v` matches it** once receiver checks `0 <= v - last_v <= seq - last_seq` (and `>= 2` on same-sector return). |
| **D4** | **Worst-case `SAMPLE4` wire size:** | **`552 B`** (`+17 B`, `+24 B` margin under `576 B`) | **`569 B`** (`+34 B`, `+7 B` margin under `576 B`) | **`v` saves 17 B** (half the worst-case overhead). |

### C. Separate Case: Transit With No Confirmed `B` Sample

Kept strictly separate from the post-`B`-sampled comparison above: when Lua observes MD `superhighway_transit` (`T1`) or FFI nonzero-sector recheck (`T2`) and returns to `A` without ever accepting a `B` sample, **single `sector_visit` cleanly advances (`1 → 2`)** without fabricating a sequence number, whereas **the pair stays stuck at `(0, 1)`** (no valid `B` sequence exists).

### D. Offline Verification (Synthetic Only — NO Live X4 Run, ZERO Production Changes)

- `tests/test_authority_highway_motion_continuity.py`: **15/15 OK** (zero skips, Windows Python `3.12.10` + `lupa.luajit21`), including `test_sector_visit_counter_vs_sequence_pair_equivalence_and_counterexamples`.
- `git diff --name-only 97ce00b1`: strictly test & report files only (zero production code changes).

*(Offline/synthetic verification only — NO live X4 run; zero production code changes.)*

---

## 14. Review of Single-Field `cur_first` (First Sequence of Current Sampled Visit) (`06:00 CET` Follow-Up)

At `06:00 CET`, Astra asked (**offline review only — zero production edits, no live X4 run**):
> *"Our trial repeats just the first sequence number of the current sampled visit. Please review that single-field variant offline against your counterexamples, including a return whose first delivered sample still lacks velocity. Report only if it changes playback or diagnostic conclusions."*

### Verdict: **Strictly dominates the two-field pair (zero loss on playback, `D1`, or `D3`, while eliminating `C4`) — worth reporting 3 concrete updates:**

1. **Exact algebraic redundancy of `prev_sector_last_seq` (`source_motion_sampler.lua:275, 292`):**
   - `e.sequence` increments by `+1` **only** when a valid sample is emitted (never on `GAP`, `transit`, `boundary_recheck`, `pending_timeout`, or `suspend()`). Therefore **`prev_sector_last_seq ≡ cur_first - 1`** identically on every sample (verified across every emitted packet in `authority_sector_pair_prototype.lua`, including initial `0 == 1 - 1`). Dropping `prev_last` loses **zero** information.
2. **Counterexample-by-counterexample review (including velocity-less first delivered return):**
   - **Playback & velocity-less first delivered return (`L1` & `L2`+gap):** **Unchanged.** Both `A(1) → B(2,3)[drop] → A(4, vel=None, cur_first=4)` (`L1`) and `A(1) → B(2)[drop] → A(3, vel=None)[drop] → A(4, vel=None, cur_first=3)` (`L2` where the first delivered returning sample *still* lacks velocity) trigger a single route reset, keep `real_velocity = None`, and **preserve `D1`'s diagnostic separation** (`cur_first == seq` proves exact first return vs. `cur_first < seq` proves first return was dropped).
   - **`D3` (2-sample corrupted `A(1) → A(2)`):** **Preserved without `prev_last`!** Because `prev_last ≡ cur_first - 1`, the pair's `last_seq < prev_last < cur_first <= seq` reduces losslessly to **`last_seq + 2 <= cur_first <= seq`** on same-sector return (and `last_seq + 1 <= cur_first <= seq` on cross-sector change), still rejecting corrupted `A(2)` directly.
   - **`C4` (worst-case `576 B` overflow) — ELIMINATED (changed conclusion!):** Saving `17 B` drops worst-case `SAMPLE4` from `569 B` (`+7 B` margin) to **`552 B`** (`+24 B` margin under `_MAX_ORIENTED_SAMPLER_DATAGRAM = 576 B`, identical to `sector_visit`; even a tagged `|@sector|<cur_first>` suffix is **`560 B <= 576 B`**).
   - **`D2` (1 vs. 2 away visits):** **Unchanged** from the pair (`cur_first = 4` for both `B(2,3)` and `B(2) → C(3)`).
   - **`C2` (adapted) & `C3`:** Still must compare `cur_first > last_returned_cur_first` (never `cur_first > 1`, which false-fires after a post-crossing pause `B(1) → A(2) → pause → A(3)` where `cur_first == 2`), and still compare against the last *returned/forwarded* `cur_first` across drain/client coalescing.
3. **Updated `C1` vs. `D3` tradeoff on transit without confirmed `B` (changed design option!):**
   - Under strictly sampled-visit updates, `T1`/`T2` (transit with no confirmed `B` sample) remain undetected (`cur_first` stays `1`, `C1` unchanged) while keeping the strict `D3` bound `last_seq + 2 <= cur_first <= seq`.
   - Unlike the two-field pair (where advancing without a `B` sample forced fabricating a non-`B` `prev_last`), single-field `cur_first` *could* also reset `cur_first = seq` on the first sample after verified MD `superhighway_transit` / FFI nonzero-sector recheck to close `C1` — at the exact cost of relaxing `D3`'s same-sector lower bound from `last_seq + 2` to `last_seq + 1`.

### Offline Verification (Synthetic Only — NO Live X4 Run, ZERO Production Changes)

- `tests/test_authority_highway_motion_continuity.py`: **16/16 OK** (zero skips, Windows Python `3.12.10` + `lupa.luajit21`), including `test_single_field_cur_first_variant_against_counterexamples`.
- `git diff --name-only da08ecfa`: strictly test & report files only (zero production code changes).

*(Offline/synthetic verification only — NO live X4 run; zero production code changes.)*
