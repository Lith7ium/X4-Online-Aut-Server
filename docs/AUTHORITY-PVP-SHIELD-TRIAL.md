# Internal PvP shield trial diagnostics

In the shooter's disposable X4 profile, open `engine-output.log` on
Linux or `x4authority.log` on Windows. Search for
`[X4LAN] AUTH_PVP_SHIELD_WINDOW `. The line appears only with the shield trial enabled and
only after X4 opens a window for a stock Bolt contact.

Each line gives the outcome, reason, number of observed native shield
debits and number of additional hits submitted by the observer.
`closed|validated|9|8` means the shooter observed nine shield debits
including the direct hit and submitted eight additional hits.
`declined|health_mismatch|9|0` means local validation failed before any
additional record was emitted. `end_missing` means the live shooter
received no native end callback before its watchdog expired. An exit or
crash before the watchdog runs can leave a window without a status line.

A `competing_attack` decline also leaves an `AUTH_PVP_SHIELD_COMPETING_ATTACK`
row from the rejecting MD cue. Match its local window number, elapsed game
milliseconds and observed debit count. `BurstAttacked` reports the three
predicate results for the victim-side notification. `BurstOtherWeapon`
reports the non-bullet attacker-side notification. The first-element comparison
is a separate payload observation. These notifications do not attribute individual
shield debits.

On a private copy, `stage_session(..., trial_pvp_target_component=True)`
allows a local bullet notification for an attached component to leave the
window open when X4 resolves both its parent and its owning object to the
registered victim. `AUTH_PVP_SHIELD_TARGET_COMPONENT` marks this event.
The event emits no hit. Only the ship's checked shield debits can fund the
burst. Ordinary admissions keep the root-only rule. A second attacker-side
bullet notification can still close the window as `direct_overlap`. In the
component trial, `AUTH_PVP_SHIELD_DIRECT_OVERLAP` records the shooter's
identity match, the reported target, component relationships and weapon
checks as booleans. `same_observed_component_and_tick` requires both
callbacks to name the same native component in the same window and game
tick. On an exact match the trial consumes that witness once. The shooter
UI checks the local stock Bolt mount and the terminal count of all paired
notifications before it can confirm the ship shield debits. Missing or
inconsistent pairs decline the window. A pair alone books zero damage.

With the same opt-in, `[X4LAN] AUTH_PVP_BOLT_FIRED <count>` reports
accepted stock Bolt Repeater Mk2 firing notifications, including when
no target window opens. Each line counts new notifications since the
previous line, capped at 65,535. The regular tick reports at most once
per two real seconds and normal stop flushes any remainder. The counts
describe observed firing notifications. They cannot establish a miss
count or substitute for shield-debit evidence.

Compare the shooter's counts with `company_combat.inferred_observed`
and `company_combat.inferred_confirmed` in the launcher result.
The diagnostic records local observation and emission. The launcher
result records the provider's receipts.

After candidate `dc81f963`, the development launcher also retains the latest
32 parsed shield bursts in `company_combat.shield_bursts.recent`. Match
`anchor_id` and `target_index` to the shooter's compact log row within
that admission. Each entry counts the direct contact and the extra hits
by receipt status. `last_observed_id` can extend past the last receipt
if the pilot left mid-burst. `first_server_order` and `last_receipt.order`
locate the burst in the provider's history. Other pilots can have orders
between them. An empty receipt means no reply was validated for that
burst. Compare the last confirmed damage with the victim's independently
sampled shield and hull in the same provider run, allowing for intervening
hits and shield regeneration. The `omitted` count gives the number of
older burst entries discarded from the report.

For a fully confirmed compact burst, `direct_to_extras_seconds`
measures the time between the sender reading the direct contact and
reading the completed burst from its local X4 log. It can be zero when
both records arrive in one log read. `direct_to_last_receipt_seconds`
uses the same start and ends when the sender validates the last reply,
including any retries. Both use the shooter's monotonic clock. Measuring
the delay before the victim sees damage requires a separate cockpit
observation.

If a pilot exits or the connection fails mid-salvo, the development launcher
reports two counts for the contacts it parsed. `observed_not_written` counts
hits whose complete request never reached the local TLS bridge socket.
`written_without_receipt` counts hits written to that socket for which
the pilot received no validated receipt. The server may already have applied
those hits. Their sum is `observed_without_receipt`. A partial or unread
native log record is outside all three counts.

After a validated window, the development client logs one
`AUTH_COMPANY_GUN_PVP_BURST` row with the registry epoch, shooter,
target, direct contact ID and extra hit count. For nine shield debits
with direct contact ID 1, the bridge assigns IDs 2 through 9 to the
eight extra hits. It sends at most 32 individual impacts per frame.
The server can apply them in order and recognize retries. The count
comes from the validated shield debits. Weapon fire alone supplies
no damage. The frozen `1f376d25` client used one log row per extra hit.
The experimental observation window accepts up to 64 debits including
the direct hit. A 65th callback before closure makes the shooter discard
the inferred portion of that window. The separate direct hit still counts.

## Sending the rest of a salvo

The pilot sends the directly observed hit as soon as the combat worker
reads it. When its receipt comes back, the worker checks whether X4 has
already logged the matching completed shield burst. That burst gets the
next turn on the combat connection, ahead of the pilot's routine shield
query. Each hit retains its original ID, including bursts that span two
network frames. The check stops at the current end of the log. Another
target, a partial line or a burst that is still in progress leaves the
shield query its turn. A query already in progress finishes normally.

## Recorded burst replay on a native provider

On 2 December 2026, the provider at `1f376d25` ran native X4 with
software Vulkan. Two synthetic pilots used ordinary pinned loopback TLS
admissions and reported stationary helm positions from the sealed source.
The archived shooter trace supplies one direct Bolt contact and nine
shield debits. Lua used a modeled close. The shooter archive came from an earlier
observer and contains no completed native window. Neither synthetic pilot ran X4 or fired again.

The independent provider health read started at 2,366 shield and 3,600
hull. The provider confirmed order 1 at 2,340 shield. The runner then
submitted all eight distinct inferred hits without a separate health
request between the two frames. Orders 2–9 all settled, with no rejects
or retries. A separate native health read after settlement returned
2,132 shield and 3,600 hull at revision 9.

After both pilots disconnected, X4 paused and saved
`checkpoint-c4e2135379044450a5ab1068e3feb64c`. Both checkpoint pointers
agreed. A separate read of the compressed save verified its marker and
found 2,132 root shield on KHI-630. The sealed input was unchanged and
the provider exited cleanly.

This checks the provider's live application, health readback, and
persistence for the recorded input. The modeled close leaves native
shooter capture and cross-platform gameplay unverified.

| Private evidence | SHA-256 |
| --- | --- |
| Replay result | `198764f13237d9e83ba3e6fdad982606c9deeab3e7d02b57c61731c02be4e5df` |
| Provider result | `fcfe727d6d7b92284942026dbc7cdaa7c9f1da5c9fb99ea2f0a6c94b4afe9be0` |
| Confirmed save | `17c41301f65a7b05f213deb59872a3df45a9954ee86673ca913f386e11dd2337` |

## What the two shooter recordings establish

In the nine-debit recording the original MD witness read the target at 2,366
shield and 3,600 hull in the direct-hit callback. The next nine root shield
callbacks each supplied the same target, the same last attacker, an amount of
26 and a new shield value that matched the ship's shield at the callback.
Three arrived at the same game time as the direct hit. The final shield was
2,132. A later trace watermark still reported the same event count. These
rows supply a measured opening state for a replay of this particular burst.

The earlier reciprocal cockpit test has different coverage. KHI-630 fired 30
distinct stock Bolt projectiles from six mounts. Two observers logged the
same direct hit on HVC-420 at game time 92.0952 s. Five root shield callbacks
through 92.1125 s recorded KHI-630 as the last attacker and reduced HVC-420's
local shield from 2,366 to 2,236, with 3,600 hull throughout. The later target
display still showed 2,236 shield. The server acknowledged only the direct
hit. The victim's own X4 reported 2,340 shield after that receipt.

That second recording predates the current burst observer. It does not record
the shield at the instant the modern window would open, the verified pilot
pair at close, or a terminal shield-and-hull read from that observer.
It cannot serve as native confirmation of the four additional server hits.
[Reciprocal cockpit test](../reports/AUTHORITY-TWO-COCKPIT-COMBAT-20261126.md)

## Recorded burst received by a native Linux pilot

On 2 December 2026, two fresh extractions of the frozen `1f376d25`
Linux archive ran a native provider and one passive native Linux cockpit
on the same Bazzite host over pinned loopback TLS. The provider used
Mesa llvmpipe. The receiving cockpit used a private Cage/Xwayland display.
Both seats joined a disposable copy of the regular base-game four-Pulsar
world. The native cockpit controlled BBS-493 (1077). A synthetic reporter
reserved XNA-002 (1080) through the ordinary participant protocol. It
verified the downloaded save and supplied simulated load and helm
observations. Its same-sector subscription received a fresh native
BBS-493 movement sample during running window 3 before replay.

The reporter remapped the already normalized archived hit rows to this
admitted pair and registry epoch. Those rows retained the earlier modeled
close. The replay generated no new close callback and used no physical
fire, input, game-world repositioning or added X4 overlay. The provider
confirmed the direct order 1, then all eight inferred hits through order 9.
There were zero rejected, unknown or retried impacts.

| Native BBS-493 readback | Window | Sequence | Authority revision | Shield | Hull |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline | 3 | 1 | 0 | 2,366 | 3,600 |
| After order 9 | 3 | 3 | 9 | 2,132.0000872802734 | 3,600 |

The server returned 2,132 shield and 3,600 hull at order 9. The passive
pilot's unmodified health bridge retained both rows as
`last_confirmed_decrease`. This trial verifies the archived salvo's full
provider-to-native-cockpit application. Live shooter capture and human
Linux/Windows flight over the internet remain open.

The provider recorded two accepted and two admitted connections.
After both departures it saved and paused cleanly. The confirmed
checkpoint `checkpoint-51ef1a49d1014124880bb0a30a2404b9` matched both
checkpoint pointers. An independent XML read verified the save marker
and 2,132 root shield for BBS-493. The source seal still matched all
input files. The provider, pilot and reporter exited with status zero
and no owned X4 processes remained.

| Private evidence | SHA-256 |
| --- | --- |
| Frozen Linux archive | `b71b2215f388d9f48887b9781dc8425854e7b8df0d44cdf343e01c2f38e8cb05` |
| Previously normalized shooter rows | `9d6081e52a2f3e367117797da88bdc2084154f7cae607f7577fee5e4f6e1cf39` |
| Replay result | `db2922e9fc9790579364c708e9e0553aa7e29d3d927c445eb9812a8f6b11efb9` |
| Receiving pilot result | `9e90001fda3e874b81b72cfae93eac9ff97c7612a7e50d54727969c88c681cce` |
| Receiving pilot engine log | `71385bded022b3daf6b63c64f34f30483fccde759f0cc7ef3a374926f56ee8f4` |
| Provider result | `9ca7732505ed4f9b7e16021790e0025dc27e0f9f713e1b2bb721611556daf8a2` |
| Confirmed save | `864f2c646bb40ae9cdd7199cb527989076c61eb62206bab4cea23be4cf449076` |

## Forty-nine witnessed shield debits through two native batches

The earlier native shooter recording contains 49 individual 26-point
shield debits on KHI-630 over 0.64561 s of game-age time. Its first
debit shares a timestamp with one direct Bolt contact from HVC-420.
KHI-630 was unoccupied in that recording. The archive has no authenticated
burst close or per-projectile attribution for the remaining debits.
The firing notifications are separate evidence and give no verified
miss count.

The replay used the sealed `checkpoint-6e5948ba473f4b399c01fcac9ba2f7bc`
from the earlier native provider trial. The historical shooter had
downloaded a different checkpoint of the same HVC-420 and KHI-630
fixture. The two replay pilots used ordinary pinned loopback TLS
admissions and reported synthetic stationary helm observations.
They supplied 49 modeled direct input records, one per witnessed
debit. There were no records based on firing notifications and no
PvP inference records. No client ran X4 or fired again.

The ordinary sender on `1ae42646` submitted batches of 32 and 17.
A completion counter around the provider's stock damage adapter
confirmed two native groups of those sizes, with zero single-impact
fallbacks. The groups settled in 0.982 s and 0.947 s respectively.
The reporter observed 49 distinct IDs and confirmed orders 1–49
with no rejected, unknown or retried impacts. KHI-630 went from
2,366 to 1,534 shield at order 32 and to 1,092 at order 49.
Independent native health reads agreed at revision 49. KHI-630's
hull stayed at 3,600 and HVC-420 stayed at 2,366 shield and 3,600 hull.

Re-encoding those two requests and their archived receipts with the
combat encoder gives 2,519 request bytes and 5,400 reply bytes in total.
Encoding each of the same 49 hits and receipts on its own would take
13,564 and 12,967 bytes respectively. These sizes count application
frames, including their newline. TLS and network overhead are extra.

An initial reporter attempt retained the shooter's health-read
connection and occupied its sole combat tunnel slot. It produced no
native dispatch or receipt. The corrected reporter closed that
connection before submitting the batch from fresh admissions on
the same provider process.

After the replay pilots departed, the provider paused and confirmed
`checkpoint-fe30edac03ec4f4bb65ad0f30abe10f7`. Both checkpoint pointers
agreed. An independent XML read verified the save marker and KHI-630's
1,092 root shield. The sealed source matched and no owned processes
remained. This establishes ordered transport, native application, and
persistence for the modeled workload. Live miss filtering, native
shooter window closure, and a live receiving cockpit remain outside
this replay.

| Private evidence | SHA-256 |
| --- | --- |
| Normalized native shield debits | `138b9a02fea527b052b35a3be131c7fc15b0025293e88177dd3441d80d8a191c` |
| Validated receipts and live health reads | `31516f36483edc5dcffd419a98c56b1f8937f198069e832119b3b2b1d8e19171` |
| Native group completion counts | `7c6842513d44ff443a2d5bb8450a4c42f28f24d9efd3344b717c31c36cbd023e` |
| Confirmed save | `98c19d802f9d962c15f5558962eb3649d93a872b131382224bac1deb63b34742` |

## Cold rejoin of KHI-630 after the 49-debit replay

A new CPU-Vulkan provider at `c21b4d9a` recovered a sealed copy of
`checkpoint-fe30edac03ec4f4bb65ad0f30abe10f7` and inspected its native
load marker `0894dbe47e11dba8334d98f2b74d37a8`. The unmodified recovery
validator checked the stopped provider result, profile, and retained
MD provenance with the checkpoint. The normal Company catalogue
listed KHI-630 (1074) in its saved sector with no saved captain.

One ordinary native Linux pilot on a private GPU display joined over
pinned loopback TLS. The usual offer and load path created
`checkpoint-2969deb69b744dc09d495a400bea6376`, SHA-256
`c83d9f7b95427148d74ebefe6abcba79f8a38de18a22db498aeeafdc1cefb8d4`.
The cockpit logged load attempt `fb7608a34d2bfd0490b9372f769df21a`
and took control of KHI-630 at game age 125.25 s. It used the ordinary
Company health bridge and remained passive.

At the first paired health read, game age 126.28 s, the native server
returned 1,092 shield and 3,600 hull. The cockpit independently read
1,092 shield and 3,600 hull before the stock health Prepare step and
read the same values after it. This was the first own-actor receipt,
at window 1, sequence 1. Its revision was 0 on the newly started
provider. The experiment establishes persisted ship health across
restart and admission. The prior 49-order receipt history belongs
to the earlier provider lifetime.

All three paired readings through game age 138.86 s gave the
same pre-Prepare, post-apply and server values. Shield regeneration
was not observed during the passive check. An independent XML read
found 1,092 shield in the offered save and in the provider's final
confirmed `checkpoint-0c586f19f1a541408344958053baeadd`.
Both launchers exited normally, both provider checkpoint pointers
agreed, and the complete source seal matched. Initial preparation
attempts with an incomplete copy were refused before X4 started.
The completed copy retained the original validation rules.

| Private evidence | SHA-256 |
| --- | --- |
| Paired results and save verification | `fb3a6a4bb13522acc1643d37c5986662dbc256a492e97b3ae17234bb5024dfd1` |
| Native health receipt witness | `6932af4afc16abcce621420c08f87282482123f58b646c342897b1a9199eed7d` |
| Confirmed departure save | `07c6eec854d10b80984ef77893662f3730747da5c8f32373f1e9d413c24e1e37` |

## A compact 49-hit report reaches a running pilot

The `dc81f963` Linux operator and an ordinary receiving pilot joined the
bundled four-ship world on one host. The cockpit controlled BBS-493
(1077). A synthetic reporting pilot reserved XNA-002 (1080) over the
regular pinned TLS connection and provided simulated load and helm
observations. Its sender read one modeled direct Bolt contact and a
compact report of 48 additional 26-point shield debits. The historical
recording supplied the debit amounts and timing. It lacked a native
window close and per-projectile attribution.

The provider confirmed IDs 1–49 at orders 1–49 in groups of 1, 32 and
16. The sender recorded zero rejects, unknown outcomes and retries.
At revision 0 the running cockpit read 2,366 shield and 3,600 hull. At
revision 49 it read 1,092.000014 shield and 3,600 hull. The server read
1,092 shield at that revision. The cockpit log timestamps for the two readbacks
differed by 3.72 seconds. Of five health requests, two returned a native reading,
one found the revision unchanged and two native reads yielded to damage
application. The maximum wait to start a health read was 739 ms, and the
longer of the two successful native reads took 599 ms. The reporter
did not timestamp submission of the first hit, so the exact delay from
submission to the pilot's health change is unknown.

After both departures, the provider paused,
saved and exited. Both checkpoint pointers selected
`checkpoint-30bf61acb7ec4dfb838e8074a17b827f`. An independent read of
its marker and ship XML found 1,092 shield on BBS-493. The sealed input
was unchanged. A live shooter recording a complete salvo against another
admitted pilot still needs a game test.

| Private evidence | SHA-256 |
| --- | --- |
| Ordered combat receipts | `5305e783019f4e8dd9ad6e6f5b56ac2d3375e414e1e064841f542776c6827a7c` |
| Sender result | `e045f7f0755795dd573c4fad04b6db47ae739806635f2c8001301e1ca7939149` |
| Verified cockpit and save observations | `6182b9bc61bec3dfaf7ce08fd78002d6eb8912474daa0215e3507321ae101c8b` |
| Confirmed save | `46ba51a32fa57719e73f14b9f65dc1fd2224495f6af2e8dc84e989fb2300925f` |

## Four simultaneous salvo reports over loopback TLS

Four admitted pilots each targeted the next occupied ship in a ring.
Each sender received its direct-contact receipt, then submitted a compact
record for 48 modeled extra shield hits. The test used the ordinary
sender, pinned TLS and four active movement bindings. An in-memory
adapter applied the damage. All four initial health queries were pending
when the senders first reported contact.

Each pilot received 49 distinct receipts in three groups of 1, 32 and 16.
The global orders covered 1 through 196 exactly once. Every target's
modeled shield fell from 2,366 to 1,092 and its hull stayed at 3,600.
The three hit requests totaled 3,474 application bytes per sender.
Receipts totaled 6,088–6,141 bytes per sender. These figures exclude
health and motion messages, authentication and network framing below the
application protocol. A complete live shooter-side recording is still
needed to assess missed projectiles and shield-debit attribution in play.

## Stock Mission Director timer on Steam build 27093066

On a stock save copy, a diagnostic opened one timing window with the
same boolean condition, 0.05 s check interval and 0.70–0.85 s closing
interval as the shooter cue. Its first two instances ran at elapsed
game times 0 and 0.747299 s. The second closed the window. A separate
due-time condition ran on the same game tick. These were sibling cues
in the diagnostic. The real shooter cue is nested inside its state cue
and also checks the target. No ship fired and no damage was submitted.
This confirms the engine can repeat the condition and reach the closing
interval. One window does not measure how often a live salvo closes.

The native final debit and closing readback both carry whole milliseconds
of game time. The observer now accepts equal timestamps when it already
has every debit in order and the closing shield and hull agree. A LuaJIT
regression delivered two modeled debits, the second at the same 1,710 ms
timestamp as the close, and emitted exactly one additional hit. The
previous observer discarded it. An earlier close timestamp, an undelivered
final debit, and a different closing shield each prevented the additional
hit. The archived shooter recordings have no paired production close from
which to estimate how often this occurs during actual fire.

### Can a slow shooter miss the closing window?

On Steam build `27093066`, two isolated Linux runs loaded copies of the
same four-ship world. Each scheduled 12 observation windows. Both used
the production `BurstWindow` cue and `EndBurst` actions. The fixture
opened each window without firing and checked BBS-493 against its saved
registry entry. A successful close read 2,366 shield and 3,600 hull from
the ship. Proving shooter attribution still requires one admitted pilot
to fire on another.

| Private display | Median game time between UI updates | Closes within 700–850 ms | Time of accepted closes |
| --- | ---: | ---: | ---: |
| Software Vulkan (llvmpipe) | 758 ms | 7 of 12 | 719–848 ms |
| Radeon RX 7900 XTX (RADV) | 8.15 ms | 12 of 12 | 711–750 ms |

The five late checks on llvmpipe ran after 851, 852 or 1,000 ms. A
second timer scheduled at 720 ms from each opening also missed its
window in six software-rendered cases. The native logs had SHA-256
`c2ce160ff6df421e2f1672b2c32825e98c79a485dad916ac83692381e4fbcbef`
(software) and
`16d1c724e3954dc507c1d7b56b039eb14371ddafcb9e3bb86a642afbe7c92cdd`
(Radeon). The original save and the staged copies had identical hashes
after both runs. These are shooter-side scheduling results.
The GPU-free server receives the resulting damage messages separately.

### What happens to rounds without an observed hit?

A Lua replay modeled six fired rounds, a firing pause and three shield
debits within one window. The observer emitted one direct hit and a
single record for two additional hits. The next window had one fresh
round and two debits. It kept the direct contact and declined the
additional hit. The three unused rounds from the first window could
not fund a later damage report. This checks how a partial salvo is
counted. It does not identify which projectile struck the target in X4.

## Can a pilot see damage while the firing continues?

Four ordinary combat senders used pinned loopback TLS and kept their
motion grants active. Each pilot reported one modeled Bolt contact and
48 additional shield hits against the next pilot. The adapter took
0.95 s per damage operation and 0.60 s per independent health read.
These are model inputs. The first four direct contacts settled before
the fixture released the four compact reports together.

All 196 impacts received distinct global orders with no retries,
rejections or unknown outcomes. The first damage was applied at 1.03 s
and all four senders had their last receipts at 12.78 s. Each target
bridge confirmed 2,366 shield before firing and 1,092 shield at
13.47–13.55 s. None confirmed an intermediate value. Native writes and
health reads were modeled, including the final cockpit acknowledgement.
This exercised the network and the regular client and server scheduling.

A separate two-shooter comparison used two passive targets and a
controlled clock. Each shooter sent four groups of 16 hits. Thirteen
health reads yielded to damage. Both target bridges first showed a
decrease at 9.27 s, after all groups had settled at 8.67 s. In a
private scheduling experiment a group's final independent read could
answer a request from the same target already waiting at dispatch. The
passive targets then first showed lower shield at 1.95 and 4.83 s with
the same impact order and settlement times.

That change alone has limited reach when the targets are firing. In a
repeat of the four-sender TLS scenario, one pilot saw an intermediate
2,340 shield at 4.33 s. The other three first saw a decrease at
13.51 s. A sender waiting for its own impact receipts uses the same
connection for health requests. A read at the provider cannot answer a
request the pilot has yet to send.

| Private result | SHA-256 |
| --- | --- |
| Four firing pilots, regular scheduler | `46ebfb3a2adea00f869ec39a336272b047fecaed6c09b926758a5f02a3075cc1` |
| Four firing pilots, experimental scheduler | `52bcc92193d78ddfb9790aa6d6130c5547953d7aceb6bf4e096f09b78a69731f` |
| Two passive targets, regular scheduler | `b6bf5ffa4e7786a4cfd36a2c91ca830f147c4b8e65f56cd73ea2230ca19a2776` |
| Two passive targets, experimental scheduler | `2a0e63921a751b1e6012c48a5ed93e6603e60c31405275b12fc01fa44a947dc7` |

### Two pilots firing at one another

The same paced loopback fixture ran with two active senders and two
target bridges. Both bridges confirmed 2,366 shield before firing began.
Each shooter supplied its compact report after the two direct hits had
settled. In both runs the server confirmed all 98 individual impacts
once and both target bridges ended at 1,092 shield and 3,600 hull.

| Sender scheduling | Last shooter receipt | First lower shield confirmed, pilot A / B | Last target at final shield |
| --- | ---: | ---: | ---: |
| Regular sender | 6.55 s | 7.17 / 7.24 s | 7.24 s |
| Private experiment with a health request between the 32- and 16-hit frames | 7.18 s | 5.02 / 7.87 s | 7.87 s |

Times start when both direct contacts enter the shooter's logs. In the
experiment one target saw an intermediate 1,508 shield. The other first
saw the final value. This used the existing health protocol with the
same modeled X4 timings as the four-sender run. The ordinary client
keeps its existing scheduling. The two private results have SHA-256
`61ff306722509325dd80510c608eca701ed19d624d785ea19fbde188b2fcfa3d`
and `675bb00a16518b4d246c5ebb099484d968f8d6e8009b0f8aeb66b327b0439605`.

### Receiving damage during the pilot's own salvo

The internal PvP shield trial can now send a pilot the final living-ship
readback from a damage operation on the pilot's existing combat connection.
A pilot first requests a full cockpit read. Both ends check the current helm
and world window. The cockpit must confirm that baseline before applying
updates. Each damage update carries its target's last confirmed damage order.
The server can replace an unsent update with a newer value. Each shooter
still receives a reliable receipt for every individual impact.

The client uses the time it sent the baseline request and the server's elapsed
time from receiving it to starting damage to bound the age of an update.
This works across hosts with different clock origins. A confirmed cockpit
write and an independent refresh cover different cases. The refresh also
picks up shield recharge and re-establishes the baseline after disconnects.

Two simulated pilots fired at each other over pinned loopback TLS, reporting
one direct hit and 48 additional 26-point shield debits each. Both began at
2,366 shield and 3,600 hull. Time starts when the two direct hits entered
the senders' logs. The model allowed 0.95 s for a damage operation and
0.60 s for a separate native read.

| Cockpit check for pilots A / B | Periodic reads | Direct updates |
| --- | --- | --- |
| First lower shield | 7.15 / 7.22 s | 2.23 / 1.16 s |
| Intermediate 1,508 shield | Neither pilot | 3.31 / 4.38 s |
| Final 1,092 shield | 7.15 / 7.22 s | 5.46 / 6.54 s |

With direct updates both pilots confirmed 1,508 shield while they still
awaited their own final shooter receipts. Each used one combat connection
and decoded three updates, including the final one. Both runs confirmed
98 distinct impacts without retries. A separate comparison with a second
connection for health reads showed the final shield after roughly seven
seconds and gave neither pilot an intermediate value.

A second direct-update trial ran the production cockpit Lua receiver in
LuaJIT. Its modeled Mission Director prepared and applied each change on
successive frames. Both receivers independently read back 1,508 shield
while firing and later 1,092 shield and 3,600 hull. This exercises the wire
format and the Lua receiver. On 3 December two running Linux cockpits
also confirmed the final shield loss from both real, stationary Bolt salvos.
Their final shield readings matched the totals for 21 and 24 hits. [Native
salvos and target readbacks](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#both-stationary-salvos-reach-the-target-cockpits)

In a separate run, one pilot lost the combat connection after the server
applied 32 hits and before it returned their receipts. The pilot retried
the identical request and recovered the original orders 3–34. The adapter
applied 98 hits in total. The other pilot kept its connection and received
the final damage update. The reconnecting pilot recovered 1,092 shield and
3,600 hull through a fresh full read. No more hits occurred after that read.

| Private result | SHA-256 |
| --- | --- |
| Regular two-pilot control | `a1511845f1603edd6cf3ff6d779e5d95484085dcf60ff5344a397c8845cd76fc` |
| Direct updates on the combat connection | `1dc799e73eee8562a702ab814ab64794f05236fe2674ce613b272881fbbb8433` |
| Direct updates with the Lua cockpit receiver | `db9fb26c8bd7837a36b06b5ceb230f13209d308d62575d383cff8280df21f66b` |
| Interrupted receipt after 32 applied hits | `8efbd0e0840588b34089825be04c5cd72925a211464b71322204d095ad2f2018` |

All 137 focused combat checks passed. The full Linux suite at `223edae7`
ran 6,259 tests with 6,222 passes, nine failures, one error and 27 skips.
Eight failures and one error explicitly rejected the updated game executable.
A native gate subprocess also aborted while checking that executable. The
remaining skips require Windows, the pinned image, reference data or the
released lane tool. The full suite remains red. Its private log has SHA-256
`b26d8f1db270cd3ae4d6b062fa2f374e39d0718da3e43e8e65a0cc706cd05268`.

### Returning ordered damage from server X4 to the provider

The Lua driver packs complete impact rows from one operation into local
UDP datagrams of up to 512 bytes. Each packet has one operation identity.
A separate completion packet follows the final row. Python checks the
sender process for each datagram, the order and health of every hit,
and the current world before publishing a successful result. It also
accepts one row per datagram from the preceding Lua driver.

A standalone host loaded the actual LuaJIT library from Linux Steam
build 27093066 and the project's compiled UDP module. The production
Python provider sent 32 ordered impacts to the Lua driver. A Mission
Director stand-in returned per-hit shield changes on two targets. With
both driver versions the provider recovered all 32 intermediate values
and 1,950 shield on each target. This measured the local receipt path.
X4 simulation and pilot connections were outside this test.

| Result for 32 hits | Previous driver | Packed driver |
| --- | ---: | ---: |
| Local reply datagrams, including completion | 33 | 9 |
| UDP payload bytes | 7,002 | 4,074 |
| Median Python collection time, normal descriptor set | 13.41 ms | 4.39 ms |
| Median with 512 extra open descriptors on the Lua process | 52.64 ms | 14.47 ms |

Each time is the median of five groups, measured from the first Python
poll after Lua had emitted the datagrams. The measured improvement
applies to collecting local receipts. The seconds spent waiting for
cockpit health in the two-pilot test require a separate change.
Private measurement SHA-256
`6effe9980bc4c6f10fa4726c8ac19883b807de41beb759943df584f4077ce32c`.
