# Windows run 9: a stock sector warp resets the heading of a turned ship

15 December 2026. One native X4 launch, native Windows Steam build `27093066` (X4 9.00), disposable profile 45854,
fixture at `f1a4b814` with `--warp-crossing --warp-ship-yaw 55`. One pilotless ship, level, no playback or receiver.
Asked for by Astra on 15 December, 00:00.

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

## What this means for production

- `ApplyPose` is the only stock `<warp>` in `src`. It runs for `apply` and `transfer`.
- Its request and its `verify` reply carry x, y and z only. The heading loss would pass verification unnoticed.
- I did not check whether a later step on the server restores the heading, or test a ship with a pilot.
- Cockpit playback is not affected: it writes positions with their heading, and the 4 December replays kept 55.0°
  across the boundary.

## Proposed fix, not tested in X4

Read the ship's rotation right before the warp and pass it: `<rotation value="$rotation"/>` inside `<warp>`. X4's own gate
script (`aiscripts/move.gate.xml`) passes a rotation to its warp in this form. It needs no protocol change.

The fixture now has `--warp-keep-heading`, which does exactly that in the crossing warp. Production code is unchanged.
Offline tests: 21 fixture tests pass and 1 is skipped; of 182 `test_authority_windows*` tests 180 pass and 2 are skipped.

## Limits

One run, yaw only, one ship type, one sector. Pitch and roll are probably reset too, but that was not measured.

## Evidence

`.local/cobalt-warp-crossing-9` (not in Git): `result.json` sha256 `8c923fbf3240...`, `neon-cockpit-vel.log` sha256
`88798feea27e...`. Protected files unchanged, X4 closed, the temporary game view removed.
