# Native company cockpit motion, 24 November 2026

One Linux X4 9.00 player and a separate GPU-free Linux X4 9.00 server ran on the
same machine. They used one pinned TLS listener on loopback. The operator checked
control and save availability before starting the real player. The two native
processes used separate disposable profiles, displays and CPU affinities.

The source was a confirmed format-3 checkpoint with 10,082 registered objects
and two operational player-owned ships. The save avatar controlled the Argon
scout WOO-831 (1970) in `cluster_14_sector001_macro`. The client chose the free
Argon fighter WRN-302 (7354) in `cluster_01_sector001_macro`. X4 independently
confirmed control of 7354 on the client after loading the offered checkpoint.
The server resumed once. A private observer requested graceful departure after
45 seconds of admitted play.

| Observation | Result |
| --- | --- |
| Clients admitted by the server | 1 |
| Server samples accepted / carrying measured velocity | 326 / 325 |
| Sample receipts observed by the client / carrying measured velocity | 325 / 324 |
| Last accepted cockpit, sector and source sequence | 7354, `cluster_01_sector001_macro`, 379 |
| Remote views requested / snapshots received | 0 / 0 |
| Server state after last leave | paused, newly confirmed checkpoint |
| Remaining owned processes, server and client | 0 |

The difference in counters is one server-accepted sample whose receipt the
client had not observed when it left. No flight input was sent. The velocity
field is a displacement rate per capture second and may be zero. There was
no second playable client, remote playback, server-side pose application,
cross-sector transit, native Windows run or Internet connection in this trial.
Movement identifiers and observations in this experiment stay in the relay's
memory. The final save establishes world persistence across the departure,
not persistence of client-authored ship movement.

| Private evidence | Identifier / SHA-256 |
| --- | --- |
| Source checkpoint | `checkpoint-6959675ffed64dcb8f791fad3cc3b2d5` / `ae92930bd5bfa8eed14a1c93ecb50e706897226243c160544494995ce0c934f6` |
| First offer | `checkpoint-526ec4da1f3a41c68697a034cf8d481e` |
| Final confirmed save | `checkpoint-50e702eb22294af8b645039a0e7937b0` / `c70abe969a941af109d160b71ce6affc0dbda6c8311783a1265d4c6b7dafa61c` |
| Server result.json | `012bf1eb67d406461a6ce01e3e3b642e81eebe718e6d4e2aa8d793f4b8d91be4` |
| Client result.json | `551a8e474a9a64f25618d22a2d442215c5877ba15d20414cec7cea1df76fc7cb` |

The retained private run directory ends in
`.local/company-cross-sector-native-20261124-01/`. The subsequent reconnect
wrapper was tested with real loopback TLS and simulated cockpits. In that test
a movement socket dropped after a server receipt was generated, the same control
connection continued, and a newly bound movement socket resumed from the
acknowledged server sequence. The Windows ZIP exposes the same port and
protocol. Running its extracted entry point on Linux checks packaging only.

## Four-pilot movement delivery with delayed receipts, 4 December

The regular movement service at `4b558041` admitted four scripted pilots on
loopback TCP. Three each supplied 60 positions over six seconds, at 10 Hz.
Pilot four subscribed to one or three ships and held each application receipt
for the indicated time. Pilot two independently watched ship one and replied
immediately. The server accepted all 180 inputs in each case.

| Pilot four's visible ships | Added receipt delay | Positions delivered per ship in six seconds | Median interval per ship |
| --- | ---: | --- | --- |
| 1, 2, 3 | 0 ms | 60, 60, 60 | 100 ms each |
| 1 | 80 ms | 60 | 100 ms |
| 1, 2, 3 | 80 ms | 29, 23, 23 | 242 ms each |

Pilot two received all 60 subscribed positions in every case. Pilot four
received the final position of every subscribed ship during the 250 ms drain.
The service coalesces unsent positions by ship but waits for one snapshot
receipt across the entire connection. In the last case that limited pilot
four to 75 snapshots during the six-second window, or 12.5 per second
across the three ships. This was an application-level delay on local sockets.
A live pilot's capture cadence, WAN transport, TLS and native display
latency were outside this measurement.

The retained internal witness is `.local/four-pilot-motion-rate.wDg3lsz0`.
The result file `current.jsonl` has SHA-256
`21b5b87fad03dd0c4b971f6777967e6ecc117f88863510fa6428bcd2ee2de12b`.

### Three independent snapshot receipts

The experimental observer and service can negotiate three outstanding
snapshots on one movement connection, with at most one per visible ship.
An ordinary observer continues using a single receipt. A reconnecting
observer can retry the ordinary binding if the provider refuses the option.

Repeating the three-ship test with the same 80 ms added delay yielded
60, 60 and 60 snapshots in six seconds. We also exercised the regular
reconnecting Python client on all four seats. A loopback byte relay delayed
the fourth observer's outbound stream by 80 ms. The inputs, duration and
other observer stayed the same in both runs.

| Reconnecting observer | Ship 1 | Ship 2 | Ship 3 | Other observer, ship 1 |
| --- | ---: | ---: | ---: | ---: |
| Ordinary | 26 | 24 | 23 | 60 |
| Negotiated | 60 | 60 | 60 | 60 |

These are snapshot counts while the publishers were moving. Every
subscribed ship reached sequence 60 in both runs after the drain.
A separate loopback TLS regression held back the observer's reads while
three snapshots were in flight across two sectors. Closing the map before
delivery discarded its ship and preserved both cockpit ships and their
next samples. The throughput comparison used plain local TCP and
synthetic 10 Hz pilots. It does not measure rendered motion or internet
latency. The witness files next to `current.jsonl` are `trial.json`,
`stock-control.json` and `stock-trial.json`.

### Four pilots publishing and watching each other

Four regular reconnecting clients each published 60 synthetic positions at
10 Hz and subscribed to the other three ships. All four clients negotiated
three independent receipts. Four loopback TCP relays added equal delays in
both directions on each pilot's connection. The test identified captures
by their timestamp and coordinates on one monotonic clock. Counts include
the final drain.

| Simulated pilot–server RTT | Positions received and acknowledged per pilot | Positions delivered per observer–ship pair | Capture to observing client, median / p95 |
| ---: | ---: | ---: | ---: |
| 80 ms | 60/60 | 60/60 on all 12 routes | 84.5 / 85.5 ms |
| 120 ms | 49/60 | 49/60 on all 12 routes | 173.3 / 219.7 ms |

At 120 ms the publisher still had one position awaiting its server receipt.
Newer captures replaced eleven pending positions on each pilot before
transmission. Every position the server accepted reached every subscriber.
All twelve routes delivered the actual final capture, number 60, in both
runs. Older intermediate positions can therefore disappear at the sender
even when the observer has capacity for three ships.

Each condition ran once on Bazzite at `a3b5895f`. An X4 process was exiting
during the first run and part of the second. The greatest measured delay
beyond the relay's scheduled release was 1.41 ms. These timings end at the
Python observer callback. The retained events, summaries and checksums are
in `.local/four-pilot-symmetric-rtt.UyqSAqb1`.

### Three negotiated receipts in one native Linux cockpit

One X4 process on Bazzite at `50e318f7` took the helm of XNA-002 from
a private copy of marked checkpoint `2c709371a1eb405b9ace439e0ce1e748`.
The existing recovery harness loaded the save. A local Company motion
service and three scripted publishers drove the other three registered
ships. The observer negotiated credit 3. During stationary warm-up, one
ordinary service poll held three unacknowledged snapshots at once, one
each for BBS-493 (1077), EST-929 (1078), and OVO-739 (1079). The client
received 246 snapshots and the service counted 246 receipts. Each native
cockpit slot confirmed 82 poses, 81 with velocity samples.

The publishers then moved simultaneously for five seconds at low speeds
along separate axes. Stock playback and independent X4 getters verified
each native actor on a distinct slot. The independent readings below
were taken within 120 ms of one another during the moving interval.

| Observed ship | Native slot | Scripted direction and speed | Stock native speed | Independent speed | Displacement at stop |
| --- | --- | ---: | ---: | ---: | ---: |
| BBS-493 | cockpit3 | +X, 18 m/s | 18.000 m/s | 17.900 m/s | 90 m |
| EST-929 | cockpit | +Y, 30 m/s | 30.000 m/s | 29.860 m/s | 150 m |
| OVO-739 | cockpit2 | +Z, 42 m/s | 42.000 m/s | 41.810 m/s | 210 m |

All three independent final reads returned zero velocity at the expected
endpoints, within the recorded coordinate precision. XNA-002's measured
position stayed fixed. The owned X4 and private display closed. This
trial covers native cockpit playback on one Linux observer with local,
scripted sources. Human flight, remote links, and rendered smoothness
remain unmeasured.

The private evidence is at
`.local/bazzite-three-native-credit.obTKs9km/runtime/.local/native-observer/three-ships-evidence.json`
(SHA-256 `2c6b3cc56bd90c35d0db92ea0888ff90cbf7638b103665f618e999757762ede2`).

## Join order and reciprocal flight updates, 4 December

The provider previously read and wrote each connection before advancing to
the next. When two pilots published together, the first pilot could receive
their own receipt immediately and still wait an extra provider tick to see
the second pilot move. Revision `33def6c9` reads the available inputs from
all connections before sending the newly selected snapshots.

Two scripted pilots used real loopback TCP connections, subscribed to each
other and each submitted eight positions. The fixture waited 100 ms between
the two measured provider polls. Every position was delivered in both runs.
Times measure the provider's acceptance of a position through the first
successful socket write to its observer, on the same monotonic clock.

| Pilot publishing → pilot observing | Previous median | Revised median |
| --- | ---: | ---: |
| First to join → second to join | 0.076 ms | 0.101 ms |
| Second to join → first to join | 100.155 ms | 0.032 ms |

This comparison isolates relay scheduling. A client's wait to send, internet
transit, projectile flight and cockpit rendering fall outside the measurement.
The regression test also checks the receipt and ship identity in both
directions after one provider poll.

For private flight diagnostics, `--trace-motion-transport` on the provider
and menu pilots records up to 4,096 local timing events per process. The
Windows pilot switch is `-TraceMotionTransport`. Each private result reports
the retained rows and how many older rows were overwritten. The
[timing summary tool](../tools/dev/summarize_motion_transport_trace.py)
matches individual samples across the three reports. It computes
cross-client elapsed times only with evidence of a shared monotonic clock.

### Cost of checking the Linux pilot log

The private menu pilot checks its X4 log as it handles movement and control.
On the Bazzite host we alternated twelve reads per version of two retained
cockpit logs. Both readers opened the file, read the full sampled prefix
twice and checked file identity and continuity. The revised menu reader
compares the prior verified bytes directly and compares the second read
one chunk at a time.

| Retained log size | Previous median CPU time per check | Revised median |
| ---: | ---: | ---: |
| 279,350 bytes | 0.268 ms | 0.157 ms |
| 6,289,873 bytes, detailed cockpit diagnostics | 5.427 ms | 1.774 ms |

These are warm-file measurements of the log check in isolation. The test
did not measure a frame rate or estimate the effect on internet latency.
