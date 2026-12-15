# Two observers of one registered NPC, 15 December 2026

The private Fedora provider at `f88d7326` ran GOG X4 against an isolated
copy of checkpoint `78555635c9134a019dbe794352b6dacb`. Two scripted Linux
participants received the same shield loss and regeneration from MFQ-419.
Build `449f4992` for the human flight test is unchanged.

## What ran

The Linux provider used Xvfb, software Vulkan and a loopback-only TLS
listener. The existing base-game save contains two company ships in Black
Hole Sun IV, registry indices 1073 and 1074. Each participant reserved a
different ship, downloaded the current checkpoint, verified its digest,
and checked the selected NPC against the saved registry of 5,048 entries.

The provider ran the game. Both participants were Python processes on
Fedora. They simulated the load, pause and resume callbacks, selected a
view of NPC 943 in that sector, and read the diagnostic stream. In the
second run they also submitted stationary helm samples and one synthetic
direct hit each. The provider had no player position writer enabled.
There was no rendered client, weapon capture, automatic target selection,
Internet hop or Windows runtime in this experiment.

## Measurements

| Phase | First participant | Later participant | Shared readings | Disagreements |
| --- | ---: | ---: | ---: | ---: |
| Late join and staggered departure | 46 | 22 | 22 | 0 |
| Rejoin and two direct hits | 105 | 96 | 96 | 0 |

Both runs used the same continuous provider process. During each late
join the first participant saw the old stream end, the world pause, and
a new generation begin after checkpoint verification. In the first run
the first participant received three readings before the pause and 21
more readings after the last common sequence. Its second offer after the
empty-world save contained both ships again.

Each comparison used the same generation and sequence. The actor index,
code, sector, provider capture time, shield and hull matched. Both clients
observed the following changes in the second run.

| Shared sequence | NPC shield | NPC hull |
| ---: | ---: | ---: |
| 1–4 | 5,750 | 6,400 |
| 5–9 | 5,724 | 6,400 |
| 10–78 | 5,698 | 6,400 |
| 79–81 | 5,711.56 → 5,728.80 → 5,745.93 | 6,400 |
| 82–96 | 5,750 | 6,400 |

Each pilot used local hit number 1. The second submitted its hit only
after confirmation of the first. Server-X4 applied two direct 26-point
hits in orders 1 and 2. Elapsed time from each scripted submission to
that sender's first changed NPC reading was about 416 and 414 ms.
Receipt times were 828 and 415 ms. These are two local observations,
with no input, projectile flight or rendering delay included.

The provider recorded 151 native NPC poses with 151 health readings,
146 velocities and three verified resumptions. The last departure
produced a confirmed paused checkpoint. Its save SHA-256 was
`3ff3d411c5a42524b9a4e287b486a3c655fbe8911fc727573573c203bfb12e54`.
The isolated user service stopped successfully with zero owned processes
remaining. A cold reload of this particular save remains untested.

## Development switches and boundaries

Use `--trial-npc-health` with `--observe-registered-npc 943 MFQ-419` on
the provider and the private Linux observer. The provider also needs
`--company-combat` for its existing X4 health reader. Use the base game,
Company movement and a verified checkpoint. The read-only observer records
`npc_health_samples` and `last_received_npc_health` in its diagnostics.
It does not set local health or update a player's HUD. Both scripted
participants used the motion and combat library APIs directly.

The reading rides on the same visible pose. A missing read leaves that
pose without health. A new admission requires a new checkpoint marker,
matching owner and identity, a new motion generation and a fresh capture.
The trial does not enable inferred multi-attacker hits. A separate local
TLS test with a simulated world verified that a repeated direct hit did
not debit the shield again. Another exercised view loss, coalescing,
a mismatched ship code and a client without the new capability.

Private evidence is under `.local/npc-health-f88d7326.vvvrqvk7/`.
The SHA-256 of `confirmed.sha256` is
`f335f75a30568a24cb17244df4bc4560123e77620ca9282c2b948ea3ff08e32c`.
The next client-side check is to compare these readings with the actual
in-game target display while preserving the player's own cockpit health.

## Subsequent client diagnostics

The Windows fixture accepts the same Python switch. Its PowerShell
equivalent is `-TrialNpcHealth` with `-BaseGameOnly`, `-CompanyMotion`
and `-ObserveRegisteredNpc 943,MFQ-419` in the diagnostic launch path.
This option is outside the Windows main-menu build for the evening test.

The observer now associates a reading with a pending position separately
for each local view. A matching local `SEEN` adds `server_npc_health` to
that slot's confirmed pose in the diagnostic report. This confirms only
the position and identity on that client. The ordinary local datagram
still contains just the pose. A missing or mismatched local confirmation
leaves the reading in the network diagnostics alone.

A separate test exercised the reconnecting client, pinned TLS and an
authenticated loopback UDP stand-in for the X4 overlay. The observer
reported zero confirmed positions before the local receipt and one
position with the expected server health afterwards. Foreign UDP packets,
a wrong ship code and a stale reading did not produce a match. The seven
affected observation and combat suites passed 119 tests on Linux.
The Windows fixture arguments and Python lifecycle ran with simulated
platform calls. The Windows-only PowerShell test was skipped on Linux.

## Paused checkpoint, 17:04 CET

The private NPC health switch now also requests a read-only local X4
measurement when the client acknowledges an observed pose. A valid
`SEENHP` can pair that local reading with the server reading for the
same confirmed pose. The two captures can occur at different game times.
Unavailable local health falls back to the ordinary pose receipt. No
local damage or display changes are applied.

The focused Python run passed 102 tests. The LuaJIT map and radar
fixture also passed. The new local measurement has yet to run in a
native client. On resume, compare the local and server readings on an
isolated Fedora GOG and Bazzite Steam pair. Keep the operator's 449f4992
playtest and public listener separate. No new native session was started
for this step.

## Native observer on Bazzite, 17:42 CET

At `93030238`, a private Steam client on Bazzite joined a GOG server on
Fedora over the LAN. The pilot controlled ship 1073. Its X4 radar verified
MFQ-419 at 1,897 m, then again at 2,955 m after a second participant
joined. The second pilot was a Python script on Fedora, reserved ship
1074 and submitted one synthetic hit for 26 points.

The Steam client matched 188 local health readings with 188 server poses.
The script received 148 readings. For all 143 sequences they had in
common, the two participants agreed on NPC identity, sector, server
capture time, shield and hull. Five script readings had no corresponding
native receipt. No delivery guarantee follows from this comparison.

The server confirmed exactly one hit. Its shield fell from 5,750 to
5,724, regenerated through 5,730.47 and 5,747.00, then returned to full.
For all 72 shared observations with damage, the local X4 still reported
5,750. Both simulations reported 6,400 hull throughout. The observations
correlate by pose, with separate simulation clocks. They measure state
inside X4 without testing the rendered HUD, a real shot, or Windows.

On last exit the server paused and confirmed the save. Both manifest
and save digests verified. The save SHA-256 was
`94a92dabe3e7dc067e35707fc4d9aca32ae1891c2936035d3f0cfaccf2de38db`.
Both native runs ended successfully with no owned processes remaining.
This save has not been cold-loaded.

## Shield correction on a native observer

Client revision `39ec88ca` added a Linux-only experiment. Start a private
diagnostic observer with `--base-game-only --company-motion`,
`--company-ship-index 1073 --observe-registered-npc 943 MFQ-419` and
`--trial-npc-health --trial-npc-shield-sync`. The latter flag requires the
specific registry and two operational entries. It excludes local combat
reporting, capture and other NPC experiments. The provider continues to
handle combat. The ordinary observation switch remains read-only.

The local launcher proposes a shield value only after X4 acknowledges
the newest radar pose with local measurements. The client must still
have the same radar contact within 250 ms of forwarding that pose on the
local machine. This clock does not measure network delay. The Mission
Director checks identity, cockpit, ownership, range, pilot, current
hull, capacities and positive shields at preparation and application.
Only the shield can change. A separate X4 getter checks the result.
Neither map observations nor corrections can submit combat requests.

The same initial save and scripted 26-point hit produced these results
in the two independent runs. A match permits X4's percentage conversion
error, at most the larger of 0.0001 points and 0.00002% of the requested
positive shield. The reading associated with a pose precedes its correction.

| Measurement | Read only | Shield sync |
| --- | ---: | ---: |
| Native local and server readings paired | 188 | 169 |
| Shared sequences with the scripted pilot | 143 | 147 |
| Disagreements between the two received server readings | 0 | 0 |
| Shared readings with server shield below maximum | 72 | 77 |
| Matching local shield while damaged | 0 | 74 |

The native client confirmed three changes, to 5,724, about 5,725.006
and 5,750. The first independent readback was 5,724.000149. The next
regular pose showing the change arrived 214 ms after the first pose
carrying damage. This excludes capture, projectile travel, server
processing and rendering. During regeneration one intermediate reading
of 5,741.166 was superseded. Both hulls stayed at 6,400. The provider
and client shut down cleanly after the last departure. The save digest
was `90bdda894814658ea725542901d2deb7f61b1992877fc27176cfe518c6feae7b`.

With the same 169 recorded pairs and immediate simulated local receipts,
`6a936e12` would offer four corrections instead of treating all 78
numerical differences as changes. The test only changes the local
launcher decision. The Lua readback already used this tolerance.
The observation client did not shoot. Real concurrent attacks by two
clients, shield depletion, hull damage, Windows and visible HUD behavior
remain untested by this experiment.

## Cold restart and repeated delivery

On `6a936e12`, Fedora rejected incomplete copies of the previous run
before game launch. The first lacked the supervisor result, the next
lacked the profile's content selection. After copying the complete
stopped test profile and proof, the server loaded the exact
`90bdda89…c6feae7b` save above and observed its marker. The Steam
observer identified MFQ-419 again at 12,434 m. The second scripted
participant joined and submitted the same hit twice, then a different
hit. The script waited for a confirmed native correction and a matching
subsequent Bazzite reading before sending the retry.

| Submission | Receipt order | Server shield | First matching later native pose |
| --- | ---: | ---: | ---: |
| First ID | 1 | 5,724 | 213 ms |
| Same ID and payload | 1 | 5,724 | Same receipt, no second debit |
| New ID | 2 | 5,698 | 213 ms |

Times are differences between regular pose observations on the Steam
machine. The server recorded 113 sequences received by both observers
with matching health and capture time, out of 116 native and 152
scripted readings. During damage 78 of 83 native readings matched.
The largest gap was 33.05 shield points during regeneration. Five
corrections were confirmed. Each simulation returned to 5,750 shield
and remained at 6,400 hull. Both processes closed cleanly. The final
paused save verified as
`7b7248d00fbfe67f4bfe0d94936acbbf11d3f99a860736de4628e3817e9ec69b`.
The retry was inside a single admitted session. This does not establish
deduplication of old messages across different server starts.

Local evidence manifests for the two correction runs have SHA-256
`923d8ee64541076a75b1594aaa5d3af7f56d09ca7c2883b6d5e3db59fafe3b39`
and `e447ca45bbf4d6160d63c40bf6d406369c900ab4f1aaedc8dc6067adfe9b7b38`.

## Local shooter on the isolated Linux client

`bfce952b` adds a separate `--trial-npc-shooter-sync` mode for the
direct Linux diagnostic launcher. It requires the base game, pilot
1073, `--company-motion --company-combat --trial-npc-health` and
`--observe-registered-npc 943 MFQ-419`. The provider also uses ordered
hit processing and `--trial-npc-shield-salvo`. This mode excludes
cockpit health writes to the pilot and requires a fresh roster with
no other pilot for the NPC experiment.

The local game owns its display during the salvo. The launcher tracks
consecutive confirmed hit IDs for this admission. After progress it
requests a replacement view. The provider must capture a new sample
after receiving that request. The game accepts a correction only when
the confirmed ID matches the last hit of a closed, validated window on
the same visible target. Both MD stages check that the window is still
closed and unchanged. Missing, rejected or ambiguous receipts cannot
release a write. Regeneration may also cause an upward correction.

The Lua replay used the 17 recorded shield debits from `native-pve-05`
with a simulated window close. It refused 16 receipts, an incorrect
actor and a changed window. A separate local TLS test used a simulated
game log and a real launcher connection. An old sample with 5,750 shield
triggered a view refresh. Only the next capture with 5,724 shield
produced a correction offer. The test service recorded one 26-point hit.

### One live shooter and a GOG provider

The private Fedora provider and the private Steam client ran `bfce952b`
on the LAN. The only pilot controlled HVC-420. A disposable client
fixture temporarily held MFQ-419 in front of the pilot at 849.875 m.
The provider continued its own NPC movement. The fixture independently
logged 36 projectiles and 18 shield debits from one automated input.
The launcher sent one direct hit and 17 follow-ups. All 18 receipts
were confirmed in two game operations, with zero rejections, retries
or unknown outcomes. Hull stayed at 6,400.

| Seconds after input | Native pose sequence | Server shield | Local shield |
|---:|---:|---:|---:|
| 0.768 | 253 | 5,750 | 5,282 |
| 1.084 | 254 | 5,724 | 5,282 |
| 1.939 | 259 | 5,282 | 5,282 |

These are paired readings on the observer clock. The elapsed time
includes projectile travel and sampling. From the launcher's first
direct log read to receiving the last receipt took 0.947 s. There were
300 paired health readings for 303 poses. The client never restored
the stale values and did not need to write a correction.

**The client run failed at exit.** The private runner requested departure
20 s after the trigger. Within the same second Linux logged a segmentation
fault in the Movement worker at `X4+0x12bb027`. The process was still
present at the launcher's cleanup deadline and subsequently disappeared.
This matches the instruction offset in the
[earlier fired runs](AUTHORITY-NPC-SHIELD-SALVO-20261204.md).
The local ship was still on Wait at the last observation. Returning to
DockAt is therefore insufficient to explain all three crashes.
The kernel timestamp alone does not establish a cause.

The provider remained healthy. Its last departure reached a paused
checkpoint. After shutdown the two checkpoint pointers matched, and
the manifest and save digests verified. The save SHA-256 was
`c780499144841e36586a960030bdd124d6ea9095760a75f5b13508cd19e4c35d`.
The private evidence manifest SHA-256 was
`087512099dce1e337ab46927790de45c14407dac58f3e2a47d254ea4f6ed449d`.

### Controls for a deliberately divergent local shield

The next fixture requested one extra 26 points on the disposable
client after four matching health readings. The test kept the same
provider inputs. The exit step now requested X4's own `QuitGame()`
from the private client.

Two attempts ended before testing the offset. In the first, the
fixture accidentally reused its file cursor for a boolean flag,
read the first log lines twice and stopped before the first impact.
The corrected reader counted all 18 hits in the previous recording.
In the second, FLK-180 passed within 1,445.25 m at the intended input
time. The fixture refused to fire. Both clients closed cleanly, with
no combat receipts. Both providers saved and verified their paused
checkpoints. These attempts do not test exit after damage.

For the next attempt the fixture waited for four consecutive clear
samples, each with at least 3.5 km to the nearest other ship, starting
10 game seconds after placement. The 2 km exclusion during the input
remained in force. Replaying the interrupted approach identified a
clear interval at 10.11 s.

### A local offset after 17 confirmed hits

The next connected run used the same `bfce952b` snapshot. The observer
logged 36 projectiles and 17 shield debits. The service confirmed
one direct hit and 16 follow-ups in two native operations. The
receipt count stayed at 17 through the correction and regeneration.
There were no rejected, unknown or retried hits. The hull remained
at 6,400. The interval from reading the first direct contact to the
last receipt was 1.107 s.

| Seconds after input | Native pose sequence | Server shield | Local shield |
|---:|---:|---:|---:|
| 0.693 | 153 | 5,750 | 5,464 |
| 1.015 | 154 | 5,750 | 5,308 |
| 1.122 | 156 | 5,724 | 5,308 |
| 1.770 | 160 | 5,308 | 5,308 |
| 3.156 | 168 | 5,308 | 5,334 |
| 3.367 | 169 | 5,308 | 5,308 |

After four matching readings, the **test fixture** added 26 points
to the client only. The sync code returned the NPC to 5,308 in the
game and independently read back the result. The next paired pose
also matched, 211 ms after the divergent pose. That interval measures
the gap between samples, not the execution time of the correction.
X4 confirmed 19 subsequent upward corrections during regeneration.
All 20 readbacks differed from the corresponding server value by
less than 0.001 points. Both copies ended at 5,750 shield. The client
paired 252 health readings with 255 poses.

**Exit failed again.** The game received its own quit request at
game time 626.35 s. Linux logged a fault in the Movement worker
at the same `X4+0x12bb027` offset. The launcher reported code 139
and verified that all owned processes were gone. Both fired sessions
failed near exit, including the first one with zero shield writes.
Neither writing the shield nor forcing the launcher to leave is
necessary to reproduce this signature. The root cause is open.
The next control should hold the output and exit method fixed
and isolate the capture scripts from the private placement fixture.

The Fedora server paused, saved, and stopped successfully. Both
checkpoint pointers and the manifest and save digests verified.
The save SHA-256 was
`7662ca9a95293ca446b6e52b0e3e015d10ba1c2da4880a6d41553a4d4bc61191`.
The private evidence manifest SHA-256 was
`f5accb0bca7d3221e4b148d8da448544e882404fed558d6c42912071d5073679`.
These runs cover one Linux pilot firing at a single shielded NPC
on a copied world. Concurrent shooters, PvP, Windows, internet
play, hull damage, destruction and reliable exit remain outside
the demonstrated scope.

### Exit control without multiplayer hit reporting or shield writes

The connected Steam client kept the same pilot, private placement,
independent projectile witness, read-only NPC feed, scripted input
and in-game quit request. Its installed overlay contained neither
`company_gun_source` nor `npc_shield_sync`. Only the private witness
was armed. This test intentionally did not send the local hits.

X4 recorded 36 projectiles and 16 shield hits. All 252 paired reads
showed 5,750 shield on the server. The local minimum was 5,334 and
the shield regenerated to 5,750. The provider attempted **zero**
native damage operations. The client again exited with code 139.
The kernel reported a fault in the Movement worker at
`X4+0x12bafcc`, 91 bytes from the previous instruction offset.
Proximity alone does not establish that both faults have one cause.
The launcher verified cleanup. The provider paused and saved, and its
final checkpoint pointers and digests matched.

The control rules out a requirement for multiplayer damage processing
to reproduce a Movement worker failure at exit in this fixture.
The independent witness, local placement and read-only observation
were still active. This does not establish how an unmodified X4
session would behave.

The provider save SHA-256 was
`89181d12762df05f7a0359494da5b421fc3b5c2728061b5112f525154bb481d3`.
The private evidence manifest SHA-256 was
`4998592fd5f6c05aaf2f491683e22263c916aa5a48cfdc0a8ffa6ed53191fb51`.

### Removing the private projectile witness

The next client kept the provider and read-only observation mode,
the same local placement and traffic checks, the input duration and
the native quit request. It omitted the additional projectile event
script and its activation event. The pilot and target were checked
through the helm and captain records. There was no independent count
of individual projectiles or hits in this run.

The 264 paired observations showed a constant 5,750 shield on the
server and a minimum of 5,308 locally. Both ended at 5,750. The
provider recorded zero damage operations. The game exited with
code 0 and the launcher confirmed cleanup. This is one clean exit
after local damage. It implicates the additional instrumentation or
timing as possible factors, without establishing causality.

The paused provider save verified as
`a23ec27c8746173c6699f5fa0c8219dbe84b012ab1166f298f2af7590b202588`.
The private evidence manifest SHA-256 was
`72d5763ee83b1f168e9217ff2282a6346afc2fd9f0acc8b1a0097c92b44cb35e`.

### Connected shooter without the extra projectile witness

The final run restored the multiplayer gun source and NPC shield
sync on `bfce952b`. The client used the same placement and traffic
checks. The private projectile witness stayed out of the profile.
That diagnostic script adds each projectile to an MD group and
listens for collisions and destruction. The multiplayer source reads
the firing event and follows shield changes on the target.

The source logged 36 shots, one direct hit and 16 inferred follow-ups.
The server confirmed all 17 in order in two native operations. There
were no retries, rejections or unknown receipts. The last receipt
arrived 1.112 s after the launcher read the direct hit. This run has
no second, independent count of projectile impacts.

| Seconds after input | Native pose sequence | Server shield | Local shield |
|---:|---:|---:|---:|
| 1.061 | 150 | 5,750 | 5,308 |
| 1.168 | 151 | 5,724 | 5,308 |
| 1.809 | 155 | 5,308 | 5,308 |
| 3.093 | 163 | 5,308 | 5,334 |
| 3.411 | 164 | 5,308 | 5,308 |

After convergence the fixture added 26 local shield points. X4
confirmed the downward correction and 19 updates during regeneration,
each within 0.001 points of the provider sample. The hit count stayed
at 17. All 245 paired observations showed 6,400 hull on both sides.
The final readings agreed at 5,750 shield.

**Passed for this single-pilot fixture.** X4 closed via its native
quit function with exit code 0. The launcher verified cleanup.
The provider paused and saved when the pilot left. After shutdown
both checkpoint pointers agreed and the save and manifest hashes
verified. The save SHA-256 was
`3c34151bb4c3bd2d6b4d642997350b3a7f4c20268b5f7bb068ed1df4ad53d64f`.
The private evidence manifest SHA-256 was
`6c1f4401565f9e21d0c1d5695da7e5d23a9e76ff29e87fb5b15b2612ea4c24cd`.

Both controls without the additional witness exited normally after
damage. The earlier failures remain relevant. This comparison cannot
separate effects of the extra event handlers from timing variation.

## Two pilots reporting fire at MFQ-419

The private provider option `--trial-shared-npc-salvos` requires the
base game, registered NPC 943 (MFQ-419), NPC health, ordered hits and
the NPC shield salvo trial. Both Linux shooters use
`--trial-npc-shooter-sync` on their selected test ships, HVC-420 and
KHI-630. The original single-pilot trial keeps its previous checks.

The client reports its intended target once per observed firing group
when the server advertises support. That report has its own sequence.
It can be dropped on a busy or unavailable connection, grants no
damage and cannot open a salvo. Actual hits have a separate reliable
sequence per pilot admission. A pilot's first direct hit can establish
an independent sequence of shield debits on this NPC. Both sequences
feed the same ordered provider queue. A pilot cannot borrow the other
pilot's first hit. A locally detected competing attacker still ends
the inference. An attacker that X4 fails to identify can still lead to
a wrong attribution. Duplicate delivery of a numbered hit and two
different clients observing the same physical event are distinct risks.

### Transport and admission

On local TCP, two pilots used the same starting hit ID, interleaved
seven hits and replayed the reports. The adapter applied seven debits.
In the pinned TLS test two synthetic event logs produced 17 and 18
confirmed hits. The simulated shield fell from 5,750 to 4,840. Reports
of firing without any impacts did not change it.

With the native clients on `5ef79ee8`, the second reservation passed
the launcher checks and then failed an obsolete HVC-420 restriction
after selection. After correcting that comparison, both native
clients reached their controls on the same GOG server. By then the
freighter had reached a gate. The provider stopped publishing its
position. Successive verified saves put it in sector 001, the gate
zone of 001 and then sector 002 of cluster 06. Neither pilot fired.
Both launchers verified cleanup. The paused save SHA-256 was
`774aa79e30326361fd21dc105fa927352e87097ccc77d86b15bc6c4645bb7c96`.

### Range control and staggered fire

On `d8cdcb25` both pilots loaded the base-game checkpoint. Initial
position samples about 0.175 simulation seconds apart put KHI-630
179.6 km from MFQ-419 in the same sector. The cockpit range was 40 km.
Only HVC-420 saw the NPC. The fixture refused to fire and the server
reported zero damage operations. The two clients left and the paused
save verified as
`39d36b51fa80227e432abd1cee9390bcc5fd0e75e11cb8ce30c0fe2944def79f`.

For the next run, a disposable fixture moved only the second local
pilot into radar range. Each cockpit placed its own copy of the
registered target 850 m ahead, using a temporary Wait order. These
are independent shots at the same registry entry. The fixture
cannot establish that one moving NPC has the same position in both
cockpits. It installed neither the additional projectile witness nor
a deliberate shield offset.

On this run the two triggers were 3.630 s apart. KHI-630 received
orders 1 through 18, HVC-420 received orders 19 through 36. Each
client reported 36 firing events, one direct hit and 17 inferred
shield debits. Each observed a local shield of 5,282 before the
provider reconciled the target. Both then read back 4,814 shield
and 6,400 hull in X4. The four native operations account for
36 debits of 26 points from the original 5,750 shield. No correction
generated another hit. There were 288 matched health readings on
HVC-420 and 237 on KHI-630.

Both launchers verified clean native exits. There was one impact
retry and zero rejected or unknown impacts. **Only one of the two
aim reports reached the server.** Local socket writes did not prove
delivery after a join pause. The client now checks for an idle
disconnect and retains the latest advisory until the next receipt.
The server deduplicates that advisory across sockets for the same
admission. The test for a forced idle disconnect and a lost receipt
counts one aim and one impact.

The provider service, including software graphics, averaged 2.48
logical CPU cores and 6.88 GiB during 40.1 s with both pilots active.
The service peak including shutdown was 7.06 GiB. This
short laptop sample cannot size a rental server or a four-player
session. The provider paused the world on last departure. Both
checkpoint pointers, the manifest and the saved file verified.

* Save SHA-256 `b941039ca306d4f420b831b8a578cf1085da950880bf6791cde18f38128cbb56`
* Private evidence SHA-256 `d622b420a7e0fe37532e954492b0c833fcf6d04e0b4ea3cd67863cbc1ad17ee9`

### Overlap control

On `06e770c8` both clients waited until both targets passed the same
checks. They then started firing 145 ms apart. Both aim reports
reached the server. HVC-420 observed 12 hits, KHI-630 observed 18.
Only one direct hit per shooter was confirmed. The provider stopped
at 5,698 shield. All 28 follow-ups were refused, and neither client
applied an unverified correction. Both X4 clients exited normally.
The paused save verified as
`40fb765fef404c7b0d3d851c5e8718aa604740a9021bac20bc85e68790377205`.
The private evidence manifest SHA-256 was
`c540e4f9804bcd66de827c467956ddf792fe380d222293784ba5df0f9f8d4c60`.

The server queue already kept separate first hits. The Lua adapter
in X4 still retained a single direct hit. A second pilot displaced
the first, and a mismatched follow-up also cleared that entry.
The Mission Director checked the last attacker against just the
current shooter. Replaying two direct hits followed by their two
tails reproduced the failure in the Lua fixture.

The opt-in adapter now retains the two references separately. In
this trial only, X4 can also accept the other confirmed pilot as the
last attacker of the same target. The original source, target,
generation, hull and sufficient shield checks still apply. A
pause clears both references. An ordinary single-pilot trial still
requires the original last attacker.

### Native comparison after the adapter change

**Simultaneous fire still fails.** On `5de7a167` the real triggers
were 40 ms apart. Both aim reports reached the server. Each client
observed one direct hit and 17 follow-ups. The provider confirmed
the two direct hits, refused 34 follow-ups and reported no unknown
impacts. The shield reached 5,698 on the provider and 5,282 locally
on each pilot. Neither client applied a correction with unresolved
local damage. Both clients exited cleanly and the provider saved
and stopped. The passing Lua test does not explain the in-game
refusals. Before another run, distinguish an adapter refusal from
the Mission Director checks, including the last attacker and the
exact source and target references passed into the tail operation.

* Save SHA-256 `b434ae9ea7a50b877d91e998907bdeed6ad5ad7cecc63aa8336e419e71e93550`
* Private evidence SHA-256 `438dc61e8ad970e3e0803a9a861821cb5a6d7ccbc32101132e2c185e42d353a7`
It establishes neither a general crash fix nor multiplayer acceptance
for simultaneous shooters.
