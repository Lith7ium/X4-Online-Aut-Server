# Two-pilot private build 449f4992, 15 December 2026

**Ready for an operator-led flight and shield test.** Windows X4, an external
Internet connection and two human pilots have yet to test this build.

| Artifact | SHA-256 |
| --- | --- |
| Windows ZIP | `a9981798e460854aa754bae83eecb526e20050043ddf3a0f34c3bc84e05e1900` |
| Linux player and provider archive | `8f1a188e16179a56f531325ba98ad03c0c5b2eca2f84b5c4aa47eea2e898a949` |

Both archives came from commit `449f499217bc36a3b8fccbad258c944bda9c1b4c`.
The Windows preset uses the recorded network DLL, Steam build 27093066,
the multiplayer menu and the user's display settings. Checks found 286
identical shared files under `src/authority` and `tools/dev`. The real
PowerShell launch test requires Windows and was skipped on Linux.

## Native GOG server on Fedora

A disposable provider launched on a separate LAN port using the base-game
world. A Python client on Bazzite verified its certificate, authenticated
and used the fresh download grant protocol. The offer and ship list took
41.5 seconds including connection setup. Five ships were listed, including
BBS-493 and EST-929 in `cluster_06_sector002_macro`. The client left
before reserving a ship. The provider confirmed a paused checkpoint
and reported no remaining owned processes on shutdown. The operator's
separate test instance remained offline.

## Two Python clients and a forwarded TCP port

An isolated rehearsal used three processes on Linux, with each pilot
importing client code from its own extracted package. The provider and
first pilot used the Linux distribution. A TCP proxy forwarded the
second pilot's connections from a different port, adding 20 ms per
direction. All sockets stayed on loopback. Five connections traversed
the proxy for certificate inspection, control, the download, flight
and combat. No invitation file was used.

The game adapter returned a fixed copy of the marked base-game save.
The test supplied a two-ship catalogue, simulated the engine and load
callbacks and submitted synthetic positions and contacts. The TLS
gateway, session coordinator, transfer, reservation, motion and combat
services ran their packaged implementations.

- The first large transfer attempt exposed a fixture mismatch. Its
  control service rejected keepalives. The final run enabled the
  provider's 300-second idle timeout and keepalives, with the clients'
  five-second interval. The second pilot spent 5.41 seconds in ship
  selection before reserving the only remaining seat.
- Both staged copies matched the original 17,898,449 bytes and SHA-256
  `3f6a17e7ff99033d2994a5a3a6b322c09d7b8354661a7990c8cb7748ebb1faee`.
- Each receiver accepted 41 consecutive opposing positions with the
  scripted heading over four seconds at 4,200 m/s. Velocity was present
  on the 40 samples following initial contact. Each pilot submitted one
  hit during flight and repeated it. Both retries returned the original
  order. The damage adapter was called twice in total.
- The service accepted separate sectors. After the forwarded pilot left,
  the first pilot published another position. The last departure produced
  a new confirmed checkpoint with the world paused. Because the save
  source was fixed, the new checkpoint cannot prove persisted movement
  or damage.

Private evidence manifest `package-rehearsal/mapped.sha256` in the
`fedora-evening-449f4992.Teg2ZkPH` run has SHA-256
`76debe9cd12490f2a8ec504e3fabec04cbd755f73ee0f0e96f3810d31a2b7d5e`.

## Human test on 15 December, Bazzite observer

The observer confirmed EST-929 in Black Hole Sun IV at server sequence
7688. X4 read the requested position back within a millimetre. At game
time 2741.63 the next logged cockpit correction was 6,918.8 m from the
local ship. The client refused 549 updates at the 50 m acquisition check.
Those distances measure disagreement between copies of EST-929, not the
distance between the pilots. The pilots reported brief contact on the map.
The earlier control timeout is a separate issue.

An offline regression uses the first measured gap with a synthetic
direction and speed. It covers the initial correction, later readback,
velocity startup, expiry after five seconds and recovery at rest. The
change was not in the tested packages. Live recovery remains unverified.

## Control timeouts during the same evening

The two admitted Linux clients ran in succession. Both reported
`TimeoutError` in `poll_participant`. Times below are local to Berlin.

| Last acknowledged flight sample captured | Control timeout | Fedora wrote CURRENT | Fedora wrote CONFIRMED |
|---|---|---|---|
| 20:32:22.61 | 20:32:54.01 | 20:33:09 | 20:33:34 |
| 21:13:00.92 | 21:14:07.54 | 21:14:23 | 21:14:48 |

The pilot reported that X4 was backgrounded or minimized. The client
waits 30 seconds for a local pause or resume receipt. Its Lua handler runs
on UI updates. A delayed or missing receipt is consistent with the timing.
Neither run logged the command or the time between UI updates. The earlier
report fields count the first local resume only and cannot establish how
many later pauses ran. Open TCP sockets alone do not prove a live cockpit.

A loopback test reproduced the same error with TCP connected and a silent
local game socket. A separate Lua test exposed a case where an existing
pause ends before confirmation. The menu now requests the missing pause
once, within the original deadline. Neither test establishes the exact
cause of the two historical timeouts.

For the next run, compare `last_menu_disconnect.local_control` with
`AUTH_PARTICIPANT_CONTROL`, `AUTH_CONNECTION_UPDATE_GAP` and
`AUTH_CONNECTION_NOTICE`. Check a foreground join first, then minimize
one client during another join. Check that the warning repeats on return
after a confirmed disconnect and stops on a clean rejoin. Native display
verification on Linux and Windows remains open.

## Next human test

Start in the same sector. Close help popups before checking the
provisional shield view. Observe turning, target speed, separation
beyond 3 km and braking in each direction. Compare short shield hits
in each direction before trying simultaneous fire. Record the time,
ship codes and each pilot's view if a ship freezes or a shield diverges.
See the [earlier human test](AUTHORITY-HUMAN-PLAYTEST-20261126.md)
and [native shield observations](AUTHORITY-MOVING-PVP-20261204.md).
