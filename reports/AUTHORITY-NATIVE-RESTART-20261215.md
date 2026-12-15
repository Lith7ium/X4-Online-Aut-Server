# Native provider restart on Fedora, 15 December 2026

The GOG provider at `965076cd` loaded the confirmed world from a
previous run using the new native `--world-directory` option. The
[private playtest](AUTHORITY-PRIVATE-PLAYTEST-20261215.md) stays on
`449f4992` with its existing single-run shortcuts.

## What ran

1. Copy the marked seed and the first completed provider run into
   separate private directories. Run 1 had served the ship list and
   saved a paused world after the client left before ship selection.
2. Start a native persistent provider with that seed and history on
   Fedora. Bind only to loopback. Check that the run cursor advances
   to 2 and a second owner cannot acquire the directory lock.
3. Compare the marker inspected by X4 after loading with the manifest
   for run 1. Check the TLS peer certificate against the local test
   certificate. Stop the supervisor with SIGTERM without joining.
4. Check the result, empty checkpoint directory and input checksums.
   Copy the resulting cursor and run 2 evidence to a separate copy of
   the history on Bazzite. Run the same source selector in preflight
   mode and assert that it leaves the next run directory absent.

## Results

- Run 2 selected `checkpoint-f01804e3ccdd4a97846db3c5ed93c080`.
  The published and confirmed pointers matched. X4 reported the
  expected saved marker. The TLS certificate matched.
- The supervisor exited successfully with a paused world, no owned
  processes left and no new checkpoint. The original inputs remained
  unchanged apart from the expected cursor advance.
- Preflight selected the same confirmed save for `run-000003` in
  31.3 seconds on Bazzite. This measures history validation alone.
  Run 3 was never started. The selector checks each prior saved run,
  so longer histories will take more time.

| Evidence | SHA-256 |
| --- | --- |
| Confirmed save loaded by run 2 | `39795e832244a3f379c2bdda21ce5589bb2efd05d6567553d40ff7ed2cf548d5` |
| Run 1 result | `4fba1e61a53d43702116026a9bea961d63d5ca386e3c5d734c1c152965dc98ec` |
| Run 2 result | `f4cb35c7ac2924cf960de6dacb9d996bdadf108642d3a67f2dff1dad7992c6e5` |

This first case covers a clean restart and an idle shutdown.
The [operator instructions](../docs/AUTHORITY-SERVER-PACKAGE.md#automatic-restart-on-a-native-linux-host)
describe how to preserve the seed and history. Incomplete runs block
automatic recovery.

## Loading a world after a real flight and downloading it again

A separate test started with the [14 December seat change](AUTHORITY-SEAT-REENTRY-20261214.md).
The original Linux X4 client had left BBS-493, joined EST-929, flown,
braked and left the session. The last confirmed save was
`checkpoint-35fd07972e144cc7bd00a204004fd473`. The archive on Bazzite
had the save and supervisor result. The original matching Fedora run
supplied the missing Mission Director XML files and profile content
list for the recovery check. Both supervisor result hashes matched.

On a private copy, the provider at `965076cd` followed the seed and
run history. GOG X4 loaded that save and reported its marker. A
scripted client on Fedora verified TLS, found both ships, reserved
EST-929 and used the session download grant. The 17,272,243-byte
download took 39.19 seconds from connection setup through staging,
including X4 saving the paused world. The client disconnected before
requesting a game load. No second cockpit was simulated.

The downloaded file passed marker and registry checks. Its bytes
matched the newly confirmed server save. Both ships were in
`cluster_06_sector002_macro`. Distances below are in metres.

| Ship | Change since before EST flew | Saved to downloaded | Last pilot sample to downloaded |
| --- | ---: | ---: | ---: |
| BBS-493 | 0 | 0 | 0.000375 |
| EST-929 | 223.862 | 0 | 0.824035 |

The difference on EST already existed before restart. The tool at
`96ee51c0` shows BBS in a separate `earlier_observation` field. The
final-window result for BBS remains unknown. Only EST was piloted in
that window. The earlier reading alone cannot tell whether a later
order moved an unoccupied ship.

The supervisor stopped paused with no owned processes remaining.
The original seed and run files passed their checksum checks.
A third-run preflight on Bazzite selected the freshly downloaded
checkpoint as its source and left the next run directory absent.
It took 46.3 seconds to check the seed and both saved generations,
compared with 30.4 seconds for the seed and the first run in this
case. These are individual timings on the same host.

| Evidence | SHA-256 |
| --- | --- |
| Original flight save | `064391b87d5bcf94448790449a8988948ee54256b877b2cf979e783050c4143d` |
| Downloaded checkpoint `af6be1dd654449f8938bd7875108568a` | `8989b41fc3cc7072c3fef225baa75e92dd813866cbcf1a1aa4fa2cb2814a2c49` |
| Closed supervisor result | `98389840a7dbeadcf670fc4856e782d90d571b62f167ac13c49e860ce6888b0a` |

## Rejoining in X4 after another cold start

The next case used a fresh copy of the preceding two completed runs.
The native Fedora GOG server selected `af6be1dd` automatically for
run 3. Its source hash matched the previous client's download. X4
reported the expected marker. The server used an internal LAN port.
The evening playtest endpoint stayed offline.

One Bazzite Steam X4 process ran client revision `2d20f474` in an
isolated profile on a private display. Scripted keyboard and mouse
input opened Multiplayer, added the server and selected EST-929.
The displayed fingerprint matched the test certificate and a
separate TLS probe. The client took 39.38 s from waiting for the
world to offering ship selection. Both sides recorded one admission.

- Fedora published `f32371dc` for the join. The client's downloaded
  bytes matched the server save. The staged digest matched and X4
  reported the loaded marker. The launcher continues to report
  `exact_loaded_file_proven=false`.
- X4 gave the pilot control of EST-929 (#1078). The first acknowledged
  ship position differed from the previous download by 0.000061 m.
  The pilot accelerated to a sampled peak of 277.133 m/s, covered
  1,207.491 m, braked to rest and returned to the title. The menu
  session ended and the temporary descriptor was removed.
- All 465 acknowledged samples had the expected ship, sector and
  generation. Their sequences increased and the provider counted
  465 accepted samples. The native position writer verified 12 writes.
  It dropped one expired sample (#247, age 4.20 s after inspection).
  Both ends and the pause readback agreed on the last sequence, #467.
- Fedora paused and published `a7a20e94` after the pilot left.
  The last accepted Z was 2,483.629150 m. The final server inspection
  read 2,483.194 m through Mission Director and 2,483.193848 m through
  the UI. Both are within the writer's existing 1 m tolerance. The
  saved position exactly matched Mission Director on all three axes.
  The 0.435 m difference from the client was already present at pause.
- Both processes closed cleanly with no owned processes remaining.
  Checksums verified the original inputs. The temporary listener closed.

| Evidence | SHA-256 |
| --- | --- |
| Download for the native join | `e5a817640933c5e207728c20584749f2c6cf36ca3961fbd28a49ec79e21775fe` |
| Save after returning to the title | `afb627543b45530d0c1384374ce0492952b7b71094374aea452affba4f4f70de` |
| Closed run 3 result | `d2bcfe3bafeb1d348803a4aea678ac8f5c721d2c1a5bde8b8dff21b7053e60ba` |

This case verifies one Linux pilot resuming from the previous flight
and saving further progress. Run 3's new save was inspected offline.
No Windows client, second pilot or Internet path participated.

## Checking a longer history before startup

An offline comparison on Bazzite selected the successor of run 3
from the same seed and three saved runs above. Each measurement used
a fresh Python process and timed `provider_paths` in preflight mode.
All selected `a7a20e94` as the source for run 4. No run was allocated.

| Implementation | Elapsed | Registry and marker XML passes across four saves |
| --- | ---: | ---: |
| `2c932810` | 61.66 s | 16 |
| Shared checks, before the final pointer comparison | 39.79 s | 12 |
| `5567f448` | 39.57 s | 12 |

These are single observations of source selection. They exclude X4
startup and player connections. The pass count covers reads through
the registry and marker parser. General XML validation is separate.

- Each store reuses its last successful XML validation only after
  checking the compressed bytes again and matching the exact generation
  and manifest digest. A new process starts with no cached validation.
- Recovery reads the independent marker cue during the registry's MD
  pass and resolves its own string reference in the script pass. It
  checks the save digest and both pointers again after ledger checks.
- The number of saved runs still affects startup time. Keep the whole
  history with the original seed. The 172 focused tests include
  malformed markers, changed saves and pointer replacement.
