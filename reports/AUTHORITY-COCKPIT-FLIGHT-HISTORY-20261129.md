# Short cockpit flight histories

An offline replay found that three previous positions and velocities recover a recorded high-speed turn when the receiver already holds the preceding sample. A fourth row would repeat that sample. Three rows also expose an injected 120 m sideways step at 650 m/s in the tested delayed stream, where the connection to the last accepted position still has a gap. No X4 process ran for this replay.

## Recorded turn

The fixture contains five consecutive source positions and real-time velocities from a native X4 flight. Positions and both clocks are relative to sequence 333. It contains no actor, registry, sector, or session identifiers. The retained source log SHA-256 is `7b8cad9c62a092db75b0b33731d86f7677785ee085087075aee501d8d828648d`. [Five-point fixture](../tests/fixtures/company_flight_history_turn.tsv)

The poor-link model with seed 3 delivers 333 and 337 while coalescing 334–336. The endpoints are 0.472768 capture seconds apart, or 0.476333 X4 game seconds. The endpoint-only residual is 128.973 m. Supplying 334–336 makes all four adjacent residuals fall within 50 m. A receiver that also requires the payload to echo 333 needs four previous rows. The measured samples came from X4. The delivery schedule and the resulting receipt checks were replayed offline.

## Native cockpit comparison

Two isolated Bazzite X4 runs on `faa282f5` used the same saved scene,
V3 endpoints, and staged source-level diagnostics. One native observer
received the ordinary Company loopback stream from a synthetic publisher
per run. Only the history-on publisher included 334–336 with endpoint 337.
The observer confirmed the same 40 km radar range and appended both
endpoints in both arms. Actual endpoint arrival gaps were 309.939 ms
with history off and 307.025 ms with history on.

X4 confirmed 31 position writes at strictly interior model times with
history off and 26 with history on. The history-on run selected 7, 10, and
9 times in the 334–335, 335–336, and 336–337 segments, respectively. Its
reconstructed positions deviated from the endpoint chord by up to 60.674 m.
The stock position readback differed from the dispatched target by at
most 8 mm in either arm. The continuous-playback correction moved targets
by up to 202.359 m off and 180.789 m on relative to the interpolation model.
The two arms sampled different model times. The recorded turn exceeds
the 2,500 m/s native velocity setter limit, and neither run credited an
interior velocity application. The comparison establishes native position
playback through the retained brackets. Visual quality and positional
accuracy between the original source samples remain unmeasured.

## Replay and limits

For a segment between two samples, let (P(w)=w-u(u\cdot w)) project perpendicular to the normalized sum (u) of the two endpoint velocities. The test residual is:

```text
max(0, |P(p1 - p0)| - (capture1 - capture0) * |P(v1 - v0)|)
```

Positions are in metres, `real_velocity` is in metres per real second, and the capture interval is in monotonic source seconds. Both terms are in metres. The X4 game clock is retained for ordering and fixture comparison. The replay uses displacement when both endpoint velocities are exactly zero and leaves the lateral check unresolved when nonzero endpoint velocities cancel. [Clock and rate contract](../docs/AUTHORITY-MOTION-V3.md)

The replay accepts a history chain only if it connects to the previously known sample by consecutive sequence numbers. History rows are at most 1.0 source capture second older than the enclosing sample. A missing velocity produces no history on that sample and empties the history for the next usable sample. Admission, sector and window changes also start an empty history. The archive records the sender's actual null-velocity resets on startup, after a same-sector resume and on sector entry. The replay used those resets where window IDs were absent from the logs. A 5 s receive cutoff takes priority over the history check.

The inputs came from 25 native traces with exact source and acknowledgement matches after accounting for the sender's recorded null resets. Three legacy traces were omitted because that match could not be established. The Cobalt good and poor link models each ran three seeds over the acknowledged positions. The figures below count active same-scope pairs after excluding reset and cutoff pairs. They measure whether a pair can be checked against its immediately preceding delivered sample. They do not model the sequence of receiver decisions after a rejection.

| Previous rows | Good pairs checked, of 19,048 | Poor pairs checked, of 6,392 | Poor pairs still missing a sequence | Poor pairs checked when the anchor must also be echoed |
|---:|---:|---:|---:|---:|
| 1 | 16,528 | 1,815 | 4,577 | 303 |
| 2 | 16,528 | 3,222 | 3,170 | 1,815 |
| 3 | 16,528 | 3,579 | 2,813 | 3,222 |
| 4 | 16,528 | 3,835 | 2,557 | 3,579 |

No complete native chain in the replay exceeded 50 m. Median and 95th-percentile capture gaps between deliveries were 118 and 238 ms on the good model and 349 and 919 ms on the poor model. Building three rows only from acknowledged upstream samples checked 2,890 poor-link pairs. Collecting them before upstream coalescing checked 3,579.

On the synthetic 650 m/s flight, good delivery exposes the 120 m step directly at 80 → 81. Poor delivery jumps from 76 to 83. Three history rows expose the same bad internal 80 → 81 segment, while 77–79 remain absent. Two rows see only the already shifted positions and leave the excursion unresolved. In the separate brake and outage case, the poor link delivers 49 and 106 with 5.723 s between arrivals. History cannot keep that expired track alive. Once 106 is established as a fresh anchor, three prior rows cover 106 → 109 and repeat 106.

## Wire cost

Each optional `trail` row is `[sequence, source_time, capture_time, x, y, z, vx, vy, vz]`. The enclosing sample supplies identity. The production compact JSON encoder measured the incremental bytes only on frames with a full source-populated history. The figures exclude TLS, TCP and IP overhead.

| Previous rows | Encoded frames | Extra bytes per frame, median / p95 / max | Largest complete frame | Extra median bandwidth at 10 frames/s, per forwarded stream |
|---:|---:|---:|---:|---:|
| 3 | 4,261 | 316 / 449 / 467 | 999 B | 3.16 kB/s |
| 4 | 3,833 | 419 / 595 / 620 | 1,146 B | 4.19 kB/s |

The measured frames fit the 4,096-byte frame limit. The samples measured for three and four rows differ because some histories never reached four.
