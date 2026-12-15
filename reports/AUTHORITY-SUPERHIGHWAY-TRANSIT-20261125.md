# Company superhighway passage and authoritative sector transfer

## Two pilots, verified transfer and final save

At `1d0c4e4b`, HVC-420 flew the stock superhighway from Black Hole Sun V
to Black Hole Sun IV while KHI-630 remained connected in IV. Both
ordinary Linux cockpits and the GPU-free provider ran on Bazzite over
loopback TLS. The test observed the ordinary flight without delaying any
reply. The provider's read-only verification requests shared one four-second
budget after each position write.

| Observed in the session | Result |
| --- | --- |
| HVC sender at the sector boundary | Origin sample 261, destination position 262, destination velocity by sample 266 |
| KHI after HVC's exit | Stationary destination sample 176 acknowledged under KHI's existing grant |
| Provider | 1,167 accepted motion samples, 15 verified writes, one verified sector transfer for HVC at sequence 275 |
| Independent inspection of the final save | HVC and KHI both in Black Hole Sun IV, respectively 0.580 mm and 0.391 mm from their paused readbacks |

The longest interval measured between a verification request and its accepted
readback was 1.599 s. The 2.01597 s case from the earlier run was covered in
the bridge regression tests. The passive flight did not need the extra time.
The provider saved on last departure and all three processes exited normally.
The verified checkpoint was `checkpoint-04007b4314214624a09ce825893fc160`,
save SHA-256 `82fcded5ce876e812a2700ebf0c7dc322af60a77bcbf02e34e9f14205412df90`.
The private evidence `.local/native-authority-transit-pair-md-readback/native-01/verified.json`
has SHA-256 `2ad59ab75bb0b2f5ce4c91437dfab25df1c73f407d625045d92739a8d588d137`.

## Native HVC-420 rejoin after the two-pilot departure

At `b418a409`, a fresh GPU-free provider restored a verified copy of the
two-pilot departure checkpoint. One regular Linux pilot joined through pinned
loopback TLS on Bazzite and took the helm of HVC-420 (registry index 1073)
in a fresh base-game profile. The provider ran the Company motion relay with
position writing disabled. Provider X4 reported the restored marker
`79da2ab15eea6e3aeb46221bc17a94f1`. Client X4 reported the new offer's marker
`2a877d6c04b546b0b7b758708197979c` and confirmed actual control of ship 1073.

The first native HVC sample arrived at game age 562.981 s in Black Hole
Sun IV (`cluster_06_sector001_macro`) at (168051.171875, 1049.878052,
−5185.678711) m, 0.384 mm from the offered save position. Its first returned
acknowledgement was sequence 2. All nine acknowledgements received by the
pilot had the same position, and the eight samples carrying velocity
reported zero. The provider accepted ten samples through sequence 11 and
recorded zero position change. The pilot left cooperatively without flight
input. The provider paused and confirmed the new departure save. Both
processes exited with no owned processes remaining.

| Verified save | Checkpoint | Game age, s | Save SHA-256 |
| --- | --- | ---: | --- |
| Two-pilot departure restored by the provider | `checkpoint-04007b4314214624a09ce825893fc160` | 562.952 | `82fcded5ce876e812a2700ebf0c7dc322af60a77bcbf02e34e9f14205412df90` |
| Fresh offer loaded by the returning pilot | `checkpoint-caf20d2b5fd645968e97a2d80018900b` | 562.952 | `bb541ebb85d811d7bc83bb68adc3e9f47e817ccd9198e89788881a45ba3ca863` |
| Confirmed after the rejoin pilot left | `checkpoint-39a02fb17cc24fad896b3b578f9fdd08` | 568.114 | `972b596cebcac38396321477287b84e5bf8da0a4b60ec705717be061257f6c01` |

Independent save parsing found the same indices, ship codes, sectors and
positions for HVC-420 and KHI-630 across all three saves, with 0 m change in
either saved position. The registry epoch and issued count of 5,048 were
unchanged. Between the source and fresh offer, the saved component ID
changed at all 5,046 available indices. The code, class, macro and owner
were identical at every index. The two unavailable indices (49 and
2430) stayed unbound. The mapping digest hashes each index and its saved
component ID, which accounts for the digest change. All 5,046 component
IDs stayed the same from the offer to the final save. The offer
preserved the source game age. The next departure save advanced game
time by 5.162 s.

The rejoin covered one cockpit. KHI-630's persistence was checked in the
saved bytes. Simultaneous cold rejoin, further flight, Windows and Internet
connectivity were outside this test. The private verification result
`.local/two-pilot-cold-rejoin/run-02/verification.json` has SHA-256
`922aa2a27cd738a60b1f9e96211c3a7f61889ade7be61bd712599c9aedb65e51`.

## Confirmed control loss during native resume

The original rejoin diagnostic stopped its control connection when its private
recorder requested a motion acknowledgement before any had arrived. At
`b418a409` that exposed a provider fault after the engine had resumed. The
provider made a compensating pause but did not publish a departure save.

A deliberate reproduction on the Company provider at `96bb4851` closed
the admitted Linux pilot's control socket just after it received resume
request 1 and before native dispatch or any receipt. It used the same
two-pilot departure source and a separate private profile on Bazzite.
The same CPU Vulkan X4 process paused, saved, and remained available.
The fresh confirmed save had game age 563.894 s, up from 562.952 s.
Confirmation was observed 94.124 wall seconds after the socket closed,
including the full save and registry checks on this host.

The next authenticated connection received that exact checkpoint and could
reserve HVC-420 again under a fresh handle. It stopped at ship selection.
The independently parsed save retained both registered ships and 5,048
issued identities. The pilot and provider shut down with no owned processes
remaining. This used one native cockpit and pinned loopback TLS.

| Evidence | Value |
| --- | --- |
| Confirmed checkpoint | `checkpoint-5c24bcfedb94445f9168121f5c791b76` |
| Save SHA-256 | `d751935442376566ab97ac8e40acf4a86f6ac7ab312c5b1e3b96ba01347a9fb1` |
| Marker read from the saved XML | `b9fc128a7ae5b6835ce0baf6d8788c1c` |
| Private `.local/two-pilot-cold-rejoin/run-03/verified.json` SHA-256 | `333536db97f5651b386abd654194ad92cf57765f4391349ff5d420cf218c27d0` |

At `11f10348` the same policy also covers loss during a partial resume
request or receipt. A four-connection TCP regression closed two pilots'
connections during one resume. The other two continued, received one
resume each, and their subsequent departures produced one new save.
These tests used local TCP peers and a test engine.

## Interrupted sender with two admitted pilots

At `7ae7a5a0` two ordinary Linux cockpits joined the GPU-free Bazzite
provider. HVC-420 entered SuperHighway002 at game age 497.627 s and
exited in Black Hole Sun IV at 500.769 s. The stock game kept the pilot
at the helm. Its motion sampler failed at entry with the generic reason
`sample`. HVC's last acknowledged position was origin-sector sample 267.
KHI-630 stayed admitted in Black Hole Sun IV and the provider kept
acknowledging its stationary samples after HVC's exit.

The provider received no destination sample from HVC. Its marked departure
save kept HVC in Black Hole Sun V within 0.29 mm of its last verified
origin write, and KHI in Black Hole Sun IV within 0.40 mm of the paused
target. The save SHA-256 was
`8351bf9934b4d2f161aa706ab249b2bc5337ad47c0b4247ce5caef5ea123260e`.
The sampler log does not identify which validation failed in this run.

## Native recovery of a delayed sector reply

At `68fd061f` one regular Linux pilot flew the same stock route. A private
fixture held one genuine origin-sector Mission Director reply and delivered
it unchanged when X4 reported that the controlled ship had entered the
highway and had no sector. The reply reached the ordinary reader 91.5 ms
after the original request, inside its existing timeout.

The reader discarded the stale coordinates and requested a fresh sample.
The provider acknowledged the first destination position at sequence 143,
with velocity absent, and velocity at 145. It transferred HVC-420 once,
at sequence 143. On final departure it saved HVC in Black Hole Sun IV
within 0.61 mm of the paused readback. Both processes exited cleanly.
This run reproduced the timing condition deliberately with a single pilot.

| Private evidence | SHA-256 |
| --- | --- |
| Two-pilot save inspection, `.local/native-authority-transit-pair-calibrated/native-01/saved-position-verification.json` | `1fc8cc6fa6c8bc7ff7aa3b1f4539763f8730b28cd4a9b61b6b44710cf011071e` |
| Delayed reply and flight samples, `.local/native-authority-transit-sender-race/native-01/transition-source.json` | `08d507bbc7cf0c5da9556bf0b72e3281c19c2d9af6a85f618fffbd177d3f5bff` |
| Independently verified destination save in the same directory, `verified.json` | `2a472707db001eb7893202633ad49a4556ee66e336a8da0d454ce7a97edbb36f` |

## Two pilots through a natural crossing on the repaired sender

Both regular players joined the same private Bazzite provider on
`68fd061f`. HVC took stock autopilot and crossed naturally. KHI
remained stationary and connected in Black Hole Sun IV. The passive
observer added no delay. HVC's last acknowledged origin sample was
331. The first destination sample was 332 with a fresh position, and
334 included velocity. KHI's sequence 243 was captured after HVC's
first destination sample and acknowledged under KHI's existing grant.

The provider received HVC's motion in the destination sector. Its
position writer was still verifying an earlier write for origin sample
328. A reply carrying the matching request prefix reached the game
bridge after 2.01597 s and crossed its 2 s deadline. The bridge rejected
it before validating the payload. The last independently verified HVC
write was origin sample 287. The provider stopped with zero verified
sector transfers and no new departure checkpoint. Both store pointers
retained the second join offer. The authority's final ship position
after the unverified write remains unknown.
During this run sampled available memory stayed above 9 GiB and sampled
full memory pressure remained zero.

Private evidence is in `.local/native-authority-transit-pair-sender-repair/native-01`.
The SHA-256 of `transition-source.json` is
`1d84e452a95441a3818394e5b47f13a9474a35d522cd0d9287dc6084dd2503cc`.
The provider's `server/result.json` has SHA-256
`3d7f8445c5698810393e6ca944f2efd65dcaa59f82d1ff61c202643192ddadc1`.
The timeout diagnostic is in its private `engine-output.log` at line 769.

## Pilot flight with a native provider position writer

At `f20dc23a`, one Linux pilot flew HVC-420 (registry index 1073) from
Black Hole Sun V to Black Hole Sun IV using stock autopilot. The player
and a GPU-free Linux provider ran on Bazzite over pinned loopback TLS.
The provider started from a copy of the near-entrance checkpoint identified
below and enabled `--company-ship-positions`.

The pilot's last accepted origin sample was 142. Sample 143 opened the
destination stream with a fresh position, and sample 145 carried velocity.
The provider moved the same HVC-420 into the destination sector once, at
sample 161, and read its position back from X4. Across the flight the
provider accepted 558 samples and verified eight position writes. By the
last accepted sample (671) X4 already held the requested destination
position. When the only pilot left, the provider paused the world and
confirmed `checkpoint-5efd90adfaa04dd49dc37b0b48de99d7` (save SHA-256
`86810d09532cfcad018b1170f265b5f995282cca52d71632a735f4d4919f7d19`).
The remaining difference between the saved position and the paused target
was 0.48 mm. Both processes exited normally. A fresh GPU-free provider
then loaded that checkpoint, confirmed its marker and read HVC-420 back
in Black Hole Sun IV within 0.47 mm of the recorded position. This run
used one pilot.

Private evidence under `.local/native-authority-transit/native-01`
includes `transition-source.json`, `server/result.json`, and `verified.json`
(verification SHA-256 `9feb7c3b7076b1e5e3f6a4ead4993cb4a3a0651f60f15263a68319ef554d351e`).

## Earlier sender-only flight

On 25 November 2026, one regular native Linux player joined a regular
recovered Linux provider on Bazzite at `c8b46a13` through pinned
loopback TLS. The test recovered the private near-entrance Company
checkpoint `checkpoint-c3a43fc74180427bac0ef75df94a3479`, save SHA-256
`ef811ab5d7ee212c0d38230fbc48944261b096be3c2d3d34b9baa24ffb033676`.
HVC-420 used registry index 1073. KHI-630 was the saved Company ship
used as the stock guidance target. This attempt had one admitted player.

The normal provider enabled `--company-motion` and required the saved
format-3 registry. Its optional native position writer stayed disabled.
The launcher rejected every position-writer flag and checked the final
provider report for normal motion counters and absence of a pose
trial. Both private profiles used base-game-only content.

## Native stock passage

The same controlled HVC actor `0x42501` was armed in the passive
Mission Director watcher before input. The live known path contained
the genuine RVA-280–SuperHighway002–GNY-706 path to the saved KHI.
Stock guidance was confirmed, and the player autopilot accepted at
game age 467.342 s. No exploration, client warp, supplied motion
sample or second autopilot start occurred.

| Native witness | Game age, s | Sector and zone |
| --- | ---: | --- |
| Last independent pre-entry cockpit witness | 482.897 | Sector002, SHCon8 |
| Actual entry by the same MD actor | 482.970 | Sector002 → no sector, SHCon8 → SuperHighway002 |
| Ordinary sender reported one pose-free superhighway gap | 483.07 | SuperHighway002 |
| Last independent in-tube cockpit witness | 485.733 | No sector, SuperHighway002 |
| Actual exit by the same MD actor | 486.125 | No sector → Sector001, SuperHighway002 → SHCon12 |
| First independent post-exit cockpit witness | 486.167 | Sector001, SHCon12 |
| Stock autopilot stop | 486.93 | Sector001 |

Native FFI readbacks kept HVC actor `271617` as the controlled ship,
occupied ship and container across all three frames. The player, pilot
and assigned pilot were all `274684` before, in and after the tube.

## Authenticated motion resumed

The normal provider acknowledged the following actual wire samples on
the same registry epoch, index and admitted generation. The first
destination sample carried no velocity and established the new frame.

| Sequence | Game age, s | Sector | Wire velocity, m/s |
| --- | ---: | --- | --- |
| 145 | 482.949 | Sector002 | (−1282.961, −36.622, +634.079) |
| 146 | 486.200 | Sector001 | Absent |
| 150 | 486.671 | Sector001 | (−4134.685, −583.506, +521.181) |

The provider accepted 189 samples, 187 with rates. Its final accepted
sample was HVC sequence 211 in Sector001. The normal last departure
paused and confirmed `checkpoint-770948fd2fa448188709ec3a70bd2466`,
SHA-256
`14abe53a6dd5b4107cf3a366d4690d75b98a74dbf17d2d885791a2edad626b86`.
The client and provider exited successfully with no owned processes or
host lock left. Both source checkpoints and the earlier
writer-enabled failure evidence were preserved.

Independent parsing of the marked departure save confirmed
that HVC remained in the authority's original Sector002 gate zone
CYA-453 at (-191035.312, 2327.111, 99025.171375) m. KHI remained
in Sector001 at (31516.100, 115000, -3960) m. Both positions matched
the recovered source bytes as expected with the writer disabled.

The earlier writer-enabled retest terminated on `BRIDGE_MD_TIMEOUT`
before corridor entry. This native run establishes stock passage and
authenticated sender recovery. Application to the authority world,
map observation and a live second pilot were outside this run's scope.

## Earlier writer-enabled runs

At `3ad06b66` two regular pilots were connected. HVC-420 followed stock
guidance for about 92 game seconds. The last acknowledged sample was
465 m from entrance RVA-280. X4 then returned an unusable sector and
the original sender stopped publishing. The provider confirmed nineteen
position writes in the original sector and saved a checkpoint 10.26 km
from the entrance. That checkpoint supplied the source for the later runs.

A two-pilot retest at `c8b46a13` stopped before HVC entered the corridor.
Its last source acknowledgement placed it 2.01 km from RVA-280. The
provider had issued a position request for sample 330 and received
`BRIDGE_MD_TIMEOUT`. Sample 291 was its last independently verified HVC
position. The existing trace cannot establish whether X4 applied 330;
the provider ended the session and both store pointers still referenced
the second join offer. The stock map received a request to focus KHI.
Neither a map subscription nor a map receipt was verified.

The later diagnostic in `b7ab1d33` records whether a waiting request
expired in the update callback or its request prefix returned past the
deadline. It retains the existing timeout and stops on an uncertain
write. Six focused tests passed. The private approach and timeout reports had SHA-256
`e36494d27a61a7b556cada543b01946ba07284ceb62ff72ab8a7d2c7e4128c4c` and
`f892fb0e4c002eb06c51975986c9f6de3bbc80cc2350b0aa51a8211d44539b95`.

## Evidence digests

| Private artifact | SHA-256 |
| --- | --- |
| Same-grant transition plus native witness | `4cae6f23027fbe7042382ad582d9b911de5933731af0597f50856a787e22514c` |
| HVC native log | `bb8bc6846c140bd4353a8b04d13d8c3d40683d616cde4c44f8da878d83905e65` |
| HVC source and wire acknowledgements | `0f20306177b5d21a4fc0c9a2bcbab2f4f603dc367ba8b73ec4301cdf73619548` |
| Provider result | `23021fc09cc6c832ea00c0c6eed8332bb62d07134b564d845edfc16307b69c7c` |
| Supervisor result | `5cc89a52584169a62da41aed476b7b59ceb688df5c7bc84528516598e2126737` |
| Independent save verification | `0406e84f95aa5cb2e9baa6c8f0786aac09100d695706f60466737aa1622326ce` |

## Ordinary jump gate staging attempt

A separate Bazzite attempt at `f444e5f0ef13d4ef6aa89bf2006d62550cbdbf12`
targeted the reciprocal stock gates ZGH-239 and NEL-546 from
`cluster_06_sector002_macro` to `cluster_01_sector002_macro`. The
private seed was intended to stage HVC-420 near the entrance and the
unoccupied KHI-630 in the far sector before a later stock cockpit flight.

One GPU-free provider reloaded a disposable copy of
`checkpoint-c3a43fc74180427bac0ef75df94a3479`, observed its marker
`0ac65001d40474528e22ade9a383f7d4`, and completed live inspection of
5,048 registry entries. The private seed cue returned neither a ready
receipt nor a refusal during roughly four minutes after inspection.
The harness stopped the provider. The result reports `startup cancelled`,
zero engine operations, and zero remaining owned processes. No staging
checkpoint was published. Whether any private fixture placement occurred
in RAM remains unknown.

The original and copied input hashes remained
`ef811ab5d7ee212c0d38230fbc48944261b096be3c2d3d34b9baa24ffb033676`.
Both locks cleared. The cockpit phase did not run, so this attempt
establishes no ordinary jump-gate passage. Private evidence is under
`.local/ordinary-jump-gate/run-01/`. The `staged/result.json` digest is
`f0469eeea70d243192c97bb7932ee4a20ad3b12af93b61f8857de1e94336d907`.

### Corrected paused jump-gate staging

Run 01's engine log gives the reason the readback could not run. During
load, X4 rejected `prepare_route.xml:67` with
`Found non-event condition 'check_value', event condition required!`.
The child used that condition alone. XML schema validation had accepted
the file. Run 01 did not establish whether its setup event was dispatched.

Run 02 at `d3fc032d54a0e1fa5f90fdcc9ecb0fe16a206b7f` used separate
UI-triggered Prepare and ReadBack cues. In a fresh private copy of the
same source, X4 completed the 5,048-entry registry inspection. The
Lua dispatch, Mission Director cue entry and nonce-matched reply were
recorded for both calls at unchanged game age 465.97 s. Prepare returned
`STAGED`. The read-only ReadBack then returned `REFUSED` with
`saved_actor_range_or_known_path`. This combined check covers both ship
sectors and ranges, discovery flags, and the first gate on the known
path. The log does not identify which clause failed.

The harness stopped the provider at that refusal. No starting checkpoint
was published and no cockpit launched. The original and copied save
retained SHA-256 `ef811ab5d7ee212c0d38230fbc48944261b096be3c2d3d34b9baa24ffb033676`.
The provider recorded zero engine operations and zero remaining owned
processes. Both locks cleared. Private evidence is under
`.local/ordinary-jump-gate/run-02/`. Ordinary gate passage remains unverified.

### Instrumented staging readback

Run 03 at `43939939f314e5568d00780fada5e903c1ce65ff` used the same
source and staging bounds. Prepare returned `STAGED` at paused game age
465.97 s. The separate readback measured HVC-420 in
`cluster_06_sector002_macro`, 273,280 m from ZGH-239 (required 8–16 km).
It measured KHI-630 still in `cluster_06_sector001_macro`, 11,386,880 m
from NEL-546 (required 25–45 km in `cluster_01_sector002_macro`).
All four discovery checks passed. The two-component known path started
at RVA-280, a superhighway entrance, instead of ZGH-239.

The requested HVC point was (92111.055, 0, 100038.875) m and the requested
KHI point was (−147781.594, 0, −98076.977) m. The HVC point was about
3.12 km from the stock save gate origin, also outside the staging envelope.
The paused readback did not show either intended placement. It could not
distinguish a deferred or rejected relocation. No staging checkpoint or
cockpit run followed. The original and copied source hashes matched,
the provider owned no remaining processes, and both locks cleared.
Private evidence is under `.local/ordinary-jump-gate/run-03/`.

### Staging with native gate centers and an ordinary resume window

Run 04 at `720c63bca34abcc555a8a810e158cf82ee83bd3a` used the
same isolated input. Native sector-frame reads put ZGH-239 at
(82218.750, 0, 93172.852) m and NEL-546 at
(−117970.703, 0, −79710.938) m. The planned safe points were 11.850 km
and 35.077 km from those centers. Both fell within the original
staging bounds before placement was requested.

The stock local adapter resumed the isolated provider. X4 executed
the explicit-coordinate placement cue at game age 467.04 s and
returned `STAGED`. The independent running readback at 467.51 s
still found HVC-420 at 273,280 m from ZGH-239 and KHI-630 in its
original `cluster_06_sector001_macro`, at 11,386,880 m from NEL-546.
All four known flags were true. RVA-280 remained the first route
component. The plan passed, but the observed ships did not reach it
within this readback window. The dispatch receipt does not say
whether either warp was deferred or rejected.

The harness stopped on that refusal. There was no paused placement
receipt, staged checkpoint or cockpit launch. The original and copied
source hashes matched. The owned provider exited and both locks cleared.
Private evidence is under `.local/ordinary-jump-gate/run-04/`.
The `staged/result.json` digest is
`d896f569ac878b86217709804ae0b9a581df12d9922e7d10a0afdabf0aaa0b89`.

### Bounded placement verification and candidate save

Run 05 at `28b36a12ede63660b6e6c66a5940cf618a90b875` dispatched
Place once. Its first readback at game age 467.58 s still saw both
original positions and returned `PENDING`. Within the four-second
real-time readback budget, X4 returned `READY_RUNNING` at 469.06 s.
After pause, `READY_PAUSED` at 469.63 s confirmed the same ships,
positions, discovery flags and ZGH-239 as the first known gate.

The resulting marked candidate
`checkpoint-46e883582e6a4d70bb72dd8765a40d11`, marker
`e4f7dab6a19247c58fc0f36a2d1c1d25`, has save SHA-256
`006d6acc6127534d521e33cc0bbfc8a71d757835d865383de41ab99259f40496`.
Independent format-3 parsing placed HVC-420 and KHI-630 in their intended
sectors and within 0.44 mm and 0.60 mm of the paused native positions.
The gate child translations from the installed stock zone catalogue
reproduce the native gate centers. Distances from the saved ship
positions to those centers are 11.958 km and 35.658 km.

The staging verifier rejected the candidate because NEL-546 lacked
object-level `knownto="player"`. Its component carries `known="1"`
and `read="0"`. The destination sector and KHI-630 carry both
`knownto="player"` and `known="1"`. The earlier distance verifier
also used the stock zone origin for gates with default offsets,
omitting their stock child translations. The candidate remains
unconfirmed. Cold runtime discovery and routing remain unverified.

The original and working source hashes matched. The provider ended
with zero owned processes, both locks cleared, and no cockpit launched.
The candidate and logs are retained under
`.local/ordinary-jump-gate/run-05/`. The `staged/result.json` digest is
`cb3e82ea902fb0d5c447e35a8704a6723de3647f97af978eed914c3cb9bec1a3`.

The private parser now reads pinned installed stock zone transforms and
accepts the two observed gate discovery encodings. ZGH-239 carries both
`knownto="player"` and `known="1"`. NEL-546 carries `known="1"` without
`knownto`. The stock child translations are (−7437.5, 0, −4935.546875) m
for ZGH-239 and (−11427.734375, 0, 5250.9765625) m for NEL-546.
These translations reproduce the previously measured native centers
and keep both saved distances inside the original envelopes.

The read-only quarantine loader's initial preflight refused the default
DLC configuration before starting X4, then the private adapter selected
the matching base-game-only content. One network-isolated X4 launch
used the candidate's exact bytes and marker and a read-only private
profile with a writable diagnostic log. The launcher stopped before
any save-load receipt with `multiple X4 processes in owned group`.
The engine log is empty. The marker, positions and first known gate
were therefore not observed in a cold X4 process. The launcher
proved zero remaining owned processes and released both locks.
The candidate and original hashes, manifests and pointers were
unchanged. No confirmation, admission or publication occurred.

Private quarantine evidence is in
`.local/ordinary-jump-gate/run-05-cold-native/`. The diagnostic
`result.json` digest is
`d84396d81987fe21d041f5a22255d5c9e77a974882afda7adc24187d7a371415`.

The final quarantine diagnostic at `d3038126` held a private load
permit until two scans found PID 810559 with the same start identity.
The stock uniqueness check passed and the permit was issued at 0.234 s.
A subsequent strict check found multiple matching X4 processes before
any load request was logged. The engine log is empty. Cleanup found
PID 810618 and stopped it, leaving no owned processes or locks.
The candidate stayed CURRENT-only and unchanged. This diagnostic
loader was retired from the experiment.

### Ordinary cockpit gate crossing from a newly confirmed seed

Run 06 at `d3038126da9dcd86479dc11829d12fe2ebd23e68` staged a fresh
copy of the original source. The four-second readback verified both
placements while running and after pause. The corrected stock child
transforms and saved discovery fields passed the independent check.
The normal controller confirmed
`checkpoint-c29a9eace29a4f1bad82cae606032ccb`, SHA-256
`0d91040cefc4a31ed60f0ddcd9592f7a74600a5d5e3fa7d1fa0ac178f75d0be3`.

The normal GPU-free Bazzite provider cold-loaded that checkpoint.
A separate regular Linux cockpit received and loaded the fresh
`checkpoint-8a71e13bf5d945c787e873548753fcf7` join offer and took
control of HVC-420 (1073). Its read-only stock route check succeeded
at game age 470.03 s. Stock guidance to KHI-630 and autopilot were
confirmed once at 470.334 s. At 490.542 s X4 logged
`event_object_entered_gate` for the same actor, `0x42657`, via
ZGH-239 to NEL-546. Independent cockpit readback at 490.651 s showed
that actor still occupied and controlled in
`cluster_01_sector002_macro`. The pilot fixture supplied no poses
or relocations.

The motion publisher stopped with `motion_local_or_protocol_failure`
around the boundary. The cockpit acknowledged origin sequence 186;
the provider received and verified origin sequence 187. The provider
accepted 156 samples and verified seven position writes, all before
the sector transfer. No destination sample was acknowledged and no
provider sector transfer was verified.

The independent final save check found HVC-420 in the original
`cluster_06_sector002_macro` and KHI-630 in the destination sector.
The provider exited successfully and paused at marked
`checkpoint-d4e158bbc8c043c0873815c1bd31883b`, marker
`d52ef3eb4aa9fbf4051968b584fbce42`, SHA-256
`38492c1d05f0a29008d7a596ad35bc4324d6199e767b8327bef729a47e2e2ca2`.
The pilot exited with failure. Both processes and locks cleared.
The original source and working copy remained unchanged. This
establishes ordinary stock cockpit gate passage. The movement path
across that boundary remains unverified.

Private evidence is under `.local/ordinary-jump-gate/run-06/`.
The cockpit engine log digest is
`31ef6e4d60e411a67b63074e7cada9c25f37de73ba1ad07970beadcb73ed4c51`.
The provider result digest is
`7bedf1deeb9a571b8eb5c21ed5f9208a3ff808c1dc31243f5beabe42e98bd9a3`.

### Verified ordinary gate movement and departure save

The private Run 06 cockpit observer still treated the old superhighway
sector `cluster_06_sector001_macro` as its only permitted destination.
That check rejected the ordinary jump-gate destination before the
observer could log or send the first destination sample. The private
ordinary gate wrapper now pins `cluster_01_sector002_macro` and logs
a bounded reason if a sample uses an unexpected sector or returns to
the origin. No product movement checks changed. An offline replay
used the recorded origin sample and simulated destination samples
to confirm the normal boundary velocity reset and both refusals.

One Run 07 flight at `d3038126da9dcd86479dc11829d12fe2ebd23e68`
used a disposable copy of the confirmed Run 06 starting checkpoint.
There was no additional staging. The real Linux cockpit verified
the stock route after admission, then used stock autopilot once.
X4's gate event recorded the same controlled HVC-420 actor
`0x4266e` crossing ZGH-239 to NEL-546 at game age 491.022 s.
The cockpit acknowledged origin sample 192, first destination sample
193 with velocity absent, and destination sample 195 with velocity.

The provider accepted 206 samples, verified nine position writes,
and independently verified its one sector transfer for index 1073
on sample 195. Both native readback paths and the target agreed within
1 mm at approximately (−116681.414, −359.175, −79029.375) m in
`cluster_01_sector002_macro`. The pilot received 205 acknowledgements
and finished through ordinary user departure.

Independent parsing of the marked save confirmed HVC-420 (1073)
and KHI-630 (1074) in the destination sector. The provider ended
paused at `checkpoint-ab4e77fb08fe477ca55e990817eec479`, SHA-256
`d5b74c0d7d720f5c0ee74bf043399a3173bfe5dfc5879402defa5e57a4acba06`.
Both processes and locks cleared, and the confirmed source and its
copy matched their starting bytes and pointers. The private proof
under `.local/ordinary-jump-gate/run-07-measured/flight/verified.json`
has SHA-256
`bc2db43854be3ff7a9313474fea3c8fe0477ae74c4c48a9edd76d6583f9af0ff`.
The run used private same-host Linux TLS with one cockpit.

### Ordinary cold rejoin after the gate flight

At `f9f5bc369ce80f620b9840458a9ed6678499b353`, the regular GPU-free
Bazzite provider cold-loaded a disposable copy of the Run 07 departure
save, `checkpoint-ab4e77fb08fe477ca55e990817eec479`. Both its load marker
and the ordinary pilot's fresh offer marker were observed independently.
The fresh offer was `checkpoint-624dc3b3abc44d5ca4bd8d656240ee8a`,
marker `31dad283a1fc0bbf19450461d43dc3b1`. The normal Linux cockpit
claimed and took the helm of HVC-420 (1073) in
`cluster_01_sector002_macro`. The provider's position writer was disabled
and the pilot supplied no flight input or autopilot action.

The first normal acknowledgment was sequence 2 at
(−115193.3046875, −360.1820068359375, −78050.046875) m, **0.198 mm**
from the independently parsed final position in the Run 07 save.
The provider received nine samples. The pilot left cooperatively,
and the provider paused and confirmed
`checkpoint-726c6baf1a4844469df8804476c65783`, marker
`2b0f00de770c746b6cf19f0644432625`, SHA-256
`fc3091f770e00186a567fc333fcf65d10d590a744425ffdd4b88520df38f0666`.

HVC-420 and KHI-630 (1074) had identical saved sector coordinates
across the restored, offered and departure saves. KHI-630 remained
at (−147749.01575, −228.114, −98034.0160625) m. Both processes and
locks cleared. The original and disposable source fingerprints were
unchanged. This was a stationary rejoin after the gate crossing.
Private evidence in
`.local/two-pilot-cold-rejoin/run-ordinary-gate/verified.json`
has SHA-256 `a516c7ae0ebfba6df6152a3f4715375c9d1347e203972211e9764072cc453c8b`.

## First contact with a pilot waiting at the exit

Two native Linux cockpits joined one local GPU-free provider at `673db290` on 27 November. KHI-630 waited 8 km above the Superhighway002 exit in Black Hole Sun IV. HVC-420 used stock autopilot to fly there from Black Hole Sun V. The waiting pilot's stock radar had a 40 km range. The test used the regular pilot roster and cockpit movement subscription.

- The provider acknowledged 216 destination positions from HVC during 28.96 seconds. Both pilots reported Black Hole Sun IV. Their separation was 6.41–8.18 km. The longest gap between those acknowledgements was 0.259 seconds.
- KHI knew HVC's registered ship identity throughout this interval. On all 186 cockpit radar checks KHI's own X4 still placed that ship in Black Hole Sun V, outside the local physics simulation. The radar returned no contact. KHI therefore opened no movement subscription for HVC and received no cockpit positions for the arriving ship.
- A comparison after the session paired each HVC acknowledgement with the latest accepted KHI position. Both poses were at most 0.545 seconds old for all 216 comparisons. These positions and KHI's measured radar range would have identified a nearby pilot throughout the interval. The server did not send an arrival notification during the test.

A pilot can cross this superhighway while another remains in the destination sector. On this run the waiting pilot could not acquire the arrival on radar. The observing client needs a way to recognize this first contact when its local X4 still places the other ship in the previous sector. The November 26 human travel-drive freeze happened within a single sector.

This test enabled the movement service and cockpit observer. It left the optional server position writer disabled. The saved provider copy therefore retained HVC in its starting sector. In a separate writer-enabled test the provider transferred and saved the ship. The current writer reads back the change inside the provider process. The movement service sends new positions to clients with an existing subscription for that ship in the destination sector. [Provider position writer](../tools/dev/authority_company_pose_trial.py) · [Movement subscriptions](../src/authority/company_motion_service.py) · [Cockpit radar lookup](../src/authority/md/company_cockpit_observer.xml)

The provider paused and saved `checkpoint-2f95822aab8140c0b8179a8bb451b4ec`, independently verified at SHA-256 `5a8f6b2a121236e1b3a800d3078d43dcaaef9d883096a9887a39c6bd1bb8de5b`. Both pilot processes and the provider exited normally. The first offline save verifier lacked its Python import path. It completed on the same save after the path was corrected. The private paired observations are archived with SHA-256 `cc41a6faae4fc6e1f81bdd3b48962348e0f994fc5749e186e0da745d3df2fea1`.

### Starting cockpit playback at travel speed

The first accepted position in Black Hole Sun IV had no velocity. The next arrived 112.5 ms later, 531.7 m away, with a speed of 4,727 m/s. The source supplied a further 214 positions from that sector. In an offline replay on `3fd731ff`, the observer started exactly at the first position and already had the correct ship on radar. Playback still rejected all 215 subsequent samples at its initial distance check. The final discrepancy was 9.96 km. This isolates a playback problem from the missing radar contact in the live transit.

A private Linux receiver experiment used the same 216 samples, translated by a fixed offset into a known 40 km radar scene. The observer independently read the correct ship at the initial position. It used the next sample's velocity to check the travelled distance, then interpolated along that segment. Direct realignment was disabled. The first implementation stopped after a 92.7 ms render gap called for a 376.1 m initial step. A revised implementation carries unfinished distance into later frames under the existing 250 m startup limit. Replaying the first run's actual frame times offline exercised this limit at 249.99 m.

The revised path ran in a single native Linux X4 receiver. It recorded 4,641 setter/readback pairs, a maximum applied step of 63.25 m and a maximum readback error of 3.94 mm. The end position was 1.68 mm from the destination. The ship stopped 5.004 s after the final sample and stayed still through 5.75 s. At startup it lagged more than 250 m behind the time-matched source for approximately 2.48 s, reaching 725.4 m of lag. The frames in this second native run were shorter, so the 250 m cap was exercised only in the recorded-cadence replay. Both native runs released all owned processes. The private results have SHA-256 `0a0241778422b18f7e85f8465e7802cb7c7d8959f8b2ed1b685e726d0eb9549b` and `fba049d506f0f91ff533f6fbe26c6c350a2f1583f21029178ce78811a48f45a6`.

The source trajectory came from two live pilots. The receiver experiment used one local X4 instance and a pre-identified target. Live arrival discovery and Windows/Linux internet flight still need separate verification.

## Automatic cockpit contact in the same sector

At `bd1ec401`, KHI-630's native Linux cockpit initially placed HVC-420
177,842.51 m away. KHI's radar range was 40,000 m. The regular observer
queried the movement service for the missing pilot. The service returned a
stationary test position 999.90 m from KHI. The cockpit resolved its existing
HVC-420, registered one X4 warp, and independently read the same actor back at
the requested position 0.716 game seconds after the initial read. The ordinary
cockpit radar acquired HVC and confirmed 21 subsequent position reports. A
second copy of the offer produced zero additional warps.

The test used one X4 process on an isolated Linux save. The observing cockpit,
its socket and the movement-service exchange were real. The second pilot's
position and provider-side confirmations were simulated. A local recovery
loader stood in for server admission. The run measured stationary acquisition
in one sector. Travel-drive tracking after an arrival and a Windows observer
require separate measurements. The private `integration-evidence.json` has
SHA-256 `65d5e5a4cd7cb98a650d18cd000ec3d11ac864a911937466e29907ae4fce2102`.

### Replaying the recorded travel-drive arrival

KHI waited in Black Hole Sun IV with its local copy of HVC still in Black
Hole Sun V. A simulated remote pilot supplied the 216 original acknowledged
samples over 28.965 seconds. Their positions, velocities and orientation
were preserved in the original sector frame. The whole recording passed
within 6.4–8.2 km of KHI, inside its 40 km radar range.

The regular contact request placed HVC at sample 232. X4 independently read
the same actor back in IV and the ordinary cockpit radar acquired it. The
first ordinary playback correction arrived 2,984.57 m from the placed ship.
The 50 m startup check rejected it. Across the run, playback recorded 208
distance refusals and zero native position writes. All 322 independent
position readings kept HVC at the placement point. The endpoint error was
9,579.04 m and persisted through the final reading 5.97 seconds after the
last capture. No second warp occurred.

This isolates a reproducible failure between successful radar acquisition
and the first travel-drive playback update. The observing X4 and its
radar were native. The source replay and provider position confirmations ran
in the test harness. The private `transit-evidence.json` has SHA-256
`53ac3db7853cab38e0721957c6d7ade13f5ddf7ea3a8f8c02fcf4d8aef52e09c`.

### Repeat offers after expiry

Both runs at `bd1ec401` logged an X4 Mission Director error while saving a
visit under a computed table key. The same-sector run observed zero repeat
warps, but the ordinary client could already see the ship when the repeat
arrived. That result could not verify the game's independent visit record.

At `64d286a6` the action appends each visit to a bounded list and reads the
entry back before returning a candidate. A separate native Linux cockpit
issued four read requests with increasing request IDs while HVC stayed out
of radar range. The visit numbers were 0, 0, 1 and 0. X4 returned
`CANDIDATE`, `DUPLICATE`, `CANDIDATE` and `DUPLICATE`. The retries followed
offer expiry by waiting at least 1.35 game seconds after each candidate.
Both native log streams were free of errors from this scene. The test
issued no movement commands. The private `native-ledger-01/result.json`
has SHA-256 `102dabc7db5e96dc1558d55b418dee66d001c1f45a5a9004d3829c46473c012a`.

### Rechecking the gap before playback on 4 December

The original sender trace identifies the measured 2,984.57 m gap exactly.
HVC's position offered for placement was sample 232. At sample 239 it had
flown 2,984.573 m in 0.884 s of capture time. The interval includes the
wait for the placement to settle and for the normal cockpit subscription.
These are source timestamps, without separate receiver timestamps for the
two events.

An offline replay at `fed2ccce` initialized the receiving actor at sample
232 and started its normal radar movement input at sample 239. The current
receiver rejected all 208 remaining source positions at its initial distance
check, including when the first sample carried its measured velocity. It made
zero position writes and ended 9,579.04 m from the source. When the same
receiver started at sample 239's coordinates, it accepted the whole stream
and reached the recorded endpoint. The control used an idealized local
position setter and 60 updates per second. It measures the receiver's
startup rule, not movement quality in the game. The sender log has SHA-256
`892af39a549fd281d301bfb1aa23b1de7c2c7ac85acde53815ca47951f7d5316`.

The revised receiver used the same archived flight. The replay exercised
the production placement controller with modeled native Read, Dispatch
and Verify replies. Sample 239 aligned HVC once. The receiver accepted
the other 207 samples and reached the recorded endpoint. When sample 239
was supplied without velocity, the receiver waited for sample 240, then
aligned once across 3,344.59 m and accepted the remaining 206 samples.
Both tracks stopped at the five-second loss deadline after the final input.

A separate regression supplied a single 2,000 m/s report across an
internal zone boundary. The receiver requested that velocity immediately
after reading the aligned ship back on the next update. It continued to
advance without another packet and stopped on expiry. This test captured
the request to a simulated velocity adapter. It did not measure X4's
physics velocity or the appearance of the maneuver on a player's monitor.

### Native radar arrival with a recorded remote pilot

At `65ca3057` one stock Linux Steam cockpit replayed the same HVC-420
arrival. It used the original save on a disposable recovery profile, the
development radar placement and the private 5,000 m/s velocity trial.
The test supplied the remote pilot's archived trajectory and modeled
the provider confirmations. X4 itself resolved the radar contact, moved
the existing ship and measured its position and physics velocity.

X4 confirmed the sector placement at sample 232. It then read the same
ship (registry entry 1073) at sample 239's exact coordinates, 13.54 ms
after local receipt of that sample. The alignment covered 2,984.57 m.
The first native velocity request was 3,475.28 m per game second. An
independent Mission Director read measured 3,468.21 m per game second,
with sector components (−2,683.14, 2,184.31, 240.96). Nearby clock
samples gave 0.992 game seconds per wall second.

All 216 archived inputs were delivered. The receiver logged 67 ordinary
position readbacks through sequence 473 without an initial distance
refusal. X4 stopped within 0.4 mm of the endpoint, 9.579 km in a straight
line from the sample-232 placement. Independent reads 0.101 game seconds
apart reported zero velocity and identical coordinates. The test did not
produce a separate STOP receipt. The ordinary main-menu join and a
Windows pilot over the internet were outside this test. The evidence
JSON has SHA-256 `113839ddd5732e773ec2077633cfc9d764fe6c8010f598f3df1881ba68e21e84`.

### Ordinary Linux cockpit and Fedora GOG server after a sector crossing

The stock Bazzite Multiplayer menu admitted KHI-630 to a separate Fedora
GOG server at `298f675c`. A private preparation placed KHI near the exit
before admission. The second pilot joined on the normal network channels
using a scripted load and helm acknowledgement, then replayed 219 archived
HVC-420 samples. An earlier admission sent no movement. The server
acknowledged all 219 inputs in the one flight. KHI's stock radar reached
40 km. All 216 destination-sector samples lay 6.41–8.18 km from KHI's
verified position. The tape reached 4,727 m/s.

| What the run established | HVC sample | Evidence |
| --- | ---: | --- |
| HVC entered Black Hole Sun IV on the server | 247 | X4 independently read back the moving ship in the new sector. |
| The source finished braking | 359 | Every subsequent reported velocity was zero. |
| KHI acquired HVC | 405 | First current server pose proof for HVC. The server offered it 309 ms later. KHI placed the existing ship once, within 0.3 mm of the offered position. |
| Ordinary cockpit playback recognized HVC | 424 | X4 read the same ship at the settled position with zero correction error. |

On the source capture clock, 20.885 s separated sector entry (231) from
the sample used for first contact (405). This run measured neither a
moving first contact nor a physics velocity on the receiver. One earlier
sample (230, still in the old sector) expired during inspection at age
3.121 s. The trace did not record why the verified transfer at 247 did
not produce an eligible radar proof. Only one of 39 radar queries returned
a contact.

The KHI menu showed the waiting screen until the operator backed out and
reopened Multiplayer. The roster then appeared on the same connection.
The trace did not timestamp the first roster reply or identify a UI error.
At `5487ceab` the menu retries a redraw that failed to produce its rows
and ignores focus callbacks from obsolete edit fields. The Lua harness
reproduced both ways the old screen could get stuck. All 40 related Python
checks and three Lua harnesses passed after integration. The stock gate
run preceded the fix, so its native cause remains open.

After both pilots left, the server paused and saved checkpoint
`bd2b595c9fe74dbaaaff8f50b94c7257`. The marker matched and the saved
stock sector coordinates agreed with the final native positions within
0.6 mm for both ships. The ordinary recovery validator rejected this
test save because it contains the extra near-exit preparation script.
A normal cold restart from this specific fixture remains unverified.
The local cockpit summary has SHA-256
`1de924b13eaa3d3cb7f7946ce5e9c7fe168fa075d2d1b6edcb11d87f2bf5a613`.

### Why the live server first offered a stationary radar contact

A second Fedora GOG run at `56668321` measured each native operation and
the decision to offer its result to KHI. It used the same recorded HVC
flight, the same near-exit preparation and one stock Bazzite observer.
The multiplayer menu received its first roster reply 106.3 s after it
first reported waiting for the world. It then displayed the ships on the
same connection without player intervention. The sender received all 219
network acknowledgements.

| HVC sample | Reported speed | Distance to KHI at native readback | Age of original report at radar check | Outcome |
| ---: | ---: | ---: | ---: | --- |
| 251 | 1,687 m/s | 7.76 km | 4.027 s | Expired |
| 295 | 285 m/s | 6.56 km | 3.572 s | Expired |
| 334 | 80 m/s | 6.42 km | 3.586 s | Expired |
| 374 | 0 m/s | 6.41 km | 3.421 s | Expired |
| 412 | 0 m/s | 6.41 km | 1.154 s | Accepted |

For sample 251, locating the ship took 1.372 s, transferring it took
1.351 s and verifying its new position took another 1.160 s. At each
of the three moving readbacks, the service still had the correct active
ship, motion window, batch and sector revision. It rejected the radar
proof because more than 3 s had passed since it accepted the source
report. Each distance was inside KHI's measured 40 km radar range.
The speeds in the table come from the sender's tape. The server measured
positions independently in X4.

KHI acquired the stopped ship from sample 412. Its first ordinary native
position read (sample 443) matched the endpoint exactly, 25.54 s after
the local sender heard its first destination-sector acknowledgement. Both
times use the same Bazzite clock. The observer did not obtain a native
velocity measurement. After departure, the marker-verified checkpoint
`d49aa188e37c43e5bcb33d3f4db17d22` stored KHI's final position exactly
and HVC's within 0.6 mm. As in the previous gate experiment, the ordinary
recovery validator rejected the extra scripts in this private fixture.
The observer measurement has SHA-256
`2c2ef62edfb9a3a7a77f10b6ab65d81781d45d4ea336d0caa649a7174c6e122b`.

### Offline comparison of radar readback timing

An offline replay compared the existing motion service with an opt-in
version that ages the independently verified position from its native
read time. The trial also requires a fresh latest target sample and
checks the latest reported positions against the verified radar range.
The contact carries the earlier native-verified sequence and coordinates.

The replay used the original accepted HVC positions and velocities, the
independently verified HVC positions and KHI radar readings, and recorded
radar reply times 23, 31 and 39. Seven HVC frames had both an exact
provider receipt and a client staging-to-acknowledgement interval.
Their overlap constrained the Fedora-minus-Bazzite clock offset to
−1,872.967312 through −1,872.960424 s, assuming negligible drift during
the tape. The replay used those bounds for receipts without a provider
timestamp. It bracketed each HVC getter between the verify command and
reply, and each KHI getter between its source receipt and confirmed
native position. The original trace lacked radar request arrival times.
The replay varied arrival within the service's one-second wait limit,
using the recorded reply time, the matching KHI proof sequence and the
native 40 km radius.

| Native HVC sample | Recorded reply | Possible native proof age at reply | Existing service contact | Trial contact |
| ---: | ---: | ---: | ---: | ---: |
| 251 | 23 | 1.478–2.638 s | 0/16 | 12/16 |
| 295 | 31 | 1.361–2.536 s | 0/16 | 12/16 |
| 334 | 39 | 1.325–2.489 s | 0/16 | 12/16 |

These fractions count modeled combinations of receipt, getter and
request bounds. They are not success rates measured in X4. Every trial
contact carried the exact native-verified sequence and position. The
latest possible HVC samples were 296–297, 335–336 and 374–375. They
remained in range and did not replace the coordinates in the contact.
The four trial combinations without a contact in each row put the query
before KHI's modeled getter. Both ends of the HVC getter interval
supported contact when KHI's getter preceded the query. The negative
controls produced no contact with a missing native proof, a missing or
stale latest sample, a stale native read, a shorter query radius, an
out-of-range latest sample despite an in-range native read, or a target
sector change.

To reproduce, use the internal runner in
`.local/gate-radar-offline-ab.UmFlFkPl/replay.py` and check its input
digests in `evidence.sha256`. Its two input directories are the Fedora
gate witness `.local/fedora-gate-live-diagnostics.qTp85447`
(`provider-radar.jsonl` and `transit-tape.json`) and the Bazzite gate
witness `.local/bazzite-gate-diagnostic.w21brTBE`
(`sender-replay.jsonl` and `pilot-1/native-ack.jsonl`). Run the script
with those directories as its two arguments and set `PYTHONPATH` to
the `src` of `32fb7dd0` for the control. Set `PYTHONPATH` to the
experimental service checkout's `src` and append `--experiment` for
the trial. The local `control.json` and `experiment.json` retain the
contact, candidate sequence, positions and clock bounds for each case.

### Native timed radar contact with the same HVC tape

The private Fedora GOG trial at `ff1a0bed` restored and prepared the
same near-exit geometry. One stock Bazzite pilot took the helm of KHI-630 and held
position while the scripted HVC-420 seat submitted all 219 original
samples through the ordinary movement connection. All 219 were
acknowledged. The KHI roster rendered on the same connection without
leaving and reopening the menu.

| Fedora query | Native-tested HVC sample | Latest received HVC sample | KHI getter end before query ingress | HVC getter end before query ingress | Outcome |
| --- | ---: | ---: | ---: | ---: | --- |
| 21 | 249 | 290 | 207.276 ms | 1,453.166 ms | Fedora evaluated a contact. No KHI placement was verified for this offer. |
| 30 | 289 | 334 | 106.728 ms | 1,425.127 ms | KHI verified placement against the native HVC getter coordinates. |

For query 21 the last recorded stage was the provider's reply calculation.
The trace did not record its socket write, client receipt or local radar
decision. The same Lua placement instance accepted query 30 for the same
ship and sector revision. Its one-attempt rule would have prevented that
after a placement dispatch for query 21. The earlier offer therefore did
not reach that dispatch. The trace cannot identify which preceding stage
stopped it.

Both getter brackets ended before their query arrived on the same Fedora
monotonic clock. The contact carried the previously verified coordinates
even with a newer HVC sample in range. The earlier live comparison first
verified a stationary placement on sample 405. This trial verified one
placement on sample 289, whose recorded source speed was 339.023 m/s.
Measured on the same captured source timeline from sector entry at
sample 231, the change was from 20.885 s to 6.966 s. These are capture
intervals. Server scheduling and network delivery can differ between runs.

The independent KHI getter initially read zero target velocity after
placement. The stock playback then read 40.343910 m/s from delivered
sample 342, whose recorded source speed was 40.343934 m/s. An independent
getter shortly afterward read 40.273910 m/s while KHI still followed
sample 342. On that same Bazzite clock, the sender's latest acknowledged
samples bracketing the getter were 344 and 345 at 29.927 and 24.329 m/s.
The observed velocity therefore followed delivered motion with delay.
The independent and stock reads reached zero at the end, and the final
stock readback matched the position of sample 473.

After stock KHI logout, Fedora paused and confirmed checkpoint
`9e90d0c5a0b44befb7d9abf4b50c1f73`. The marked format-3 save put both
ships in Black Hole Sun IV. Resolving their saved zone against the pinned
stock sector catalogue matched KHI's accepted position exactly and put
HVC 0.502 mm from its accepted endpoint. The provider counted 116
receipts for KHI, agreeing with the client. Both processes exited normally
and the listener closed. The save has compressed SHA-256
`d886f86b7d6e239cceea898b2f1c155d374669086ad1af8e2f05e2c6e47cb906`.
The ordinary source validator refused the retained private near-exit
preparation script. This save confirms the endpoint positions and leaves
ordinary cold reopen unverified.

### Combined native radar receipt and placement trace

A second private run at `ff1a0bed` joined one stock Linux KHI-630 cockpit
through the ordinary menu to Fedora GOG. KHI held its prepared position.
The admitted scripted HVC-420 sender submitted the same 219-row tape once
and received all 219 acknowledgements. The added witnesses recorded
the Fedora socket write and Bazzite parse, local delivery and Lua/MD
dispositions. They retained the existing guards, timeouts and movement
paths. Query IDs and movement window 3 link the two hosts. Each interval
below uses only one host's monotonic clock.

| Query | KHI query sequence | HVC native proof / latest received | Fedora ingress → full 283-byte write | Bazzite parsed result → observed decision |
| --- | ---: | --- | --- | --- |
| 24 | 230 | #257 / #302 | 31399.997612794 → 31399.998331376 s (0.719 ms) | 33272.985870012 → 33272.987398266 s (1.528 ms). The parsed and validated offer stopped at the local scope gate before UDP. |
| 26 | 241 | #257 / #312 | 31401.089810942 → 31401.090414528 s (0.604 ms) | 33274.133735095 → 33274.136890654 s (3.156 ms). The validated offer passed the scope gate and went to the owned UDP socket. |

These were the two positive writes in this run. Both carried the same
verified HVC sample, #257, whose recorded source speed was 1,201.223 m/s.
The HVC native getter had finished 1.554 s before Q24 ingress and 2.646 s
before Q26 ingress on Fedora. The earlier run's Q21 had no socket or
client trace. The new Q24 evidence identifies a local scope decline for
this new offer. Its `native_scope_changed_or_stale` branch combines
freshness, sector, radius and revision checks, so the exact failing
predicate remains unknown.

For Q26, the Bazzite Lua socket routed the offer at 33274.142303406 s,
5.413 ms after the UDP send, and accepted it. The stock MD read returned
`CANDIDATE` at 33274.148501535 s. Lua submitted Dispatch at
33274.149748740 s and verified the native placement at 33274.860595307 s
(710.847 ms after submission). Placement matched the #257 pose within
0.261 mm. The independent getter initially measured zero velocity there.

At 33274.954168699 s, 93.573 ms after placement, the stock alignment
read verified the current #319 pose, approximately 3,416.46 m from the
placement. Independent native reads 103.099 ms apart measured 3,419.02 m
of displacement from the placement to an already advancing pose.
These are measured native positions. The tape capture separation from
#257 to #319 was 7.390 s. The latest source received at Q26 ingress
was #312, whose taped position was 146.95 m from #319. That last
comparison is counterfactual. This test placed the verified #257 pose;
it leaves the eligibility and outcome of placing #312 untested.

The #319 snapshot reached the cockpit at 33274.943632585 s. A stock
native read 28.615 ms later measured 157.550017 m/s for recorded input
157.550176 m/s. The independent getter first measured 157.276017 m/s
and peaked at 162.611027 m/s during the subsequent stream. The receiver
therefore applied the newer motion after alignment. The observed
velocities are distinct from the historical #257 source speed. There
were 43 matching stock readbacks. The final #473 position matched the
tape exactly, and the independent getter recorded 318 consecutive
zero-speed samples through its observation limit.

KHI returned to the start menu and exited through the stock UI. Both
hosts recorded 137 snapshot receipts for KHI, and Fedora counted six
view updates. Fedora confirmed the marked successor checkpoint
`041dc516817e424b9e793cc7e50d18bb` and exited normally. Its compressed
SHA-256 was
`a6540c232f4cfed605f1e6c51b0d0913a162024573b4cb1ce9dbfb18dd14d853`.
The pinned stock zone catalogue resolved the final positions in Black
Hole Sun IV, exactly matching KHI's accepted position and within
0.502 mm of HVC's accepted endpoint. The fixture retains its private
preparation script, and ordinary cold reopen remains unverified.

Internal evidence is retained in
`.local/bazzite-gate-combined-witness.ENJlSZ8t/stage-chain.json`
(SHA-256 `efc6bef3d9a5e18059f7dcc5a714f178c35d912d2d78cd24ceb8f66521071ef1`)
and `.local/fedora-radar-combined-ff1a0bed.qaI1dhug/tcp-final.json`
(SHA-256 `a917987f3da9a7afa51d254e1ab437ecab5d715b2f367ce326d5b941d539e6b4`).

### First placement at a newer pilot position, offline comparison

The internal provider option `--trial-radar-pilot-placement` requires
`--radar-contact-trial`. X4 must establish the same current ship,
sector visit and native radar range as in the readback-time trial. Both
the verified ship and the newer pilot position must pass the range checks.
For a pilot who has changed sectors, the provider may put a newer
accepted position **and its sequence** in the placement offer. Its
age at reply time must be at most 250 ms on the provider's receive
clock. A stale superseding sample yields an empty offer. The recorded
native position continues to describe the actual ship in server X4.

The replay passed the two archived queries through the production
motion service's query handling and response encoder with stand-in peers.
It reproduced the original coordinates and sequence 257 in both cases.
Separate loopback TCP tests exercised the same option through admission,
sample submission and the observing client's radar query. With the new option the Q24 offer carried sequence 302
(168 ms old) and Q26 carried sequence 312 (103 ms old). For Q26 the
new coordinates were 147 m from the first subsequently delivered
snapshot, sequence 319, compared with about 3.42 km between the two
historical native reads. The 147 m is a distance between source samples.
It has yet to be measured between two in-game reads with this option.

A modeled change of the local radar scope suppressed Q24 before
delivery. The original trace establishes a scope refusal but does
not identify its specific predicate. The Python receiver delivered Q26.
With simulated native verification the normal Lua receiver rejected
sequence 312 and accepted sequence 319 once after verification. Both
wire comparisons also rejected a withdrawn pilot, a second sector
departure and return without fresh native proof, an out-of-range target,
and a superseding sample older than 250 ms. The replay used recorded
query and native read times, stand-in credentials, and modeled intermediate
arrival times. The offer contains position and sequence. Cockpit playback
takes velocity from the subsequent ordinary motion stream.

Private replay `.local/pilot-radar-wire-replay.72iLAOvX/result.json`
has SHA-256 `88de6d9bbb5863b641390b2e224b73a3132a2a31edb12aa77d9e43f6756aa469`.

## A stock Linux cockpit observed the moving radar contact

At internal pin `6c6bad9f`, KHI-630 joined by the ordinary Linux
Multiplayer menu and controlled its native cockpit. It stayed stopped
at (200000, 8000, −9922.0888671875) m in Black Hole Sun IV. Its
actual downloaded checkpoint matched the Fedora GOG provider's marked
offer. An independently admitted scripted HVC-420 seat replayed the
219 recorded source samples through #473. The observer was a real X4
cockpit. The HVC source came from the recorded tape.

| Stage | Native evidence |
| --- | --- |
| Early radar queries | The evaluated Q9–Q21 subset ran over 6.82 s. Latest pilot positions were 6.61–8.14 km apart and lacked a matching target-sector native proof. The provider had verified HVC #230 in the old sector. |
| Q23 and Q24 | Q23 had native HVC #259 at age 1.123 s, but KHI's native proof was 4.871 s old against a 3 s limit. Q24 arrived 8.54 s after Q9 with fresh KHI #603 at 0.411 s and HVC #259 at 1.626 s. It chose fresh accepted HVC #303 at 102.117 ms age. The complete 288-byte reply was written 0.473 ms after query ingress on Fedora. |
| Proof to placement | Provider-native #259 and the accepted #303 point differ by 2786.972 m. The real KHI cockpit verified one stock MD radar placement at #303, (193623.141, 7445.460, −8764.978) m, with 0.000644 m position error. On the Bazzite clock this was 9.570 s after the first destination ACK. |
| Subsequent ordinary input | One separate guarded alignment readback credited #311, 203.808 m from the #303 placement, 103.249 ms later. The first regular readback at that same #311 point was 112.787 ms after placement. That step is an alignment. It does not measure continuous flight speed. |
| Native velocity and stop | The independent MD reader measured 0 m/s right after the placement. After the #311 alignment, it measured 199.871 m/s at the same position, versus 199.8706 m/s in source #311, with KHI stationary. Across 362 independent MD reads there were 56 moving samples and 305 sustained zero reads after the last motion. Ordinary native #473 read (193691.859375, 8098.3701171875, −8777.7841796875) m at zero. |

The provider calculations and TCP write use the Fedora clock. The
placement and subsequent playback timings use the Bazzite clock.
The 2.787 km between proof and placement describes source progress
across sequences. The observer's verified placement used the fresh
selected XYZ.

On Bazzite, #303's source capture, result decode and private Lua socket
handoff occurred at 49996.561014, 49996.832432 and 49996.835598 s.
The pre-dispatch read became eligible at 49996.843281 s and the warp was
submitted at 49996.844508 s. The Lua placement guard intentionally waits
at least 0.7 s before Verify. Submit to verified receipt took 710.267 ms.
The independent destination reader armed at verification, at
49997.554776 s. Its first position read was at 49997.556333 s. The trace
has no independent native destination read between Dispatch and Verify.

KHI left through stock Return to Start Menu at 18:56:20 UTC and closed
normally from the title menu. The Fedora provider captured and confirmed
paused checkpoint `1326806b845f4127895a10606e290c22`, marker
`3e292ae61bd67c50a559a316941ff29f`, with two admissions and no surviving
owned process. The ordinary cold-recovery validator rejected the private
preparation cue with `source saved-state scripts differ`. The marked
save was verified offline.
A separate stock sector-frame parse matched the saved KHI endpoint
exactly and the final HVC tape endpoint within 0.000502 m. No cold
reload was attempted.

Private evidence is under `.local/pilot-radar-native-6c6bad9f.t6Ht9KT5/`.

| Evidence | SHA-256 |
| --- | --- |
| Fedora pose and query trace | `2bba7f9828179898c26fa3b3533a1eda8e54c54fb32687fd40875f344cb73edd` |
| Bazzite delivery and Lua stage chain | `d381f073e6d0aa14d1557a6002c7ae63f262b95a6f000127a8657f6cdde277cf` |
| Bazzite independent native readbacks | `c37dc52bd377e6aa9e40695978cd488f37dcf2e3216f63c5014e27261b4318c8` |
| Final marked save | `091ceb8d54e6915c690eb458707441432d819e16bc8ad161f2976470836c70a4` |

## The private observer read the destination before Verify

One native Bazzite cockpit replayed the same copied-world HVC transit
with a scripted loopback source. The fixture used its prior tested
runtime `65ca3057` and unchanged stock radar placement Lua and MD.
There was one warp at source sequence #232. The regular Verify retained
its 0.7 s minimum delay. The new witness made at most three read-only
FFI observations after the matching Dispatch acknowledgement, with the
same actor and controlled KHI helm checked before crediting their
position. This fixture has no Fedora provider or second X4.

| Native observation | First | Second | Third |
| --- | ---: | ---: | ---: |
| Monotonic time from Dispatch acknowledgement to start of position read | 32.988 ms | 157.537 ms | 453.669 ms |
| Difference from the later MD receipt's rounded position | 0.000357 m | 0.000357 m | 0.000357 m |

All three observations found HVC actor `0x4255d` in the destination
sector at (198949.90625, 141.07522583007813, −9667.9951171875) m,
with the same native zone on either side of each getter. The first
read completed 33.026 ms after the acknowledgement. This is the earliest
observed destination pose. The trace does not timestamp the first
instant when the actor arrived.

The private observer stopped at +603.351 ms. Official Verify then
returned the same actor, sector and rounded pose at game age 546.071 s.
The first ordinary fixture position sample after that receipt was
+705.171 ms after the acknowledgement. The first early destination
read therefore preceded Verify by at least 570.325 ms. The two
monotonic bounds bracket the receipt. They do not measure its exact
monotonic timestamp. No early observation altered stock Verify, radar
acceptance, or playback.

One ordinary alignment and 67 logged readbacks followed. The observer
read the stopped endpoint 0.000375 m from the tape endpoint, at native
zero velocity. The owned scope exited normally with no surviving
processes. The original source SHA-256 and gzip CRC both passed before
and after.

Private fixture and evidence are in
`.local/radar-early-native.Y1DHGsYw/` under the shuttle integration
worktree. The earlier uninstrumented fixture remains intact.

| Evidence | SHA-256 |
| --- | --- |
| Native engine log | `ec114da5b1654334c66cc0f50c5e92b60df026d3781edc99784f7afbafee87be` |
| Early observation summary | `8c51297ced6386537f110328e37e185d925f72627651857cfc963c6391bc3e06` |
| Complete transit witness | `e7bafb36992b240c3312597406dda8811b39501d9b433c7336e96c15762a2808` |
| Source save | `5a8f6b2a121236e1b3a800d3078d43dcaaef9d883096a9887a39c6bd1bb8de5b` |

## Earlier native Verify reduced the initial alignment gap

The private comparison used `2d6f078c` for the placement controller
with the same copied checkpoint, 216-row transit tape, stock MD and
single Bazzite observer as the previous section. The fixture enabled
the experiment through KHI's stock native placement constructor.
HVC motion came from the same scripted local peer. There was no
Fedora provider and no second X4.

The candidate issued one warp. Its first early Verify succeeded,
confirming the actor that the pre-dispatch read identified. A separate
read confirmed that same actor in the destination before Verify.
KHI's native destination and HVC's verified destination matched, and
the independent FFI position differed from the rounded MD position by
0.000443 m. No fallback Verify was needed in this run.

| Evidence | Prior scheduled Verify | Earlier Verify |
| --- | ---: | ---: |
| Placement and first ordinary alignment | #232 → #239 | #233 → #234 |
| First independent destination FFI after Dispatch acknowledgement | 32.988 ms | 31.870 ms |
| First common post-Verify FFI after Dispatch acknowledgement | 705.171 ms | 62.963 ms |
| First ordinary alignment read after Dispatch acknowledgement | 754.261 ms | 170.192 ms |
| First independent moving MD read after Dispatch acknowledgement | 817.936 ms | 273.459 ms |
| Displacement from the placement FFI pose to the first ordinary alignment pose | 2984.573 m | 559.635 m |

The early Verify receipt itself was recorded at +61.275 ms. The
scheduled baseline did not record its exact monotonic receipt time,
so the table compares the first equivalent post-Verify FFI reads.
The accepted tape sample differed between the runs. Each displacement
compares that run's actual placed position with its actual guarded
alignment, without interpreting the correction as continuous motion.

The early run completed one ordinary alignment and 68 logged ordinary
readbacks. It ended at native zero velocity within 0.000375 m of the
tape endpoint. The private Bazzite scope exited normally with no owned
processes remaining. The source gzip CRC and SHA-256 passed before and
after. The prior fixture and evidence were preserved.

Private comparison evidence is in `.local/radar-early-verify-native.RqIcLFwd/`
under the shuttle integration worktree.

| Evidence | SHA-256 |
| --- | --- |
| Native engine log | `6f369b6f3dbb6356ebef81aceaca0b309f1c3a60d520481bd59e5a0fd8e4fae7` |
| Matched timing and alignment summary | `6bb578bee9197de6187a1e057bf49210163d187325d1b7234086556d9a2e05da` |
| Native transit witness | `1e7d1579488db6c4d797a8de90f6aeb62bfb2a5848b3de8f080bb20b211db893` |

## Two real cockpits on the Fedora LAN run

At `d077668d`, both native Bazzite Steam X4 clients joined the same
Fedora GOG provider through their ordinary Multiplayer menus. Both
separate private displays measured 3840 × 2160 at 60 Hz and scale 1.
The provider started from a protected copy of the clean `c3a43fc7`
donor and repeated the one-time private KHI preparation. The real
KHI-630 cockpit joined first and held (200000, 8000, −9922.0888671875)
m in Black Hole Sun IV. HVC-420 joined second. Its downloaded and
installed saves both matched marked late offer
`checkpoint-15371eda28fa461c84ba818ef3e15ac7`, compressed SHA-256
`8735f8d2061bc691ddb8018fc35fc7e6a8567cf133be95492e780934c20da26b`.
Fresh native ACKs put both distinct controlled seats in window 3,
with HVC stationary in V at the original near-entrance position.

HVC's private observer confirmed all six objects in the current known
route from HVC through RVA-280, Superhighway002 and GNY-706 to KHI.
The driver verified autopilot was initially inactive, set stock
guidance to that same KHI, read back the active guidance target and
started stock autopilot once at game age 684.412 s. Native MD reported
the same controlled HVC actor entering the tube from ShCon8 at 700.046 s
and leaving it at ShCon12 in IV at 703.187 s. The sender reported one
pose-free transit gap. The provider received the ordinary native
HVC source from the pilot's X4 throughout the approach and after exit.

The first IV source capture, #556, came 99.349 game ms after the exit.
It had no velocity field and was 8.045 km from KHI. The next capture,
#557, carried 4,736.178 m/s at 8.180 km. Stock autopilot stopped at
game age 703.640 s. Later native source ACKs were sustained at 0 m/s
and at (190207.78125, −1113.27295, −8803.22461) m in IV.

| HVC source speed within 40 km of KHI | First–last sampled above threshold | Duration from first to last sample | Last source capture, Bazzite monotonic | Last sample to source capture #619 |
| --- | --- | ---: | ---: | ---: |
| Above 1,000 m/s | #557–582 | 3.010 s | 54163.956580 s (1,031.101 m/s) | 4.443 s |
| Above 100 m/s | #557–602 | 5.413 s | 54166.359946 s (108.759 m/s) | 2.039 s |

On Fedora, the evaluated queries through Q131 still lacked an IV
native proof for HVC. Native proof #576 in IV was available for Q132,
when KHI's preceding proof was 4.090 s old against the 3 s limit.
Q134 used KHI proof #2132 at 0.312 s age and HVC proof #576 at 1.507 s
age. It selected the latest accepted HVC sample, #619, and wrote the
complete 288-byte reply 0.643 ms after ingress. HVC's actual source
speed was 1,670.351 m/s at #576 and 0.132633 m/s at #619. The two
measurements use Fedora's query clock and Bazzite's source clock for
intervals on their respective hosts.

The preceding position write in V was already in flight when the first
IV report arrived. On Fedora's monotonic clock, X4's inspection of sample
#555 returned at 52286.740707 s. Query Q119 still saw #555 in V at
52286.948229 s. The movement service accepted the first IV sample, #556,
at 52287.968318 s, 1.228 s after the inspection. The provider dispatched
verification of the existing write 3.922 ms after #556 was accepted and
received the result at 52289.194057 s. Checking for a newer sector before
issuing that write would have saved no time on this passage.

KHI's actual X4 verified one placement at #619, within 1.142 mm of the
offered point, 106.382 ms after the positive reply was received on
Bazzite and 7.943 s after HVC's first destination capture. The first
later ordinary native read used #622 after 278.817 ms and differed
from that placement by 15.522 mm. All 353 independent matched MD
velocity reads were zero. This run establishes a real two-cockpit
crossing and a first contact after HVC had nearly stopped. The
separate recorded-tape trial established moving first contact under
its own timing.

Both pilots returned through the stock menu and exited through the
stock desktop confirmation. HVC left first, then KHI. Both client
scopes were inactive with empty owned process groups. Fedora published
and verified the final 17,205,375 byte native save
`checkpoint-9d0d2b138d1543459bfc36bc6b4e4052` with SHA-256
`5739c589fd8ad3dff91a44f3c8773de5e4693a05ccf414ba0bd188c88730b0a2`
and a format-3 registry. An independent native-save transform read
resolved both owned ships in Black Hole Sun IV (CRC-299). KHI matched
its last accepted position exactly. HVC was 0.094356 m from its last
accepted stop. The provider and private display closed cleanly.

The retained private HVC timing extraction, radar window calculation and
scope closure have SHA-256 digests
`0e094362e85f6cd4cac1dcdf3c1166308a67df86d3227639a1a9cecd0de696a0`,
`1d657d92613873bfaaadec6cac73c94a722b015b9a2d76fb9ddd39479a8bad82`
and `559cc367561e5de3c6663a425d7d23468fede5f6aac011d32f31aa8f3409de6e`.
The KHI measurement has SHA-256
`e4c9737a8df4d2c4794db24bdf110bdb93ea4249035fcab269d8ffabc4f416ab`.

## Highway exit with a fresh identity, 14 December 2026

The Fedora GOG trial at `416c2bdb` used two Linux pilots at `8c50ba6e`
and a 5,000 m/s observer limit. Both joined through the menu. The
moving contact failed. HVC crossed at sequence 312 and reached
4,976.71 m/s. KHI accepted the first fallback in Python at +6.072 s
(361, 76.29 m/s). Only the offer for 395 was verified in X4 at
+10.218 s, already stationary. Delivery of 361 to Lua is unknown.

The inputs around the passage were consecutive but 3.395 s apart at
the provider. Motion expired at 3 s. This also discarded the identity
of the same pilot's ship even though the last X4 read was just 601 ms
old. The revised trial keeps the departure identity on a consecutive
sector transition within the 10 s identity lifetime. Helm continuity
still breaks. Neither the old position nor its velocity carries over.
Two fresh destination poses are required before the observer can use
the new position. No server save or native readback uses that estimate.

Replaying the recorded exit samples through provider ingress from the
last departure query yielded no early offers with the identity cleared.
Keeping the checked identity allowed queries 70, 71, 72, 74 and 75.
Query 70 was +1.134 s from arrival, sequence 322, 3,381.73 m/s at
9,431 m range. This is a replay result, pending another native test.

A separate movement began about 36 seconds after placement. KHI then
observed nonzero velocity. At sequence 737 the observer agreed with
the stationary source. By sequence 989 the local playback target and
its readback agreed within 7 mm but were about 248 m from the pilot.
This second discrepancy remains open.

The final marked checkpoint `ac030c9d` passed the registry transition.
KHI and HVC were saved in Black Hole Sun IV within 0.34 mm of their
final accepted coordinates. The fixture has an extra staging cue and
does not qualify for ordinary cold recovery. Both clients exited with
code 0, with session-check errors recorded on departure. The provider
closed its owned processes and listeners. Private evidence is under
`.local/pilot-radar-live-8c50ba6e.jMOcg0rJ/fedora/` and
`.local/bazzite-gate-khi-8c50ba6e.oKEbATCF/reports/`.

## Early moving contact and a later zone failure, 14 December 2026

The private Fedora GOG provider and two Bazzite Steam clients used
`40ddb5d6`, with the live radar trial and the observer's 5,000 m/s
velocity trial. The local zone-crossing adapter was off. The observer
was already in Black Hole Sun IV. All distances below use sector axes.

The gap between HVC reports 402 and 403 lasted 3.163 s at Fedora.
Only the independently checked identity (512 ms old) survived.
Query 88 lacked a second fresh pose and yielded no contact. Query 89
completed 646 ms after the first destination report. It supplied HVC
408 at 4,146.12 m/s, 8.643 km from KHI. Server X4 independently
verified those coordinates 3.427 s later.

On the shared client clock KHI verified placement 895 ms after HVC's
first destination capture. The error against report 408 was 0.428 mm.
From receipt at the observer, Lua routing took 8.4 ms, placement
verification 96.3 ms and the first independent nonzero velocity read
413.1 ms. The first three reads were stationary. The fourth showed
3,499.97 m/s, 1,840 m from placement. Playback first aligned to 412.

Matching the end time of 22 independent reads above 1,000 m/s against
linearly interpolated HVC captures (brackets at most 250 ms apart)
gave median and maximum separation of 436.6 and 658.6 m. A retrospective
0–500 ms search in 5 ms increments minimized median distance at 245 ms
of playback lag (8.7 m). This is a trajectory fit during braking, not a
network latency measurement. The initial stationary read was already
1,252 m behind the estimated contemporaneous pilot position.

HVC remained stationary for 84.646 s, samples 477 through 1184. All
167 ordinary KHI reads agreed exactly and 492 independent reads showed
zero speed within 0.698 mm of the endpoint. Motion resumed on the
source at 1185 without scripted input. The cause is unknown. A single
normal brake was requested at 1784. On KHI the first two write failures
were followed by confirmed stops. After reacquisition at 1821 the
cleanup anchor resolved to a different zone and the observer fenced
the track. The earlier refusal reasons were not logged. The pilot
later entered zone002 between 1861 and 1862. KHI did not establish
continued playback to the final position.

The provider verified the last moving HVC position (1988). The marked
checkpoint `44e4bc4e` passed the registry transition. HVC was within
0.775 mm of that position and KHI matched 3028 exactly. Both clients
exited with status zero and logged session-check errors on return to
title. All owned services closed. The extra staging cue still excludes
stock cold recovery. No Windows, WAN or human assessment was involved.

Private evidence lives under `.local/pilot-radar-gap-40ddb5d6.mbe9leVm/fedora/`,
`.local/bazzite-gate-khi-40ddb5d6.zO87CvLM/reports/` and
`.local/validation-14dec/gate-target.py`.

## Independent checks on 14 December 2026

* Cobalt's [Windows run 7](https://github.com/Lith7ium/X4-Online-Aut-Server/blob/a5d0b3c8/reports/AUTHORITY-WINDOWS-WARP-CROSSING-STOP-20261214.md)
  reproduced a 104.746 m return to the last explicit placement after
  setting velocity to zero. The next update and the reading 506 ms
  later agreed. That fixture omitted the live position write used by
  production playback. A production stop immediately following a stock
  warp still needs its own observation.
* Neon's [highway fixture](https://github.com/Lith7ium/X4-Online-Aut-Server/blob/6913db65c79acdfb318219cd684f39db227f098f/tests/test_authority_highway_motion_continuity.py)
  was replayed offline against `13e9df45`. Two assertions expected the
  public snapshot callback error. The private probe classified both as
  `sample_reader_response_snapshot_sector_changed`. With only these two
  expected diagnostics updated, all three cases reproduced their
  predicted behavior. A mid-read sector transition could permanently
  stop sampling, and a pending boundary recheck survived suspension.
  These tests demonstrate the failure paths. They cannot establish
  which one occurred in any particular flight. The isolated copy is
  in `.local/validation-14dec/neon-6913db65/`.

Follow-up `3d5d8f42` advances the next local visibility poll after a
verified cross-sector arrival. It leaves any pending read in place and
requires an actual radar observation before playback. All 100 focused
checks passed. The change has not been timed in X4.

### Transfer race and native braking evidence, 14 December

The private integration at `cceea1c5` adapts [Neon's sector recheck](https://github.com/Lith7ium/X4-Online-Aut-Server/commit/c705905e2a52aa0ac7e4851af5d1da05caa550ff).
If the live sector differs from the descriptor before or after a
position lookup, the opted-in sampler discards the pose. Only the same
controlled ship in another valid sector or a verified highway can
request a fresh descriptor. A second disagreement in the same window
still fails. Suspending clears the transit notification state. A new
window renews the binding before resetting the recheck and velocity.

Two added Linux regressions failed before integration. The 166 focused
tests now pass, including LuaJIT calls against the Linux fixture ABI.
Neon's three offline checks also pass with the private probe's more
specific diagnostics for an invalid sector, an unconfirmed highway
and a sector change. A native two-pilot gate flight with the integrated
change remains open.

Neon's follow-up at `c4701ef7` also covers a sector change during
sampling followed by a late completion after suspension and a fresh
binding. All four offline tests passed against `acf1496c` with the
same diagnostic mapping. See the private log at
`.local/validation-14dec/neon-c4701ef7/witness.log`.

[Cobalt's Windows run 8](https://github.com/Lith7ium/X4-Online-Aut-Server/blob/7b2ccdb9/reports/AUTHORITY-WINDOWS-WARP-CROSSING-STOP-20261214.md)
used the position read, zone check and position write from the playback
anchor before STOP. It returned 1.730 m during braking, compared with
104.746 m in the earlier unanchored run. Three readings were within
0.4 mm of the anchor. The position write also restored the prior SET
speed from 306.8 to 327.7 m/s before STOP. This Windows fixture did
not exercise observer eligibility, seat claims or a full live session.

## Native two-way flight on the Fedora GOG provider, 14 December 2026

The pilot can leave and return under one admission. The waiting
pilot's cockpit still loses the returning ship in this test.

All three processes used `48130086`. Fedora loaded a separate verified
import of `ac030c9d` without its original staging cue. KHI-630 joined
the private world first and HVC-420 joined second. Ship selection took
86.164 s and 89.481 s respectively. Both clients ran native X4 on Bazzite
with separate private menu profiles and negotiated route reset, pilot
roster, radar contact and flight trail over LAN TLS. They used the private
zone crossing and 5,000 m/s velocity options. Both controllers confirmed
the other pilot at the correct coordinates in Black Hole Sun IV before
departure, 12,970.719 m apart.

The harness checked the occupied ships and the six objects in each
known stock path before activating X4 guidance and autopilot. HVC flew
from IV toward LZT-227 in V and then back toward KHI. Turning off the
autopilot on exit from the first tube did not stop travel within 35 s.
A scoped stock brake stopped HVC in V. On return the brake followed
the autopilot stop immediately. KHI stayed still. No harness command
moved either ship directly.

| Pilot observation | Outbound | Return |
|---|---|---|
| Superhighway entrance and exit | VSY-778 to ZGI-321 | RVA-280 to GNY-706 |
| HVC source sector change | 345 to 346 | 1443 to 1444 |
| Gap in source captures | 3.244 s | 3.348 s |
| Recovered KHI in HVC cockpit | Withdrawn in transit | Serial 4, KHI sample 2163, zero offset |
| HVC in KHI cockpit | Last read at 345 | No new observation or verified write |

Both pilots retained a single grant and a single motion connection.
Fedora confirmed both sector transfers and 35 position writes with
no drops. HVC's peak reported speed was 4,821.425 m/s. The final
distance was 12,759.323 m. The KHI cockpit logged one observation and
37 readbacks matching HVC samples through departure. HVC's cockpit
matched KHI samples 663 and 2163 on either side of the round trip.

### Why the return failed in one direction

Both local view subscriptions ended before an inbound route reset.
Neither receiver logged a server route reset, hide or end notification.
This run establishes negotiation only. It did not exercise the remote
reset callback. On KHI the initial native zone change succeeded, then
at game time 981.21 the observer failed its identity check near VSY-778.
The cleanup anchor could no longer match the observer. The receiver
fenced the actor and slot with `velocity_cleanup_uncertain`. No later
write was verified. The last logged pose by itself cannot tell us where
X4 simulated that ship after contact loss.

KHI logged two blocked placement offers before the crossing and 14
more after returning, starting with HVC sample 1448. Each returned
`playback_held` before an MD placement query. An expired query or a lost
packet cannot explain those 14 refusals. The remaining question is what
the waiting X4 instance actually did with the moving ship and the last
velocity lease while the pilot was in the superhighway.

After both pilots exited, the server paused and confirmed `2c0996e5`.
Both ships were back in sector IV, zone CRC-299. KHI matched sample
2911 exactly. HVC's saved pose was 0.125182 m from sample 1793 and
0.485 mm from the paused server readback. The 52 provider evidence
checksums verified. All three native processes closed. Private evidence
is in `.local/fedora-roundtrip-48130086.Sfo78MNe/` and
`.local/bazzite-lan-round-trip-48130086.v139gHOv/runtime/.local/pilots/`.

### Cancelling obsolete radar requests on suspend

[Neon's fixture](https://github.com/Lith7ium/X4-Online-Aut-Server/blob/dd04fcfcccec363420e183054d321f07a246637b/tests/authority_highway_receive_continuity.lua)
reproduced a delayed response reaching the single-slot reader after
suspension on `48130086`. A focused local regression independently showed
that the old response could reach native target validation while paused.

The adaptation retires pending reads after all cockpit tracks withdraw.
This keeps the previous identity available for the stop anchor until
the last reader has withdrawn. A new sector or cockpit invalidates the
old request and permits an immediate poll. The shared reader also drops
the expired contact scope. Sequence counters survive. A delayed response
cannot satisfy the new request. Map and HUD caches reset on suspension.

The original external LuaJIT fixture passed on this adaptation. The 151
focused checks included the new single-slot and shared-reader cases and
stop ordering. The private control is in
`.local/highway-lease-48130086.AJhVe9oB/neon-dd.lua`. This was a separate
offline fix. No pending radar read caused the 14 placement refusals above.

### Following the observer's ship into the superhighway

One isolated Bazzite X4 client on `48130086` loaded the KHI admission
copy and received a replay of HVC samples 189 through 345. The client
acknowledged all 157 samples before 17 seconds of silence. A read-only
Mission Director cue watched the local HVC ship, its sector and zone,
its velocity and the cockpit slot. No second pilot or server X4 ran.

At game time 873.317 the same ship entered
`superhighway001_cluster_06_macro` and its sector changed from IV to
null. The observer lost its stop anchor and closed with
`velocity_cleanup_uncertain`. All 65 subsequent samples through 889.960
still showed that ship inside the superhighway with lease 1 active and
no confirmed stop. The last 46 samples, starting at 878.411, reported
zero velocity. X4 still reported the ship as operational.

This reproduces a blocked slot on the outbound leg. Zero speed alone
did not establish a safe stop or an ordinary sector pose. The recording
ends before the pilot returns, so this run cannot establish how long the
ship would stay there or whether a later placement would work. The
private trace and measurements are in
`.local/bazzite-hvc-lease-48130086.1SAbFrdJ/runtime/.local/native-khi-lease/`.

### Returning the local ship without resetting its velocity

The control replay on `48130086` used the same 157 outbound samples,
then 25 seconds without motion input. A private cue required the same
ship and pilot, the original active lease, a matching superhighway, no
sector and at least two seconds at zero velocity. It issued one warp to
the recorded stationary HVC destination from sample 1793, within KHI's
radar range. This was an injected return destination in one client.

The ship reappeared in IV at 880.250. The first independent position
read was already 334.257 m from the destination. At 880.493, X4 reported
1,531.005 m/s despite no new velocity command. The ship finished
4,023.803 m from the destination. The last two measurement methods
agreed within 0.56 mm. Treat a zero velocity read in the superhighway
as evidence about that frame only. It cannot certify a stationary exit.
Private measurements are in
`.local/bazzite-hvc-recover-48130086.fpu9yl15/runtime/.local/native-khi-lease/`.

### Scope of the private lease change

With native velocity, private cockpit crossing and private radar placement
enabled, `aecd033a` can request retirement on session close after an
observer mismatch. It requires an acknowledged velocity and no outstanding
velocity write. Mission Director checks the current cockpit, the registered
ship, the exact slot and lease, and positive superhighway membership with
no sector. It clears the slot owner and retains the greatest issued ID to
reject stale commands. It never writes a position or speed during retirement.
The client holds the claim until the correlated receipt arrives. Uncertain
cleanup still fences the actor. A retirement does not count as a physical
stop or give permission to place a ship. All 158 focused offline tests
passed, including rejected and missing receipts.

The first replay on that revision still fenced the slot. The next trace
located the failed guard at 873.054, immediately **after** the final
position write. No SET awaited a receipt. The previous confirmed rate
was timestamped 872.926. By the time the normal close ran there was no
active local lease left to retire. A diagnostic request after the refusal
retired the MD owner without reopening the fenced Lua slot. This was an
injected request, not a successful controller run.

In the diagnostic run a single warp at 880.324 returned the same actor
to IV. On the zone-change event at 880.340 the client read a nonzero
velocity and issued a single nonconstant zero-velocity command. All
68 subsequent independent position reads matched the recorded destination
exactly and all 68 MD readings reported zero velocity. Private traces
are in `.local/bazzite-hvc-retire.hEsnQUr7/` and
`.local/bazzite-hvc-stopdiag.DudDeZJ9/`.

The follow-up change handles this post-write check as well as normal
closure. Only a submitted transit request hands settlement to the existing
asynchronous guard. The original controller regression failed on the
previous implementation. It now covers both confirmed retirement and
refusal after a position write causes the observer to lose the target.

### Pause checkpoint, 14 December 2026 at 20:28 CET

The isolated replay on `2c8dcc4f` enabled the private trial at the
velocity factory. At 872.984 the post-write check requested retirement.
At 873.00 X4 confirmed lease 1 for HVC-420 in the superhighway and the
controller withdrew the track cleanly. No diagnostic retirement was
injected. The same 158 focused tests passed on this fix.

Only the separate test cue supplied the recorded return destination
at 880.307 and braked on the zone change at 880.324. All 67 subsequent
MD readings through 897.762 showed zero velocity at the destination.
Private evidence is in
`.local/bazzite-hvc-retire-2c8dcc4f.lQAM1gKO/runtime/.local/native-khi-lease/`.

Resume with the authenticated radar path. It still requires a normal
source sector. Bind recovery to the same retired actor, pilot generation
and a later confirmed visit within radar range. Reject stale outbound
offers such as sample 307. Verify the brake, pose and subsequent live
velocity before repeating the paired Fedora and Bazzite flight. Neither
an automatic multiplayer return nor Windows playback was tested here.

### Returning through the private radar contact channel

The private client and provider negotiate `radar_visit_start` in
`7f02d162`. On an actual sector change the grant records the first
accepted sample in the new sector. Resuming the same sector does not
advance that number. A negotiated contact for a later visit carries
`visit_start_sequence`. Initial visits and legacy contacts keep their
original representation.

On `be49056e` the receiving client records the sequence it was actually
placing when X4 entered the tube. A queued sample cannot replace that
sequence. Returning requires a confirmed retirement, the same registered
ship and pilot generation, a later visit that began after the retired
sample, a current roster and a live observer radar check. An old offer
without a visit boundary cannot recover a ship in a superhighway.

Mission Director checks the retired owner and tube again before its one
warp. The tube has no source sector pose. On the exact exit event, MD
rechecks the ship, seat, range and destination before clearing residual
velocity once. A later update must find the ship in ordinary space,
physics ready, stationary and within 3 m of the requested position.
Only then can the normal radar reader acquire the ship and start the
next movement lease.

The isolated Bazzite run used one native observer, a simulated provider
pose confirmation and recorded HVC samples. It replayed 189–345, then
346 in V, 1444 back in IV and the stationary 1793. The regular contact
used revision 2 with first sequence 1444. X4 confirmed retirement at
873.01, placement at 885.18 and direct acquisition at 885.21. No test
cue issued the warp or brake. The first independent position read matched
the requested destination. A subsequent synthetic 48 m flight on the
same actor moved 47.99248 m. The final position error was 7.52 mm and
the last five rates and displacements were zero. There were 236 sample
acknowledgements and no uncertain closure. The evidence is in
`.local/bazzite-hvc-radar-offer.5KmvkxJQ/runtime/.local/native-khi-lease/measured.json`.
This verifies the local native path on scripted input.

## Two pilots recover a moving contact on return, 15 December 2026

The private `be49056e` Linux LAN run used the GOG provider on Fedora and
two independent X4 processes on one Bazzite machine. KHI-630 joined
first. HVC-420 joined from a second confirmed save. Both clients
downloaded the offered bytes, observed the matching marker and kept
their original menu process. A marker and file hash alone do not prove
which file the engine opened. The launcher reports
`exact_loaded_file_proven=false`.

HVC flew the same IV to V and V to IV route as on 14 December using
stock autopilot and braking. KHI waited in IV. Each leg had its own
confirmed highway entrance, exit and change of sector.

| Observation | Outbound | Return |
|---|---|---|
| HVC source sequence across sectors | 228 to 229 | 623 to 624 |
| Capture gap | 3.366 s | 3.328 s |
| KHI observed by HVC | Serial 2, sample 1613 | Serial 4, sample 2287 |
| HVC observed by KHI | One lease retired in transit | Serial 6, first observation 628 |

KHI refused two offers for sample 201. Only the later visit, starting
at 624, qualified. The one placement for 627 was verified. The first
observation of 628 matched its captured position at a reported
4,230.59 m/s. It came 588 ms after the first capture back in IV and
75 ms after capture 628 on the shared Linux monotonic clock. No read
matched a source position in V, and no closure was uncertain. After
the initial brake the ships were 12.750 km apart. A new throttle and
brake input moved HVC 461.52 m. KHI recorded nine moving readbacks
during that manoeuvre. The last observed and reported positions agreed.
There were 122 logged readbacks on return, including stationary ones.

### Remaining distance error

For each KHI readback, interpolate between HVC captures bracketing the
read completion time in IV, at most 250 ms apart. This estimates the
pilot position when KHI actually read the ship. It differs from error
against the older sample or the playback target.

| Source motion at the associated sample | Matched reads | Median separation | Maximum |
|---|---:|---:|---:|
| Return above 1,000 m/s | 7 | 305.78 m | 518.97 m |
| Second manoeuvre above 1 m/s | 9 | 12.80 m | 38.09 m |

These are sparse measurements during one approach. They establish
reacquisition and continued movement. They cannot establish smoothness
or predict Windows or Internet behaviour.

### Last departure

KHI continued sending positions after HVC left. Both launchers exited
cleanly. Fedora recorded 4,267 acknowledgements, 22 verified pose writes
and both sector transfers. One inspection for 623 expired at 3.088 s.
The return transfer was verified at 635. After KHI left, the provider
paused and saved checkpoint `28abd51f`. Its marker and registry
transition passed. The saved position in IV was 0.094 m from the last
accepted position for HVC and identical for KHI.

Local evidence is under
`.local/bazzite-lan-round-trip-be49056e.CV3QGOZF/runtime/.local/pilots/`
(`roundtrip-evidence.sha256`, `measured-return.json`,
`contact-after-exit.json`) and `.local/fedora-roundtrip-be49056e.16jjMhID/`
(`verified-save.json`, `provider-evidence.sha256`).

### Isolated cold load of 28abd51f

The Fedora GOG provider subsequently loaded a copy in a new private
network namespace with no pilots. It stayed paused. The marker, registry
receipt (5,048 slots) and fresh initial inspection passed. Both Mission
Director and the UI reported the two original ships in IV. Maximum
distances from the saved coordinates were 0.87 mm for HVC and 0.13 mm
for KHI. Movement was verified only for HVC. This run did not exercise
a subsequent join or prove engine file I/O at the byte level. The
service exited cleanly. The evidence and checksums are in
`.local/fedora-roundtrip-cold-be49056e.VoY0pdee/`.

### Returning to the saved ship through the multiplayer menu

A new Fedora GOG provider on `be49056e` started from an isolated copy
of `28abd51f`. A single Bazzite pilot on `5dd308a1` used the Linux
player launcher with `--trial-menu-travel` and no scripted flight.
The offered checkpoint `75763722` preserved both HVC and KHI in IV at
their saved positions. The downloaded gzip matched the offer by SHA-256.
The process that displayed the menu observed the expected marker and
controlled HVC-420 at index 1073. Direct proof of which file X4 opened
remains unavailable.

| Observation | Result |
|---|---:|
| Waiting for world to ship list | 86.635 s |
| Seat check to first acknowledged capture | 31.653 s |
| Acknowledged captures in IV | 185 over 23.593 s |
| Available velocity readings | 184, all zero |
| First position relative to the last flight endpoint | 9.40 cm |
| Largest distance to the saved position | 0.477 mm |

The motion channel negotiated the visit boundary, flight trail, pilot
roster, radar contact and route reset. No other pilot joined this run.
This checks the launch options and admission path. The earlier paired
flight supplies the evidence for observing a moving ship. After returning
to the start menu and exiting, the client reported successful cleanup.
The server paused, confirmed checkpoint `e0d341c6` with both ships at
their original saved coordinates and shut down cleanly. All 22 position
checks passed within tolerance. No new position write was needed.

Private records include `verified-rejoin.json` and `pilot-evidence.sha256`
under `.local/bazzite-rejoin-28abd51f.F36ckhF3/` and `verified-rejoin.json`
under `.local/fedora-rejoin-be49056e.fkFTCJ7W/`.

## Detecting a return when the middle sector never reached the server

Neon's offline fixture at `3d632c0f` models a still-visible old contact
and a late local END. Its normal zone-crossing control fails on this
private revision because the fixture does not install the private
crossing adapter. The published fixture's jump distances do not establish
what a live travel client does. For a sector change the server actually
receives, the private route reset already renews the local view serial.

There is a separate reproducible loss before transmission. On `0a61722f`
the owned UDP source returned A at sequence 1. One drain of B at 2, A at
3 and A at 4 returned only 4, including its velocity. No gap was reported.
The server therefore had no evidence that the ship had left A.

The offline `coalesced_return_trial` requires explicit support on both
ends. When the pilot has an acknowledged pose in A and observes a later
entry back into A, the next sample can carry the last sequence outside A
and the first sequence back. The two numbers must fit strictly after the
last accepted sample and at or before the new one. The new baseline must
have no velocity or trail. The server invalidates the old route and any
in-progress position check. Only the newest pose enters the application
queue. No intermediate coordinates or destination are disclosed.

Two automated tests used real local UDP sockets and a pinned TLS gateway
with synthetic cockpit measurements. One consumed the intervening sector
in one drain. The other waited for a prior receipt while newer measurements
replaced one another. Each case produced one RESET_VIEW, no END and a new
local serial for the same pilot generation. The next velocity was accepted.
An ordinary GAP or an out-of-order datagram alone did not prove a visit.

### Internal menu and reconnect coverage

The experiment is off by default. To reproduce it with the development
Python entry points, add `--trial-coalesced-return` to a provider with
Company motion and to each private Linux or Windows pilot using
`--trial-menu-travel`. Ordinary travel remains unchanged without this
additional flag. The two sequence numbers come from the trusted pilot.
If the local reader never observed the other sector, a gap alone still
cannot establish a return.

A local TLS test dropped an established publisher connection and bound
the replacement to the same seat. After the new link acknowledged a
fresh sample, one receive pass collected a visit to a second sector and
the return to the first. The observer got exactly one view reset, kept
the pilot generation and received velocity again on the next sample.
No position from the intermediate sector reached the observer. The test
does not cover a visit made during the disconnect itself.

With the feature disabled on the provider, the pilot retried without
the extra capability and kept ordinary route resets. These tests used
simulated cockpit data, a local TLS gateway and both menu launch paths
under Linux. They leave native X4 travel, Windows play and internet
conditions unverified for this change.

### Returning when local datagrams go missing

The same opt-in now covers a gap between the Lua sampler and the pilot
process. Lua repeats the first measurement number of the current sector
visit on each local position. The sampler increments its sequence once
per successful measurement and retains it across a pause. For example,
given A1 A2 B3 A4 A5, the pilot can receive A2 and A5 alone. The field
on A5 is 4. Measurement 3 must have been outside A. A new visit to A
immediately after A2 would be inconsistent and is rejected.

This adds one separator and up to 16 digits to each local datagram.
The existing 512 and 576 byte limits and the TLS format are unchanged.
Only the first delivered pose of a new visit loses its rate. A pause,
a delayed older packet or a gap within the same visit supplies no such
evidence. If Lua never measures the intervening sector, this technique
cannot detect it.

Two recorded pilot 2 round trips had consecutive acknowledged samples
starting at sequence 2. An offline replay fed their poses and orientation
through the Lua encoder and the loopback UDP reader, discarding the
entire visit to sector 002 and the first packet back in sector 001.
The losses were injected. The original flights did not lose these packets.

| Recording | Rows | Dropped | First delivered back | Speed (m/s) | Return evidence |
| --- | ---: | ---: | ---: | ---: | --- |
| `48130086` | 1,792 | 1,099 | 1,445 | 4,821.43 | 1443, 1444 |
| `be49056e` | 1,061 | 396 | 625 | 4,743.01 | 623, 624 |

With the option disabled neither recording reported a return. With it
enabled each reported exactly one, retained orientation and resumed the
recorded velocity one sample later. The largest datagram was 370 bytes.
This tests local parsing, not the age of those samples at a live server.

Separate synthetic tests exercise a real Lua sampler across a pause and
two returns, both menu descriptors, and pinned TLS with and without a
previous receipt in flight. Both TLS cases reset the view once. Native
rendering and internet delivery with this option still need a live test.
