# Linux and Windows human playtest, 26 November 2026

**Weekend release decision: hold.** Two people joined the same Fedora-hosted base-game world. BBS-493 flew on Bazzite and XNA-002 flew on Windows over the internet. Both pilots saw some movement at close range. Neither could use the session to follow the other ship reliably or confirm a hit from the other cockpit. The evidence below applies to build `97ee6898e5050fc08bdf8fdcc560df3d94859f44`.

| What the pilots tested | What they observed |
| --- | --- |
| Cockpit flight | The Bazzite pilot saw XNA-002 move unevenly at close range and then appear stationary shortly after it entered travel mode. The pilot estimated a separation of two to three kilometres. The Windows pilot saw BBS-493 move with substantial delay. The displayed orientation did not follow the other pilot's turns reliably. |
| Targeting, radar and map | The Bazzite pilot saw no speed for the targeted ship and no movement on radar or the map. The Bazzite map showed black and brightly coloured blocks across the map, controls and tutorial dialog. Windows rendered the map correctly. |
| Player combat | Both pilots fired. A shooter saw local hits, but the pilots could not verify incoming fire or corresponding shield loss from the target cockpit in play. |

## Where movement stopped

On Bazzite, X4 logged 183 successful position readbacks for XNA-002, including 79 while observing it through radar. These reads verify the ship's position inside X4. The pilot reported that the radar symbol itself did not move. The launcher recorded no map movement confirmations.

At 267.93 seconds of local game time, cockpit playback rejected a correction. On the next logged attempt to acquire the same ship, its local position was 238.32 m from the sample. The client rejected 127 such attempts. The largest discrepancy reached 38.39 km while packets continued to arrive. The 50 m check at reacquisition measures the gap between the local copy and the reported position of **one ship**. The recording does not give the exact distance between the pilots at the first refusal, or the two samples needed to reconstruct that refusal.

The tested protocol carries linear velocity. The last acknowledged remote vector on Bazzite had a magnitude of about 345 m/s. The observer's playback in this build writes position while preserving local orientation. It does not set X4's native ship velocity. Packet reception therefore cannot establish what speed or heading the pilot saw in the HUD.

## Where combat damage arrived

Of five direct Bolt Repeater contacts confirmed to the Bazzite shooter, the first two hit idle Company ship EST-929 and the other three hit XNA-002. The last individual receipt for XNA-002 reported 2,340 of 2,366 shield points and 3,600 hull. The confirmed Fedora save recorded BBS-493 as its last attacker. For the return fire, the same save recorded XNA-002 as BBS-493's last attacker and 2,262 of 2,366 shield points at the last damage event. Bazzite's cockpit bridge independently read back approximately 2,262 shield points on its own ship after applying a server update. These are readings at specific events. Shields can regenerate afterward.

Windows recorded its initial health and local shots. Both clients use the same code to request current server health, write shield and hull in X4, and read back the result. This path does not replay the incoming projectile. Windows did not retain a confirmed cockpit readback for the incoming damage, and its launcher failed to write the final session summary at normal exit. We cannot tell whether a reduced value reached the Windows cockpit. Both pilots closed their games deliberately. Fedora saved after the last departure, and the operator verified the checkpoint marker and file hash.

An offline regression also found that a delayed or duplicated local reset message could disable all subsequent cockpit health updates during a valid write. The client now ignores a reset it has already applied. A newer reset still takes effect, and X4 logs an unconfirmed write once with its reason. The Windows playtest did not retain evidence linking this ordering to the reported symptom.

A later loopback test used one native Linux shooter and a separate native provider on the archived Bolt experiment at `1c1505b2`. Holding Space for 0.369 s produced 36 stock projectiles. Seven hits reduced the local target's shield from 2,366 to 2,184. The shooter received one confirmed 26-point hit over the combat channel. The provider applied it once and its next confirmed save contained 2,340 shield points. The other six local hits did not reach the provider. The private test supervisor stopped during a process ownership check. The recording does not establish why the additional-hit observer did not finish. The target was an empty Company ship. [Earlier two-cockpit test](AUTHORITY-TWO-COCKPIT-COMBAT-20261126.md)

In a second isolated run on that archived revision, the shooter recorded nine local shield hits of 26 points each against the same unoccupied ship. The provider confirmed one hit and saved 2,340 shield and 3,600 hull. The shooter's X4 process exited abnormally before reporting completion of the additional-hit observation. The cause is undetermined, and the remaining eight hits have no server receipts.

### A live player ship hits an ordinary NPC

On a copied world, a Linux pilot fired a stock Bolt Repeater Mk2 burst at Antigone freighter MFQ-419, staged about 850 m ahead. The NPC kept its captain. X4 recorded 36 projectiles and 17 shield hits on the pilot's instance. The regular authenticated combat channel forwarded one hit. A separate server X4 process read the freighter's shields at 5,750 before the attack and 5,724 afterward, with hull at 6,400. The confirmed departure save retained 5,724 shield points. The stock DockAt order resumed after the test. This run used two processes on one Linux host. The remaining 16 local hits had no server receipt. The staged freighter did not fire back during this run.

The cockpit used to skip native health reads indefinitely while its last multiplayer damage order was current. NPC fire on the server and natural shield regeneration can both change health at the same order. The trial client now requests a full read after five seconds without a confirmed cockpit snapshot. The ordinary damage-order check still runs between full reads. An idle pilot on a real TLS connection received shield values of 100, 74 and 88 from a simulated provider at damage order zero. The test performed three backend reads across eleven requests with no damage transactions. A subsequent run on `04507cb3` used a stock NPC captain aboard Company ship KHI-630 on the provider. The server avatar stood aboard as a passenger. The captain fired from 845 m at HVC-420, the reserved ship of a connected, passive Linux pilot. Six native shield hits of 26 points reduced HVC-420 from 2,366 to 2,210, with 3,600 hull. The pilot had already read 2,366 twice. Its next full read returned 2,210 from the provider and 2,209.999998 from the client ship after application. All three reads used cockpit window 1 and multiplayer damage order zero. Neither instance submitted any multiplayer hit.

The verified departure save contained 2,210 shield points on the same registered ship and retained KHI-630's NPC captain. The runs exercised both directions of player/NPC combat in separate encounters. They did not establish a complete exchange with a hostile NPC, visible incoming fire in the passive cockpit or regeneration after those six hits.

### Paired native trace audit

The private `provider-npc-health-20261127/checkout-04507cb3/.local/server-npc-04`
run contains both roles. In that run directory, the following read-only
extraction shows the provider's six stock shield debits and the pilot's
native health confirmations.

```sh
profile=case/home/.config/EgoSoft/X4/45841
rg -n 'PROVIDER_NPC (staged|fire|shield)\|' "provider/$profile/engine-output.log"
rg -n 'AUTH_COMPANY_COCKPIT_HEALTH_CONFIRMED' "cockpit/$profile/engine-output.log"
jq '{capture_enabled: (.combat_capture != null), combat: .company_combat,
     health: .company_cockpit_health.last_confirmed_readback}' cockpit/result.json
```

Provider lines 522–532 tie KHI-630 (`0x40ade`, registry 1074) and its NPC
captain (`0xada93`) to HVC-420 (`0x40acf`, registry 1073). All six
shield callbacks name HVC as the victim and KHI as its last attacker.
They occur at provider game age 16.671 and step through 2,340, 2,314,
2,288, 2,262, 2,236 and 2,210 shield. Cockpit lines 51, 54 and 57 show
window 1, revision 0 throughout. The two baseline reads at sequences 1
and 7 return 2,366. Sequence 13 returns server shield 2,210 and native
cockpit shield 2,209.9999980163575. Hull stays 3,600 across both logs.

The paired passive cockpit did not enable incoming-combat capture.
Its zero outgoing contacts do not establish whether X4 registered a
local incoming hit. There is no attacker-attributed local debit plus
pre-apply lower local health and subsequent upward readback in the
same window. The separate Windows observation supplies local attribution
without a paired provider or reconciliation. The paired Linux evidence
therefore confirms provider damage delivery and leaves the local-only
overwrite case open.

## What would change the release decision

A new two-person Linux/Windows internet flight needs to show both pilots following each other's turns and speed in close flight, through increasing separation and travel mode. The target speed and the positions on radar and the map need to be usable, and the Bazzite map needs to render clearly. Each pilot needs to see the other's fire and confirm the resulting shield loss in their cockpit against the server record.

## Bazzite map follow-up

An agent reproduced the coloured blocks in stock Linux X4 on the same Radeon RX 7900 XTX, using a read-only copy of the human session's offered save and the old windowed test preset. The stock map showed the same corruption across its controls and the Priority Orders dialog. Chromatic aberration was already disabled in the preset.

With the pilot's normal graphics options copied into a disposable windowed profile, the same map rendered cleanly in stock X4. It also rendered cleanly with the 26 November multiplayer extension installed, experimental UI enabled and live network endpoints disabled. The single setting responsible is still unknown. This comparison covers map rendering. Motion of map icons during multiplayer still needs a live check. Interactive launchers on the development branch now import each pilot's graphics settings. [Launcher change](https://github.com/Lith7ium/X4-Online-Aut-Server/commit/7ad298b2715622b0e1921130d0e69f2ab307690a)

## Stationary turn on the development trial

In a single native Bazzite X4 instance, the observer followed 18 synthetic version 4 samples for HVC-420, with KHI-630 occupied. X4 read back +179° yaw, then −179° across the short arc, then −160° yaw, +17° pitch and −23° roll. The largest angle error at those targets was under 0.000005°. Both ships held their XYZ positions, KHI-630 kept its original orientation, and HVC-420 held the final orientation for 5.47 seconds. The test exercised the normal cockpit playback code on a copy of a Company save. It did not exercise a Windows cockpit, an internet connection or two players supplying their own turns. A separate offline test exercised rotation during fast translation and the rejection of an unexplained lateral correction.

## Continuous flight after a long receiver frame

In the first isolated recovery experiment, the same radar contact could be placed once at the latest verified position when two synthetic reports left it 272.82 m behind. A later source sequence moved the ship a further 9.83 m. The 300 m ceiling belonged to that experiment. A ship travelling normally can move farther between two render frames.

The optional continuous playback in `190e6ecc` advances an already identified pilot's ship using its reported velocity and elapsed real time. Fresh positions correct the trajectory. In native X4, HVC-420 remained on the observer's radar through a 411 ms gap in playback updates. Its next ordinary position update moved it **571.84 m**, and X4 independently read the position back 8.35 ms later. A new synthetic report changed the flight, after which the ship travelled another **402.88 m**. After five seconds of silence, playback stopped on the next frame at 5.005 s. A later native read found zero further displacement. The observer's own KHI-630 stayed stationary throughout.

The test used one Linux observer and synthetic version 4 samples. It verifies visible-ship position reconstruction in X4. The native target-speed HUD, map icons, two-client transport and smoothness for human pilots are separate checks. [Offline regression](../tests/authority_company_cockpit_continuous_playback.lua)

A separate limit affects fast travel even while positions arrive. The source omits its measured velocity when any component exceeds 5,000 metres per real second. In an offline replay at 10 position samples per second, a straight 6,000 m/s flight along X produced 58 consecutive positions without velocity. The cockpit continued on its previous 1,500 m/s rate, then realigned once at its five-second cutoff. Its last applied position was 4,800 m behind the final input. Flying at the same speed diagonally across X and Y kept both components in range and the receiver continued updating. A comparison using the existing position buffer alone interpolated the straight flight and held the final reported position when input stopped. That comparison had no X4 writer. The human playtest did not record a 6,000 m/s flight. [Source sampler](../src/authority/lua/source_motion_sampler.lua) · [Cockpit playback](../src/authority/lua/company_hull_playback.lua)

In a separate four-pilot loopback test, the movement service sent its active-pilot list before the first position. The observing cockpit could still miss the list if its local UDP socket had yet to register. It then started ordinary playback and kept that mode after the list arrived. After the pilot left, the test counted 93 more position writes for that ship in the following second. The development client now delivers membership and the corresponding active pilot's position in the same local datagram. With the first list lost or the local socket discovered late, the same test recorded zero further writes after withdrawal. The other two observed ships continued moving. The test used the regular TCP/UDP code and Lua playback with simulated X4 positions. [Cockpit transport regression](../tests/test_authority_company_cockpit_playback.py)

## What X4 reports as target speed

In a separate copied-save experiment HVC-420 started stationary on KHI-630's HUD. One native velocity update along HVC-420's measured forward axis set it to 60 m/s, with constant-velocity override disabled. X4's stock target-details query, using the connection name resolved from the active HUD target, returned **60 m/s**. Over the next 2.016 game seconds, the ships' measured separation decreased from 3,000.00 m to 2,879.05 m. KHI-630 stayed stationary. An earlier 60 m/s lateral impulse moved HVC-420 by 120.63 m in 2.01 seconds. The target-details query with an empty connection name returned zero during the lateral run. The lateral run did not record the HUD's resolved connection name.

This establishes a way to set forward velocity in native Linux X4 and read the value used by the stock HUD. No pilot verified the text on screen, and the networked playback option in this report does not yet set native ship velocity.

On Windows 11, Neon recorded the stock target bracket in a disposable X4 9.00 game. With a native forward impulse of 60 m/s, the other ship travelled 144.04 m in 2.40 game seconds and the bracket showed 59 m/s. At 60 m/s sideways it travelled 172.29 m while the bracket showed 0 m/s and the aim-lead indicator shifted sideways. The diagonal and reverse cases also followed the signed forward component. These screenshots explain how to interpret the target HUD during a multiplayer flight. The test used isolated local input. [Windows measurements and screenshot identifiers](https://github.com/Lith7ium/X4-Online-Aut-Server/blob/75bc03eb645d2d5fd42c7bfc0f8bb87ebffe0d94/reports/AUTHORITY-WINDOWS-TARGET-SPEED-20261127.md)

## Stopping a ship with native velocity

Two runs on copies of the same save tested whether a receiver can move and turn a ship while X4 also simulates its velocity. After a forward impulse of 60 m/s, the observer moved HVC-420 sideways by 1.5 m and turned it through 12°. X4 kept the original sector velocity. Its stock target-speed field changed from 60 to 58 m/s as the ship turned. During a 0.404 s real pause, game time stood still. The ship travelled 10.041 m between two pose reads. Predicting that distance using elapsed game time missed by less than 0.001 m. Using elapsed wall time missed by 24.25 m.

Sending zero velocity on its own after five seconds made HVC-420 return to the last explicitly written position. The last moving read and the first stopped read were 252.41 m apart. In the second run the receiver first read the moving ship's actual position and heading and wrote that pose back in the same update. X4 confirmed the stop 8.1 ms later at the captured position, and three subsequent reads through 0.816 game seconds recorded zero further movement. The observer's own ship stayed still in both runs.

These measurements concern one uncrewed ship in an aligned zone on native Linux. Continuous network playback still uses position writes. Connecting the velocity setter to it needs to account for the receiver's game clock during physical movement and its monotonic clock for the five-second loss deadline.

A further copied-save run used the continuous receiver, 20 synthetic orientation-and-motion packets and a native change from 60 to 90 m/s. It took 783 position readbacks. When packets ceased, the ship advanced another 446.09 m before the five-second cutoff. The receiver requested the stop after 5.005 real seconds. X4 confirmed zero velocity at the captured position 8.25 ms later, and subsequent reads found no drift.

The original run failed its 0.03 m readback tolerance once. A frame spanning the speed change missed by 0.490 m when the receipt time was treated as the instant X4 switched velocity. Replaying the same trace, 782 stable frames had a maximum error below 0.00014 m. The change frame fell within the distances compatible with the old and new speeds and was left unconfirmed. The next independent read missed by 0.000026 m. The revised classification has been checked offline. It has yet to run in a live network session.

### Native velocity after recovering a radar contact

At `26692c7a`, one native Linux cockpit tested HVC-420 after a simulated
remote pilot entered Black Hole Sun IV. The contact began on the observer's
copy in Black Hole Sun V. X4 verified its placement inside the observer's
40 km radar range and the stock radar acquired the same ship. The remote
fixture initially held still. It then sent 20 samples from an archived
flight, covering 399 m in 2.398 seconds, and went silent while its
connection stayed open.

X4 confirmed a peak total speed of 225.984 m/s with only 0.038 m/s forward.
The selected target's stock speed field read zero in all 96 probes. The
ship was moving almost directly upward relative to its nose. The original
criterion required a stock speed of at least 20 m/s, so this flight case
failed. The observer's own ship stayed within one metre of its starting
position.

The observer received and applied the last sample, sequence 327. Its
five-second prediction ended with a STOP request 5.002596 seconds after
local receipt. At 5.009476 seconds, X4 confirmed zero total speed. Across
22 subsequent position reads, the ship stayed within 0.32 mm of the
confirmed stop position. The timing was reconstructed from the retained
native log using the authenticated motion generation. The live
test evaluator had looked up the source fixture's local generation and
left timing open. The saved result still records that original verdict.
The native run used a synthetic remote peer on loopback. It did not cover
a moving initial radar contact or a Windows observer.

A separate forward-flight control kept the same 20 positions, velocities
and capture intervals, and changed only the fixture ship's orientation
to face its direction of travel. In this case the selected target's
stock speed field reached 216 m/s, and X4 read back 225.984 m/s forward
on the first velocity command. After the last sample, sequence 327, the
receiver requested STOP at 5.000564 s and X4 confirmed zero total speed
by 5.005343 s. The 23 later reads stayed within 0.47 mm of the confirmed
stop position. Playback reported `playback_failed` at the deadline.
The predeclared test required an explicit stale-data stop, so this case
also failed overall. The log records the reason reported to the cockpit
but does not identify which playback check produced it.

An offline regression reproduced an expiry between the initial clock check
and the last check before a position write. When the adapter confirmed that
it had issued no write, the running track had reported a generic failure.
At `134cf60e` this path reports expiry. An uncertain native write still
reports an error. All 41 tests across the five affected playback and radar
modules passed.

The forward control then passed in native Linux X4. The selected target
field reached **225 m/s**. After the observer applied sequence 327, the
ordinary lifetime check ended prediction and requested STOP at 5.000499 s.
X4 confirmed zero speed by 5.005594 s. Across 22 later reads the maximum
distance from the stop position was below 1.14 mm. The input trace
covered 399 m. With the subsequent coast, the ship reached 962.53 m
from placement on the observer.
The log identified the lifetime check in this run. The original failed
run's exact path remains unknown. Evidence SHA-256
`3c844264fa36c67a28fa81353ec09527ff991304610bbd2e7bb4873e78fe209b`.

## Separate map marker on Bazzite

A private native map experiment displayed a separate cyan marker at two successive synthetic ship positions on the same sector plane. Screenshots of the two predicted 18 × 18 pixel rectangles contained 52 and 0 cyan pixels at the first position, then 0 and 53 at the second. After the sample expired both counts returned to zero. A wheel event over the marker changed the stock map zoom in two runs. In a third run the camera stayed at the original zoom until the marker expired. Reliable wheel pass-through remains open. Four internal map picks at the new zoom level located a fifth point under the stationary mouse within 0.001 UI pixels. The probe restored the mouse's original map coordinates in the same UI callback.

This run used a copy of the base-game save and the pilot's normal graphics options on Bazzite. In another native run, X4's map picker accepted planes at −2 km, +2 km and the saved pilot's height of +100.80 km. An independent point on each plane agreed within 0.002 UI pixels. This single-client run supplied the marker positions locally.

The integrated receiver accepted a selected-ship sample in a native X4 map run, but X4 refused the extra UI frame. A follow-up with the player's graphics settings confirmed three active map frames. Its screenshot was taken during the opening fade, so the test stopped before sending a sample. Neither run demonstrated a moving marker from a network pilot.

In a later run with normal graphics, HVC-420 stayed selected. X4 acknowledged two synthetic movement samples, registered distinct marker frames for them and removed the frame at the end. Neither expected rectangle showed a cyan marker. The screenshots taken after the two UI acknowledgements were pixel-identical to the baseline. A UI acknowledgement alone does not establish that the window has presented the frame.

The next test sampled the actual window after each X Present completion. The stock map kept HVC-420 selected. Two injected positions went through the regular local REMOTE/SEEN interface. All 47 sampled frames at A displayed the separate marker there. At B, two consecutive frames contained 54 marker-coloured pixels at B and zero at A, 78 and 91 ms after acknowledgement. After the explicit end, the first frame still showed B, and the following two frames were clear at 87 and 101 ms. Both positions were supplied by the fixture. A later shared session supplied the flight over the regular movement connection. [Shared map flight](#selected-map-ship-in-a-shared-linux-session)

On the trial branch the ordinary Linux and Windows launchers expose this experiment through `--company-motion --company-map-marker` and `-CompanyMotion -CompanyMapMarker`, respectively. It is off by default. The selected map marker expires after one second without a fresh sample. An explicit end or loss of selection withdraws it immediately from the UI. The cockpit retains its five-second flight prediction. Native Windows rendering awaits testing.

## Visible fire in the target cockpit

One isolated Linux cockpit faced a stock Bolt Repeater ship across an 850 m firing lane. The recording covered six control triggers with no effect and six triggers that played X4's cosmetic muzzle and impact effects together. In a 566-frame capture all six triggers produced a small lighting change on the cockpit frame 92–107 ms later. The footage did not establish a visible flash on the target. A larger apparent change in that part of the image coincided with the tutorial panel fading. Both ships kept 2,366 shield points and 3,600 hull, and X4 recorded zero weapon-fired, attack or damage events throughout. This form of local feedback can be displayed without applying a second hit. An incoming shot that a pilot can recognize during multiplayer combat remains outstanding.

A second run viewed the other ship's validated exterior weapon mounts from 850 m. The stock HUD was hidden so the crosshair did not mask them. All six cosmetic impact pulses produced a visible flash on the tested exterior mount 87–103 ms after the trigger. The six control windows showed none, and the separate muzzle-only arm produced no clear flash there. Both ships' health and the native fire and damage counters stayed unchanged. This establishes an exterior effect at a known mount. Showing incoming fire in the victim's cockpit over a network remains open.

A separate cockpit test played X4's stock shield-surface impact effect on the controlled ship, on a private save without a multiplayer connection. In a silent private recording, all three effect pulses produced an in-cockpit sound. The quietest active peak exceeded the loudest sham peak by 19.7 dB. Two pulses also produced a blue shield pattern across the canopy, peaking 72 ms and 67 ms after their triggers. The first pulse produced sound but no measurable pattern through 800 ms. One sham coincided with a startup fade. Both later shams showed no pattern. Native shield and hull stayed at 2,366 and 3,600 throughout and the game recorded no shots, attacks or damage.

The target client's current health message carries a global revision and health values. Only the shooter receives the confirmed hit ID and target index. The cosmetic experiment therefore does not establish delivery of each confirmed hit to the victim.

### The pilot's own shield indicator on Linux

On November 27, one native KHI-630 cockpit received test snapshots through
the regular cockpit health bridge at `5b45759d`. Against a maximum shield of
2,366, X4 read back 2,366, 2,366, 2,340.00003, 2,261.99994 and 2,366 points.
Hull stayed at 3,600. The session result retained the last confirmed decrease
from 2,340 to 2,262 after the subsequent restoration to full shield.

Five 1280 × 720 cockpit frames were presented 22–28 ms after the matching
readbacks. At 2,262 points, the three bright columns at the right end of the
pilot's blue shield arc dimmed. Their brightest baseline blue-channel samples
at x = 729, 730 and 731 changed from 234, 223 and 198 to 144, 134 and 116.
Each returned to its baseline value after full shield was restored. The
unchanged full-shield control reproduced the baseline. At 2,340 points,
the early frame showed no comparable change at that edge.

These frames show the early stock HUD response to fixture-supplied shield
values. The test used one cockpit and no shooter or provider X4. The private
`native-shield-hud-02/result.json` has SHA-256
`cbc8154275fd05cd052b1c394c5ff00c987d211fcb17724d1576a1af4c7bcb5d`.

A follow-up held each fixture value constant through the normal five-second
full-read interval. During each interval the bridge received four ordinary
unchanged replies. Across 49 native cockpit reads at 2,340 and 48 at 2,262,
the measured shield stayed at 2,340.00003 and 2,261.99994 respectively.
The next full reads arrived at 5.04 s and 5.05 s. Through 4.57 s the 2,262
indicator remained shorter by three bright columns. By the late frame their
blue samples were 71, 58 and 52. The 2,340 indicator spanned the same columns
as the full-shield control. Restoring full shield also restored all three
sample values. This tests persistence on one Linux receiver with a stationary
fixture value. The private `native-shield-dwell-01/result.json` has SHA-256
`c6308e3d5ccd5c6399b2aa6296cac3a36f5d3519049351edf1ef81a81985cc26`.

## Selected map ship in a shared Linux session

Two native Bazzite clients joined the standing Fedora server. XNA-002 selected BBS-493 in the stock map. BBS-493 flew using stock throttle. A server-routed sample 18.11 m from its starting position moved the separate arrow from screen coordinates (631, 337) to (631, 334) in presented frames. The selected local ship remained at its original map position. The recorder retained the displaced pixel observations. It saved only the baseline image before a tiny change in the map camera distance stopped the test.

During this interrupted flight the most recent movement acknowledgement seen by BBS-493 was sequence 229, at +214.64 m with 54.25 m/s forward velocity. The next verified Fedora save held +13.44 m, matching sequence 205 to the precision of the save. A transport acknowledgement records acceptance of a sample. The provider log does not say whether X4 received a write for sequence 229 or why an older position was saved. In a separate offline comparison, graceful departure persisted a fresh pending pose and discarded an expired one under the existing three-second rule. Which path ran here remains open.

In the following live flight BBS-493 moved 2,052.34 m. On XNA-002's map its separate arrow moved 282 pixels, from (631, 337) to (631, 55). Two consecutive presented frames at the furthest location contained 53 and 46 marker-coloured pixels at the predicted position and none in the original rectangle. The observer acknowledged 164 genuine map samples. The stock selection, guidance and XNA-002's position stayed fixed. The test retained full screenshots at the start and furthest position. Both X4 instances ran on Bazzite and joined Fedora over the LAN. On the final zero-velocity sample the ship had travelled 2,411.69 m. The newly confirmed save matched that position within 0.7 mm. The other ship stayed at its saved position. The furthest map screenshot also shows the separate arrow overlapping the stock Map toolbar label. The subsequent toolbar fix hides the arrow over the measured toolbar rectangle. Mocked layouts at two UI scales passed. See the November 27 toolbar capture below.

### Watching a pilot in another sector

HVC-420 stayed in Black Hole Sun V and selected KHI-630 on the Black Hole Sun IV map. The moving pilot's acknowledged sample and the observer's receipt agreed on a 7.703 m change along X. The separate marker's registered screen position moved two pixels left. The viewport, five map calibration readings and stock selection stayed fixed. Two presented frames at each position showed a change in cyan pixels, but the arrow overlapped the stock selection icon. The images cannot isolate the two-pixel translation of the arrow itself. Closing the map withdrew its subscription while the other pilot continued transmitting. All three X4 processes ran on one Linux host. This provider routed movement with its ship-position writer disabled.

A December 2 comparison of the two retained full-window images found 51 and
52 cyan pixels in a fixed 26 × 26 pixel box around the selection. Their
intersection over union was 0.661 without translation and 0.392 after the
predicted two-pixel shift. An adjacent edge patch was pixel-identical. Both
images have the marker enabled. There is no matching marker-off image of
this selection from which to subtract the stock icon.

On November 27, an isolated Linux cockpit moved the fixture marker from open
map space to a point over the stock toolbar, then back. The first two open-map
captures contained 0 and 54 cyan marker pixels. Over the toolbar, both captures
contained zero, and X4 had removed the marker layer. After returning to the
open map, the two captures contained 55 and 54. The stock selection icon
remained pixel-identical throughout. The predefined test required the marker
in both initial frames and exact toolbar colours. The first frame still showed
the earlier state, and toolbar colour values varied by up to two RGB levels.
The original check therefore remains failed. The six retained frames document
the eventual visibility transitions. The private `toolbar-presentation.json`
and its subsequent pixel analysis have SHA-256
`93a76ea9b878334133af640eff49b16fa7017162aabe4f0fb8500f49243f5e1d`
and `2f2b25b7920dfe762e344a882b145fd2e47bcb5967bc08137bc7f6004bb54178`.

## Leaving normally while still moving

A single native Linux pilot joined a separate Linux provider on revision `6a9cc6cc` and used the regular leave path while flying. Its last TLS acknowledgement, sequence 31, carried a position 17.18 m from the start at 39.50 m/s. The client requested departure 120 ms after that sample was captured. The provider also received sequence 32. After inspecting the ship in X4, it found that sample was 3.246 s old and discarded it under the three-second application limit. Sequence 29 was the last position X4 verified. The paused readback and the confirmed save both placed the ship 8.89 m from the start. The three unused ships kept their positions.

Both games exited normally. This demonstrates that a graceful departure while moving can save an earlier position than the last network acknowledgement. The records distinguish the rejected final sample from the last applied one. They do not break down the 3.246 s into time spent waiting in the queue, processing the native inspection and checking ownership.

In a later run on `e2346578`, the pilot received a provider acknowledgement for sequence 30 at 33.73 m/s. The test triggered departure 217 ms after the client captured that sample. The provider verified sequence 31, 4.542 m farther along the flight path. The paused readback and the confirmed save agreed within 0.2 mm. The confirmed checkpoint pointer was updated 61.46 s after the client test's local leave trigger, according to the two file timestamps. The test did not timestamp a leave acknowledgement from the network. No inspection expired during this run. It establishes that a newer in-flight sample can reach the save and leaves the cause of the earlier 3.246 s inspection open.

Subsequent providers recorded the time from network acceptance to the start
of a native inspection, the time spent dispatching it and the time from dispatch
to its completed check. These measurements belong to two different sessions.

| Provider and sample | Before inspection | Dispatch | Dispatch to completed check | Position kept at pause |
| --- | ---: | ---: | ---: | --- |
| Bazzite, BBS-493 sequence 226 | 2.853 s | 0.010 s | 0.850 s | Sequence 221 |
| Fedora, HVC-420 sequence 87 | 1.751 s | 0.017 s | 2.176 s | Sequence 82 |

Both samples expired at the check after inspection. On Bazzite the inspection
began during flight and completed during preparation for the final pause.
Both clients exited normally. Their order of departure is unknown. On Fedora
the inspection began during pause preparation. Dispatch accounted for less
than 20 ms in each case. The last interval includes X4 processing, provider
scheduling and receipt checks. The private provider results have SHA-256
`24c9f8c3ffe8152fbb573455d0c6f8efa7df1de9b033577bf312b2aa52d663e2`
and `2c2c43c273a2033dfb22e6ecba3d7853b93ea386889bed577f60c904b73e29a9`,
respectively. The Fedora run did not confirm a new departure save.

When several ships have pending positions at the last departure, the provider
now inspects the oldest still-valid position first (revision `ab729d8c`).
A new sample replaces its own ship's previous position. During the final
pause this can put a newer sample in an earlier queue slot than another ship
whose sample expires sooner. A two-pilot loopback regression put both samples
through the checks before expiry, using a controlled clock. The three-second
limit still applies after the native inspection.

On 2 December an offline replay used the real movement service and pose
writer with a controlled clock and a simulated X4 adapter. One ship
reported X positions 10, 20 and 30 m. It left after the service accepted
the 30 m position. When inspection of the 20 m sample finished, that
sample was 3.65 s old and the newer sample was 1.60 s old. Inspecting
the ship again took the newer sample to 3.25 s. Both samples expired,
and the simulated pause readback stayed at 10 m.

An offline alternative used the successful same-sector identity check
for the newer sample of the same pilot and ship. The writer dispatched
at age 1.60 s and read back 30 m at age 1.96 s. An inspection that
returned the bridge's explicit late-response status still permitted no
write. Neither case ran X4 or published a checkpoint. The shipping
writer continues to inspect each selected position separately.

### Simultaneous departures followed by a cold restart

A native software-rendered Bazzite provider accepted two simulated pilots on
separate ordinary TLS client connections. Both received a receipt for their
second position in Black Hole Sun V and disconnected. Their positions were
still queued at the start of the final drain.

| Ship | Final acknowledged movement | Age at start of drain | Position saved and read after restarting X4 |
| --- | --- | ---: | --- |
| XNA-002, index 1080 | Sequence 2, −4 m along Y | 0.540 s | Sequence 2 at (23000, 99996, 1500) m |
| BBS-493, index 1077 | Sequence 2, +4 m along Y | 0.427 s | Sequence 1 at (20000, 100000, −1500) m |

The older sample was already first in the native queue. The provider inspected,
applied and verified XNA-002's position. By the time it checked BBS-493's
sample before inspection, its age had reached 3.229 s. X4 kept the earlier
position. The two-ship latest-position test therefore failed. Ordering by age
alone cannot guarantee persistence of every pilot's final sample.

After the provider had stopped, a second Linux X4 process loaded a copy of the
marked checkpoint. Its Mission Director and UI position reads for both
registered ships matched the independently parsed save coordinates exactly at
the readers' precision. Both providers closed normally. This exercises the
native final save and cold load with simulated pilot input over loopback.

The checkpoint was `checkpoint-4a442a9c76dd44fea33cc1c8758fe835`, save
SHA-256 `2713e40f64313408c1d6d97c7893280eaae873f67db8fb7e77e424e596557d91`.
The private departure comparison has SHA-256
`2c96dc732e928ecd0c4d5fd130bdef82b6617e0800cb0d5e2c89312ab56ded33`.
The cold comparison has SHA-256
`66b6864b8bdebc88239ba08a9358a5b2688e842ef2ac124bbe29a6acbd529fe4`.

### Four pilots leaving in two groups

A loopback rehearsal opened four independent TLS pilot connections. Each
downloaded the checkpoint and received its ship assignment. A fifth received
`Session Full`. The two remaining pilots continued to receive motion
acknowledgements after the first two left. The simulated provider paused on
the last departure.

Two attempts to repeat the scenario with a native Linux provider at
`a9dc4e60` ended during startup, before X4 offered a checkpoint. On the
second attempt the test supervisor recorded 20.33 GiB of available memory
and a 10-second full-memory pressure average of 0.36%, above its 0.20%
limit. No pilot joined and no save was produced. This leaves four-ship
persistence unverified. Guard log SHA-256:
`714324faf2356de7326b42d0917f67fa05baec967a9bc03b697e20c91088bf0d`.

## Two real Linux clients at 35.66 km

Two separate native X4 processes on Bazzite joined the standing Fedora server over the LAN. BBS-493 and XNA-002 resumed at their saved positions in Black Hole Sun V, 35,663.72 m apart. Both cockpits recognized the other pilot and returned movement receipts. BBS-493's native radar read 35,656 m against a 40,000 m radar range. This trial used the older V3 position-and-velocity format so that the standing provider and existing invitations could be kept.

The later pilot received its save offer 240.56 s after requesting it. One observed part of that delay was 99.66 s between Fedora publishing its checkpoint and confirming it for use. Downloading and installing the verified 16.23 MB file took 0.53 s. Native admission followed 46.42 s later. Both X4 instances were in their seats before the instrumented throttle attempt. The local input runner exited before any displacement was measured, so this run establishes a distant radar contact and a later join only.

On this older Fedora build, the later-join path validated the same checkpoint at several stages. The client polled twice after a not-ready reply, with only 0.1 s of deliberate waiting each time. A subsequent optimization on the trial branch combined the two full passes used to verify the saved marker when its reference table fits in memory. On one of the downloaded archives, a paired Linux measurement reduced that check from 6.33 to 2.94 s wall time. Both versions verified the same digest. Total join time with the change still needs measurement.

A separate check reads the save name and game time when the provider publishes a checkpoint. It used to compare all three metadata counters at every XML element. On a 26.33 MB compressed X4 save, one low-priority run per version took 13.63 and 9.69 CPU seconds respectively after restricting those comparisons to the relevant elements. Both versions verified the full file and returned identical evidence. This measurement covers the metadata check alone.

After fixing the input runner, a second flight began at the same measured separation. With ordinary thrust, BBS-493 travelled 3,500.57 m. The pilot requested braking at 3,039.43 m and the source later reported 0.385 m/s. In XNA-002's cockpit, X4 returned 42 native readbacks of BBS-493. Its displayed ship passed 1,235 m, 2,029 m and 2,828 m from its starting position before reaching 3,500.58 m. XNA-002 stayed within 0.001 m of its own saved position. The pilots ended 34,795 m apart.

Both instances also measured the distance between the two ships with X4's own distance query, about every 0.4 s. For 51 observer readings during the commanded flight, the nearest pilot reading on the shared Bazzite monotonic clock was within 0.167 s. The median absolute difference in reported range was 16 m and the largest was 32 m. Both eventually reported 34,792 m. This comparison includes sampling delay and measures only the distance between the ships.

These reads establish continued movement of the correct ship in native X4 at far radar range. The 0.00070 m maximum readback discrepancy measures how closely X4 applied its last local write. End-to-end flight accuracy, frame smoothness and movement of the rendered radar icon still need separate measurements. Both clients ran on Bazzite in separate isolated displays. Travel drive, V4 attitude and a Windows internet observer were outside this run.

The two ships started inside each other's radar range. For automatic radar discovery, the server supplies active pilot IDs and the client checks its local ship's sector and radar range before subscribing. The cockpit observer also excludes ships with an assigned NPC pilot. A ship returning from beyond radar range with a stale local position, and a remote player who retained a Company captain, require separate flight tests. [Cockpit selection](../src/authority/md/company_cockpit_observer.xml) · [Movement subscriptions](../src/authority/company_motion_service.py)

After the last pilot left, both Fedora checkpoint pointers agreed on `checkpoint-0bfdf9b07aa848d089df679fe298478c` (save SHA-256 `8da5731e10a8d1439b58f829d0caf2526a597a7929a92723c66c8ffa73048d55`). The saved BBS-493 position was within 0.001 m of both its final acknowledged position and XNA-002's independently received position. XNA-002 stayed at its saved starting point. The original human-session checkpoint and the preflight checkpoint retained their verified hashes. A cold restart from this newly saved flight was outside this test.

Both games exited and released their native resources. Both Linux launchers reported a participant cleanup failure. The cleanup code did not recognize the valid continuous-playback option when removing the local motion configuration. A regression fix on the trial branch covers this generated format. These clients also reported the expected paused world marker; their stock launcher leaves its independent exact-loaded-file proof flag false.

## Stationary turn across two V4 clients

A software-rendered Linux provider and two native Linux clients ran in separate processes on one host using an isolated copy. The clients began 4.24 km apart. The BBS-493 pilot applied stock steering for 0.18 s while stationary. Its reported yaw changed by 1.83°. XNA-002 read back three rotations of the same ship on radar while its position stayed fixed. For the largest of these samples X4 applied 0.0312974900 radians against a requested 0.0312974893 radians. The test driver required a 0.035 radian turn before engaging travel drive and ended without issuing the travel command. This run establishes transfer and application of a small rotation. Travel flight and the visible smoothness of a larger turn still need testing.

### Stock pitch and roll in two Linux cockpits

On revision `e6924289`, two regular Linux X4 clients and one native provider
ran on the same Bazzite host. BBS-493 pitched up while stationary, then rolled
left. X11 recorded the press and release of each stock key. XNA-002 observed
the registered BBS-493 on radar. Independent stock position and rotation
queries on the two clients gave the following measurements.

| Maneuver | Pilot cockpit | Observing cockpit |
| --- | ---: | ---: |
| Pitch before roll | +16.507° | +16.507° |
| Peak left roll | −17.427° | −17.354° |
| Last roll reading in the common measurement interval | −0.080° | −0.119° |

The pilot's roll angle fell toward zero after the key release. The experiment
required a stable bank of at least 5° for 1.5 seconds, which the source ship
never produced. The overall test failed this requirement. The observer did
follow the transient bank and its return. Across 11.24 seconds, 68 native
playback reads matched 43 distinct acknowledged source samples by ship,
generation, sector, sequence and capture time.

The ships passed 10° of pitch and bank at different times. Bracketing each
crossing with the adjacent independent native reads on the shared monotonic
clock gives 217–336 ms of lag while pitching up, 202–323 ms while banking
and 181–295 ms while returning through the same bank angle. These intervals
include sampling and playback on the shared Linux host. WAN flight and pilot
perception require separate evidence.

The provider saved and stopped. The observer exited successfully and the
pilot's test process reported the failed hold condition. Both source seals
matched and all native X4 processes exited. The private trajectory summary
has SHA-256 `9a2f86a055cfd38d6e55aacab804c397e3f6f1cb1e3fa0de36259f3705e2a98f`.
The crossing intervals have SHA-256
`1366c86fe8b4eaca3538179b92360f90fa7ac2e4fa75bf0dc1d05c8582e892c7`.

## Travel drive and braking with two V4 clients

In a fresh copy, BBS-493 steered left by 29.6° and engaged the stock travel drive. Its native HUD reported travel active in 70 samples and a peak of 651 m/s. The largest velocity acknowledged from the pilot’s timed position samples was 582.58 metres per real second. The pilot requested braking at 3,345.84 m and came to rest 4,980.57 m from the starting point. The private runner also required 850 m/s for its high-speed check. That threshold was not reached, and the overall runner timed out.

XNA-002 recorded 146 native position readbacks for BBS-493 on radar. Its local representation went **216.09 m beyond the pilot's final position**. It returned to within one metre in about two seconds and eventually matched the pilot's final XYZ exactly. This is a gameplay-relevant braking error, even though X4 applied each individual position write to within 0.002 m. The target was unselected in all stock HUD checks. This run establishes travel-mode movement across almost five kilometres on Linux loopback. Target-speed display, high-speed WAN flight and human-rated smoothness remain open.

The observer ended at the pilot's reported yaw of −29.63°. The two games also measured ship-to-ship distance independently. From the first nonzero stock speed until the brake request, 25 paired range readings differed by a median of 16 m and a maximum of 74 m. Each pair came from native queries less than 74 ms apart on the same host clock. While the pilot braked, 13 pairs differed by a median of 50 m. The largest difference was 265 m. The pilot read 5,522 m and the observer 5,787 m just 1.5 ms apart. All 13 pairs in the five seconds after the stock speed first returned to zero agreed at the displayed metre. These are scalar range readings, so agreement alone cannot establish the ship's heading or full position.

During the scripted brake, the private input runner spent 2.95 real seconds sending two keyboard commands without servicing its motion sender. The pilot's native speed fell from about 595 to 230 m/s. Seven observer readbacks still referenced the same pre-brake sequence. The next logged sequence was already correcting the position. The recording did not retain individual packet arrival times or the newest velocity used for each write. It cannot separate smoothing delay from the gap in publication. The runner now services the sender while holding either key. A simulated link failure still released both keys.

Neither human launcher uses this input runner. In the earlier human flight the receiving client logged 127 consecutive reacquisition refusals after the first correction failed. To distinguish delayed data from a rendering error in future flights, continuous cockpit readbacks now include the newest input sequence, its velocity and its age on the receiver when the position was written.

A later three-instance Linux run used the adjusted input runner and the pilots' ordinary graphics options in disposable profiles. BBS-493 travelled 5,156.97 m, reached 656 m/s on its stock HUD and reported 0.47 m/s when the runner confirmed braking. During the 4.025 s brake-input window, eight newly captured pilot samples reached the observing X4 instance. Across 44 input-qualified position readbacks, its largest recorded overshoot along the flight path was 0.124 m. Its final position was within 0.001 m along that path. The flight, graphics settings and sample timing differed from the earlier run, so the comparison does not isolate the runner change.

XNA-002 selected BBS-493 in its stock cockpit. Its native target readout showed separation increasing from 4,243 to 5,852 m and a bearing change of 58.9°. The target speed stayed at 0 m/s during position-only playback. The source had a fitted travel maximum of 3,649 m/s and its measured speed peaked much lower in this flight. The cockpit screenshot collector returned no usable frames. The appearance of the radar symbol remains open.

A separate loopback regression reproduced a lost final brake update when the local UDP queue contained one ship sample followed by 32 view messages. The launcher discarded the sample while draining the remaining messages. It now retains the newest valid pose until the queue drains. A fresh brake supersedes an older pose and is published once. Pausing, losing the cockpit or reconnecting invalidates earlier poses. This was reproduced with real local UDP sockets and scripted samples. Its contribution to the human flight is unknown.

### The selected contact on the stock cockpit radar

A single Linux X4 observer replayed 18 position and orientation samples from the 5.16 km two-pilot flight above. This segment moved BBS-493 by 3,048 m. The observing ship stayed fixed, the stock radar stayed in the same mode at 40 km range, and the measured bearing to BBS-493 changed by 40.07°. X4 read back 1,739 position applications.

At the two ends of the replay, screenshots showed BBS-493's selected contact on the cockpit radar at (673.5, 602) and (693.5, 620.5) in a 1280 × 720 window, a **27.24 px displacement**. Clearing the target removed the gold corners and left the green contact visible. Reselecting BBS-493 restored the corners at the same final position. The starting selection was dimmed by the cockpit fade. Later brighter frames at the starting position showed the same corners. These images establish the two radar positions. Smoothness through the intervening frames and radar behavior during a Linux/Windows internet flight remain open.

## Native target speed during a travel-speed transition

An isolated Linux observer at `4e6ff418` replayed 64 localhost movement packets against BBS-493 from XNA-002's cockpit. The first two positions came from the recorded superhighway flight. The remaining packets described a scripted 180 → 2,900 → 150 m/s flight. This internal option uses X4's native velocity for ordinary flight. Above its 2,500 m/s limit it requests a native stop and continues displaying movement from positions.

X4 measured 180.00 m/s on BBS-493, and the stock target-speed getter returned 178 m/s. The fixture then held the first genuine stop reply for 354 ms after X4 executed the stop. Four new positions arrived while the client waited. Playback kept tracking the same ship, issued no pose writes during the wait and covered another 3.75 km from position updates after confirmation. On slowing down, the native reading reached 149.71 m/s and the stock getter returned 149 m/s.

When packets ceased, the observer requested its final stop after 5.009 seconds. X4 confirmed the stop 7.1 ms later. The target stayed at zero speed, with a 0.24 mm difference between its stop position and the verified anchor. XNA-002 stayed fixed across 1,355 frame checks. The trial recorded 1,162 pose readbacks and a maximum deviation of 1.447 m from the expected pose. The sealed source was preserved and X4 exited. This test used one running observer. Target speed during an independently piloted internet flight remains open. The private result has SHA-256 `5ff53b5683bc969bb391727bf7c1c7b0ba611385ad52bd4b12d887eec40bbedf`.

## Two independent cockpits measure stock target speed

BBS-493 and XNA-002 joined a private GPU-free X4 provider over pinned local TLS at `94f247e5`. BBS-493 used stock acceleration and braking. XNA-002 followed the existing registered ship using the internal native-velocity option. All three X4 processes ran on one Linux host. Separation started at 4.24 km and remained at least 3.74 km throughout the measured flight.

The source's stock speed peaked at 253 m/s. Its acknowledged movement samples peaked at 251.86 m/s. The observing cockpit's stock target-speed getter reached 249 m/s and returned to zero after braking. These are separate peak readings. Eleven moving readbacks matched the identity and sequence of authenticated source samples. X4’s position was within 0.357 m of the observer's locally predicted pose. Comparing each readback directly to its earlier source packet gives distances of 0.606–51.917 m. Neither figure measures the source and observer at the same instant. The observer kept its position, and both ships agreed on the heading of this straight leg. The experiment did not test a turn or travel drive.

During 7.26 s of movement, 46 separate observations of the target’s native position fell between retained source capture times on the same Linux monotonic clock. Linear interpolation of the source positions gave an estimated separation of about 19 m at the median and 71 m at the peak. Requiring consecutive source sequences left 36 observations, with a median of 21 m and the same peak. Along the straight route, 23 samples with sufficient speed and consecutive brackets gave an estimated 0.23 s median lag (0.18–0.29 s). The observer timestamp preceded its native position getter, and samples were about 150–175 ms apart. These estimates do not establish frame-by-frame smoothness or one-way network latency. The private comparison summary has SHA-256 `d1b8698085268edfb27bfcbda97bc5ce5bec36b72b006c0ad626da4e3a0b9a58`.

The flight exceeded its predeclared 600 m limit. The source had travelled 773.63 m by the stopped acknowledgement. The private input controller requested braking when its latest acknowledgement showed 256.99 m, and recorded key release 1.97 seconds later. An earlier attempt stopped before key-down because its input pulse exceeded the test helper's limit. Neither run is counted as a complete pass.

The provider paused and saved BBS-493 within 1.58 mm of its final acknowledgement. It verified checkpoint `checkpoint-6ef94e6754254ec6bf941f97707df2ff`, SHA-256 `361e6601cda68c21a1e098e21d8c401b6446e1219caebe614644e939a4eefea1`. The mover and provider exited normally. The observing client reported a cleanup error after X4 had exited. On a disposable copy of its configuration, the ordinary cleanup parser rejected the serialized native-velocity option. Private revision `e8ba6f97` accepted that option in its valid position and removed both sets of credentials from the copy. All owned processes were reaped, and the sealed source matched after shutdown. The private flight and teardown records have SHA-256 `237d39d0d8181e2d4b40a10e7eb6bcbbe3ee466d02647f8d1679e2115e8ec1f7` and `f38f20d0bc6e691925fdaeeae238b63489c59e6be24c3b59e8687b07256596c9`. Smoothness in a human Windows/Linux internet flight remains open.

## Cold rejoin after the measured stock flight

A new provider process at `e8ba6f97` opened a copy of the confirmed departure checkpoint from the flight above. One ordinary Linux client downloaded its marked offer and took the helm of BBS-493 again at registry index 1077 in the same sector. The first native position was 0.007 mm from the saved position and 1.587 mm from the preceding flight's final acknowledgement. The new movement connection independently acknowledged the returning position.

The client exercised the same native-velocity configuration as the earlier observer and exited normally. Checks on its owned configuration verified removal of the participant and movement credentials. The final departure saved BBS-493 at the same coordinates in checkpoint `checkpoint-56bf482ba1c146d7b1155ab9dbb7b3ab`, SHA-256 `6c36c095a09c64061add0b33b1016211cd2b2261d5cff59027854c2360c1a9dd`. The client and provider exited with status 0. The original and copied source seals matched. The private result has SHA-256 `e33b1c38fc5cebc975f8d6c4e397fbf8db35a685ffa53c6790eddd0b0bf34f03`.

## Offline validation

The Linux run of `tools/dev/check.py` on `86327b21` discovered 6,057 tests. 6,031 passed and 26 were skipped. There were zero failed assertions and zero test errors. The strict runner returned exit code 1. Fourteen tests require Windows. Twelve require additional reference files or a released tool absent from this checkout. The subsequent cockpit-health and saved-marker fixes passed their focused checks. The full-suite result applies to the named revision.

The later Linux run at `94f247e5` discovered 6,091 tests. The first strict run returned 12 errors caused by an absent local sector census and skipped 59 tests. Once the genuine census and available platform references were supplied, the 71 affected cases produced 43 passes and 28 skips. Two of those skips then passed against the locally resolved stock X4 XML. Across these runs 6,065 distinct cases passed. The 26 remaining cases require Windows (14), missing reference inputs (11) or the released lane tool (1). The strict suite remains incomplete. A subsequent test-fixture change at `fdc6e3d6` supplies a validated synthetic census for the offline installers so a fresh checkout can exercise those cases. The native census checks still use their original evidence.
