# A moving pilot and a stationary pilot exchange stock Bolt salvos

On 4 December 2026 two ordinary Bazzite X4 cockpits connected over the LAN
to a GPU-free Fedora GOG server. BBS-493 flew toward EST-929 while both
fired the vanilla S Bolt Repeater Mk2. The two target cockpits received the
full shield losses from the server. Both hulls stayed at 3,600.

| Shooter → victim | Local shield hits | Unique server orders | Shield in victim's cockpit | Time from trigger to confirmed cockpit value |
| --- | ---: | --- | --- | ---: |
| Moving BBS → EST | 30 | 1–30 | 2,366 → 1,586 | 3.166 s |
| Stationary EST → BBS | 26 | 31–56 | 2,366 → 1,690 | 4.351 s |

Each cockpit recorded 54 stock firing notifications. The shooters' native
shield observers identified one direct hit each, with 29 and 25 additional
shield debits respectively. The server applied each confirmed hit for 26
points. Both victims received the independently read final value as a
pushed damage update and read the matching health back from their own X4.

## Flight and timing

The two clients loaded the same neutral base-game world. BBS and EST
started 1,483 m apart. We first checked yesterday's throttle recording.
The speed rose through the firing band for long enough to shoot and brake.
The test driver now uses the observed acceleration and braking distance to
check the approach. [Earlier approach without a shot](AUTHORITY-GOG-PROVIDER-20261203.md#first-moving-pvp-approach-ended-before-either-pilot-fired)

During the stock trigger interval BBS reported 46.20–66.97 m/s along the
line to EST. Its positions bracketing the interval were 54.58 m apart,
and the separation from EST ranged from 1,389 to 1,444 m. EST stayed
still. The two trigger holds overlapped for at least 0.634 s. The largest
gap between retained native samples around the interval was 0.242 s.

Both ordinary client processes used revision `7841c954`. In this run the
first hit and the completed burst were available together on each pilot.
The outgoing exchanges began 1.816 s after their stock trigger inputs.
Fedora executed two native shield commands and returned 30 and 26
individual receipts respectively. The final cockpit times in the table
include sender capture, the serialized native damage operations and
delivery to each victim. Their order affects the second pilot's timing.

## When the first hit has already been sent

A shooter sends its first observed hit immediately when the worker reads
it. If its matching compact burst is already present when the direct
receipt arrives, the worker sends the tail before starting the next
routine cockpit health query. A query already in progress finishes
normally. Three TCP regressions cover a completed 48-hit tail split over
two frames, an incomplete log line and an unrelated subsequent salvo.
The positive case initially reproduced the old ordering. All 100 tests
in the affected combat source, client, service and TLS suites passed.
The moving exchange above exercised the combined-frame path. [Sender behavior](../docs/AUTHORITY-PVP-SHIELD-TRIAL.md#sending-the-rest-of-a-salvo)

After both shields recharged, BBS fired a separate stationary salvo at EST.
The sender trace shows a full cockpit read was already in flight when
the trigger went down. It completed before the first hit was sent. The
server then acknowledged batches of 1, 32 and 3 hits. The sender started
the 32-hit exchange 0.10 ms after the direct receipt. The next cockpit
query began after the last batch. The trace recorded all operations on
the same combat connection. EST showed 2,340, 1,508 and 1,430 shield at
2.326, 3.434 and 4.671 seconds after the trigger. All 36 hits counted.

After both pilots left, the server paused and published checkpoint
`187ccbb215aa4ab490693b6bea0bf9d3`. Its saved marker matched, each
ship named the other as its last attacker, and the saved positions
matched the final accepted positions within 2 mm. The clients and
provider shut down cleanly.

These results cover two automated Linux pilots, one moving toward a
stationary opponent in the same sector. Human-perceived latency,
crossing targets, mixed NPC combat and a Windows internet retest remain
open.

## Full health queries while the previous reply is reaching the cockpit

In the December 4 moving exchange, both senders began another full health
query 653 ms after the trigger. At the application bridge, the preceding
full reply was already available. Its confirmation from X4 arrived 81 ms
later for BBS and 90 ms later for EST. The new queries occupied the combat
connection for about 1.16 s. Each shooter sent its impacts less than 0.3 ms
after its query returned. The engine's rounded game-time log places the
completion of the shield bursts roughly 0.4 s before that return.

This overlap also occurred outside the firefight. Across the two complete
client sessions, including the later stationary exchange, 185 of BBS's 203
full reads and 150 of EST's 162 began while the previous full reply awaited
cockpit confirmation. These counts match the prior request, session window,
returned values' receipt time and subsequent native confirmation. They
exclude unmatched reads. They measure overlapping requests, not CPU usage.

Client revision `d0b84983` waits for X4 to confirm an already available
full health reply before requesting another. The sender can deliver hits
during that wait. Once X4 confirms the read, the next poll can ask for
changes since the confirmed damage revision. An expired or invalidated
baseline still requires a fresh read. A TCP regression withheld the native
confirmation until the shooter sent a hit and received its receipt. It then
observed the conditional read and a pushed shield update on the same connection.

## Moving exchange after the cockpit read change

Two Bazzite pilots connected to the Fedora GOG server and fired at each
other in the same sector. BBS moved at 43.9–63.2 m/s during the exchange.
EST stayed still. The trigger holds overlapped for 0.634 s. All 38 hits
identified locally received individual server receipts. Both cockpits
read back the expected shield loss, and both hulls stayed at 3,600.

| Shooter → victim | Confirmed hits | Victim's shield | First lower shield in cockpit | Final shield in cockpit |
| --- | ---: | --- | ---: | ---: |
| BBS → EST | 22 | 2,366 → 1,794 | 2.486 s | 4.843 s |
| EST → BBS | 16 | 2,366 → 1,950 | 3.665 s | 5.927 s |

Times are relative to the respective shooter's trigger. BBS sent its first
hit at 0.934 s and EST at 0.938 s, compared with 1.816 s for both in the
earlier run. Across the new sessions, BBS made 38 full health queries and
EST made 21. For 56 of those queries the trace identified the previous
full reply in the same window. None overlapped its pending cockpit
confirmation. Both trace buffers retained every recorded operation.

The range during firing was 1,402–1,447 m. The stock S Bolt Repeater Mk2
projectile travels at 2,100 m/s, giving a nominal flight time of
0.67–0.69 game seconds at that range. The trace did not match individual
rounds to impacts. Once the shooters had sent their first confirmed hits,
another 1.552 s elapsed before EST showed a lower shield and 2.727 s
before BBS did. Both elapsed times use the same Bazzite monotonic clock.
The [Windows weapon readback](AUTHORITY-COMBAT-OBSERVATION-WINDOWS-20261125.md)
also identifies the stock projectile and its speed.

In the earlier flight, each shooter had its whole salvo ready for its
first transmission. In this flight, Fedora applied each pilot's first
hit separately, then the remaining 21 and 15 hits. The first shield loss
appeared about 0.68 s sooner in both cockpits. The full loss appeared
1.68 s later on EST and 1.58 s later on BBS. The two flights differed in
hit count and in when the sender could bundle the hits. Both observations
come from native X4 readbacks. No human judged the timing in this test.

On Fedora, the three operations following the first spent 1.15–1.44 s
each in the server queue. Each of the four operations took 1.6–1.8 ms
to verify before sending, 463–516 ms from that point to X4's dispatch,
and 579–814 ms from dispatch to its last native health read. The final
confirmation followed within 3–13 ms. These measurements share one
provider clock. They locate the delay but do not distinguish how long
X4 spent between frames from how long it spent processing the command.

Both clients exited through the game menu. Fedora paused and published
checkpoint `24ade2375c0942a7b98c7a0941de5e8f`. Each saved ship named
the other as its last attacker. The saved position matched EST exactly
and BBS within 0.48 mm. The save omitted explicit shield and hull values
for both ships. The server and its child processes closed cleanly.

## How often server X4 checked for the next damage command

Two scripted pilots joined a fresh copy on the Fedora GOG server. BBS's
script replayed one previously recorded direct Bolt hit and its 20
confirmed follow-ups against EST in two separate requests. X4 used
four llvmpipe workers and stock FSR 1 Performance. No game client had
to fire again. Revision `4a9928d9` recorded the preceding and current
calls to the Lua damage adapter and the time just before the independent
health read. Both timestamps use the server's monotonic clock.

| Server measure | First hit | 20 follow-ups |
| --- | ---: | ---: |
| Time since the adapter's previous update | 614.8 ms | 590.9 ms |
| Command ready to next adapter update | 504.7 ms | 481.0 ms |
| That update to Mission Director dispatch | 0.048 ms | 0.091 ms |
| Dispatch to last independent health read | 572.5 ms | 609.1 ms |
| Further adapter updates before that read | 0 | 0 |
| Complete frame received to confirmed receipt | 1,083.8 ms | 1,106.4 ms |

Each command was ready almost half a second before X4 next invoked the
adapter. Once called, the adapter passed it on within 0.1 ms. The two
operations cost about the same wall time despite their different hit
counts. These samples measure callbacks into the mod. They do not give
a rendered frame rate or establish what limited X4's update frequency.

The earlier reciprocal flight also reveals a smaller wait in the server
loop. The two initial reports arrived 0.04 ms apart. Each pilot submitted
its follow-ups within 0.23 ms of receiving its own first receipt. At each
overlap the waiting report belonged to the opposite firing direction, so
it could not join the active shooter's batch. After each confirmed native
operation, the next queued operation started 102.3–102.8 ms later. This
matches the supervisor's 100 ms control polling interval. The trace covers
three such gaps and does not attribute the much longer native processing
and queue times to polling.

Fedora confirmed orders 1–21 exactly once. EST's shield went from 2,366
to 2,340 and then to 1,820. Its hull stayed at 3,600. After both seats
left, checkpoint `f7935271f3ac4f4ea3786eb056ab7117` contained EST's
shield group at 1,820, BBS as its last attacker, and both ships at their
accepted positions. The server shut down cleanly.

### Rendering workers and damage receipts

We replayed the same two commands from the same world on the Fedora GOG server,
this time with twelve llvmpipe workers. Both runs used FSR 1 Performance and
two scripted TLS pilots. Times are milliseconds on the server's monotonic clock.

| Server measure | First hit, 4 workers | First hit, 12 workers | Next 20 hits, 4 workers | Next 20 hits, 12 workers |
| --- | ---: | ---: | ---: | ---: |
| Command ready to next adapter update | 504.7 | 335.8 | 481.0 | 336.2 |
| Dispatch to independent health read | 572.5 | 520.2 | 609.1 | 459.1 |
| Complete frame received to receipt | 1,083.8 | 864.7 | 1,106.4 | 817.3 |

Both runs confirmed all 21 hits once, leaving EST at 1,820 shield and 3,600
hull. The twelve-worker run saved EST's shield in checkpoint
`76e8293ce55e47e7bb3770048053b61f` and shut down cleanly.
X4 averaged 7.06 logical CPUs during a 2.50 s sample spanning the two commands
with twelve workers. There is no matching four-worker CPU sample. Each
configuration supplied only one observation per command, so the timings cannot
establish a latency distribution or size an instance for four players.

### Starting a waiting reciprocal hit after the first receipt

Two authenticated scripted pilots submitted one recorded 26-point direct
hit each to a four-worker Fedora GOG server. The frames arrived 0.060 ms
apart. In the private scheduling experiment at `a29a20fb` the supervisor
could do one immediate control pass after flushing a confirmed reply while
another pilot's request was ready. It checked the session and world state
again before starting the next operation.

The second report was already waiting 1,263.675 ms before the first
confirmation. The gap from the first confirmation to starting the second
operation was 1.863 ms, compared with 102.3–102.8 ms in the earlier
reciprocal run. Nevertheless the second operation missed the next call
into the native X4 adapter. Complete-frame-to-confirmation times were
1,263.735 ms for the first hit and 2,456.447 ms for the second. These
observations establish a shorter local scheduling gap. End-to-end and
CPU improvements need a matched control.

Both orders were confirmed once. The last-departure checkpoint
`c6a080af602c4a21a921c1fa9b6a411f` saved both shields at 2,340 with
reciprocal last attackers and both ships at their accepted positions.
Their native hull readbacks were 3,600. The provider closed normally.

### Two waiting direct hits in one X4 update

The same four-worker GOG host, world and two scripted pilots replayed
the same direct Bolt hits. This time the private provider could take two
already queued reciprocal hits in FIFO order in one X4 update. Both ships
had to be operational, in the same sector, and have enough shield for the
26-point hit. An unpaired hit still dispatches immediately.

| Report | Separate native operations | Shared native update |
| --- | ---: | ---: |
| BBS → EST, frame received to server confirmation | 1,263.735 ms | 1,083.141 ms |
| EST → BBS, frame received to server confirmation | 2,456.447 ms | 1,083.098 ms |

Both frames arrived before dispatch, just 0.043 ms apart. The server
started the operation 0.108 ms after the first frame was parsed. It
issued one native command for orders 1 and 2. X4 took 473.867 ms from
command readiness to dispatch and another 601.584 ms to its last
independent health read. The server confirmed the pair 5.862 ms later
and staged separate health updates for both subscribed pilots.

Each pilot received exactly one confirmed receipt. Both shields fell
from 2,366 to 2,340, and both hulls stayed at 3,600. The checkpoint
`cc357f6a1f3f4b9696f4559f1a4de3a9` saved both 2,340-point shields,
reciprocal last attackers and the same attack time (1,184.632 game
seconds) for both ships. The GOG provider stopped cleanly.

In the earlier flight with two real cockpits, the second direct report
was already available 0.044 ms before the first operation started. The
new trial used recorded shooter evidence. The timing comparison is one
pair per setting and measures server confirmation. Cockpit display
latency under sustained fire needs a flight test. The operator enables
the trial with `--trial-opposite-directs`. The native run used the service at `3c38ea1b`
and the adapter at `5173d210`. The later adapter at `9c7ccad5` also
rejects nonconsecutive order numbers before dispatch. Both tested orders
satisfy that check.

### Projectile flight and damage latency with two native cockpits

Two stock Bazzite cockpits fired one reciprocal 0.65 s Bolt burst against
the four-worker Fedora GOG server with the paired-direct trial enabled
(`d2e6c0e0`). Both started with 2,366 shield and 3,600 hull. An initial
approach stopped before either trigger because the latest position samples
were 410 and 416 ms old. BBS came to rest 6.39 m farther along the original
corridor. Both pilots and their aim were verified again at that position.
The only firing began at 1,451 m with BBS approaching at 37.74 m/s.

| Shooter → victim | First local hit readable after input | Hit readable to first socket write | First socket write to lower shield in victim cockpit | Input to lower shield | Input to final shield |
| --- | ---: | ---: | ---: | ---: | ---: |
| EST → BBS | 0.917 s | 15.6 ms | 1.332 s | 2.264 s | 4.525 s |
| BBS → EST | 0.957 s | 25.2 ms | 2.495 s | 3.477 s | 5.762 s |

Input time is the local confirmation of the stock fire key. Both pilots'
times use one monotonic clock. The local hit timestamp is when the existing
X4 impact line was first readable. At 2,100 m/s, a projectile covers the
release range in about 0.69 game seconds. Individual projectiles were not
tracked from muzzle to impact. All time after the first socket write was
spent after the shooter's X4 had recognized the hit.

The server selected the first damage operation 0.052 ms after receiving
the first report. The opposite report arrived 104.858 ms after the first
report, still 473.365 ms before X4 dispatched the first damage operation.
The current trial can pair only reports already queued when the server
selects the operation. Fedora therefore ran four operations containing
1, 1, 21 and 14 hits. The second direct report took 2.229 s from receipt
to server confirmation. This exchange provides no live-cockpit timing
for a successful paired dispatch.

Two earlier native exchanges also retained both server-side timestamps.
In the [stationary 53-hit exchange](AUTHORITY-GOG-PROVIDER-20261203.md#ordinary-pilots-sent-each-direct-hit-before-its-shield-window-closed),
the opposite direct report arrived 104.84 ms after the first operation
started and 396.74 ms before X4 dispatched it. In the 38-hit moving
exchange above, the opposite report was already waiting at selection,
517.72 ms before native dispatch. Taken together, all three pairs were
present by the first native damage update, but only one was present at
the server's earlier selection point. These are opportunities observed
on this host, not measured gains from changing when X4 selects hits.

EST's direct hit and 21 attributed follow-ups removed 572 shield from
BBS. BBS's direct hit and 14 attributed follow-ups removed 390 shield
from EST. The server and victim cockpits agreed at 1,794 and 1,976
respectively, both with 3,600 hull. After the last pilot left,
checkpoint `d4fdc8e9ddde4e2fb624f71579f4934f` contained both reciprocal
attackers and both ships' final positions within 0.5 mm. The save XML
omitted numeric shield and hull values for both ships. Both clients and
the provider stopped normally. The combined cockpit witness has SHA-256
`d5114cb5a4c6b767c7a6d35da400482f5cc5ef7de0ebc61dbf3db25a8f0af4a0`.

### Stock pursuit and one reciprocal burst with twelve Fedora workers

The Fedora GOG provider and both Bazzite cockpits ran at `fad230f0`
from the same marked `4835841efe954b57afca3cdce6b97f92` donor as the
previous real burst. The pairing and damage flags were unchanged.
The stock profile requested FSR 1 Performance. X4 had twelve llvmpipe
workers before and after the encounter.

Both pilots joined and took the helm through stock menus. BBS widened
the separation and turned away. EST used the stock HUD to pursue from
2.220 km down to 1.515 km without firing. Both pilots then reacquired
the reciprocal targets. The single guarded reciprocal release began
at 1,487.202 m with BBS moving at 38.797 m/s. The oldest pre-shot
position was 187 ms old and the projected brake reserve was 48.918 m.
The stock motion witness later confirmed the brake to a stop.

| Shooter → victim | First local contact readable after input | Contact to first socket write | Input to lower shield | Input to final observed shield |
| --- | ---: | ---: | ---: | ---: |
| BBS → EST | 0.923 s | 41.410 ms | 2.096 s | 2.985 s |
| EST → BBS | 0.943 s | 21.354 ms | 2.093 s | 3.943 s |

The two trigger keydowns were 0.041 ms apart and the first socket writes
were 0.071 ms apart on the shared Bazzite clock. Fedora received the two
direct frames 0.045 ms apart, both before its first selection. It dispatched one
`opposite_directs` operation containing both direct hits, then batches
of 24 and 20 hits. The latter dispatches followed the preceding one
by 931 ms and 929 ms. Native cockpit shields fell from 2,366 to 1,820
on BBS and 1,716 on EST. Both hulls stayed at 3,600.

The earlier four-worker live run dispatched the directions independently
and first showed lower shield at 2.264 s and 3.477 s. This run paired
the direct hits and used a somewhat longer firing range. The two
encounters leave the independent effect of worker count unresolved.

Both pilots returned to the start menu and exited normally. The paused
departure checkpoint `906abbacafaf452cbe9a9a41784543de` recorded the
new reciprocal attackers. Saved BBS and EST positions were respectively
0.045 m and 0.615 m from their final accepted stationary positions in
Black Hole Sun V. The save XML omitted numeric shield and hull values.
The native provider and listener closed cleanly. The confirmed save's
compressed SHA-256 is
`724431e092db10968ec574f0d4d5579f5936683acacf06bb1a02a6f1061bb092`.

## Shield preview in one native Linux cockpit

One disposable Bazzite X4 cockpit on `7a295f52b1180dda6204464d57f18e780d5885f2`
took the helm of XNA-002 from an isolated copy of the marked late-admission
checkpoint. The harness passed a decoded 26-point shield preview and, in
the reconciliation run, a matching authoritative response to the
production cockpit bridge. The bridge sent them through the owned
native UDP connection. This test exercised native display and health
readback with fixture messages. It involved one cockpit and no weapon
fire.

The original view guard withheld the preview when stock UI was open.
The native trace identified the steady cockpit sidebar as `TopLevelMenu`
on layer 2 and a separate dismissible help frame. At the final pin,
Escape dismissed the help frame, and the preview opened on layer 1
beside the passive stock sidebar. The stock reticle and cockpit HUD
stayed visible. The view allowed player controls and retained the same
sidebar frame throughout the preview. Afterward, normal Escape input
opened and closed stock Options, and the cockpit HUD and controls
resumed.

An expiry-only run showed 2,340 out of 2,366 shield for 1.771 s, then
removed the preview without a health update. All 173 independent
stock reads held 2,366 shield and 3,600 hull. That run's private X11
capture cropped a 3,840 × 2,160 game window to 1,280 × 720, outside the
bar's location. A subsequent matched-size capture taken immediately
after view creation showed the cockpit but missed the bar.

The timed presentation run matched a 1,280 × 720 game window and
capture. All three PNGs showed the actual **Predicted shield  2340 /
2366** label and blue bar above the radar. The screenshot operations
ran 0.258–0.566 s, 0.596–0.905 s and 0.960–1.269 s after the native
view-created witness. The native widget getter independently returned
the same label from a 217 × 32 frame. The after image showed the stock
cockpit with the preview gone.

The 65 stock reads before the preview and 13 while only the preview
was active all held 2,366 shield and 3,600 hull. The matching
revision-1 response then changed native shield to 2,340.00003 with
the hull still at 3,600, confirmed within the production tolerance
and repeated by 23 independent reads after the hide. The view reported
`authoritative_health` 1.310 s after creation. This elapsed time
includes the intentional hold for screenshots. The X4 scope closed,
with zero owned processes remaining.

The private evidence is in
`.local/bazzite-shield-presentation.aIRbF6Tj/runtime/.local/native-observer-presentation/`
of the integration checkout.

| Artifact | SHA-256 |
| --- | --- |
| `preview-during055.png` | `a11639568baf4f63d09956c3d58d22aba27ecca658513ca29b9d36b7cbeedd36` |
| `preview-after.png` | `d379ac12ea90fae1645fdc2add24479d4e803c60544b80ac8d2df11dc30acad0` |
| `preview-evidence.json` | `a8cbc48d3edfe58477346eab5d8a22072bd45ea61d4355db35098cac29673279` |
| `result.json` | `4fef8b3d989b8fa5558cccca0b278fb791724e18d87ced4e5514bd76b50dde84` |

## Shield previews during one real reciprocal Bolt exchange

The Fedora GOG provider ran `7a295f52` with 12 verified llvmpipe
workers and FSR Performance. Both real Bazzite cockpits used the regular
Multiplayer menu, private 3,840 × 2,160 outputs and the client gate fix
`dde4d056` (the runtime in `16b9f3c1`). The earlier gate rejected the
preview descriptor before native load. A second setup closed without
firing after a private witness misread encoded combat bytes. The fixed
witness passed 19 actual loopback TCP cases, including a separate
injected diagnostic failure with the stock preview and confirmation
still delivered. The Fedora checkpoint after the setup exit preserved
both starting poses and attacker fields.

BBS-493 #1077 and EST-929 #1078 had mutually verified aiming HUDs and
both read 2,366 shield and 3,600 hull from live X4. Their actual late
offer was `checkpoint-69f0fd92205c482aa6c39096f0d1643f`. The pilots
started 1,483.402 m apart. BBS reached 39.429 m/s at the guarded
1,454.466 m range before the one 0.65 s reciprocal stock Bolt hold.
EST remained stationary. Both clients read 0 m/s before exit at about
1,363.7 m separation. The weapon hold completed on both clients.

Times below are milliseconds from each attacking client's completed
stock key-down on the shared Bazzite monotonic clock. The contact is
the first native hit log line read by the observer, with 20 ms polling.
The socket write is the sender's first local write carrying that hit.

| Attacker → recipient | First local hit read | First socket write | Recipient preview created | First matching native health confirmation | Preview lead |
| --- | ---: | ---: | ---: | ---: | ---: |
| BBS → EST | 884.522 | 894.205 | 1,043.383 | 1,562.042 | 518.659 |
| EST → BBS | 904.685 | 939.760 | 1,524.505 | 2,381.470 | 856.965 |

Both positive previews decoded, staged and reached the owned cockpit
UDP connection. In window 7, EST showed order 1 and BBS showed order 2.
Each showed 2,340 out of 2,366 and closed on `authoritative_health`
after 509.974 ms and 849.377 ms respectively. The live run retained the
actual stock View creation and dismissal callbacks and full cockpit
frames before and after the exchange. The separate visual fixture above
supplied the in-flight predicted-label and bar pixels.

BBS received 20 confirmed impact receipts for EST, covering orders 1
and 28–46. EST received 26 confirmed receipts for BBS, covering orders
2–27. Each impact debited 26 shield units. Native cockpit readbacks
confirmed approximately 1,846 shield for EST and 1,690 for BBS after
their final damage updates, with 3,600 hull in both. Each showed
approximately 2,340 on the first independent native confirmation.
The first native cockpit reads of the **full** losses occurred 4.170 s
after BBS fired at EST and 3.240 s after EST fired at BBS. The optional
gauge showed only the first direct hit. Both pilots returned to the stock
Start Menu, exited to Desktop, and left their owned process sets empty.

Both compact follow-up records became visible to the independent log
observer 1.648 s after the trigger (20 ms poll). BBS received its first
receipt at 1.435 s and immediately issued a conditional health query on
its subscribed combat connection. That query completed at 2.404 s. The
19 remaining hits were sent as soon as the query returned, about 0.756 s
after they were readable. EST's first receipt arrived at 2.297 s, with
its 25 remaining hits already available, and it sent them at 2.298 s.
These times measure when the actual send could start. They do not predict
how much earlier a free server X4 could finish applying both batches.

The provider executed four separate native dispatches of 1, 1, 25
and 19 impacts. On Fedora's own monotonic clock, order 2 reached
the provider 103.795 ms after order 1 ingress and 95.211 ms after its
first native dispatch. Order 2 entered its own native operation
392.150 ms after its ingress, 1.333 ms after order 1 confirmed on
Fedora. Its native dispatch followed 820.813 ms after its ingress.
The second preview required that second pending operation. BBS
created it 37.579 ms before EST finished applying order 1 locally.
The provider trace does not timestamp preview writes, so the first
observed receipt of each preview is the Bazzite TCP decode event.
From decode to View creation took 101.050 ms for EST and 86.699 ms for
BBS. Four authoritative health pushes fully wrote to the local relay.

The retained full engine log on Fedora also contains the previous damage
adapter invocation for all four dispatches. Matching its four serials to the
provider result puts command selection, the last Python preflight check,
the Lua callback and the independent X4 read on the same monotonic clock.

| Dispatch (hits) | Python preflight | Preflight end to Lua update | Lua update to MD dispatch call | MD dispatch to last X4 health read |
| --- | ---: | ---: | ---: | ---: |
| 1 (1) | 1.8 ms | 6.7 ms | 0.025 ms | 481.6 ms |
| 2 (1) | 1.4 ms | 427.2 ms | 0.069 ms | 424.5 ms |
| 3 (25) | 2.5 ms | 341.2 ms | 0.122 ms | 438.4 ms |
| 4 (19) | 1.3 ms | 406.9 ms | 0.114 ms | 423.2 ms |

On the second hit, the preceding call to the damage adapter was at
36944.691145 s. Python finished its checks at 36944.697811 s. X4 next
called the adapter at 36945.124992 s. There was no intervening adapter
call that could have consumed the new command. Across the four
operations the preceding-to-current callback intervals ranged from 423.5
to 454.9 ms. There were zero further adapter invocations between dispatch
and each final native read. This identifies a server-side wait after the
report arrived, in addition to the projectile flight and network path.
It measures invocation spacing for this adapter on this twelve-worker
Fedora run. The cause of that spacing and the rendered frame rate are
unknown. The four extracted `AUTH_COMPANY_GUN_UPDATE_TIMING` records in
`server-impact-update-timing.log` have SHA-256
`e4bfcd400f6a1c6454ea250f3e9418e2b3e9229fc21f9b8d7ee9636d0f213e25`.

Fedora confirmed a new paused save and closed its owned X4 and
listeners. The marked successor `checkpoint-50911fe228f642dfb5ba453b2fd5e664`
recorded new reciprocal last attackers. The compressed SHA-256 is
`48a62bcdb6e575cf9df8fb7b1d55b177c6e9f11cc70596420116871e0d9b5a37`.
The cockpit readings provide the numeric shield and hull evidence.

Private client evidence is in
`.local/bazzite-protected-shield-preview.Y8o72c5H/checkout/.local/pilots/`,
with Fedora evidence in `.local/fedora-shield-preview-7a295f52.c0b1l61D/`.

| Artifact | SHA-256 |
| --- | --- |
| `first-contact-timing.json` | `8175ae04d2b3ca8d55886b7f575600cd9c31876596ad419f632a5b6070b54d86` |
| `protected-preview-result.json` | `b14b3b880e9fbf58bc244654942ec8441be87565fd15607d17a0fdb763780505` |
| `combat-summary-final.json` | `89040e9627d68fd64998c6c5ae49f7d61c681eb76be4bceca417d77b5eb35a12` |
| `confirmed-provider-result.json` | `fff2c04bfa18ac77b987df6c9f21f5c32e0a3157df490fbee6c8701b4595c086` |

### Waking the cockpit when a shield preview arrives

The trace above separates staging from the local UDP send. BBS waited
79.870 ms at that boundary and EST waited 100.122 ms. With the opt-in
preview, the combat thread now wakes the menu thread as soon as it stages
an accepted hit. In five local socket measurements per condition with
an otherwise idle control connection, the median time from staging to
the owner's UDP send was 85.113 ms with the old wait and 0.094 ms with
the wake. A preview already queued when the wait began likewise reached
the UDP send in 0.094 ms at the median. These Linux measurements stop at
the UDP send. An in-game or Windows end-to-end gain has yet to be measured.

### Keeping the subscribed combat connection available for a ready salvo

In the two-pilot preview trial the provider can now return the existing
empty conditional health reply while a native damage operation is in
progress. The requesting pilot must have a current subscription and ask
from the exact revision in its last confirmed health reply. A newer
known loss or pending health update for the same target keeps the
ordinary read path. Full reads still run on their own schedule, and
the provider still pushes independently confirmed damage.

In a local TCP comparison a deterministic adapter held the current
damage operation pending for 75 ms. Across five exchanges in each
direction, median conditional reply times were 76.86 and 76.96 ms with
the ordinary service and 0.24 and 0.29 ms with the opt-in. Both pending
salvos could reach the provider during that wait. They were each settled
after the outstanding operation. A single-pilot run kept the ordinary
timing even with the option enabled. The native run retained the client
timestamps for query 159 but no corresponding timestamp for that query
on Fedora. Its in-game latency with this change has yet to be measured.

## Fedora native owner callback timing

On `124cf93b`, a private GOG provider replayed the same recorded direct
Bolt hit and twenty follow-ups as the earlier twelve-worker trial. Two
scripted authenticated seats joined one copied world. No player X4
client was running. The provider had twelve verified llvmpipe threads
and FSR Performance. The disposable Xvfb needed GLX disabled to start.
The X4 Vulkan renderer settings were retained. Peer authentication,
donor provenance, and the actual installed owner and gun poll hooks
were checked before the replay.

| Native monotonic interval in ms | Direct hit, serial 1 | Twenty follow-ups, serial 2 |
| --- | ---: | ---: |
| Previous owner callback entry to exit | 0.035 | 0.041 |
| Previous owner exit to dispatch owner entry | 495.692 | 489.817 |
| Dispatch owner callback entry to exit | 0.180 | 0.192 |
| Gun socket poll entry to exit within dispatch callback | 0.084 | 0.138 |
| Dispatch owner entry to native dispatch | 0.047 | 0.094 |
| Dispatch to independent native readback | 504.747 | 495.034 |
| Dispatch owner exit to independent native readback | 504.613 | 494.936 |

Both independent readbacks arrived outside the measured owner callback
with zero intervening owner updates. The observed half-second intervals
were between callback bodies. The timings leave open how the engine,
renderer and OS contributed to those intervals.

Orders 1–21 each returned a confirmed receipt. EST-929 started at
2366 shield and 3600 hull. Its subscribed client accepted 2340/3600 at
revision 1 and 1820/3600 at revision 21. The scripted shooting client
measured 1002.305 ms from first wire send to receipt for the direct hit
and 997.639 ms for the follow-ups.

Both scripted peers disconnected. The provider confirmed and retained
the paused successor `709c4aa3e3ba4d758086568682563d08`, with save marker
`2a8d047958787c6187583005e77646d6`. The save records EST-929 at 1820
shield and BBS-493 as its last attacker at game age 1184.298 s. The save
game age is 1186.834 s. The provider and native children exited, the
private TLS listener closed, and the donor hashes were unchanged.

Private evidence is under `.local/fedora-owner-timing.SIk4YaU6/`.

| Evidence | SHA-256 |
| --- | --- |
| Native timing rows | `992121eadc7179049581951251b0157654ac6a2dbb6900ff8d1a62ae3c5e4f4f` |
| Replay receipts | `d02cbdb349c823e620b594bffa39684e03a58322f85115b404cb352458653fee` |
| Final marked save | `41b39cf0d8f209239e21efbd772abfb341726ef0f76a1dbee8d070a426957cb6` |

### Measuring the first shield-preview write

The optional provider timing report now records each preview's damage order
and the monotonic time immediately after the first successful socket write
to the local TLS relay. This lets a future cockpit trial measure the interval
from the shooter's report arriving at the provider to the preview leaving
its combat service. An independent client observation is still required
to measure delivery or display. Loopback tests covered a single direct hit,
two opposite hits in one native operation, and a refused pair settled
serially. Each preview kept its original time and order on the serial path.

## A second reciprocal Bolt exchange with shield-preview wake

The Fedora GOG provider and both ordinary Bazzite Multiplayer menus ran
`b7b7b47d`. Fedora used twelve verified llvmpipe workers and stock FSR
Performance. Both cockpits used the earlier graphics profile, with
separate private 3840 × 2160 outputs at 60 Hz and scale 1. Both ordinary
health bindings requested preview wake and installed their wake readers.
The test used the same donor as the earlier protected exchange. EST's
locally downloaded and installed copy matched the confirmed late offer
`checkpoint-1502f77d5d274d43875ee1a71f52e377` with compressed SHA-256
`c07ee0be6e5ab6359bf4491cee91b9f79938b5aa4ed069a6489b9b34cbdeed80`.
The 160 m approach survey found 1,483.402 m between the ships and
3,323.8 m to the nearest other comparable saved object center.

Each stock HUD showed the other ship as its target. Both native
cockpits read 2,366 shield and 3,600 hull before firing. Each stock
Bolt key completed one hold, with 0.6390 s of confirmed overlap. Native
samples enclosing the trigger showed BBS-493 moving at 44.52–64.60 m/s
and EST-929 stationary. The ships were 1,397.91–1,445.19 m apart during
this sampling interval. The longest native capture gap in the interval
was 122.31 ms.

| Attacker → recipient | Trigger to first readable native impact | First readable impact to stock preview | Trigger to stock preview | Preview staged to local UDP write | Local UDP write to stock preview | Trigger to first confirmed loss | Trigger to full confirmed loss |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BBS-493 → EST-929 | 911.024 ms | 118.317 ms | 1,029.342 ms | 11.535 ms | 2.027 ms | 2,004.575 ms | 2,856.601 ms |
| EST-929 → BBS-493 | 911.070 ms | 119.770 ms | 1,030.841 ms | 10.972 ms | 4.379 ms | 1,989.787 ms | 3,802.326 ms |

These intervals use the two clients' shared Bazzite monotonic clock.
Trigger time is the completed stock key-down. The first impact is when
the observer read the native log line with a 20 ms poll. The preview
endpoint is the stock view-creation callback. Both views showed 2,340
shield and closed on authoritative health. The first independent native
health confirmation followed view creation by 975.234 ms for EST and
958.947 ms for BBS. The prior exchange recorded stage-to-UDP waits of
100.122 ms for EST and 79.870 ms for BBS. That exchange delivered 20 and
26 hits, with four native operations. This exchange delivered 22 and 27
hits, with three native operations. A single flight per configuration
cannot isolate the wake's effect on end-to-end times.

Each of the 49 confirmed orders appeared once and debited 26 shield.
EST received order 1 and orders 3–23 and confirmed 1,794 shield. BBS
received order 2 and orders 24–49 and confirmed 1,664 shield. Both
confirmed 3,600 hull. BBS's 21 follow-ups and EST's 26 follow-ups were
already readable to the observer 177.400 and 197.653 ms before the
respective first receipts. Their first local writes followed those
receipts by 0.269 and 0.656 ms on each pilot's existing subscribed
combat socket. The client trace saw no conditional health read between
either first receipt and its follow-up write. Conditional reads 185
and 66 returned validated nulls in 15.418 and 15.045 ms on those same
sockets, about 50 ms before the respective direct-hit writes. This
flight leaves the pending-operation conditional-reply timing untested.

The original controller flagged the post-fire braking audit as failed
at the 400 ms freshness guard. Its brake action ran. The retained
stationary EST ACK sequence 586 was over 400 ms old for about 65 ms
before sequence 588 became observable. Both carried zero velocity
and the scope stayed the same. Independent native reads after that
audit showed both ships at 0 m/s, 1,361.679 m apart. Both pilots returned
to the stock Start Menu, exited to Desktop and left their owned process
sets empty.

On Fedora's monotonic clock, the two initial frames arrived 0.067 ms
apart and shared one `opposite_directs` native operation. The provider
wrote the previews to its local TLS relay 7.796 ms after order 1's
frame arrived and 6.597 ms after order 2's frame arrived. Relative to
the first frame, native dispatch occurred at 291.240 ms, the last
independent health read at 759.646 ms and confirmation at 822.141 ms.
The two follow-up frames arrived 0.180 ms apart. Order range 3–23 took
848.437 ms from arrival to confirmation. Order range 24–49 took
1,765.358 ms, including 952.897 ms from arrival to operation start.
Four authoritative health pushes fully wrote to the local relay. A
separate X11 Present attempt stopped at the process-identity permission
check across the user namespace. No display cadence was recorded.

Fedora published paused checkpoint `checkpoint-a95a13f4469049d696acbf0cbc77be60`
with marker `edc181bc71cf2845aba8516571ef2099` and compressed SHA-256
`52946badf6ca37afdec118c5afb083ce7d66c8acd91f1fdf94b80bf0c22a8786`.
The independent save verifier found new reciprocal last-attack records
and saved positions within 12.8 mm for BBS and 0.0 mm for EST of the
last accepted provider positions. The numeric shield totals above are
from live receipts and cockpit reads. The provider and its owned
processes exited, and its private listener closed.

Private Bazzite evidence is under
`.local/bazzite-moving-pvp-b7b7b47d.ztXMqoQV/checkout/.local/pilots/` and
Fedora evidence is under `.local/fedora-moving-pvp-b7b7b47d.tAt2hh03/`.

| Evidence | SHA-256 |
| --- | --- |
| `measured-paired-pvp.json` | `1009efbd4c4b2149b4f3545a44acc9776bcc20d9e88c71fb836375178312eb51` |
| `verified-moving-window.json` | `d9080407a096c0b36e686e385d3ef98229dea828f0551f509b0de886976c6b1c` |
| `owned-cleanup.json` | `ba4bff8e0d406c56b270c1ebfa277796ee10674f2430a29c35adb5c472ce0920` |
| `confirmed-provider-result.json` | `972a2cdaed391a9f4ab3ffeb9e1403a5a60df728df73c49a7e7d1fdad7a5952b` |
| `verified-save.json` | `f98ce3d6e93ef72c1f8da1f6847c39bad7cf48368584ab9a49dfeb463d31dcbf` |

## One reciprocal Bolt exchange with both cockpits moving

The Fedora GOG provider and both ordinary Bazzite Steam Multiplayer
menus ran `d077668d` over the LAN. Fedora used twelve verified llvmpipe
workers and stock FSR Performance. The two native X4 processes used
separate private 3840 × 2160 outputs at 60 Hz and scale 1. Both ordinary
health bindings requested preview wake and installed their readers.

The test used a new protected copy of the same original donor, with
BBS-493 and EST-929 as the two Pulsar Vanguards. Each stock menu's
download and installed save matched its marked offer. The first was
`checkpoint-07e1557c04fc4fdaa11cc2d4da9924a0` with compressed SHA-256
`9977db79c34835a8fcace34c2ee40981a2fe6607539d2b849af57f68fba5541d`.
The late offer was `checkpoint-218f68340e3f478aaacb411db185edba`
with SHA-256 `f13a5536c45d9ceda929e07601097e792cde82e27bd0f8907ca233d031bf6e8b`.
The late save placed the ships 1,483.402 m apart and put the nearest
of 227 other comparable object centers 3,323.798 m from BBS's 160 m
surveyed segment and 3,000.000 m from EST's. The two protected
150 m inward corridors retained separate speed, lateral drift and
braking limits. The joint 1,179.602 m floor deducts both 150 m limits,
both 0.9 m lateral allowances and a 2 m margin from the donor range.
At release, the live full travel and brake bounds gave 1,218.122 m
remaining joint separation. The per-ship terminal advances were
bounded at 135.939 and 129.341 m.

Both native cockpits were stationary and confirmed 2,366 shield and
3,600 hull in the same running window before the approach. Each
reviewed stock HUD selected the other ship. Both trigger workers
completed the one stock Bolt hold with 638.843 ms of measured overlap.
Seven native samples per cockpit enclosed the trigger with a maximum
123.550 ms capture gap. BBS moved at 46.258–63.344 m/s and translated
40.679 m across that interval. EST moved at 44.154–60.944 m/s and
translated 38.830 m. The witnessed separation was 1,327.124–1,406.632 m.
Both native braking audits passed with at least three new near-zero
samples apiece and no continuity guard failure. Terminal advances
were 121.800 m for BBS and 116.624 m for EST. The independent final
reads showed exactly 0 m/s, 1,244.971 m apart.

| Attacker → recipient | Trigger to first readable native impact | First readable impact to preview callback | Trigger to preview callback | Preview staged to local UDP write | Local UDP write to preview callback | Trigger to first confirmed loss | Trigger to full confirmed loss |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BBS-493 → EST-929 | 676.653 ms | 73.604 ms | 750.257 ms | 12.135 ms | 3.732 ms | 1,490.914 ms | 3,396.198 ms |
| EST-929 → BBS-493 | 857.848 ms | 760.204 ms | 1,618.052 ms | 12.003 ms | 13.479 ms | 2,472.289 ms | 4,260.626 ms |

The table uses the shared Bazzite monotonic clock and the completed
stock key-down. The log observer polled every 20 ms. BBS's initial
TCP write preceded the log observer by 15.789 ms. The two initial
client writes occurred 224.229 ms apart. The Lua callbacks reported
a 2,340 shield preview for each recipient and hid it for authoritative
health after 732.251 ms on EST and 844.861 ms on BBS. The independent
native own-shield readbacks confirmed the first losses respectively
740.657 and 854.237 ms after those callbacks.

EST received order 1 and orders 3–32 (31 unique confirmed hits).
BBS received order 2 and orders 33–51 (20 unique confirmed hits).
Each hit took 26 shield. The full loss confirmed 1,560 shield on
EST and 1,846 on BBS, each with 3,600 hull. BBS's conditional
sequence 162 was interposed between its direct receipt and its
30-hit tail on the same socket. It wrote 0.140 ms after the direct
reply, returned a decoded null 110.407 ms after its write, and the
tail wrote 0.167 ms later. The request itself opted out of damage
subscription. EST had no intervening health read and wrote the
19-hit tail 0.194 ms after its direct reply on its existing socket.

The timed damage screenshot helper missed its 20 s capture window.
Both later PNGs show a 100% label in the selected remote target pane.
The own-shield HUD provides no readable numeric value in those
captures. Their file completion times were about 33.5 s after key-down,
29–30 s after the target's full loss. When the BBS image finished,
the EST player's own full-health reply had already arrived 67 ms
earlier and its native read confirmed full shield 50 ms later.
When the EST image finished, the nearest BBS own readings bracketed
it at 2,265.593 shield 4.523 s before, and full 2,366 shield
1.417 s after. Both ships had intermediate higher readings after the
loss. The BBS image still shows a rounded 1.5 km, while actual stopped
separation was 1.245 km. The actual frame presentation times were
unmeasured. These late target-pane frames leave rendered shield
depletion unverified.

Both pilots returned to the stock Start Menu (EST first) and used
Exit to Desktop. Each scoped client was inactive with exit status
zero and an empty owned process group.

On Fedora's clock the initial frames arrived 256.133 ms apart and
took separate native operations. The two preview first writes to the
local TLS relay occurred 2.318 ms and 629.815 ms after their respective
frames arrived. Order 2 waited 520.816 ms before its operation started.
The tail frames took 1,713.331 ms and 1,777.351 ms from arrival to
confirmation, including queue waits of 850.585 and 966.975 ms. Four
independent damage pushes completed relay writes. The session's
health-read counters recorded 291 unchanged, 62 confirmed and four
unavailable, including three deadline exceedances and one operation
that did not start. Zero reads were recorded as preempted. The
provider trace lacks a per-query reason for BBS's conditional null.

The provider's final paused 17,614,738 byte save was
`checkpoint-91ea0b596bae4c9389fda48aaf0cab93` with marker
`07eb9bfbfca5a37871e8cd8922cec632` and SHA-256
`1c36eedef97c3c6b05eeb937a70dfc622619ae200aa4a043c02dfec0eab2dd8d`.
The independent save verification resolved both stopped ships in
Black Hole Sun V. Their saved positions differed from accepted
positions by 0.063456 m for BBS and 0.000080 m for EST. The save
recorded both new reciprocal last attackers against the original
donor. The provider and its scoped display exited and the private
listener closed.

Private Bazzite evidence is under
`.local/bazzite-dual-moving-bolt.MswHmWn9/checkout/.local/pilots/`
and Fedora evidence is under `.local/fedora-both-moving-pvp-d077668d.Xbzg7F7l/`.

| Evidence | SHA-256 |
| --- | --- |
| `verified-moving-window.json` | `a318adfd920cb6c5cb592c755308f8677caf1f64264d01a888b0469a0b3ee952` |
| `pre-fire.json` | `180211ae95aad31c4de298961f78e44919e656062a4b52e85199f0e048614db4` |
| `protected-preview-result.json` | `479461ddf2ed28cd1b9b69d7dcf84b9160fa32015667ddb942dafa8c0e770de1` |
| `dual-trigger-timing.json` | `02fb5e78faa4b7e7c61471c9d0877b70b9c0bd86a7df6674fb1cabfe16dee19a` |
| `ordering-final.json` | `3326d348376edfe3d878661b717c436fdb4684a7aec0ceabfd03091fb28829a1` |
| `owned-cleanup.txt` | `2427dc8a6f661aeff222d77e7cf0667a3ec522e71eb49971a8fa4f29347665f9` |
| `confirmed-provider-result.json` | `419bbf8f526cab7b5378cb66eb345ea66921d983bb3c2bdfd4c6c70a4cc849a6` |
| `verified-save.json` | `77681b4ffcab958fa75b8b7feb6ab29be1bee46a4cc512800ff1c785389a3de1` |

## Previewing a queued reciprocal hit during native damage

A single GPU-free Fedora GOG X4 9.00 (611726) provider ran
`5b2d16c6` with twelve llvmpipe workers and stock FSR performance.
The world was a fresh copy of the same cold-valid `4835841…` donor.
Two authenticated scripted peers reserved BBS and EST in window 3,
verified their marked downloads, and subscribed to actual native health
with shield previews enabled. Both started at 2366 shield and 3600 hull.
Each peer sent only the confirmed 26-point direct report from the
previous two-moving-cockpit encounter. The script omitted both tails.
The two first writes on the scripted peers' clock were 256.448 ms apart.

BBS received the order 2 provisional update 61.462 ms after EST sent
its report and 939.073 ms before BBS received the earlier order 1
authoritative receipt. EST received the order 1 provisional update
256.658 ms after BBS sent its report. Each victim received one
independent native health push with its matching damage order and
2340 shield, 3600 hull. Those updates followed the previews by
1874.192 ms for BBS and 1000.446 ms for EST. The peers submitted
each input once and received the two confirmed orders without a
duplicate. This test measured server and scripted client behavior.
Both pilot peers ran headlessly without X4 clients.

Fedora received the two authenticated reports **216.068 ms apart**.
All values below are milliseconds from receipt of that order's frame,
using only Fedora's monotonic clock.

| Order | Preview first byte to TLS relay | Native operation start | Native gun dispatch | Last native read | Confirmation |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 7.929 | 0.091 | 714.822 | 1151.138 | 1155.323 |
| 2 | 0.205 | 1041.933 | 1406.409 | 1869.961 | 1873.830 |

The order 2 preview's first byte preceded order 1 native dispatch by
498.548 ms, order 1 confirmation by 939.050 ms, and its own native
operation start by 1041.728 ms. The provider completed both independent
native-readback writes to the relay, and the scripted peers validated
both pushes. The provider recorded two native callbacks with one hit each.

After both peers disconnected, the provider confirmed a fresh paused
save `checkpoint-77274793618f4265ad2a9e37ec9b2f85` (17,177,363 bytes,
SHA-256 `ce4caf0e5723c7a24ca786c5c69853f3277bb3626af9a579078ea9b18cdb6fdc`).
The saved marker, new reciprocal last attackers, and both saved
sector V positions were verified. BBS was 0.000375 m from its last
accepted position and EST matched exactly. The scoped provider exited
with code 0, and the private display and listener closed.

Private evidence is under `.local/fedora-queued-reciprocal-5b2d16c6.ribFCAKU/`.

| Evidence | SHA-256 |
| --- | --- |
| `scripted-result.json` | `b473c59a59ba5a15afce7a5f71d5430e2b19b72d5c0c3e070deaed98a49219b7` |
| `confirmed-provider-result.json` | `eba7765675cfd25107c64374b6f887bc235d309c670f33b4a76daff26385fe48` |
| `server-gun-dispatch.log` | `b9b37fc5d013a4e8dc4c25d5328c9738c81ce4bf8d1f528fc3aa58c71cefbba7` |
| `verified-save.json` | `f3e39504880bbe047f70019a8fb1626c4f19d204c96260bb783af5dcac186bf6` |
| `owned-teardown-proof.log` | `10ba0439d72bbb5494b4be6cb994c24bcd4ace3a8dec0fdfe4c3b91303a82620` |

## Cold recovery of the saved two-pilot firefight

A fresh Fedora GOG provider on `3cb30e4f` recovered the stopped world
from the preceding two-moving-pilot trial. The normal cold validator
accepted the original stopped provider evidence and its byte-identical
copy. Both checkpoint pointers named
`checkpoint-91ea0b596bae4c9389fda48aaf0cab93`. Its 17,614,738 byte
save matched compressed SHA-256
`1c36eedef97c3c6b05eeb937a70dfc622619ae200aa4a043c02dfec0eab2dd8d`
and embedded marker `07eb9bfbfca5a37871e8cd8922cec632`. The source
had exited paused with both owned client processes gone. Format 3
registry provenance matched the base-game content. Both Company
seats were marked available and operational in the archive.

The saved ships were player-owned Pulsar Vanguards in Black Hole
Sun V. The stop positions in metres were BBS-493 #1077
`(19948.967, 99995.297, 139.304)` and EST-929 #1078
`(19995.836, 99999.7188, 1383.448)`. The original game age was
1,476.976 s. Both newly saved reciprocal last attackers matched
the prior native fight, at game ages 1,347.229 s for the attack on
BBS and 1,346.301 s for the attack on EST. In that run, independent
live own-shield reads showed both ships recovered to 2,366 shield
before they left the world.

The separate GPU-free Fedora process read the original embedded
marker at game age 1,476.98 s and paused. Its normal 5,055-row
native registry inspection matched the archived snapshot before
the listener opened. The provider used twelve verified llvmpipe
workers and stock FSR Performance. The single Bazzite Steam
client saw both named roster choices and selected EST-929 through
the ordinary Multiplayer menu. The confirmed new offer was
`checkpoint-bd48b41d611246a286d903efaa5dcc37`, with SHA-256
`ccc0546196908decbc863bd995dc9652976e0a4385b2771229898078647a54af`.
The actual download and the temporary installed copy matched
those bytes during the join, and the same X4 process confirmed
the expected embedded marker. The temporary installed copy was
removed by ordinary menu cleanup.

The first acknowledged native sample was EST #1078 sequence 3 in
the original registry epoch, a fresh seat generation and running
window 1. Its source game age was 1,477.254 s. Its position
`(19995.8359375, 99999.71875, 1383.447998046875)` exactly matched
the prior accepted stationary position and was 0.000080 m from
the source archive's coordinates. The client acknowledged 283
native positions and 282 native velocity samples. All verified
velocities were zero, and all 283 positions stayed within
0.000080 m of the source archive.

The first native cockpit preparation independently read 2,366
shield and 3,600 hull. The server reply and the native value
after preparation both matched. All six own-health confirmations
during the cold return carried those values. This continues the
recovered shield state observed before the original exit.
EST used neither the helm nor the guns. The stock Exit to Start
Menu and Exit to Desktop succeeded. The private Bazzite process
group was empty and its scoped unit exited with status zero.

Fedora published a verified paused successor,
`checkpoint-91c82ab53faa45529990dead54f635ff`, with SHA-256
`0e1035ae4837553cff91084d67979a040e1f19d151c77cb082ee22b92fdccf16`.
The native save verifier found both serialized sector positions
identical to the source, with one admission, six confirmed health
reads and zero damage operations. The source save and its original
supervisor result kept their hashes. The Fedora process and private
display closed, and no scoped listener remained.

Private Bazzite evidence is under
`.local/bazzite-pvp-cold-return.aWkValzi/` and Fedora evidence is
under `.local/fedora-est-cold-91ea0b59.yFh7VQqT/`.

| Evidence | SHA-256 |
| --- | --- |
| `original-world-verification.json` | `50607abda712c883a1c6227d8b694cb3dab0354b9941f933356a3a7972b38ae9` |
| `est-native-return.json` | `10c4e0a3a36142997caa18b70ef8ef0ae668a67c35a4b0675a6af4073134314d` |
| Bazzite stock client `result.json` | `37aecd40607431a488c3038fa00139f724b0236bbfb995b084b202072a4e8c0e` |
| `stock-source-proof.json` | `d2452c123a33b6598e0522ed1cd57edd8c934f86ef97e20c09cf879cf65c9081` |
| `native-startup-proof.json` | `8807ded1dded125b47fbe98b4035f97367a01f3080d6d12d724b8af6a367a7a3` |
| `verified-terminal.json` | `572087cf8ab7634d05bb7e85b6cdcc17a47a5c705294eae4d1197bfd53707e53` |

## 4K preview pixels in a two-moving-pilot Bolt exchange

The Fedora GOG provider and both ordinary Bazzite Steam menu
clients ran `646ace0b`, which includes the queued reciprocal
preview change. Fedora used twelve verified llvmpipe workers and
stock FSR Performance. The private Bazzite displays remained
3840 × 2160 at 60 Hz and scale 1. The test used another protected
copy of the same original donor, SHA-256
`ccf81d91cfbd348cb9d517e46867307b627dc51f280ea64d5bdd693f3c110a81`.
BBS and EST downloaded and installed the exact marked first and
late offers. The late offer `checkpoint-48e46ce780a645eda01fc35d46782097`
had SHA-256 `66c97940e24981e82a7b16daf1fe91c03e27c60a586aa47a022ef5236200a650`.
The late save confirmed the same starting poses 1,483.402 m
apart and the nearest of 233 other comparable object centers
3,323.798 m and 3,000.000 m from the two surveyed 160 m segments.
Both current stock HUDs showed the opposite ship locked. Both
native own-shield/hull baselines were 2,366/3,600.

Both pilots completed one normal stock hold, with 638.794 ms of
measured overlap. During the enclosing native samples, BBS moved
at 43.185–60.113 m/s and translated 37.210 m. EST moved at
46.941–65.531 m/s and translated 41.285 m. The longest capture
gap was 119.900 ms and the minimum witnessed separation was
1,328.960 m. The pre-release joint projection allowed for both
full braking budgets and left 1,217.489 m of separation against
the 1,179.602 m floor. Both braking audits passed with fresh
native ACKs and then independent exact zero velocity. At the end
of the brake audit BBS had advanced 115.633 m and EST 122.865 m.

Both armed X4 clients logged 54 stock primary Bolt Mk2 launch
notifications (batches of 6 and 48 per pilot). That cue validates
the native controlled actor, its operational primary mount and
the Bolt projectile identity. The launch notification has no
collision result. BBS produced the direct target-1078 anchor
and a validated attached-component observation covering 21
shield debits, including the 20-hit tail. The provider confirmed
all 21 orders. EST registered no eligible source contact, burst
anchor, component witness or damage submission. BBS's 52
independent native own-health confirmations showed no decrease.
These observations leave actual EST projectile misses and
contacts filtered or missed by the source witness indistinguishable.
There is no per-projectile occlusion or collision evidence.
The second reciprocal singleton never reached the provider,
so the changed queued preview path has no live timing result
from this run. The trial ended after that one hold.

EST's target stayed visible and kept moving across the expected impact
interval. At +0.457 and +0.962 s after key-down, EST's native HUD reader
placed BBS 12.528 and 13.529 m behind its interpolated sender position
along the line of sight. The transverse offsets were 0.036 and 0.034 m.
In the earlier run where EST hit BBS, the +0.814 s sample differed by
11.468 m along the line of sight and 0.025 m across it. Both comparisons
use the two Bazzite cockpits' common monotonic clock. The estimates use
neighboring native pilot samples and the actual observed target pose.
The new readings are consistent with a moving target tracking its lane.
They do not locate the flight path of any individual projectile.

On the shared Bazzite monotonic clock BBS's first eligible
contact became readable 873.965 ms after its stock key-down.
The first socket write was 6.396 ms earlier than that log poll.
On EST, the received preview took 8.180 ms from staging to the
owned UDP write and 7.238 ms from that write to the Lua view
callback. The callback was 961.149 ms after BBS key-down.
EST's independent own-shield read confirmed 2,340 at 1,804.474 ms
and the full 546-point loss to 1,820 at 2,654.632 ms.
Hull remained 3,600. BBS wrote its 20-hit tail 0.180 ms after
its direct receipt on the same socket, with no intervening
health query.

Two passive window readers were ready before the throttle keys.
Each read two fixed crops at 8 Hz and recorded 72 acquisitions
per region. The BBS stock arc and preview region had 72 and 66
distinct pixel buffers. EST had 69 and 63, respectively. All
other reads repeated the preceding buffer in their region.
The timestamps bracket X11 image acquisition. PNG encoding ran
offline and the observation records no actual frame presentation
times.

EST's actual 4K provisional region contained **Predicted shield
2340 / 2366** in seven consecutive acquired frames. Their
request-to-reply intervals spanned 1,046.857–1,796.474 ms after
BBS key-down. The first three acquisitions showed the label alone and the next
four also showed the blue bar. The seven had three distinct entire
crop buffers. The preceding acquisition at 921.297–921.588 ms
contained no label and the following one at 1,920.977–1,928.364 ms
was clear, consistent with the view's hide callback at 1,797.740 ms.
No provisional widget was observed for BBS.

The archived EST stock shield arc was still bright in the
pre-trigger interval (−85.811 to −85.595 ms) and while the preview
was visible (1,164.191–1,164.417 ms). Four fixed right-edge blue
channel samples were 255 in both frames. Following the independent
1,820 read, the interval 2,789.196–2,795.027 ms showed the shorter
bright arc with blue values 153, 155, 155 and 153 at the same
positions. The selected values repeated across five consecutive
acquisitions while the gauges stayed on screen. The stock arc
is a qualitative own-ship display. The provisional widget is a
separate numeric view. The experiment identifies both in the
recipient's active cockpit.

Both stock clients returned to the Start Menu and exited to
Desktop. Both scopes ended inactive with exit status zero and
empty owned process groups.

Fedora recorded 5.895 ms from order 1 ingress to the first
local preview-relay write. Its native dispatch started at
74.682 ms, the last native read was at 708.750 ms and final
confirmation was at 711.433 ms. The 20-hit tail took
880.654 ms from ingress to confirmation. Both independent
damage pushes completed relay writes.

The verified paused successor was
`checkpoint-87472e62f47b4445811289f360151628`, with SHA-256
`8fc557cfcadd9d5cf4ba2c4be146d3689b0a4f2d046a9a471ae23e46c8c1036f`
and embedded marker `96eb7f2022e7e0de43594d646ebf1e1f`.
The native save independently showed BBS as EST's new last
attacker. BBS's last-attacker fields matched the donor. The
saved positions differed from accepted stops by 0.000657 m
for BBS and 0.779986 m for EST. The original source was preserved.
The Fedora process and private display closed and the scoped
listener was absent.

Private Bazzite evidence is under
`.local/bazzite-dual-queued-preview-646ace0b.WJUwOB2H/` and Fedora
evidence is under `.local/fedora-both-moving-preview-646ace0b.Qea3B5cj/`.

| Evidence | SHA-256 |
| --- | --- |
| `verified-moving-window.json` | `c5292e0f539dd8eea453926f6c4d7b1f8b4be5438d19fe9e1d0f627884f74e0d` |
| `protected-preview-result.json` | `d73216bf9a088a77b5eb65fe4c1f7ede28095ce99938d878329e52aae9a65856` |
| `pixel-analysis.json` | `049498ec0a15302e9298ce9f0baae1e6b2b19967e82c2f8e83943af2bc3b434a` |
| `preview-contact-sheet.png` | `b4da7578fcd471337e379cd011322a888f7a58a2776259d8fa3359e63d012719` |
| `1078-region0-final_native_loss.png` | `790db5517724e80fe95f85bee161be5312068ef3042d7a929f8787c0d39501f4` |
| BBS raw-crop `timeline.json` | `1d6f4e1d0f9facc456c7a0e6c9a897a5af540daab970a5f1a4a50f5351a08086` |
| EST raw-crop `timeline.json` | `9bec91fba9f13bc6ff826aae56b5ff93276c697cbdf6bc7ea6888ba20139f763` |
| `confirmed-provider-result.json` | `a3b53b8169df8ba9938551a92117efc982137911e96ee28a5650a22562b63396` |
| `verified-save.json` | `9d9528801b2e6371e5a9e6bd8ca9b8ba96ab28e7e0d1736b739f6d37c4789734` |

## Shooter-local contact witness at `9fd14aa2`

The private trial used a single Fedora GOG provider with 12 verified
llvmpipe workers and FSR Performance. The two ordinary Bazzite Steam
cockpits used separate 3840 × 2160 private Xwayland outputs and the
same protected BBS and EST donor. The immutable source was
`checkpoint-4835841efe954b57afca3cdce6b97f92`, SHA-256
`ccf81d91cfbd348cb9d517e46867307b627dc51f280ea64d5bdd693f3c110a81`.

The initial BBS download and installed bytes matched the first
confirmed offer. X4 inspected the 5,055-row registry, assigned
BBS #1077 and armed the stock gun observer. The next update emitted
`AUTH_DOWNLOAD_LOAD ERROR`. The client produced zero native
motion acknowledgments and zero health readbacks. No controls
were actuated and EST did not join then. BBS returned through the
stock menus and exited with status zero. Its recorded X4,
Xwayland and launcher PIDs were gone and the cgroup was absent.

Fedora confirmed an ordinary post-refusal successor
`checkpoint-d18237cb93ae4f488e6b47750ce81f9d`, SHA-256
`f91b242dc1af72666ff44c97cf47644fe089555cfce074709dba1e201b106b90`.
Both saved positions and the native attacker, shield and hull
fields matched the first offer. The provider recorded zero gun
dispatches. The generic Lua fault did not record its exception.
The private witness's unguarded FFI file poll was the suspect.
The revised observer used the existing mod-local UDP library over
two random, nonce-bound loopback endpoints and isolated diagnostic
errors from the stock update. The actual packaged Lua library and
the local broker passed a two-peer offline timing check. There
was no change to the pinned product files or Fedora provider.
Repaired BBS installed the confirmed successor's exact bytes.
Its native window 3 acknowledged the original position at rest
and independently confirmed shield 2,366 and hull 3,600, revision 0.

The controller retained the original motion and brake bounds.
It required each actual selected-target MD baseline within 1.5 s
of the arm command before either stock throttle could begin. Both
stock fire workers also had to start within five seconds of the
same arm command. The source protocol and native event filters
remained in use.

EST's separate late download and installed file matched Fedora's
`checkpoint-3fac03f91d7b41278b42d00e619d80c6`, SHA-256
`f05bd1b5a716b4eb304535c60a99cee14ec9b216a38acd72d9354680dce0f259`.
The late save gave 1,483.402 m initial separation and the nearest
other saved ship centres along the two 160 m survey segments
were 3,323.798 m and 3,000 m away. Both real pilots had native
window 5 ACKs at their original coordinates, at rest and with
neutral 2,366 shield / 3,600 hull revision 0. The private Cage
screencopy interface produced current reciprocal stock target
HUDs when BBS's X11 image repeatedly returned the same old frame.
The normal motion and aim checks remained in force.

The exact BBS and EST shooter-local target baselines became
readable 66.968 and 127.264 ms after the common arm command.
Both reported shield 2,366 / hull 3,600 and zero eligible reports
before either throttle. The stock key-down confirmations followed
the arm by 2,181.816 and 2,181.795 ms. The nominal 0.65 s
pulse held both keys concurrently for at least 634.936 ms.
Native velocity samples bracketing the hold ranged from 45.26
to 65.34 m/s for BBS and 46.12 to 63.85 m/s for EST. The
predicted minimum separation including both brakes was
1,216.596 m against the original joint floor of 1,179.602 m.
Both native stop guards passed, and both ships had zero velocity
on their final accepted movement sample.

| Shooter to target | Aggregate stock shots | Shooter-local 26-point shield debits | Confirmed authority orders | Recipient own shield after damage |
| --- | ---: | ---: | --- | ---: |
| BBS #1077 to EST #1078 | 54 | 18 | 1 and 3–19 | 1,898 |
| EST #1078 to BBS #1077 | 54 | 23 | 2 and 20–41 | 1,768 |

The selected, bound target actor was constant per witness.
Every shield debit identified the local shooter and exact target
and stepped by 26. The independently observed first raw
shooter event in each direction named a Bolt Mk2 weapon on the
shooter's ship. BBS produced three raw shooter-contact rows
and EST one. The stock burst inferred the tail from the native
debits, with one direct plus 17 or 22 tail reports. Both post
samples completed with contiguous witness ordinals well under
the row cap and matched the authoritative loss. All 41 orders
were unique and confirmed, and every recipient own-hull
readback remained 3,600. Later ordinary reads before exit
showed neutral full shields again.

On the shared Bazzite monotonic clock the first validated stock
fired log was readable 33.313 ms after BBS key-down and 33.402 ms
after EST key-down. The first raw shooter event, matching debit
and first stock direct each became readable within the same log
poll at 856.694 ms and 856.879 ms, respectively. These are log
observation times. The stock projectile anchor is preserved,
while the native event interface provides no common per-round
ID to account for every fired round. This run establishes a
reciprocal match among the local debits, production reports and
authority. The cause of the earlier run's absent reverse
direction remains unknown.

The recipient Lua view reported provisional shield 2,340 at
949.361 ms after BBS key-down and 961.137 ms after EST key-down.
Staging to owned local UDP was 10.054 and 16.086 ms.
Independent recipient native readback confirmed the first loss
at about 2,171 ms in both directions. The full loss was confirmed
at 3,034.536 ms for EST and 3,973.188 ms for BBS. The timings
refer to the view callback and native readback. The trial retained
no near-shot pixel series.

Both pilots returned to the Start Menu and exited to Desktop in
EST, then BBS order. Their observed owned scopes ended inactive
with PID zero, exit status zero and empty process groups. The
local diagnostic broker had already closed both sockets.

Fedora paired orders 1 and 2 as a single native operation. The
first preview writes followed their respective ingress by 3.281
and 3.006 ms. Native dispatch followed the first ingress by
448.186 ms and confirmation by 978.132 ms. The two tails settled
895.367 and 1,895.861 ms after their own ingress. The second tail
spent 999.942 ms waiting for its operation to start. Four
independent native damage pushes completed relay writes. The
queued reciprocal singleton preview branch remains untested in
this native run.

The independent log observer on Bazzite saw each completed burst
329.15 ms (BBS) and 349.55 ms (EST) before its direct-hit receipt.
After the receipt, the sender started writing the tail within 0.23 ms
in both cases. On Fedora the 17-hit and 22-hit requests arrived
0.163 ms apart. Both were already present when the first tail's
native operation started, 0.307 ms after the first arrival. This
distinguishes time spent waiting for the direct receipt on each client
from the later one-second wait for X4 on the server. It gives a
recorded case for testing reciprocal tails in a single native update
without delaying either request to gather a larger batch.

The final paused save was
`checkpoint-9500c015c6b44614a08527b2042934e1`, with SHA-256
`91d54133b8cb9b253edac0f8183ed2f1804e3dfd087c39938fd47bc7ff1f50f7`
and embedded marker `04822adf394682975c3dfbd8dd5dbe49`. An
independent parser of the 17,828,831-byte save found new
reciprocal last-attacker records. The ordinary pose comparison
left BBS unknown because it had been admitted twice. An
independent sector-frame comparison against the final native
ACKs gave errors of 0.343714 m for BBS #3323 and 0.000438 m for
EST #2083, both in Black Hole Sun V. The donor hash was preserved.
The provider scope and owned private display ended cleanly with
zero owned processes and zero listeners.

Private evidence is under
`.local/bazzite-bolt-contact-9fd14aa2.ZZ9XeFbt/` for the
setup refusal, `.local/bazzite-bolt-contact-udp-9fd14aa2.iApJuR1p/`
for the exchange, and `.local/fedora-local-contact-9fd14aa2.0g7QBZSh/`
for Fedora. The revalidated native evidence manifest is
`native-contact-evidence.sha256`, SHA-256
`b971b598d4cb38972c3cfe7758cc50132c0e4bc845a0e3e0f3e1b137579fe2b2`.
The private Fedora result retains the same-clock dispatch and
relay timestamps, save verification and independent pose comparison.

## Follow-up shield preview, 14 December 2026

The opt-in two-pilot preview can now show a pending group of 1–32
follow-up debits. A capable cockpit requests `shield_burst_preview`
along with direct previews. An older client gets its original frames.
An older server can decline the extra option without disabling direct
previews. Only the passive estimate changes. The native health writer
still consumes confirmed updates exclusively.

The base is a pushed independent X4 read for this target and pilot
pair. It already includes the direct hit. The provider sends the base
revision, the final reserved order and the actual group count. Orders
belonging to the other target never enter the arithmetic. The observer
waits for the matching local readback without extending the deadline.
It drops the estimate on a newer update, loss of subscription, expiry
or a result that could exhaust the shield.

The pinned TLS test with simulated engine replies took a provisional
direct result of 74, reconciled it to 80, displayed 28 for two pending
debits and reconciled to 31. Other checks covered 32 plus one, duplicate
requests, refusal and serial fallback, downgrade, and delayed local
confirmation. These are transport, bridge and Lua tests. They do not
measure native cockpit latency. The shooter still waits for the direct
receipt before sending the tail.

## Two moving Linux pilots at `81d56d05`, 14 December 2026

The Fedora GOG server applied orders 1 and 2 independently and then
groups 3–25 and 26–50. Four independent health updates were delivered.
Both pilots saw their own confirmed shield fall from 2,366. Each hull
remained at 3,600. Times below are seconds after the other pilot's
key-down on the shared Bazzite clock.

| Victim | Local contact at shooter | First confirmed loss | Tail received | Final confirmed loss | Shield |
| --- | ---: | ---: | ---: | ---: | ---: |
| EST | 0.877 | 1.518 | 2.363 | 3.304 | 1,742 |
| BBS | 0.877 | 2.499 | 3.257 | 4.417 | 1,690 |

Neither pilot saw a provisional estimate. The provider did not send
a direct preview. It wrote both group previews before native settlement.
Both clients decoded them and declined them at the bridge. Neither Lua
callbacks nor 120 HUD crops per seat at 12 Hz showed the estimate.
The private observation broker had restarted before the exchange. Both
pilots provided fresh authenticated readiness after that restart.

At group dispatch the health subscriptions were 7.819 and 7.280 s old.
The respective first damage readbacks had just been confirmed locally
0.845 and 0.758 s before receipt of the preview. Simulating those
intervals reproduced both refusals under the original five-second
refresh check. The revised bridge ages the exact pushed base separately,
using the transport-adjusted deadline. It still schedules the ordinary
full read and never extends an expired update or a preview. Both timing
cases pass offline. This change awaits a native run. It does not fix a
missing first preview or accelerate X4's damage operations.

The marked checkpoint `c0ddfd0a` contained both new last-attacker
records. The saved position errors were 0.664 mm for EST and 0.790 mm
for BBS. Both clients exited with status zero and recorded session
check errors during deliberate departure. The server and owned private
services stopped. Private evidence is under
`.local/fedora-bolt-burst-81d56d05.1hhrAYFw/` and
`.local/bazzite-bolt-burst-81d56d05.ayho1dkh/checkout/.local/pilots/`.

### Keeping the first preview eligible (offline, 14 December)

The opt-in client requests a full read one regular poll before the
five-second preview base expires. A slow response no longer postpones
that deadline. Expired samples still cannot drive the display.

With two idle simulated clients and one serialized 880 ms read, 54 of
220 polls requested a full read over 110 seconds, up from 36. The
fraction of time with a fresh base rose from 68.7% to 100%. At 1.65 s
per read it rose from 50.3% to 72.1%. Renewing two polls early instead
expired 33 reads in the slower model. These are synthetic timing
estimates. More frequent reads may compete with movement and damage
in X4. The trial stays off by default. All 74 focused checks passed.

## Braking before the exchange, 14 December 2026

The Fedora GOG server and both Bazzite cockpits at `25b83b25` used the
same donor and launch options as `81d56d05`. Full health confirmation
intervals in the shared window before any damage fell from medians of
6.168 and 6.208 s (25 intervals each) to 4.053 and 4.110 s (13 each).
The longest new interval was 4.477 s. These measure completed reads,
not the period for which a base could safely drive a preview.

Both clients started approaching. A test guard stopped the exchange
before firing. At the abort BBS sample 1058 was about 403 ms old, over
the 400 ms limit. The clients recorded gaps of 350 and 348 ms between
successive received acknowledgments. The corresponding source captures
were 118 and 119 ms apart. The delay has not been localized. No combat
operation was issued. This run cannot validate visible estimates.

While the ships braked, the provider exited with a 9.768 m disagreement
between EST's position readers. The MD point matched verified sample 395
and the UI point matched attempted sample 440. The failed operation
was not recorded. Both final positions reached the provider but there
was no departure save. Both pointers still selected the verified join
checkpoint `edd28f87`, 20.919 and 21.826 m from the respective endpoints.
Both clients logged participant-poll errors before returning to title.
All owned processes and listeners stopped.

The UDP regression reproduces the failure with those coordinates during
same-sector write verification. If the identified ship's MD read matches
the original position and the subsequent UI read matches the disjoint
destination, the server discards both and requests a new read within the
original four-second deadline. It dispatches no second move. A fresh
matching pair is required. Reversed reads, other coordinates, changed
identities and transfers still fail. The next receipt failure will record
the active stage. The verification hypothesis awaits native evidence.

Private evidence is under `.local/fedora-bolt-burst-25b83b25.GabYSR8v/`
and `.local/bazzite-bolt-burst-25b83b25.QO0yLYHD/checkout/.local/pilots/`.

## Two visible shield estimates per cockpit, 14 December 2026

The `e4246c73` Fedora GOG provider used the motion wake during pending
pose reads. Both native Steam pilots on Bazzite still used the ordinary
timed menu loop. The 634 ms overlap in stock inputs produced 44 confirmed
hits. X4 settled orders 1 and 2 together, followed by 3–25 and 26–44.
The four independent pushes matched the four visible estimates. Each
pilot's hull stayed at 3,600. The trial draws a separate predicted value.
Only confirmation updates the actual ship.

Times are seconds from the other pilot's confirmed key-down. Image times
bracket the first legible capture at 12 Hz, not the exact first display
frame. Native times are readback confirmations on the same host clock.

| Victim | First estimate | First native | Final estimate | Final native | Shield |
| --- | ---: | ---: | ---: | ---: | ---: |
| BBS | 1.063–1.080 | 1.857 | 2.813–2.831 | 3.563 | 2,366 → 2,340 → 1,846 |
| EST | 1.064–1.072 | 1.847 | 1.980–1.994 | 2.719 | 2,366 → 2,340 → 1,742 |

The last group waited 911 ms to start. Its first preview byte went
out 917 ms after provider ingress. MD dispatch to independent readback
took 436–451 ms per operation. The provider reported 2,650 early polls.
The full service used 7.506 logical CPUs over a 33.71 s interval on
12 software-rendering workers. This does not size a four-player host.

**The moving test failed during braking.** On BBS the previous capture
was 467.0 and 464.5 ms old when the next acknowledgments were observed.
The unchanged ceiling was 400 ms. Both pilots then reached zero speed.
The observer timestamps follow the menu poll and do not locate the
network arrival. Both launchers exited with status zero and recorded
session-check errors on return to title. All owned services closed.

The marked departure save `17c6c08b` passed the registry check and
retained both new attacker records. BBS differed from its accepted
endpoint by 0.000326 m. EST differed by 0.999751 m, just within 1 m.
No split verification retry occurred. Private evidence is in
`.local/fedora-bolt-burst-e4246c73.Apb0uNYD/` and
`.local/bazzite-bolt-burst-e4246c73.NRU2m0qJ/checkout/.local/pilots/pixel-evidence/`.

### Isolating client wake latency

A loopback replay paced synthetic UDP poses using the acknowledged
capture times from the twelve seconds around the exchange. It used the
real menu poll, reconnecting motion client and local service. A worker
polled the service every millisecond. There was no X4, TLS or WAN.
Across the two 97- and 96-sample schedules, enabling both remote and
native motion wake reduced the 95th percentile from 198.27 and 196.63 ms
to 2.26 and 2.22 ms. Client thread CPU time rose from about 13 to 21 ms
per schedule. One interval exceeded 400 ms in the ordinary loop and
none did in the wake loop. This does not establish a native result.
The replay and output are in `.local/validation-14dec/client-loop.*`.

### A waiting reciprocal group (offline)

The 911 ms wait motivated a separate change after the recorded exchange.
With the two-pilot preview trial enabled, the server can reserve the
next consecutive orders for an opposing shield group and notify the
victim while X4 processes the first group. This requires a current
independently confirmed shield base, the same pair and anchor, one
contiguous set of hits and a strictly positive remaining shield. X4
still executes the groups in order. A proven zero-write refusal
preserves the reserved orders for serial retries. Loss of the pair
blocks the remaining hits. The 161 focused checks passed, including
duplicate reports and revocation during fallback. Timing in game
remains unmeasured.

## Braking with both client wake options, 14 December 2026

Both LAN runs used the same donor and revision `e4246c73`, one Fedora
GOG server with provider motion wake and two scripted Bazzite X4
clients. The comparison added `--trial-motion-wake` and
`--trial-native-motion-wake` to both clients together. The later
reciprocal group change in `92a56b3f` was absent from both runs.

| Pilot | Capture to observed ACK p95, control → comparison | Oldest held capture, control → comparison |
| --- | ---: | ---: |
| BBS | 231.1 → 23.8 ms | 467.0 → 152.2 ms |
| EST | 235.9 → 22.8 ms | 394.5 → 150.7 ms |

The comparison passed the unchanged 400 ms braking check. Each pilot
had 45 samples across the approach and brake interval. Observation
follows the local poll. Held age measures the previous capture just
before the next observation or phase end. These figures cannot tell
us the Internet latency or how smooth the other ship looked. A single
pair of runs leaves the two client options' individual effects open.

The fire inputs overlapped for 635 ms. All 54 damage receipts matched
four server operations in order (1, 2, 3–29, 30–54). Both hulls stayed
at 3,600. The table uses seconds after the other pilot's key-down with
the same image and native readback timing as above.

| Victim | First estimate | First native | Final estimate | Final native | Shield |
| --- | ---: | ---: | ---: | ---: | ---: |
| BBS | 1.142–1.174 | 2.581 | 3.809–3.830 | 4.502 | 2,366 → 2,340 → 1,690 |
| EST | 1.141–1.174 | 1.671 | declined | 3.609 | 2,366 → 2,340 → 1,638 |

The provider sent all four estimates. EST decoded order 29 at +2.623 s
with 1.945 s left. The client bridge declined it before display. The
last two groups waited 891 and 1,045 ms to start. The service used
7.57 logical CPUs over a 44.33 s interval with 12 software rendering
workers. There were 3,456 early polls and no split verification retry.

Both pilots stopped. The final BBS inspection (#1659) expired at
5.162 s. The previous verified write (#1654) already had the same
target. The marked departure checkpoint `5e7a1dbe` retained both
attacker records and passed registry checks. The saved endpoints
were 0.915164 m (BBS) and 0.000294 m (EST) from the last accepted
positions. Both launchers recorded a session check error on return
to title and exited with status zero. All owned services closed.

Private evidence is in `.local/fedora-bolt-wake-pair-e4246c73.TTx6RxKP/`
and `.local/bazzite-bolt-motion-wake-e4246c73.FlQFMQjz/checkout/.local/pilots/pixel-evidence/`.

### EST shield renewal replay (offline)

The trace records an empty full renewal (#49) on subscription #45.
The next independent damage update (order 1) reached the cockpit and
was confirmed 952 ms before the group. Replaying the recorded times
with synthetic samples, simulated receipts and 1.5 s remaining for
the direct update reproduced the decline. Omitting #49 allowed the
same group. The live client did not log its internal rejection reason.

The trial now retires the old group base on a clean empty renewal
while keeping the full read due. A newer damage update on the same
subscription can supply a new base. The replay produced the expected
1,638 preview while confirmed health stayed at 2,340. Interrupted,
invalid and expired reads remained blocked. A new live image of this
case is still required.

## One X4 update for two queued shield groups, 14 December 2026

The private provider trial `--trial-opposite-bursts` at `7e281931`
requires ordered hits, the two-pilot shield trial, paired shield salvos
and reciprocal directs. It only takes two complete, previously unseen
groups that are already queued and still match their direct hits.
Each group is limited to 32. Both shields must stay positive. Each hit
retains its own order, stock application and receipt. The provider
does not wait to fill the pair. A proven refusal before any write
returns the groups to their original order. An ambiguous result
blocks further writes.

### Native provider with two scripted pilots

The Fedora GOG server at `13e9df45` ran a disposable world. Two
programs sent recorded reports with synchronized transmission on
their established sessions. No X4 player clients ran. The server
issued exactly two native operations without fallback.

| Reports | Global orders | First arrival to X4 dispatch | First arrival to provider confirmation |
| --- | ---: | ---: | ---: |
| Two direct hits | 1–2 | 370.6 ms | 810.9 ms |
| 20 then 23 follow-ups | 3–45 | 322.6 ms | 794.6 ms |

The two follow-up frames arrived 0.152 ms apart. Both senders received
their own ordered receipts in 896–897 ms from first send. The two
independently read final states reached the victims after 998–1,003 ms.
This tests the already queued case. How often unscripted clients produce
eligible pairs and how soon real cockpits display those states remain open.

All 45 orders matched the recorded hits. X4 reported 2,340 on each
shield after the first pair and 1,820 for EST (order 22) and 1,742
for BBS (order 45) after the groups. Both hulls stayed at 3,600.
Four health pushes had native read times and matched the four
corresponding receipts. The provider stopped cleanly, paused and
saved checkpoint `4a5a48fe`. Both saved positions matched and both
ships recorded the other as last attacker.

**The extra poll failed.** The helper used a global change cursor
of 44 for EST, whose last change was 22. The provider returned 200
unchanged replies and recorded no native timeout. The helper timed
out waiting for a value and never obtained a second independent poll
for either ship. Its original failure is retained. A socket regression
now distinguishes this case from requesting a fresh unconditional
read. The additional poll has not been demonstrated in a new game run.

Private evidence, including the original result and a separate
receipt and push audit, is in `.local/fedora-scripted-opposite-13e9df45.wn85BicF/`.

### Two moving Linux cockpits, 14 December 2026

At `b3883b83`, two isolated native X4 clients on one Bazzite machine
joined the Fedora GOG server over the private LAN. Automated inputs
operated both cockpits. From waiting for the world to ship selection,
BBS-493 waited 116.9 s and EST-929 waited 122.8 s. Both clients
observed the expected load markers. The exact bytes X4 loaded remain
unverified.

The fire inputs overlapped for 634 ms. BBS moved 45.66 m and EST
37.97 m during the exchange. Both brake checks passed. Across 44
motion and braking samples per pilot in window 3, capture to locally
observed motion ACK took 26.0 ms at p95 and 27.2 ms maximum for BBS,
and 23.8 and 37.5 ms for EST. These motion times include local
polling. The trial covered LAN play only.

Fedora confirmed all 42 hits in two X4 operations without fallback.
Orders 1–2 were reciprocal direct hits. Orders 3–20 hit EST and
21–42 hit BBS in one paired follow-up. From the first incoming frame
of each pair, X4 dispatch took 330.4 and 364.7 ms respectively.
Provider confirmation took 778.4 and 873.3 ms from those same arrivals.

All times below are seconds after the **other pilot’s confirmed
key-down**. The first direct contact became readable at +0.866 s for
the hit on EST and +0.867 s for the hit on BBS. The first socket
writes occurred at +0.863 s and +0.913 s respectively. The image intervals
cover acquisition of the first frame showing each predicted shield
value at 12 Hz. Native times mark the victim’s confirmed X4 shield
readback. The captures establish visible prediction text only. They
do not establish when the stock HUD bar changed.

| Victim | Order | Predicted shield | First captured text | Health update received | Native readback |
| --- | ---: | ---: | ---: | ---: | ---: |
| EST | 1 | 2,340 | 1.064–1.082 | 1.832 | 1.899 |
| BBS | 2 | 2,340 | 1.063–1.082 | 1.833 | 1.890 |
| EST | 20 | 1,872 | 2.064–2.092 | 2.802 | 2.855 |
| BBS | 42 | 1,768 | 2.063–2.086 | 2.803 | 2.858 |

All four predictions matched the subsequent readings to the displayed
unit. Both hulls stayed at 3,600. The paused departure checkpoint
`efa8214f` recorded reciprocal last attackers. The saved positions
matched the final stationary ACKs within 0.000477 m for BBS (#2156)
and 0.000021 m for EST (#764).

Both launchers logged a `guard_participant` runtime error during
return to title. EST’s captured Multiplayer screen showed “Multiplayer
session ended.” Both clients and the provider exited with status zero.
No owned processes or provider listeners remained.

Private evidence is in `.local/fedora-bolt-opposite-b3883b83.5ubHiWwk/`
and `.local/bazzite-bolt-opposite-b3883b83.BNjfnFuW/checkout/.local/pilots/`.

#### Time spent on the Fedora host

The provider result and `server-gun-dispatch.log` use the same host's
monotonic clock. Matching both native serials and both hit counts gives
these consecutive intervals in milliseconds. Each row begins when
the first of the two reports reaches the combat service.

| Orders | Until operation starts | Until reservation | Until Lua dispatch | Until last X4 read | Until confirmation |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1–2 | 0.171 | 2.606 | 327.638 | 440.466 | 7.557 |
| 3–42 | 0.329 | 14.280 | 350.051 | 483.966 | 24.720 |

Reservation through final read consumed 98.7% and 95.5% of the
respective host intervals. The reservation timestamp precedes the
last assignment checks and local socket writes. This trace cannot
separate those costs from the wait for Lua. In the same run the
server advanced 0.9998 and 0.9999 game seconds per wall second over
the two measured running segments. In the 255 s between the last two
resource samples the service averaged 7.50 logical CPUs, including
0.19 for the Python provider process. That interval includes departure.
Near-real-time simulation does not establish a fast response to inputs.

For future timing runs, `--trial-damage-readback-time` also records
`native_send_started_s` and `native_send_returned_s` around all local
datagrams of a confirmed operation. The receiver can run before the
sender returns. Compare Lua dispatch against both timestamps. The
additional fields are optional and have no effect on receipt deadlines.

### Follow-up on the scripted terminal poll

The subsequent `955ed11a` GOG run used two scripted pilots. The
reciprocal direct pair and 43 follow-ups each used one X4 operation.
The extra unconditional health requests returned in 0.877 s for
BBS and 0.738 s for EST. Both matched the pushes and last receipts.
EST's final incoming order was 22 even though the world had reached
order 45. An unconditional request retrieved the value that an
unchanged conditional reply had omitted in the earlier run.

A separate exact-number audit rejected orders 42–45. Each shield
value was 0.00000095367431640625 points below the integer projection.
All 45 values matched when compared as 32-bit floats. The original
values remain in the evidence. Neither the provider nor client rounded
the results for this check. Private records are in
`.local/fedora-scripted-catalogue-955ed11a.dFwbSvyj/replay-result.json`.

## Position error during a pass, 15 December 2026

### What the last two moving cockpits measured

In the `b3883b83` exchange above, the pilots approached almost head-on.
Each cockpit logged only one target position during its own trigger hold.
At 345 ms BBS saw EST 9.02 m behind its estimated position. At 395 ms
EST saw BBS 9.68 m behind. The respective differences perpendicular to
the line of sight were 0.004 and 0.020 m. These are geometric estimates,
not measurements of aim accuracy. Both clients ran on the same host.
We matched the ship, generation, sector, sequence and capture time,
then interpolated both pilots' adjacent samples at the native observer
read time. The longest bracket for these two reads was 131 ms or less.
These sparse, nearly head-on measurements cannot show how a crossing
target would move on screen.

### Offline comparison with a side view

The Lua cockpit fixture replayed each pilot's recorded 3D flight against
a stationary observer 1,400 m to the side of the starting point. The
observer, network delays, display intervals and velocity acknowledgements
were synthetic. The table shows median distance perpendicular to this
new line of sight during the first 630 ms of the recorded trigger hold.
Each cell gives the results for the BBS and EST tracks, in metres at 60 Hz.
Both policies used the 125 ms arrival compensation trial.

| Modelled one-way delivery | Existing playback | With velocity lead |
| --- | ---: | ---: |
| 25 ms | 8.63 / 8.62 | 2.90 / 2.88 |
| 100 ms | 12.31 / 12.23 | 6.81 / 6.81 |
| 25–105 ms, repeating five-sample pattern | 8.76 / 8.82 | 3.33 / 3.32 |

Simply adding 125 ms of travel at all speeds raised the worst lateral
error on the two archived fast turns from 5.90 and 4.88 m to 17.91 and
17.44 m. We discarded that version. The bounded variant left the fast
turn metrics unchanged to three decimals above 1,000 m/s.

The Lua-only `trial_velocity_lead` option requires continuous native
playback, flight history, arrival compensation and no crossing adapter.
It uses two consecutive velocity reports up to 250 ms apart. At 80 m/s
it adds up to 10 m to the position being blended. The allowance decreases
to zero by 160 m/s, falls with measured braking and disappears after
375 ms without a new report. It does not extend the five-second stop
deadline or modify the velocity sent to X4. No pilot launcher enables it.

### Braking limits

At 30 and 60 Hz, neither policy overshot the normal recorded stops with
the three delivery patterns above. Removing packets for 920 ms while
braking raised the worst overshoot from 4.60 to 4.63 m with the new
option. A separate instantaneous stop from 80 m/s exposed a larger risk.
At 60 Hz with variable delay the first version overshot by 6.06 m.
Limiting further forward motion at the received stop reduced that to
3.53 m. The existing playback overshot by 0.58 m in that case. No local
correction can prevent movement that happened before receipt of the stop.

The focused group passed 138 checks, including Lua playback for versions
3 and 4. The replay did not exercise a live X4 client, combat contacts,
hit receipts or Windows. The private scripts and output hashes are listed
in `.local/return-motion-offline.vst4WC3X/lead-measurements.sha256`.

### Single-observer Linux X4 comparison at `60daf219`

We ran the lead trial first and the control second in separate private
Bazzite X4 processes. Each loaded checkpoint `2c709371`. The real
observer XNA-002 saw BBS-493 approximately 11.2 km away. A local
program sent the same 200 reports on each pass. The first segment
translated BBS's recorded approach and braking into this open corridor.
The offset placed the observer to the side of the flight. The second
segment modelled an instantaneous stop from 80 m/s. The sender added
the repeating 25–105 ms delay before local transmission.

Both observations logged a 125 ms buffer and a 50 ms arrival limit.
Only the trial logged `velocity_lead_limit_m=10`. The captures contained
1,831 control and 1,790 trial native position reads. Across 110 common
arrivals from three seconds before the recorded trigger to one second
after the synthetic stop, the absolute delivery time difference had a
median of 0.97 ms and a maximum of 4.59 ms.

We compared native positions at the same instants on a 20 ms grid.
Pilot brackets were at most 250 ms apart and receiver brackets at most
25 ms apart. All grid points in these intervals had both observations.
The lateral error is perpendicular to the observer's line of sight.
Step error compares the native and recorded displacement vectors.

| Interval | Paired points | Median lateral error, control / trial (m) | Worst step error, control / trial (m) |
| --- | ---: | ---: | ---: |
| Recorded approach, first 630 ms of trigger hold | 32 | 7.53 / 2.08 | 0.175 / 0.207 |
| Recorded braking, 650–2,200 ms after trigger | 77 | 2.67 / 0.59 | 0.415 / 0.370 |
| Last second of synthetic cruise | 50 | 12.34 / 2.73 | 0.122 / 0.252 |
| First 700 ms of instantaneous stop | 35 | 0.16 / 1.28 | 1.645 / 1.633 |

During recorded braking, BBS passed its final Z coordinate by at most
0.002 m in either run. The abrupt stop exposed the cost of
prediction. The report arrived 111.3 ms after the stop in the control
and 110.3 ms after it in the trial. In the trial, X4 had already passed
the endpoint by 5.41 m at the last read 5.2 ms before receipt. At the
first read 4.1 ms after receipt it was 6.12 m past the endpoint, the
largest overshoot. The control peaked at 0.54 m. The first zero native
speed followed receipt by 66.5 and 68.1 ms respectively. Both runs
ended at zero speed within 0.001 m of the endpoint. Both processes
exited cleanly.

Keep this trial disabled. It reduced lateral error on this approach
while increasing some step errors and abrupt-stop overshoot. A real
observer with a simulated peer does not establish improved hit accuracy,
visual quality, or Internet play. No shots were fired in these runs.
Private evidence and checksums are in
`.local/pilot-lead-60daf219.UVNGJCAQ/final.sha256`.

## Reciprocal component hits through the menu, 15 December 2026

Two automated Linux pilots joined a Fedora GOG server over the private
LAN at `5a413914`. Both ran on the same Bazzite computer. Each used the
same X4 process from menu to cockpit. Ship selection took 86.45 s for
BBS-493 and 90.67 s for EST-929 from the start of the world wait.
The second list excluded BBS. Each staged save matched its corresponding
provider digest. The load markers matched, but the exact bytes read by
X4 are unproven.

The private harness passed `--trial-pvp-target-component` through the
Linux launcher and checked the argument and descriptor on both pilots.
The December 14 harness had injected the option at session staging.
This run retained private contact instrumentation and automated controls.
Both pilots used 125 ms playback with arrival compensation. Velocity
lead remained off.

Both HUDs identified the other ship before firing. The inputs overlapped
for 634 ms at 41–61 m/s. BBS advanced 38.35 m and EST 38.50 m during the
sampled exchange. Both stopped. The adapter reported a component contact
at debit 7 on BBS's outgoing series and debit 3 on EST's. Each matched
one contact pair. Neither added damage. No competing attacker was logged.
The attribution rule can still misassign a silent third party's hit.

Each shooter received one direct receipt and a group of follow-ups.
Together the receipts covered orders 1–42 exactly once. Every row matched
the target, the next per-shooter ID, the 26-point shield decrement and
3,600 hull. Fedora used one update for both direct hits and another for
both groups. BBS dealt orders 1 and 3–25. EST dealt 2 and 26–42.

Times below are seconds after the opposing pilot's confirmed input on
Bazzite. Both first contacts appeared in the log at +0.872 s. The first
socket writes occurred at +0.900 s for BBS and +0.905 s for EST.
Preview times mark X4 view creation. No frame timing is available for
the stock HUD bar. The readbacks are from the victim's X4 process.

| Victim | Order | Shield | Preview | Health received | Cockpit readback |
| --- | ---: | ---: | ---: | ---: | ---: |
| EST | 1 | 2,340 | 1.015 | 1.891 | 2.011 |
| BBS | 2 | 2,340 | 1.017 | 1.892 | 1.956 |
| EST | 25 | 1,742 | 2.022 | 2.796 | 2.909 |
| BBS | 42 | 1,898 | 2.004 | 2.796 | 2.888 |

### Where Fedora spent the time

The provider, dispatch and update logs share a monotonic clock. The
intervals in each row are consecutive milliseconds from the first
incoming report of that pair. The send interval covers the local
datagrams to X4. It does not measure internet latency.

| Orders | Before send | Local send | Send return to Lua dispatch | Dispatch to last read | Read to confirmation |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1–2 | 5.318 | 0.028 | 260.919 | 448.893 | 73.071 |
| 3–42 | 8.117 | 0.027 | 243.285 | 494.381 | 57.202 |

The local sends began 182.832 and 183.156 ms after the preceding
damage callback. The next callback dispatched each operation within
0.047 ms of entry. Neither operation saw an intervening damage callback
before its final read. This identifies a wait for X4 callbacks on this
host. The trace cannot attribute it to a specific renderer or CPU cost.
The server wrote all four pushed states to the local relay. Four of
159 separate native health queries exceeded their deadline.

### Departure and evidence

Both cockpits read 2,366 shield again before departure. The save
has no explicit final health values for these ships. EST sample 471
expired after 3.142 s of inspection while stationary, about 102 s
before the exchange. No write used that stale sample. Both pilots
returned to title. The Linux launchers reported `local_participant_unverified`
in `guard_participant` during that transition. BBS continued receiving
motion acknowledgements after EST left. The provider paused the world
and saved checkpoint `d65c0a6933de481d90adb1feb9559de6` with fresh
reciprocal last attackers. The saved position differed from the final
accepted position by 0.00020 m for BBS (#3643) and 0.469 m for EST
(#1726). The EST offset was already present in paused X4. Both clients
and the server exited with status zero. No provider listener remained.

This run covers a two-pilot shield exchange. Windows, internet play,
uninterrupted travel, hull loss and a cold reload of this save remain
outside the evidence.

Private evidence is under
`.local/bazzite-combatmenu-5a413914.xcLwohnB/checkout/.local/pilots/`
and `.local/fedora-pvp-pending.lwDWWxQ4/`.

| Artifact | SHA-256 |
| --- | --- |
| `combatmenu-witness.sha256` | `07d07cd76d74fb16e96c802a0cab47cc3d44b397d1180976b6aa62f87e343f69` |
| `confirmed-provider-result.json` | `33b8ab0c8c4ae098d8d88fb2f2cfdd589c375f33c509fa2632a7517009837ea8` |
| `verified-save.json` | `1b231c1d0cb8f91dcf01d7cb7981096c8d7e67103438b6851bc84cb41ff9be14` |
| Compressed save | `3f6a17e7ff99033d2994a5a3a6b322c09d7b8354661a7990c8cb7748ebb1faee` |

## Replaying both salvos after a cold start, 15 December 2026

Three private Fedora GOG servers started in turn from separate copies
of the same menu duel save above. Each saw the expected load marker.
Two scripted TLS pilots on Bazzite downloaded successive checkpoints.
Both downloads matched the offered digest and marker. The saved sectors
and positions of both ships matched the original within a micrometre.
The second catalogue excluded the first pilot's reserved ship. The
pilots simulated client load acknowledgements and reported stationary
positions. This checks the server restart and transfer path. It leaves
the exact bytes loaded by X4 and a real two-cockpit rejoin unproven.

Each pair submitted the recorded hits as **new** damage in fresh sessions.
The server processed the two first hits together, then 40 follow-ups
together. All 42 receipts were unique and matched the expected order
and intermediate shield values. Independent X4 reads confirmed 1,898
shield for BBS-493 and 1,742 for EST-929, with 3,600 hull each. Both
shields recovered to 2,366 before departure. Each server paused and
saved fresh reciprocal attacker records and both stationary positions.

### When the receiving pilot learns the result

Each pilot receives a receipt for hitting the other ship and a separate
update for damage to their own ship. The gap below spans those two
decoded messages on the same client. The last column runs from that
pilot's first combat write to the final decoded shield update. These
are protocol timings without rendering, projectile flight or user input.

| Private build and cumulative change | Ship lists in seconds, first / late | Receipt to own shield update, four observations (ms) | Final update, BBS / EST (ms) |
| --- | ---: | ---: | ---: |
| `c40d75ac` eight software rendering workers | 87.79 / 89.29 | 105.36, 101.84, 105.32, 101.68 | 2268.41 / 2268.50 |
| `63ff885f` wake on native damage reply | 87.32 / 89.29 | 107.41, 5.47, 107.42, 5.27 | 2010.11 / 2010.16 |
| `1bd3c18d` send a ready update after a complete receipt | 89.09 / 87.73 | 0.64, 0.36, 0.42, 0.22 | 1950.74 / 1950.81 |

The extra nonblocking write rechecks the recipient and freshness. A
partial receipt must finish first. With simulated X4 replies on local
sockets, the gap between server writes fell from 100.23–100.24 ms to
0.016–0.021 ms. The Fedora runs give one sample per build. Their total
time difference cannot be attributed to this change alone.

The larger delay persists inside the server's X4 exchange. In the last
run, the first pair and the remaining hits waited 391 and 361 ms from
native send return to dispatch, then 483 and 471 ms until readback.
Confirmation took another 4 and 27 ms. Waking on socket readiness alone
showed no clear improvement in that last interval across runs. Keep it
experimental.

With eight llvmpipe workers and FSR 1 Performance, the server group
averaged 5.90–6.04 logical CPUs over 35–40 second samples. Sampled
memory peaked at 6.89–7.09 GiB and simulation time advanced at
0.9992–0.9995 times wall time. These short two-pilot samples cannot
size a four-player host.

The provider's engine guard hid the local publisher from the marker
reuse check in the third run. Follow-up `c5c96fd9` retains the publisher
for matching a verified marker after rehashing the current save. A
guarded bridge test covers the fix and rejects changed bytes. Its
effect on real ship selection time remains unmeasured.

The private comparison manifest includes per-run evidence hashes and
final checkpoint IDs. File `.local/pvp-rejoin-flush.AppgGmBA/comparison.json`
has SHA-256 `e59785ec79ea1dac4c0dedc0bd34e07f86e9bd56d34144b8c54a4b0e650b21ca`.

## Mesa rasterization trial on a private Fedora server, 15 December 2026

The same two scripted pilots submitted the same recorded inputs to
a fourth cold start from the menu save. At `ddb6ee67`, the provider
requested [Mesa's LP_NO_RAST](https://docs.mesa3d.org/envvars.html#envvar-LP_NO_RAST).
The game continued submitting Vulkan work. The server used the same
stock FSR 1 Performance profile, eight llvmpipe workers and damage
socket wake as the preceding run. Eight helpers inherited the settings
in the private namespace. Only X4 mapped lavapipe. The provider, Xvfb
and sandbox parent retained their ordinary environment.

| Measured interval | Previous run at `1bd3c18d` | Trial at `ddb6ee67` |
| --- | ---: | ---: |
| First combat send to first confirmed update, BBS / EST | 983 / 983 ms | 288 / 288 ms |
| First send to final confirmed update, BBS / EST | 1,951 / 1,951 ms | 635 / 635 ms |
| Native send return to X4 dispatch, first / remaining hits | 391 / 361 ms | 54 / 15 ms |
| Dispatch to independent readback, first / remaining hits | 483 / 471 ms | 126 / 203 ms |
| Average CPU use of the server group | 6.04 over 40 s | 2.98 over 30 s |
| Peak sampled group memory | 7.01 GiB | 6.75 GiB |
| Game seconds per real second | 0.9995 | 0.9997 |

Both received provisional updates after 103 ms. The two confirmed
updates per pilot followed the corresponding receipts by 0.20–1.46 ms.
All 42 receipts matched in order. Shields were 1,898 and 1,742 with
unchanged hull, then both returned to 2,366. Each download retained
both positions. The last departure produced a paused checkpoint with
both ships at those positions and fresh reciprocal attacker records.
All owned processes exited. The final engine log had the same six
diagnostics as the comparison run and no mesh or fence errors.

Ship lists arrived after 40.64 and 40.72 s. This run also includes
the marker reuse correction in `c5c96fd9`. The two changes and
different CPU sample durations limit causal conclusions. Each timing
comes from one short run on this laptop. The test did not cover
cockpit rendering, NPC visibility, extended play or Windows. Keep
the option experimental.

The comparison manifest `.local/pvp-rejoin-norast.gxHGJ7gc/comparison.json`
has SHA-256 `fdbfd60359854eac0da7f09ddf01b9c39e11605287002e4d151afbce99de91b1`.
The final checkpoint `3f5bd6b819ad41a281d1143538b0427e` has compressed
SHA-256 `39760ebcbee2d7250a17f76b62132032d1f55f82143914bc98f589a856eaf1fd`.

## Two moving cockpits with the Mesa trial, 15 December 2026

The Fedora GOG server at `ddb6ee67` loaded a fresh copy of the original
menu trial's save `4835841e`. The server requested `LP_NO_RAST=1`
for its private X4 process tree. Two automated X4 clients ran on one
Bazzite host over the LAN. They used the same sealed client archive
at `5a413914` as the earlier menu exchange, with 125 ms playback,
component recognition and provisional shields. Both used the same
process from the menu into the cockpit. Ship selection took 38.79
and 39.89 seconds. Both downloaded saves matched the offered files
byte for byte. The second ship list excluded the occupied BBS-493.

The first launcher preflight ran before invitation handoff and stopped
before X4. It was retried after handoff. The local contact observer
terminated before arming and reopened its two pinned loopback endpoints.
The first attempt at the approach stopped before motion because the
saved route survey was missing. The survey then passed against the
actual second download. Both native observers reported fresh readiness
at arming. One reciprocal firing interval occurred.

### What the pilots received

Both HUDs identified the other ship before firing. The pilots fired
while moving at 41–64 and 42–60 m/s, with 634 ms of confirmed overlap.
All 55 reported shield hits received distinct ordered confirmations.
The server processed four groups of 1, 1, 30 and 23 hits. Each X4
dispatch took 104–107 ms to reach the independent server readback.
This exchange had different hit counts and grouping from the previous
42-hit duel.

Times below are milliseconds from the other pilot's trigger confirmation,
on the shared client machine's monotonic clock. The contact column
measures the first readable direct hit record. The preview column
measures X4's view event, without measuring the physical display.

| Receiving pilot | Incoming hits | First contact | First send | First preview | First cockpit readback | Final cockpit readback | Shield |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BBS-493 | 31 | 669 | 703 | 758 | 913 | 2,265 | 1,560 |
| EST-929 | 24 | 871 | 1,168 | 1,335 | 1,539 | 2,105 | 1,742 |

Both ships retained 3,600 hull. BBS saw only the first preview.
EST saw the direct and burst previews. The server recorded no preview
write for the group ending at order 32. Both transport clients decoded
two confirmed pushes each. EST applied both. BBS applied the first,
refused one at its cockpit bridge and obtained the final state through
an independent read. Two of 143 separate server health reads timed out.

### Subscription renewal during an incoming hit

BBS started full health query 234 before its first outgoing hit was
readable. X4 confirmed incoming update 235 against subscription 230
while the query was in flight. The transport advanced to subscription
234 on reply. The outgoing hit waited 297 ms from first observation
until its first socket write. The trace lacks the full query's returned
health values, so the exact reason for the later refusal remains open.

A reproduction with a matching full reply left the bridge on its old
subscription. Change `daf2ccf8` follows the new subscription when the
overtaking hit is already confirmed by X4 and the window, revision,
sequence, shield, hull and both maxima match. It writes no duplicate
health and leaves the refresh deadlines intact. A loopback TCP test
with simulated native receipts delivered the next hit during a
reciprocal exchange. The change still needs a native retest.

### Persistence and server load

Both shields recharged to 2,366. BBS continued receiving movement
acknowledgements for at least 59 seconds after EST's local participant
guard detected departure. Both launchers recorded
`local_participant_unverified` during title return and exited with
code zero. An early stationary EST sample expired during inspection.
The final paused save retained fresh reciprocal attackers and both
endpoints within 0.030 m for BBS and 0.412 m for EST. All owned
processes and listeners closed.

With both pilots, the server group averaged 2.98 logical CPUs across
310 seconds and peaked at 7.19 GiB of sampled memory. The world
advanced 0.993 game seconds per real second over 315 seconds. The
engine log had no new mesh or fence errors. This run cannot establish
NPC visibility equivalence, sustained fleet battle capacity, human
perception or Windows internet play.

Private client evidence is under
`.local/bazzite-norast-combatmenu.jzzOuQUe/checkout/.local/pilots/`.
Server evidence is under `.local/fedora-pvp-menunorast-ddb6ee67.XZAtXFI1/`.

| Artifact | SHA-256 |
| --- | --- |
| `pilot-evidence.sha256` | `1d7adf39707cb449fd0b14afcc25a13669bfc0a6681c97571de125c9b27581ce` |
| `reconciliation.json` | `7862cea181792a5f4b79fb419ce880f002220fca7b941920667662a4a221a224` |
| `clock-stats.json` | `49992d9ae6341145b99aa76a10b9abbb51fbaf47752df87080ee88b2744f624e` |
| Compressed save `73507e4d3dd2454ea603ec4f34a5814a` | `4ce88c29639f1c10c9e17b4350710c0864dd93618c750115da25765a0cfe4419` |

## Outgoing contact during an own-ship health read, 15 December 2026

In the preceding Linux flight, BBS started a full renewal at 48454.503 s
on its local clock. The contact appeared in the gun log at 48454.577 s.
The reply came at 48454.874 s and the outgoing shot immediately followed.
About 297 ms of this delay occurred after the contact was available to
the sender and before its first network write.

On an established PvP subscription, the sender can now write one impact
batch while awaiting a renewal. It keeps reading replies in order on
the same combat stream. A valid next impact can cancel an unfinished
read on the server. An empty reply leaves the prior subscription in
place. If the read has already completed, its validated reply establishes
the new baseline. Initial reads, changes of cockpit window and the
isolated NPC trial retain their previous scheduling.

### Loopback comparison

The test delayed a synthetic provider's renewal until 297 ms after
appending a complete direct contact to a private log. It varied the
append time from 54 to 94 ms after the provider began polling the read,
in 10 ms steps. Each case used the same sender and pinned TLS path,
once with the new log check disabled and once enabled. The ordinary
idle loop can add another 50 ms after a completed read.

| From log append | Check disabled, median (range) | Check enabled, median (range) |
| --- | --- | --- |
| First client write | 349.4 ms (348.8–351.1) | 21.4 ms (2.4–42.3) |
| Synthetic provider application | 351.8 ms (351.2–352.8) | 25.4 ms (4.0–45.0) |

All ten cases applied one contact and returned one confirmed receipt
without retry. This isolates sender scheduling and local transport.
It excludes X4 processing, display latency and internet transit.
The client counter `deferred_health_reads` records yields when present.
The focused cockpit, combat and gun suite passed 261 tests.

Private evidence in `.local/return-motion-offline.vst4WC3X/` includes
`renewal-comparison.py` and `renewal-comparison.log`. The log SHA-256 is
`a66d4f4736acdbc8d484ed2d1408028aaa0f2b1e288ed5e893f0bc7afd97724c`.

### GOG server with two scripted pilots over LAN

The Fedora laptop ran `52128fc0` with the same base-game donor,
eight software rendering workers and the no-raster trial. The local
readiness wrapper lacked its pilot path on the first invocation.
The scope, marker and TLS checks then passed against the same running
instance with the pinned path. Both automated clients downloaded and
verified their own admission checkpoints. BBS reserved ship 1077.
EST's list contained four ships and correctly excluded 1077.

The harness used the real combat client and one authenticated stream
per pilot. It made a recorded direct hit available about 100 ms after
each full renewal started. Both submitted their impact before the
health reply. The server recorded two preemptions, six successful
reads and zero read timeouts. Both empty replies left subscription 1
active. Each pilot received a direct and a final confirmed update.

| Time in ms from the first impact writes | BBS | EST |
| --- | ---: | ---: |
| Empty reply to own renewal | 108 | 108 |
| First incoming shield preview | 141 | 150 |
| First outgoing hit receipt | 260 | 260 |
| Incoming burst preview | 365 | 366 |
| Final outgoing hit receipts | 528 | 528 |
| Final incoming health update | 528 | 528 |

Both clients used the Bazzite monotonic clock. For incoming updates,
the reference is the opposite pilot's write. The first writes were
less than 0.1 ms apart. On the separate Fedora clock, time from first
decoded input to native confirmation was 154 ms for orders 1–2 and
165 ms for orders 3–42. That leaves approximately 106 and 102 ms
respectively outside those intervals. The measurement does not
isolate network transit from waiting for a service poll.

BBS dealt 24 hits and EST dealt 18, each worth 26 shield points.
Each ID and global order occurred once. The received updates and
independent native checks matched 1,898 shield for BBS and 1,742
for EST. Both hulls stayed at 3,600. Both shields recharged to 2,366.
After both pilots left, the paused world saved both last attackers
and both stationary positions within 1 mm. The service exited cleanly
and released the game, private display and listener.

The clients used synchronized replay timing and synthetic cockpit
observations. This run covers the server and transport. It cannot
establish live capture timing, HUD rendering, moving combat, Windows,
WAN latency or a cold reload of this latest checkpoint.

| Private artifact | SHA-256 |
| --- | --- |
| `.local/pvp-renewal-overlap.63L86EFv/trial.sha256` | `914aeaa201c5ac067c8a8d11811944a0128d2aceffbfda157a8159598b05c2e3` |
| `.local/fedora-pvp-overlap-52128fc0.9U6Xy4V1/trial.sha256` | `3c40718076618b92d6ce38e19b0a350d6e93370377d6bdba349dab716252dcfd` |
| Compressed save for `checkpoint-8015d136219443bcae1eadd2aec19673` | `28c7bbc01d5744b9e25baad528ea121ad2b64ea7d5ffddc1821bcc8512fd0c88` |

### Input scheduling comparison on local sockets

The normal provider control wait is 100 ms. A local fixture used
the real control and combat services, two admitted pilots, loopback TCP
and a synthetic damage adapter. It timed the first write to the first
adapter call. An immediate wake took about 0.1 ms for a single contact.
It also dispatched a single hit when the opposing pilot sent 2 ms
later. This can cost another native X4 operation.

The first eight reciprocal cases used offsets of 2 or 12 ms. Fixed
control waits of 100, 33, 20 and 10 ms dispatched respectively 8, 8,
5 and 4 pairs. In seven additional cases chosen around interval
boundaries, 100 ms dispatched five pairs and 33 ms dispatched one.
These deliberately selected offsets are not a distribution of player
traffic.

The optional `--trial-provider-combat-wake` keeps the normal control
deadline until an established, eligible combat stream becomes readable.
It then caps the remaining wait at 16 ms once. Earlier deadlines and
control events still take priority. The ordinary combat poll reads and
validates the bytes. A partial frame cannot repeatedly shorten the
same wait. The launcher leaves the trial off by default.

Across the same 15 reciprocal inputs the trial paired 13, matching the
100 ms control in these cases. The three single-hit cases reached the
adapter in 16.19–16.22 ms. Additional opposing hits spaced 22 and 40 ms
apart missed the first dispatch. The cap applies to scheduling only.
It cannot guarantee receipt latency or paired processing.

The focused provider and service checks passed 200 tests. Private
fixture logs are in `.local/return-motion-offline.vst4WC3X/` under
`ingress-wake`, `ingress-cadence`, `ingress-boundary` and
`ingress-poll-integrated`. The last log has SHA-256
`ea789b113e81d1315cc692323292040e8e774b6b769199e39e3fdf77b445b3bb`.

### Fedora comparison with the input wake trial

The GOG server on `949437bf` used a fresh copy of the same donor,
the same two recorded batches and the same pilot script except for
the expected revision. The trial shortened eight waits. The two
pending renewals yielded and neither timed out. Both runs processed
orders 1–2 and 3–42 together in two X4 operations.

| Elapsed from the first impact writes, ms | Normal wait, BBS / EST | Earlier poll, BBS / EST |
| --- | ---: | ---: |
| Empty renewal reply | 108 / 108 | 20 / 20 |
| First incoming preview | 141 / 150 | 122 / 122 |
| First outgoing receipt | 260 / 260 | 378 / 378 |
| Final receipt | 528.1 / 528.3 | 652.2 / 652.5 |
| Final incoming health update | 528 / 528 | 653 / 653 |

The server's own clock separates four intervals. Each column covers
one operation. The first interval begins at decoded input. The second
ends at the in-game dispatch log entry.

| Provider interval, ms | Normal first | Normal tail | Earlier first | Earlier tail |
| --- | ---: | ---: | ---: | ---: |
| Input to native send return | 1.93 | 2.85 | 1.90 | 1.78 |
| Send return to X4 dispatch | 32.49 | 12.21 | 210.64 | 87.55 |
| Dispatch to native health read | 115.64 | 123.50 | 143.03 | 119.60 |
| Native read to service confirmation | 3.56 | 26.72 | 3.71 | 28.61 |

The first preview arrived sooner in this run. Final receipts arrived
later. One sample per configuration cannot distinguish changes in
X4 update timing from an effect of the trial. Keep it opt-in.
Independent reads, received updates and final receipts agreed for both
pilots. The last departure produced a paused checkpoint with both
reciprocal attackers and both positions within 1 mm. No owned process,
private display or game listener remained.

| Private artifact | SHA-256 |
| --- | --- |
| `.local/pvp-input-wake.fBiM2v7H/trial.sha256` | `723b89854e7acd3d58e7b5f3cecafff56d5f4ae78bdd5bfb1caadcf0644db463` |
| `.local/fedora-pvp-input-949437bf.IDJmf8ez/trial.sha256` | `1118ee156d035cc80d141dcef8c9b29fac3059b18e9228ba294a86d56e30794b` |
| Compressed save for `checkpoint-ecbae8262722477e85e1c84d55e0b48e` | `f7679183a6813182f327bd6112fd4b9e352509ff1968dd981fbb555291091807` |

### Preview immediately after a yielded read

In the earlier-poll run, the provider wrote its first preview 104 ms
after decoding the impact. A local TCP regression reproduced a lost
opportunity to send that preview. The empty renewal reply occupied
the first write. The existing extra write covered a confirmed health
update only. It now covers a pending shield preview as well, once the
preceding reply has drained and the ordinary eligibility checks pass.

The regression timed out before the change. Afterward, both previews
arrived in the same service pass as the empty replies. A separate
partial-write test kept both frames intact. The simulated cockpit
staged a preview of 74 with a confirmed value of 100, then dispatched
the authoritative 80. The focused service, TLS, wake and source suites
passed 149 tests. The Fedora runs above predate this last change.

### Two stock-menu clients in flight after the renewal changes

On 15 December, two isolated Linux clients on Bazzite connected over
LAN TLS to Fedora GOG X4. All three ran `12b1c2b7`. The server used
the eight-thread Mesa no-raster trial, with the earlier poll off. It
loaded a copy of `checkpoint-d65c0a6933de481d90adb1feb9559de6` and
observed its marker. Both pilots entered through the game menu and
loaded the matching admission saves. Process start times and private
service membership were checked retrospectively against the menu
timestamps. Two interrupted diagnostic helpers were restarted before
arming. Neither pilot nor the provider restarted.

The ships began 1,267.54 m apart. Stock controls produced 634 ms of
overlapping fire. One remote X4 position read per observer fell inside
that interval. BBS saw EST at 46.42 m/s and EST saw BBS at 49.23 m/s.
The positions differed from interpolated source positions by 6.90 and
8.02 m respectively. Each pilot stopped, leaving 1,056.73 m between
them. Two samples cannot establish smoothness or travel-speed tracking.

Milliseconds from the opposing trigger on the shared Bazzite clock
are shown below. Contact is the first readable X4 hit record. Preview
is the first X4 view event, which precedes physical display timing.

| Receiving pilot | Incoming hits | Contact | First send | Preview | First cockpit read | Final cockpit read | Shield |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BBS-493 | 38 | 567 | 590 | 630 | 798 | 2,022 | 1,378 |
| EST-929 | 27 | 567 | 586 | 632 | 809 | 1,627 | 1,664 |

The two senders received one confirmation per reported hit in global
order 1–65. Each cost 26 shield points. Both hulls stayed at 3,600.
Fedora confirmed orders 1–2, 3–60 and 61–65 in three X4 operations
after 131, 163 and 225 ms respectively from provider input. All five
independently read health pushes were staged and matched the two
cockpit readbacks. No health read timed out. Both shields later
regenerated to 2,366. These counts cover reported hits only.

Both direct hits had previews. BBS also received previews for its
32 and 5 follow-ups. EST completed a full health renewal between the
first hit and the paired burst. The server sent no preview for its
26 follow-ups. The confirmed push for revision 28 still reached EST.
The different range, shot counts and operation grouping limit any
timing comparison with the previous flight.

EST exited first. BBS continued to send movement for another 11.5 s
after the recorded disconnect. The final client and provider sequence
numbers matched for both ships. On last exit the world paused. The
confirmed save retained fresh reciprocal attack records and positions
within 0.205 m of both final accepted reports. Both clients exited
cleanly. The provider stopped and its listener and display closed.
Reload of this new checkpoint, Windows and WAN remain unverified here.

| Private artifact | SHA-256 |
| --- | --- |
| `.local/bazzite-renew-combatmenu.f6U5BEwk/checkout/.local/pilots/pair-seal.sha256` | `11c9a7757da5af06a101dcb922ee565723e1d971e44de987c01cf273969d1917` |
| `.local/fedora-pvp-menurenew-12b1c2b7.ZRukPZ9g/pair-seal.sha256` | `98f25386916a1103d3409ddd5ece5e11502270da5e118b5a72da7dc9795b4877` |
| Compressed save for `checkpoint-7ccd6427a8b94446bdb3d65858a1a88b` | `0348ed3808564c2e53d47b4d94f9eabe4a8bc98f9bb276c11fcadd9705a81f3d` |

### Keeping a confirmed hit through a matching subscription renewal

EST took the first hit at order 1. Order 2 affected BBS. The full
read on EST then confirmed the same 2,340 shield and 3,600 hull at
global order 2, under subscription 193 instead of 189. Replacing the
subscription discarded the link to the hit. That suppressed the
preview for orders 3–28.

The provider now keeps that link only on the same live stream and
window, with an advancing subscription, continued opt-in and an exact
match of both current and maximum shield and hull. The original hit
order, pilot pair, shooter and expiry are preserved. The cockpit
requires the newer confirmed read before accepting the estimate. A
change in any health field or an expired base suppresses the preview.
The authoritative damage path is unchanged.

A loopback regression failed on the old service and passed after the
change. A separate local replay fed both services the flight's actual
impact groups and recorded X4 answers, with a simulated game adapter.
The original service emitted previews at 1, 2, 60 and 65. The new
service added 28 for 26 hits on subscription 193, based on revision 2.
All 65 receipts and all five confirmed health pushes matched in both
runs. A cockpit bridge test checked the provisional 1,664 display and
the unchanged 2,340 confirmed shield. The focused suites passed 267
tests. The native provider follow-up below uses scripted receivers.
The isolated X4 cockpit check below covers the renewed preview separately.

Private replay manifest `.local/pvp-renewal-preserve.uTcEYzYB/trial.sha256`
has SHA-256 `dc26814732fd55aea42cb0b95930a349adc32d9658666d3314f2be9530c0e699`.

### Cold restart and shield renewal on the GOG provider

Fedora ran `a7acc78c` from the saved endpoint of the two-client flight,
`checkpoint-7ccd6427a8b94446bdb3d65858a1a88b`. This was a real GOG X4
restart with two scripted TLS clients. The clients used normal ship
selection, download, motion and combat connections. Their load reports
and stationary movement were simulated. Their hit reports came from
the recorded 27 and 38 hits above. No new shots were fired in a client.

The provider confirmed the marker in X4. At the second admission the
first seat was occupied. Both downloaded saves matched their offers and
markers. Both ships were in `cluster_06_sector002_macro` in each file.
Both sets of coordinates exactly matched the parsed source save. The
final save matched both stationary reports, retained fresh reciprocal
attack records, and kept both registered ships available and operational.
The world paused on last departure. Current and confirmed checkpoints
agreed, and the isolated service exited with no remaining listener or
owned process.

The first attempt stopped after order 60. An exact floating-point
comparison in the replay client failed on a shield difference of
0.000000954 points. The provider had confirmed all 60 reports and sent
the renewed preview. Five reports remained unsent. The repeat used
the same sealed provider and source with the existing 0.001 shield
tolerance applied consistently in the replay checks. IDs, hit amounts,
orders and hull checks stayed exact. The two attempts used separate
output directories and checkpoints.

| Orders | Native work | Dispatch after provider input | Confirmation after provider input | Preview revisions |
| --- | --- | ---: | ---: | --- |
| 1–2 | Both first hits | 8.6 ms | 121.2 ms | 1, 2 |
| 3–60 | Two opposing groups | 85.4 ms | 232.4 ms | 28, 60 |
| 61–65 | Five remaining hits | 76.8 ms | 200.9 ms | 65 |

EST renewed after receiving the first hit. The full read confirmed
2,340 shield at global order 2. The new subscription received the
26-hit preview for order 28 using base 2. The service started writing
it 230 ms before native confirmation. These are provider clock
measurements. They exclude cockpit rendering and WAN latency.

The repeat confirmed all 65 reports once each, with no gaps in the
orders. The receivers decoded all five previews and five matching
health pushes between them. Independent native reads confirmed 1,378
shield on BBS and 1,664 on EST within 0.001. After 36 stationary seconds
both had regenerated to 2,366. Each hull remained at 3,600.

#### Server load in the completed replay

On the i7-9750H laptop the private Linux service ran Xvfb and software
Vulkan with the eight-worker no-raster trial. Its cgroup memory peak
through final save was 7.09 GiB including file cache. No OOM kill was
recorded. CPU is the change in cgroup CPU seconds per elapsed second,
including X4 and the service. Only complete five-second sampling
intervals within each phase count.

| Phase | Observed time | Mean logical CPUs in use |
| --- | ---: | ---: |
| Provider startup through TLS readiness | 125 s | 2.09 |
| Admissions up to first combat input | 95 s | 3.20 |
| Two stationary pilots after the last group | 30 s | 2.80 |

The exchange was too short to isolate its CPU cost at this sampling
rate. This trial cannot size a four-player server or establish sustained
simulation speed in a busy universe.

| Private artifact | SHA-256 |
| --- | --- |
| `.local/fedora-pvp-salvo-a7acc78c.uvqtFaVE/partial.sha256` | `964ed0717f1c4c26bc220aafcfae70550fb738991705a65f1a900097ec533e75` |
| `.local/pvp-salvocheck-a7acc78c.kKucmySG/trial.sha256` | `0a55b1bffcd46c208548f3af7c6d1affc9849db901743edf99ada68411c07622` |
| `.local/fedora-pvp-salvocheck-a7acc78c.jice1qkO/trial.sha256` | `0dd0a10110b36e5455b0b4fe9a2ac960efe2eb6194ef6cf9d49f944d47ab2425` |
| Compressed save for `checkpoint-97f9879c5879472abd525c7635bc6295` | `154ffdffeb9e0cb6eb8fac3c2da8f525edeccf38b61b0b5b6c4dfe78831b2bc1` |

### Matching native velocity to the reported stop

The opt-in velocity lead capped the requested position at a received
stop but could still command forward velocity from the delayed segment.
A deterministic 40 Hz test requested 80 m/s at the endpoint. The
receiver now requests zero velocity when the projected position reaches
or passes that stop along the last led direction. It continues moving
while approaching the endpoint. The check requires an explicit zero
velocity report. Silence still uses the original five-second rule.

The regression failed before the change. It passed for both directions,
both a stop ahead and an already overshot stop, and subsequent resumed
flight with protocol versions 3 and 4. All 71 focused motion tests passed.

One isolated Linux X4 receiver replayed the same tape as the earlier
velocity-lead trial. The staged Lua difference matched the source patch.
Both used a 125 ms buffer. For 110 common arrivals the median absolute
timing difference was 1.22 ms and the maximum was 4.50 ms.

| Synthetic abrupt stop at 80 m/s | Earlier lead | Revised lead |
| --- | ---: | ---: |
| Delivery after simulated stop | 110.3 ms | 108.5 ms |
| Overshoot at last read before delivery | 5.41 m | 5.41 m |
| Peak overshoot | 6.12 m | 5.89 m |
| First native zero speed after delivery | 68.1 ms | 17.4 ms |
| Final position error | 0.00052 m | 0.00052 m |

Both runs ended at rest. Most of the overshoot preceded delivery. The
recorded approach's median lateral error was 2.08 and 2.07 m. Its worst
20 ms step error was 0.207 and 0.226 m. The revised run closed cleanly
after 1,838 position reads. Keep the trial disabled by default. It still
overshot the abrupt stop more than the earlier no-lead control. The
remote pilot was simulated. This result does not cover travel speed,
visual quality or the WAN.

Private replay manifest `.local/pilot-stop-49154408.Kpl0mDJ6/final.sha256`
has SHA-256 `84cd395774458c49afa257913b394a726ac70e2d8fdd00971de5caabf9474a03`.

## Shield preview after a subscription renewal in a Linux cockpit, 15 December 2026

One isolated Steam X4 client at `2141a227` controlled XNA-002. A scripted
second pilot followed a recorded approach. Both senders read synthetic
contacts and used the combat service over loopback. A simulated damage
adapter delayed each single result by 122 ms and the two opposing
groups by 232 ms. This measures the receiving cockpit independently
of the Fedora server replay above. The client used the menu motion
attachment. The first harness omitted its health clock and only tested
flight. We excluded that attempt.

The two senders received 27 and 33 receipts. The native cockpit read
2,366 shield initially, 2,340 on the first update and 2,340 again at
revision 2 after renewal. Its 26 incoming follow-ups and the other 32
were processed together. The final update and the next full read
agreed on 1,664 shield within 0.001 and 3,600 hull.

The first two health runs sent both previews but recorded no view
creation. The second traced an open stock help frame throughout.
In the matched third run the harness pressed Escape once in the
private display after detecting that help frame. With only the
passive sidebar open, X4 reported both views on the same host clock.

| Incoming damage | First service write to view creation | View creation to simulated confirmation |
| --- | ---: | ---: |
| Direct hit | 28.15 ms | 94.33 ms |
| 26 follow-ups | 4.62 ms | 229.05 ms |

These are UI callbacks. They do not measure screen presentation,
projectile capture, Internet latency or Windows. Neither game logic
nor the guard against drawing over an active window was changed.

Private evidence in `.local/pvp-receiver-2141a227.X1wJQiqf/evidence.sha256`
has SHA-256 `3dea51f36986d89b98d61bc62340cff9582a7850a496b137277380fcf3bc4ca2`.
