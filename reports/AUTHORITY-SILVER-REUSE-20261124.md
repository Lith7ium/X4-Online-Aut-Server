# Silver's lockstep build and the authority fork

The 24 November review used upstream `cea737b1` and the Windows installer
workflow for `d4b964a6`, which produced a 43,578,083-byte artifact. The combat
review on 26 November used Silver's Windows prerelease `rk16`, published as
`playtest-2026-11-25`. The tag and upstream main pointed to
`61d7ed6b622381033d1a4031d5beb221bf4b17b4` at review time. The upstream
game runs below come from Silver's reports.
[Installer build](https://github.com/Unofficially-Online/X4-Online/actions/runs/45324840981)
· [24 November revision](https://github.com/Unofficially-Online/X4-Online/commit/cea737b1)
· [rk16 prerelease](https://github.com/Unofficially-Online/X4-Online/releases/tag/playtest-2026-11-25)

| Capability | Evidence on Silver's branch | Use on the authority fork |
| --- | --- | --- |
| Windows onboarding | Two physical Windows PCs at one site used the CI MSI, the game's Multiplayer menu and a join code. They loaded together and stayed in sync past tick 2,154 over a VPS relay. | Reuse Steam discovery and the user-facing flow. Keep our pinned, direct Linux-host connection. [Product run](https://github.com/Unofficially-Online/X4-Online/blob/cea737b1/docs/NETPLAY.md#L647-L689) |
| Mid-session join | A second X4 instance on one Windows laptop joined at tick 3,324. The 188 MB join package compressed to 27 MB. The host paused for about two minutes. One controller drift is fixed; another is open. | Publish a verified temporary save into the final slot. Our host can pause during joins, and its checkpoint remains the source of truth. [Drop-in](https://github.com/Unofficially-Online/X4-Online/blob/cea737b1/docs/NETPLAY.md#L691-L703) · [Controller findings](https://github.com/Unofficially-Online/X4-Online/blob/cea737b1/reports/LOCKSTEP-FAST-JOIN-20261123.txt) |
| Trade and fleet orders | Both test pilots bought and sold 20 food rations through stock menus. Holds and account agreed for 8,174 ticks. A separate test issued remote fleet trades over 9,287 ticks. The orders tests checked actual ship behaviour after Move, Follow, Protect, Attack and Dock. | Use stock menu callbacks and physical end-state checks. Submit each accepted financial or fleet command once to the authoritative X4 world. [Playtest results](https://github.com/Unofficially-Online/X4-Online/blob/cea737b1/docs/PLAYTEST.md#L1462-L1508) · [Scenario code](https://github.com/Unofficially-Online/X4-Online/blob/cea737b1/tools/dev/action_tests.py#L304-L431) |
| Boarding | A wing destroyed a Xenon ship, and marines claimed an ownerless scout. Hostile boarding was listed among the unrun actions. | Reuse crew and ownership observations. Hostile boarding between participants needs its own test. [Combat and claim](https://github.com/Unofficially-Online/X4-Online/blob/cea737b1/docs/PLAYTEST.md#L1495-L1536) · [Remaining actions](https://github.com/Unofficially-Online/X4-Online/blob/cea737b1/docs/PLAYTEST.md#L1778-L1785) |

The sector and movement work offers a targeted test for our next handover.
Silver exercised players separating into different physics scenes and
rejoining. His join report traced a medium ship's drift to the *starting
rotation of its movement controller* even though the positions initially
agreed. For our server-led motion, compare orientation, angular velocity
and the first frames after an ownership change alongside position and
velocity. The lockstep replay and process-local controller records depend
on a shared simulation tick. Adopting those records would require a separate
architecture decision.
[Sector observations](https://github.com/Unofficially-Online/X4-Online/blob/cea737b1/docs/PLAYTEST.md#L1115-L1139)
· [Join fix](https://github.com/Unofficially-Online/X4-Online/commit/cea737b1)

## Combat review and authority decision, 26 November 2026

- **Fire and aim in `rk16`.** Each client replays the slot's trigger on the
  ship's active primary group through X4's native weapons. Target selection
  replays a portable object reference. Manual aim carries a point in the
  ship's frame and aim flags. Secondary fire uses the slot's soft target and
  the stock `shoot_at` controller. These are reference points for observing
  the native shot and matching it to a ship on the authority fork.
  [Fire](https://github.com/Unofficially-Online/X4-Online/blob/61d7ed6b622381033d1a4031d5beb221bf4b17b4/src/native/engine/lockstep_pilot_fire.h#L319-L374)
  · [Target](https://github.com/Unofficially-Online/X4-Online/blob/61d7ed6b622381033d1a4031d5beb221bf4b17b4/src/native/engine/lockstep_ui_replay.h#L767-L790)
  · [Aim](https://github.com/Unofficially-Online/X4-Online/blob/61d7ed6b622381033d1a4031d5beb221bf4b17b4/src/native/engine/lockstep_pilot_aim.h#L20-L50)
- **Hit authority in `rk16`.** Hits on NPC ships stay native on each peer.
  For a keyed single-hit projectile against a player-slot ship, `rk16`
  defaults to the victim's claim. Every peer validates the claim against
  its copy of the projectile and target and applies the accepted outcome
  through X4's `OnHit`. Beams, piercing bullets and shots without portable
  shooter identities stay on their native paths. The relay exchanges input
  records and compares state digests. This claim path relies on peers
  simulating the same projectile identities, world and ticks.
  [Defaults](https://github.com/Unofficially-Online/X4-Online/blob/61d7ed6b622381033d1a4031d5beb221bf4b17b4/tools/dev/native_gate_defaults.lua#L213-L221)
  · [Hit handling](https://github.com/Unofficially-Online/X4-Online/blob/61d7ed6b622381033d1a4031d5beb221bf4b17b4/src/native/engine/lockstep_hit_native.h#L24-L56)
  · [Validation](https://github.com/Unofficially-Online/X4-Online/blob/61d7ed6b622381033d1a4031d5beb221bf4b17b4/src/native/engine/lockstep_hit_claims.h#L268-L290)
  · [Relay](https://github.com/Unofficially-Online/X4-Online/blob/61d7ed6b622381033d1a4031d5beb221bf4b17b4/tools/dev/native_gate_relay.py#L334-L390)
- **Scope of upstream tests.** An earlier scripted PvP fixture recorded 70
  applied hits across 6,300 ticks, with six deaths and five respawns. Its
  ships had no missile launchers. In the `rk16` two-instance test on one PC,
  player 2's turrets hit in enemy, fighter and defend modes. In “attack my
  current target,” they acquired the intended target but logged no hit.
  [PvP fixture](https://github.com/Unofficially-Online/X4-Online/blob/61d7ed6b622381033d1a4031d5beb221bf4b17b4/reports/LOCKSTEP-CENSUS-20261028.txt#L1348-L1358)
  · [Turret results](https://github.com/Unofficially-Online/X4-Online/blob/61d7ed6b622381033d1a4031d5beb221bf4b17b4/docs/PLAYTEST.md#L1523-L1586)
- **Close-range regression.** Silver records an earlier player firing at a
  Terran corvette. A position predicted ahead of the visible projectile
  missed the hull on all 50 native hits. For our fork, include a point-blank
  burst alongside a deliberate miss and keep X4's observed hit as the input.
  [Upstream diagnosis](https://github.com/Unofficially-Online/X4-Online/blob/61d7ed6b622381033d1a4031d5beb221bf4b17b4/src/native/engine/lockstep_hit_native.h#L30-L44)

The authority fork will take the hit confirmation for a player-fired shot from
the shooter's X4 instance, in both PvE and PvP. For an NPC-fired shot, the
simulation currently assigned to that NPC confirms the hit. The central world
authority verifies the reporting simulation's current assignment and the
registered attacker and victim, then applies each accepted impact at most once
and publishes the resulting state. For simultaneous attackers, server X4
applies confirmed impacts in arrival order to the target's current shields
and hull. Both shots count even when both pilots observed the same local
remaining shield value. Retries of the same impact must resolve to
the original result. A recipient's local hit observation can support diagnosis.
The impact identity must survive retransmission and use the shared registry
and a shot or impact identifier in place of process-local X4 handles.

The fork has measured native damage and projectile attribution in an admitted
Linux cockpit. A separate paused provider applied one recorded shield value and
verified it again after a cold load. Live impact submission, duplicate handling,
and matching health in the provider and both human cockpits remain to be tested.
[Native combat capture](AUTHORITY-REGISTERED-PILOT-COMBAT-20261125.md#occupied-pilot-hit-through-the-regular-linux-capture)
· [Shield replay](AUTHORITY-SHIELD-REPLAY-20261126.md)

## What the LAN builds and Silver's rk18 contribute

**Damage capture.** In LAN 7.4.1, eight native batches applied 16 hits from a human Windows pilot to the Linux host in 0.37 game seconds. Both pilots confirmed the damage in that direction. The LAN 7.5 report also records human PvP damage and destruction of an NPC. The archived implementation (`4078f44`, `x4lan_shot_capture.xml`, cues `Shield`, `Hull` and `Classify`) counted actual shield and hull damage events. It excluded same-frame collisions and the hull overflow of a counted shield hit. A cumulative count per shooter, victim and generation allowed a receiver to acknowledge an already applied count. Its attacker check used the target's last attacker in a controlled combat setup.

Two archived native controls give us attribution tests we can reuse. With two ships firing the same stock pulse weapon, the recorded attacker matched each of 34 canonical player-hit events, including eight pairs from different shooters at the same game time. Eight hits had an older last-attack timestamp. A separate test counted 273 stock hits exactly once across full shield, overflow and empty shield, and excluded two collision damage callbacks from a subsequent ram. That test restored the local damage during its callback. Our shooter keeps its local damage, so its overflow handling needs an independent check. Both original native logs still match the archived SHA-256 digests. The test IDs are `last-attacker-02` and `damage-dedup-06` in the LAN archive.

The authority fork's recorded duel shows why the event choice matters. The firing ship saw 47 distinct shield debits of 26 points, from 2,366 to 1,144. X4 recorded those debits at 26 different game times, with up to four at one time. Each callback named the firing ship as last attacker. The direct attack notification occurred once, at the first debit. The production sender forwarded that one contact. A tracker keyed only on game time would merge real hits. Adding the direct notification to all 47 debits would double-count the first contact. Multiple shooters or environmental damage require their own attribution evidence before these damage callbacks can drive the shared world. [Authority duel](AUTHORITY-TWO-COCKPIT-COMBAT-20261126.md)

**Motion.** The archived LAN player path (`coop_game.lua`, `applyVelocity`) sent a timed position, orientation and their rates. It also set the observed ship's *native linear velocity* to the derivative of its displayed path and released that override on loss. In a separate native Linux experiment with 24 shots, an X4 ship moving sideways by position updates at 100 m/s had zero native speed. Its projectiles had a median lateral speed of 1.558 m/s. With the native 100 m/s velocity applied, their median was 99.549 m/s. The validated setter used a free ship in an aligned zone, sector and cluster. LAN 7.5 still had human reports of highway jumps. Its NPC position path did not perform the same native velocity write. The authority cockpit currently uses the transmitted linear velocity to predict XYZ. Its position setter preserves the observed ship’s local yaw, pitch and roll. Correct remote heading during a turn and native speed for combat are still separate requirements.

Silver's rk18 still interpolates between two locally simulated poses with a common parent and compares predictions against the next measured pose. We brought the latter comparison into our replay tool. Over 42 comparable intervals of our recorded gate flight, holding the previous position missed the next capture by 195.69 m on average. Projecting with the **previous** reported velocity reduced the mean to 4.96 m and the maximum to 17.32 m. The first interval had 146.90 m of travel before a prior velocity was available on the admitted connection. These are source trajectory errors. Cockpit readback, native velocity, projectile behaviour and perceived motion are separate measurements. [Silver's renderer and predictor](https://github.com/Unofficially-Online/X4-Online/blob/8412a230/src/native/engine/lockstep_render_display.h#L243-L273) · [Authority replay tool](https://github.com/Lith7ium/X4-Online-Aut-Server/blob/86e32912/tools/dev/authority_velocity_receiver_windows.py)

## Changes tested on the authority fork

- The isolated client now enters the trade screen through the active Trade
  button on X4's dock menu, using Silver's interaction sequence. In native
  Linux X4 the registered button opened the stock basket for WRN-302 at
  BIM-169. Selecting six water at 58.48 Cr showed 350 Cr in the basket;
  the registered Confirm callback produced that exact unit quote and quantity.
  Both callbacks ran programmatically. The pilot fixture left its physical
  hold empty and its balance at 10,000 Cr. Capture SHA-256
  `dc5a90531afae54a3efa4b5ca622ce1627e29bc3aedf2cf53eae3fc625c6d31c`.
- The authority Windows launcher can reuse Steam's X4 discovery when the
  player omits the game path. The explicit game directory still takes
  precedence. Package/CLI tests cover alternate libraries. The newly built package also found a second Steam library
  in the Linux test fixture. Native Windows execution is pending.
- The normal authority join path stages a verified temporary file beside
  the destination. The supported no-clobber publication uses a hard link on
  Unix and a rename on Windows. A Unix filesystem without hard-link support
  keeps the existing fenced exclusive-copy fallback. On Linux, staging the
  real 30,317,296-byte checkpoint yielded the original SHA-256, with no
  partly written slot at the I/O observation points and no temporary file
  left behind. Native Windows staging remains to be exercised.

The independent provider consumed the new dock-menu capture with a price of
58.48 Cr. Its own live offer was 58.77 Cr. It returned both prices in a
matched refusal, with the account still at 10,000 Cr and cargo at zero. This
exercises the opposite price direction from the earlier native 58.77-to-58.48
refusal. Both used recorded input. There was no live participant connection.
Provider result SHA-256:
`5f1bfd0c6e5af105d42630ea230b250b4f38145bd367a5037c1b9bef5567b3bb`.

Silver's tests also name a concrete next fleet experiment. Select a free
Company fighter, issue a stock move order and compare the requested destination
with its observed arrival. Follow with a stock Attack order against a named NPC
and measure its shields or hull. The acceptance evidence must come from the
authoritative game and both participants' observations.

## Internal packages

Both archives were built from `69268cc6ee41992a016fe5332cbd4e40af034351`.
The archived source bytes matched Git. The Windows ZIP includes the previously
verified project network DLL. Clients supply their own licensed X4 installation
and private connection settings. Cobalt's earlier Windows preflight applies
to the earlier package. This revision has no Windows Internet playtest yet.

| Package | Bytes | SHA-256 |
| --- | ---: | --- |
| X4-Windows-Player.zip | 2,595,632 | `2cf7d999f579300e1632b334208e5c5a32e82a9dd0dcbc7b4dff1ddc7bfca399` |
| X4-Linux-Provider-and-Player.tar.gz | 1,409,000 | `217a548b59aaa2363f5d33e896c767eb73c7379feb2d582787aa58ec5cb46ec0` |

## 29 November follow-up on rk20

The public upstream main branch reached `c39d1369` (rk20). The newer
menu supports host start selection, ready status and join progress. The
launcher can load a session of the same release into a running X4 Online
instance. Silver also fixed a second pilot walking onto a dock. The public
GitHub release list on 29 November still offered the Windows playtest
installer tagged 25 November at `61d7ed6b`. The upstream playtest log
records an earlier two-PC Windows internet run through 18,361 ticks and a
save at tick 18,000, with zero mismatches. Both pilots remained seated
through that run. [rk20](https://github.com/Unofficially-Online/X4-Online/commit/c39d13696bd52d73439266f6a92104c244ee5f4e)
· [Public installer](https://github.com/Unofficially-Online/X4-Online/releases/tag/playtest-2026-11-25)
· [Two-PC run](https://github.com/Unofficially-Online/X4-Online/blob/c39d13696bd52d73439266f6a92104c244ee5f4e/docs/PLAYTEST.md#L230-L239)

The rk20 public CI run passed the Windows gate build and all three Windows
launcher link checks. Its Linux Python/Lua suite failed. The cited test
results and build candidate are upstream evidence. We reviewed the
revision and did not playtest its installer. [rk20 CI](https://github.com/Unofficially-Online/X4-Online/actions/runs/45921449283)

**Shared world and attention.** With two players in separate sectors, the
symmetric control stayed in sync for 10,841 ticks. Switching one region
per client to low attention at tick 400 split runtime IDs on tick 401.
At the first subsequent census, 8,752 objects outside the two player
sectors differed across 138 sectors. The observed saving for one client
was approximately 1 ms per tick with multiple X4 instances sharing
the machine. The second client had no measurable saving. For this
fork, compare ships by server registry identity, generation and sector
before applying outcomes. A pilot's local object handle cannot identify
the same object on the server. A global script or spawn could mutate
the pilot's local copy during flight, even far outside the observed
sector. Shared persistence and authoritative writes need independent
verification. This experiment used two full simulation clients on one
machine. A rented GPU-free provider still needs its own load measurement.
[Attention study and controls](https://github.com/Unofficially-Online/X4-Online/blob/c39d13696bd52d73439266f6a92104c244ee5f4e/docs/ATTENTION-PER-PLAYER.md)

**Direct impact evidence.** Silver's hit-H2 pair applied 39 incoming and
two outgoing claims. An outgoing claim used an additional collision
query and a later application of the accepted hit. That path establishes
the identity and outcome of the claim it processes. We still need a
read-only observation of an ordinary X4 hit on the firing client, with
the projectile, shooter and actual target bound to the same collision.
The relevant hit-handling source is identical between rk18 and rk20.
Our recorded MFQ-419 case contains 36 projectile launches, one direct
shooter notification naming the weapon, and 17 shield debits. No row
joins the launched projectile to a processed impact. Two reciprocal
shooters recorded 30 launches each and nine and five shield debits. Their
direct contacts likewise identify the weapon. An occupied victim's
`player_ship_hit` is valuable independent evidence and identifies the
incoming projectile on that client. It cannot certify what the shooter
observed in a different simulation. [Upstream native runs](https://github.com/Unofficially-Online/X4-Online/blob/c39d13696bd52d73439266f6a92104c244ee5f4e/reports/LOCKSTEP-CENSUS-20261028.txt#L344-L360)
· [Local two-cockpit evidence](AUTHORITY-TWO-COCKPIT-COMBAT-20261126.md)

**A flight check adopted from Silver.** We applied his steady-speed
tolerance to the independent stock target-speed readings in the four
Linux travel runs. For an expected 650 m/s, deviations over 2% occurred
in two of 17 readings before Cobalt's correction and one of 17 with the
correction on the short-gap route. All 17 long-gap readings were 400 m/s
in both variants, the last transmitted speed before the missing
acceleration. This measures X4's target-speed getter. The pixel display
and the human internet session still need verification. [Upstream release check](https://github.com/Unofficially-Online/X4-Online/blob/c39d13696bd52d73439266f6a92104c244ee5f4e/tools/dev/release_check.py#L1316-L1356)
· [Four-arm native flight report](AUTHORITY-COBALT-TRAVEL-BRAKE-NATIVE-20261129.md)

## 2 December review of Silver's 0.23.0 release

Silver published a Windows Steam installer for X4 9.00 on 1 December at
`83177619`, seventeen commits after the rk20 review. Its release notes
describe improved player hits, turret timing, camera and map behaviour,
per-player mission progress and optional separate companies. The listed
two-player acceptance covers missions, colours, death messages and performance.
Three players and separate companies were outside that release run. The notes
also identify undocking desyncs and the inability of a disconnected pilot to
rejoin. [Release notes](https://github.com/Unofficially-Online/X4-Online/releases/tag/v0.23.0)

The combat change retains an early shooter claim until its matching victim
claim arrives. Silver reports 490 of 490 applied in one live PvP run. On the
authority fork, maintain separate counters for shooter observations, server
writes, receipts and the target's cockpit health. A receiver cannot recover a
contact that the shooter's mod never emitted. Our internal experiment uses a
direct Bolt hit followed by actual shield debits observed on the shooter.
The server checks the two current pilot admissions and processes each accepted
damage event once. A silent third-party hit can still be attributed to the
wrong pilot during this short window. [Silver's PvP change](https://github.com/Unofficially-Online/X4-Online/commit/796afed3)

The upstream development line at `6360466a` also describes separate flight
modes, smoothing near superhighways and keeping travel drive engaged while the
pilot opens the map. Include opening the map during travel and checking the
other pilot's speed and direction in our flight test. The same upstream line
disabled the host's drop-in option after a first-step divergence in a manual
test. These later changes were outside the published 0.23.0 installer.
[Development commit](https://github.com/Unofficially-Online/X4-Online/commit/57af792e)

## 4 December 2026 comparison with other multiplayer engines

### Silver's 0.25.2 and radar timing

Silver released 0.25.2 for Windows on 4 December. His team measured an
X4 radar camera that sometimes used a different heading from the drawn
ship. In their two-client yaw test the share of frames using the older
heading fell from 74% to zero after they accounted for the camera's
actual heading. Vertical pitch still had exceptions. They also found
that hitting a pilot could cancel another pilot's travel drive in a
different sector. Their regression checks which pilot's travel ends.
That is a directly reusable gameplay check for our independent-sector
sessions. Their Windows renderer runs between shared lockstep simulation
steps. Applying it to independently timed Linux and Windows clients would
require separate X4 integration. [Release](https://github.com/Unofficially-Online/X4-Online/releases/tag/v0.25.2) · [Radar comparison](https://github.com/Unofficially-Online/X4-Online/blob/4836ed3c5a10315d5c57c120846d4b25bdfb67fc/docs/PLAYTEST.md#L113-L132) · [Combat and travel regression](https://github.com/Unofficially-Online/X4-Online/blob/4836ed3c5a10315d5c57c120846d4b25bdfb67fc/docs/PLAYTEST.md#L150-L163)

### Neresco X4MP and X4 Shard

Neresco X4MP can suspend local activity on a host-driven ship and pin
the bound X4 object to a smoothed position. Its ordinary position rule
moves from the preceding received target towards the latest one. It
shortens the smoothing time as the estimated speed rises. Its published
kill path identifies a victim for the host. It does not supply the
per-projectile evidence needed by our shared shield calculation.
[Replica movement](https://github.com/Neresco/X4Native_Linux/blob/0acec0f8bb50dee5814bbd6a1728cb90254f4b53/examples/x4mp_stream/x4mp_stream.cpp#L1465-L1506) · [Object placement](https://github.com/Neresco/X4Native_Linux/blob/0acec0f8bb50dee5814bbd6a1728cb90254f4b53/examples/x4mp_stream/x4mp_stream.cpp#L1565-L1616) · [Kill handling](https://github.com/Neresco/X4Native_Linux/blob/0acec0f8bb50dee5814bbd6a1728cb90254f4b53/examples/x4mp_stream/x4mp_stream.cpp#L1881-L1905)

We evaluated that XYZ rule offline at each recorded render time using
only the accepted positions already available to our observer. Each
new message advances the previous target. The estimate uses its age
since arrival, a 120 ms time constant, and the published 300 m parameter.
Both methods were scored against the same sender positions interpolated
between captures at most 250 ms apart. The runs used different inputs,
so compare the two columns within each row.

| Fast travel, above 1,000 m/s | Recorded renderer median position error | Neresco rule on our inputs |
| --- | ---: | ---: |
| 150 ms flight, 201 renders | 226.5 m | 316.6 m |
| 125 ms flight, 223 renders | 186.9 m | 292.4 m |

Using the slightly later local acceptance time gives 325.2 m and
303.1 m respectively. The experiment covers unbroken contact. It measures
numerical position targets and excludes AI suspension, sector entry,
rendering and native physics in Neresco's own game. Our velocity-assisted
path remains the better fit on these two inputs. [Native flight and trace provenance](AUTHORITY-TRAVEL-TURN-20261204.md)

X4 Shard reads the actual ship position one frame after writing it and
counts consecutive placement failures. It buffers snapshots, looks ahead
for a bounded time and then holds. It uses a custom one-sector scenario.
Its readback is a useful diagnostic precedent. For our moving ships the
comparison must account for distance flown since the write. [Shard scenario](https://github.com/VolkMicro/x4-shard/tree/ed5fa192014929ffddffe1861fa6b10c7a1accd2) · [Position and readback](https://github.com/VolkMicro/x4-shard/blob/ed5fa192014929ffddffe1861fa6b10c7a1accd2/extension/x4shard/ui/x4shard_net.lua#L648-L707)

### Flight and hit handling in other games

FreeSpace 2 Open interpolates between timed poses and uses native physics
after it exhausts the available samples. We checked the transition back to
interpolation in our two fast flights. The largest native movement
discrepancy on the 125 ms run occurred during continuous extrapolation.
The next return to interpolation was 106 ms later. The 150 ms run's peak
occurred during continuous interpolation. A change limited to the first
frame after a gap would miss both peaks. [FreeSpace implementation](https://github.com/scp-fs2open/fs2open.github.com/blob/6f38ce6869cfdcec85e4e011a775688125d974c9/code/network/multi_interpolate.cpp#L16-L135)

We also estimated one step of free flight on pairs where the underlying
render stayed in extrapolation, the source sequence was unchanged, and
the game clock advanced. The estimate starts from the measured native
position on every pair and applies the previously credited velocity for
the recorded X4 game-time interval. On the 150 ms recording the 95th
percentile displacement error fell from 3.60 to 3.08 m over 101 pairs.
On the 125 ms recording it fell from 5.63 to 3.21 m over 137 pairs.
The maximum on the latter fell from 24.80 to 10.64 m. One separate pair
with zero game-time advance became slightly worse, from 13.59 to 14.16 m.
These are independent one-step estimates. Real physics and subsequent
writes could change the result. A subsequent native flight retained all 55
position writes during the braking interval. The estimate still needs a
native measurement in which the observer actually skips a write.
[One-step experiment](AUTHORITY-TRAVEL-TURN-20261204.md#one-step-native-coasting-experiment)

LibreLancer, an open reimplementation of Freelancer, passes the struck
object, projectile owner and munition to the server's damage handling at
the point of collision. Its renderer can show the impact independently.
That separation fits our shooter-confirmed hit rule. The missing input
for contested X4 fights is the identity of the shooter for each charge
to the target's shield. Sending a larger packet solves transport
overhead once those hits have been attributed. [Projectile contacts](https://github.com/Librelancer/Librelancer/blob/68cc540ee41ed296a6bb6f99e1cfb0b055b21c10/src/LibreLancer/World/ProjectileManager.cs#L26-L49) · [Our native NPC test](AUTHORITY-NPC-SHIELD-SALVO-20261204.md)

LibreLancer also groups the guns that fired into a visual launch message.
We checked whether our X4 trace contains a comparable input. It contains
36 distinct projectile handles from six gun components, six shots each
over 0.367 game seconds, with 15 distinct logged firing times. The
freighter took 18 shield hits. These data could drive an experiment
showing the salvo to an observer while keeping the agreed damage rule.
Cross-machine muzzle identity and flight direction still need proving.
[LibreLancer's fire queue](https://github.com/Librelancer/Librelancer/blob/68cc540ee41ed296a6bb6f99e1cfb0b055b21c10/src/LibreLancer/World/ProjectileManager.cs#L119-L169)

Frontier documents both direct player connections and server connections
for Elite Dangerous. Its public networking guide provides diagnostics.
It leaves projectile authority unspecified. For a concrete way to
separate visible corrections from physics, Glenn Fiedler's published
example applies a decaying offset only when drawing the object. Our
current writer sets the position of the X4 ship used by radar and
collisions. A separately drawable ship pose has yet to be verified on
our fork. [Frontier's network guide](https://customersupport.frontier.co.uk/hc/en-us/articles/4405945325970-Network-Options-Configuration) · [Rendering an independent offset](https://gafferongames.com/post/state_synchronization/#visual-smoothing) · [Our ship writer](../src/authority/lua/company_hull_playback_x4.lua)

TES3MP supplies a precedent for one client simulating NPCs in a loaded
area. Its server checks which client owns the cell before relaying actor
positions to observers. That ownership check fits our agreed area handover.
In X4 the central server must also keep the universe and its save current
when nobody is in that area. [TES3MP authority check](https://github.com/TES3MP/TES3MP/blob/49be5b6405d6ab427e06ed350cf76c715a1f3bdd/apps/openmw-mp/processors/actor/ProcessorActorPosition.hpp#L16-L25)
