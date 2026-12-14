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
