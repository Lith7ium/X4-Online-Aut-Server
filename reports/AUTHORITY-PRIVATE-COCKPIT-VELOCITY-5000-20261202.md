# Private native cockpit velocity trial

Two independent Bazzite runs tested receiver revision `2d1a1821` with the
private 5,000 m/s limit. Each used a fresh copy of the same marked base-game
checkpoint, one native KHI-630 cockpit observing HVC-420, and a synthetic
motion publisher on authenticated loopback. The two cases varied source input.
Both used the same velocity limit. The regular 2,500 m/s setting and operator
kit were unchanged.

| Measurement | Braking with updates | Loss at cruise |
|---|---:|---:|
| Peak source rate | 4,500 m/s | 4,500 m/s |
| Peak reconstructed SET command | 4,950 m/s | 4,950 m/s |
| Peak native SET readback | 4,938.013 m/s | 4,938.171 m/s |
| Peak independent stock speed | 4,950 m/s | 4,950 m/s |
| Confirmed native SETs above 2,500 m/s | 56 | 33 |

The brake case recorded 33 intermediate stock speeds during deceleration and
43 readings at 0 m/s from 14.977 to 19.389 s while zero-rate source samples
still arrived. The position stayed fixed in the tail. The 4,500 m/s SET
returned 4,490.831 m/s in this case.

The loss case left the authenticated TCP connection open and withheld motion
updates at cruise. The receiver reported `stale_5s` 5.002789 s after the last
accepted arrival. The matching lease's STOP receipt followed at 5.008543 s
with 0 m/s. Sixteen subsequent stock readings showed 0 m/s and no further
drift at the witness precision.

The STOP receipt measured 41.828 m between the MD position sampled immediately
before its zero-velocity action and the result position. The result position
was 0.000603 m from the separately captured Lua anchor. The independent stock
witness measured 4,500 m/s 60.309 ms before the stale event and 0 m/s
42.512 ms after it. At 4,500 m/s, 41.828 m represents about 9.30 ms of
travel. That is compatible with a frame-scale difference between the native
position observations. The stale event is emitted after the Lua close path
has queued STOP, so its 5.754 ms lead over the receipt does not measure
the full anchoring-to-STOP interval. The available logs leave the exact
cause of the displacement unresolved.

Both runners reported successful cleanup with no owned processes remaining.
The sealed asset maps matched across runs. Rechecks covered the staged Lua
payloads, the loader-transformed motion buffer, the velocity MD, the runner
scripts, and the staged save. The common source-save SHA-256 was
`5a8f6b2a121236e1b3a800d3078d43dcaaef9d883096a9887a39c6bd1bb8de5b`.

| Case | Preflight manifest SHA-256 | Native evidence SHA-256 |
|---|---|---|
| Brake | `7c25bb677cb1563f58294f069520827d73fe0bc5d96494a1194cfd3d3b909a2a` | `27cf64c005026b3f9ca1d3af352b6c3377af716831a2cd3c917f998dc5bbcd67` |
| Loss | `7aaf49dee9f580f986e95de9335ac390709538efaa7a0d250e47960af215eefd` | `9d5008eb8ce6334f586dffe067453c746a91e72163bc761b92a1d2cd6ac19d32` |

## Offline comparison of the two rate policies

The 4,950 m/s SET came from the capture-clock slew. As estimated lag falls,
the buffer advances selected capture time at 1.1 source seconds per receiver
second and multiplies the interpolated chord or extrapolation rate by 1.1.
The cockpit forwards that derivative to native velocity. The separate
position correction changes the position target and leaves this rate intact.
Both triggering brackets contained 450 m per 100 ms of source capture time
with a reported rate of 4,500 m/s.

In the brake run, sequence 1094 had capture offset 9.400 s, was emitted at
local offset 9.401560 s, and arrived at 9.424920 s. In the loss run, the
corresponding offsets for 1079 were 7.900, 7.901133, and 7.923983 s. A 1 ms
replay of the archived admissions reproduced 4,950 m/s in interpolation at
9.425–9.448 and 7.924–7.939 s on the receiver timeline. The native high SET
receipts preceded their next SET receipts by 57.110 and 52.689 ms. The SET
dispatcher enforces a 50 ms minimum interval. The receipt spacings do not
establish the exact physical duration of either pulse.

A second replay used a common 100 Hz receiver clock and the same archived
admissions and generated poses for both rate policies. It started at the
first retained arrival and kept the selected positions unchanged. The
curved case used native arrivals for 333 and 337 plus recorded history rows
334–336. The trace fields were added only in memory. The table counts ticks
where rates differed. The following-error proxy projects each rate 10 ms
ahead against the next selected buffer position, with both ticks in the
same segment or extrapolation interval. It excludes native dispatch, pose
correction, and game physics.

| Archived input | Phase | Changed / observed ticks | Largest rate difference | Mean 10 ms following error, slewed / source rate |
|---|---|---:|---:|---:|
| 650 m/s short-gap brake | Interpolation | 20 / 1,884 | 65.0 m/s | 0.08 / 0.20 m |
| 4,500 m/s brake | Interpolation | 14 / 1,940 | 450.0 m/s | 0.77 / 1.69 m |
| 4,500 m/s loss | Interpolation | 9 / 850 | 450.0 m/s | 0.73 / 1.96 m |
| Recorded turn with history | Interpolation | 29 / 29 | 448.4 m/s | <0.001 / 4.27 m |
| Recorded turn with history | Extrapolation | 136 / 487 | 418.9 m/s | 0.008 / 4.18 m |

No differences appeared in extrapolation for the 650 or 4,500 m/s profiles.
Both rate policies reached zero during braking. At a loss cutoff the
4,500 m/s case still had a nonzero usable rate. The same five-second
receiver-arrival guard ends rendering under either policy and leaves the
existing anchored STOP path responsible for setting zero. The turn replay
compares buffer vectors before applying the native speed cap. The earlier
native turn run confirmed position playback.

The source-clock rate is derivable without losing direction. During
interpolation, divide the selected chord's XYZ displacement by its source
capture interval, including the selected history subsegment. During
extrapolation, use the last valid source XYZ rate. No measured direction
changed between policies, including across turn segments whose directions
differed by up to 6.52 degrees. Using the newest endpoint's rate throughout
interpolation would discard those segment directions.

If native SET should follow source-clock speed, carry the chord or
extrapolation vector separately from the receiver-clock derivative and
use it only for native velocity. Preserve the current knot, hold, freeze,
cutoff, and anchored STOP behavior. A 450 m/s difference sustained across
50 ms can produce 22.5 m of open-loop displacement difference. The
10 ms proxy also shows that source-clock velocity can follow the existing
slewed position less closely during catch-up. Compare actual write-target
and readback errors before adopting this policy. No runtime change or
additional native run was made for this comparison.

## Native verification of the private slew cap

One Bazzite run on receiver `ffab624e` enabled
`trial_cockpit_cap_positive_slew` at the ordinary 2,500 m/s native cap.
The native KHI-630 cockpit observed the existing HVC-420 in an isolated
copy of the marked vanilla save. The synthetic publisher sent all 86
scheduled samples through the authenticated loopback motion route.
The receiver admitted all 86. It verified 40 km radar, and the closest
independently measured separation was 1,242.072 m.

Source sequence 1080 retained its 2,400 m/s rate and original chord
at capture offset 8.000 s. Its actual host emission and receipt offsets
were 8.033476 and 8.055871 s. The previous arrival occurred at 7.989276 s,
giving a 66.595 ms receiver interval across 100 ms of source capture time.
The receiver logged 16 clamped renders near this arrival, with a source
rate of 2,400 m/s and a receiver-clock demand of 2,640 m/s. Lease 1 sent
a native SET of 2,500 m/s. X4 reported 2,494.254 m/s 19.704 ms after
arrival. The same lease returned to a 2,400 m/s SET with a 2,394.815 m/s
readback. The independent stock witness measured 2,400, 2,500, 2,400,
and 2,400 m/s and 793.563 m of position progress through the window.

The publisher stopped supplying samples at cruise while its TCP link
remained open. The only STOP followed local retirement at 5.000567 s
after the last accepted arrival. The matching lease acknowledged 0 m/s
at 5.006320 s. The native position immediately before zeroing and the
result differed by 20.719 m. The settled position was 0.000665 m from
the captured anchor. All 16 later stock reads measured zero speed and
no further drift. Genuinely over-cap source motion was covered offline
and was outside this native run. The ordinary launcher settings and
operator package were unchanged.

The staged Lua and MD payloads, loader-transformed motion buffer,
harness and copied save matched the sealed preflight. The recovery
runner exited with no owned processes remaining.

| File | SHA-256 |
|---|---|
| Preflight manifest | `d24589e80ed9a7558363577bbe8c282ed885af759fc14c5cbfd17e5f29951bb7` |
| Native evidence | `1a4dd6c3d0d3601cf0dfa0fc6752738e2ab190a42b5072b8bd2781569c0ff680` |
| Recovery result | `9acedc932372785fb5b4dbfff6051344261d938c4c4a310ac38aed7c9494f066` |

A subsequent offline check showed that binary32 conversion of a clamped
three-axis SET can round its norm above the limit. The private clamp now
reserves 0.0004 m/s at 2,500 m/s and 0.0008 m/s at 5,000 m/s. Emitted
diagonal vectors stayed within both limits in simulated binary32
component conversion and squared-norm arithmetic. The native Lua-to-MD
bridge width remains unverified. The native measurements above used
`ffab624e`.

## Stock travel with the private receiver cap

One repeat of the surveyed route used two ordinary Linux pilots and the
same verified `7fbc31ba` runtime and sealed `checkpoint-26136d25a3b14ea9a0d05642191d0634`
donor as the 2,500 m/s run. BBS-493 (1077) used the same stock steering,
travel and braking driver. XNA-002 (1080) observed passively. The private
wrapper appended only `trial_cockpit_native_velocity_5000=true` to the
receiver's generated Company motion configuration. Removing that field
restored the exact ordinary configuration bytes. Neither pilot's
protected Lua and MD payloads changed. The positive-slew option was absent
from both generated configurations.

The source crossed at 2,564.936 m/s after 30.339 km, with the observer
22.362 km away. It requested ordinary braking at 32.276 km and stopped
at 38.438 km. Source capture and native receiver read times used the
same host's monotonic clock. Native velocity here is the prior MD
acknowledgement credited by a successful pose readback.

| Exact source sequence | Source rate | Credited native receiver rate | Capture to native pose read |
| --- | ---: | ---: | ---: |
| 485 | 2,485.071 m/s | 2,470.402 m/s | 240.829 ms |
| 489 | 2,564.936 m/s | 2,553.183 m/s | 262.653 ms |
| 493 | 2,521.807 m/s | 2,508.391 m/s | 276.787 ms |
| 560 | 0 m/s | 0 m/s | 296.579 ms |

The receiver credited a peak 2,613.790 m/s at sequence 496. Its
transported source sample reported 2,635.058 m/s. The separate sender
witness omitted this sample during input, so it is a receiver-only
observation. Lease 1 remained in use through braking. The engine log
contained no native velocity STOP, compared with four around the limit
in the earlier 2,500 m/s run. The two stock runs had naturally different
sample times and headings. This comparison shows native velocity above
2,500 m/s and a normal brake to zero in the private-cap run. It does not
establish rendered smoothness or behavior near 5,000 m/s.

The source witness retained 198 samples between travel key release and
settlement. Its 141 adjacent-sequence pairs had a median capture interval
of 126.933 ms (p95 151.553 ms, max 166.981 ms). Missing sequences are
outside those interval statistics. The receiver logged 104 sampled
pose reads, 79 exactly joined by identity, sequence and capture time.
The final receiver cadence summary had 274 distinct applies, a 200 ms
median bucket and a 500 ms p95 bucket. The final receiver pose matched
the settled source at `[43977.4453125, 100000, 23213.376953125]` m.
An independent XML read found the same position in the confirmed save
within 0.316 mm, in `cluster_06_sector002_macro`.

The provider admitted both pilots and paused at
`checkpoint-5309075237c1402688d98bb32ab01425`. The two pointers matched,
the exact owned processes exited, the X4 lock cleared and the source
seal matched. The provider and source pilot reported success. The
receiver's ordinary departure retained valid final native evidence and
confirmed cleanup of its owned processes, with a launcher diagnostic
of `participant_cleanup_failed`. The configuration redactor rejected the
private speed option before it could remove the local lease fields. The
development fix at `987a0b89` recognized that exact option in its expected
position and removed the fields from an isolated copy of the real
configuration. The original, access-restricted run still records the failure.
An ordinary pilot exit with the updated redactor running live remains untested.

| Private evidence | SHA-256 |
| --- | --- |
| Exact runtime source archive | `abc5c87c8b67da0731f13ccc679f897ec3af2adf3ac7a459db436498f102b6b9` |
| Receiver option audit | `b364cadffa2d5bb85f30dae0bb1a29e5032717067d0a2efb1e1da789f2cb1fad` |
| Source receipts | `9c316efe776c6609d0ab726e7af1754551c158ea93b3cd3e83a0dfc6f21132ea` |
| Receiver receipt joins | `dd0d8d0607a235445dd08e92aa9477bbd0fb8bf28727f3382e9d8ba77e380345` |
| Receiver launcher result | `01910010d14bc01c01002f22048be40f7402818d71e14c061a961a7ea3b39369` |
| Confirmed save | `143e2ca5d81503d33810b7d911ec47db3f1e4c0b3de8c12efebf03b1df8dc002` |

## Following a buffered turn in the cockpit

The continuous cockpit renderer was combining a buffered position with
the newest sample's velocity to predict the next position. A later turn
could therefore pull the displayed ship sideways while playback was still
on the preceding straight leg. The correction uses the selected segment's
velocity during interpolation. At the time of this comparison, an older knot without a derivative
kept the previous prediction rate. An out-of-range correction slope falls
back to the reported flight velocity. Extrapolation after the last sample
continues to use that sample's velocity until the existing loss cutoff.

The comparison ran the production Lua renderer against its parent with
the same input and receiver ticks. The reference was the buffer position
at that tick before smoothing. The mock game applied each write exactly.
The turn used recorded flight geometry from sequences 333–337 and two
archived receiver arrival times. The 4,500 m/s braking profile used a
modeled source trajectory and archived receiver arrival times.

| Interpolated frames | Frames | Mean 3D error, previous → corrected | Mean horizontal cross-track error, previous → corrected |
| --- | ---: | ---: | ---: |
| Turn, 30 Hz | 9 | 86.34 → 74.08 m | 54.11 → 27.21 m |
| Turn, 60 Hz | 17 | 93.04 → 81.31 m | 59.31 → 31.28 m |
| Brake, 30 Hz | 582 | 4.74 → 1.67 m | — |
| Brake, 60 Hz | 1,164 | 5.62 → 0.65 m | — |

The mean 3D error in the first four interpolated frames of the 60 Hz
turn rose from 144.04 to 147.02 m. Its peak over all 17 frames was
172.35 m in both versions. The Lua regressions cover motion before the
corner and a large position correction followed by a long frame.
Visible cockpit motion still needs a new in-game recording.

## Velocity during packet loss and at a turn

A receiver-side regression delayed the final packet by 450 ms and then
stopped delivery. At 4.71 s since receipt, the previous renderer requested
a new position on the predicted path and a native velocity of zero. The
capture clock had reached its prediction horizon while the receiver still
had 290 ms before expiry. The corrected renderer uses the last measured
velocity while receipt time limits the predicted position. For a test
velocity of (100, 0, −30) m/s it requested that vector through 4.99 s.
At 5.00 s the track expired before another write.

A second regression placed a receiver frame exactly at a sample where a
ship was moving along X at 100 m/s. A subsequent sample already in the
buffer moved along Y at 100 m/s. The renderer previously requested the
Y velocity early. It now uses the velocity measured at the displayed
sample, whether that sample arrived directly or in the next packet's
flight trail. On the following frame it uses the next segment's velocity.

Both regressions exercise the production Lua modules with a simulated
game adapter. Replaying the archived 333–337 turn at 30 and 60 Hz
produced identical position traces before and after these two corrections.
The replay supplies no estimate of how often the defects affect live
pilots. The trail contains no intermediate ship attitude. Two received
orientations can describe a continuous rotation between them, but cannot
recover a turn and return that occurred entirely between those samples.

### Braking at the displayed position

A separate v4 regression let the observing ship coast at 128 m/s until
its measured pose exactly matched a fresh stationary sample. Previously,
matching position and orientation suppressed the write containing zero
velocity. At a modeled 250 ms frame interval the ship then coasted 32 m
past the endpoint. The receiver now sends one ordinary guarded write at
the matching pose when its preceding request specified motion and playback
requires zero velocity. A further stationary sample produces no repeat
write. This regression uses modeled physics and the production Lua
playback modules.
