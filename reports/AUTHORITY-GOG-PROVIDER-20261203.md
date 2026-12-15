# Linux GOG authority provider trial, 3 December 2026

## Native Fedora server and Bazzite Steam pilot

The Fedora laptop ran the GOG Linux base game, installer build
`59740224715189014`. X4 identified itself as 9.00 (611726).
The server ran as an ordinary user in an isolated profile, with Xvfb
and four Mesa software-rendering workers. The namespace exposed no GPU.
Steam was stopped on Fedora. The native UDP module was built on Bazzite,
verified against its build manifest on Fedora and loaded without a compiler
on the laptop.

The native Steam pilot on a second machine used build `27093066`
(9.00, 634655) and connected directly to the laptop's TLS endpoint over
the LAN. The server restored the four-Pulsar checkpoint, inspected all
5,055 registered ships, then saved a fresh checkpoint for the joining pilot.
The client downloaded that file, observed its load marker and took the helm
of Company ship 1077. The server resumed the world. The ship remained at rest.
The server accepted 525 position samples, 524 with a velocity field. The
client recorded 524 acknowledgements, including 523 with velocity. A second
pilot and visible travel or combat were outside this run.

The pilot left through the launcher's normal Ctrl-C path. The provider
paused and saved. Its two verified captures covered joining and departure.
After the departure checkpoint was confirmed, the operator signalled SIGTERM.
The provider reported a paused world, one admission and zero remaining owned
processes. This stop took place after the pilot had left.

| Evidence | SHA-256 |
| --- | --- |
| Starting checkpoint | `88f9f8ffba964a1da47761dac1a1ddd6e319ecd0d3d3d5b5afca813bc76d1f19` |
| Departure checkpoint `checkpoint-662c83bb391140b9a33e25e0c36028c7` | `faa4573b23f54751c7348a806bde58316873b3d6bdb74b0d5ec8f9e68533f7b6` |
| Fedora provider result | `0fc8cd8d56c7d267b60399e46bb8890525353c1762323cff2cbbb612e565dc6b` |
| Bazzite pilot result | `82dbe1e46364af3c757159b6748152dba362516fbcd8d49fb910a0bbe159fec9` |

## GPU-free container and X4 main menu

A rootless Podman container on the Fedora laptop ran the GOG executable on
Ubuntu 24.04 with Xvfb and Mesa llvmpipe. The process ran as UID 1000 with a
read-only root filesystem, a read-only game installation and a writable private
world volume. The runtime image contained the prebuilt UDP module. The server
restored the native trial's departure checkpoint at game time 59.04 seconds
and inspected all 5,055 registered ships. This was a real reload on the
laptop. The hosting provider's own Docker environment is still untested.

The first stop trial uncovered two cleanup issues. The supervisor now uses its
own lock file in the container and verifies generated input files before it
archives the checkpoint cue. A managed run then accepted the configured TCP
port and server password through environment variables. A Bazzite Steam client
reached the real X4 main menu in a private profile, entered the server address
and port, confirmed the displayed certificate fingerprint and selected
Company ship BBS-493 (registry index 1077). The client received a freshly
authorized checkpoint download over the existing TLS service. The checkpoint
was 14,464,966 bytes. The pilot did not need an invitation file.

X4 reported the same PID and process start time before entering the address
and after taking the helm (401478, Linux start ticks 6708110). It inspected
the checkpoint marker and all 5,055 register entries, then reported ship
1077 as controlled. The pilot recorded an accepted admission, one confirmed
server resume and a normal departure through the launcher. Its final result
was successful and all owned processes exited. The pilot's result SHA-256
is `323fc14047bba529c91b86a5a28b9f92680ab0240c057f92470979aba95c1735`.
This menu trial covered one pilot on a LAN, selecting and taking control of
a ship. In-flight replication, combat and a Windows pilot were outside it.

When the menu pilot left, the container paused at 83.46 game seconds and
saved checkpoint `checkpoint-4ec42903926746ccae2745a9eee4483d` (SHA-256
`b1722ddf6540429fdecd6f025261408b477a050cf242ea5c073fb1632b125fd6`).
After the checkpoint was confirmed, the container received a normal stop.
It exited with status 0. Its final report recorded one admitted connection,
a paused world and zero remaining owned processes (report SHA-256
`68f9cc75eefadb6db5039c4722b1f3ba0fbd692dba3f389189e14ed3d5b0e615`).

Starting the same stopped container with its original mounts selected a new
run automatically. Native X4 read the departure marker
`907d8e77d48f7098496492b4dc8e4608`, paused again at 83.46 seconds and
completed inspection of all 5,055 entries. A new TLS connection from Bazzite
received the original server fingerprint. During one 18-second interval
before pilot admission, X4 alone used 10.38 logical CPUs on average with
the default Mesa worker count. Its resident memory was about 5.96 GiB.
This sample covers cold-start inspection. Gameplay capacity for four pilots
and performance under the provider's CPU quota require their own measurements.

## Rejoin and operator-archive checks

After restart the menu remembered the endpoint and accepted the original pin.
The pilot selected BBS-493 and loaded the next 14,804,958-byte checkpoint
(SHA-256 `53f647039b62ae5942de42621af658717d3e949ba7c9c1bdce88b84a303e65f6`).
On the first attempt X4 advanced from 83.46 to 84.49 game seconds before
the paused inspection. Kha'ak fighter KAY-226, register entry 11, was
recorded in the save with 655.024 hull and a last attack at game time
83.4598. The client found it inoperable. Full inspection rejected the
attempt before admission. The unchanged identifier and saved combat state
identify the ship, but do not establish which combat event changed its status.

The local operator archive for revision `df58cd87` is 14,514,407 bytes,
SHA-256 `b26b2e42f7478bff7ec2038e2f54807bba8199ee8ff2e72906c0b8608e01fde7`.
The Fedora laptop verified the archive and its internal checksums, built its
actual OCI context for amd64 and ran the image as UID/GID 1000. From this
image, the packaged commands restored and verified the supplied four-Pulsar
seed. A separate preflight verified the GOG executable, private X11 and
CPU Vulkan. On SELinux-enforcing Fedora we used a separately labeled,
read-only copy of the game for each test container. The full cockpit run
above used the earlier managed image, `7b98a37b`.

The next client loaded that same checkpoint with the post-load pause moved
to the first eligible frame. X4's second load pass, marker readback, complete
5,055-ship inspection and ship 1077's controlled-seat receipt all occurred
at 83.46 seconds. The private overlay now carries the historical faction
definitions required by the save. The 32 faction-import messages from the
earlier client were absent. This attempt exposed a separate Linux callback
error after the controlled-seat receipt: the callback accepted a stage name
but the seat event also supplies the ship index. The test stopped before
server admission. A focused regression now feeds the real seat receipt
through the callback.

The repaired Linux callback allowed a server-accepted rejoin of that same
checkpoint. BBS-493 was under pilot control at 83.46 game seconds. After
the server resumed, the pilot used the stock **Exit to Start Menu** action.
X4 emitted a second menu-ready event in the same process (PID 423817 with
unchanged start time). The control connection closed and the server saved.
The next pilot loaded this departure checkpoint at game time 243.35.

Movement needed a separate correction. In a real outbound-only menu session
the native Lua map observer sent a `VIEW` message which the Python publisher
could not consume. The local peer was verified, the movement connection
failed and the server acknowledged zero motion samples. Inspecting only the
opcode of the next queued datagram yielded `VIEW`. The real Lua observer
fixture reproduced the failure. The default source already sets its cockpit
observer count to zero, so the initially suspected datagram read limit could
not explain the stall.

## Short flight from the normal menu

The publisher-only menu path now starts the native movement sampler without
a map observer. The legacy observer and optional cockpit path still start
their observer. The Bazzite pilot selected BBS-493 through the saved server
entry on the normal menu path and loaded the confirmed checkpoint at 465.68
seconds. The full registry, seat and server resume passed. The same X4
process (PID 434592, start ticks 7001802) continued through the flight and
returned to the start menu. It then exited through the stock desktop action
with code 0; the launcher confirmed that all owned processes had exited.

A short sideways flight moved BBS-493 from sector position
`[20000, 100000, -1500]` to `[19898.923828125, 100000, -1500]`. The pilot
and server recorded 76 acknowledged/received samples, 75 carrying velocity.
The largest reported speed was 57.88 m/s and the final velocity was zero.
The server verified two position writes and read the final coordinates
through both its Mission Director and UI. In the departure save the ship had
local X offset `-101.076` relative to the original temporary zone origin,
consistent with that readback to save precision.

The server paused at 535.07 seconds, saved
`checkpoint-78f1c82b3f2c4af886048336bdc1f54e` with SHA-256
`cd6d3e466843448e839f16e3828b523053477e11e4d452684cd044853c791eec`, then exited
cleanly. The flight result SHA-256 was
`b85d01675633c7335b9a6b84ee28e194604b76212dc11a67d44050172dc9a165`.

A separate two-pilot TLS test connected the menu publisher and observer
through their normal movement adapters. The production Lua stream received
three changing positions and two velocity vectors for the visible pilot
ship. The test modeled the radar and cockpit setter. A second real cockpit,
travel-drive speeds and native Windows remain to be verified on this path.
## Native cockpit reception through the multiplayer menu

The Fedora GOG authority restored its confirmed departure checkpoint at
535.07 game seconds. Bazzite selected BBS-493 in the multiplayer menu and
received cockpit control after verifying 5,055 registry entries. A second
test participant joined later, downloaded the real save and reserved
XNA-002. Its load and seat receipts and its 20 m/s flight were scripted.
The observer was a running Steam X4 on Bazzite, PID 439255.

The observer's cockpit radar followed XNA-002. Seventeen logged samples
matched the moving sender's acknowledged sequences and represented 46
native pose readbacks. Across the logged interval, XNA-002 moved along X
at 20.14 m/s. Its last logged position was 198.19 m from its start. The
largest difference between a readback and its corresponding playback
target was 0.00097 m. Fedora acknowledged the sender's stop at 200 m.
The last native receiver readback preceded that stop. Actual speed
reported by X4's target display, travel-speed pursuit, camera smoothness
and Windows reception require separate checks.

Private observer summary SHA-256:
`07f6ea3bfe24c4b5626ffcf6872a4440ab2587678b70e3a1829c15e618ec6737`.

Run 3 ended with a failed departure save. X4 delivered the matching
Mission Director read for BBS-493 after 3.6955 seconds, past the Lua
bridge's three-second hard limit. The attempted operation was an inspect.
The last confirmed checkpoint was the second pilot's admission checkpoint
`checkpoint-b7bf34c682584c1eb45eaff8eaeeca44`. Both pointer files still
referenced it after shutdown. The new ten-second inspection budget covers
both the X4 bridge and its Python owner. Tests exercise that measured delay,
a reply just before ten seconds, and expiry at ten seconds. An end-to-end
departure save with the new budget is pending.

## Pause checkpoint, 3 December

The Fedora GOG server ran the ten-second inspection code from `f9313733`
on a private copy of the clean run 2 checkpoint. The client exit fix is
at `ddbf59ff`. In the warm, paused world with zero pilots, the Fedora
X4 process used 3.90 logical CPUs (median) and 6.24 GiB RSS over 36 seconds
including the software renderer. No one- or two-pilot sizing follows from
this measurement.

The planned pilots were BBS-493 in Black Hole Sun V and YWK-071 in Argon
Prime. Their ships and distinct cluster IDs were verified in the starting
checkpoint. The first client left during admission on the operator's stop
request. The second client had not started. Simultaneous flight in the two
star systems, NPC updates in both cockpits and High Attention authority
remain open. The scheduled clients each had a private profile and a
6 GiB memory limit following an earlier host-wide out-of-memory event.

The shutdown checkpoint is `checkpoint-934046eb23cf44dcbaa3a19a66254f49`.
Both checkpoint pointers agree. The compressed save is 16,270,400 bytes
with SHA-256 `b5779d0514aff5be503f959bdb48a8e7c21ec7fb84aa46de54c96a7ed2e32920`.
The observed 3.6955-second reply is covered in regression tests. No late
native reply or last-pilot departure occurred in this final run.

## Two native pilots in different star systems

The native GOG authority on the Fedora laptop restored checkpoint
`934046eb23cf44dcbaa3a19a66254f49`. Two native Steam X4 clients on
Bazzite joined over the LAN from isolated pilot profiles and displays using
the direct test launcher. Both held their own cockpit controls in movement
window 3 for at least 91.19 seconds. The driver applied the game's ordinary
thrust and braking inputs to one ship at a time while the other continued
sending movement. Both reported zero velocity after braking.

| Pilot | X4 sector | Acknowledged flight displacement | Peak speed |
| --- | --- | ---: | ---: |
| BBS-493, index 1077 | Black Hole Sun V, cluster 06 | 1,076.80 m | 324.09 m/s |
| YWK-071, index 1076 | Argon Prime, cluster 14 | 242.52 m | 153.70 m/s |

While YWK joined, 227.38 real seconds separated BBS's last acknowledged
sample in window 1 and its first in window 3. BBS's local game clock
advanced 3.23 s between the two captures. This measures the pilot's gap
in acknowledged flight updates across the join.

Both clients used the Bazzite host's monotonic clock. For 96 pairs of
native captures taken within 10 ms of one another in window 3, BBS's
local X4 game clock was 30.244–30.264 s ahead of YWK's. Local game time
alone cannot date simultaneous events across these two pilots. Movement
updates include a separate monotonic capture time.

The server accepted 1,766 movement samples from BBS and 890 from YWK over
their sessions. BBS continued through sample 1915 after YWK had left.
The last departure paused the world and produced confirmed checkpoint
`checkpoint-6934517ac2224d858afdd518c00c64b1`, compressed SHA-256
`48268af819c5ccabebebf9c03668bb7449567e9a2735dbe9de5441f1af5a5265`.
In this run `--company-motion` enabled the relay. The final save contained
the original Z positions (−1,500 m and 0 m). The acknowledged endpoints
were −423.19 m and +242.53 m. The native position writer requires
`--company-ship-positions`.

### Fedora resource use

Fedora ran on an Intel Core i7-9750H with six physical cores. The private
X4 profile requested 640×360 with antialiasing and shadows disabled.
CPU values are medians for the X4 process in logical CPU equivalents.
Clock ratios come from pairs of native game time and host monotonic time
inside each steady interval. The two-pilot samples precede the thrust
inputs. Admission, save and departure have different workloads.

| Pilot state | CPU sampling span | Logical CPUs | RSS | Game seconds / real seconds |
| --- | ---: | ---: | ---: | ---: |
| Zero, paused, previous invocation | 36.01 s | 3.90 | 6.24 GiB | Paused |
| One, running | 48.01 s | 4.00 | 6.59 GiB | 28 / 42.17 = 0.664 |
| Two, running | 44.01 s | 3.95 | 6.76 GiB | 24 / 35.78 = 0.671 |

In a 10.00 s sample with two pilots, four named llvmpipe workers used
37.57 CPU-seconds combined. The busiest thread named `Main()` used
0.51 CPU-seconds and `Movement worker` used 0.35. Twelve logical CPUs
were available. No finite CPU quota appeared in the cgroup hierarchy.
Most observed CPU time went to software rendering. These figures describe
this laptop and world. During the same run Bazzite retained at least
12.57 GiB available memory. The two client cgroups peaked at 4.06 and
3.96 GiB and recorded zero OOM events.

### Server-side NPC movement

The second admission checkpoint and the final save span 89 game seconds.
Each matched ship had the same register index, component, AI pilot, code,
faction and coordinate frame in both saves. In Black Hole Sun V, 88 of 91
matched NPC ships changed position by more than one metre. In Argon Prime,
4 of 75 did. KID-138 displaced 56.742 km in Black Hole Sun V and TYR-774
displaced 70.547 km in Argon Prime. This method compares two saved points.
The exact time of each movement, its appearance on a client and the owner
of a High Attention interaction require other evidence.

The SHA-256 digests of the private overlap, flight and Bazzite memory
records are `2bfee6b7ac0c797d6812a0b5b6d0c9e7a4fc78424ae92e06b6c87a491e4a51f1`,
`0ed179285425347679cc3680910296b82ef14c037a9f708076c1443d9d437765` and
`770eabf427c4079550b773dc1f61e13a280cfa9565b78b774a0c7696f8e02475`.

## Two flight endpoints in one server save

A separate Fedora GOG run restored `checkpoint-6934517ac2224d858afdd518c00c64b1`
and enabled native ship position writes. YWK-071 flew 8.80 km in Argon
Prime before the other pilot joined. The second pilot's offered save
already held YWK at Z = 8,804.511 m. With both seats controlled, BBS-493
flew another 406.1 m in Black Hole Sun V and YWK flew 350.4 m in Argon
Prime. Both stopped. BBS continued to receive movement acknowledgements
after YWK left.

Fedora recorded eight verified writes and confirmed one departure save
for both ships. Native MD and UI readbacks agreed with the requested
endpoints before saving. An independent parse of the compressed save
compared these coordinates with the clients' last acknowledged positions.

| Registered ship | Last acknowledged XYZ (m) | Saved XYZ (m) | 3D error |
| --- | --- | --- | ---: |
| BBS-493 #1077 | (19898.923828, 100000, −1093.887817) | (19898.924, 100000, −1093.888) | 0.000251 m |
| YWK-071 #1076 | (0, 0, 9154.927734) | (0, 0, 9154.928) | 0.000266 m |

Both checkpoint pointers selected `checkpoint-7e75fbbfa4dc4f64b8de4bbd528a5d40`,
compressed SHA-256 `d9b420710f72e6fa5f1eb1600725502c80c65ced01cbc983368f2a7d09d13bf3`.
One read-only inspection took 3.224 seconds from dispatch to the provider's
recheck. It completed within the ten-second budget and the pause invalidated
that particular movement target. The save retained the valid endpoints.
The private independent coordinate report is
`6be316c781e8c960143d14b6329c78f94c355d9954e66b178ac0590870996e10` (SHA-256).

A separate cold GOG process subsequently loaded a private copy of that
departure checkpoint. Before admitting any pilot it resolved both saved
ships and compared live MD and UI position readings with the preceding
flight records. Both retained their sectors and endpoints with the same
submillimetre errors shown above. The source checkpoint passed its
integrity check after shutdown. The process exited successfully.

In the same run the native provider published 72 positions for Argon ship
ABC-442 #512. None contained a measured real-time velocity. The observer
received zero NPC positions. The freighter was 42.11 km from YWK in the
input save and the two admission saves show it passing from cluster 14
to cluster 13. The native source stopped before the late-join pause with
`sampler_sample_reader_response_snapshot_callback`. A changed sector is
consistent with that error. The old diagnostic cannot identify the precise
native guard that failed.

The reduced private graphics profile again produced bright blocks across
the Bazzite map and its controls. An earlier stock and mod comparison is
recorded in the [human playtest report](AUTHORITY-HUMAN-PLAYTEST-20261126.md#bazzite-map-follow-up).

## One NPC on the Fedora-to-Bazzite radar path

In a separate copy of the HVC-420 world the pilot's stock radar found
Antigone freighter MFQ-419 (#943) at 13,364 m within its 40,000 m range.
Fedora GOG published three snapshots. Bazzite confirmed all three over
the native cockpit radar subscription. Their sector, sequence, source
and capture timestamps, XYZ and absent velocities matched. The position
was the same for all three. The second and third captures followed their
predecessors by 1.493 and 1.663 real seconds. The source calculates a
velocity only for intervals of at most one second.

The Python provider retired the publication with `source_expired`.
The native X4 descriptor continued to observe the freighter moving and
later ended with `snapshot_sector_missing`. These are distinct events.
No changing position or velocity reached this pilot. The departure save
was confirmed as `checkpoint-4ef35c7dacd045daaa4ced8e5323245d`,
SHA-256 `0c9408555892397ef6b4f16eb09b25a84e586985dc994ce844e7192e5bd2b04c`.

The isolated Bazzite process used the ordinary graphics options copied from
the user's profile and a private 3840 × 2160 display. The screenshot shows
readable map controls and ship symbols. The reduced-profile failure and
this success used different resolutions and worlds. The individual
graphics setting responsible remains unknown. The full-resolution map
capture has SHA-256 `7105f4ecd56f602f12ddf68489ea5d04b4751f3d85fd9cdac3afd742b1bd7fe5`.

### Time spent checking the ship register

A passive watcher on Fedora timestamped native registry receipts on its own
monotonic clock. For 5,048 entries X4 captured 79 batches per save. From
the receipt for `BeginNext` through the receipt for `Seal`, admission took
114.68 s and the final departure took 114.28 s. The corresponding saved
manifest first appeared to the watcher another 10.61 and 10.81 s later
(one-second directory polling). The startup capture began before the
watcher. Only the last 34 of its 79 inspection batches were timed.

These measurements locate a roughly two-minute cost in each complete
capture on this hardware. The separate two-pilot late-join run measured a
227 s flight interruption. Its register timings were not recorded at
this granularity. The private timing table has SHA-256
`f063dbb3e28476cdc67db9eb2f0a916fe68811885d27a2ebced0de581f2cd30d`.

## Same NPC with the default Mesa worker count

A second private run restored the same HVC seed and used the same GOG
binary, launch options and pilot graphics. Omitting the four-worker
override was the sole server launch change.

| Measurement for MFQ-419 | Four workers | Mesa default |
| --- | ---: | ---: |
| Positions published and confirmed by the cockpit | 3 | 6 |
| Distinct confirmed positions | 1 | 1 |
| Confirmed positions with velocity | 0 | 4 |
| Confirmed nonzero vectors | 0 | 0 |
| Median interval between confirmed captures on the source clock | 1.578 s | 0.908 s |

In the default run all 12 llvmpipe workers used CPU. During a ten-second
gameplay sample X4 used a median of 9.78 logical CPUs and 6.85 GiB RSS.
The four-worker run had no matched gameplay CPU measurement. Over the
published intervals the default run advanced 4.72 game seconds in 4.58 real
seconds and the four-worker run advanced 2.00 in 3.16. These short intervals
do not establish sustained simulation speed or capacity for four pilots.

The default run's last publication was sequence 6 at game time 574.665.
The source expired 2.087 real seconds after that capture. The native
descriptor showed the freighter 1,107 m from its initial position at game
time 576.596. The adapter published no moving positions. The observing
pilot reported losing the freighter's local sector context at local game
time 589.76 while HVC remained in Black Hole Sun IV. Across 763 acknowledged
HVC positions, the observer's sector and XYZ stayed fixed. The native MD
reported sector-relative freighter positions. Relative to HVC's saved frame,
34 readings from descriptor 8 through 41 lay 13.83–32.41 km away, within its
40 km radar range. The rows omit a sector macro. The comparison assumes the
same sector frame before the native sector-loss event and excludes its last
boundary sample. It measures geometric range, without establishing later
visibility in the observing cockpit. Positions from the
two machines were matched by publication sequence and identity. Clock
intervals were calculated on each machine separately.

Departure produced `checkpoint-ebd5f94ed8fb472c97c18901d82f8870`, SHA-256
`0593622c3f95c7dd1f9eb71e35cffba79432d6790cb52a4b2df5bfc77e699971`.
The private comparison of client receipts has SHA-256
`490767d35f27761df6024efd5c0518b08659398fe61f2c89daf41f462e772ee4`.

## Two native joins through the multiplayer menu

Two private Bazzite Steam clients used X4's multiplayer server browser to
connect to the native Fedora GOG server over the LAN. Each pilot entered
the endpoint and password, checked the certificate, chose an available
Company ship and loaded the offered world in the same X4 process.
The second pilot's catalogue excluded the ship reserved by the first.
The test recovered an input error in its virtual keyboard helper. A
harmless mixed-case string reproduced incorrect capitals and punctuation.
The first pilot could retry successfully from the same menu.

| Chosen ship | System | Flight with stock controls | Peak speed |
| --- | --- | ---: | ---: |
| BBS-493 (#1077) | Black Hole Sun V | 244.45 m | 169.75 m/s |
| YWK-071 (#1076) | Argon Prime | 253.16 m | 159.66 m/s |

In the same running server window, the moving intervals acknowledged by
the server overlapped for 3.41 s. YWK's total acknowledgement span in
that window was 96.68 s. Both halted. BBS was still receiving position
acknowledgements 66.39 s after YWK's last acknowledgement. The largest
gap in BBS acknowledgements across the second pilot's join was 242.76 s.
The per-client downloads, loaded markers, controlled seats and unchanged
process identities were verified. The engine's file-level
`exact_loaded_file_proven` flag remained false on both clients.

The last exit produced `checkpoint-6de6a27d332b4ac682d86d2d78187ec0`,
SHA-256 `70c94dfc5126244e66249310d93f3b90a5cff89cc233d21a06b4a1f470b6ac7c`.
Both the live native reads and the final save placed the ships in the
expected systems. The saved position differed from the final stationary
client acknowledgement by 0.707 m for BBS and 0.000344 m for YWK,
within the position writer's 1 m tolerance. This particular output has
not been cold-loaded. The preceding trial above includes a cold reload.

Both pilots used X4's stock Exit to Desktop. Each launcher reported a
remaining child at its five-second cleanup deadline and recorded
`success=false`. Both PIDs, displays and client sockets had disappeared
on the subsequent independent check. The Fedora server shut down cleanly.
The private flight comparison has SHA-256
`6f5871308809bc5ab2abf612973dc35b37f46d30570a8f5aaffd7fd2dcee0c44`.

During a 34 s interval with both pilots active on the four-worker server,
X4 used a median of 3.95 logical CPUs and 6.74 GiB RSS. Its clock
advanced 20 s in 29.49 real seconds. On Bazzite each companion launcher
used about 3.55 CPU-seconds and 462,000 read calls in an eight-second
sample. Those are process totals. A separate offline benchmark of live
Linux process discovery compared the original scan with a filter that skips
processes in unrelated sessions. With 502 entries the median scan fell
from 6.44 to 0.67 ms. Both paths found the same test processes. The menu
flight above predates that optimization.

## One stock PvP burst and nearby motion from the multiplayer menu

BBS-493 (#1077) and EST-929 (#1078) joined the same Black Hole Sun V
test world through separate Bazzite menus. BBS applied stock thrust,
moved 1,113.03 m toward EST and braked. EST's HUD identified BBS and
changed its target distance from 2.6 to 1.5 km. The remote-ship writer
on EST reported a peak native velocity of 319.54 m/s, zero velocity at
rest and a maximum reported pose error of 0.203 m during the measured
input window. The display captures show the endpoints. This short flight
does not measure travel-drive playback or perceived smoothness.

BBS's original menu build could move but failed to arm the gun reporter.
The standalone menu had never published its admitted seat to the combat
gate. Its Lua fixture had supplied that value itself. EST joined with
the corrected gate and confirmed native arming for #1078.

With both ships stationary at 1,484.31 m, EST fired its stock Bolt
Repeaters for 0.369 s at the targeted BBS. X4 on EST reported one
direct contact and 25 further shield debits attributed to that contact
under the bounded PvP trial. The native Fedora server confirmed all 26
reports in order. The last receipt reported 1,690 shield points and
3,600 hull, down from 2,366 shield. EST's own HUD displayed BBS at 71%
shield. The victim cockpit did not confirm a server-applied shield value.
The last receipt arrived **75.51 s** after the sender read the first
contact. The sender read the compact record of the remaining 25 hits
1.90 s after the direct contact. The server used its sequential native
damage path during this run.

Fedora confirmed `checkpoint-15cac6674d9844a09be68b7eb766e9bb`,
SHA-256 `8ccf3c938943fe9d80e12e0f553014de8cf86e83c5690e359d7dd8f514be64ea`.
In the final save BBS's attacker references both resolve to EST.
The shooter's private result has SHA-256
`aef07ec28c8d440f39a33942b2a0966f7853aea62933358c7c6a3841644590fd`.

The two client cleanup checks again timed out. A 250 ms process sampler
identified both remaining processes as `dbus-launch` in the respective
game process groups. The groups became empty 5.52 and 5.77 s after the
last observations of X4. A subsequent native Bazzite menu launch gave
X4 its own session bus. Stock Exit to Desktop returned zero and the
launcher confirmed that all owned processes had exited. That follow-up
used the start menu without loading a world. Its private result has
SHA-256 `afad5e848a5dd653f08600d5ebf99c8d06cd71cfee07423ca962b619e1969ef1`.

A second Linux menu trial checked when X4 reads its Mission Director files.
After the start menu appeared, the launcher replaced a diagnostic file in
its private extension and verified the new bytes in the running process's
mount namespace. The same X4 process then loaded the private save. Its log
contained both stock load passes, the unchanged control message and only
the replacement file's message. Stock Exit to Desktop completed with no
owned processes remaining. This establishes that a Linux menu can stage a
per-join MD file before loading the world. The private file identity record
has SHA-256 `72a7ddf6644eebda79301f0d467835f7f8d509c3c31a4fbf5b57e07616822f96`.

## Ordered replay of the captured salvo on Fedora

A fresh Fedora GOG server loaded the same pre-shot `7e75fbbf` checkpoint.
Two scripted TLS pilots replayed EST's observed direct hit followed by the
25 shield debits attributed to it. The provider enabled the existing
`--trial-ordered-gun-hits` option. X4 confirmed all 26 hits in order.
From the first send to the last receipt, the replay took 6.775 s. The
first hit took 3.504 s and the following group took 3.271 s. Independent
native reads of BBS showed 2,366 shield before firing and 1,690 afterward
at order 26, with hull unchanged at 3,600.

A retry of IDs 2–26 returned the same 25 receipts in 0.108 s. The separate
health query after that retry timed out. The departure save attributed the
last impact to EST at game time 840.071, before the retry. Fedora confirmed
`checkpoint-937fcfbeb1b94c54a8d2241046e89fe3`, SHA-256
`41ed2b81e2c61cd900e5735887d929cd25681c446cfa7875fddc04d21a8e665a`.
The scripted clients submitted both groups back to back. The previous
75.51 s measurement included a live shooter's capture and reporting delay.
Neither elapsed time measures display latency on the victim's machine.
The private replay result has SHA-256
`3023413dbf57af75069d62b700f059bbae3451672257fd333908097a14cf0a94`.

## A stock salvo reaches the other pilot's cockpit

Two native Steam X4 clients on Bazzite connected through their normal
multiplayer menus to a fresh copy of the GOG world on Fedora. After the
second pilot joined, BBS-493's own cockpit and the server both read
2,366 shield and 3,600 hull. EST-929 then fired once from 1,485.5 m.
Its stock Bolt guns produced one direct contact and six shield debits
attributed to it. The ordered server confirmed seven 26-point hits. The
shooter received the last receipt 7.107 s after its companion read the
direct contact. At order 7 the victim's native cockpit independently read
2,184.000028 shield and 3,600 hull. Its local shield immediately before
the correction was still 2,366. A later fresh read showed that it had
recharged to 2,366 at the same damage order.

Both pilots ran on the same Bazzite monotonic clock. For each event, we
bracketed its printed X4 game time between that pilot's acknowledged
motion captures. The direct contact appeared 0.70–0.82 s after stock
input began, the six further debits at 1.42–1.54 s, and the first lower
shield reading in the victim cockpit at **24.77–24.89 s**. These are native
readback times. Human response remains unmeasured. The mechanism behind
the final readback is still open. It could have arrived through a damage
push or a later health query.
BBS recorded 209 requests, 22 deliveries to X4, nine confirmations and
194 expirations across the stages of this session. These counters refer
to different stages and cannot be summed into a request total.

During the approach, BBS covered 1,111.82 m and peaked at 324.77 m/s.
EST's native observer reported 323.86 m/s and then zero after braking.
Following combat, BBS briefly charged the stock travel drive and braked
after 5.07 s. BBS and EST reported respective peak speeds of 333.28 and
331.95 m/s and the same stationary endpoint. The receiver measured a
maximum 27.1 ms gap between local readbacks in this interval. The short
maneuver ended before sustained travel speed. Both pilots exited through
X4's menu, released their owned processes and restored their private MD
templates.

In one matched eight-second window with both pilots active, the two
Bazzite companions used 1.20 and 1.22 CPU-seconds and made 25,361 and
20,846 read calls. The earlier two-pilot samples were 3.54 and 3.55
CPU-seconds and about 462,000 read calls each. Several client changes
separate these runs. On Fedora, X4 used a median of 3.93 logical CPUs
and 6.79 GiB RSS during the 244 s two-pilot observation. Its clock ratio
was 0.672 game seconds per real second.

Fedora paused and saved on the last departure and both the server and its
private helper processes exited cleanly. The confirmed checkpoint was
`checkpoint-3efcb6efe03a4878ae19cde4f95eaca9`, compressed SHA-256
`a0e0fd3d6269bc9cedb3f4f09fc34826d317855cb13801b11c4a19db4867553f`.
The saved attacker on BBS resolves to EST. The final save places BBS
within 0.000643 m of the stationary client endpoint and EST at its reported
endpoint. Across the session the server started 357 native health reads
and confirmed 101. Its longest confirmed read took 1.919 s, close to the
current two-second deadline.

The hashes identify the private measurements.

| Record | SHA-256 |
| --- | --- |
| Victim result | `b9dbd5ae2242654e37b29c801de399e32b1fafd8adc2ca64b13fbb40d9f22cc6` |
| Shooter result | `fefe5aef38c6a617294ac272acc5e6db0385cc06cbd35452e8374c6e1b0a664f` |
| Input and readback time brackets | `f72ac2b5b1506c03d1152ce79008cb113a8c4e83587c62245646c4eb03651eae` |
| Stock travel-charge maneuver | `09548c37a2b9c541e931678f73e8c31c494afe35543ae777b4bf8c641ccade53` |

## Linux validation and Windows cockpit preparation

The strict Linux suite at `8ec1bcb9` ran 6,318 tests in 1,111 seconds.
It reported 6,290 passes, one failed assertion, one error and 26 skips.
The failing Windows peer test installed its interruption mock after the
peer had bound the method. The shutdown-order test looked for an exact
call expression whose arguments had changed. Both corrected tests passed
at `21aed160` in a focused run of 148 tests, with 147 passes and one
native Windows skip. The full suite was not repeated. Of the 26 original
skips, 14 require Windows, 11 need additional reference data and one
needs the released lane tool. Strict validation remains incomplete.
The full log has SHA-256
`d08b80387a5821b636d4cdcb1e564f1324a347ab0c85b4b107e65d39a83bb865`.

The internal Windows menu receiver can now bind cockpit health to the
admitted pilot. Its portable tests cover an interrupted file replacement,
a conflicting file and a stale join. A native Windows cockpit has yet to
confirm the shield readback. The server now counts independent damage
readbacks staged for delivery, frames discarded for age and frames whose
first byte was sent. The next combat run can use those counters alongside
the receiver's report of whether a shield change came from a push or poll.

## Travel drive with a second pilot on stock cockpit radar

BBS-493 and XNA-002 joined the same sector through their X4 menus on
separate Bazzite processes. The Fedora laptop ran the native GOG server.
The pilots began 11.16 km apart. XNA's cockpit and map identified BBS. The
first native BBS readbacks on XNA followed a stock turn in place. The
record does not identify which guard had delayed that first readback.
Only XNA enabled the private receiver velocity limit of 5,000 m/s.

BBS used its stock travel drive once and covered 25.605 km. The flight
controller saw up to 2,053.64 m/s. All 271 acknowledged sender samples
from activation through the verified stop give a peak of **2,084.92 m/s**,
0.220 s after the brake command began. XNA's highest logged native
velocity for BBS was **2,021.16 m/s**. Its 78 radar log rows covered 2,611
native readbacks during flight and the following eight seconds. The
longest readback gap reported by those rows was 35.2 ms. Both pilots
reported BBS at the same endpoint with zero speed.

The largest difference between a local playback target and its native
position readback was 0.633 m. A separate comparison measures what a
player would care about during pursuit. At each logged readback time we
interpolated between the two enclosing BBS captures on the same host's
monotonic clock. For 63 samples the median position difference was 165.75 m
and the maximum was 583.90 m. The longest capture bracket was 235 ms.
Among 24 radar rows with source speed above 1,000 m/s, the median
along-track lag was 405.12 m and the largest lateral difference was
0.0057 m. In the 23 brackets whose measured travel also exceeded
1,000 m/s, the median equivalent delay was 270 ms (range 258–305 ms).
In the 24 rows, median source capture to receiver Lua arrival was 181 ms.
These samples describe one straight flight on the LAN. Human-perceived
smoothness and remote Windows performance remain unmeasured.

The controller braked 21.79 km into the run because its reference
direction was sampled during the end of BBS's turn. The final heading
differed by 0.00692 rad. Against the initial reference the lateral offset
was 150.705 m at the brake trigger. Relative to the settled direction the
entire measured flight stayed within 0.0017 m of the line. An offline
check now requires fresh stationary readings spanning at least one second
after steering and surveys that direction before acceleration. It rejected
the earlier start without changing the route limits. This flight did not
exercise the 2,500–5,000 m/s range.

With both pilots active the native X4 process used a median of 3.96 logical
CPUs and 6.91 GiB RSS. This includes its software Vulkan threads. The Python
service, Xvfb and isolation helpers were outside the sample. Its clock advanced 288.0 game seconds in 430.54 real seconds.
With one pilot it used 3.93 logical CPUs and 6.38 GiB RSS, with a clock
ratio of 0.670. These samples include stationary time. They do not
establish capacity at four pilots or performance on another host.

After XNA left, BBS continued. On final departure the provider paused,
saved, and exited. Both checkpoint pointers resolved to
`checkpoint-7806c8b3c7c5432e9783c7a3954eb03b`, compressed SHA-256
`c454e4c96b4254e2a597f074be53cba3da4a725ad1638e0269391779c0ad19e9`.
An independent decode after shutdown placed both registered ships in
Black Hole Sun V. BBS matched its reported endpoint within a millimetre,
and XNA remained at its starting coordinates. The complete speed
comparison has SHA-256
`c576f5e9f160a4fb418ad219030b303f6fdf716306f46af86cafd4b5c2ce7325`.
The shared-clock comparison has SHA-256
`a9607ad6dff49e9136b6ae6047745170ee115c5754ee33c1dcf2990eece7da60`.

### Saved ship heading

In the 25.605 km flight above, BBS's native pilot yaw changed from zero
to 0.957765 radians (54.876°) within the same running window. XNA's
native radar read back the final angle. In both the validated donor and
`checkpoint-7806c8b3c7c5432e9783c7a3954eb03b`, the ship had the same
unrotated parent zone in the same sector. Its XYZ changed in the save.
Neither the ship nor its parents acquired a serialized rotation. The
server's `company_ship_pose.xml` passes only a position to the native
`warp` and verifies only XYZ. The flight therefore provides no evidence
for persistence of the pilot's changed heading through a server restart.

### Receiver velocity above 2,500 m/s on the GOG LAN

A fresh copy of the same original world used the same two ships, client
settings, server runtime and motion timer. The revised test driver waited
until the ship's heading had settled after the last stock steering input.
Its accepted capture was 1.218 s after key release. It surveyed the
resulting course against the live admission save and retained the previous
clearance and braking limits. Both pilots acquired the other registered
ship on the cockpit radar. XNA also identified BBS through its stock HUD.

BBS covered 39.203 km in one travel-drive activation. Of 314 acknowledged
source captures during the maneuver, 12 exceeded 2,500 m/s. The highest
was 2,616.41 m/s at sequence 3836. Two logged XNA radar readbacks can be
matched directly to fast source captures.

| Source sequence | Pilot speed | Native speed on observer | Pilot-to-observer distance at capture |
| --- | ---: | ---: | ---: |
| 3830 | 2,580.14 m/s | 2,572.26 m/s | 25.73 km |
| 3835 | 2,604.63 m/s | 2,596.26 m/s | 27.20 km |

After the stock brake both reported the same endpoint and zero speed. XNA
logged 89 rows covering 3,110 native BBS position readbacks, with a maximum
reported gap of 30.5 ms. The two independent readings of BBS's yaw, pitch
and roll agreed throughout 74 matched rows during this straight flight.
The pilot held one orientation throughout those rows. Tracking a fast
turn remains open.

Above 1,000 m/s, 34 logged rows gave a median along-track difference of
507.40 m and a maximum lateral difference of 0.0091 m against the
same-host, same-time interpolated pilot trajectory. Among 33 brackets
whose forward travel also exceeded 1,000 m/s, the median equivalent lag
was 271 ms, with a maximum of 319 ms. The largest same-time position
difference was 775.56 m. The two Linux runs agree on the timing of the
lag. Neither measures how movement looks over a Windows internet link.

The Fedora server's dedicated cgroup contained X4 and software Vulkan,
Python, Xvfb, isolation and session helpers, and the private SSH transport.
During a 20.007 s window with two pilots preparing to fly, it averaged
4.057 logical CPUs. X4 accounted for 3.964 and Python for 0.093.
Cgroup memory ranged from 6.992 to 7.043 GiB, with a median of 6.995 GiB.
The peak from launch through this interval was 7.082 GiB. Memory includes
the cgroup's charged kernel memory and file cache. The sampler ran outside
that group.

The complete speed table has SHA-256
`e2a1e47b27b66260a6e2169790bd94a774527e678ab685bbf4ae9b8499b272e0`.
The shared-clock trajectory comparison has SHA-256
`520bfc12256e2a5fd8158113363f456e119262639ce82aa7b568b3031badc54d`.

**Persistence failed for the moving pilot in this run.** Both clients
placed BBS at (44,119.805, 100,000, 24,372.709) m after braking. In the
last-admission and final saves the server still placed BBS at its
starting position, (11,853.285, 100,000, 2,106.629) m. XNA remained at
its expected stationary position. The final save and marker validated,
and both pointers selected `checkpoint-ef17590d4e0c4d03980126c2e5101030`,
compressed SHA-256
`b9a1e0cacf4820b17e23e819430e950b94f753dc2431aae583417fefe62a656a`.

The provider acknowledged 4,665 BBS samples and 2,173 XNA samples. It
verified zero position writes. It rejected 180 candidates after native
inspection because the original sample was at least three seconds old.
BBS had already stopped well before logout. Its final 1,058 consecutive
client-recorded acknowledgments in this window spanned 127.94 s and
reported exactly the same endpoint and zero velocity. Their last sequence,
5019, agrees with the provider's final accepted sequence.
The final rejected BBS sample was 4.729 seconds old. It spent 1.596 s
awaiting inspection, 0.015 s in dispatch and 3.118 s waiting for the
native reply and recheck. The last departure found no pending position
to apply. The inspection itself completed within the separate ten-second
read deadline. The final paused BBS read already showed the starting
position, which agrees with the cold XML. No later save or reload
caused the loss. This is a blocker for reliable flight persistence.

### Replaying the lost endpoint at standstill

On development revision `33eff5d9`, an offline comparison fed all 4,665
acknowledged BBS samples from that flight through the motion service and
the provider's position writer. Observed client ACK intervals stood in for
server arrival times. Each simulated X4 inspection took 3.118 s, matching
the last rejected inspection above. The simulated move and independent
verification each took 10 ms. The final 1,058 stationary samples spanned
127.937 s on the native capture clock. Their largest capture gap was 342 ms.

| Same recorded flight | Baseline | With stationary successor |
| --- | ---: | ---: |
| Expired checks after inspection | 184 | 19 |
| Verified writes on the simulated position channel | 0 | 1 |
| Final error from the reported endpoint | 39,203.40 m | 0 m |

The successful move used the actual endpoint from sequence 3943, aged
112 ms at dispatch. In a separate replay timed to examine the last report,
the service inspected sequence 4991 and wrote sequence 5019 at an age of
10 ms. The comparison used one recorded pilot and a simulated engine.
Its result SHA-256 is
`c5e774a66cbfa43638b477c51d3bdc322566cb6db394b89fdcebcd2e72cdea05`.

### Saving after a slow stationary position check in native GOG X4

One scripted TLS pilot joined a separate Fedora GOG world running FSR 1
Performance with four llvmpipe workers. After X4 verified BBS-493 at the
donor position, the pilot repeatedly reported the same endpoint 144 m away
with zero velocity. A private test adapter held the genuine endpoint
inspection reply for 3.361 s while the provider continued to ingest motion.
It introduced no delay in writes or verification. No client X4 ran.

The provider inspected sequence 38, promoted sequence 67 with 0.096 ms
of age at selection and completed exactly one position write. Both native
readers confirmed the endpoint. The pilot received all 107 acknowledgments.
On its departure, the server paused and committed
`checkpoint-a3aa00ac728c4ce88958196c57e9d630`, SHA-256
`96b413b7eb6f122dc555e4e86139b1d36c3c26af0b296b9325bdbfada2a53582`.
Both checkpoint pointers selected it. Independently decoded save XML placed
BBS 0.000182 m from the last accepted XYZ in Black Hole Sun V. The donor
remained byte-identical.

A fresh GOG X4 process then loaded a sealed copy of that checkpoint with
the same marker. The registry resolved BBS-493 without a connected pilot.
The native UI read exactly (11981.28515625, 100016, 2042.62890625) m.
Mission Director read (11981.285, 100016, 2042.629) m. The cold check
performed no save and the sealed input hashes still matched after exit.
The first cold preflight had stopped before launching X4 because its input
lacked the prior runtime MD files and extension manifest. Supplying the
original copies allowed the ordinary verifier to complete.

## Where the victim's first shield decrease arrived

A separate copy of the pre-shot world, checkpoint `7e75fbbf…`, used the
ordered GOG damage path with the new provider counters. Both Linux
pilots joined through their X4 menus. From 1,484.09 m EST fired its
stock Bolt Repeater for 0.12 s. X4 on the server confirmed eight 26-point
hits in order, one direct contact plus seven attributed shield debits.
The shooter received the last receipt 4.951 s after reading the direct
contact. The victim's shields went from 2,366 to 2,158 and hull stayed
at 3,600.

The first lower shield reading accepted by BBS was a **regular health
query** at window 3, sequence 190, revision 8. The result reached the
client bridge 20.957 s after the trigger. Native confirmation took another
0.164 s and read back 2,158.000058 shield. In the native log, BBS still
had 2,366 shield immediately before this correction. The two native combat
operations had two valid recipient bindings and produced two damage
pushes with independent final reads. One expired before the first byte
was sent. Sending began for the other. The counters do not identify
which operation began sending or prove that its entire frame arrived.

The separate per-readback trace contains all five confirmations counted
by the victim's bridge for its one admission. Its last confirmation
before the trigger, sequence 145, was **69.397 s earlier**. X4 also logged
later neutral readbacks around 47 and 25 seconds before firing. The
bridge never accepted those as confirmations. Until sequence 190, no
client-confirmed query could match either of the provider's valid
30-second subscriptions. A subscription request reaches the server
before confirmation of its reply on the client. The earlier confirmed
query was therefore already too old at the time of the hit. Even full
receipt of the outgoing frame would have left this client without a
matching confirmed subscription.

Across the session the provider confirmed 86 ordinary health reads and
recorded 239 deadline expiries among 243 unavailable reads. The two
pilots exited normally. Both pointers agreed on the final checkpoint
`checkpoint-e6e7c77c3a254208a217a219cd4220ed`. Its compressed SHA-256
is `865e1c8f3a4fc69419f95df78920284f314508076c213c060fec2ff0dba7a548`.
The XML contains the expected marker. The private victim trace has SHA-256
`1b5dc345c10638233de472a0e47bee9635b03e3aa15f77166c3c85ef006747aa`.

For future runs, the server also counts complete damage frames written to
its local relay. A subscribed pilot's `company_combat.damage_updates`
counts complete frames decoded by the client, their acceptance for cockpit
playback, and binding or lifetime failures. Native readback remains the
confirmation that the cockpit actually applied the update. For a private
Linux menu run, `X4_AUTHORITY_TRACE_COCKPIT_HEALTH=1` also records local
UDP send results and the bridge's receipt decisions for individual reads
when cockpit health is enabled. These fields postdate the burst above.

### Complete damage frame decoded on the victim

A later comparison ran both real Bazzite cockpits against the Fedora GOG
provider at `bbdec01d` with twelve llvmpipe workers. A single 120 ms stock
Bolt trigger by EST at 1,484.33 m produced one direct hit and eight bounded
inferred hits. Fedora confirmed the ninth receipt at 2,132 shield and 3,600
hull. From the first direct contact in the shooter's log to the final
receipt took 4.220 s.

Fedora staged two independent damage pushes. One expired before byte one.
The other was written completely to the local relay. BBS decoded one push
and discarded it because its subscription did not match the current combat
stream baseline. No push reached the cockpit bridge. A later regular health
read did reach native X4. Its first confirmed lower shield was 2,132 at
trigger +14.035 s. This native read was absent from the bridge's accepted
readbacks. A subsequent accepted revision-9 read found the shield recharged.
The capped diagnostic output had already filled, so the exact disposition
of those post-shot local receipts is unknown.

In BBS's earlier solo window the local exchange could be measured end to
end. Among its first 30 successful writes, X4 sent 21 confirmations before
their deadlines that Python received too late. For those first 30 exchanges
the median native-send-to-Python delay was 99.36 ms. The menu ordinarily
waited up to 100 ms for control traffic. A subsequent change wakes the menu
on the owned X4 UDP socket while a valid native health write awaits a
receipt. The ordinary two-second expiry still applies. Focused offline
tests passed. This change postdates the measured burst.

Both pilots exited normally, and the provider sealed
`checkpoint-340eb9ad26b94ef9a1c44fa8d40b33ad`, gzip SHA-256
`0c206b505246d14c215c767835c31db8f02faf56c5ed6b5b1027096572ae9dd4`.
The private provider result extract has SHA-256
`44fb3ffb005c0670008cc911184cb8103c849ba2fb1150a4d782c1d80390e83a`.

### Native cockpit after waking on local receipts

A separate real Bazzite BBS cockpit tested the pending-UDP wake change
against the same Fedora GOG authority, donor and twelve-worker rendering
settings as the pre-shot solo window above. The pilot held its seat and
stayed at rest. The normal remote movement timer remained enabled. For
the first 28 comparable native sends in each run, the bridge confirmed
**8 of 28 before the change and 25 of 28 with it**. Deadline misses fell
from 20 to 3. Median native-send-to-Python time fell from 99.69 ms to
7.47 ms, with a new observed range of 1.34–13.31 ms. The two cohorts
spanned 74.88 s and 110.44 s respectively. The comparison measures local
receipt handling, independent of server damage push delivery.

The planned 30-send cohort ended early. For sequence 70 the native
health reader returned `unknown` with `context_changed` shortly after its
deadline. The bridge received this result 7.96 ms later and fenced further
health writes. The exact context transition remains open. The pilot used
the normal exit without a second attempt. No weapon fired in this check.
All server damage-push counters remained zero. Both checkpoint pointers
selected `checkpoint-58cf13a5ae4645eb845ade58f1319a0a`. The offline
checker matched BBS's terminal accepted position to the marked save within
0.000183 m.

### A stock salvo delivered over the victim's combat connection

Two automated Bazzite Steam clients at `0b357565` joined the native Fedora
GOG server at `1221d3df` from the multiplayer menu. The server used FSR 1
Performance and four llvmpipe workers. Both pilots held their controls in
window 3. EST-929 aimed the stock Bolt Repeater at BBS-493 from 1,482.89 m
and fired once. At the trigger both ships were stationary and BBS had
2,366 shield and 3,600 hull.

| Server damage order | Shield on server | Shield in BBS's X4 | Trigger to client receipt | Trigger to native cockpit confirmation |
| --- | ---: | ---: | ---: | ---: |
| 1 | 2,340 | 2,340.000030 | 2.387 s | 2.526 s |
| 6 | 2,210 | 2,209.999998 | 3.583 s | 3.640 s |

Both corrections came from the direct combat connection (`damage_update`,
sequences 231 and 233). BBS decoded and staged both frames. Independent
ordinary health reads subsequently agreed. The hull remained at 3,600.
EST received six distinct confirmations with no retries. Its final receipt
arrived 2.373 s after its sender read the first direct contact. Its observer saw
one direct hit and attributed five further 26-point shield debits to that
hit under the internal two-pilot rule. This trial measured one-way fire
on the LAN. It did not measure reaction time under sustained crossfire or
on a remote Windows client.

The client now keeps its previously confirmed subscription when an
ordinary conditional health read times out on the same connection. A
regression test exercises that timeout with a late reply on a real
loopback socket. In the live trial, the client wait loop and Fedora
rendering settings also differed from the earlier nine-hit run. The
comparison cannot attribute the improvement to any one change.
The private victim timing extract has SHA-256
`3d0933a2c347ff14fac542ef1bd2352ee051b681ff49bc783aeeed30926d6889`.

The provider bound two recipients across two operations, staged both
updates and wrote both complete frames to the local relay. BBS confirmed
two cockpit updates. Over a 180.19 s sample with both pilots connected,
the Fedora provider averaged **3.70 logical CPUs**. Its median memory was
**7.21 GiB** and the peak was **7.27 GiB**. The native clock advanced
177.100 game seconds in 177.349 real seconds. This interval included the
approach, one short burst and time at rest.

Both pilots exited through X4. The provider paused and sealed
`checkpoint-384d68d06f6f4579b7dfb4d70e439d4c` with compressed SHA-256
`4ec04575cb5f4ee3af01c76ce1297bde52cca8ed65cf43ac2e94c15e67485079`.
Both checkpoint pointers agreed. An independent XML check found the
embedded marker and both final accepted positions within 0.00042 m.
After the requested server shutdown no owned processes or LAN listener
remained.

### Both pilots hit each other while firing

A second disposable world used the same donor and Fedora provider at
`1221d3df`. Both Bazzite clients at `0839ac86` acquired each other in
the stock HUD at 1,483.27 m. The two controlled ships were stationary at
2,366 shield and 3,600 hull. One coordinated input gave each cockpit a
120 ms primary trigger. Each X4 gun observer identified one direct hit
on the other pilot. Neither observer attributed any additional hits.

| Receiving pilot | Server damage order | Trigger to native shield decrease | Timing of the pilot's own outgoing receipt |
| --- | ---: | ---: | --- |
| EST-929 | 1 | 2.267 s | Pending for another 1.053 s |
| BBS-493 | 2 | 3.468 s | Received 1.343 s earlier |

Each shooter received one confirmation. Each victim received one direct
server update on its combat connection and read back 2,340 shield and
3,600 hull in X4. The timestamps use the two clients' shared host clock.
EST's confirmation fell within its own outstanding hit exchange. The
timings do not establish simultaneous engine impacts or the latency of
sustained crossfire.

Both launchers and the server completed normally. The confirmed
checkpoint `f131abce0ae244b0b8537414fade8e74` has compressed SHA-256
`2dbce80a324174f63ac63ed17e2b444678f882fa9c931a2fb74730363670a945`.
The marked save held EST's final accepted position and placed BBS within
0.12 m of its final accepted position.

### Sustained reciprocal fire

Two native Bazzite cockpits and the Fedora GOG server ran `77201d55` on
the LAN. Both pilots had a stock HUD lock on the other ship and full
shields at rest in Black Hole Sun V, 1,477.10 m apart. Each received one
650 ms primary-fire input. The guns recorded 60 Bolt firing events per
pilot. A firing event alone does not establish a hit.

| Shooter → victim | Debits observed during the shooter's window | Direct hits confirmed by the server | Victim's native confirmation after trigger |
| --- | ---: | ---: | ---: |
| EST-929 → BBS-493 | 25 | 1 (order 1) | 2.666 s |
| BBS-493 → EST-929 | 19 | 1 (order 2) | 3.862 s |

Each cockpit received an unsolicited damage update, independently reading
2,340 shield after its initial 2,366, with hull unchanged at 3,600. BBS
confirmed the decrease 1.082 s before its own outgoing exchange returned.
EST confirmed 1.312 s after its exchange returned. Each pilot received the
receipt for its direct hit once. The server delivered both native-read
updates without expiry.

**Whole-salvo attribution failed in both directions.** Both local windows
closed as `competing_attack` and supplied zero additional hits. The guard
can report this for a mismatch in the victim attack event or a different
weapon notification. The tested build did not distinguish those branches.
The counts of 19 and 25 include observed debits in the window and do not
establish who caused each one. An internal diagnostic on `4d9146ac`
records which cue fired and which comparisons failed, preserving the same
rejection.

After both stock exits the provider confirmed checkpoint
`checkpoint-1109276c66224e9ebc644f61e526a6c4`, SHA-256
`6e8803e65a058ac1b4c03c788cefb471c7745b22aa364d20a304a4a5dc62b567`.
The saved XML identified the other ship as the last attacker for each
pilot, with both attack records newer than the donor. Both shields had
already recharged before departure. The saved position matched the last
accepted EST position exactly and BBS within 0.502 m. Both clients, the
Fedora provider and the private display processes exited. The source
checkpoint hashes still matched after shutdown.

### One-sided control for the reciprocal salvo diagnostic

A single native Bazzite X4 process (Steam build 27093066) ran the
`4d9146ac` shooter cues on a copied world. HVC-420 fired from 850 m at
KHI-630. X4 identified 66 distinct stock Bolt projectiles and 44 shield
debits of 26. The target went from 2,366 to 1,222 shield and retained all
3,600 hull. The attribution window completed without either competing
attack cue. This was a local shooter observation. There was no receiving
pilot or network damage delivery in this control. Its shorter range and
one-way fire also differ from the two-pilot trial above.

The native census result has SHA-256
`2eaad7538ad49a80d11e84107c87b7a1872c09b551367a3cda5bdfbec0f6d95c`.
The engine log has SHA-256
`31362e2723d792217f55d8d43e9d5110596d9e26dc29b3aadfbd1096059cbd03`.

### A ship component ended the shield window during reciprocal fire

Two native Bazzite pilots using `5a631cb3` joined a fresh copy of the
same neutral Fedora GOG world served by `77201d55`. Both held their stock
primary guns for 650 ms at rest, 1,484.11 m apart. Each registered 60
firing events. The observer on BBS accepted 35 shield debits on EST.
The server returned 35 receipts across three batches and EST's cockpit
read 2,340, 1,508 and 1,456 shield. The first and last decreases arrived
2.174 and 6.412 s after input.

EST's observer saw 22 debits on BBS before declining the window. Its
`BurstAttacked` cue identified EST as the local shooter, a bullet as the
attack method and BBS as the registered victim. X4 supplied a component
as the event payload. Both its parent and its owning object resolved to
BBS. Only the exact payload-to-ship comparison failed. BBS received one
confirmed direct hit and read 2,340 shield after 3.372 s. Both hulls
remained at 3,600. Neither observer reported another weapon. The
preceding run did not capture these fields for its own two declines.

The provider saved `checkpoint-1876d7e884de40c6ad49ec3a4a6d1824` with
compressed SHA-256
`1841b734b9fb8c7d669269eefb12c700703b8f5c0e4555c7c5f3402ae98d6298`.
Independent XML inspection found a new attack from the other pilot on
both ships. Their saved positions matched the last accepted positions
within 0.001 m. Both game clients and the server exited normally.

### Both pilots joined the target-component trial before a connection dropped

Both Bazzite pilots received the private `337b42a6` observer setting and
initially acknowledged motion and full health. After the approach, EST
stopped acknowledging its own motion and health. Its remote ship playback
reported `playback_failed`. The provider's connection count fell from six
to three and EST's cockpit still responded to the Options menu. The
recording cannot establish which end closed the connection or whether
the playback failure caused it. No trigger was sent and the provider
recorded zero damage applications. This attempt provides no verdict on
the component rule.

During 30.003 s spanning 10 intervals with both pilots seated before the
first disconnect, native Fedora X4 consumed 3.719 logical CPUs on average
and its median resident memory was 6.790 GiB. Sampling used Linux process
CPU ticks and RSS every three seconds, including software Vulkan in X4.
This covers pre-fire flight with two pilots. It excludes other server
processes and makes no measurement of combat load.

Both clients exited and Fedora saved `checkpoint-4835841efe954b57afca3cdce6b97f92`,
SHA-256 `ccf81d91cfbd348cb9d517e46867307b627dc51f280ea64d5bdd693f3c110a81`.
The saved operational ships were 1,483.402 m apart in Black Hole Sun V.
Their attack metadata remained empty. The last confirmed native reads
showed 2,366 shield and 3,600 hull for each. This provides a stationary
starting point for a copied-world comparison without another approach.

### Stationary reciprocal fire with an attached target component

Fedora GOG X4 cold-loaded the preceding no-fire checkpoint and read its
embedded marker. Two native Steam clients on Bazzite joined from the
multiplayer menu. Both used `e47d3df1` with the opt-in combat code from
`337b42a6`. BBS-493 and EST-929 rotated to aim at each other. Neither
changed position over the shared observation window. At 1,483.402 m,
both held their stock Bolt repeaters for 650 ms with full shields.

| Shooter → victim | Confirmed hits | Victim cockpit shield (starting at 2,366) | Seconds to final decrease |
| --- | ---: | --- | ---: |
| BBS-493 → EST-929 | 36 (one direct, 35 additional) | 2,340 → 1,508 → 1,430 | 6.935 |
| EST-929 → BBS-493 | 1 direct | 2,340 | 3.840 |

Both shooters recorded 60 firing notifications. EST's victim-side cue
accepted one attached component after three shield debits. At the same
reported game timestamp, its window closed as `direct_overlap`. The
component notification contributed zero extra hits. This capture does
not identify the projectile or the damaged component in that second
notification. BBS's 36 hits all received receipts in batches of 1, 32
and 3. Both hulls stayed at 3,600. EST saw the first shield decrease in
2.520 s while still awaiting its own outgoing receipt. No impact receipt
was rejected or retried. The internal rule is therefore exercised in X4,
but full two-way salvo accounting remains open.

In the stationary 30 s before firing, native server X4 averaged 3.75
logical CPUs and 7.00 GiB median RSS. Three 3 s sampling intervals around
the trigger averaged 3.71 logical CPUs. These process samples include
software rendering and are too coarse to isolate sub-second combat cost.
The clients exited through the game menu and Fedora saved
`checkpoint-04a7f043a7d845e1a3e476b84d14e01b`, compressed SHA-256
`80801835d3fd35234333f86592a5c3fc7bc5bd39b50a2336be35e57d03f8b731`.
The save contained new reciprocal attacker records and both recorded
ship positions within 0.001 m. The client evidence summary has SHA-256
`b4c728026c9bde25ae3377b09e1cfc843ccadaf913aa88cb4efeec371d38c4c5`.

### Matching both callbacks on the stationary ship component

One Bazzite X4 process loaded a private copy of the same stationary donor.
A stock `shoot_at` action fired one scripted 0.9 s volley from EST at BBS.
The diagnostic at `e77d63c0` observed both callbacks on the same component
in window 1 and at the same native game tick. Both its parent and its
owning object resolved to BBS. The attacker was EST and its weapon had
the Bolt Mk2 macro. The second callback identified a different gun mount
on the same ship. Neither callback supplied an individual projectile ID.

The native observer ended the window as `direct_overlap` at two shield
debits. Across the whole volley X4 recorded 32 debits of 26. BBS went
from 2,366 to 1,534 shield, and EST stayed at 2,366. Each ship retained
3,600 hull and its sampled position. No network receipts were involved.
The wrapper subsequently reported `owned X4 process changed` before its
terminal completion callback, so the overall fixture failed. The game log
contains the callback comparison and final health readings before that
failure. The wrapper reported no remaining owned processes and the saved
donor still had its original hash. The native log has SHA-256
`3b57297a9180e32bbc1e70e0ba1242b2cecd9dc3766ef656ef1c682cff49ac46`.

### Both stationary salvos reach the target cockpits

A fresh Fedora GOG server at `77201d55` recovered the sealed neutral
`4835841e…` checkpoint. Both native Steam clients on Bazzite staged the
same three combat files from `5d78f80a`. Their private admissions enabled
the target-component rule. BBS and EST held their stock Bolt repeaters for
650 ms against each other on the LAN, 1,483.402 m apart and stationary.
Each shooter recorded 60 gun firing notifications. A notification alone
does not indicate whether that shot hit or missed.

| Shooter → victim | Confirmed shield hits | First lower shield in victim's X4 | Final shield in victim's X4 |
| --- | ---: | --- | --- |
| BBS-493 → EST-929 | 21 (1 direct + 20 attributed) | 2,340 at 3.406 s | 1,820 at 4.616 s |
| EST-929 → BBS-493 | 24 (1 direct + 23 attributed) | 2,340 at 5.695 s | 1,742 at 7.151 s |

EST's victim-side and shooter-side notifications identified the same
attached component in the same game tick. Its UI validated the second
Bolt mount and one paired notification at closure. That pair added no
hit. The independent stock shield debits accounted for all 24 of its
receipts. All 45 orders across both shooters were unique (1 through 45),
each booked 26 shield points, and neither client retried a hit. Both
cockpits started at 2,366 shield and retained all 3,600 hull. Timestamps
measure from input invocation on the shared Bazzite clock to the
victim's native confirmation. They include engine and application time.

Both clients recharged fully, exited through the game menu and cleaned
up. Both retained a `RuntimeError/poll_session` diagnostic without a
timestamp. The final normal exits and the in-session receipts are
independently recorded. The result covers this stationary shield-only
Bolt exchange. It leaves Windows over the internet, moving targets,
hull damage and mixed NPC fire open. The private client summary has
SHA-256 `45ddab80c633ec7239a6a853d9acc3b2d23c320f2fbe45dc9fe82678923a5382`.

The provider confirmed `checkpoint-065ee8efa471439d912f7e558e2d31a7` on final
departure. Its compressed SHA-256 is
`3e19ee047e4d10ecfd326da436d3861a1ebb4c0b97d4b6029f739e883933dc8a`.
Independent checks found the embedded marker, a new attack from the
other pilot on each ship and both final positions within 0.001 m. The
provider and its private display closed and the donor hashes matched.

### Where the two live salvos spent their time

Both native Bazzite cockpits used the same host monotonic clock. For each
row below, zero is the test driver's invocation of that ship's fire input.
The network columns come from the pilots' combat connections. The cockpit
columns come from independent X4 shield readbacks on the target.

| Shooter → victim | First exchange starts | First victim update arrives | First lower shield in cockpit | Final victim update arrives | Final shield in cockpit |
| --- | ---: | ---: | ---: | ---: | ---: |
| BBS → EST | 2.080 s | 3.281 s | 3.406 s | 4.475 s | 4.616 s |
| EST → BBS | 2.080 s | 5.628 s | 5.695 s | 7.026 s | 7.151 s |

Each shooter's first exchange included its direct contact and the rest of
its validated salvo. Interpolating between the client engine log's
host-clock samples puts the close of both observation windows around
1.67 s after input. Each sender was still waiting for its pending cockpit
shield read. Both started transmitting within 0.15 ms of that reply,
about 0.41 s after the window closed. At the other end, the victim's X4
confirmed each delivered first or final shield value within 67–141 ms.

The server processed the first salvo through order 21 before the second
through order 45. It issued four native damage operations and delivered
four target updates. In each salvo the directly identified first hit
qualified the subsequent shield debits, which X4 then applied as one
ordered group. These client-side measurements do not separate the time
waiting for the server from the time inside its engine.

### Where server X4 spent its time during reciprocal fire

Two scripted TLS pilots sent the 21- and 24-hit frames from the live
exchange above to a fresh copy of the neutral world. The Fedora GOG
server ran four software-rendering workers with stock FSR 1 Performance.
Revision `a3dbb9b4` recorded the operation boundaries on the provider's
monotonic clock. The senders' first writes were 0.083 ms apart. They
received all 45 confirmed receipts in two exchanges, after 2.406 s and
4.915 s. This replay used the real server engine and no client X4
processes.

| Orders (hits) | Frame received to operation start | Preflight | Ready to dispatch into X4 Mission Director | Dispatch to independent shield read | Read to confirmed receipt |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 (1) | <1 ms | 2 ms | 510 ms | 593 ms | 4 ms |
| 2–21 (20) | 1,112 ms | 2 ms | 576 ms | 596 ms | 16 ms |
| 22 (1) | 2,303 ms | 1 ms | 561 ms | 596 ms | 4 ms |
| 23–45 (23) | 3,467 ms | 2 ms | 725 ms | 602 ms | 17 ms |

Queue time is measured from receipt of each pilot's complete frame.
The server had already received the second frame when it began the
first salvo. Its first native operation waited 2.30 s for that salvo
to finish. Across all four operations most of the active time passed
between native preflight, Lua dispatch into Mission Director and the
per-target readback in X4. The table measures elapsed time across engine
updates, including scheduling. It does not measure CPU time in the stock
damage calculation.

Four native reads produced four delivered push frames. The last reads
gave EST 1,820 shield and BBS 1,742, both at 3,600 hull. An extra full
read confirmed EST at 1,820 and reported global settled order 45.
The private test wrapper expected its last target-specific damage order
21 and stopped before the extra BBS poll. The as-run result retains that
failure. The wrapper's global check has since passed a two-pilot mock.
The provider saved on final departure. An independent decode found the
saved marker and new reciprocal attacker records on both ships in
`checkpoint-a9a2acca8bf44575ba636cdf7010fcf8` (compressed SHA-256
`e491251056a9cf2d36e62ff2af60d1b2ec2906d3fd89b933b6e77ff6615ae638`).

### One native update per two-pilot shield salvo

The same two scripted pilots replayed the same 21- and 24-hit frames on
a new copy of the neutral Fedora GOG world. Server revision `cfc996f9`
enabled `--trial-paired-shield-salvos`. The only new in-game path in this
comparison was the server's two-pilot shield command. The first hit and
its attributed debits each kept their own stock damage call and receipt.
The script had to receive the shield-specific Mission Director results
and independently read the final target health to confirm those receipts.

| Same stock-hit inputs | Separate first hit and tail | Combined shield command |
| --- | ---: | ---: |
| Native commands for both pilots | 4 | 2 |
| First sender's 21 receipts | 2.406 s | 1.229 s |
| Second sender's 24 receipts | 4.915 s | 2.409 s |
| Independent final shield, EST / BBS | 1,820 / 1,742 | 1,820 / 1,742 |
| Individual ordered receipts | 45 | 45 |

The two scripted sends in the combined run were 0.181 ms apart. Both
target subscriptions received a single final update. All 45 orders
confirmed, and the final hull was 3,600 on each ship. The first frame
completed on the provider in 1.125 s. The second started its native
operation 1.126 s after arrival and completed at 2.305 s. Each native
dispatch-to-read interval was still about 0.6 s. The improvement came
from applying both parts of each frame in one engine update.

An optional extra poll in the test wrapper asked EST for changes since
global order 44. Its last possible damage was order 21. The service
correctly returned no changed state and the wrapper timed out waiting for
a fresh value. Neither extra full read completed. The two independent
native reads used for the target pushes and all damage receipts had
already completed. The provider and its display exited normally. Its
marked final save, `checkpoint-aa6536dc1f2c4482b5e8c65f888f9ffa`,
contained both expected positions and new reciprocal attacker records
(compressed SHA-256
`76f97044bea0aecd8f029841df0a474f623da7d1b6444ff3013846ce45705b40`).

#### A salvo spanning two transport frames

A loopback TLS check exercised the ordinary combat sender and server
with a modeled, already complete burst of one direct contact and 63
additional Bolt shield debits. Both pilots had active motion grants in the
same sector. The test deliberately lost the first reply after the server
settled hits 1–32. On reconnect the shooter received the original 32
receipts. Hits 33–64 then used the same direct contact. The damage adapter
ran twice, once for the combined first frame and once for the continuation.
The final modeled shield was 702 from a starting value of 2,366. Each of
the 64 hits had its own order and the hull stayed at 3,600. This checks
transport and accounting with a simulated damage adapter. A live 64-hit
salvo on Fedora remains unmeasured.

### Ordinary pilots sent each direct hit before its shield window closed

A fresh four-worker Fedora GOG server enabled the same combined shield
command. The two ordinary Bazzite cockpits held their stock Bolt triggers
once at 1,483.402 m separation. The measured input interval was 0.694 s.
Each X4 instance emitted 60 firing notifications. BBS validated its direct
hit plus 23 further shield debits. EST validated one direct hit plus 28
debits, including a paired component notification that contributed no
additional damage. All 53 individual orders confirmed once.

| Shooter → victim | First direct request | First lower shield in target X4 | Final shield in target X4 |
| --- | ---: | --- | --- |
| BBS → EST | 0.983 s | 2,340 at 3.607 s | 1,742 at 8.844 s, independent health poll |
| EST → BBS | 0.879 s | 2,340 at 2.384 s | 1,612 at 5.771 s, damage update |

Times start at each ship's fire input. Both shooters sent the first hit
before their own X4 validated the rest of the salvo. The source log
placed the direct hit and the validated end of the window approximately
0.72–0.73 s apart. After receiving the direct hit's receipt, BBS waited
another 0.797 s and EST 2.000 s before starting the exchange for its
remaining hits. The server received four requests and executed four
ordinary operations of 1, 1, 28 and 23 hits. **The single-command live
test did not pass.** The faster time measured with preassembled frames
has yet to be demonstrated in normal cockpits.

For the last operation the provider confirmed EST's independent
readback, but had no eligible recipient bound before writing. Across
four operations it bound three recipients, staged three updates and
wrote all three to the relay. None expired there. The clients accounted
for each delivered frame. EST received order 2, and BBS received orders
1 and 30. EST's later full health read at global order 53 supplied the
missing final shield. The counters identify the stage that missed the
recipient, but cannot distinguish a missing subscription from an
ineligible pilot pair at that instant.

During the 24 s before firing, the provider cgroup averaged 3.735 logical
CPUs with 7.108 GiB median memory. The 18 s window around firing and
delivery averaged 2.968 logical CPUs and 7.313 GiB median memory. Those
intervals include idle time and are too coarse to isolate damage cost.

Both pilots recharged to 2,366 shield and departed through the game.
The server saved BBS within 0.375 mm of its accepted position and EST at
its accepted position. The independent decode of
`checkpoint-da54a815b6c8429b97ed4afd2d437f70` found its marker and new
reciprocal attacker records. Its compressed SHA-256 is
`914f8a07c4793e9d9e9fc7497368478938701a0cd24423ff3669acebdb3e3e81`.
The original world and both ordinary player profiles remained intact.

### First moving PvP approach ended before either pilot fired

Two ordinary Linux cockpits joined a fresh Fedora GOG copy of the neutral
BBS-493 / EST world with the two-pilot shield option active. BBS accelerated
toward stationary EST. Its stock throttle passed through 34.8–66.0 m/s
during the approach. The driver also required three almost equal speeds.
The smallest spread among otherwise eligible groups was 5.50 m/s against a 3.5 m/s limit.
The driver withheld both triggers and braked. Both ships then read zero
velocity, 1,326.3 m apart. BBS had moved 157.1 m including braking. The
two cockpit logs contained zero Bolt firing notifications and zero direct
hits. Moving PvP and its damage delivery times remain open.

Both pilots exited normally, EST first. Fedora paused and saved with
zero native damage operations. The copied departure checkpoint was
`checkpoint-e8abf41cc7dd4aa59546566a1b4c76df`. Its CURRENT and
CONFIRMED pointers match. Independent inspection verified the embedded
marker `9760b8e990fb5559f8b2f640c30dfc06` and compressed save SHA-256
`ef6e60cc2ba8d9158510e21f9c15a2595511bbf48a10f58cd735e4f103618840`.
EST's saved position matched exactly and BBS was within 1.3 cm of its
last acknowledged position. The protected donor retained its original hash.

Development stopped here at the operator's request. The last completed
travel trial and its verified world are recorded under [Waking the
observer on motion](#waking-the-observer-on-motion-during-a-stock-travel-turn).
The outstanding combat decision is whether to send a validated salvo
tail before a routine shield read while retaining immediate first-hit
delivery, or briefly delay the first hit to assemble one frame.

### Timing damage updates from X4's final shield read

The Fedora GOG server at `e6698eac` used the opt-in
`--trial-damage-readback-time`. Two scripted TLS pilots joined a new
copy of the same neutral donor and verified their individual download
hashes and embedded markers. No client X4 process ran in this trial.
The shooter replayed one previously recorded direct Bolt hit followed by
25 attributed shield debits. Native server X4 confirmed all 26 in order.

The victim first read 2,366 shield and 3,600 hull. It then received two
unsolicited damage updates over its combat connection. At order 1 it
received 2,340 shield and at order 26 it received 1,690. The conservative
upper bounds on age since the native read were 72.55 ms and 84.06 ms at
the receiver. Both updates used a verified native read timestamp. Neither
operation exceeded the previous two-second threshold at staging. A local
service regression separately verifies delivery after a three-second
operation when the final read is only half a second old, and expiry when
that read itself reaches two seconds.

An exact retry of the 25 IDs returned their original receipts. A separate
health poll still found revision 26, 1,690 shield and 3,600 hull. The
server saved and paused after the last pilot left. The confirmed
checkpoint `830df1c55eaf43aca3ed97cd371ce235` has compressed SHA-256
`3d49994f6a890cf1d2061e018193f6532d03338b87b0183df61e2f9e19a0c92e`.
The private replay result has SHA-256
`3d0b9820c30f396ae4df9d8b55daff8dac2b9a877b709b58b13e01175b1e51a9`.

#### A delayed operation with a fresh native read

A separate disposable provider copy introduced a measured 2.050099 s
queue delay before the first private impact command reached X4. Its normal
four-second native confirmation deadline and the two-second damage-update
lifetime stayed in force. The production launcher contains no injected
delay. Two scripted TLS pilots joined. The shooter sent one direct hit.

The provider received the verified native reply **2.991574 s** after the
operation began. X4's independent health read was only **2.330 ms** old
at that point. The scripted victim received revision 1 on the combat
connection with a conservative age bound of **82.807 ms**. Its subsequent
independent query agreed on 2,340 shield and 3,600 hull. Starting the
two-second lifetime at dispatch would have dropped this update before
the first byte. The measured 3.110 s from the reporter's send to the
victim's receipt includes the deliberate queue delay.

The provider counted one fresh readback after a slow operation, one
complete frame written and zero expiries. Both pilots left and the server
sealed checkpoint `37328b16c335476a9c4a9fff3ac7dfce`. Its compressed
SHA-256 was `c032d72b48e9e4877f005065bc19f373dd896fd5a89eb316f6547c6ba6bd2e2a`.
The checkpoint marker and both final positions matched. The provider
exited cleanly.

## Timing a stationary pilot's native position check

One scripted pilot reserved BBS-493 through the normal TLS endpoint and sent
its saved position every 4.5 s. The Fedora laptop ran the native GOG game
with four llvmpipe workers. A private opt-in trace matched each local request
across the server process, X4 UI and Mission Director by request ID on the
same monotonic clock. All eight running reads matched. X4 already held the
requested position in every case, so this run exercised the read path only.

| Interval, eight reads | Minimum | Median | Maximum |
| --- | ---: | ---: | ---: |
| Server UDP dispatch to UI issuing the MD request | 1,064 ms | 1,241 ms | 1,462 ms |
| MD request to entry into the UI reply callback | 1,451 ms | 1,480 ms | 1,727 ms |
| Callback entry to native UDP send completion | 0.174 ms | 0.184 ms | 0.207 ms |
| Native send completion to Python receiving the reply | 0.128 ms | 0.136 ms | 3.745 ms |
| Python receipt to freshness recheck | 0.039 ms | 0.040 ms | 0.055 ms |
| Server dispatch to freshness recheck | 2,595 ms | 2,760 ms | 2,933 ms |

The 3 s freshness budget begins at sample acceptance, before dispatch. The
longest inspection alone consumed all but 67 ms. All eight source samples
were fresh at recheck. The Lua adapter reads its nonblocking socket on each
eligible X4 UI update and issues the MD request in the same update. The
trace does not distinguish time awaiting that update from work earlier in
the update. Nor does it separate MD scheduling from cue execution.

After the pilot disconnected normally, the independent paused read and
saved XML placed BBS within 0.18 mm of each other. Both store pointers
selected `checkpoint-6eaff5bf4cdf46cb83bbbd8a3f6f1487`, with verified
marker and compressed SHA-256
`a1472b256d5943d1ec8254db51492207e5611e99905d4ed4cbb0e446bab4f41d`.
The private correlated timing table has SHA-256
`2ba81cd1a472c60a512444e4180e714047fb369eea581e72502e47bf316f62e8`.

### Rendering workers, simulation speed and CPU demand

A second GOG instance restored a separate copy of the same donor after the
first stopped. The same scripted pilot sent eight positions at the same
interval. Removing the llvmpipe worker override allowed Mesa to use all
12 available logical CPUs. All eight inspections passed with either setting.

| Stationary pilot | Four workers | Twelve workers |
| --- | ---: | ---: |
| Median dispatch to native issue | 1.241 s | 0.629 s |
| Median native issue to MD callback | 1.480 s | 0.933 s |
| Median dispatch to freshness check | 2.760 s | 1.567 s |
| Slowest dispatch to freshness check | 2.933 s | 2.136 s |
| Game seconds / real seconds over the observed interval | 28.000 / 42.031 | 38.519 / 38.959 |

With twelve workers, the scoped server processes including X4, Python,
Xvfb and session helpers averaged 10.282 logical CPUs over 30.093 s.
Native X4 including its renderer accounted for 10.184. Median cgroup
memory was 6.176 GiB. The four-worker stationary run lacks a matched CPU
and memory sample. This result measures one stationary ship on this
Fedora laptop. It gives no four-player capacity estimate. More renderer
workers improved the speed at which X4 advanced the world, bringing this
short interval from 0.666 to 0.989 game seconds per real second.

Both store pointers selected `checkpoint-3b1d087dbaf84415820d1a666a76c060`.
The marker and the saved stationary position verified. The private
comparison table has SHA-256
`d52dda663a70e74f359b70fd6f24db215d91354545365ba74414d350674f3b86`.

## Two native pilots in travel drive with twelve rendering workers

BBS and XNA joined another copy of donor `26136d25…` from separate Bazzite
Steam game processes. The observer alone enabled the 5,000 m/s velocity
trial. Two stationary preflight checks found no recent radar readback. A
small stock steering adjustment restored contact, and the same identity,
settled heading, course clearance and braking checks passed. BBS engaged
travel drive once. It covered 40.223 km before stopping. For sequence 4868
the pilot reported 2,612.97 m/s and XNA read back 2,607.26 m/s in its
native radar. Both machines ended at zero speed. On their shared host
clock, the median equivalent lag above 1,000 m/s was 269 ms over 34
brackets and the maximum was 419 ms. Greater server throughput did not
remove the playback delay observed in the four-worker flight.

XNA left first. BBS continued holding its seat and publishing the stopped
position. The server verified six position writes and rejected two
samples after inspection for exceeding three seconds. At the final pause,
its independent native MD and UI checks placed both ships at their final
acknowledged positions. The saved register, compressed hash and embedded
marker independently checked against `CURRENT` and `CONFIRMED`.

| Ship | Final acknowledged sequence | Paused native read sequence | Distance from accepted position in saved XML |
| --- | ---: | ---: | ---: |
| BBS-493 | 6,188 | 6,188 | 0.000482 m |
| XNA-002 | 3,232 | 3,213 | 0 m |

XNA remained stationary, so its earlier fresh read matched its final
position even though sequence 3232 expired. The provider reported each
last sequence but its frozen trial build did not export the XYZ or
window fields added later. To keep the worker comparison on the same
runtime, all three trials used the same staged provider. Its motion
service matched `21aed160`, and its four pose-trace files matched
`c58524f6`. For the offline comparison, each sequence was
matched to its client-recorded acknowledgment. The confirmed checkpoint
was `checkpoint-208e633e4049484bb0825c7f2afd7a8d`, gzip SHA-256
`3e523d027547709903d9c0b365d1be945eca093058598ef49214c1fe6a974b21`.
The stock flight summary has SHA-256
`725e614b48bc3fe9f5994c970ca7528ec566a8caba8af2f4acf96c8ab5ac183f`.

A fresh GOG process subsequently loaded a separate sealed copy, stayed
paused and resolved both registered ships before admitting anyone.
BBS's native UI read its final position exactly. MD read it within
0.000483 m. XNA's two native reads matched its stationary position
exactly. The original source seal was unchanged after shutdown. The
checkpoint hash, observed load marker and both ship readings identify
the tested state. The engine did not supply an independent file hash.

### The other pilot's radar follows a stock travel-drive turn

Two ordinary Linux menu pilots joined the Fedora GOG server on a copy
of `26136d25…` in Black Hole Sun V. The server used FSR 1 Performance
and four software-rendering workers. BBS-493 accelerated along a surveyed
course while XNA-002 stayed at its initial position. At 1,100 m/s the
driver sent one stock left-steering input. The source peaked at 1,279 m/s.
Three radar readbacks can be matched to source samples at or above
1,000 m/s during the steering and before the brake.

| Change between matched source sequences 1801 and 1810 | BBS cockpit | BBS on XNA's radar |
| --- | ---: | ---: |
| Ship heading | −14.58° | −13.78° |
| Direction of native velocity | −7.901° | −7.901° |

Both ships' readings show the bow turning faster than the direction of
travel. A separate same-host comparison measures the observer's position
against the source position at that instant. Among seven radar samples
above 1,000 m/s the median along-course gap was 315 m and the largest
cross-course error was 11.2 m. The six brackets also travelling faster
than 1,000 m/s on the source clock give a median equivalent delay of
273 ms (270–289 ms). These logs measure ship movement inside the clients.
Human perception of the turn and Windows internet playback remain open.

The predeclared full maneuver **did not pass**. The first reading beyond
the 16° heading limit was 16.29° at sequence 1811, so the driver braked
before the planned observation ended. All 199 source positions stayed
inside the surveyed volume. Both native cockpits subsequently agreed
on BBS's stopped position and zero velocity, after 11.36 km. The flight
was not repeated. The two regular game processes exited normally. Both
launcher results also contained the undated `RuntimeError/poll_session`
diagnostic seen in the stationary combat run.

The final departure produced `checkpoint-167ab937469b49e9a3aeb2413cd454e9`
(compressed SHA-256
`8e54e39d204078cc3c1c8516609c61fb55c9de7e00ada7004d1ac6a01709b618`).
The paused server's two native readers and the independently decoded
save placed BBS 0.721 m from its final acknowledged position, within the
1 m write tolerance. XNA matched exactly. Five native position writes
were verified. No sample needed promotion under the stationary-successor
rule. The provider stopped and its original world remained sealed.

### Waking the observer on motion during a stock travel turn

The same Fedora GOG server configuration and original donor hosted the
same two Linux pilots for one more flight. Only XNA-002, the observer,
used `--trial-motion-wake`. The real participant wait in XNA included
the connected movement socket. BBS-493 used the ordinary timer. Both
pilots still sent and received data through the production menu path.
The steering input, 16° heading guard and 24 km corridor were the same
in both runs. Both ended early at the heading guard.

| Native measurement | Timer observer | Motion-woken observer |
| --- | ---: | ---: |
| Source peak speed | 1,279 m/s | 1,259 m/s |
| Median age of the position on radar above 1,000 m/s | 274 ms (273–277, n=6) | 180 ms (178–181, n=6) |
| Median distance behind the moving ship above 1,000 m/s | 315 m (n=7) | 210 m (n=6) |
| Source capture to observer Lua while accelerating at 10–1,000 m/s | 164 ms | 98 ms |
| Source and radar change in direction of travel while steering | −7.90° / −7.90° | −10.98° / −9.52° |

For position age, both cockpits used the same Bazzite monotonic clock.
We located each native radar position on the recorded source flight by
projecting it onto the line between **consecutive** source captures. We
accepted a unique interior match within 750 ms of the read and a maximum
capture gap of 300 ms. Positive age measures how long ago the pilot passed
that point. The largest distance from the fitted line was 2.33 m with the
timer and 3.55 m with wake. One timer reading above 1,000 m/s lacked a
matching segment. Independently dividing the same-time along-track gap by
the local source speed gave median delays of 273 and 179 ms.

The acceleration comparison paired 27 readings per flight within 50 m/s.
Each flight supplied three high-speed steering readbacks including the
interval between releasing the key and braking. The paths differed slightly.
These measurements include the cockpit's 150 ms interpolation setting.
The figures describe movement inside X4 on a LAN. Display latency, Windows
internet playback and faster turns require separate measurements.

Over 23.985 s the wake observer's process group averaged 2.20 logical
CPUs, including 2.00 for X4 and 0.186 for the pilot's Python process.
The timer flight did not capture matching CPU counters. BBS had different
duties as the moving pilot and cannot supply that missing comparison.

Both games read BBS at the same endpoint and zero speed after 11.22 km.
Both pilots left through X4. The provider confirmed five native writes.
An independent decode of the marked departure save placed BBS 0.217 m
from its final acknowledged position and XNA at its original position.
The checkpoint was `checkpoint-f1c67fd8b48c4b58bf15d1d21f6ea54c` with
compressed SHA-256
`6743903fc95a9d83bb38842df2175c47a3a02383696061a574f883cbe855abc4`.
The original world retained its hash and the test provider shut down.

### Where the server spent its CPU time

During a 16.008 s interval with both pilots connected, X4 used 166.54
CPU-seconds, equivalent to 10.40 logical CPUs. Its twelve llvmpipe threads
accounted for 155.70 CPU-seconds, about 93.5% of the process total. The
remaining 42 threads together used 10.77 CPU-seconds. All 54 sampled
threads retained their identities. An overlapping 14.040 s scope sample
measured 10.49 logical CPUs for the server and its helpers and 7.28 GiB
median cgroup memory. Two native clock witnesses inside the thread sample
advanced 5.84 game seconds in 5.85 real seconds. This describes the two
pilots in this scene. Load during a fleet battle or a four-player session
on a different host remains open.

The private Xvfb root was 640×360. The effective X4 top-level window was
1280×720 even though the game profile requested 640×360 windowed. X11
geometry alone cannot establish the engine's internal rendering resolution.
A separate four-worker GOG load changed only the unattended profile's
`fullscreen` field. After X4 loaded the donor marker the root remained
640×360 and the X4 window remained 1280×720. The test stopped there,
before pilot admission. The private thread sample has SHA-256
`382007c5bca45d785c00519aac8f41912d69850ae9aef75574de9790e5e15595`.

## Server display size on Fedora

The Fedora GOG server restored the same stationary BBS donor using twelve
llvmpipe workers and the same eight scripted position probes. The Xvfb
screen and the windowed X4 profile both requested 10×10 pixels. The virtual
screen really measured 10×10. After loading, X4's own window measured
1280×720. Its X11 `WM_NORMAL_HINTS` declared a minimum of 1280×720.

| Matched workload | 640×360 virtual screen | 10×10 virtual screen |
| --- | ---: | ---: |
| Actual X4 window | 1280×720 | 1280×720 |
| Server cgroup, mean logical CPUs over about 30 s | 10.282 | 10.290 |
| Native X4 process, mean logical CPUs | 10.184 | 10.189 |
| Median cgroup memory | 6.176 GiB | 6.431 GiB |
| Game seconds per real second | 0.989 | 0.987 |
| Fresh native position checks | 8/8 | 8/8 |

Shrinking the virtual screen and requested profile provided no measurable
CPU saving in this comparison. The tiny-screen server saved and shut
down normally. The marker and BBS's unchanged position verified in
`checkpoint-07ec5d891a924834babaec3d8882d589`. The comparison table
has SHA-256 `7ac21bc65863148ef16b1bcd2c3b72eb571906355e6dcab634f4f31aebb97a4f`.

A fresh private X server without a window manager allowed one direct
X11 resize before pilot admission. The verified game window measured
10×10 immediately after the resize, then 1280×720 at both the two- and
eight-second observations. The same game process owned the window at
each measurement. The test stopped before admission. This rules out a
one-time window resize as a durable way to obtain a 10×10 GOG server
window on this setup.

### Stock FSR 1 in the software-rendered game

On the standard 640×360 virtual screen, a private GOG provider profile
requested `upmode=fsr_performance`. After the donor marker loaded, X4's
own `IsUpscalingOptionSupported` and `GetUpscalingOption(false)` calls
confirmed support and the active stock mode. X4 still had a 1280×720
window. The earlier reference profile omitted `upmode`. Its effective
runtime mode and the game's internal render-target sizes were not recorded.

| Twelve workers, same stationary pilot | Earlier reference | FSR 1 Performance |
| --- | ---: | ---: |
| Server cgroup, mean logical CPUs over about 30 s | 10.282 | 7.284 |
| Native X4, mean logical CPUs | 10.184 | 7.192 |
| Median cgroup memory | 6.176 GiB | 6.282 GiB |
| Game seconds per real second | 0.989 | 1.000 |
| Median native position dispatch to freshness check | 1.567 s | 0.665 s |
| Slowest dispatch to freshness check | 2.136 s | 0.873 s |
| Fresh native position checks | 8/8 | 8/8 |

FSR used 29.2% less server CPU in this workload. The last departure
produced a confirmed save, `checkpoint-499ff06a1785456d89809ba203f722fa`,
with the expected embedded marker and stationary ship position. The
private comparison has SHA-256
`9c95f66a868678ea7d5865f19a234d17e155af1cb41d69dda8b4a64f0c18a9a2`.

The native server launcher at `08a16bf3` then restored the same donor
with `X4_AUTHORITY_GOG_FSR1_PERFORMANCE=1` and
`--trial-llvmpipe-four-workers`. The generated provider profile requested
FSR 1 Performance. An independent read from X4 again confirmed the mode
was supported and active, and four llvmpipe threads were present. In a
30.030 s sample the server scope averaged **3.576 logical CPUs** and its
median memory was **6.142 GiB**. X4 accounted for 3.559 logical CPUs.
The clock advanced **36.932 game seconds in 36.975 real seconds**. All
eight native position inspections remained fresh, with median dispatch to
recheck of 1.004 s and maximum 1.197 s. The historical four-worker run
advanced 0.666 game seconds per real second. Its source tree was older
and it lacks a matched resource sample. These short measurements cover
one stationary scripted pilot and do not establish hosting capacity for
a four-player battle.

After the final disconnect the server exited cleanly. The confirmed
checkpoint `8b8616632af747abbc95e154f7822eb8` had compressed SHA-256
`a0544b3af2f23ada2a5724db87758e6a36a8ec483183cd3f2b668f59359824be`.
The offline checker compared the original provider's own accepted
coordinates with the marked save and found 0.000182 m error. The private
measurement table has SHA-256
`690fd67c25a09356385c1a30a3776be23fdcc59fb12a20b711025fc64e3bda82`.

## Cold restart after a real duel and return through the saved menu entry

A fresh Fedora GOG provider on `d2e6c0e0` reopened the confirmed
[reciprocal duel checkpoint](AUTHORITY-MOVING-PVP-20261204.md#projectile-flight-and-damage-latency-with-two-native-cockpits)
`d4fdc8e9ddde4e2fb624f71579f4934f`. X4 confirmed the saved marker and
paused before checking all 5,055 registry entries in 79 native batches.
A Bazzite Steam client on `56668321`, with the menu redraw fix, joined
through the copied saved entry at the same address and port. The live
TLS certificate matched the previous pin. The pilot entered the existing
password and selected BBS-493 without a new trust prompt or invitation.

BBS-493's first controlled native position was 0.000122 m from its last
duel position. In 419 native samples it remained stationary, with zero
flight or weapon input. The first local read before health synchronization,
the fresh server read and the confirmed cockpit read each showed full
shield (2,366) and hull (3,600). The earlier duel read had shown about
1,794 shield and 3,600 hull. The saved last attack preceded the source save
by 116.672 game seconds. The save XML omitted numeric health, so the
evidence does not establish when the shield refilled.

The pilot returned to the main menu and exited normally. The last
departure advanced the provider's confirmed checkpoint to
`c87963839d4449679f730f6b0dd06cdc`. The stock source validator accepted
the new marker, format-3 registry and checkpoint after clean shutdown.
The source and successor store exactly the same BBS-493 position in
Black Hole Sun V. The provider confirmed eight native health reads and
recorded zero damage operations. Both native processes closed cleanly,
and the provider listener closed. The new save's compressed SHA-256 is
`66a8a5902705e90730b51e9a2ab329b927628fb81f96c825a0aa46970e04bcac`.

## Fedora cold reopen of an ordinary jump-gate departure

Fedora GOG X4 9.00 build `59740224715189014` cold-loaded the unchanged
[Run 07 departure checkpoint](AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md#verified-ordinary-gate-movement-and-departure-save),
`ab4e77fb08fe477ca55e990817eec479`. That save followed a real stock
HVC-420 jump from ZGH-239 to NEL-546. The base-game CPU-only provider
used its existing `--verify-company-pose` mode and confirmed the saved
marker, paused world and native format-3 registry.

The independent UI and Mission Director reads resolved the moving ship
from its saved registry entry in the destination sector
`cluster_01_sector002_macro`. HVC-420 was 0.198 mm (UI) and 0.258 mm
(MD) from the independently parsed save position. This run verified
HVC's saved movement receipt. It opened no client endpoint, admitted no
pilot, and published no new checkpoint. The original and staged source
files remained byte-identical. The provider closed with exit code 0
and no owned processes remaining.

## Resource use during the return to HVC-420, 15 December 2026

The [one-pilot rejoin](AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md#returning-to-the-saved-ship-through-the-multiplayer-menu)
used twelve llvmpipe workers and FSR Performance on the Fedora laptop.
The service remained expensive while waiting for the first pilot.
Pausing the game did not make this process idle.

| Interval | Seconds measured | Service CPU equivalents | Of which Python | Peak sampled group memory, GB |
|---|---:|---:|---:|---:|
| Ready with no players | 95.011 | 6.720 | 0.015 | 7.281 |
| Preparing the ship list | 70.017 | 7.076 | 0.512 | 7.466 |
| One stationary pilot | 25.017 | 6.610 | 0.020 | 7.796 |

CPU equivalents are cumulative CPU seconds divided by elapsed time.
Group memory includes the service's helpers. The table uses complete
five-second sample intervals and excludes five seconds on either side
of the menu’s waiting-for-world event and before ship selection. The initial
clock comparison bounded the host difference within 0.16 s. During
the running window the server reported 31.683 game seconds in 31.668
wall seconds between its second and last clock readings. The CPU
sample interval falls inside those readings.

These short intervals cannot identify individual threads or predict
four-player capacity. Keep earlier four-worker measurements separate
because they used other worlds or activity. The raw counters are in
`.local/fedora-rejoin-be49056e.fkFTCJ7W/`. The phase calculation and
input hashes are in `.local/return-motion-offline.vst4WC3X/rejoin-phases.sha256`.
