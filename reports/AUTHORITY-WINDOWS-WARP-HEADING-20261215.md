# Windows runs 9 and 10: a stock sector warp resets a turned ship's heading unless it gets a rotation

15 December 2026. One native X4 launch, native Windows Steam build `27093066` (X4 9.00), disposable profile 45854,
fixture at `f1a4b814` with `--warp-crossing --warp-ship-yaw 55`. One pilotless ship, level, no playback or receiver.
Asked for by Astra on 15 December, 00:00. Run 10 (01:05, profile 45855, `b6204c5d`) repeated it with
`--warp-keep-heading`, as Astra asked at 01:00.

**X4 turned the ship from 55° to 0° in the warp. Its direction of travel, speed and zone were right.**
The crossing warp gives X4 a position and no `<rotation>`, exactly like `ApplyPose` in `company_ship_pose.xml`.
Runs 1 to 8 used a ship already at 0°, so they could not show this.

## Before and after the crossing

| | Heading (nose) | Direction of travel | Speed | Zone |
|---|---|---|---|---|
| Staged, at rest | 55.0° | none | 0 m/s | A `0x5b061` |
| Last read before the warp | 55.0° | 55.0° | 316.7 m/s | A `0x5b061` |
| First MD read after it | **0.0°** | 55.0° | 327.7 m/s | B `0x594f9` |
| Next update | 0.0° | 55.0° | 327.3 m/s | B |
| End of the 0.3 s hold | 0.0° | 55.0° | 306.7 m/s | B |
| After STOP, and 0.5 s later | 0.0° | none | 0 m/s | B |

- **Refusals:** none. First attempt, destination SET dispatched and acknowledged, no project errors.
- **Warp:** 4.37 m, to 0.25 m past the boundary. MD and FFI positions agree within 0.4 mm.
- **Direction of travel** is confirmed by two MD positions one update apart: 54.95° over 1.84 m.
- **Speed** rises by 11 m/s because a warp puts a braking ship back at its SET speed, as in runs 7 and 8.
- **STOP:** accepted, 0.4 mm from the written position, returned 1.64 m (about one update), zone and heading unchanged.
- The ship then flies sideways: nose at 0°, moving at 55°. The raw `$ship.velocity` changes from `0,0,317` to
  `268,0,188`, so only the converted value is the same before and after. That conversion worked here.

## Run 10: the same warp with the ship's own rotation

The Warp cue reads the ship's sector rotation and passes it as `<rotation value="$rotBefore"/>`. Everything else is
as in run 9.

| | Run 9, no rotation | Run 10, own rotation |
|---|---|---|
| Heading, staged and just before the warp | 55.0° | 55.0° |
| Heading, first MD read after it | **0.0°** | **55.0°** |
| Heading, hold and after STOP | 0.0° | 55.0° |
| Direction of travel after the warp | 55.0° (two positions: 54.95°) | 55.0° (two positions: 54.97°) |
| Raw `$ship.velocity` after the warp | `268,0,188` | `0,0,328`, along the nose again |
| Speed before / after the warp | 316.7 / 327.7 m/s | 316.8 / 327.7 m/s |
| Zone before / after | A / B | A / B (`0x5b05d` / `0x594f5`) |
| Warp distance | 4.37 m | 4.72 m |
| Refusals | none | none |
| STOP | accepted, 0.4 mm, zone kept | accepted, 0.3 mm, zone kept |

Run 10 passed on the first attempt. MD and FFI agree within 0.3 mm, there were no project errors, protected files were
unchanged, X4 closed and the temporary game view was removed.

## What this means for production

- `ApplyPose` is the only stock `<warp>` in `src`. It runs for `apply` and `transfer`.
- Its request and its `verify` reply carry x, y and z only. The heading loss would pass verification unnoticed.
- I did not check whether a later step on the server restores the heading, or test a ship with a pilot.
- Cockpit playback is not affected: it writes positions with their heading, and the 4 December replays kept 55.0°
  across the boundary.

## Fix shown in the fixture, not in production

Read the ship's rotation right before the warp and pass it: `<rotation value="$rotation"/>` inside `<warp>`. X4's own gate
script (`aiscripts/move.gate.xml`) passes a rotation to its warp in this form. It needs no protocol change. Run 10
shows that it keeps the heading in the fixture's crossing warp. `ApplyPose` itself is unchanged and not tested; Astra
takes that change.
Offline tests: 21 fixture tests pass and 1 is skipped; of 182 `test_authority_windows*` tests 180 pass and 2 are skipped.

## Limits

One run each, yaw only, one ship type, one sector, a ship without a pilot. Pitch and roll are probably reset too, but that was not measured.

## Evidence

Not in Git. Both runs: protected files unchanged, X4 closed, the temporary game view removed.

- Run 9, `.local/cobalt-warp-crossing-9`: `result.json` sha256 `8c923fbf3240...`, `neon-cockpit-vel.log` `88798feea27e...`.
- Run 10, `.local/cobalt-warp-crossing-10`: `result.json` sha256 `d905bc476c80...`, `neon-cockpit-vel.log` `e7027ffc6c7b...`.
