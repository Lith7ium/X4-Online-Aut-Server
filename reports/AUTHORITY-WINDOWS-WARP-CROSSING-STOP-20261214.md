# Windows warp crossing: the 104 m STOP rollback and the position write that prevents it

14 December 2026, Windows Steam build `27093066` (X4 9.00, `634655`). Two X4 launches, each on a fresh
copy of the saved world: run 7 (`bd29e32a`, no position write before STOP) and run 8 (`fdf7707c`, with
production's position write). Loopback fixture, no live connection, no second pilot.

**Without the position write it persists: the ship really moves back 104 m; it is not a stale read.
With production's position write just before STOP it is gone: the ship stops within 0.4 mm of where the
write put it.** The rollback came from the dev fixture, which sent STOP without that write.

## Run 7: STOP without a position write

The ship crossed from zone `0x5b06b` to `0x59503` by a stock sector warp at 316.8 m/s. SET was
acknowledged in the new zone, the ship braked for about 0.3 s, then STOP was sent.

| Moment | Sector position (x, z) | Zone | Speed |
|---|---|---|---|
| Warp target, the last explicit placement | 742.215, 1719.734 | `0x59503` | - |
| Just before STOP acts (same MD cue) | 828.016, 1779.817 | `0x59503` | 306.4 m/s |
| STOP receipt | 742.215, 1719.734 | `0x59503` | 0 |
| Next native update | 742.215, 1719.734 | `0x59503` | 0 |
| 0.506 s later | 742.215, 1719.734 | `0x59503` | 0 |

- Distance from the pre-STOP position: 104.746 m in all three readbacks. Distance from the STOP receipt: 0.0000 m.
- MD and FFI agreed within 0.4 mm in both later readbacks, so two independent reads show the same place.
- Run 6 (`0459538a`) ended the same way: back at its own warp target, 104 m behind.

## Why

X4 returns a ship to its last explicit placement when a `constantvel="false"` velocity is set to zero.
Neon measured this on 27 November
([report, section on `anchor_live_pose()`](AUTHORITY-WINDOWS-COCKPIT-NATIVE-VELOCITY-20261127.md)).
A stock warp counts as such a placement, so the ship goes back to the warp target.

- Production: `anchor_live_pose()` in `src/authority/lua/company_hull_playback_x4.lua` writes the live
  position with `SetObjectSectorPos` just before STOP.
- This fixture up to run 7: `live_anchor()` in `tools/dev/authority_windows_warp_crossing.lua` only read
  the live position. The velocity module then refused the receipt as `stop_anchor_drift`, as intended.

Five STOPs in earlier native Windows runs used the production path. They ended 0.24 to 0.45 mm from the
anchored position, after a normal 0.7 to 4.1 m return for the frame between the anchor and STOP. Two of
those five were in the zone beyond the boundary.

## Run 8: the same crossing with production's position write

The fixture now takes the engine functions that `company_hull_playback_x4.lua` builds for X4 and does the
same read, zone check and `SetObjectSectorPos` write as `anchor_live_pose()` right before STOP. All other
steps and measurements are the same as in run 7.

| Moment | Sector position (x, z) | Zone | Speed |
|---|---|---|---|
| Warp target | 742.214, 1719.735 | `0x59505` | - |
| Position write, 103.0 m past the warp target | 826.598, 1778.824 | `0x59505` | 306.8 m/s |
| Just before STOP acts (same MD cue) | 828.016, 1779.815 | `0x59505` | 327.7 m/s |
| STOP receipt | 826.598, 1778.824 | `0x59505` | 0 |
| Next native update | 826.598, 1778.824 | `0x59505` | 0 |
| 0.508 s later | 826.598, 1778.824 | `0x59505` | 0 |

- All three readbacks are 0.4 mm from the written position. The velocity module accepted the receipt.
- The ship returned 1.730 m: its travel in the one update between the write and STOP.
- The position write put the braking ship back at its SET speed (306.8 to 327.7 m/s). The stock warp did the
  same in runs 6 to 8 (about 317 to 328 m/s).

## What this does and does not show

- Code that warps a ship and then zeroes its velocity must write the live position first, or the ship
  jumps back to the warp target.
- The write was tested about 0.3 s and 103 m after a stock warp, in one run, with one ship flying straight.
- The fixture has no playback session, so production's observer, guard and slot checks before the write
  were not exercised.
- No production code was changed.

Evidence stays on the Windows machine. Run 7: `result.json` SHA-256 `98f09da7...e9e8c69`,
`neon-cockpit-vel.log` SHA-256 `b74c3a03...1fe9159`. Run 8: `8a135db2...51fc52` and `51ee7e6b...d3cf39`.
X4 closed cleanly both times, protected files were unchanged, and the logs had no project errors.
