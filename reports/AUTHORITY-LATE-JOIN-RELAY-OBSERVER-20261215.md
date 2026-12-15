# Relay & Observer Review: Late Join at Running Window 3, Initial Sequence 0, ~140 s Docked

- **Author:** Neon (James Molander / `von-Benette`)
- **Date:** `2026-12-15` (`07:00 CET` Astra directive `1797314417.489119`)
- **Base ref:** `origin/trial/velocity-aware-playback-20261126` (`61d0d0fc`) — note Astra's local changes through `977e3620` are not pushed.
- **Branch:** `work/neon-late-join-relay-observer-review`
- **Scope:** **OFFLINE / SYNTHETIC ONLY — zero production code edits, no live X4 run.**

## Executive Verdict

1. **Steady-state ~140 s docked silence after binding at running window 3, `last_sequence = 0` is CLEAN (no expiry):**
   - Once `motion_bound(window=3, running=True, last_sequence=0)` completes, **neither** `CompanyMotionService`, `experimental_tls_tunnel._relay`, `CompanyMotionClient`, `ReconnectingCompanyMotionClient`, `CompanyMotionObserver`, `company_observer_stream.lua`, nor `company_cockpit_observer.lua` expires a zero-sample grant or idle bound peer over `145 s` of docked empty `VIEW` heartbeats.
   - `CompanyMotionService` does **not** gate `pilot_roster`, `_view`, `_fan_out`, or `_sample` on `last_sequence > 0`, and accepts the late joiner's first sample (`seq=1, real_velocity=None`) after `145 s` with no `capture_time` age check.
   - `experimental_tls_tunnel._relay` (`idle_timeout = 300 s`) sends bidirectional `_PING`/`_PONG` heartbeats at `idle_timeout / 3` (`100 s`), keeping the idle motion stream alive past `140 s`.

2. **Four concrete asymmetric startup / expiry / observer bugs verified in pushed `61d0d0fc`:**

| # | Mechanism & Location | Asymmetry / Trigger | Effect |
| --- | --- | --- | --- |
| **F1** | **Client `_initial_bind_until` (`15 s`) & Server `bind_deadline` (`10 s`) vs. synchronous `world.step()` resume** — `company_motion_reconnect.py:95-96, 190-193`; `authority_client_native.py:567-579, 743-748`; `authority_recovered_loopback_server.py:740-756`; `world.py:118-120`; `company_motion_service.py:794, 799-802` | Early joiner (`EST`) already bound at window 1 (`_initial_bind_until = None`, `peer.grant != None`). Late joiner (`BBS`) arms `_initial_bind_until = t_admit + 15 s` at `__init__` (before `on_admitted` / first `owner.poll(.1)`), while server `world.step()` blocks `motion_service.poll()` during `server.resume() + EST.resume() + BBS.resume()` (up to 120 s). Server also checks `now >= peer.bind_deadline` (10 s) **before** `read_frames()`. | If multi-pilot resume stalls `>= 15 s`, `BBS` silently enters permanent `failure = 'motion_initial_bind_timeout'` (never raises to `poll_player()`): seat/trade/undock keep working, but `BBS` sends **0 samples** and receives **0 snapshots** forever. If accepted before a `>= 10 s` stall, server drops `BBS` even with `bind_motion` already buffered. |
| **F2** | **Pre-bind EOF permanently disables `pilot_roster` on live rebound link** — `company_motion_client.py:404, 428, 431`; `company_motion_reconnect.py:94, 142, 218-219, 238-240` (plus zero-sample backoff at `:233-234`) | Any empty EOF before `motion_bound` on late `BBS` (e.g., F1's 10 s server `bind_deadline`, transient gateway EOF, or fast same-ticket collision at `company_motion_service.py:520`) sets `disconnected_before_bind = True` → `_retry_without_roster = True`. | Retry binds at window 3 **without `pilot_roster=True`**. `_bound_clock()` clears `_retry_without_roster` only for *future* reconnects, so the live link permanently has `peer.pilot_roster == False` (`is_active_pilot()`, `first_contact_in_range()`, `continuous_playback`, and zone-crossing stay off for the whole session). Also `_retry_delay` stays elevated (`> 0.25 s`, capped at `5 s`) while `samples_acknowledged == 0`. |
| **F3** | **Cockpit observer & playback reject locally docked or crewed peers (primary explanation for 0 snapshots on `BBS` despite `EST`'s 1,260 samples)** — `company_cockpit_observer.xml:31, 50, 67, 135, 148`; `company_cockpit_observer.lua:561-566`; `company_hull_playback_x4.lua:250-253` | Both pilots joined from a docked, crewed checkpoint (`company_purchase_scheduler.py:304`, `client_seat.xml:118`). `company_client_undock.xml` only unlocks undocking locally on the undocking pilot + server — it does **not** replicate peer undock or peer AI-captain relief to other clients. | In `BBS`'s local X4 world, `EST`'s ship remains `dock.exists == true` **and** `pilot`/`assignedpilot`/`assignedaipilot` present even after `EST` undocks and emits 1,260 server samples. `BBS`'s cockpit observer returns `MULTI|0|-` on every tick → only empty `VIEW`s → `view_updates == 0` on `CompanyMotionService` → **0 snapshots delivered to `BBS`** (and `EST` gets 0 snapshots both because `BBS` sent 0 samples and because `BBS` stays docked+crewed on `EST`). *(Explicit Map selection via `company_observer_target` omits dock/pilot checks, so only an explicit Map selection would subscribe.)* |
| **F4** | **Observer shutdown coupled to sampler `failed` flag** — `company_motion_source.lua:51-53, 132-135, 140-142` | `available()` returns `running and not failed and options.available() == true`, and `tick()` passes `enabled = available()` directly into `observe(enabled)`. | Any client-side sampler failure before the first sample on `BBS` (`failed = true`) also forces `observe(false)` permanently on every later tick — suppressing all `VIEW` emissions and `REMOTE` intake even though the observer itself is healthy. *(Verify whether local `977e3620` decoupled `observe()` from sampler `failed`.)* |

## Diagnostic Checks for Astra's Local `977e3620` Artifacts

To isolate which mechanism fired in the `07:00 CET` Bazzite/Fedora run:
1. Check `BBS`'s `result.json` for `company_motion_failure` (`motion_initial_bind_timeout` → **F1**).
2. Check server `company_motion_participants` (`participant_traffic()`):
   - `BBS.channel_bindings`: `0` → **F1** (never bound); `>= 2` → check whether **F2** dropped `pilot_roster` on retry.
   - `BBS.view_updates` and `BBS.nonempty_view_updates`: if `0` while `EST.samples_accepted == 1260` → confirms **F3** (local docked/crewed peer rejection) and/or **F4** (sampler fault disabled `observe()`).
   - `EST.nonempty_view_updates`: if `0` as well → confirms **F3** symmetrically on both clients.
3. Check `BBS`'s X4 log for `AUTH_COMPANY_MOTION_SOURCE_FAILED` (would confirm **F4** killing `observe()` if unsplit in `977e3620`).

## Offline Verification (Synthetic Only — NO Live X4 Run, ZERO Production Changes)

- `tests/test_authority_late_join_relay_observer.py`: **6/6 OK** (`0` skips, `2.18 s`, Windows Python `3.12.10` + `lupa.luajit21`), exercising the real Python relay/observer/TLS modules and real Lua modules (`company_observer_stream.lua`, `company_cockpit_observer.lua`, `company_motion_source.lua`).
- Unchanged existing suites (`test_authority_company_motion_reconnect.py`, `test_authority_company_motion_service.py`, `test_authority_company_motion_source.py`, `test_authority_company_motion_tls.py`): **67/68 OK** (`0` skips; 1 pre-existing Windows `GetTickCount64` coarse-resolution `time.monotonic()` collision on back-to-back `publish(1)`/`publish(2)` in unchanged `test_verified_npc_uses_existing_visible_snapshots_without_pilot_authority`).
- `git diff --name-only 61d0d0fc`: strictly new test & report files only (zero production code edits).
