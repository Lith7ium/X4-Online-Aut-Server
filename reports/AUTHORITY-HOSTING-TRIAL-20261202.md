# GPU-free Linux operator trial, 2 December 2026

The private operator archive packages runtime commit `1f376d25`, the operator
entry point and guide, and a generated base-game Creative checkpoint with four
equipped Company Pulsars. The standard runtime archive SHA-256 is
`b71b2215f388d9f48887b9781dc8425854e7b8df0d44cdf343e01c2f38e8cb05`.
The portable fixture archive SHA-256 is
`2139fdb7ba217f8fb9cf8d8739be018c69c26c3474d8f8a86751a4a8c4143f47`.
The assembled upload is 14,480,968 bytes, SHA-256
`0b3dd0b59f7753da84506d24abbd09cbb14769dbe73a783393e382c2f9295693`.
The operator entry point and guide are kept in [tools/hosting_trial](../tools/hosting_trial).

## Test from the uploaded artifact's bytes

On Bazzite the archive was extracted into a fresh directory outside Git.
The operator supplied the pinned native X4 installation, authenticated Steam,
and a verified Fedora Xvfb binary on PATH. The bundled operator ran with
`start-smoke`, stock X4, a private display and one Mesa CPU Vulkan device.
X4 reported the expected load marker and pause, and passed the initial registry
inspection. The software-rendered game offered a marked checkpoint over its
private loopback endpoints.

The offer was available 65.556 seconds after the request. A local file client
downloaded and verified all 13,720,768 bytes and the saved marker in 70.376
seconds including the wait. The final paused checkpoint had SHA-256
`fb0fb3f4dd2d008c01b33387f065efe32ec1bc677514ee05a81f30cc2c4b04f3`.
Its ID was `checkpoint-6cb2a82d7380424eab6dfa61f7e8edc1`. The operator
exited with status 0, released its endpoints and processes, and preserved all
ten source fixture files. Read-only validation with the bundled selection code
chose that same checkpoint for a second run. Only the first native server
process was launched in this test.

The test used one server and a file client. It did not admit a game pilot.
The loaded native world reported its marker, and the download and final file
hashes were checked independently. The native supervisor's separate
`exact_loaded_file_proven` flag remains false. Deployment on the hosting
provider's machine, pilot admission there, and internet gameplay still need
their own measurements.

## Cold restart from the confirmed operator state

A second invocation of the shipped `start-smoke` used the same extracted
archive and selected the confirmed checkpoint from `run-000001`. The new
native X4 process (PID 118458) reported the previous checkpoint's marker,
paused during recovery, and returned 79 registry inspection responses.
The supervisor verified the initial registry.

The first file probe was interrupted before receiving an offer. A second
token-authenticated loopback probe downloaded 13,728,610 bytes and verified
the saved marker and SHA-256. The provider had created a new checkpoint,
`checkpoint-a64bc4c141474a7e9f7f20ae67bf1cf2`, with SHA-256
`196ca72de16ad85b97c3457644ef361881fb188ba2ecc4acb911577337bc8b6f`.
After clean shutdown, the download matched both `CURRENT` and `CONFIRMED`.
All 473 packaged file hashes, the original seed, and the previous confirmed
save and pointers matched their seals. No owned processes or endpoints remained.

The bundled selector chose the new checkpoint for `run-000003` in a
read-only check. No third native process was started. This run used the
private loopback smoke endpoint and admitted no pilots. It verifies
native marker and registry recovery. The supervisor's exact loaded-file
proof flag remained false. The private evidence JSON has SHA-256
`a08f355db1f2c470974e6d4f84bdf49b6605e37b27e434b5d8281f73316e04f1`.

## Development checks

The full Linux check at `a6b3e3cd` discovered 6,177 tests. It reported zero
assertion failures, zero errors and 28 skips. Two of those checks passed in
a targeted run after their existing local frame-runner manifest and the
resolved stock MD files were supplied. Across those runs 6,151 distinct tests
passed. Fourteen outstanding checks require Windows, eleven require additional
reference inputs and one requires the released lane tool. The strict check
still reports incomplete validation. The later operator package runtime
`1f376d25` received targeted checks and the fresh-archive smoke test above.

## Pinned TLS after recovery

A new native provider recovered a disposable copy of the second run's
confirmed checkpoint. Its stock launcher used a private IPv4 loopback TLS
listener. The file client from a separate matching pilot-package extraction
verified the certificate pin, authenticated and downloaded 13,740,471 bytes.
The new offer arrived after 65.373 seconds. Verification of its hash and
saved marker finished at 69.958 seconds. After graceful provider shutdown
the download matched both checkpoint pointers for
`checkpoint-6a49030e418b4b2dbbb5c443efb43d1d`, SHA-256
`de43dc87af96a04374896bce8598277a98083e9a2a05f2610e431fbde828ab1e`.
The previous source and the 473 packaged files retained their hashes.
This transfer exercised the checkpoint file service. There were zero pilot
admissions and no Windows or external-network participants.

## Native Linux pilot startup on the recovered world

Separate copies of the packaged runtime used the confirmed
`run-000002` source. The provider ran on CPU Vulkan and exposed only
pinned loopback TLS. The ordinary pilot launcher ran on a private,
cookie-authenticated Xwayland display with RADV. Its first connection
requested a ship absent from this catalogue and ended before client
X4 startup. The next connection selected BBS-493 (1077) from the
recovered catalogue and started one native X4 pilot.

The memory monitor conservatively requested SIGINT while the pilot was
waiting for its load receipt. Its rule triggered on two positive
full-memory PSI `avg10` samples two seconds apart. The samples were
0.36% and 0.29%, about 36 and 29 ms per ten seconds. The run-wide
minimum `MemAvailable` was 9,467,604 KiB (9.03 GiB), with 15,960,324 KiB
available when the monitor stopped. `SwapFree` increased by 1,235,944 KiB
across the monitoring interval. The monitored cgroup's low, high, max,
OOM and OOM-kill counters were zero before and after the run. The pilot
ended in `load_receipts` before admission. This interruption leaves
native admission unverified and does not establish insufficient RAM
or a game fault.

The provider had verified the recovered world's marker and registry. It
accepted two control connections and admitted zero pilots. It paused and
exited with status 0, with matching `CURRENT` and `CONFIRMED` pointers
for `checkpoint-bb7e37c5fead4184aa214a627685f3bb`. The source was unchanged
and both owned X4 processes were reaped. The private evidence JSON has
SHA-256 `4380da65ccbffd6a2ae9f2cb1a996981aa356cd48e9f6cc02507d277b2cf1c5b`.
The memory sample file has SHA-256
`205baacdbee12ba8479a0a3f8a23abd6f274e2904a2d1ce8718ebe08a386da18`.

## Native Linux pilot admitted after recovery

After correcting the memory monitor, a fresh CPU-Vulkan provider
recovered a sealed copy of `run-000002`. A new participant used the
ordinary Linux client from a separately extracted matching package.
The client ran on the private accelerated display and connected through
pinned loopback TLS. It downloaded the newly marked
`checkpoint-6a8955f442a54ee399dc4bb19c26d5d6`, verified the native load
marker and pause, and was admitted in control of BBS-493 (1077). The
provider confirmed resume. During the passive check the client received
75 movement acknowledgements, including 74 with velocity. The provider
received 76 samples. No gameplay input was sent.

The monitor now uses fresh cumulative full-stall time alongside declining
available memory and swap, and checks for new cgroup limit or OOM
events. The minimum `MemAvailable` was 13,153,176 KiB. No cgroup stop
event occurred and the monitor did not interrupt the pilot. The client
used its normal interactive time budget. It left normally and both
launchers exited with status 0 and no owned processes remaining.

The provider paused and confirmed the separate departure checkpoint
`checkpoint-ba4d4bb1c91b48e5ab7a365fbd4cec31` with SHA-256
`3ff218c75daa2cf09090902045a3abe62266f63f8b07109bd4d2b9c2f9f33eee`.
Both checkpoint pointers agreed, the saved marker passed verification,
and the sealed source was unchanged. This establishes one native Linux
admission to a recovered world on one host. The client's exact
loaded-file proof flag remained false. Same-pilot rejoin and internet
play were outside this test. The private evidence JSON has SHA-256
`b64651d1dfa805602f21c8c1a3f72918c9dd45669ca74f50084118fe054a47a7`.

## Flight position persisted across a cold start

A copy of the confirmed passive admission checkpoint
`checkpoint-ba4d4bb1c91b48e5ab7a365fbd4cec31` booted on a CPU-Vulkan
provider with Company ship positions enabled. One packaged Linux pilot
took the helm of BBS-493 (1077) through pinned loopback TLS. A guarded
0.30-second stock left strafe ran in its private authenticated display
and confirmed key release. BBS-493 moved 1.391 m in the negative X
direction and settled in `cluster_06_sector002_macro`.

After departure, the provider paused, independently checked its final
position through MD and UI, and confirmed
`checkpoint-8ed1acf1bf334b82b30314496d472f12`, SHA-256
`c4f8c82078929b48080bae9f4192a9e57b980c3a376f419528f6baa3524c4e5c`.
Direct inspection of the compressed save found the ship at the paused
MD position. That position was 0.234 mm from the last verified server
UI position and 5.625 mm from the pilot's final stopped sample.

A fresh provider opened that confirmed departure checkpoint. The ordinary
Linux client took control of BBS-493 again without further movement
input. In the same sector its acknowledged stationary position matched
the previous server UI readback and was 0.234 mm from the saved position.
The successor's confirmed departure save contained the same position,
in checkpoint `checkpoint-c3643c8753c04e1b8eb2db4920d1f029`, SHA-256
`7e55ea59c56f653132ca2509821ceb025284759d7da3bdccdd0f8b0e258cb7c7`.
Both provider and client processes exited cleanly in both legs and the
sealed sources matched. This verifies recovery of the same ship position
and sector on one host. It does not establish identity continuity for
the participant or gameplay across the internet. The private verified
result has SHA-256
`7bd31638bc4f4260e6729a22829cb575be2ed6a82a4761ba28068bc43ed094f7`.

## Two native pilots in different sectors

The frozen `1f376d25` runtime recovered a sealed copy of the confirmed
four-Pulsar test world. A CPU-Vulkan provider accepted two ordinary Linux
pilots over pinned loopback TLS. The pilots ran on separate authenticated
accelerated displays. One controlled BBS-493 (1077) in
`cluster_06_sector002_macro` and the other controlled the selectable
Company scout YWK-071 (1076) in `cluster_14_sector001_macro`.

Both pilots produced newly acknowledged native motion samples for over
five seconds in the same running window. After YWK-071 left and its
private launcher exited, BBS-493 captured six more samples that the
provider acknowledged in that window. The client totals were 129 for
BBS-493 and 39 for YWK-071. The provider received 169 samples.

Independent measurements before the third X4 process found at least
13,086,272 KiB available RAM and about 21.03 GB free VRAM. The first
pilot used 3,477,888 KiB RSS and about 2.10 GB additional VRAM. During
the run available RAM reached a minimum of 9,041,220 KiB. No OOM kill
occurred and the memory guard did not interrupt the test.

After the final pilot left, the provider paused, saved and exited cleanly.
The confirmed checkpoint `checkpoint-379336034bdd4b47b15097ecec81a742`
contained both ships in their respective sectors. Its SHA-256 is
`329dccd18f5b64881a5e324177050906c62b1337e66ab78a7847595772183e79`.
The original source seal matched and no owned processes remained.
This test establishes simultaneous native control and continued updates
after one pilot leaves. Both pilots stayed passive. Sector transit,
active gameplay, and remote hosting were outside this test. The private
verified result has SHA-256
`d24c85191821f199a7491249683957c8934b9179f90976ecbbd9644f8961857b`.

## Native cockpit playback with two Linux pilots

The frozen `1f376d25` operator and Linux pilot archives ran on one
Bazzite host over pinned loopback TLS. The CPU-Vulkan provider recovered
a sealed four-Pulsar checkpoint. Two ordinary native clients on separate
authenticated GPU displays controlled BBS-493 (1077) and XNA-002 (1080)
in `cluster_06_sector002_macro`, with continuous playback, native
velocity, flight trail and radar enabled.

Both cockpits confirmed their peer's registered local actor at
4,242.641 m separation. Stock accelerate and brake controls on the
private BBS-493 display moved the ship 209.869 m. The sender's
acknowledged peak was 82.121 m/s and its last samples showed 0 m/s.
The brake input went out at 71.044 m, with further travel while braking.
The ships finished 4,096.933 m apart.

XNA-002 logged 21 native radar-mode readbacks of BBS-493, all matched
by epoch, sector, generation and input sequence to acknowledged source
samples. The independent receiver position readings spanned 209.053 m.
Their maximum distance from the local playback target was 8.159 mm,
and receiver yaw, pitch and roll stayed at zero. The receiver finished
5.249 mm from the source's first near-stop sample and at the same
coordinates as its final zero-velocity samples. The native MD speed
readback logged 77.788 m/s during the run and 0 m/s at the end.
The log contains no dedicated velocity-stop event. Visual HUD contact
selection and 2–3 km visibility remain unverified.

The frozen client logs the first three native position readbacks, then
at most one every half second during regular playback. Its 21 lines do
not measure the number of frames drawn. Later development builds include
`pose_readbacks_since_log` and `max_pose_readback_gap_s` in the same
lines to expose intermediate position updates without logging each frame.
The gap measures time between verified pose writes on the receiver. A
stationary ship can spend time without needing any such write.

Both pilots left through their normal launchers. The provider paused
and confirmed `checkpoint-e3fc9125dfc240b8bca01476a4b1509e`, SHA-256
`30a0f220d2a4c0a4fdf2d805f8b7168398ecb22b911373e399bc267561b9cc69`.
Direct inspection of the compressed save found both ships in the same
sector and BBS-493 within 0.775 mm of its final acknowledged position.
The sealed source matched, all three launchers exited with status 0
and no owned processes remained. Available RAM stayed above 10,217,596
KiB, and no cgroup memory-limit or OOM event occurred.

An earlier stationary test confirmed mutual actor acquisition. Its
driver mistakenly required changing-position telemetry before allowing
movement. A cold retest also remained stationary because the revised
private driver referenced a removed variable. Both roles left normally.
The corrected driver was checked offline against retained native
contacts with modeled dispatch, settlement and ordered departure before
the moving test. The private verified moving result has SHA-256
`d3f3831d13411d86938d44670ecf4ca592674160c13bdd674e60ff0196e9d41b`.

## Stock travel input with two Linux pilots

The frozen `1f376d25` provider and two ordinary Linux pilots recovered
the same sealed initial checkpoint in separate private displays over
pinned loopback TLS. A survey of the saved world found an idle ship
3 km straight ahead of BBS-493. The pilot used ordinary steering to
point along the clear negative-X lane before sending the stock travel
key chord.

On the first run XNA-002 measured receiver yaw at −16.17°, −37.41°,
−63.23° and −83.06° during BBS-493's turn. The final receiver heading
was −91.56° and matched sender sequence 353. Pitch and roll stayed at
zero. Neither pilot assessed screen smoothness. The private observer
record has SHA-256 `d3896323d730c8b14f8009e4cc2f206588711e495e1d15ce7372197572474927`.

In the first run the private driver received a stationary sample
1.543 s after its capture and immediately requested braking. Subsequent
source samples reached 68.752 m/s and settled after 221.940 m of travel.
Separation increased from 4,242.641 to 4,406.431 m. XNA-002 produced
24 radar-mode native receiver readbacks matched to acknowledged source
samples. Its logged native velocity commands read back up to 61.571
m/s during braking. Its final native position matched the source's
final stationary position. The private verified result has SHA-256
`f0b34d919c36056ad01af8a2253f031c0a49470cf6a008c3b4a64f9950280c3b`.

Before the second run, replay of the retained timestamps verified that
the private driver would discard the pre-key sample and wait for a
fresh one. Both pilots took control again. The pilot's last fine
steering pulse changed the acknowledged heading by 0.002865 radians,
below the private driver's 0.008-radian progress threshold. The driver
stopped at −85.989° without dispatching the travel chord. The receiver
recorded 18 native orientation reads. Four linked to the retained
sender witness, which omitted samples serviced during X11 input. The
final receiver yaw and the final sender yaw differed by less than
0.000001 radian. The private verified result has SHA-256
`ef4e5289b1132eda9e0527d848555069f3655861d32b0b72c7306738a4f6f513`.

Both providers paused and confirmed new saves. The first save
(`checkpoint-6d186cd8f7e64f3b9841619b7b68f21a`) recorded the final
position of BBS-493. In the second save
(`checkpoint-83a79535fb0242fb8efe13087725f55e`), its position was
unchanged. Neither save recorded a BBS-493 rotation offset. The
default +Z launch ray in the second save intersects EST-929 at 3 km.
The actual second-run heading gives at least 2,992.651 m clearance
from other surveyed saved object centers over 12 km. The projected
observer separation at that endpoint is 15,125.708 m. This clearance
is based on the saved positions. Both source seals matched and all
owned processes were cleaned up. The second pilot launcher recorded
the steering guard failure after successful native admission.

### Travel with a measured clearance check

The next run allowed travel when the actual hull heading cleared
surveyed saved objects. The pilot reached a heading of −1.154022
radians in four ordinary steering pulses. The resulting 12 km ray
cleared the nearest saved object center by 2,743 m. The client then
issued the stock travel chord. BBS-493 reached 1,033.952 m/s,
requested travel off and braking after 6,212.120 m, and settled at
0 m/s after 8,909.362 m. Separation from XNA-002 grew from 4,242.641
to 11,163.210 m. The measured flight stayed below the 2,500 m/s
native velocity transition.

XNA-002 logged 67 native radar-mode position reads, of which 44
linked by source identity and sequence to the retained sender samples.
The private sender witness omitted some samples serviced during X11
input. The receiver's direct MD speed readbacks reached 1,024.439 m/s
and later fell to 0.313 m/s. Its final native position and heading
matched the source exactly. A generic `playback_failed` and
`track_stopped` appeared as the observer was leaving, at the same
engine timestamp as its final readback.

The receiver's median, 95th-percentile, and maximum position error
against its local playback target after the travel chord were 0.033,
0.201 and 1.361 m across 52 reads. Against the interpolated source
position at the time of each receiver read, the same statistics
were 62.866, 206.870 and 250.684 m across 44 time-bracketed reads.
The latter comparison includes playback lag. The input-reference
age had a median of 0.365 s and a 95th percentile of 0.554 s across
42 linked post-key reads. After the braking trigger, the 19
time-bracketed comparisons had a median difference of 0 m, a 95th
percentile of 7.281 m and a maximum of 37.185 m. The private
verified distributions have SHA-256
`86272dc01b1aea4bcfd45e4aab488e02ea746fa0a65596d6eaaf795630bf7455`.

The provider paused and confirmed
`checkpoint-26136d25a3b14ea9a0d05642191d0634`, SHA-256
`d9f5d398c9320147926b3fab080b49a43e614bf22c3f9316283dbfaf419b4986`.
The saved BBS-493 position was 0.424 mm from the settled sender
position. The inspected save has no rotation at the BBS-493 hull
or its zone offset. Nested rotations in the two earlier saves
belong to attached equipment, and XNA-002 has a direct nonzero
hull rotation in the same format. A cold read of the resumed hull
orientation was outside this test. The sealed source matched and all
three launchers exited without owned processes remaining.

## Check a prospective hosting account

The companion `tools/hosting_trial/check-host.py` ran against the extracted
operator archive on Bazzite with an empty environment except for a minimal
PATH, a nonexistent HOME and the C locale. Python ran in isolated mode with
site packages disabled. The check compiled the packaged C network module and
verified private X11, Bubblewrap and CPU-only Mesa Vulkan without starting
Steam or X4. Removing Xvfb from PATH reported the missing tool and exited 1.
The companion is available alongside the sealed upload archive.

## Loopback participant poll timing

At `28c7b6fb`, the actual `ExperimentalTCPParticipantClient.poll` ran on
one receiver thread with separate IPv4 loopback TCP connections for
control and synthetic movement. The 100 ms timer case passed no wake
reader, preserving the control-only wait from `756dcaeb`. Three rotated
runs per mode each used one second of idle time and 105 frames at the
same repeating gap schedule (13, 39, 19, 53, 17, 26, 47 ms).

| Poll mode | Motion samples | Median (ms) | p95 (ms) | p99 (ms) | Idle loops/s | Idle CPU (ms/s) | Active loops/s | Active CPU (ms/s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 ms timer | 315 | 48.063 | 94.376 | 97.908 | 9.97 | 0.335 | 10.90 | 0.566 |
| 100 ms with movement wake | 315 | 0.065 | 0.947 | 2.516 | 9.94 | 0.348 | 32.92 | 1.433 |
| 10 ms timer | 315 | 4.591 | 9.937 | 10.517 | 96.62 | 1.533 | 98.58 | 2.563 |

Latency is monotonic time from immediately before the actual `sendall`
call to the receiver extracting the complete frame after poll. The send
timestamp is taken after the paced sleep, so delay before the actual
send is excluded. CPU is receiver-thread `thread_time_ns()` divided by
phase wall time. CPU and loop rates are medians across the three runs.
All 18 pause and resume receipts were confirmed by the stub controller
at TCP round trips of 0.12–1.12 ms. X4, live Company frame processing,
TLS and cockpit rendering were outside this measurement.

To reproduce, use the retained private `poll-wake-ab/bench.py` with
`python3 -B bench.py /path/to/checkout-28c7b6fb /path/to/results-tcp.json`.
The original private raw `results-tcp.json` has SHA-256
`6eef8e9aff50c79ea9f0d18774774400aefaed373862b47a3a03d8228caa05d3`.

## Motion wake with native Linux pilots

One frozen `1f376d25` CPU-Vulkan provider and two ordinary Linux
clients from `83c0d1fe` ran on Bazzite over pinned loopback TLS.
BBS-493 used the trial's real active-player loop in one admission,
alternating four eight-second blocks in each traffic condition.
The solo order was timer, wake, wake, timer. The paired order was
wake, timer, timer, wake, with XNA-002 on the regular timer throughout.
The first and last 0.5 s of each block were excluded. Both ships stayed
stationary and continued publishing ordinary Company samples. The solo
phase therefore still had acknowledgments. Each traffic condition
retained one server running window across both arms.

| Traffic and measure | 100 ms timer | Motion wake |
| --- | ---: | ---: |
| Solo own capture to ACK, median / p95 | 200.3 / 230.7 ms | 158.2 / 223.4 ms |
| Solo Python worker CPU | 105.4 ms/s | 107.1 ms/s |
| Paired own capture to ACK, median / p95 | 174.8 / 287.2 ms | 152.7 / 214.4 ms |
| Paired own frame construction to ACK, median / p95 | 100.6 / 227.0 ms | 83.5 / 125.9 ms |
| Paired remote capture to snapshot, median / p95 | 303.3 / 397.6 ms | 241.1 / 329.2 ms |
| Paired control wait wall time, median | 100.3 ms | 74.1 ms |
| Paired Python worker CPU | 181.8 ms/s | 211.0 ms/s |
| Paired worker iterations per second | 7.11 | 11.34 |

The two paired wake blocks had remote snapshot medians of 247.8 and
238.2 ms. The timer block medians were 303.1 and 303.3 ms. Across
both blocks per arm there were 77 timer and 88 wake snapshots, and
91 timer and 102 wake acknowledgments. Paired wake used 29.2 ms
more Python worker CPU per wall second, about 2.9 percentage points
of one logical core. Thread CPU covers the loop's control and
movement work and the measurement hooks. It excludes both games,
the provider, and other client threads.

Capture and receipt times share Linux `CLOCK_MONOTONIC`. Receipt
is the Python dispatch of a decoded frame that the existing motion
client accepts. Frame construction is recorded before send. The
capture intervals include the native source, provider and transfer.
The measured control-wait duration does not measure TCP readiness
to frame dispatch. Cockpit rendering, internet performance, Windows
and higher-speed flight remain outside this test.

The private raw result has SHA-256
`be9931fe6eb84ea81f39bf6dd4fd5380427aa61d7138c350d920849104a4d0e2`.
The verified summary has SHA-256
`823304ad7555b0d1da99eefc50276da207ba68d8d18de9af1f03f62029d34d14`.

Both pilots left normally. The provider paused and confirmed
`checkpoint-41a46ee2aa534f2998e81178c97b721b`, SHA-256
`e05c1dbc3aeef20896498ceb679092ac20d700b027c99b761e854b51407116a8`.
The original source seal matched. All three native launchers finished
with no owned processes remaining.

## Stock yaw input during native travel

Two native Linux pilots joined the frozen `1f376d25` runtime over TLS
loopback on one host. Both saw the other registered ship in the same sector.
Pilot 1077 controlled BBS-493. Pilot 1080 passively observed it in radar
slot `cockpit3`. One ordinary yaw pulse was issued during stock travel.
The source recorded a 2.280° turn from −62.499° at 137.685 m/s (sequence
210) to −64.780° at 320.153 m/s (225). A source-freshness guard requested
the ordinary brake. The ship settled after 1,405.678 m.

Twenty-two receiver pose reads matched an archived sender sample by
sequence, epoch, generation, sector and capture time. The table uses the
shared host monotonic clock for capture, Python receipt and native pose
read. The final two rows match the source's settled heading while the
ship was still moving. The velocity column is a prior MD acknowledgement
credited by playback alongside the native pose read.

| Sequence | Capture to receipt | Receipt to native pose | Native yaw | Received speed | Credited native speed |
| --- | ---: | ---: | ---: | ---: | ---: |
| 208, before yaw | 222.7 ms | 205.7 ms | −62.499° | 98.566 m/s | 98.105 m/s |
| 244, after yaw | 158.5 ms | 121.5 ms | −64.780° | 166.465 m/s | 165.596 m/s |
| 248, after yaw | 216.8 ms | 88.1 ms | −64.780° | 101.694 m/s | 101.207 m/s |

The receiver also logged the transition at sequence 221 at −64.763° native
yaw. Its received velocity was 301.559 m/s on a −63.250° horizontal course,
and playback credited an earlier 290.059 m/s acknowledgement on a
−62.506° course. The sender-side watcher did not archive this sequence
while the input worker ran. The receiver row confirms a changing heading
with movement, while the independent matches bracket the turn. The
records do not resolve instantaneous velocity error through the turn or
performance on separate hosts.

An earlier watchdog expired during the first pilot's native startup. An
admission-only retry then exposed that the orchestration had omitted the
pre-pilot resource baseline. The measured run used separate 215 s
readiness windows and captured RAM/VRAM before starting either pilot.
The provider admitted both pilots and paused at checkpoint
`checkpoint-d2a7226c8f6f4bc692f522d7b748e6de`; its save SHA-256 is
`213ff56266cf1ff64e3cbf0508563f03d97917a985e203c1c9d24bcb6f457a49`.
Both pilots and the provider exited and the source seals matched.

The private evidence archive (`moving-turn-evidence.tar.gz`) has SHA-256
`bf64298f6bcb28bb11ba9a993fafb47548aafdfd0a5e636ed060be7a6e01d678`.
The frozen runtime source archive has SHA-256
`b71b2215f388d9f48887b9781dc8425854e7b8df0d44cdf343e01c2f38e8cb05`.

### Time spent preparing the join

During the first startup attempt on the frozen runtime, 83.23 s elapsed
between allowing the Linux pilot to join and creation of its download
directory. This included saving the world, publishing and verifying the
checkpoint, preparing the offer and choosing the ship. The completed
14,981,209-byte download appeared 96 ms after the directory was created
on loopback. Later, 16.32 s elapsed between staging the client seat
barrier and staging the registry module that follows the local save
check. The running game had reached its first engine log only 4.66 s
before the test harness cancelled that attempt.

The development registry reader at `dc81f963` limits each of its three
passes to callbacks for the relevant XML section. Each pass still reads
and validates the entire compressed save. A read-only comparison on the
same 14,981,209-byte sealed checkpoint returned identical registry data
in all eight runs. With a warm filesystem cache the median time per
registry check fell from 9.42 to 7.94 s. With an advisory request to
evict cached pages it fell from 12.36 to 11.17 s. Actual disk cache
residency was not measured. These are isolated registry-check timings.
A complete client join on the updated reader is still unmeasured.

The private comparison result has SHA-256
`0114f1a629f8d6e24e03995c6fba407fee488ff9c4f1e4309fe0f2f83cee2f2e`.

## Integrated Linux checks for the next internal test

The strict runner at `dc81f963` reported 6,202 entries in 1,091.747 s.
Of these, 6,171 passed, three entries had import errors, and 28 were
skipped. It exited 1. Its Python environment lacked dependencies for
the pair-tool module and two PE checks. It also skipped two checks
that require cryptography.

A targeted run with the existing development dependencies executed the
six tests hidden by the pair-tool import error, both PE checks, and
both cryptography checks. All ten passed. Across the two runs 6,181
distinct tests passed. Fourteen Windows checks, eleven needing extra
reference files, and one needing the released lane tool remain open.
This verification used the stock test runner and did not launch X4.

The strict log SHA-256 is
`bbbdbc8482fd7dfb1d747268dbd09d6f20c04a5c1319f378fefb3e4d55a28b96`.
The targeted recovery log SHA-256 is
`5d95bf6da930066eff29941e10fefe091f013a361e42aab98feb0a4872b10533`.

## Cold heading at the first controlled-seat samples

The frozen `1f376d25` Linux provider opened an isolated copy of the
8.909 km travel departure checkpoint `checkpoint-26136d25a3b14ea9a0d05642191d0634`.
The original and donor-copy save SHA-256 remained
`d9f5d398c9320147926b3fab080b49a43e614bf22c3f9316283dbfaf419b4986`.
One ordinary native pilot joined BBS-493 (1077) through pinned loopback
TLS. The provider offered `checkpoint-9bd9537426994d0f87c7ae1b295b683c`.
Its saved, downloaded and staged files matched SHA-256
`3f7af1f64b4aff3109c51b67697fc8caa14db3593b5979359f62536033444a96`.
The pilot recorded the load request and marker and was admitted in
control of 1077. The exact-loaded-file proof flag remained false.

The first retained acknowledged native V4 pose (sequence 3) and the
fresh stationary pose (sequence 4, 0 m/s) both reported **0° yaw**.
The previous flight's settled native yaw was **−66.121°** (sequence 357).
The signed shortest angular difference was **+66.121°**. Both cold
poses were at `[11853.28515625, 100000, 2106.62890625]` m in
`cluster_06_sector002_macro`, only 0.488 mm from the previous source
position, along negative Z.

The ordinary motion publisher read the native controlled ship pose.
The test issued no keys and enabled neither the pilot-side playback
nor the provider-side pose application. These are post-seat observations.
They establish a heading difference on cold admission with the position
retained. They do not identify whether serialization, restore or seat
activation changed the heading, or establish the pre-seat yaw.

The provider paused and saved `checkpoint-9bb9e4896c7e457c970fd106216c6e05`
with SHA-256 `7b51f4e8b22ee07bf484e2a8158633f7df15d00738f4d00c12febbc4c03bab14`.
Both launchers cleaned up successfully. The private verified observation
digest is `fd7bbfed8746d050c1bf5021a95e02a734610bd00278a40bb1107e3af73eaa84`.

## Native package admission on dc81f963

On Bazzite, the freshly extracted Linux operator and pilot archives used
the authenticated native Steam X4 build pinned by the kit. The package's
`check-host.py --game` verified private X11, Bubblewrap, CPU-only Vulkan
and the game pin. The packaged operator ran `start-network --flight-and-combat`
with its listener bound to loopback and restored the bundled four-fighter
seed. A fresh invitation advertised a numeric alias confirmed to resolve
locally to 127.0.0.1. The separate Linux archive's
`tools/run_authority_pilot.py --flight-and-combat` joined BBS-493 (1077)
in a private Xwayland display. The harness isolated the display and
launcher lock and sent SIGINT after admission. Both package entry points
ran their shipped code. The first setup attempt ended before pilot
admission because the test sandbox mounted the outer launcher lock
read-only. A fresh attempt mounted a private writable lock directory.

The provider observed native load and pause, admitted one pilot and
confirmed resume. The pilot confirmed its load marker and controlled
seat. The offered checkpoint, download and staged file shared SHA-256
`876394b8f971075315e50b5e8ecd9a4750e61af44a81768ac0ccfb50ac0b7042`.
The exact-loaded-file proof flag remained false. The passive pilot
acknowledged 44 V4 motion samples, including 43 with native rates. Its
last rate was zero. One confirmed cockpit health read matched the
provider at 2,366 shield HP and 3,600 hull HP. Gun capture armed.
No flight or weapons input was issued.

The pilot left normally. The operator paused and confirmed
`checkpoint-141937bf76774365ad805bf78122170e` with save SHA-256
`298f7fd3d2241422d455dc8e81e0afacea019f7a1e0a0d14dad9de443321a612`.
Both launchers exited successfully, the X4 lock cleared and the package
seals verified. The private pilot result SHA-256 is
`e3707071d94e0ea111ba78e48eed9bcd27b5def85f4409de5666953c2270b4df`.
The provider result SHA-256 is
`3f1cd04f76c6b50b58c9d0a017456843ced73b149a6db4c3702bbc664e4a567d`.
This verifies one same-host native Linux admission using the new
archives. Remote hosting, Windows and combat remain outside this run.

## Stock travel across the 2,500 m/s auxiliary velocity limit

Two ordinary Linux pilots ran the exact `7fbc31ba` runtime over pinned TLS
loopback on Bazzite, with the flight-trail trial enabled. The provider
recovered the sealed 8.909 km departure checkpoint `checkpoint-26136d25a3b14ea9a0d05642191d0634`.
BBS-493 (1077) used stock steering, travel and braking. XNA-002 (1080)
remained stationary. The surveyed 70 km ray had 4.93 km of clearance from
the nearest saved object center at the actual 57.15° heading. The regular
2,500 m/s auxiliary native velocity limit was in use.

At sequence 521 the source reported a native pose-derived rate of
2,558.429 m/s, 29.608 km from departure and 21.592 km from the observer.
The source requested braking at 31.500 km and settled at 38.222 km, with
29.914 km still separating the pilots. The receiver stayed on radar in one
binding segment through the crossing.

| Exact source sequence | Source rate | Credited native receiver rate | Capture to native pose read |
| --- | ---: | ---: | ---: |
| 516 | 2,424.310 m/s | 2,415.230 m/s | 495.89 ms |
| 521 | 2,558.429 m/s | — | 353.16 ms |
| 525 | 2,507.820 m/s | — | 350.63 ms |

The receiver confirmed four native STOPs at local X4 game ages 217.94,
218.37, 219.17 and 219.72. Each settled at 0 m/s. The reported displacement
from the pre-dispatch position to the settled anchor was 69.630, 109.136,
134.407 and 87.945 m, respectively. These events bracket the observed
limit transition. They do not assign an individual STOP to a particular
source sequence or establish which part of the controller's velocity
calculation caused each one. The receiver's native position advanced
1,317.452 m in 520.869 ms between exact reads 521 and 525. This is
displacement across pose updates, separate from the native velocity
acknowledgements. Native SET acknowledgements resumed during braking.

The receiver log contained 106 sampled pose reads, 78 of which matched the
sender witness by identity, sequence and capture time. The final cadence
summary counted 271 distinct applied input sequences and 270 intervals.
The median and p95 bucket upper bounds were 200 and 500 ms, with a
2,237.501 ms measured maximum. Of 1,569 repeated-source reads, 1,253
advanced the native pose by more than 1 mm. This is apply cadence measured
on the receiver's monotonic clock.

The provider used Mesa software Vulkan. During travel and braking,
18 two-second process samples measured only the owned provider X4 PID.
Median CPU use was 1,110.13% of one logical CPU and median RSS was 7.048 GB.
The process aggregate gives no per-thread breakdown, and the provider
records lack paired native game-time and host-clock observations for a
simulation-to-wall ratio over this interval.
Two setup attempts ended before flight. An older builder omitted the
radar resolver and action XML from the first package. The second stopped
after admission because the private witness lacked the current poll
keyword. The flight used the revision's own builder and a checked witness.

The provider paused and confirmed `checkpoint-2cc65e247daa4e0997aa0047a216d11e`.
An independent XML read placed BBS-493 at
`[43963.082, 100000, 22839.715]` m in `cluster_06_sector002_macro`,
0.159 mm from the settled source. The sealed donor matched and all three
processes exited without a leftover X4 lock.

| Private evidence | SHA-256 |
| --- | --- |
| Runtime source archive | `abc5c87c8b67da0731f13ccc679f897ec3af2adf3ac7a459db436498f102b6b9` |
| Source receipts | `4ea77eb883836cf0ec05ffecf3ede0a2374a3879eb63625401242bd75d874ecf` |
| Receiver receipt joins | `74d301de78737d564716a12539330bb71f89c1d10832a8fe8e4b45dbe0d660ba` |
| Provider X4 resource samples | `2e98ba4ab9fd0709601d9f1cf241c471f3b7744807501e5b18917bcd8692f055` |
| Confirmed save | `3a022f5d239198472c17ce24a175c83f5f315bd85b371405d5aebf4224fb216f` |

## Provider CPU thread attribution during the 5,000 m/s trial

The follow-up stock flight ran on an AMD Ryzen 7 7800X3D with eight
physical cores and sixteen logical CPUs. Provider X4 was allowed on
logical CPUs 0–15. The visible cgroup v2 hierarchy had no finite CPU
quota. Passive `/proc` sampling checked the provider PID's start identity
and matched each thread by TID and birth ticks. The measurement uses
14 complete intervals of roughly 2.5 seconds, totalling 35.036 seconds
between the pilot's stock travel release and settled capture.

| Provider X4 CPU, in logical CPU equivalents | Minimum | Median | Maximum |
| --- | ---: | ---: | ---: |
| Whole process | 10.323 | 11.122 | 11.266 |
| Sixteen threads named `llvmpipe-N` combined | 9.975 | 10.825 | 11.002 |
| Hottest individual thread in each interval | 0.675 | 0.735 | 0.771 |

The thread deltas summed to the same aggregate ticks as the process.
The named llvmpipe threads accounted for 97.10% of those ticks and
included the hottest thread in every interval. `Main()` averaged 0.127
logical CPU and all other labels together, excluding llvmpipe, averaged
0.319. Names identify the observed threads. This does not measure work
inside those threads or isolate the cost of the simulation. The run
did not retain paired provider game-time and host-clock observations,
so neither a simulation-to-wall ratio nor viability on Silver or Milan
hosting hardware follows from this measurement.

The private raw samples have SHA-256
`cb6875504355abd20adb475fff3cd6a3ded668067863e268276a3882b7b21901`.
The derived summary has SHA-256
`8d78fdaa6d43879a87e54ebc9533c2255a78fed91b31dec65cca378a26a2958f`.

## Sole-provider simulation time with software Vulkan

The in-tree `740f9ad3` provider ran as the only native X4 process on
Bazzite in each arm. Both arms restored independent copies of the sealed
base-game four-fighter checkpoint `checkpoint-4184bc8dbb414f188d96b7e7caf08918`
with save SHA-256
`88f9f8ffba964a1da47761dac1a1ddd6e319ecd0d3d3d5b5afca813bc76d1f19`.
One synthetic pilot used ordinary pinned TLS loopback admission, verified
the save offer and held the world unpaused for 57 seconds. Its client
load and control acknowledgements were simulated.

Both arms used the same private CPU-only Mesa Vulkan launch. The second
added only `LP_NUM_THREADS=4` inside the provider namespace. It showed
exactly `llvmpipe-0` through `llvmpipe-3` in all reported resource
samples. The baseline worker count was not recorded. Neither arm imposed
a CPU quota or affinity restriction. [Mesa environment variables](https://docs.mesa3d.org/envvars.html#envvar-LP_NUM_THREADS)

| Measured while the synthetic pilot was active | Mesa default | Four LLVMpipe workers |
| --- | ---: | ---: |
| Native simulation / host-monotonic span | 51.934498 / 51.935727 s | 50.809700 / 50.805048 s |
| Simulation seconds per host second, endpoints | 0.999976 | 1.000092 |
| Simulation / host ratio across ten intervals | 0.998498–1.001441 | 0.998320–1.002994 |
| Median sole-X4 CPU, logical CPU equivalents | 13.256 | 3.913 |
| Median sole-X4 RSS | 6.499 GB | 6.625 GB |

Each clock span contains 11 paired native game and host-monotonic
samples at intervals of about five seconds in one uninterrupted
segment. Each resource column uses 25 two-second process samples
fully inside those clock endpoints. The four-worker arm used 70.5%
less median X4 CPU while both passive runs advanced in real time.
This workload establishes neither remote hosting capacity nor
performance under active multiplayer load.

Both providers paused and saved, then exited with matching CURRENT and
CONFIRMED pointers. The source seals and the new saves' native markers
verified. All owned native processes and the global X4 lock cleared.

| Arm | Confirmed checkpoint | Save SHA-256 | Verified timing SHA-256 |
| --- | --- | --- | --- |
| Mesa default | `checkpoint-0897af82853b40de824e7002c4219585` | `441916114c7478998d7b4db8f7534d50d2c49278b5c5fad9740969672d701993` | `ee5dfb4a42cadfd060ea0c671fb7d5298535494a223fee3af4eec9d501f3400d` |
| Four workers | `checkpoint-29e4a41c793d4f98b2b7006aad463eca` | `f50f927f7cef02a84f5d4ee7726cee2022f1517f7e3a75c2ac08de3570db7dbe` | `de59bec0bba1395338a9336477f3fbceada1150d6c2de90c2057563ebdcf5d55` |

The private launch-option audit has SHA-256
`0a739165ed814caad7f7e6b09f16c5dd4b46da3d332460f7be25b4ec6483d9a1`.

## Upload archive with the four-worker option

The private Linux operator archive at `cf16ece1` is 14,451,688 bytes.
Its SHA-256 is `8e8a1e58f88623c87fa71fdff942ca41d28e4a5e695bcf2506e9bca8d13b98d1`.
A clean extraction on Bazzite passed its manifest and game preflight.
The packaged `run-operator.py start-smoke` launched the licensed native
Steam X4 using `--trial-llvmpipe-four-workers --provider-time-witness`.
The sole X4 process had four named LLVMpipe workers in three samples
spanning four seconds. The empty world stayed paused. The operator exited
with status zero, retained the verified seed and released its listener
and X4 lock. The preceding unpaused experiments supplied the clock and
resource measurements. The private smoke worker evidence SHA-256 is
`2310541cba5788de05f6ad41a2c11f4eeb984d1f9c9ec14220641b54c3fc2f3c`.

The motion, combat, trade, undock and two admission message modules were
byte-identical in the operator archive and both frozen `dc81f963` pilot
archives. In a separate pinned TLS loopback fixture, a process importing
the frozen Linux sender submitted a modeled direct Bolt contact and one
48-hit compact report to the packaged operator service in a second
process. The service returned all 49 ordered receipts. That fixture used
an in-memory damage model. Windows gameplay and installation on a rented
host remain open.

### Public Steam update and the frozen CPU trial

On 2 December 2026 at 18:37:42 UTC, the local Steam manifest recorded
installation of build `27093066` on the public branch. The installed
native ELF SHA-256 was
`f7e9f8f2035506d64fcefa535a72424a32cfeeb9078f529d7affe118c36e97df`,
while `version.dat` still reported `900`. The shipped `cf16ece1`
archive requires the executable from Steam build `23660954`.

From the extracted archive, `check-host.py --identify-x4` reported the
new fingerprint without launching X4. The archive's ordinary provider
`--preflight` returned exit 1 with
`Provider preflight failed: pinned Linux X4 installation required`,
before creating the requested run directory. The private fingerprint
and refusal logs have SHA-256
`efd97054b685cb2d143e5f7af326377ba0070633e41c5cded6cfaedf8f35661d`
and `23a43181cf40f315ed86cb999daca4efcafd90058d3bd2bb9d84512a21b8e81e`.
The original archive and measured results are preserved. Compatibility
for the new executable and a managed 4Netplayers smoke run remain
pending.

A separate isolated stock X4 9.00 (634655) started with Mesa llvmpipe
and an empty extensions directory. Its ordinary Continue Game menu
loaded a copy of the exact bundled trial checkpoint from build 611726.
X4 logged both load passes, displayed the first-person world and HUD,
paused from the regular game menu and exited through that menu with
status 0. Both save copies retained SHA-256
`88f9f8ffba964a1da47761dac1a1ddd6e319ecd0d3d3d5b5afca813bc76d1f19`.
The engine logged an internal Gravidar error during loading. This trial
verified stock loading and menu control. Authority recovery, radar and
the four-ship session need their own tests on this build.

On a second copy, a minimal Mission Director observer read the saved
marker and registry state during `event_game_loaded`. Its two state
declarations contained no actions. After the second load pass X4
reported the marker `d5a59535e91ef83af8e84a3de7f3cbc6` and the last
issued ship index `5055`. Both matched an independent XML read of the
bundled save. This confirms these two persisted fields on build 634655.
The issued index does not establish how many ships are available or
whether every registry entry still refers to the expected ship. The
stock scripts later logged a discarded NPC placement request at game
age 6.79 s. The world was visible and the regular exit returned status 0.

The base-game weapon data also retained the profiles assumed by the
combat observer. The effective Bolt Repeater Mk2 projectile has 26
general damage and a 1.3 s lifetime. The S Pulse Laser Mk1 projectile
has 36 general damage and a 0.7 s lifetime. Both have a single hit.
The four weapon and projectile XML paths occurred in catalogs 01 and 05.
All eight entries matched their catalog digests. The 08 macro index
resolved to the same paths and no later root catalog replaced catalog
05's definitions. This data check leaves live hit reporting on build
`27093066` open.

The new Linux X4 executable imports all 17 Lua C API symbols used by
the kit's UDP module. Its dynamic dependency names `libluajit-5.1.so.2`
and its library path is `lib`. The shipped library exports all 17.
A standalone C host linked to this library loaded the module compiled
from the extracted `cf16ece1` kit through Lua's real `package.loadlib`.
The process mappings during the exchange identified the installed game
library with SHA-256
`98ab8eac99f2a87c647eb1f48063d0c4b9a62216d462401bf5c377fbb35d38cb`.

The included source matched the development tree (`net.c` SHA-256
`143185e4e0ef5e32aca4b000814b420ea71c374faa6dc3a193dcc3ca2e813191`).
The module sent a loopback readiness message, discarded empty and
oversized incoming datagrams, delivered the ordinary datagram, and
closed its socket. The standalone host exited 0. This verifies the
library and local UDP exchange outside the game. The in-game UI module
load, provider handshake and recovery still require a matching provider
run. The private result JSON had SHA-256
`118504f37102c28a9ea02ebd92d77603712e295fd2d0b8f3dcb1fddb962e2f0c`.

### Can a base-game pilot load the offered world?

Two save copies were listed side by side in an isolated Linux start menu
on Steam build `27093066` (9.00, 634655). Both had been saved as
modified on 9.00 build 611726. The four-fighter seed had no required
patches. The other was a historical seven-DLC world with compressed
SHA-256 `234bb7812963863061dc2df91f7829b18cb56fb9bb163016490bb095b11d86bd`.
X4 listed both filenames. Only the second had `invalidpatches`, with seven
required extensions. The old load adapter reported both slots available.

On a fresh run, the current pilot load scripts received the seven-DLC
world in their configured slot and emitted exactly one
`refused|checkpoint_extensions_unavailable` record before any load request.
The same adapter reported the four-fighter slot available in that menu.
Both Python receipt readers recognized the specific refusal in the real
client log, SHA-256
`b30fc7c459e1fb74b3069f1024784422ec8b4237875e479f2740dc3d2ecbe6d6`.
Both input and staged save hashes matched after regular exit. The pilot
witness used local ticket data. No provider, Windows pilot, or Internet
admission participated in this check.

A separate loopback test exercised the coordinator when the joining pilot
closed its control socket before claiming the world. The server released
the reserved seat and resumed the first pilot. It rejected the abandoned
claim on reconnect, admitted a fresh pilot to the same seat, and confirmed
a new checkpoint when the last pilot left. This test used simulated X4
acknowledgements. The connection close and the native menu refusal were
observed in separate tests.

### Resolving every registered ship on Steam build 27093066

Stock Linux X4 loaded a copy of the four-Pulsar checkpoint. A read-only
Mission Director cue visited every issued index on the load event at game
age 5.04 s. An independent XML reader resolved the forward and reverse
registry tables and the sector containing each saved component.

All 5,055 indices resolved to distinct operational ships across 75 sectors.
Every reverse index, display code, ship macro and sector macro matched the
save. Four display codes each belonged to two ships. The combination of
display code, ship macro and sector macro was unique for every row in this
particular save. For 74 ships the owner reported by X4 matched the saved
cover faction and differed from the saved owner. The four Company Pulsars at
indices 1077–1080 retained their identities, shared sector and player ownership.
This checkpoint contained no unavailable ships or wrecks.

Every runtime ship ID and sector ID differed from its serialized numeric
reference. Six previously confirmed checkpoints from two successive native
providers give a separate check on what happens between joins. The saved
references for all five Company ships stayed stable across the three saves
in each provider process. All five references changed after cold recovery.
The registry epoch, indices and display codes survived. The server creates
new connection and seat tables during cold recovery.

X4 exited normally. Both copies of the input retained SHA-256
`88f9f8ffba964a1da47761dac1a1ddd6e319ecd0d3d3d5b5afca813bc76d1f19`.
The engine log has SHA-256 `6ff96f0e6e4262561fb8264fb70a7e95230eb7365f0b8d67405881897b251818`
and the per-index comparison has SHA-256
`6a9f919cc9e056af62026b1d3962c6e6a873a89c697a91051c98748918fc9b79`.

### Can the updated game communicate with the local controller?

The stock smoke launcher runs X4 with its Lua and Mission Director extension.
Its ten registered menu files call seven named X4 C functions. The installed
Linux executable exports all seven. This start path uses the project's local
UDP module and does not load the legacy lockstep gate. Its separate executable
fingerprint check still applies.

Two stock launches on build 27093066 loaded the sealed checkpoint on a
private display with software Vulkan. A menu observer waited for the
checkpoint marker and then attempted to load the same UDP module through
the same Lua call as the provider. In the default disposable profile the
Lua environment had no `package` global and the observer sent no datagram.
The comparison used the existing launcher's mod setting in its disposable
profile. The observer and network module were identical in both runs.

With that setting the game process loaded the module and returned a local
challenge twice on the same socket. It reported a valid player and running
simulation at game time 8.072330 s, then a valid player and paused simulation
at 12.655806 s after the ordinary Escape menu opened. Process ownership,
the mapped module, the source port and the socket inode agreed for both
responses. The game exited normally. Both save copies kept their original
hashes. These runs used a read-only observer. Provider recovery, creating a
new checkpoint and admitting a pilot on this build remain to be tested.

| Private result | SHA-256 |
| --- | --- |
| Default profile | `5d92ca5d762f74e0ccff632704e5112176186cef1fe10401a7ec78c39d582c84` |
| Profile with the launcher's mod setting | `27c09f70f37ce1d4d345d2c6ba187cf344fce58fb654039012efc07da76b15fc` |
| Responses with process and socket evidence | `402cd63cf7737cf252559faf693c194c2e7b9811b9b92f23a4ffcf840645b651` |
