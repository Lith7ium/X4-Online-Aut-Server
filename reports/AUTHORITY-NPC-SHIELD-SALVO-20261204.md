# A pilot fires at a registered NPC freighter

On 4 December 2026 a Steam X4 pilot on Bazzite selected MFQ-419 and
fired one stock Bolt Repeater salvo. The GOG X4 server on Fedora confirmed
all **36 shield hits**. The shooter measured 4,814 remaining shield and
6,400 hull. The server independently returned the same values to within
0.000002 shield points. The last receipt arrived 4.065 s after the local
trigger command.

## Comparison flight

In the November 27 test, HVC-420 fired the stock Bolt Repeater Mk2 at the
Antigone freighter MFQ-419. X4 on the shooter recorded 36 projectiles and
17 shield debits of 26. The server received the direct hit and read back
5,724 shield out of 5,750. Replaying the same shooter evidence through
the December 4 observer yields one direct hit and 16 inferred shield hits.
The reconstruction uses the observed debits. A fired round that missed
contributes no damage. [Earlier native flight](AUTHORITY-HUMAN-PLAYTEST-20261126.md)

## Conditions for this internal trial

The operator selects one NPC by its registry index and X4 ship code on
a copy of a base-game world. The server verifies that the joining pilot
loaded a checkpoint containing that operational, unreserved ship. The
Linux shooter selects the matching NPC in the cockpit. X4 must recognize
the pilot's ship, the target, its radar visibility and the stock weapon.
A direct contact opens a short observation window. Matching shield debits
within that window may count if the target stays visible. A recognized
foreign attacker, collision, hull damage or change in target ends the
attribution. A foreign hit that X4 fails to distinguish can be misattributed.

The server requires exactly one ready pilot for inferred hits. Each hit
gets a distinct order and receipt. The native shield operation resolves
both actors in the registry and checks the target's code, owner and sector.
After the direct hit it also checks the last attacker and the hull value
against its own earlier read. X4 must debit 26 shield per accepted hit and
leave the hull intact. The server rejects inferred hits if these checks
fail. If a direct hit reaches the hull, only that directly observed hit can
use ordinary damage. Retrying a received batch returns the existing receipts.

The donor is checkpoint `78555635c9134a019dbe794352b6dacb`. HVC-420
(#1073) and MFQ-419 (#943) were saved 850 m apart in the same zone.
The temporary Wait used for aim is test staging. No shot, shield value
or server receipt can be supplied by that order.

## First menu admission

The GOG server and the Bazzite client loaded HVC-420 and MFQ-419 in
Black Hole Sun IV. By the time the server saved the join offer, separation
had grown from 850 m to 1,894 m. At the client's first temporary Wait it
was 5,425 m, and the freighter was about 43 degrees off the firing axis.
After the Wait ended it accelerated to 1,002 m/s on its existing DockAt
order for the Argon station ALD-926 in Black Hole Sun V. The cockpit
selected a different ship while searching for the target. No shot was
fired in this attempt. Fedora recorded zero damage operations and published
the marked departure checkpoint `94e9494d21a34eac919b78c1bd2a46d4` with no new attacker on
MFQ-419. Its independent motion stream published 31 NPC positions before
its two-second freshness cutoff. The subsequent damage trial checks the
actual NPC at each native write.

On a second copy, a temporary Wait held the server's freighter in Black
Hole Sun IV. The client also held and aligned its local copy. Its read
showed 850 m range, both ships stopped and both hulls intact. The pilot
selected MFQ-419, but the temporary orders expired during the handoff
before any shot. The server observed the original captain resume DockAt
and saved checkpoint `e1913a6274ca41acb061bf4b9dbaa3e4`.

## A complete native salvo

Both X4 processes ran the code from `3586414f`. The client used the
multiplayer menu and selected HVC-420. Temporary Wait orders on the two
copies kept MFQ-419 in Black Hole Sun IV. On the client, the fixture
placed the already registered freighter on the firing line and verified
its captain. The native range read 849.875 m. The server independently
held its freighter 1,894 m from its copy of HVC-420. The pilot selected
the actual ship on radar. A stock primary-fire keypress operated six
Bolt Repeaters Mk2 in group 1.

The separate shooter witness recorded 36 projectiles, one direct combat
event and 36 shield debits. All 36 debits named HVC-420 as last attacker.
There were no hull events. Only the first hit had a direct combat event.
The remaining 35 satisfied the trial's attribution rule. The server
returned distinct, consecutive receipts in three exchanges.

| Server orders | Confirmed hits | Shield after the exchange | Hull |
| --- | ---: | ---: | ---: |
| 1 | 1 | 5,724 | 6,400 |
| 2–33 | 32 | 4,892 | 6,400 |
| 34–36 | 3 | 4,814 | 6,400 |

Every intermediate shield value matched 5,750 minus 26 per confirmed
hit within 0.000002 points. This test covers a stationary target held
for aim on an internal Linux LAN. Moving NPC targets, return fire, shield
breakthrough and simultaneous attackers need their own gameplay evidence.

Both copies released the temporary order and observed the original
captain resume DockAt. A later independent read on Fedora showed that
the freighter had already recharged to 5,750 shield with its hull still
at 6,400. The combat readback above is the record of the immediate loss.

During the exit attempt Bazzite's kernel reported a segmentation fault
in X4's Movement worker at 07:57:06 CET, about 69 s after the trigger.
The kernel recorded a read at address 4. The retained system crash record
identifies the faulting frame as `X4+0x12bb027` and gives no function name.
The private client launcher recorded a failed native session and verified
that all owned processes had closed. The cause of the crash is open. The
36 server receipts and independent native readbacks precede it.

Fedora detected the loss of the last pilot, paused the world and published
checkpoint `daa9ad9b3ce04e769b753b15ea35e4a0`, SHA-256
`046f457981a52acd56314278a30cb666988a7af4d151b24ad2a17995512dbc66`.
The confirmed and current checkpoints agreed and the embedded marker
matched. MFQ-419 had a new attack record naming HVC-420 at game time
682.708. Its original captain MEU-701 was aboard with DockAt started and
no test Wait saved. The original donor remained byte-identical.
The server and its private display shut down. The optional pilot position
comparison lacked an unambiguous end-of-flight sample in this run.

## Longer tails and the Linux menu disconnect

The original shooter's trace shows the 35 follow-up hits were already
available when the direct receipt arrived. The 32-hit exchange took
1.205 s and the remaining three took 1.140 s. Candidate `50d5ea3b`
allows one ready pilot and the configured NPC to negotiate up to 63
follow-up hits in one X4 command. Each hit retains its ID, server order
and health receipt. A 63-hit reply travels in two frames. An offline
disconnect test lost the second frame, reconnected and recovered all
63 receipts. The adapter executed the direct hit and the tail once each.

On the first new game admission the client waited 750 ms for the
capability and fell back to 32. The operator withheld fire. On a
fresh `e090262a` admission the actual Bazzite client received the
authenticated 63-hit capability in 1.074 s. Its local relay consumed
the request 53 ms after the socket write. Fedora recorded 0.092 ms from
handling the request to queuing the reply and a further 0.159 ms to
completing its loopback write. Those observations use each machine's own
clock. They cannot divide the remaining time between the network and
waiting for the provider's game loop.

The second client lost its seat before firing when its Linux log reader
reported `timestamp_retry_metadata_changed`. X4 still ran and restored
the freighter's original captain order locally. On both no-shot runs
Fedora confirmed zero damage operations and paused after the connection
closed. The provider-side Wait remained in those disposable saves.

An append between two checked reads reproduces the second refusal offline.
The exact native metadata change was not captured. At `1f4e7b22` the Linux
menu reads a fixed-length prefix twice and checks the inode and previously
accepted bytes. Newly appended bytes are picked up on its next poll.
Replaying the retained 6.11 MB flight log as concurrent 8 KiB appends
delivered all bytes and the original SHA-256. The fresh native shooter
below also remained connected through firing and receipt delivery.

## The same 35 follow-up hits in one server update

A protocol test pilot submitted the original shooter's 36 recorded contacts
to a fresh copy of the Fedora GOG world at `e090262a`. The contact file's
SHA-256 was `2c72a7abe725da1806088102ba3f1821e3777c2ec560fce39fa42395f9bcb430`.
The pilot negotiated capacity for 63 follow-ups and sent the direct hit
immediately. It then sent all 35 follow-ups together. The server executed
two native damage operations. All 36 receipts matched the original IDs,
orders, target, amounts and intermediate health values. The native adapter
also read the target's shield and hull directly before releasing receipts.
It found 4,813.999998 shield and 6,400 hull.

| Follow-up timing, 35 hits | Elapsed |
| --- | ---: |
| Adapter dispatch to first X4 damage callback | 620.320 ms |
| First callback to final callback | 0.649 ms |
| Final callback to queued receipts | 0.267 ms |
| Client request to last receipt | 1,052.727 ms |

All 35 X4 damage rows carried the same game time. The old shooter's two
follow-up exchanges took 1,205 and 1,140 ms. The replay used a protocol
client, so its round trip measures a different path from trigger to cockpit.
A separate test overlay skipped its extra health read when its timing
parser mistook elapsed values for timestamps. The final adapter readback
and all per-hit receipts preceded that error.

After the final disconnect the server paused and saved checkpoint
`0768125099a849d5a26edfb31160c121`, SHA-256
`30b8d1761ce1a428938f43881a82ed066e28288552409758a0251d351324dbde`.
The embedded marker matched the confirmed checkpoint. The save records
4,814 shield in the damaged shield group, HVC-420 as the attacker, and
the original captain MEU-701 continuing DockAt. The donor remained
byte-identical. The largest follow-up group processed by a real X4 server
in this comparison contained 35 hits. The 63-hit boundary was exercised
offline.

## A fresh shooter using the corrected Linux reader

The Fedora GOG server and Bazzite Steam client both ran `1f4e7b22`.
The pilot joined through the multiplayer menu and negotiated the 63-hit
limit in 1.188 s. Its cockpit measured 849.875 m to MFQ-419, while the
provider measured 1,894 m to the same registered NPC on its own copy.
Both ships were stationary on the shooter. The shooter operated the stock
primary trigger once. Its witness counted 36 projectiles and 18 shield
debits, one directly attributed and 17 accepted by the isolated duel
rule. It observed no hull debits and no competing attacker.

| From trigger command on Bazzite | Start of client request | Last confirmed receipt |
| --- | ---: | ---: |
| Direct hit, order 1 | 0.919 s | 2.116 s |
| One group of 17 follow-ups, orders 2–18 | 2.116 s | 3.276 s |

The shooter read 5,282 shield and 6,400 hull. The server independently
measured the same values. It took 592.302 ms from dispatching the
17-hit group to the first X4 callback and 0.309 ms from the first
callback to the terminal callback. Another 0.092 ms elapsed before the
receipts were queued. No second trigger was used. This native session
exercised the full menu-to-gun path with fewer than 32 follow-ups.

Both instances restored the freighter's original captain and DockAt
order. Bazzite then lost its X4 process as the pilot was opening the
exit menu, about 42 s after the trigger. The launcher recorded exit
code 139. Linux recorded a read at address 0xb in the Movement worker
at `X4+0x12bb027`, the same instruction as the earlier 36-hit run.
The operator had pressed Escape but had not selected Exit to Desktop.
Neither fired client received any remote movement snapshots. The last
motion records on each sampled its own HVC-420 at zero velocity. The
private fixture had released MFQ-419, and X4 had resumed its local DockAt.
The cause of the crash remains open.

Fedora detected the loss of the last pilot, paused and published checkpoint
`e169ffad43a54b5eb0031bde0e9ffa37`, SHA-256
`9ff8a0a4a2eba73b14f9cbe25e583f9b5ca05f00703230328f4e670b92bcb413`.
The confirmed and current pointers matched its embedded marker. An
independent read of the compressed save located 5,282 shield in the
damaged shield group, HVC as the last attacker, and MEU-701 continuing
DockAt. The temporary Wait was absent. The donor remained byte-identical.

## Active pilot control without firing

The same builds and donor hosted one more pilot. Both instances staged
the same freighter, selected the same target and resumed its original
DockAt. The pilot left the primary trigger untouched. The initial local
range was 849.875 m. Both server health checks found 5,750 shield and
6,400 hull. The server processed zero damage operations.

The seat stayed connected through all three Escape inputs and beyond
the earlier crash interval. The stock Exit to Desktop dialog then closed
the Bazzite game normally. The launcher reported return code 0 and
confirmed that its processes had closed. The schedule was approximate.
The server confirmed the restored order 0.71 s later than in the fired
comparison. This control distinguishes the outcomes of the three runs.
Across the two fired sessions and this control, all three launch results
show zero received remote movement snapshots. The ordinary cockpit pose
adapter was installed, and the optional cockpit velocity writer was absent.
The recorded placement of MFQ-419 came from the private staging script.
It ordered Wait, placed the freighter, then cancelled Wait. X4 subsequently
reported the original DockAt on the same ship in all three sessions. These
records narrow which code actually acted on MFQ-419. The cause of the two
Movement worker crashes remains open.

The paused Fedora checkpoint was `31ee71b4bb55493e98ef64e0e0e7a25e`,
SHA-256 `7e41f151f6d31a86153c4d617f3ca8654d08e2c60e1d9b45ffcafe222681f381`.
The embedded marker matched the confirmed checkpoint. MFQ retained its
original captain and DockAt with no new attack record and no saved Wait.

## Local control with the same Wait order, 14 December 2026

One isolated Bazzite observer at `5567c2df` loaded a private copy
of the earlier fired pilot's offer. This run omitted the Fedora
provider, remote motion and health replication. The same HVC-420
pilot fired at MFQ-419 while the freighter retained the temporary
Wait throughout observation. The donor's pilot post pointed to
MEU-701. The live checks compared the same captain object before
and after placement. X4 did not expose a live pilot code to the cue.

Three preliminary attempts ended before firing. X4 rejected the
pilot code lookup. A subsequent check treated a starting Wait as a lost
order. In the next attempt TCP-001 came within 2 km while the test
was waiting. The completed control monitored traffic during that
interval and required clearance at placement, selection, the last
four pre-fire observations and throughout the pulse. TCP-001 passed
at 807 m while waiting. The closest other ship at the final check
was 4,375 m away. The engine reported MFQ selected at 849.875 m.
The cropped screenshot does not independently establish selection.

The pulse reproduced 36 projectiles and 18 shield hits. The shield
fell from 5,750 to 5,282, then regenerated. Hull remained at 6,400.
All 753 observations after placement confirmed the same captain and
active Wait. No collision or crash was observed during 90.073 game
seconds following the last hit. The test included the Escape sequence.
The recovery owner then closed its isolated process without saving.

This shows a local fired session can survive the earlier crash window.
It does not isolate the effect of resuming DockAt from differences in
the provider connection, client version, traffic or shutdown sequence.
The next comparison should vary only release of the Wait order.
Evidence is in `.local/mfq-offline-held-transit-5567c2df.RPUpTZLD/`.

### Interrupted comparison with the freighter's original order

The matching release control at `5567c2df` stopped before firing.
At game time 621.549 to 622.019 s the closest ship, FLK-180,
closed from 2,245 to 1,607 m. Three of the four final traffic samples
were inside the 2 km exclusion distance. MFQ-419 was stationary
849.875 m away with the same captain, Wait order and undamaged
shield and hull. The runner shut down without a shot, cancellation
or Escape input. This run gives no evidence about resuming DockAt.
The partial trace and 16 checked evidence digests are in
`.local/mfq-offline-resume-5567c2df.nlXJwrmd/`.

### Returning the freighter to its original captain after firing

The next local control allowed up to 35 seconds after placement for
four consecutive clear traffic samples if traffic alone prevented
the scheduled pulse. It kept the 2 km exclusion distance and the
original release and Escape intervals relative to the actual input.
At +27.901 s a ship was only 890.5 m away. The next clear sequence
measured 2,102, 2,523.5, 2,926 and 3,368.5 m. The input became eligible
at +29.010 s, **0.410 s after the original window**. This was a delayed
comparison on a copy of the same checkpoint at `5567c2df`.

The 36 rounds produced 18 shield hits. The shield went from 5,750 to
5,282 and hull remained at 6,400. X4 cancelled the temporary Wait
29.264 game seconds after the first projectile, compared with about
29.266 s in the earlier fired session. The original DockAt started
within 53 ms of cancellation. X4 confirmed the same captain and
order. The probe recorded 379 samples of that order after restoration,
with a maximum displacement of 32.149 km. All three Escape commands
ran and the game paused and resumed.

**Partial result.** The last valid motion observation was 88.894 game
seconds after the last hit. At game time 712.895 s X4 reported no sector
for the target. The test cue tried to compute a sector-relative position.
The reader then parsed a diagnostic echo of the format string as a
sample and failed on the literal `%s`. The owner stopped X4 and verified
cleanup. The 90 s observation was incomplete. No crash was observed
during that interval. A missing sector by itself establishes neither a
gate crossing nor destruction.

Both offline controls reached beyond the earlier networked crash
interval. They did not exercise the connected client's health and
motion adapters and do not resolve the two Movement worker crashes.
The 22 evidence files and their digests are in
`.local/mfq-offline-resume-window-5567c2df.ih0jkuAr/`.

An independent offline reader separated four expression echoes from
381 position observations and classified the recording as incomplete.
The older control with no continuous position trace also remains
incomplete. Only a synthetic uninterrupted continuation met the
90-second requirement. A gap still fails after the actor reappears.
See `.local/mfq-track-review-5567c2df.Xmr6mkrF/comparison.json`.
