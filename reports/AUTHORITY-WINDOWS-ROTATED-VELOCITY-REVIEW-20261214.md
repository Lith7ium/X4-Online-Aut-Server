# Windows traces: velocity of a rotated ship, at speed, across a zone boundary and at STOP

14 December 2026. Offline review of existing traces only; no X4 launch. All traces are native Windows Steam
build `27093066` (X4 9.00), loopback, one observed ship, level flight (yaw only, no pitch or roll).

**No mismatch in the crossing path. The converted velocity matches the real movement of the ship; the raw
`$ship.velocity` does not, because X4 gives it in the ship's own axes.** Every place in the repository's
crossing path that uses the raw value converts it first.

## The trap: input and output use different axes

| | Axes | Evidence |
|---|---|---|
| `set_object_velocity` (input) | zone/sector | a command heading 35.0° moves a ship with a 35° nose along 35.0°, not 70° |
| `$ship.velocity` (output) | ship | raw value is `0,0,speed` at every nose heading when the ship flies forward |

So a velocity read with `$ship.velocity` must not go back into `set_object_velocity` without conversion.
The error would be 2 x speed x sin(heading / 2). For 3,100 m/s at 35° that is 1,864 m/s, or 31 m per 60 FPS
update. At heading 0° both are equal, so a test with an unrotated ship cannot show the mistake.

## Method

Playback writes a position and X4 then moves the ship by itself until the next read, one update later.
`actual - target` in a readback is therefore the ship's own movement. I compared its direction with the
acknowledged velocity after conversion, with the ship's nose and with the raw velocity read as if it were
in sector axes. Five runs: the 60 to 90 m/s turn run and four replays of the recorded 1,370 m/s flight.

## Result

130 one-update moves with a rotated ship, nose heading 7.7° to 55.0°, speed 12 to 1,370 m/s:

| Real movement compared with | Median | Largest |
|---|---|---|
| Converted velocity | 0.004° | 0.124° (*) |
| Raw velocity read as sector axes | 55.0° | 55.1° |

- Sideways distance between the movement and the converted velocity: median 0.2 mm, largest 3.4 mm.
- (*) One sample is 1.42° from the acknowledged velocity but 0.003° from the next command. That command took
  effect between the write and the read. The other angles above 0.1° are at low speed, where the move is
  short and position rounding dominates.
- 10 samples were taken while the ship turned and its nose lagged its velocity by 0.4° to 5.7°. The ship moved
  along the converted velocity, not along its nose. Writing a new heading did not turn the velocity.
- 15 separate MD probes: the converted value equals speed along the FFI heading within 0.001 m/s. The raw value
  differs from it by up to 1,023 m/s.

## Zone boundary

In all four replays the ship crossed at heading 55.0° and 328 m/s. The last readback before the boundary is
within 0.002° of the converted velocity. Two replays (4 and 5) continued in the new zone; their next
readbacks are within 0.07° and 0.02° (3 mm sideways). The other two (3 and 6) stopped at the boundary, the
refusal already reported on 4 December, which was not a velocity-axes fault.

## STOP

Five production STOPs with a rotated ship (three at 35°, two at 55° just past the boundary):

| Heading | Speed before | Return to the written position | Offset from it | Zone kept | Heading afterwards |
|---|---|---|---|---|---|
| 35.0° | 89.8 m/s | 1.144 m | 0.30 mm | yes | 35.0° |
| 35.0° | 59.8 m/s | 0.819 m | 0.29 mm | yes | 35.0° |
| 35.0° | 59.8 m/s | 0.733 m | 0.45 mm | yes | 35.0° |
| 55.0° | 328 m/s | 4.068 m | 0.24 mm | yes | 55.0° |
| 55.0° | 328 m/s | 3.347 m | 0.42 mm | yes | 55.0° |

Each return is 10 to 14 ms of travel, about one update. Later probes, up to 22 s after STOP, show the same
position and heading and zero speed. STOP only uses the size of the velocity, which is the same in both axes.

## Code checked

| Code | Raw velocity converted? |
|---|---|
| `company_cockpit_velocity.lua` SET and STOP receipts, and `acked_velocity` for playback | yes; a raw value would also fail the 5 % SET check |
| `company_hull_playback.lua` readback compensation | uses the converted `acked_velocity` |
| `npc_cockpit_observer.lua`, `tools/dev/authority_company_native_velocity.lua` | yes |
| `source_motion_sampler.lua` (pilot side) | not needed, it derives velocity from sector positions |
| `tools/dev/authority_windows_warp_crossing.lua` | yes for the hold speed; `*_local` fields and the `before_vel` log line are raw ship axes |

## Not covered by the traces reviewed here

**Update, 15 December:** run 9 tested the first point. The warp resets the heading to 0° and keeps the direction of
travel. See `AUTHORITY-WINDOWS-WARP-HEADING-20261215.md`.

- **A stock `<warp>` of a rotated ship.** Runs 1 to 8 all used an unrotated ship, so raw and converted velocity
  were equal there. `ApplyPose` in `company_ship_pose.xml` and the dev warp fixtures give `<warp>` a position but
  no `<rotation>`. Whether X4 then keeps the heading, and whether the kept velocity stays in sector axes, is
  not shown by these traces.
- Pitch and roll, and zones or sectors that are themselves rotated. The velocity cue refuses a SET in those.

## Ready for the first point

The warp crossing fixture now has `--warp-ship-yaw DEG`. It turns the staged ship, checks the heading before
launch, and records the nose, converted and raw velocity headings after the warp, during the hold and after
STOP. It also records the ship's travel between two MD positions, which does not depend on a velocity read.
The crossing warp itself still gets no rotation, as in `ApplyPose`. Without the option nothing changes.

Offline tests only, against a fake world: 21 fixture tests pass and 1 is skipped; of 182
`test_authority_windows*` tests 180 pass and 2 are skipped. The new Stage branch has not run in X4. A run needs one launch and a go.
