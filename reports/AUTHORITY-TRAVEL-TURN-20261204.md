# Travel turn with two Linux pilots on the Fedora GOG server

On 4 December 2026 BBS-493 flew 11.231 km, turned and braked from travel drive.
The observer in XNA-002 followed through the turn and measured the final
position at zero speed. Both pilots ran X4 on Bazzite at revision
`63acd2b7`. The GPU-free GOG server ran on the Fedora laptop over the LAN.
The full source trace peaked at 1,262.49 m/s. The course guard sampled a
peak of 1,219.58 m/s. This flight used the 150 ms buffer and
event-driven motion wake. The renderer instrumentation ran only on the observer.

## What X4 showed and what the recorded flight can predict

Both clients used the Bazzite monotonic clock. For each radar position,
we compared X4's observed ship coordinates at the end of the read against
the sender position interpolated between its surrounding captures.
The comparison allows a sender bracket of at most 250 ms. At speeds above
1,000 m/s the median bracket was 117 ms and the longest was 122 ms after
rounding up. The location between those captures is an estimate.

| Above 1,000 m/s | Observations | Median position error | Median along-track delay |
| --- | ---: | ---: | ---: |
| Stock 150 ms, ship position read from X4 | 201 | 227.2 m | 196.7 ms |
| Stock 150 ms, verified renderer target | 201 | 226.5 m | 195.7 ms |
| Candidate 125 ms, offline renderer target | 201 | 203.6 m | 175.8 ms |

The private trace contains 10,938 consecutive records, including 333
delivered inputs, their acceptance decisions and 2,637 renders.
The four-second pre-roll began with the same radar slot already tracking
BBS. All retained rows identify that slot and serial. All sample,
render and native records agree on the pilot generation. The original
observer log also shows the same stationary contact before the pre-roll.

We reconstructed the 150 ms baseline from stock Lua, actual input
arrival times, render times and the saved clock and display state.
The baseline matched 2,469 consecutive renders after warm-up, including
156 before the maneuver trigger. The comparison used the same 150 ms
display convergence time for both buffer settings. Among 2,313
post-trigger renders, the 150 ms buffer extrapolated 1,229 times
(53%). The 125 ms buffer extrapolated 1,579 times (68%). Over the
81 verified turn renders the median target error dropped from 240.0
to 214.5 m in replay. During braking the median lateral error above
1,000 m/s rose from 2.0 to 3.3 m. The second flight below tested that
prediction in X4.

## World after departure

XNA left first and BBS left last through X4. Fedora paused and saved
checkpoint `66703645d5aa4d3db556f869873108c3`. Both checkpoint pointers
and the embedded marker agreed. The saved position matched XNA's endpoint
and lay within 0.24 mm of BBS's final accepted position. The original
donor remained byte-identical.

The retained observer log has SHA-256
`e1a1e1c5fd03a81b6ddffb4926886d4219873ad03f9f4c7e6ae272871a32da07`.
The final compressed world has SHA-256
`3f2b2df52945fc126cb1242884aa0206ef601fb937196f0640827ccf3dd1e1e1`.
The flight and trace contain a single maneuver. [Earlier timer and motion-wake runs](AUTHORITY-GOG-PROVIDER-20261203.md)

## Measured 125 ms flight

The second flight used a fresh copy of the same donor and the same provider
and pilot builds. Only XNA's private observer used a 125 ms buffer. Display
convergence stayed at 150 ms. The full source trace peaked at 1,282.38 m/s
and the course guard sampled 1,227.31 m/s. BBS turned by about
17 degrees before braking. XNA read the exact final BBS position at zero
speed. The original course had 163 surveyed objects and the second had 150.
The BBS starting headings differed by 0.56 degrees.

| X4 readbacks above 1,000 m/s | 150 ms flight | 125 ms flight |
| --- | ---: | ---: |
| Readbacks with bracketing sender positions | 201 | 223 |
| Median position error | 227.2 m | 187.2 m |
| Median along-track delay | 196.7 ms | 157.4 ms |
| Median time from sender capture to observer Lua delivery | 164.2 ms (27 inputs) | 144.7 ms (28 inputs) |
| 95th percentile error in movement between two readbacks | 4.49 m | 6.37 m |
| Largest error in movement between two readbacks | 7.51 m | 24.80 m |

The pilot samples at a nominal 100 ms interval. In the sender's native ACK
trace above 1,000 m/s, the 150 ms run recorded 27 positions over 3.023 s
(8.60 Hz), and the 125 ms run recorded 28 over 3.229 s (8.36 Hz).
These rates divide the number of capture intervals by elapsed sender time.
The second trace has one sequence gap. The median intervals between recorded
captures were 117.0 and 113.9 ms, respectively. Neither interval measures
how long a particular position took to reach the observer.

The movement error compares the observer's displacement between consecutive
native reads to the sender's displacement over the same interval. Both
reads must have reference speeds above 1,000 m/s. In the 125 ms flight
the largest discrepancy came 0.26 s into braking. The observed BBS ship moved
44.56 m in 15.47 ms. During fast braking its median cross-track error
was 4.07 m, compared with 2.26 m on the first flight. The 125 ms flight
thus showed less lag and a larger discrepancy in its native movement.

The observer trace identifies what happened in that braking interval.
The Lua playback targets advanced 14.21 m. Both native readbacks still
used source sample 1841. X4's game clock advanced 24.31 ms over 15.47 ms
of real time. At the recorded native velocity of 1,247.84 m/s, the ship
could coast another 30.34 m. Allowing for that coast puts the second
readback within 0.023 m of the expected position. The bracketing sender
captures imply 19.84 m of travel in the same interval. The next input
first influenced a render after both reads. Replaying those two target
writes on the same input with a 150 ms buffer gave a 13.83 m target step.
This identifies how X4's own movement contributed to the measured peak.
Across these two intervals Lua's target steps were 17.74 m and 14.21 m.
X4's corresponding readbacks advanced 0.66 m and 44.56 m. The first
interval lasted 11.04 ms. Across the fast section the ship advanced along
the sender's direction on each of 200 consecutive readback pairs at
150 ms and 222 at 125 ms. These pairs covered 3.13 s and 3.33 s
respectively, with less than 20 ms between reads. Neither flight showed
a sustained freeze in that interval. There was no camera or player
assessment of how the short steps looked.

Input delivery was also faster on the second flight. To isolate the buffer
change in the renderer, we replayed that flight again with recorded arrivals
and cadence. The measured 125 ms renderer matched 2,570 consecutive baseline
renders after warm-up. Across 223 fast renders, the median target error was
186.9 m with 125 ms and 210.8 m with 150 ms on those same inputs. During
the full second post-trigger interval, 1,625 of 2,399 measured renders
extrapolated (68%). Windows, internet jitter and perceived smoothness
still need a player test.

The observer trace contains 11,305 consecutive records and has SHA-256
`f9909bc0a58d42159964afe6c5f6760d37c4762459d3d9dd9f2d12ded9d375fc`.
After acquisition ended, the observer's launcher logged a menu log read
failure and disconnected. Both owned X4 games subsequently closed through
their stock menus. This flight used the older Linux log reader.

Fedora paused the world after the last pilot left. The confirmed marker
and current pointer agreed on checkpoint `af04636435234b29af03e9e4f831d9e5`.
BBS finished 11.348 km from its start. The saved position was within
0.39 mm of its last accepted position. XNA's position matched exactly.
The compressed save has SHA-256
`7bb86829e363bf12f671a4caa64a9a3e921097128f390f2da336bbee3cb0ec5c`.

## Movement transport timing with two native pilots

Two normal Linux menu pilots at `55122ab1` joined the exact original
travel donor on the Fedora GOG provider at `33def6c9`. The clients used
the stock 150 ms buffer. Only XNA used the existing incoming motion wake.
The marked first and late offered saves matched both actual downloaded
and installed gzip files. Fedora used the prior four software rendering
workers and FSR Performance. BBS performed one stock turn and braked.
Its final displacement was 11.309 km. The controller sampled 1,234.43 m/s
at sequence 1994, where the heading reached −17.086° against the −16°
left limit. It braked early. Sequence 1993 was still within the guard at
−15.907°. XNA independently read BBS's exact stopped position and zero
velocity. XNA remained at its starting point.

The table covers source captures between 64538.524194962 and
64562.434464805 on the Bazzite monotonic clock, including braking.
Exact window, source index, generation, sequence and capture time
identified each pair. The two client clocks shared a witnessed boot
and time namespace. Provider durations use only the Fedora clock.
Write start marks the first successful send. It gives no complete
frame delivery time. Observer decode precedes native playback.

| Interval | BBS → XNA pairs | Median / P95 (ms) | XNA → BBS pairs | Median / P95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| Capture to source selection | 204 | 56.44 / 107.17 | 207 | 51.78 / 101.42 |
| Source selection to first write | 204 | 0.091 / 0.117 | 207 | 0.080 / 0.098 |
| Provider acceptance to first observer write | 204 | 0.458 / 0.568 | 191 | 0.123 / 102.282 |
| Native source capture to observer decode | 204 | 117.40 / 184.81 | 191 | 204.20 / 265.50 |
| Source first write to observer decode | 204 | 61.59 / 107.10 | 191 | 151.97 / 201.41 |
| Same interval minus measured provider duration | 204 | 61.24 / 106.65 | 191 | 141.43 / 196.77 |

All 204 forward poses matched through every stage. For the reverse
direction, 207 provider acceptances matched 191 outgoing frames, and
all 191 matched receiver decodes. Those 16 omitted matches can include
positions replaced while the client awaited an observer receipt.
Buffer overwrites over the full sessions were 2,581 at BBS, 625 at XNA
and 3,079 at Fedora. This does not imply packet loss. The 28 forward
poses in the source capture window above 1,000 m/s also matched every
stage. Their capture-to-selection median was 78.90 ms, and provider
acceptance-to-write median was 0.472 ms. Matching each capture directly
to the observer gave 113.15 ms median and 189.15 ms P95 for those 28
poses, before applying the cockpit playback buffer. The aggregate beyond the
measured provider interval still includes transport, relay and endpoint
scheduling.

The XNA log retained 47 throttled native radar readback summaries
within the flight. Its six summaries with reported native speed above
1,000 m/s had a maximum recorded readback gap of 14.46 ms. One startup
summary without a native rate included a 1.50 s gap. The summaries
did not retain each intermediate XYZ, so this run cannot reproduce the
earlier per-step displacement error or measure displayed frame jitter.
There was no human assessment of visible smoothness.

Both native clients exited cleanly after XNA returned to the title
first and BBS left last. Fedora paused and confirmed the fresh marked
`checkpoint-4d38ffedf15c492b8d8a7ae11f2c8170`, SHA-256
`9a0a7513765bae4eaec917e7cdd9492d3c40c63970e4c05c07e5abb0d708eecb`.
The saved BBS position differed from its final accepted position by
2.08 mm, and XNA matched exactly. Owned game and launcher scopes
and the private endpoint closed. The original donor was preserved.
The private aggregate in `.local/private-motion-turn.HMj76j6n/triple-summary.json`
has SHA-256 `479441e58a013bc2c69f0b30b519dafe26b5fb61caf1388c4a1aede24cccd2d4`.

## One-step native coasting experiment

On the isolated Fedora GOG world, BBS-493 flew a travel-drive turn with
XNA-002 observing on radar. Both Bazzite clients ran revision `1f4e7b22`.
The observer used the private 125 ms buffer and the 150 ms display
convergence setting. Its six installed Lua files matched the prepared
fixture. The pilot requested 0.72 s of left steering. The two earlier
flights used 0.80 s. BBS finished 13.109 km from its start. The full
sender trace peaked at 1,399.90 m/s. The observer read BBS at the
sender's final coordinates after the sender reported zero velocity. Above 1,000 m/s, 302 observer readbacks
had sender positions on both sides of their timestamps. Using the same
linear reference as the earlier runs, the median position error was
204.6 m. Across 301 successive steps, the 95th percentile displacement
error was 5.43 m and the peak was 24.45 m. The peak is close to the
24.80 m seen on the earlier flight with the same buffer.

The experiment armed once at the start of braking. We intended to omit
one position write while the same fresh extrapolated sample still applied
and X4 had acknowledged the corresponding velocity. All 55 render frames
from 80 to 900 ms after arming had a normal position write confirmed by
the next update. Of these, 28 met the conditions visible in the trace for
the source, speed, attitude and advancing game clock. The first was
147 ms into braking, with a credited native speed of 1,359.81 m/s.
The recorder completed all 11,286 rows. Its SHA-256 is
`74be0a89597b164f51ae916a74e5a129b1831cd883d62a2d068a00ef03828806`.

There was **no omitted position write in native X4**. This flight provides
no measurement of jitter or braking distance under native coasting. The
host published the brake signal. The observer did not record whether Lua
read it, which velocity request it checked, or which final condition
prevented a write from being omitted. An offline LuaJIT run of the six
installed modules with simulated game physics and a temporary signal file
exercised the omission, an independent read 10 ms later and a subsequent
ordinary write. Both native clients reported a successful session and
closed through the stock game menu.

Fedora paused and saved after both pilots left. The confirmed checkpoint
`6b1a3e4f8c184d4aa66de0c0f5fd9bcb` contained BBS within 0.59 mm of
its final accepted position and XNA at its original coordinates. The
compressed save SHA-256 is
`55f17f6fe45069f32fca513b51f6630fabd3d938d96d7143cf7a63a6c7f5f21d`.
The original test save passed its hash check and the server shut down.

### One position update omitted in the receiving game

A disposable native preflight found that X4's Lua runtime rejected the
test fixture's file-open call. This prevented the earlier observer from
arming. We sent the brake timestamp to the test observer through the
project's existing loopback UDP interface. Both Bazzite cockpits then
joined the four-worker Fedora GOG server. BBS made a 15.07° travel turn
and braked. XNA measured the turn in the same direction on radar.

Across 54 observed updates in the brake window, the observer omitted one
position write, 100.4 ms after the brake trigger. X4 had acknowledged 1,337.34 m/s
for source sequence 3099. Between the two independent native position
reads, 12.59 ms of wall time and 16.28 ms of game time elapsed. The ship
traveled 21.749 m. Keeping the acknowledged velocity for that game-time
interval predicts 21.776 m, a difference of 0.027 m. The omitted
position correction was 0.326 m. The next ordinary correction was 1.829 m.

Relative to the sender's position interpolated between adjacent captures,
the measured error fell from 228.6 m to 223.9 m over this interval.
The result measures one physics step during braking. It does not measure
the effect of repeated omissions on a complete curve or perceived smoothness.

Both clients exited from the stock game menu. Fedora paused and saved
checkpoint `daf8ddc91c344ef0a71fbed724a3313c`. BBS finished 12.720 km
from its start. The saved position was within 0.57 mm of its final
accepted position. XNA's position was unchanged. The provider exited.

### Several consecutive coasting steps on the same recorded turn

Two independent runs loaded the same disposable X4 checkpoint on Bazzite.
Each native XNA cockpit observed BBS through the Company radar. A local
test peer replayed the same 326 captured arrivals over 40 seconds. Both
arms used the private 125 ms buffer. The control used ordinary position
writes. The other arm could omit up to three consecutive writes over at
most 50 ms while the source sample and acknowledged velocity stayed the
same and the intended correction remained within 1 m.

The observer omitted 26 writes and independently read X4's position after
each. Five groups reached three successive omissions. All 12 subsequent
ordinary writes had native position readback. The distance between the
measured step and the prediction from native velocity was 0.013 m at the
median and 0.027 m at the maximum. Position correction resumed when a
new sample arrived, a bound expired or the pose differed. A test-only
signal reported the recorded brake command 1.6 ms after its timestamp.
No group straddled that command in X4. Interrupting an active group on
the brake signal was tested separately in the policy fixture.

For comparison we matched 121 render frames by source sequence, playback
phase and elapsed time within 10 ms. These are position corrections,
measured in metres, within the 0.95 s trial window.

| Metric | Ordinary writes | Repeated coasting |
| --- | ---: | ---: |
| Median correction | 0.372 | 0.439 |
| 95th percentile correction | 1.773 | 1.825 |
| Largest correction | 2.843 | 3.855 |
| Median distance from estimated sender position | 221.67 | 222.20 |
| 95th percentile distance from estimated sender position | 244.14 | 245.29 |

The largest correction occurred on a regular write for source sample
3118, 385 ms after the preceding coasting group resumed. We also compared
the native displacement between adjacent frames with the sender's
interpolated displacement over the same observer times, retaining steps
under 25 ms. The 95th percentile displacement error was 2.11 m across
126 control steps and 2.44 m across 125 treatment steps. The maxima
were 3.24 and 4.94 m. Frame timing differed between runs, so these
differences cannot all be attributed to an omitted write.

Both ships stopped within 0.1 mm of the recorded endpoint at the precision
of the independent game read. The high-rate diagnostic buffers filled
after 29.45 and 30.47 s. Their contiguous prefixes cover the maneuver
and brake. Separate native samples cover the final stop. Arrival times
for 247 common samples differed by a median 1.12 ms between runs.
Median render intervals were 7.17 and 7.45 ms. This comparison supports
keeping ordinary corrections as the default. Neither run included a human
assessment or a Windows client.
The comparison JSON has SHA-256
`a323cf906294345b1fe6d33027a12432b521b59bb7447f3f5126faa9a517e129`.

## Replaying the same source flight on Windows

The Windows cockpit fixture can now take a recorded V4 flight and a
disposable world snapshot. The BBS recording contains 224 samples over
26.53 s, including the original seven sequence gaps, position, velocity
and attitude. The brake marker falls between samples 3127 and 3128.
Relative capture and game times are retained. The recording contains
no measured receiver arrival times or packet history. Replay measures
new local delivery times. Only positions are translated to put the
first sample at the fixture ship.

The fixture samples the native actor and its position, speed and
attitude during travel, braking and the final stop. It also checks
the observing ship and radar range. A patch for public fork commit
`8be24257` stages the same 17 source and configuration assets as
internal commit `fd3db13a`. In a controlled loopback comparison,
both observers emitted the same 271 datagrams, including all 224 V4
samples. These checks cover source playback and staged code.

The Windows operator reported Steam build `27093066` before the replay.
The test tool in `3ea52d3a` accepts this stock executable when its size
and SHA-256 both match the reported file. This applies to creating the
disposable donor and to replaying the flight. The combined patch for
`8be24257` applied cleanly and passed 18 offline tests. Cobalt subsequently
reported that two of three native Windows replays followed the ship to its
final stop. The third stopped near a zone boundary. The fast phase used
radar tracking. All three used a recorded flight on one Windows machine.
[Windows HUD and braking results](AUTHORITY-WINDOWS-COCKPIT-NATIVE-VELOCITY-20261127.md#windows-hud-and-saved-flight-braking-replay-4-december)
[Windows fixture](../tools/dev/authority_windows_cockpit_velocity_trial.py)

## Receiver step error at 80 and 120 ms modeled RTT

We ran one paired comparison through the regular symmetric-delay
four-pilot TCP fixture with three negotiated snapshot credits.
One sender replayed the 224 retained BBS-493 positions, velocities and
attitudes from the real travel turn and brake, with the original capture
and source-game time spacing. The other three scripted senders kept the
fixture's 10 Hz schedule. Flight-trail delivery stayed off in both arms.

The observing client received 224 of 224 BBS samples at 80 ms and
213 at 120 ms. All 11 omitted samples coalesced before provider
ingress. The observer received every accepted BBS sample in both
arms. Median capture-to-observer time was 84.53 ms and 173.82 ms,
with 95th percentiles of 85.16 ms and 229.77 ms. The two-way queue
delays were set to 40 and 60 ms per direction. The 95th percentile
release overshoot was at most 1.09 ms.

Both arrival traces drove the stock cockpit, hull and motion-buffer Lua
at the same 1,683 frame times at 60 Hz. The offline engine fixture applied
float32 positions on the next frame. Step error is the distance between
that applied displacement and the interpolated sender's displacement
over the same elapsed interval. Position lag and coalescing can both
contribute to the error.

| Sender phase | Steps | 80 ms median / p95 / max (m) | 120 ms median / p95 / max (m) |
| --- | ---: | ---: | ---: |
| Moving above 1 m/s | 1,371 | 0.363 / 2.138 / 4.776 | 0.466 / 2.503 / 5.911 |
| Before braking, at least 1,000 m/s | 227 | 0.522 / 1.408 / 1.619 | 0.638 / 1.630 / 2.203 |
| Braking, at least 1,000 m/s | 50 | 1.243 / 4.567 / 4.681 | 1.255 / 4.496 / 5.445 |
| Full brake to the recorded stop | 397 | 0.484 / 3.136 / 4.776 | 0.514 / 4.208 / 5.911 |

The 120 ms arm increased median and peak error across every moving
subset, while the fast-braking p95 fell slightly. Both modeled cockpits
had zero endpoint error at recorded float32 precision. The last 59
steps after settling had zero displacement error in each arm. These
are stock Lua playback outputs with a simulated native setter and fixed
frame schedule. The comparison does not isolate arrival delay from
coalescing or measure rendered pixels, native X4 physics or perceived
smoothness.

Private evidence is in `.local/flight-rtt-frame-compare.imXdSgSC/` of
the integration checkout. `frame-comparison.json` has SHA-256
`808f7394c05b05fc355a7a1000df02f667e9e096e3ce02da60f44d162a9341b1`;
the full `frame-witnesses.json` has SHA-256
`f38ecda558d01ac4b37c79cc2905af49921121260ee287108dfd880368188e84`.

## Native Linux zone survey and crossing failure

Both private Bazzite runs used one stock receiving cockpit, a local
fixture sender, and isolated copies of checkpoint
`checkpoint-2c709371a1eb405b9ace439e0ce1e748` with marker
`c9ef284c0f6826c48cc764821a72719f`. The compressed donor SHA-256 was
`577528c774e4fae58b93d8bb5e4b1db67522baa20b59a2b28f92bba3a7339dad`.
The native runs used the isolated crossing candidate `af2107f7` with
private evidence hooks.

At the original ship positions, X4's `GetZoneAt` resolved all 511
probes in Black Hole Sun V to BBS's existing zone `274427`. These
covered 224 retained BBS positions and seven nearby rays. The harness
declined before any sender sample, ship move, or position write.
Zero owned processes remained after cleanup.

A separate run surveyed the line at x = −200,000 m, y = 8,000 m
between the gate areas. The saved gate-zone centers were
CYA-453 (`0x4140e`) at (−200,000, 0, 103,443.359375) m and
RHQ-849 (`0x41844`) at (−200,000, 0, 113,416.5) m. Native
`GetZoneAt` resolved their centers to live zones `270148` and
`271114`, respectively, and bracketed the same-sector boundary
on the elevated path between z = 108,318.375 m and z = 108,443.375 m.
The stock preparation cue checked 104 live objects in its clearance
survey and staged both ships with two separately logged MD warps.
Actual BBS-493 and XNA-002 were stationary at (−200,000, 8,000,
100,443.375) m and (−204,000, 8,000, 108,430) m with XNA's helm
verified. The fixture then drove BBS at a commanded 600 m/s.

| Evidence | Local monotonic time (s) | Game age (s) | BBS sector position (m) | Live zone |
| --- | ---: | ---: | --- | --- |
| Pre-crossing periodic FFI, with MD velocity 599.019 m/s | 40490.019218210 | 376.229457761 | (−200000, 8000, 108394.828) | `270148` |
| Boundary setter #1639, issued target | 40490.087426943 | 376.294774986 | (−200000, 8000, 108433.698) | expected `271114` |
| Independent next-update FFI | 40490.092776249 | 376.302411302 | (0, 8000, 4994.91406) | `272603` |
| Later periodic FFI, with MD velocity 595.691 m/s | 40490.119905277 | 376.330682361 | (0, 8000, 5011.80273) | `272603` |

The post-write observations identified the same BBS-493 actor
(`0x42ffc`, live decimal handle `274428)) in the same sector
`270134`, but in a third zone. XNA remained at its staged position.
The periodic witness obtains velocity and identity through the MD reply
and logs its own FFI position. A separate MD position was not retained.

The next FFI sample came 5.349 ms wall time and 7.636 ms game time
after the setter witness. The issued position minus the first saved
gate-zone center is (0, 8,000, 4,990.338625) m. The first FFI z
was 4.575 m farther, consistent with the measured speed over that
game-time interval. The probe records the requested Lua pose after
the setter returns. The zone query receives its own temporary offset
and the Lua setter adapter builds a separate argument in sector
coordinates. These witnesses establish the numeric relationship
and unexpected native zone. They leave the internal transform unresolved.

The post-write guard reported `anchor_observer_mismatch` and fenced
the playback as `closed_uncertain`. The setter counter stayed at
1,639 across all 12 witnessed subsequent updates. No destination SET
or native STOP receipt matched the crossing. Radar binding was lost,
the test ended, and zero owned processes remained. This is a release
blocker for the experimental crossing path.

| Private evidence | SHA-256 |
| --- | --- |
| Original-position `native-zone-plan.json` | `3f6205da71be5c3ca050980f0b9627cefb20d6636e2fc78ed3284e243ec6c232` |
| Original-position `result.json` | `21267e7d8a68a5855a3643f6aaea0769e6951d57c56c3db4b44ccc25d428a717` |
| Gate-area `engine-output.log` | `a786d2c6a592154bb501766f146b709c7f108b5db7f3ac4cd8ed21cf303da8b7` |
| Gate-area `native-zone-plan.json` | `86415d80f0892c46d0f4bac7a398571979617d7b780387b2c6df4e4f3ab5c294` |
| Gate-area `result.json` | `27ec0cc175534dc47d31fa797a5d9f3e4cc3f49f6c734a38a8fca2f31d5ac652` |

The private run directories are `.local/bazzite-zone-crossing-review.OMN1pv9S`
and `.local/bazzite-gate-zone-crossing.t15jcZZd` under the integration checkout.

### Natural-coast diagnostic ended before crossing

One further private Bazzite run used the same marked donor and isolated
`af2107f7` build. The native survey refined the gate-area boundary in
Black Hole Sun V to z = 108,431.656–108,431.778 m, between the
run's live zones `270146` and `271112`. Both ships passed the
same stock staging and clearance checks. The captured BBS-493 actor
was `0x42ffa`, with XNA-002 holding the stock helm.

Independent MD sector-relative XYZ and the separate native
`GetObjectPositionInSector` read agreed at
(−200,000, 8,000, 108,431.617) m in zone `270146`, sector
`270132`. MD measured 599.068 m/s and also supplied the distinct
zone-relative vector (0, 8,000, 4,988.256) m. MD sampled at game
age 376.295 s and FFI read at 376.295178447 s. The paired
samples carried the donor load marker and exact actor, zone and sector
handles. Of 151 pairs, the comparison accepted 150 within the
elapsed-motion allowance and withheld one because a setter intervened.

The observation-only coast never armed. The private position guard
vetoed the first projected cross-zone setter, paused the world
at game age 376.303159393 s and ended the test at 1,655 prior
position writes. No cross-zone setter or subsequent position write
was issued. There was no natural crossing observation or confirmed
STOP. The private game ended with zero owned processes remaining.

The installed arm check accepted observed speeds from 300 through
605 m/s and required the latest exact outgoing 600 m/s SET to match
its acknowledgement. It also checked the position at the start of
the update, the current old zone and freshness of the independent MD
reading. The retained callback positions at z = 108,412.656 m and
108,422.156 m were inside the nominal arm interval, but they followed
their updates' motion processing. The stock velocity log rounds the
command and does not retain the last-issued/last-acknowledged
request pair at those checks. The raw trace cannot identify which
arm predicate withheld the observation. It establishes a successful
setter veto and same-zone readback, with stock natural crossing
still unmeasured.

The private evidence is in
`.local/bazzite-gate-coast-native.Ke3Uww6J/runtime/.local/native-gate-coast-zone/`.

| Artifact | SHA-256 |
| --- | --- |
| `engine-output.log` | `dcafcca1481efffd925f42b7babdea56cada3fdbccefc4ae10a3063713bd2828` |
| `pose-pairs.jsonl` | `97798fce04a92d8ade13215eb6abd85fbdd8faf4d34e422223b9fed732f63eb5` |
| `native-zone-plan.json` | `5f9fac4eec5abea38e3d86c67238b1bec1591fb089a22e54cbbdd1b70ed473cc` |
| `result.json` | `53035f5a9cbde2419413575db5545184de290173cc4cd2c02de350f47670d435` |

### Stock physics moved beyond the boundary while retaining the old zone

A separate private Bazzite test used the same marked donor and gate
corridor. The first setup reached the stationary starting positions
but a Lua ID-formatting error prevented the velocity command from
being sent. A fresh copy with the formatter corrected ran the
physics test. The private overlay loaded no Company motion playback
and issued no position writes after the two initial stock MD warps.

BBS-493 (live actor `0x42ffa`) started at (−200,000, 8,000,
108,180) m in sector `270132`, zone `270146`. XNA-002 held the
helm at (−204,000, 8,000, 108,430) m. Native `GetZoneAt` bracketed
the position boundary between z = 108,318.375 m and z = 108,443.375 m,
from zone `270146` to `271112`. A single stock SET in the old
zone commanded 600 m/s along +z and its MD receipt measured 600 m/s.

| Evidence | Seconds after SET receipt, same host | Sector z (m) | Native speed (m/s) | Actual zone |
| --- | ---: | ---: | ---: | --- |
| First paired MD and FFI read beyond the upper bracket | 0.471 | 108,448.891 | 543.568 | `270146` |
| Last paired MD and FFI read | 0.824 | 108,633.383 | 501.186 | `270146` |
| Stock STOP receipt, MD pre-command read | 0.830 | 108,636.891 | 500.347 | `270146` |
| Stock STOP receipt, MD post-command read | 0.830 | 108,180.000 | 0 | `270146` |

All 42 paired MD/FFI sector readings agreed within 1 mm at retained
precision. Nineteen were beyond the upper boundary bracket. These
samples crossed the mapped position boundary and retained the old
native parent throughout the observed interval. The paired position
write counters stayed at zero.

The single STOP matched the same actor, stock lease, sector and old
zone. Its request carried no position or staging anchor. The installed
stock MD STOP samples pre-command sector position and velocity, calls
`set_object_velocity` with a zero vector, and samples both again for
its receipt. It contains no position write on that path. The
456.891 m return to the staging z is reported by the MD receipt alone.
The harness immediately paused after receiving it, so there is no
independent post-STOP FFI position and the native cause remains open.
The failed setup and completed trial both released the private
game scope with zero owned processes remaining.

The private evidence is in
`.local/bazzite-gate-stock-physics-fixed.DySH3vvj/runtime/.local/native-stock-physics-zone/`.
The initial setup error is retained under
`.local/bazzite-gate-stock-physics.HWZ4u32M`.

| Private evidence | SHA-256 |
| --- | --- |
| Completed `engine-output.log` | `8ee80a75e9a36716ac1be48fc2e5ac8372da7e663851c2aa9f24c75c86c33315` |
| Completed `pose-pairs.jsonl` | `7f4ccdfbbab5794e6a84d38610d7d912725dea8f075585bad6576fa0240ec7d1` |
| Completed `physics-observation.json` | `b608ec1d945775fb06097dcd759d2eed6c5607199de2834a8bd26f61de66c07d` |
| Completed `result.json` | `ea3f04a0c1d0ec3185d2ac7f967c02b390a3fc7bdf6347fb04057ce27af9ede4` |
| Initial setup `engine-output.log` | `0f8a0a61a7ffc05a689a856c92ca63b5145e5fa80898d87140b9c24b0841772d` |
| Initial setup `result.json` | `52b4b058e05eec4eb5f5f3e7abd3460aab8456cba91522f9d556d2efc036789f` |

### One moving stock warp left destination unverified

One private stock-only Bazzite run reused the same marked donor and
staging corridor. The acceptance check required the same actor in the
independently mapped destination zone, a next MD/FFI sector position
within 5 m of the time-projected path, and verified forward velocity
retained or restored by at most one matching stock SET. The test
loaded no Company position playback.

After the single initial stock SET, BBS-493 (`0x42ffa`) moved in the
old live zone `270146`. The last separate MD and FFI reads agreed at
(−200,000, 8,000, 108,446.641) m, native sector `270132`, with MD
measuring 544.065 m/s forward. The fixture had pre-surveyed the
position corridor around the target as live zone `271112` in the
same sector. XNA-002 held the helm at its staged position.

| Evidence | Local monotonic time (s) | Game age (s) | Sector z (m) | Forward speed (m/s) | Actual zone |
| --- | ---: | ---: | ---: | ---: | --- |
| Last independent MD/FFI pair | 42000.087658534 | 362.020295217 | 108,446.641 | 544.065 | `270146` |
| Warp cue's MD pre-read | within the request/reply interval | 362.027 | 108,450.414 | 543.232 | `270146` |
| Immediate MD result after the one warp action | 42000.095017920 | 362.027232222 | 108,450.414 | 543.232 | `270146` |

The cue issued one same-sector stock MD warp to z = 108,452.414 m,
2 m ahead of its own pre-read. Its immediate result still reported
the pre-warp coordinates and the old parent. The fixture fenced
on that result and paused about 0.071 ms later. This stopped the
test before an independent post-warp MD/FFI pair could be collected,
so the result does not establish whether the relocation would have
settled on a later update. The speed read in the issuing cue does
not establish retained or restored destination velocity. No second
warp, velocity reapplication or STOP followed. The disposable scope
closed with zero owned processes remaining.

The private evidence is in
`.local/bazzite-gate-stock-moving-warp.AXrg9UU7/runtime/.local/native-stock-moving-warp-zone/`.

| Private evidence | SHA-256 |
| --- | --- |
| `engine-output.log` | `35566bc0dceab1cb4f7d8b65b5b2ce50164b0511c2ee693cff6e8933918b921` |
| `pose-pairs.jsonl` | `7db679f5781aa6a3f0bb840ae1259f534a420d7c8dbda331cb8d160257606a1f` |
| `physics-observation.json` | `b3b99e708ab543e54c6aa7c57ce9a41b6d4e3f8ec39f346291ba09f9cb5f5110` |
| `result.json` | `39e82855c75d85709e98a5d8a977490cd3652c7039f620ade03cbfdc4e0ea515` |

#### Deferred native reads verified placement, with a speed step

The corrected private observer treated an immediate old-parent warp
reply as pending. Offline cases covered delayed destination, unchanged
parent through both deadlines, a third zone, actor mismatch and an
off-path position. The one corrected native observation reused the
same donor and stock-only harness. It kept the 5 m placement
tolerance and required two subsequent agreeing MD/FFI pairs. It
bounded pending observation to 0.75 game seconds and 0.85 wall
seconds. No velocity reapplication or STOP was armed during this
read-only observation.

The same-actor warp cue observed BBS-493 (`0x42ff5`) at
(−200,000, 8,000, 108,449.578) m and 543.417 m/s in old live zone
`270141`, sector `270127`. It issued one stock sector warp to
(−200,000, 8,000, 108,451.578) m. As in the first run, the immediate
MD reply still showed the old coordinates and zone. This time the
fixture kept observing.

| Independent post-warp evidence | Wall time since immediate reply | Game age (s) | MD and FFI sector z (m) | MD forward speed (m/s) | Actual zone | Projected path error (m) |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| First matching pair | 6.698 ms | 362.033021356 | 108,451.578 | 600.000 | `271107` | 3.815 |
| Second matching pair | 25.840 ms | 362.052625580 | 108,463.320 | 597.647 | `271107` | 0.020 |

MD and FFI independently agreed on actor, sector, destination zone
and sector position. Both pairs carried the same one-warp count.
The read-only native `GetZoneAt` query converted the exact sector
target to zone `271107` and zone-local (0, 8,000, −4,964.92188) m.
The first destination MD read independently reported the same
zone-local point within printed precision. The tested placement
used the sector form of stock MD warp.

Placement met the path tolerance. Velocity failed the predeclared
15 m/s retention tolerance. The first destination read was
56.583 m/s faster than the immediately preceding MD velocity, and
matched the initial 600 m/s SET. The cause of the speed step is
unresolved. No additional warp, SET or STOP was issued. The fixture
paused the disposable scope after the second pair, and cleanup
reported zero owned processes remaining.

The corrected private evidence is in
`.local/bazzite-gate-moving-warp-pending.EiHVkUpL/runtime/.local/native-stock-warp-pending-zone/`.

| Corrected private evidence | SHA-256 |
| --- | --- |
| `engine-output.log` | `eea4e033af6c821a3d69d933f9c989a2b9eed8ff91e91651985550ff7105d7cb` |
| `pose-pairs.jsonl` | `84281b3ec58a1665fdc50dd33c5b41af550de8ebc2dda014fbcf04d9e74d9685` |
| `physics-observation.json` | `afc9a642f27b7582bbb3a505c6d0be6a0e145397f20ad8f59bbacf682ef4f1bd` |
| `result.json` | `14351e33cafa639e34dc36c527a2064098c7118d014b7f3ee609c04dc5c69d1f` |

#### A guarded destination SET restored the measured approach rate

One further private Bazzite stock-only run measured a single
velocity correction after the moving warp. The fixture required two
independent destination MD/FFI confirmations before it could issue
the correction, then an immediate MD receipt and two more paired
reads. The acceptance bounds were 5 m from the time-projected path
and 15 m/s from the requested rate, with the same actor, sector
and destination zone.

The pre-warp MD velocity was 543.428 m/s. The same BBS-493 actor
(`0x42ff9`) in sector `270131` again reached the expected
destination zone (`271111`). Two independent pairs measured
600.000 and 597.600 m/s there before any correction. The fixture
then issued one normal destination-zone stock SET for 543.428 m/s,
using the recorded pre-warp velocity.

| Evidence after destination SET dispatch | Wall time (ms) | Sector z (m) | Forward speed (m/s) | Projected path error (m) |
| --- | ---: | ---: | ---: | ---: |
| Immediate stock MD receipt | 5.308 | 108,465.625 | 540.599 | 1.183 |
| First matching independent MD/FFI pair | 18.946 | 108,473.133 | 539.089 | 0.272 |
| Second matching independent MD/FFI pair | 38.825 | 108,483.727 | 536.949 | 0.020 |

All three observations agreed with the requested rate within the
declared tolerance. The post-command MD and FFI positions
matched at retained precision and identified the same destination
parent. Their write counters remained at one, representing the
stock warp. No cross-zone FFI position setter, second warp or
STOP was issued. The fixture paused after the second post-SET pair
and the disposable scope closed with zero owned processes
remaining. This verifies the short native fixture sequence.

The private evidence is in
`.local/bazzite-gate-warp-velocity-reapply.EvKWVkGt/runtime/.local/native-stock-warp-reapply-zone/`.

| Private evidence | SHA-256 |
| --- | --- |
| `engine-output.log` | `c34a4534979f38f2b8cd762d9da7b2b921ca51a5582e855caa8d4d7f15fea50f` |
| `pose-pairs.jsonl` | `c04a69e441361d4d6b1ab832fa31883c12f3937a8fac33a6262f364064d70072` |
| `physics-observation.json` | `bfa27cdb286f39582af4e1b3b8148083bedfb08c3041d59ae2596e6aaf5a5a24` |
| `result.json` | `38c6dffc8e69bbf1d7c0a5d87e19f0fd38556cc137f7484f5117c8c8bc702c70` |

## A native Linux cockpit followed one pilot across a zone boundary

The disposable Bazzite observer loaded the marked Black Hole Sun V world,
took the XNA-002 helm and followed BBS-493 with the ordinary cockpit radar
and movement receiver. A local Company transport peer supplied a
deterministic, straight 16 km flight at up to 600 m/s. Only the observer
ran X4. Two stock setup warps put the ships on a surveyed route before
movement started. The flight crossed one internal zone boundary.

In the first run the ship reached the destination zone, then the observer
fenced its track. The dispatch check compared the native pre-warp pose
both to the requested point and to the earlier unprojected admission pose.
Its failure log did not retain the two distances. The test sender subsequently
reported a closed movement stream following its own revocation.

The corrected comparison projects the earlier pose to the measured game
time using acknowledged velocity. The separate maximum physical step
remains 5 m. MD also checks the destination zone with the stock read-only
zone lookup before issuing its one warp. In the next run (private test
commit `7e5ff249`), dispatch elapsed time was 8.774 ms. BBS had moved
5.454 m since admission. Its displacement from the projected pre-warp
position was 0.200 m, and the actual warp step was 3.454 m.

| Destination check | Result |
| --- | --- |
| First MD and FFI pair | Same actor and destination parent, 4.619 m from the projected path |
| Second pair | Same actor and parent, 0.080 m from the projected path |
| One stock velocity SET | Requested 597.798 m/s, confirmed at 594.919 m/s |
| Remaining flight | 165 periodic MD/FFI pose pairs in the destination zone, agreeing within 1 mm at retained precision |
| Endpoint | 574 source movement samples sent. Final read at (−200000, 8000, 116443.375) m, the expected endpoint, with zero speed |

Both private processes closed in separate runs with zero owned survivors.
The internal option allows one such crossing per installed lease. It is
restricted to Linux and a narrow moderate-speed range. This test did
not measure player perception or two live pilots at travel-drive speed.
The ordinary adapter continues to reject raw cross-zone position writes.

Private evidence is under
`.local/bazzite-cockpit-crossing-hb06j1bs/runtime/.local/`.
The failed run used `native-gate-zone-zone`. The succeeding one used
`native-gate-zone-zone-02`.

| Evidence | SHA-256 |
| --- | --- |
| First run result | `fa536f3e3b0ac5dff672dcd7fb5addd5d6c7c8358aa5dcb06fe0c26b6ac20d7f` |
| Second run result | `2d3d6a943884941f651f30c24156f61d411f238f266775cc6a57d144516f9de7` |
| Flight result and crossing events | `955677f51fb522dc25f7a93f2db20749acc418c7eedaa310b808fea3e4a52f10` |
| Native zone survey | `abc3b5d4d1349fa7d42c7b189e97dfa1a7bbeb0bffd111d509d3a476be913825` |
| X4 observer log | `644578aeeedcb6af981926ef6ded3b133e5bddf431a2a0db826cf8d00e554039` |

### Dispatch-point sensitivity at recorded travel speeds

In the isolated native crossing, 8.774 ms elapsed before MD Dispatch. The
ship advanced 5.4535 m at about 598 m/s, leaving the previously chosen
2 m lead point 3.4535 m from the dispatch pose. Applying that measured
interval to two real BBS-493 travel traces as a constant-velocity overlay
gives a fixed-point distance of `abs(speed * 0.008774 - 2)` for a collinear
lead point. This exceeds the 5 m gate in 311 of 607 velocity samples and
in all 20 recorded samples from 2,502.902 to 2,633.692 m/s, with distances
of 19.960–21.108 m. The 5 m gate at 2,500 m/s allows at most 2.8 ms in
this model. Neither trace reached 4,000 m/s. At a hypothetical 4,000 or
5,000 m/s the fixed-point distances are 33.096 and 41.870 m, with
allowable intervals of at most 1.75 and 1.40 ms.

A proposed dispatch-local point 2 m along the reported direction from
the fresh MD sector pose is 2 m away by construction for a finite
normalized vector. The stock read-only `get_zone_at_position` must still
return the exact existing destination zone for that point, and the same
ship must still be in the source zone. A turn, brake, or natural parent
change may therefore leave no eligible point. This checks geometric
feasibility under the overlay timing. The traces give no eligible-warp
count or native warp outcome for the proposed calculation. Selecting a
new point at dispatch would require separate approval and the existing
identity, radar, and readback guards.

For reproduction, filter each private `pilot-1/native-ack.jsonl` by
ship index 1077, the settled sample's window and generation, and the
inclusive `start`–`finished` capture interval in sibling
`travel-input.json`. Deduplicate by sequence and use the Euclidean norm
of each non-null `real_velocity` vector.

| Private run under `.local/` | Samples / beyond 5 m | SHA-256 of `native-ack.jsonl` |
| --- | ---: | --- |
| `bazzite-menu-travel-mesa-default.q8RKxM6F` | 293 / 149 | `e097b6f70382b01598c771081b0f060aef4653796a47639fb952e8a632d1a64a` |
| `bazzite-menu-travel-settled.h7ekXci6` | 314 / 162 | `62ff3e38468e16c60072948f3ac9fa28681e3ebd3b2d5a9c779676ad707a155b` |

## Two native Linux cockpits at the surveyed gate seam

On private internal pin `01c8bcae`, two Bazzite X4 cockpits joined one
Fedora GOG provider over the regular Multiplayer menu and private LAN
TLS. The provider used four verified llvmpipe workers and FSR Performance.
A stock MD setup cue moved the two stopped ships in a copy of the marked
Black Hole Sun V world before opening the listeners. Its 181-actor
clearance survey passed. The first and late client downloads matched the
provider's independently archived marked saves. The late menu needed a
stock back/reopen to show its existing roster. Both pilots controlled
their assigned ship in running window 3. Only XNA-002 enabled the private
crossing prototype.

A private Python input script raised a NameError after its initial
Travel input. The stock brake ran and BBS-493 stopped 6.765625 m farther
along the cleared line. Both cockpit sessions stayed connected. After
offline checks covered the normal loop, lost observer, and failed input,
one corrected stock flight started from that measured zero-speed
position. No stock or fixture reposition occurred between the two
inputs. XNA-002 remained at (−204000, 8000, 108430) m with zero speed.

| Native result | Evidence |
| --- | --- |
| BBS-493 geometric seam bracket, same sector and +Z course | Source #4488 at (−200000, 8000, 108418.7734375) m and 348.527 m/s, then #4489 at (−200000, 8000, 108460.4453125) m and 349.981 m/s. The source ACKs carry sector but no native parent-zone ID. |
| Source peak and stable stop | 393.475 m/s. Stock brake after the configured post-seam course bound. Source #4545 at (−200000, 8000, 109372.4375) m and zero. |
| Last logged ordinary XNA receiver read | Radar slot bound to BBS-493 (registry 1077), serial 8. Source #4486, native (−200000, 8000, 108319.9609375) m at 343.593 m/s. |
| Observer failure | The track reported `anchor_observer_mismatch`, then `closed_uncertain` with `velocity_cleanup_uncertain`. No crossing queued, no MD dispatch, and no resumed native read through source stop. The trace names the failed cleanup anchor and gives no individual pre-dispatch veto. |

The result demonstrates a stock source flying through the surveyed
sector-space boundary and stopping. It leaves native moving-observer
crossing unverified in a live two-pilot session. No second seam flight
was attempted.

At the start of the corrected flight, the ships were 4280.215 m apart.
At the last native observer read they were 4001.513 m apart. They were
drawing closer. That distance comparison leaves the actual eligibility
of the radar and visibility checks open.

XNA-002 returned to the stock title menu first, followed by BBS-493 at
17:36:21 UTC. The final zero-speed terminal ACKs were #2930 and #5260,
respectively. Both desktop exits returned 0. Fedora paused and confirmed
a successor with matching CURRENT and CONFIRMED, then shut down. Both
native client scopes and the provider scope had no remaining owned
processes. The Fedora listener closed and the donor hashes were unchanged.

Final checkpoint `9069618aba6e4e7690e372c877aed247` carries marker
`4a6bec5490060b08b4d22398bd655457`. The generic position checker could not
resolve the saved default zone frames. An offline read of the marked XML
using the matching stock sector catalogue resolved BBS-493 to
(−200000, 8000, 109371.742) m and XNA-002 to (−204000, 8000,
108430.000375) m. These positions differ from the final native ACKs by
0.6955 m and 0.000375 m respectively. The saved successor was inspected
offline.

Private evidence is under `.local/fedora-real-seam.XYgGulZg/` and
`.local/bazzite-real-seam.r8nGPQyZ/runtime/.local/pilots/`.

| Evidence | SHA-256 |
| --- | --- |
| First aborted input trace | `347658419069c25d45669ec3481241f33defdf2932a2d868e52e4476e101b17d` |
| Corrected stock flight trace | `b25d7026dbfe1fbbdb4552d0dfdda7cb4dd12a519d8c3a378b22fc6c40067d34` |
| Native XNA engine log | `dc1cfae6dc163a8245ab685c535f66f746a4ac4540e40e85344a86a091732cee` |
| Final Fedora result | `57ce52c9af95150509527d4fec7ae119197de753ec793ea6290f1c86d2fb4b60` |
| Final Fedora save | `64f8fade4fd143f4da437bd11af7baf3d9042dffba265b1e234f7237ce986c3b` |
| Final stock frame position check | `236abcc49958bf09005012485b6b13bf7fbf7fefe5b6e395eaf1189588084998` |

## One native observer replayed the recorded BBS seam flight

The diagnostic used one private Bazzite X4 cockpit, the marked late
admission save `dd6641f0ba2e40ddaa5a9c14146ed1e8`, and the ordinary Company
motion path over loopback. The first attempt verified both native zones
but its private setup cue timed out before it could place BBS at the
recorded start. It sent zero source samples and issued zero movement
writes.

The corrected fixture loaded the same save and omitted the setup warp.
Twenty recorded stationary samples gave the ordinary receiver 2.285 s
of pre-roll to move the BBS copy 6.765625 m along its original line. A
fresh independent native read matched the exact source start at
(−200000, 8000, 106906.765625) m and zero speed in the starting zone.
XNA stayed at its saved pose. The tape then preserved the actual source
XYZ, velocity, attitude, and relative capture and game times through the
first verified stop and the zero-speed tail. It contained 153 rows
`#4411–4565`, with gaps at `#4435` and `#4471`. The peak across all
retained source ACKs was 404.757 m/s. The input loop's sampled peak in the
LAN flight was 393.475 m/s.

| Native receiver check | Measured result |
| --- | --- |
| Single crossing dispatch | 7.968 ms in game time from admission to dispatch, 0.082 m from the projected pre-warp pose, and a 0.867 m physical step. |
| Two destination MD/FFI pairs | Position agreement 0 and 0.000125 m at retained precision. Distance from projected path 1.941 and 0.016 m. |
| One stock velocity SET after both pairs | Requested 348.846 m/s, confirmed at 347.135 m/s. |
| Continued motion and stop | Native radar read at source sequence `#4491` showed 357.183 m/s. The final native position matched the tape at (−200000, 8000, 109372.4375) m, in the surveyed destination parent at 0 m/s. |

The replay sent all 153 rows under a modeled 50 ms capture-to-publish
delay. Publish schedule error was 1.628 ms median and 3.031 ms p95. The
original log sampled the receiver approximately every half second, so it
could not supply a complete arrival or cockpit frame schedule for replay.
At the last source readback ID common to both runs before the failure
(`#4486`), its capture-to-arrival time was 134.17 ms on the LAN and
55.99 ms in the replay. Both captures and both receiving cockpits used
Bazzite's monotonic clock within their respective runs. The LAN cockpit
was applying input `#4486` at Z 108319.961 m. The replay already had
input `#4487` at Z 108336.492 m. The two log intervals contained 49 and 65
pose readbacks, respectively, with maximum gaps of 13.48 and 9.52 ms.
These samples show different delivery and playback timing before the seam.
They do not identify which guard first rejected the LAN flight.
No first refusal or uncertain cleanup was observed in the replay. The native scope exited successfully with zero
owned processes and no remaining native lock. This establishes that the
recorded source trajectory can cross under the replay schedule. The
cause of the earlier LAN observer mismatch remains open.

Private evidence is under `.local/bazzite-real-seam-replay.ua5KEKs1/`.
The attempt directories are `runtime/.local/native-gate-zone-zone` and
`runtime/.local/native-gate-zone-zone-02`.

| Evidence | SHA-256 |
| --- | --- |
| First setup refusal result | `5ab4c44c2874d7ddac98f72271a049e52085c26a4267d4b22eddcb0281ab1dc4` |
| Captured source tape with pre-roll | `2109c2c2d1a0c9bb7b992c3b1a6e28871e97f3b1163e6cf684a6ac9ca55bb96e` |
| Corrected native replay measurement | `be9fc1483383c84e280f9061f2274c8659ec68953d79eae7040ea1bbd5e4d594` |
| Corrected result and cleanup | `052b8ba6f5abd9bb7d53a403bb264fa406f486dc69c830f7c2d30c22d68a59f7` |
| Corrected native X4 engine log | `71963df7428e1f834f602af1fdb3b3ccced779b288e408dc2173859d37047b98` |

## The instrumented two-pilot LAN trial crossed the seam

On private pin `a3a20fae`, two real Bazzite cockpits joined a copied
Fedora GOG world by the ordinary Multiplayer menu. Four llvmpipe threads
and FSR Performance were verified. The private Xvfb used Vulkan with
GLX disabled. The same stock preparation fixture put both ships at their
surveyed starting positions, checked clearance against 185 live actors
and captured a marked save before opening admission. Both real downloaded
offers matched the independently archived provider saves.

Before flight, the private stationary radar witness was corrected to
parse named fields in the Lua log independently of their order. Both
seats were still stopped at their exact prepared positions. There was
one genuine launch from BBS-493 and no reposition during the measurement.
XNA-002 stayed stationary in the same sector.

| Native measurement | Result |
| --- | --- |
| Source seam bracket | BBS #3115 at z = 108395.1015625 m and 348.317 m/s, followed by #3116 at z = 108436.28125 m and 349.560 m/s |
| Observer dispatch | One native queue and dispatch, old zone `0x41b15`, destination `0x41f05`, same BBS actor `0x41bf2`. Actual move from the MD pre-warp pose to the requested point measured 1.774 m |
| First and second independent MD/FFI pairs | FFI z = 108439.59375 and 108447.2734375 m, with matching destination poses and MD speeds of 348.805 and 347.261 m/s |
| Velocity restore | One stock SET requested 348.046 m/s. Native confirmation gave 344.986 m/s and 0.06646 m error relative to the projected position |
| Stock brake and endpoint | Source #3172 was stopped at (−200000, 8000, 109428.7265625) m. XNA independently observed BBS at the same XYZ with zero velocity by #3177. The sanitized trace contains 29 logged observer reads through that stop and no uncertainty fence |

The maximum source speed recorded before the brake request was
398.174 m/s. The full native ACK stream briefly reached 410.838 m/s
after the request. The source ACKs identify the sector and physical
path. The native parent change above is from the observer's paired
readbacks. This is one moderate-speed Linux LAN crossing.

The stock Return to Start Menu acceptances were 18:38:34 UTC for XNA
and 18:39:23 UTC for BBS. The final stationary pilot ACKs were #1823
and #4470. Both Bazzite scopes exited normally. Fedora returned a clean
paused result with two real admissions and zero owned survivors or
listeners. The copied donor hashes were unchanged. The final
checkpoint `9d57135909e845d69a372ea2cfe200dd` holds marker
`496945d3298ff32758ec73fb235bea8a`. Its sector positions, resolved
with the stock catalogue, agree with the terminal ACKs within
0.000438 m for BBS and 0.000375 m for XNA. The save was inspected offline.

Private evidence is under `.local/fedora-seam-diagnostics.ochJhbsN/`
and `.local/bazzite-lan-seam-diagnostics.awJYidvX/runtime/.local/pilots/`.

| Evidence | SHA-256 |
| --- | --- |
| Sanitized pilot measurement | `d18900c3eef623731a0d00e2b07ed1e8763cb55f33c31e9698cab38ea0b5e45b` |
| Native crossing rows | `f8c3c76d1eb01b54da25d00c4ee0d9881cf56e02eb0e2a7467c53d230d7e953e` |
| Final provider result | `4fe4b05f98fac7bf837168a5288af6123d18ada4633283e47384900f4702577b` |
| Final marked save | `5bbf2273b40dba3880c8a78210cdbe8990efbd7abb9968dda4324bc045023948` |
| Final stock frame position check | `53f7a97d02c8898ddcc7b4bd2c07f024860169414798b1a32ea7cc7120cdd5e9` |

## Provider wake during a pending position read, 14 December 2026

The optional `--trial-provider-motion-wake` admits early motion polls on
bound pilot sockets. The world owner keeps its original deadline and
continues watching the outstanding X4 reader. Control and native replies
take precedence. The rolling 100 ms budget allows four wakes per ship
and sixteen overall. The default loop is unchanged.

A loopback comparison at `81d56d05` replayed the two clients' first-write
offsets from the retained 5 December turn and brake. It used synthetic
coordinates, real TCP sockets and one continuously pending simulated
pose request with replies every 371 ms. Both arms accepted 417 samples.

| Local measurement | Ordinary loop | Motion wake |
| --- | ---: | ---: |
| Sender write to provider acceptance, median / p95 | 44.106 / 92.483 ms | 0.148 / 0.200 ms |
| Sender write to observer decode, median / p95 | 44.183 / 92.719 ms | 0.258 / 0.357 ms |
| Observer samples received | 415 | 417 |
| Simulated pose response delay, p95 over 65 replies | 0.426 ms | 0.111 ms |
| Owner CPU during traffic, percent of one logical CPU | 0.344 | 0.611 |

The wake arm made 291 eligible passes with a pose pending. This single
comparison isolates owner scheduling. It excludes the game's actual
read cost, client capture, TLS, WAN and on-screen playback. Private
replay and raw output are under `.local/pending-wake-replay-14dec.EPGZK2E8/`
with result SHA-256 `eb654f15bf67bbc96e1f05ff1c50027950b68c535a96cc63d29774ab5cf5ef5b`.

## Slower internal boundary on Bazzite, 14 December 2026

The private crossing adapter at `cb0afe0f` accepted 100–605 m/s. A new
velocity track also checked the zone at the measured position before
its first write. This followed the separate [highway exit trial](AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md)
in which the observer lost a decelerating pilot near 154 m/s. That
trial had no crossing adapter. The test below used a surveyed route,
a single real observer and a simulated source. It did not repeat the
unplanned motion from the highway exit.

The sender supplied 2,119 samples with a 154 m/s cruise speed. After
a new 132-point survey X4 moved BBS-493 (actor `0x42ffc`) from zone
270148 to 271114. The physical step measured 0.594 m, 9.062 ms after
admission. The first two destination path errors were 0.988 and
0.046 m. The velocity request was 153.411 m/s. X4 confirmed 152.574
m/s. All 537 independent destination position pairs agreed within
1 mm. The route ended at the intended point with zero speed. A further
20 samples after revocation showed zero speed. The source had already
braked, so this provides no evidence for an emergency STOP in motion.
No owned process or lock remained.

The native acceptance result passed. The separate postflight checker
exited 1 because it expected the index before the slot in the revocation
line. A second parser read the original log by field name and confirmed
the result. It accepted either field order and rejected 18 tampered
controls. Private output is under
`.local/bazzite-seam154-cb0afe0f.LGnraWe1/runtime/.local/native-gate-zone-zone-02/`.

| Evidence | SHA-256 |
| --- | --- |
| Native result | `d9fe0b042a55ddab09eafc457891216138f72fea51e802f1d7445402660dbd03` |
| Replay | `a86cfa13e62f53b5f017fb67a94d65c8b1530b40d319cbe67ec16ec44d03e854` |
| Independent check in `.local/validation-14dec/seam154-recheck.json` | `905814551db3de8279eb6d6d4eab25f604ebdab494d2dd92c5fd47c3a92cae1a` |

### Sequential crossings in the private adapter

The preceding run used a single-use adapter. The follow-up Lua
regression traverses two simulated boundaries in sequence. The bridge
allows one outstanding request. Both native position proofs and the
matching velocity restoration must complete before the next request.
Late replies cannot release the next crossing. A timeout keeps the
bridge blocked. The MD template retains the latest ticket, accepts only
its immediate successor after two reads, and ignores additional Verify
requests for the completed ticket. The 84 focused checks include LuaJIT
execution and XML contract checks.

The `b26cf261` Bazzite observer subsequently followed a synthetic remote
flight over 19.25 km, out and back across the same boundary. A fresh
survey preceded the flight. Both tickets addressed BBS-493, actor
`0x42ff9`, with no setup warp at turnaround.

| Ticket | Zones | Actual step | First / second path error | Confirmed Z velocity |
| --- | --- | ---: | ---: | ---: |
| 1 | 270145 → 271111 | 0.774 m | 0.800 / 0.066 m | +152.727 m/s |
| 2 | 271111 → 270145 | 0.515 m | 1.087 / 0.020 m | −152.529 m/s |

X4 reported 16 exact zero readings at the turnaround point. All 19
post-revocation readings were at rest at the starting point. The largest
timed trajectory error was 31.63 m. All 14 checks passed and no owned
process remained. The source had already stopped before withdrawal.
This tests sequential internal zone transitions with a real Linux
observer. It does not cover simultaneous crossings, high-speed travel
or a Windows client. The private evidence in
`.local/bazzite-seam-return-b26cf261.tkgahmoA/runtime/.local/native-gate-zone-zone-02/postflight.json`
has SHA-256 `61a4c54da0fe23698504cfc617c4e292b4fc111b80ecf2c1a6e0fc0cd587499b`.

## Local interruptions and the Windows menu, 14 December 2026

At `c6760daa` a locally validated movement gap retires unsent updates
and radar queries, including a gap in the same socket drain as a new
sample. The sender finishes any frame already started on TCP. Its late
receipt no longer qualifies the old position for a radar query. The
first new position goes out without inherited velocity even if another
sample replaces it before transmission. Two local socket tests failed
before the change. All 130 focused motion checks passed afterwards.
This does not send an explicit transit event to the server.

At `7b7090fd` an isolated Windows menu trial can select
`-TrialCockpitCrossing`. It requires `-CompanyCockpitPlayback`,
`-CompanyCockpitContinuousPlayback`, `-CompanyCockpitNativeVelocity`
and `-CompanyFlightTrail`. The crossing is disabled by default.
The registered Windows workspace binds the crossing script to each
new admission, rolls it back on publication failure and restores the
template after withdrawing the descriptor. Direct-launch profiles
do not include the trial.

The existing crossing guard still accepts 100–605 m/s only. The
separate higher native speed setting remains disabled in the Windows
menu. Linux-hosted tests cover the option bundle, temporary package
contents, simulated Windows workspace and Lua menu. PowerShell, stock
Windows X4, a live crossing and the subsequent stop need Windows
evidence. The earlier unanchored STOP in Cobalt's run 7 used a
different fixture.

## Coast after a confirmed cockpit velocity update, 14 December 2026

The private Bazzite observer at `7b7090fd` used the existing BBS-493
ship and a simulated pilot. Two stock warps set up the test. The
observer brought the ship near the boundary and received a matching
acknowledgement for velocity request 21 (600 m/s). No further position
write, velocity SET or warp occurred during the 0.201 s measurement.

| Paired sample | Sector z (m) | Speed (m/s) | Zone at position | Actual ship parent |
| --- | ---: | ---: | --- | --- |
| 153 | 108,357.352 | 598.927 | 270141 | 270141 |
| 173 | 108,432.633 | 583.648 | 271107 | 270141 |
| 183 | 108,470.211 | 575.871 | 271107 | 270141 |

MD and FFI positions agreed within 1 mm for all 31 pairs. The last
11 were on the far side according to `GetZoneAt`. The ship retained
its old parent through the last observation, 64.81 ms of game time
after sample 173. The run leaves later reparenting open. A change in
the zone at a position alone cannot confirm a native handoff.

After measurement the unanchored STOP receipt showed z moving from
108,474.023 to 108,351.992 m as speed reached zero. The 122.031 m
rollback returned to the last written position. This experiment
omitted the normal pre-STOP anchor. The private process closed with
no survivors.

Private evidence is in
`.local/bazzite-coast-7b7090fd.INlCN3QX/coast-evidence.json` (SHA-256
`895a2d8acfebef3a255e0d5fe8a4c9a9fbe57c4a82c83405f0d6acd13ddbcf5d`).

## Crossing while facing away from the flight path

The crossing adapter compared the components of X4's ship-local
velocity directly with the sector flight direction. For one earlier
HVC-420 command (#190), an independent reading about 39 ms later
differed by 110.979 m/s in local coordinates and 0.181 m/s after
using the right, up and forward axes of that reading. The two samples
were taken at different times. A rotated Lua fixture reproduced a
direction rejection with identical sector motion.

At `ee56e335` each dispatch and verification sample carries the
ship's own sector-relative axes. Lua checks the basis and converts
velocity before checking direction, displacement or restoration.
The speed and timing limits are unchanged. The stock MD schema
and 58 focused tests passed.

**The first native yaw trial failed one check.** The private Bazzite
observer followed the previous 19.25 km round trip, with the simulated
pilot now facing 35° away from +Z. On the outbound dispatch, local
velocity (−88.0213, 0, 125.707) converted to (−0.0003, 0, 153.460)
m/s. Both zone crossings restored the intended direction, at +152.607
and −152.577 m/s. However, the two verification reads on each leg
found a heading of 0°. An independent sample 27.86 ms after outbound
dispatch confirmed the reset. Normal playback later restored 35°.
The original failed `native_1` check is retained. The ship was
stationary for all 19 samples after withdrawal.

Private records are in `.local/bazzite-seam-yaw-ee56e335.zbglzZdv/`.

### Keeping the heading in the stock warp

The matched run at `2cf4eeab` added the same measured sector rotation
to the warp itself. The test reused the same donor, observer, tape,
timing and checks. All six MD samples retained 35°. Each leg had
one dispatch, two later reads and a confirmed velocity restoration.
Independent native reads also showed 35° on both sides of the seam.

| Direction | Dispatch speed along Z | First read | Second read | Restored speed | Warp step |
| --- | ---: | ---: | ---: | ---: | ---: |
| Outbound | 153.491 m/s | 153.750 m/s | 153.342 m/s | 152.637 m/s | 0.719 m |
| Return | −153.506 m/s | −153.755 m/s | −153.349 m/s | −152.662 m/s | 0.758 m |

This tests one real Linux observer and a simulated pilot. The adapter
still requires 100–605 m/s. At the observed dispatch intervals of
7.80–7.98 ms, a hypothetical 4,500 m/s straight flight would advance
35–36 m. The existing 2 m lead and 5 m distance limit would reject
such a request. No travel-speed crossing was performed.

All 17 checks passed with 2,681 inputs and 1,310 independent reads.
The maximum disagreement between the two position readers was 1 mm.
There were 17 stationary samples at the turnaround, 13 at the original
endpoint before withdrawal and 19 after it. The ship finished at the
exact starting position with zero velocity and a 35° heading. No
explicit STOP was needed. Private records include
`off-axis-observations.json` and `sealed-evidence.sha256` under
`.local/bazzite-seam-yaw-2cf4eeab.St5Qgqgk/`.

### Crossing at 3,100 m/s with a simulated pilot

One isolated Bazzite observer followed BBS-493 on a new two-way
15.5 km course with the same 35° heading. Each leg starts and ends
with a three-second half-cosine velocity ramp. There are two seconds
at 3,100 m/s. This is a geometric test, not a measured engine profile.
The only way to enable the fast branch is to combine the private
crossing and 5,000 m/s velocity trials. At 605 m/s and below, the
fixed step is still used.

The proposed change leaves the ship where X4 has carried it by the
time the cue runs. The cue checks the current zone, the requested
destination zone at that live point, radar, and no more than 5 m of
deviation from the acknowledged velocity over at most 35 ms. The
predicted position is never a warp target. Lua separately checks the
dispatch receipt, two new position pairs and the velocity restoration.

**First native attempt failed before warp.** At `9845bb52` the adapter
passed its offline checks and schema validation. The game rejected the
unit arithmetic in the path check. Division by 1s left a time value
in the projected distance. The last independent sample before refusal
measured 3,094.26 m/s along the route. Playback fenced the actor after
165 inputs. There was no confirmed stop or return leg. The isolated
process shut down and the donor remained intact. The failed run is
preserved in `.local/bazzite-seam-yaw-speed3100-9845bb52.x0WwhZmw/`.

At `5567c2df` the cue converted the time interval and measured
distances to numbers before projecting. The engine reported no
crossing arithmetic errors. The ship moved 26.57 m before dispatch,
1.30 m from the projection. X4 changed parent and retained 35°.
After 16 ms the first destination read was only 26.61 m farther
along the course. The projection had expected 49.43 m. The 22.82 m
difference exceeded 5 m, so playback refused restoration. A later
independent sample differed by only 0.08 m from the projection based
on that first read. This does not establish when the actor started
moving again. No physical stop was confirmed. Evidence is under
`.local/bazzite-seam-yaw-speed3100-units.qfvMYg9p/`.

At `75c926ea` the first subsequent game update also inspects the
actor's native pose before issuing Verify. Only if the same actor
is in the new zone and still within 0.1 m of the dispatch point,
within 35 ms, can that update set the projection's start time. The
position stays fixed and both later independent checks remain mandatory.

The first native observation in that build measured 0.00025 m from
the warp point in the new zone after 6.315 ms. The two subsequent
path errors were 1.270 and 0.460 m. The projected MD to FFI errors
were 1.211 and 0.792 m. Restoration request 58 asked for 3,089.831 m/s
along sector Z. The restore check rejected its receipt. The previous
logging cadence omitted both the receipt's velocity and its time,
so neither cause can be assigned from that run. No return flight or
verified physical stop occurred. Private evidence is in
`.local/bazzite-seam-yaw-speed3100-entry.0TF7a0qk/`.

A matched diagnostic run at `cc5b9b7e` separated speed from receipt
age. Request 58 asked for 3,089.577 m/s. X4 reported 3,072.653 m/s
within the expected time window. The 16.924 m/s difference exceeds
the 15 m/s limit. The actor had already been in the destination
for 27.387 ms. Thirteen distinct readings fit a decay of about 20% of the
commanded speed per game second, measured from entry. This is a
short observation on one ship, not a universal model of X4 drag.
See `.local/bazzite-seam-yaw-speed3100-diag.XKvPISnt/`.

For fast crossings only, `d5caaf91` requests each successive check
when the previous receipt is processed. MD must return two distinct,
later timestamps, with two distinct native game updates. A pending
reply cannot be retried in the same update. None of the position,
speed, time or actor limits change.

The first native run of that build passed its outbound crossing.
The new zone appeared at game time 370.561876. Restoration returned
14.312 ms later, with an error of 8.845 m/s and a position error
of 0.161 m. The 35° orientation held. The regression test now replays
the measured, translated positions, local velocities, rounded MD times
and native times from this crossing.

**The round trip failed.** After 20 stationary samples at the far
endpoint, the observer accelerated in reverse. At game age 377.733
the independent MD probe saw sector Z 115,429.672 m, while FFI saw
115,428.672 m. Velocity SET 140 reported the latter position at
the same native time. The 1 m mismatch exceeded the independent
0.1 m guard. No return crossing or final stop was established.
The original failure is preserved under
`.local/bazzite-seam-yaw-speed3100-queue.lXr0y8Ov/`.

### Two verified travel crossings with independent measurements

The next run used the same `d5caaf91` movement code, same inputs
and same checks. The regular pose probe now waits for an update
without a velocity write or warp. Separate diagnostic observations
sample the pose before and after the stock velocity instruction.
The 0.1 m comparison and the 0.5 s sample deadline remain unchanged.

On 209 of 235 velocity writes, MD measured a position change greater
than 0.1 m during that instruction. The largest was 1.531 m. The
post-write observations matched FFI within 0.0005 m. This explains
why comparing a pre-write reading with a later FFI pose can fail.
It does not prove which instruction caused the previous 1 m mismatch.

All 19 checks passed on one native Bazzite observer, with 461 scripted
inputs and 242 independent reads during flight and withdrawal.
The largest MD to FFI position discrepancy in those reads was 1 mm.
The maximum gap was 117.4 ms of game time. Both transfers retained
35° and used the same actor. The target stopped at the turnaround
and returned to the exact start at zero speed. All 19 readings after
withdrawal showed that endpoint. The original profile was isolated.

| Leg | Travel before dispatch | Distance past requested point | Projection error | Requested and measured sector Z velocity | Position error on restoration |
| --- | ---: | ---: | ---: | --- | ---: |
| Out | 25.04 m | 23.04 m | 0.97 m | +3,090.01 to +3,079.98 m/s | 0.177 m |
| Back | 25.46 m | 23.46 m | 1.45 m | −3,089.40 to −3,080.25 m/s | 0.167 m |

**Timing still matters.** The source deliberately schedules each
20 Hz sample 50 ms after capture. Playback has a 150 ms interpolation
delay and a clock offset estimate. Comparing 44 observations within
25 m/s of cruise speed with the analytic route at the observer's wall
time gave a median absolute error of 564.18 m and a maximum of
591.55 m. The median corresponds to about 182 ms at cruise speed.
This includes playback delay. It is not a network latency measurement.
The samples straddling a zone change differed from constant velocity
integration by 25.81 m outbound and 2.86 m inbound. One held update
and subsequent catch-up are still visible in the frame data.

The observed entry-to-restoration intervals were 16.23 and 14.81 ms.
A slower machine may exceed the unchanged velocity limit. The run
does not establish 5,000 m/s, a sector change, slower render rates,
a second live pilot or Windows internet play. Private records include
`.local/bazzite-seam-yaw-speed3100-probe.AUokv9h9/` and
`.local/validation-14dec/seam-observation-d5caaf91/`.

### Smoothing the first correction after entry

At `494a49e7` the adapter hands the measured lost displacement to
the position filter once, after successful restoration. Only the part
along the outstanding forward gap is eligible. A stopped or reversing
input, an offset over 50 m, or a gap behind the actor gets no correction
from this rule. The normal filter closes the remaining gap. The pilot's
velocity and heading inputs do not change.

The two isolated observations below use the same programmed flight and
144 FPS target. A step error compares the measured Z displacement to
3,100 m/s in the direction of travel times the elapsed interval. Each
number is from one crossing window of about 40 updates. These are native
observations, not timestamps of frames shown on a monitor.

| Absolute measure in metres | Out before | Out after | Back before | Back after |
| --- | ---: | ---: | ---: | ---: |
| First position write after restoration | 23.67 | 6.47 | 17.02 | 3.47 |
| First resumed step error in game time | 23.53 | 6.34 | 16.89 | 3.33 |
| RMS step error per distinct game update | 7.28 | 3.95 | 4.21 | 6.94 |
| RMS step error per callback, wall time at exit | 4.49 | 3.52 | 3.92 | 3.83 |

The game-time metric keeps the last pose at each repeated timestamp.
At one reversal-side spike, two consecutive callbacks shared game
time 380.50634 s. The second moved the actor 16.125 m. The pattern
also occurred before the crossing. The first correction shrank in
both directions, but the result does not establish smoother display
across the entire flight. Peak scheduled-track deviation was 597.38 m.

**Original verdict: 18 of 19 checks passed.** The endpoint rule
expected every sample before the observer logged withdrawal to also
precede the host's withdrawal timestamp. The host timestamps the
start of the loop before calling revoke. One stationary reading
appeared 1.358 ms after that timestamp and before the observer event.
A separate audit found all 20 readings after the host timestamp and
all 19 after the observer event at the exact starting pose with zero
speed. The original failure stands. Future comparisons should record
the actual revoke call separately and classify in-flight readings.

Private records include `endpoint-boundaries.json` in
`.local/bazzite-seam-yaw-speed3100-494a49e7.AyweTJtk/`. The comparison
script is in `.local/validation-14dec/seam-observation-d5caaf91/wall.py`.

### A slower observer at the same cruise speed

The same observer at `d5caaf91` with a 60 FPS target averaged
61.62 distinct game advances per wall second over the 276 ms window.
The first crossing passed both position checks. The two destination
speeds measured +3,100.00 and +3,090.23 m/s. The last confirmed
command in the original zone had requested +3,100 and returned
+3,090.12 m/s. Each destination measurement was already within
15 m/s of both values.

The additional SET requested the pre-warp value of +3,080.37 m/s.
At 32.42 ms after entry the receipt showed +3,060.40 m/s. The
19.97 m/s difference stopped playback. There was no return leg.
See `.local/bazzite-seam-yaw-speed3100-60fps.dhLYvXNa/`.

The private trial at `24b3fdc9` can retain the ship's existing velocity
when both independent destination measurements agree within 15 m/s
with the pilot input, last command and corresponding native receipt.
This requires a measured hold, the same binding, a live motion lease,
no pending velocity writes and a fresh destination read. No new SET
serial is issued. A separate crossing number identifies the observation.
The lease still requires a stop on disconnect. The ordinary restore
path remains available if the retention checks fail.

### Resuming travel after a held frame at 60 FPS

Each private Linux run used one live X4 observer and the same simulated
pilot at ±3,100 m/s. The test checks a 35° heading, both directions
through one internal zone boundary, the path between independent
observations and a stationary endpoint after withdrawal. The displacement
limit for an interval of `dt` seconds is `3,350 m/s × dt + 5 m`.

* At `24b3fdc9` both crossings retained native motion near ±3,090 m/s.
  The measured holds cost 51.01 and 50.59 m. The former 50 m cutoff
  disabled smoothing entirely. One interval covered 405.343 m against
  a 391.702 m limit. The other 18 checks passed.
* At `acf1496c` the correction was capped at 50 m. The holds in this
  run were only 49.15 and 49.06 m, so the new cap did not take effect.
  The first write after crossing still included catch-up for time spent
  waiting for control. One interval covered 386.133 m against a 385.215 m
  limit. The other 18 checks passed again.

At `d0771555` the first write subtracts the measured forward loss, limited
by both 50 m and the actual gap to the ship. Smoothing resumes on the
following update. The 59 focused tests passed, including a smaller gap,
zero speed, reversed motion and holds on either side of the cap.

The first two traces are in `.local/bazzite-seam-yaw-speed3100-60keep.J0yuHxSG/`
and `.local/bazzite-seam-yaw-speed3100-60keep-acf1496c.u6gfJz03/`.

The matching `d0771555` run passed **19 of 19 checks**. Both passes
kept the 35° heading. At the tightest interval the displacement was
10.383 m below the limit. The following measurements distinguish
the correction written to X4 from the actual travel in that step.

| Direction | Retained speed | Held time | First correction | Step including motion | Step error |
| --- | ---: | ---: | ---: | ---: | ---: |
| Out | +3,090.06 m/s | 15.815 ms | +6.023 m | +55.906 m | +5.783 m |
| Back | −3,089.78 m/s | 16.112 ms | −1.219 m | −50.000 m | −0.981 m |

Across distinct game updates near each crossing the RMS step error
fell from 17.73 to 11.13 m outbound and 16.26 to 11.23 m inbound
compared with `24b3fdc9`. Each crossing still had one update with
zero displacement. The largest displacement from the scheduled route
was 623.790 m, which includes the intentional replay delay. All 18
post-withdrawal reads matched the start pose at zero speed. Both
estimated holds were under 50 m, so the exact cap still needs
live coverage. These are one-run comparisons of engine observations.
Frame presentation and network play were outside the test.
See `.local/bazzite-seam-yaw-speed3100-60keep-d0771555.OXi9uWfi/`.

### Private travel trial through the multiplayer menu

At `0ab02f92`, the Linux player entry point and the Windows menu runner
accept the Python keyword `trial_native_velocity_5000=True` on a private
crossing join. The caller must also opt into cockpit crossing, automatic
radar playback, continuous playback, native velocity and flight history.
Both launchers keep their existing limits by default. There is no new
public launch option. A Windows descriptor without the registered crossing
workspace or without the crossing flag cannot enable the higher speed.

The initial Python integration passed its checks while the Lua menu still
rejected the Windows descriptor. A new Lua case reproduced the refusal.
The updated gate accepts the combination and refuses the higher speed
alone on Windows. The 208 focused checks passed on Linux. They include
simulated Windows joins, repeated admissions, failed publication and
cleanup. Actual Windows X4 and internet play are still unverified.

### A third pilot cancels ship selection

Two native Linux clients joined the GOG provider on Fedora over the
LAN at `16f5fa71`. BBS-493 and XNA-002 were stationary in Black Hole
Sun V, 32.249 km apart. The clients used their normal video settings.
No travel input was sent. The missing readback lines at rest did not
establish a missing radar contact. A ship already at the required pose
can have a valid observation without a write or subsequent readback.

An authenticated third connection opened ship selection and cancelled.
Both pilots resumed publishing their own positions in window 5. Their
receivers had treated the window 3 pause as a permanent revocation of
the other pilot's seat. Matching the engine logs to acknowledged poses
showed the failure in both directions.

| Observer | Other pilot | Rejected sequences after resume | Count |
|---|---|---|---:|
| BBS-493 | XNA-002 | 878 through 2667 | 1,790 |
| XNA-002 | BBS-493 | 1873 through 3914 | 2,042 |

Both pilots left in order. The server paused and confirmed checkpoint
`b59808bf`. The two positions still matched their starting points. This
run did not test a fast crossing or prove that either client could see
the other ship move.

At `a9bf15b7` an automatic radar observer sends a local `RESET_VIEW`
when the movement window changes or a local view expires. The client
stops that track and requests a fresh view serial. Old poses and receipts
cannot cross that boundary. An old heartbeat retries a lost reset.
Actual revocation still sends `END`. The first native observation is
logged separately from readbacks. No server packet format changed.
The 226 focused checks include a menu client over loopback TLS, a
cancelled join with simulated game objects, and a real grant revocation.
An additional Lua check delayed the old pose, reset and end across
the new view.

### Returning to radar after a sector change

The same seat can leave a sector while an observer is connected or while
the observer's movement link is offline. Both loopback TLS cases initially
produced a permanent `END`. A returning pilot could then have the correct
server grant and still fail the cockpit's generation check.

The private menu attachment now accepts `route_reset_trial=True` for
automatic cockpit playback. Both ends must negotiate `route_reset`.
When an observed pilot changes sector, the server ends the old view
without sending the new sector or position. After a disconnect, it
distinguishes a still-admitted pilot from a replaced grant by epoch,
ship and generation. A fresh radar view and a new accepted source sample
are required for playback. Other pilots' views keep running.

The connected and disconnected cases both passed after the change,
including permanent revocation after return. A simulated older provider
kept its radar roster on retry. Older peers keep their original end
semantics. The trial is off by default. These tests use real TLS sockets
and simulated cockpits. They do not prove an in-game gate crossing.

Both internal launcher entry points now accept the programmatic keyword
`route_reset_trial=True` (`authority_linux_player_client.main` and
`authority_windows_menu_client.run_windows_menu`). It is off by default
and requires automatic cockpit observation. A missing motion service
refuses the trial before a ship is reserved. A motion service without the
new capability still uses the old protocol. The trial changes how an old
view is retired. It does not activate the separate in-sector crossing
adapter or raise the speed limit. The combined suite passed 393 checks
including simulated menu admissions, Lua playback and loopback TLS.
Native Windows and a pilot leaving and returning in game remain open.

### Two Linux clients on the Fedora GOG server after view renewal

The second LAN experiment used provider `8a6d2e85` and clients
`a9bf15b7`. Both ran the normal menu with private profiles. XNA alone
used the private crossing adapter and higher speed limit. The additional
sector-departure handshake was absent. The pilots stayed in Black Hole
Sun V throughout.

1. Both clients read the exact stationary peer position at 32.249 km.
   The third connection cancelled after receiving the three available
   ships. Neither original grant changed. BBS renewed its radar serial
   from 4 to 8, XNA from 2 to 6. The first observations after resuming
   matched XNA sample 241 and BBS sample 1205. Capture to observation
   took 31.398 and 26.780 ms on the shared Bazzite clock. Neither
   cockpit rejected the generation.
2. With one brief stock throttle input, BBS moved 80.18359375 m and
   reached 47.711 m/s. All 69 logged XNA readbacks in the pulse sample
   matched the source data. The observed ship stopped at the exact
   endpoint. Motion and the radar binding are witnessed in X4. There
   was no human assessment of the rendered movement.
3. During travel BBS reached 3,075.492 m/s, crossed into RHQ-849 and
   stopped at sector Z 114,715.796875 m. Of 72 matched observer readbacks,
   13 showed both ships' measurements above 2,500 m/s. Median separation
   from the pilot's position at the **same instant** was 463.962 m
   (maximum 508.104 m) in those 13 samples. This includes playback delay.
   Capture to launcher arrival across the 72 records had median 19.940 ms.
   Arrival to native read had median 99.568 ms.
4. **The observer failed the crossing.** XNA read the destination twice,
   then stopped playback at restore request 348. X4 acknowledged
   2,975.078 m/s against 3,014.061 m/s requested. The 38.983 m/s difference
   exceeded 15 m/s. A separate local binding loss for stationary XNA on
   BBS recovered on the next update.
5. After both pilots exited, the confirmed paused save `6c967a0d` put
   BBS in RHQ-849 within 0.125 mm of its last position and XNA in
   CYA-453 within 0.375 mm. This is a saved-file check only.

Local evidence is under `.local/bazzite-lan-view-resume.pMNWuFhr/`,
`.local/fedora-seam-reentry-8a6d2e85.Bd6WCOrN/` and
`.local/pause-observation-a9bf15b7.A4ybVDv4/`.

### Measured speed loss at a held zone entry

In the failed run the independent clock saw entry at 464.867087051 s.
X4 reported 3,014.084 and 3,004.183 m/s at native observations
464.899533543 and 464.915850424 s. Their difference gives a forward
loss of 606.795 m/s per second. Applying that rate for the 64.913 ms
from entry to the restore receipt predicts its speed within 0.406 m/s.
Across eight available logged transitions (seven from earlier simulated
pilot runs), the largest such residual was 0.406 m/s. This is a fit to
recorded data, not independent validation.

At `365b81b5` the private high-speed trial can check this explanation
when the ordinary velocity check fails. It needs a measured held entry,
two independent destination observations, forward loss between 18 and
22 percent of measured speed per second, at most 70 ms since entry,
no more than 45 m/s raw difference and at most 1 m/s residual. The
receipt, live actor, timer and 5 m position checks still apply. The
experiment never changes the command or fabricates a receipt. A Lua
regression reproduces the failure with the logged speeds and times.
The final position in that test is synthetic. The original run omitted
it after rejecting the velocity. The 59 focused checks passed.

### First completed high-speed LAN crossing with two native pilots

The comparison used `365b81b5` on all three Linux instances. The server
ran the GOG build on Fedora without a GPU. Two clients on Bazzite joined
via the normal menu. XNA used private crossing and the 5,000 m/s trial.
The optional sector departure negotiation was off. The path crossed one
**zone inside Black Hole Sun V**. It did not pass through a sector gate.

A third, scripted offer was cancelled to refresh the corridor survey.
Both stationary ships reappeared with the original generations and new
serials. In the refreshed save a small police ship was 971 m from the
stationary observer. It was 4,410 m from the nearest point of the flight
path. Only BBS received flight input.

BBS started from sector Z 57,000 m, reached 3,080.268 m/s and stopped at
114,721.2578125 m. XNA followed it across the boundary and reported the
same endpoint and zero speed. All 93 logged readbacks in the analysis
interval matched acknowledged pilot samples, including 20 beyond the
boundary. The main observations are as follows.

| Measurement | Result |
|---|---:|
| Travel and stopping interval | 44.62 s |
| Acknowledged source positions | 379 |
| Median capture to observer launcher | 19.587 ms |
| Median launcher arrival to native read | 99.548 ms |
| Longest reported readback gap at crossing | 129.864 ms |
| Longest reported readback gap outside that interval | 35.423 ms |
| Both measurements above 2,500 m/s | 15 logged reads |
| Same-instant distance, median / maximum | 471.128 / 558.163 m |
| Distance to the source 150 ms earlier, median / maximum | 48.464 / 100.305 m |

The two position comparisons use linear interpolation of acknowledged
positions on the shared Bazzite clock. The second uses the configured
playback delay. The log samples are sparse. In particular, a gap between
readbacks cannot establish whether the actor moved smoothly between them.
At least ten native deviations triggered new blends. No logged position
stepped backwards. The moving player's binding to the stationary observer
was briefly lost and reacquired. No human judged smoothness.

Retention failed against the pilot rate by 19.165 and 28.947 m/s.
Restoration requested 2,999.322 m/s. X4 returned 2,960.724 m/s after
63.963 ms from held entry. The measured loss was 603.808 m/s², yielding
0.023 m/s residual. The independent position error was 1.349 m. This
was a fresh observation after fitting the guard to the earlier runs.
It establishes one successful passage in this direction on this ship.
Windows, a WAN link and a human assessment remain outstanding.

Across the longer interval through logout, all 174 logged XNA readbacks
matched the pilot stream. The provider verified 13 position writes. On
last exit it paused the world and published checkpoint `80fbbd5d`. Both
the current and confirmed pointers selected this save. Reconstructing
sector positions from the saved zone origins and local coordinates gave
the following results against the last accepted pilot positions.

| Pilot | Last sample | Zone before flight | Saved zone | Position error |
|---|---:|---|---|---:|
| BBS-493 | 3601 | CYA-453 | RHQ-849 | 0.1875 mm |
| XNA-002 | 2156 | CYA-453 | CYA-453 | 0.3750 mm |

Both clients and the provider exited cleanly. The 73 provider evidence
checksums verified.

Private evidence is under `.local/bazzite-lan-travel-365b81b5.VdgqNbCy/`,
`.local/fedora-seam-restore-365b81b5.OVLewimF/` and
`.local/pause-observation-a9bf15b7.A4ybVDv4/decay-summary.json`.

### Cold load of the saved endpoint

The ordinary source check rejected the complete test directory with
`source saved-state scripts differ`. The directory still contained
`real_seam_prepare.xml`, the one-time setup script for this flight.
On a separate copy we verified the setup script and its completed guard,
archived it outside the active extension and imported the 19 expected
files without changing their bytes. The original source stayed intact.

A fresh Fedora GOG process at `365b81b5` passed the ordinary source
check on this import and ran `--verify-company-pose`. X4 reported the
marker for `80fbbd5d` and remained paused with zero admissions. Both
registry indices, ship codes and sectors matched. The UI returned the
last accepted pilot coordinates exactly. Mission Director reported Z
114721.258 for BBS and 89000 for XNA. The largest difference from the
saved XML was 0.375 mm. The process exited successfully without another
save. All 12 cold-load evidence checksums verified.

The load is correlated by marker and native observations. The runtime
still reports `exact_loaded_file_proven=false`. This was a verified
private import, not an unattended restart of the unmodified test folder.
Evidence is in `.local/fedora-seam-cold-365b81b5.NZICZhso/`.

### Keeping a stationary pilot in view as the observer changes zone

The moving pilot's cockpit reported `binding_lost`, then reacquired XNA
with sample 1759 at zero distance from its local position. The capture
time of 1759 falls between BBS samples 2719 and 2720, which bracket the
zone change. This cockpit did not log the specific identity check that
failed. The timing suggests a cause that we can reproduce offline.

The observer used to require a verified write to the target before its
own cockpit could change zone. A stationary pilot at the correct position
requires no write. A LuaJIT test using the rounded capture times and
positions of XNA samples 1756–1758, simulated arrivals and an emulated
X4 interface reproduced the stop against `d76e541e`.

Continuous playback can now establish the view when two successive
samples have zero velocity and identical positions, both the measured
and displayed coordinates match exactly, and the observation is recorded
successfully. Capture interval, arrival gap and latest sample age are
each bounded by 350 ms. This only relaxes the observer's own zone check
for an active pilot in the same sector. It grants no proof of motion,
velocity acceptance or permission to move the target across a boundary.

The same test now keeps one binding, makes zero stationary writes and
follows subsequent simulated acceleration. A missing pilot, lost target
identity, a new target zone, a sector change, one sample, a delayed pair
and ordinary playback all retain the refusal. The 123 focused checks
passed. The new reverse-direction behavior still needs native verification.

## Bounded compensation for irregular arrivals, 15 December 2026

The private Lua option `trial_arrival_compensation` applies only to
continuous pilot playback with native velocity. It is off by default.
The usual 150 ms display blend remains. The trial uses a 125 ms
interpolation buffer. When the capture clock predicts more travel than
the time since receipt permits, it may use up to 50 ms of that excess.
This is a ceiling, never a fixed advance added to every sample.

At receiver age `a` in seconds, cap extrapolation at
`a + 0.050 * (1 - a / 5)`. While that cap binds, the position advances
at 99% of the reported velocity. Both the display prediction and the
native request use that derivative. The native speed guard also checks
the original magnitude. At five seconds the allowance reaches zero and
the existing stale cutoff still closes the track.

Two recorded turning flights provided fixed arrival times and render
cadences. Their measured settings reproduced 2,469 and 2,570 renders.
The table compares the normal 150 ms playback to the trial on the same
inputs above 1,000 m/s. Position error uses the source trajectory at
render time. Step error is the length of the difference between the
two displacement vectors over the same frame interval (up to 50 ms).

| Trace | Frames | Median error, default / trial | Worst step error, default / trial | Extrapolated frames, default / trial |
|---|---:|---:|---:|---:|
| First turn | 201 | 226.48 / 198.24 m | 2.83 / 2.80 m | 129 / 164 |
| Second turn | 223 | 210.78 / 181.33 m | 7.74 / 4.85 m | 126 / 167 |

With just a shorter buffer the worst steps reached 4.48 and 10.54 m.
The combined trial relies more frequently on prediction. Sudden turns,
loss and native engine integration still need checking in live flight.
These are offline target positions, distinct from native readbacks or
player impressions. Disabling the trial reproduced the prior default
metrics in both replays. The private analysis is in
`.local/return-motion-offline.vst4WC3X/`.

### Single-observer X4 comparison on a third flight

Two fresh Linux X4 processes ran sequentially at `a1fe2ec1`. Each
loaded the same disposable checkpoint and observed a local test peer
replay 326 captured arrivals for BBS-493. The trial ran first. Median
buffer lag minus the estimated clock offset was 125 ms in the trial
and 150 ms in the control. The median arrival time difference between
runs was 0.71 ms for 49 shared samples around the turn and brake.

Each detailed trace reached its 16,384-row limit near 30 s. Both
covered the whole fast interval (17.876–22.440 s). Interpolate the
source between captures at most 250 ms apart. Compare both native
readbacks on the same 20 ms grid with brackets at most 25 ms wide.
All 229 fast grid points were available in both traces.

| Metric | Default | Trial |
|---|---:|---:|
| Median simultaneous separation above 1,000 m/s | 234.24 m | 204.46 m |
| Maximum simultaneous separation | 268.30 m | 230.32 m |
| Median lateral error during the 0.95 s turn window | 1.79 m | 2.51 m |
| 95th percentile step error over 20 ms | 2.79 m | 2.83 m |
| Maximum step error over 20 ms | 5.52 m | 5.12 m |
| Maximum step error over adjacent native frames during braking | 4.21 m | 5.17 m |

Both frames of the largest trial braking step used input sequence
3129. The source advanced an estimated 9.68 m in 7.72 ms.
The requested position advanced 12.66 m and X4 advanced 14.85 m.
The distance between the write and readback grew from 10.40 to
12.59 m. The 20 ms comparison alone would hide this short discrepancy.

Both independent end probes reported zero speed and a matching
endpoint within 1 mm at their output precision. Neither trace supports
a frame-by-frame claim for the last ten seconds. Both clients exited
cleanly. Keep the trial off by default. It reduced lag on this tape
without demonstrating consistently smoother flight. No remote Windows
pilot or human observer took part.

The paired metrics, per-frame measurements and scripts are in
`.local/bazzite-lag-trial-a1fe2ec1.Opb7QkYb/runtime/.local/lag/`
(`paired-native.json`, `stock-metrics.json`, `trial-metrics.json`,
`peak.json` and `paired-evidence.sha256`).

### A repeated simulation time during braking, 15 December 2026

Two earlier Linux flights each contained one pair of consecutive X4
readbacks with identical game times during the first second of braking.
The observer clock advanced about 11 ms. The ship moved 0.94 m then
38.98 m on the first flight and 0.66 m then 44.56 m on the second.
The second step in each pair had the largest displacement error in
that flight's one-second braking window.

The observer wrote a new position during the repeated game time.
Movement from that position agreed within 2.2 cm with the previously
measured velocity integrated over the next X4 time step. For an offline
estimate, remove the intervening write displacement from the next
position. Keep the clock, velocity and subsequent absolute writes
unchanged. Compare adjacent observations less than 25 ms apart with
interpolated pilot displacement at the same read times. Reject pilot
capture gaps over 250 ms.

| Flight | Input sequence | Omitted distance | Largest measured step error | Largest modelled step error |
|---|---:|---:|---:|---:|
| 150 ms buffer | 3040 | 11.45 m | 27.62 m | 16.17 m |
| 125 ms buffer | 1841 | 14.21 m | 24.80 m | 13.59 m |

This leaves the original short step in place. It cannot remove the
underlying render delay. A separate model carrying at most 1 m of
position correction into subsequent frames reduced both medians at
high speed but increased the second flight's 95th percentile step
error from 5.64 to 5.86 m. That adjustment was left out.

The private Lua option `trial_same_tick_coast` at `f67b750c` is off by
default. A qualifying readback may omit one write on the same game
tick. The next frame has no outstanding write and cannot qualify again.
A newer report, a change in heading, an unresolved velocity request,
a speed outside the native limits, or a zone change prevents coasting.
The existing expiry and STOP handling still apply.

Both recorded frames passed the kinematic check with residuals of
0.63 and 0.55 m. The recordings lack complete command and zone history.
With a simulated adapter veto both omissions were rejected. The 87
focused checks included synthetic v3 and v4 flights. No native flight
has demonstrated this option yet. For the next native comparison,
track `same_tick_coasts` separately from writes and readbacks. A flight
with no repeated tick gives no evidence about the effect.

See `coast-inputs.sha256`, `held-frame.log`, `held-lua.log` and
`bracketed-blend.log` under `.local/return-motion-offline.vst4WC3X/`.

### Coverage of repeated game times in archived receiver traces

The two original receiver logs each contain one pair of consecutive
native position reads with equal game times. They occurred at inputs
3040 and 1841, among 207 and 227 reads respectively with measured speed
above 1,000 m/s. The two later Linux tape replays each recorded 3,970
reads, including 608 and 599 above that speed. Neither captured any
consecutive equal game times. The recorded network arrivals alone
therefore do not reproduce the original simulation timing.

Collect the count of equal-time readbacks alongside the actual coast
count in the next live travel run. This distinction separates missing
coverage from a guard declining the optimization. The retrospective
scan ran against the archived logs without starting another game.
Private evidence is in `.local/return-motion-offline.vst4WC3X/` as
`repeated-tick-coverage.py` and `repeated-tick-coverage.log`.
