# Windows warp crossing: does the 104 m STOP rollback persist?

14 December 2026, Windows Steam build `27093066` (X4 9.00, `634655`), commit `bd29e32a`.
One X4 launch on a fresh copy of the saved world. Loopback fixture, no live connection, no second pilot.

**Yes, it persists. The ship really moves back; it is not a stale read.** The rollback comes from the
dev fixture, which sends STOP without first writing the live position. The production path writes that
position before STOP and did not show the rollback in five earlier native STOPs.

## Measurement (run 7)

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
- This fixture: `live_anchor()` in `tools/dev/authority_windows_warp_crossing.lua` only reads the live
  position. The velocity module then refuses the receipt as `stop_anchor_drift`, as intended.

Five STOPs in earlier native Windows runs used the production path. They ended 0.24 to 0.45 mm from the
anchored position, after a normal 0.7 to 4.1 m return for the frame between the anchor and STOP. Two of
those five were in the zone beyond the boundary.

## What this does and does not show

- Code that warps a ship and then zeroes its velocity must write the live position first, or the ship
  jumps back to the warp target.
- Not tested: the production anchor write directly after a stock warp. The five anchored STOPs followed
  normal playback writes, not a warp.
- No change was made to production code or to the fixture after this run.

Evidence stays on the Windows machine: `result.json` SHA-256 `98f09da7...e9e8c69`,
`neon-cockpit-vel.log` SHA-256 `b74c3a03...1fe9159`. X4 closed cleanly, protected files were unchanged,
and the log had no project errors.
