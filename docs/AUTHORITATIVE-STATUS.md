# What you can do in the shared universe

**15 December 2026 · two automated Linux cockpits.** Two moving
pilots exchanged fire over the LAN. The server confirmed 55 reported
shield hits, 24 one way and 31 the other. Both cockpits matched
the final shield values 2.10–2.27 seconds after the other pilot fired.
One pilot needed the next regular health read. A follow-up fix passed
a local TCP test and awaits another X4 run. The GPU-free Fedora server
used about three logical CPUs in a five-minute sample with the
experimental Mesa setting. Windows and human internet play remain open.
[Moving pilot measurements](../reports/AUTHORITY-MOVING-PVP-20261204.md#two-moving-cockpits-with-the-mesa-trial-15-december-2026)

**15 December 2026 · private Linux LAN.** A pilot flew from Black Hole
Sun IV to V and back. A second pilot waiting in IV picked up the returning
ship at 4,231 m/s and saw it move again after braking. Across seven
high-speed observations the median distance from the estimated
current position was 306 m. Both pilots ran on one Bazzite machine,
with the GOG server on Fedora. After a server restart from a copy of the
last save, a single pilot selected HVC-420 in the X4 menu and regained
control at rest within 10 cm of the previous flight endpoint.
[Return flight and rejoin measurements](../reports/AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md#two-pilots-recover-a-moving-contact-on-return-15-december-2026)

The returning ship faced 0° after the original menu rejoin despite the
pilot reporting −85.52°. With an opt-in change, one scripted pilot on a
live Fedora GOG server moved the ship 32 m and turned at rest. A fresh
server read the saved orientation within 0.000007° of the reported
rotation. The same Linux client then rejoined through the X4 menu.
All 120 reports confirmed the new heading. The Windows cockpit still
needs a rejoin test.
[Orientation after restart](../reports/AUTHORITY-COCKPIT-ATTITUDE-20261125.md#returning-through-the-x4-menu-after-the-attitude-trial)

**15 December 2026 · private combat trial.** Two moving Linux pilots
used the menu option for contacts with ship components. Both kept
their full shield hit series. Fedora confirmed 24 hits in one direction
and 18 in the other. The first provisional shield values appeared in
the X4 view logs about 144 ms after first contact. The final cockpit
readbacks took 2.89–2.91 seconds from trigger press. Both launchers
reported a local connection error on return to title. The server paused
and saved both ships within half a metre of their last accepted positions.
This run used the LAN and automated controls. It did not cover Windows.
[Menu combat measurements](../reports/AUTHORITY-MOVING-PVP-20261204.md#reciprocal-component-hits-through-the-menu-15-december-2026)

Three fresh starts from copies of that save preserved both ships'
positions. Two scripted pilots replayed the same 42 hits per run.
In the third run each confirmed shield update followed the pilot's
own hit receipt by under 1 ms. The full exchange still took 1.95 s
from the first send. Ship selection took 87–90 s across the runs.
These measurements exclude client gameplay and cockpit rendering.
[Restart and combat timings](../reports/AUTHORITY-MOVING-PVP-20261204.md#replaying-both-salvos-after-a-cold-start-15-december-2026)

A fourth scripted replay asked Mesa to skip rasterization on the
server. Both pilots received the final shield update after 635 ms.
In short samples the server used about three logical CPUs, down from
six. The option remains experimental.
[Server rendering comparison](../reports/AUTHORITY-MOVING-PVP-20261204.md#mesa-rasterization-trial-on-a-private-fedora-server-15-december-2026)

**14 December 2026 · internal development only.** Two automated Linux
pilots joined a Fedora GOG server over the LAN, flew toward each other
and exchanged fire. The server accounted for all 42 shield hits in
two X4 updates. Each cockpit displayed both predicted values. Each
final shield readback arrived about 2.86 seconds after the other
pilot pressed fire. After the last departure, both ships' saved
positions were within 0.5 mm of their last confirmed coordinates.
[Cockpit measurements](../reports/AUTHORITY-MOVING-PVP-20261204.md#two-moving-linux-cockpits-14-december-2026)

Ship selection still takes time. Two scripted pilots received their
lists after 93 and 96 seconds on the revised server. Neither this run
nor the Linux flight demonstrates a playable Windows internet session.
[Joining a running world](../reports/AUTHORITY-SEAT-REENTRY-20261214.md#fedora-provider-verification-with-two-scripted-pilots)

One Linux observer followed a simulated pilot across an internal zone
boundary in both directions at 3,100 m/s. The ship kept its 35° heading
and stopped at the starting point. At cruise the median lag behind the
scripted route was 564 m, about 182 ms, at a 144 FPS target.
A separate [60 FPS trial](../reports/AUTHORITY-TRAVEL-TURN-20261204.md#resuming-travel-after-a-held-frame-at-60-fps)
passed all 19 checks. X4 still held the ship for one update at each
crossing. Smooth travel in both directions over the internet and
stable NPC combat still need testing.
[Travel measurements](../reports/AUTHORITY-TRAVEL-TURN-20261204.md#two-verified-travel-crossings-with-independent-measurements)

A local [NPC comparison](../reports/AUTHORITY-NPC-SHIELD-SALVO-20261204.md#returning-the-freighter-to-its-original-captain-after-firing)
reproduced 18 shield hits and the freighter resumed its original order.
The observer failed after 88.894 of 90 planned seconds when the target
had no sector. The two crashes in connected play remain unresolved.

**27 November 2026 · weekend release on hold.** Two people flew in the same Fedora-hosted universe from Bazzite and Windows over the internet. Both saw the other ship move briefly at close range. Flight was jerky, orientation was wrong, and the Windows ship appeared stationary on Bazzite shortly after entering travel mode. The Bazzite pilot saw no movement on radar or the map and reported severe map corruption. The server recorded shield damage in both directions. The pilots could not confirm reciprocal damage in play. [Latest human test](../reports/AUTHORITY-HUMAN-PLAYTEST-20261126.md)

**2 December, internal Linux tests.** Two regular pilots on one host flew a stock travel route. In the first flight the observer kept applying positions but recorded four speed stops as the source crossed 2,500 m/s. On a copied save with the private 5,000 m/s option, the observer confirmed 2,553 m/s at 22 km separation and followed the pilot to a stop. A separate compact salvo replay took the receiving cockpit from 2,366 to 1,092 shield across 49 modeled hits. The server saved the same damage. [Ordinary travel flight](../reports/AUTHORITY-HOSTING-TRIAL-20261202.md#stock-travel-across-the-2500-ms-auxiliary-velocity-limit) · [Private speed trial](../reports/AUTHORITY-PRIVATE-COCKPIT-VELOCITY-5000-20261202.md#stock-travel-with-the-private-receiver-cap) · [Compact salvo and cockpit](AUTHORITY-PVP-SHIELD-TRIAL.md#a-compact-49-hit-report-reaches-a-running-pilot)

**3 December, Fedora GOG server and two Linux pilots on the LAN.**
Two pilots joined from X4's multiplayer menu and flew at the same time
in Black Hole Sun V and Argon Prime. Both ships were in their expected
systems and positions in the departure save. [Independent flight and persistence](../reports/AUTHORITY-GOG-PROVIDER-20261203.md)

**4 December, both pilots moving and firing.** Two regular Bazzite
cockpits connected to a Fedora GOG server fired stock Bolt weapons at
each other. Both ships were flying at 44–63 m/s during the 639 ms
overlap. All 51 hits counted once. EST lost 806 shield points to
31 hits, BBS lost 520 to 20 hits, and both hulls stayed at 3,600.
Their first provisional shield views appeared 0.75 s and 1.62 s after
the corresponding triggers. X4 confirmed the complete losses on the
target clients at 3.40 s and 4.26 s. The separate target-panel screenshots
were taken during shield regeneration and do not establish how the damage
looked during the burst. Both ships braked to rest. Fedora saved their
positions within 6.4 cm of their final reports and recorded the other
pilot as each ship's last attacker.
[Two-pilot moving firefight, timings and saved endpoints](../reports/AUTHORITY-MOVING-PVP-20261204.md#one-reciprocal-bolt-exchange-with-both-cockpits-moving)

In a separate moving exchange, both pilots fired and BBS hit EST 21 times.
The receiving cockpit showed **Predicted shield 2340 / 2366** in seven
4K captures. After the server confirmed the full 546-point loss, the pilot's
normal blue shield arc visibly shortened. EST's return fire produced no
confirmed contact. The two-way Windows internet test remains open.
[Actual cockpit frames and target tracking](../reports/AUTHORITY-MOVING-PVP-20261204.md#4k-preview-pixels-in-a-two-moving-pilot-bolt-exchange)

In the preceding exchange one pilot was stationary. The server counted
all 49 hits, and both targets showed an initial preview about 119 ms
after the shooter first recorded a hit. In the other exchange, the first
reports reached Fedora 256 ms apart. The second preview spent more
than half a second waiting for the earlier damage operation. A subsequent
provider change let the second preview leave the combat service 0.205 ms
after the report arrived, while the first hit was still pending. That
check used real server X4 and two scripted clients. The preview covers
the first qualifying hit. A human Windows internet test remains open.
[Earlier firefight](../reports/AUTHORITY-MOVING-PVP-20261204.md#a-second-reciprocal-bolt-exchange-with-shield-preview-wake) · [Queued reciprocal hit on Fedora](../reports/AUTHORITY-MOVING-PVP-20261204.md#previewing-a-queued-reciprocal-hit-during-native-damage)

**4 December, one pilot against an NPC on the Fedora GOG LAN.** A Bazzite
pilot fired at a temporarily stationary freighter. The client saw 36
shield hits, and Fedora confirmed all 36. Its shield fell from 5,750 to
4,814 while its hull stayed at 6,400. The final receipt reached the shooter
after 4.07 s. In a fresh flight the same guns fired 36 rounds and hit 18
times. All 18 receipts arrived within 3.28 s. Both fired sessions ended
with a Bazzite Movement worker crash after the shots. Fedora paused and
saved the new attacker and the freighter’s original order both times.
A separate replay of the first pilot's contacts on Fedora processed its
35 follow-ups in one X4 update. [NPC salvo and test conditions](../reports/AUTHORITY-NPC-SHIELD-SALVO-20261204.md)

**4 December, travel turn and stop on the same LAN.** Both clients followed
one 11.23 km flight through a turn to a common endpoint. The server saved
both final positions within 0.24 mm. Above 1,000 m/s the ship in the observing
X4 instance showed a median position error of 227 m. A second flight with a
private 125 ms interpolation delay measured 187 m. The largest discrepancy
in a single movement step increased from 7.5 m to 24.8 m. Both flights ended
with matching cockpit endpoints. [Measured flights and replay](../reports/AUTHORITY-TRAVEL-TURN-20261204.md#measured-125-ms-flight)

**Crossing a zone boundary inside one sector.** Two real Bazzite cockpits
on the Fedora GOG LAN followed one flight across a surveyed boundary at
about 349 m/s. The observer read the same ship in the new zone, measured
345 m/s after the crossing and saw it come to rest at the pilot's exact
endpoint. Fedora saved both ships within 0.5 mm of their final cockpit
readings. An earlier two-cockpit flight across the same boundary stopped
playing back before the crossing. Its cause is still open. Reliable
crossings at travel-drive speeds and on Windows remain to be demonstrated.
[Two-pilot crossing and saved positions](../reports/AUTHORITY-TRAVEL-TURN-20261204.md#the-instrumented-two-pilot-lan-trial-crossed-the-seam) · [Earlier interrupted flight](../reports/AUTHORITY-TRAVEL-TURN-20261204.md#two-native-linux-cockpits-at-the-surveyed-gate-seam)

On a copied world the original position correction could put the ship
about 225 km from the intended point. The trial checks the destination
zone and uses X4's own warp for the crossing. In a separate Linux replay,
one actual cockpit followed the recorded flight across the boundary
and stopped at the recorded endpoint.
[Gate-area measurements](../reports/AUTHORITY-TRAVEL-TURN-20261204.md#native-linux-zone-survey-and-crossing-failure) · [Single-cockpit replay](../reports/AUTHORITY-TRAVEL-TURN-20261204.md#one-native-observer-replayed-the-recorded-bbs-seam-flight)

**First radar contact after a sector change.** Two real Linux clients
joined the Fedora GOG server. HVC flew through the superhighway from
Black Hole Sun V into IV, where KHI waited. HVC reached 4,736 m/s within
KHI’s 40 km radar range. KHI first placed HVC 7.94 s after its first
reported position in IV. By then HVC had braked to 0.13 m/s. All 353
independent speed readings on KHI showed zero. Acquiring the arriving
ship during fast flight remains open. Both pilots left normally, and the
server saved both ships in IV within 10 cm of their final reports.
[Two live cockpits, radar queries and saved endpoints](../reports/AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md#two-real-cockpits-on-the-fedora-lan-run)

A separate Fedora test with one real observer and a recorded arriving
pilot reduced the first follow-up correction from 3.42 km to 204 m.
In another single-cockpit replay, an earlier X4 read verified the arriving
ship in 61 ms. Its first correction covered 560 m, compared with 2,985 m
in the preceding replay of the same flight. The private cockpit radar
option enables that earlier check. In the two-live-client flight the
observer verified the ship 106 ms after receiving the positive radar reply.
[Recorded arrival on the LAN](../reports/AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md#a-stock-linux-cockpit-observed-the-moving-radar-contact) · [Earlier native verification](../reports/AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md#earlier-native-verify-reduced-the-initial-alignment-gap)

**Stationary PvP shield damage.** In one exchange the server confirmed
21 and 24 stock Bolt hits, and both target cockpits showed the full loss
after 4.62 s and 7.15 s. In another exchange all 53 hits also counted.
One pilot saw the final shield after 5.77 s and the other after 8.84 s.
A faster server command roughly halved confirmation time when two test
pilots supplied complete salvos. The ordinary clients sent their first
hits separately, so the faster command did not run in that live test.
Moving combat and Windows internet playback were outside this stationary run. [Stationary
cockpits](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#both-stationary-salvos-reach-the-target-cockpits) · [Complete frames on Fedora](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#one-native-update-per-two-pilot-shield-salvo) · [Latest native firefight](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#ordinary-pilots-sent-each-direct-hit-before-its-shield-window-closed)

In a separate straight travel-drive run on that LAN, the observer's X4
measured the other ship at **2,596 m/s from 27.2 km away**. Both pilots
reported the same endpoint and zero speed after a 39.2 km flight. Above
1,000 m/s the observer followed the flight with a median equivalent delay
of 271 ms. **The final server save lost the moving pilot's position on
this run.** All 180 candidate writes expired during native inspection.
A later 40.2 km flight with twelve rendering workers saved both endpoints
within a millimetre. In two further flights peaking around 1,260–1,280 m/s,
the other pilot's radar followed a turn. With the ordinary timer, the
ship's radar position was 274 ms behind the source. In the trial where
incoming movement woke the observer, the median fell to 180 ms. Both
drivers braked at the 16° heading limit. Faster turns and Windows
internet playback still need testing. [Motion wake comparison](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#waking-the-observer-on-motion-during-a-stock-travel-turn) [Measured
turn and braking](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#the-other-pilots-radar-follows-a-stock-travel-drive-turn) [Later saved flight](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#two-native-pilots-in-travel-drive-with-twelve-rendering-workers)
[Travel-drive readbacks](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#receiver-velocity-above-2500-ms-on-the-gog-lan)

| Feature | What a test established | What players still need |
| --- | --- | --- |
| Joining and persistence | The human session paused and saved when the last player left. After the two-pilot Linux firefight, a fresh Fedora server loaded the saved world. One pilot rejoined via the in-game menu, found the same stopped ship within 0.1 mm of its saved position, and left both ships at their saved coordinates on the next shutdown. A separate restart recovered the original NPC captain. Four pilots are admitted and a fifth receives `Session Full`. [Return after the firefight](../reports/AUTHORITY-MOVING-PVP-20261204.md#cold-recovery-of-the-saved-two-pilot-firefight) · [Human session](../reports/AUTHORITY-BASE-GAME-HUMAN-FLIGHT-20261124.md) · [Captain recovery](../reports/AUTHORITY-CAPTAINED-COMPANY-FLIGHT-20261125.md) · [Session limit](AUTHORITY-SERVER-PACKAGE.md) | A sustained session with four human pilots, including departures and next-day rejoins. Leaving while still moving can save an earlier position than the last network acknowledgement. [Graceful departure measurements](../reports/AUTHORITY-HUMAN-PLAYTEST-20261126.md#leaving-normally-while-still-moving) |
| Flight and sectors | One Linux pilot tracked another across 3.50 km of ordinary thrust at a starting separation of 35.66 km. On Linux loopback one flight reproduced the pilot's final heading. In a later 5.16 km travel run the observer recorded a maximum braking overshoot of 0.124 m along the flight path. A replay moved the selected stock cockpit-radar contact 27 pixels over 3.05 km. In a separate Fedora-hosted flight the selected pilot's map arrow moved 282 pixels over 2.05 km. A native Linux radar replay recovered a traveler after a sector crossing, aligned once across 2.98 km and measured the ship at 3,468 m/s. [Gate-exit readbacks](../reports/AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md#native-radar-arrival-with-a-recorded-remote-pilot) [Travel and braking](../reports/AUTHORITY-HUMAN-PLAYTEST-20261126.md#travel-drive-and-braking-with-two-v4-clients) · [Selected map ship](../reports/AUTHORITY-HUMAN-PLAYTEST-20261126.md#selected-map-ship-in-a-shared-linux-session) · [Cross-sector map](../reports/AUTHORITY-NATIVE-CROSS-SECTOR-MAP-20261125.md) · [Two pilots at a superhighway and rejoin](../reports/AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md) | A second live pilot still needs to reproduce the gate-exit recovery during an internet flight. In one internal three-process Linux flight the observer’s stock target-speed getter reached 249 m/s and returned to zero. The test exceeded its stopping-distance limit. Smooth reciprocal internet flight and visible cross-sector map movement remain open. [Two independent cockpits](../reports/AUTHORITY-HUMAN-PLAYTEST-20261126.md#two-independent-cockpits-measure-stock-target-speed) [Arrival at a waiting pilot](../reports/AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md#first-contact-with-a-pilot-waiting-at-the-exit) |
| NPC flight | With pilots in two sectors, the GOG server saved new positions for 88 of 91 matched NPC ships in Black Hole Sun V and 4 of 75 in Argon Prime over 89 game seconds. In a separate Fedora-to-Bazzite trial, a stationary pilot's native radar reader confirmed 41 of 42 poses for a moving freighter, out to 27.77 km. The first changing pose carried 1,134 m/s. Four later position steps had no usable velocity. [Server simulation](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#server-side-npc-movement) · [Native radar receipts](../reports/AUTHORITY-REGISTERED-NPC-PAIR-LINUX-20261125.md#moving-positions-confirmed-by-the-bazzite-cockpit) | Smooth rendered NPC flight and the handover of a live interaction to a pilot and back to the server need gameplay tests. |
| Player and NPC combat | Two moving Linux pilots exchanged stock Bolt salvos. On 14 December the automated exchange counted 19 hits on EST and 23 on BBS. The two cockpits confirmed losses of 494 and 598 shield points. In isolated flights against one NPC freighter, all 36 hits in one burst and all 18 in another counted. Earlier server trials confirmed NPC fire against a pilot and saved a prepared NPC as a wreck. [Shooter and target measurements](../reports/AUTHORITY-MOVING-PVP-20261204.md#two-moving-linux-cockpits-14-december-2026) · [Player against an NPC](../reports/AUTHORITY-NPC-SHIELD-SALVO-20261204.md) · [NPC kill and save](../reports/AUTHORITY-LEGACY-TLS-NPC-DEATH-20261126.md) | The two freighter sessions ended with a client crash after firing. Two human pilots still need to see reciprocal damage over the internet on Linux and Windows. Mixed attackers, client-simulated NPC fire and full bursts with other weapons also need gameplay tests. |
| Company trade | One automated Linux pilot bought two Water in X4, sold them after a Fedora GOG restart and bought two again after a second restart. After undocking and flying, the pilot rejoined EST-929 within 0.70 m of the last reported position. Its captain, two Water and 52 Cr survived the restart. A [saved berth trial](../reports/AUTHORITY-MENU-COMPANY-20261215.md#leaving-a-saved-berth-without-trading-again) allowed undocking without trading again. [Purchase](../reports/AUTHORITY-MENU-COMPANY-20261215.md#water-purchase-after-boarding-as-a-passenger) · [Sale](../reports/AUTHORITY-MENU-COMPANY-20261215.md#selling-the-same-water-after-a-cold-restart) · [Departure](../reports/AUTHORITY-MENU-COMPANY-20261215.md#confirmed-departure-from-upv-940) · [Flight and rejoin](../reports/AUTHORITY-MENU-COMPANY-20261215.md#flight-after-a-purchase-and-confirmed-undock) · [Shared account](../reports/AUTHORITY-SHARED-WALLET-CONTENTION-20261126.md) | Other screens can show stale money or cargo. Trades took 10–16 game seconds and undock clearance took about 25. Windows and simultaneous human trading over the internet remain unverified. |
| Fleet orders | Two native Bazzite cockpits each used the stock map to append one Fly and Wait order for the same free, captained Company ship. Fedora confirmed both orders, kept them in sequence and saved the authoritative queue. Both pilot-local map queues stayed empty. [Two-pilot Fleet queue and save](../reports/AUTHORITY-STOCK-FLEET-TWO-PILOTS-20261125.md#two-native-cockpits-on-bazzite-and-a-fedora-gog-provider-5-december) · A [single pilot using the in-game menu](../reports/AUTHORITY-MENU-COMPANY-20261215.md) also issued one accepted order. The server saved the ship 5 m from the target after a 62.65 km flight. | Human co-play over the internet and native continuation after reloading the saved queue remain untested. |
| Boarding | Eight marines boarded a prepared, stationary target in an isolated server run. X4 transferred ownership. [Boarding trial](../reports/AUTHORITY-BOARDING-NEARBY-CONTROL-20261126.md#stationary-target-comparison) | Launching and following a boarding operation from multiplayer clients. Missions, spacesuits and loose cargo are later work. |

## Hosting and test scope

A GPU-free Linux provider runs a full X4 instance with a virtual display and software Vulkan. Current native tests use licensed X4 9.00 and a base-game world. The 14 December ship list test had 5,055 registered identities, of which 4,764 were operational. Movement subscriptions follow a pilot's cockpit or map interest. Performance on a commercial game host and four-player internet gameplay still need measurement. [Host requirements](AUTHORITY-SERVER-PACKAGE.md) · [Windows client requirements](AUTHORITY-WINDOWS-CLIENT-PACKAGE.md)

The [source guide](../README.md#reading-the-code) gives entry points for contributors. The [early experiment log](AUTHORITY-EARLY-EXPERIMENTS.md) records earlier investigations and their contemporary limits.
