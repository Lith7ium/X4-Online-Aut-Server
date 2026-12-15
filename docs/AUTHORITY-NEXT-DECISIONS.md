# Authority investigation after the Astra handover

Internal working assessment, 17 November 2026. This note records the user's
clarifications and separates experiments from architecture decisions. It does
not select a new architecture or claim playable multiplayer.

## Current priority: independent clients

The user subsequently redirected work to the clients while they contact
hosting providers about a test server. The approved GPU-free direction remains
recorded below, but further rendering implementation and native server trials
are deferred. No new Vulkan layer was written or tested before this change.

The first independent client increment is implemented in
[`authority_client_stage.py`](../tools/dev/authority_client_stage.py), reusing
the existing pinned TLS transport and load owner. It requests and verifies a
checkpoint download, then disconnects without claiming admission. See
[client staging](AUTHORITY-CLIENT-STAGING.md) for invocation and scope.
The next increment, [`authority_client_native.py`](../tools/dev/authority_client_native.py),
now retains that connection through private-profile loading, cooperative
admission and server-directed native controls. A bounded Linux trial observed
the saved marker, accepted admission and one confirmed resume/pause cycle.
See [native client evidence](../reports/AUTHORITY-NATIVE-CLIENT-20261117.md).
Sustained position/velocity application remains required.
Windows integration must reuse applicable native/LAN pieces while replacing
the Linux-specific supervisor boundary; portable Python alone is not proof of
Windows operation.

The focused staging suite passed **13 tests in 4.455 seconds**, using real local
TLS and an owned subprocess against a simulated host. It covered rejected
credentials, output bounds, failed exits and cancellation/cleanup, including
SIGINT and a TERM-resistant helper. Retained output is
`../x4-authority-throttle-timing-20261117/.local/client-staging-cancel-cleanup-20261117.log`.
No X4, Windows, WAN or full-suite test was run for this increment. The earlier
full-suite failure and missing prerequisites remain unresolved.

The native CLI keeps the same client owner on the main thread; a joined
background thread handles TLS. It reuses the private-profile launcher and
ordered marker/load/pause observations without owning a local server.
The trial used production host admission/control adapters over loopback TLS,
but simulated the server's engine. It establishes neither a native server
pair nor Windows, WAN or gameplay operation. A completed staging-only command
still closes its offer connection and cannot be used as an admission handoff.
Matching marker/load receipts support a cooperative claim, not independent
proof of every byte X4 loaded. Existing process identity, protected-file,
fingerprint and deadline checks remain in place.

The inspected LAN working copy provides a concrete next movement adapter:
`../x4-playtest7/extension/x4_lan_lab/ui/coop_game.lua` plays buffered poses on
each frame, checks actual engine position before skipping a correction, and
refreshes a short-lived MD velocity command. Its paired `md/x4lan_coop.xml`
releases constant velocity on expiry or identity/context changes and rejects
unsupported coordinate bases. Porting the setter alone would lose these
conditions. NPC playback in `ui/universe_game.lua` instead repeatedly applies
buffered poses; it does not use that native velocity bridge.

The new opt-in [client playback path](AUTHORITY-CLIENT-PLAYBACK.md) connects
the buffer to repeated XYZ corrections and actual-position readback under the
existing owner. It accounts for delayed binding, stale samples, pause and STOP.
The default binding path remains hold-only. The native factory preserves
fixture/player/context guards and local orientation; its integration tests use
a fake engine. Installer/CLI wiring and a real native playback run remain next.
Sending velocity alone still does not establish native-controller suppression,
remote orientation, visual smoothness or complete movement synchronization.

## Performance question

The relevant question is the capacity of **one authoritative X4 instance on a
separate server**, including networking and state import. Running a server and
two clients on the development PC does not answer it. The user recalled
Silver describing a "ryzen milan type server"; the exact CPU, graphics path,
world, software version and measurements are unavailable. Do not infer those
details or treat the recollection as a benchmark.

The server should ultimately perform simulation without producing graphics.
The current full-X4 launch path still initializes graphics. A private or
virtual display does not demonstrate that rendering has stopped.
The user explicitly selected **a graphics-free, GPU-free server trial first**,
ahead of the first playable multiplayer flow. This authorizes isolated native
investigation; it does not establish that a fully renderless engine is feasible.

Existing observations:

- [The current CPU report](../reports/AUTHORITY-CPU-FIXTURE-20261117.md)
  records about 218% CPU for one X4. The separate two-instance observation
  includes about 94% for its Python supervisor. These diagnostic workloads
  are not a controlled measure of simulation-only server capacity.
- The historical local H0 experiment ran one X4 with Mesa software Vulkan,
  with GPU device access masked. Its steady sample used about 11.86 CPU
  seconds per wall second; UI callbacks averaged about 2.21 per engine-real
  second. It did not measure pure simulation cost or establish a wall-clock
  simulation rate. The report is retained at
  `../../x4-weapons-7-4/reports/HEADLESS-H0-20261025.txt`.
  This is not known to be Silver's test.
- The failed throttle experiment has a statically identifiable deadline-risk
  path: repeated aggregate process/file/connection guards execute inside one
  short receipt deadline. Its old failure discarded the specific exception.
  Diagnosing guard cost does not establish the cause of that historical run.

Measure simulation progress against external elapsed time, command/receipt
latency, X4 CPU and supervisor CPU separately. Record the actual renderer and
compare the same save and scene before attributing a change to networking or
authority. Process CPU alone does not establish either capacity or a
single-thread bottleneck. Excluding rendering must preserve the simulation,
MD events and the callbacks currently driving local IPC.

The current Linux gate exposes a pre-`FrameTick` admission boundary and the
VBI table address (`src/native/engine/linux/gate_linux.c` and `gate_sites.h`).
`gate_runtime_ids.h` identifies GameRender as VBI slot 10; the UI overlay probe
wraps that callback. These are existing inspection points, not rendering
suppression. The Windows render-frame study describes simulation and render
preparation on the same MoveWorker, with drawing/presentation on the main
thread. Its render-only frames skip simulation while retaining graphics, so
that feature cannot simply be used as a simulation-only mode.

The repository also retains a more directly applicable Rust implementation in
`src/rust/x4mp-agent`, documented in `reports/SIM-DECOUPLE-SCHEDULER.txt`.
It preserves the first FrameState flag read and the render-list flip, redirects
only the second read to an owned decision byte, and uses X4's native no-draw
branch. The earlier implementation froze because it also suppressed the flip;
the corrected version now has a bounded native observation, with recurring
vertex-buffer failures that block stable-server acceptance. It retains
renderer initialization, resource processing and render
preparation. Skipping presentation alone would not establish absence of GPU
work; skipping an entire worker would remove simulation or IPC callbacks.

The first bounded trial reuses this agent with software Vulkan for startup,
no GPU device access, and at most about 1,200 skipped draws at fixed20. This is
a precursor to renderless operation, not proof of renderless startup. Both
the Rust agent and the authority native gate patch the fixed-dt sites, so they
must not be combined. `never` plus render-gap zero still forces a draw after
the configured catch-up cap (maximum 3,600 steps); it is not an unlimited
no-render mode. Do not silently remove that bound for this trial.

[The completed observation](../reports/AUTHORITY-NO-GPU-20261117.md) reached
1,217 skipped-draw steps at 20 Hz with continued UI/MD callbacks. Steady X4 CPU
averaged 83.60% of one logical CPU; no saturated thread appeared in that short
window. This is a new-world observation on this machine, not a capacity claim
for Silver's hardware. Dynamic mesh updates failed repeatedly after several
seconds: investigate graphics allocation retirement before another native run.

## Sector ownership proposal

The user suggested assigning a whole occupied sector to one client to avoid
frequent ownership changes as a player's attention area moves. This is a
candidate to test, not an implemented policy. A sector can be the ownership
unit while the responsible X4 still uses multiple native attention levels.
Sector ownership does not require forcing every object into high attention.

The decisive engine requirement remains selective suppression of competing
simulation while keeping remote objects available to queries and state import.
`set_space_jobs_allowed` is not documented as a general simulation switch;
the [existing case](../tools/dev/AUTHORITY-SECTOR-JOBS-CASE.md) does not prove
one. Two distant players within a single sector must remain possible: one
owner's ordinary camera-relative simulation cannot simply be assumed to
provide both players' detailed combat.

Ship crossings, simultaneous trade against a shared account, disconnects and
checkpoint publication still need explicit ownership and completion rules.
Delegation to the local player's process is not work offloaded to a different
computer. Remote delegation can reduce host work only when the corresponding
host simulation actually stops.

The older lockstep attention study is useful evidence of engine coupling.
Its requirement for equal state on every peer at the same tick belongs to
lockstep. Our authoritative proposal does not inherit that requirement;
replicas may lag. That distinction does not by itself supply a mechanism for
stopping local AI, accepting results or transferring a live simulation.

## Immediate work and decision boundary

The bounded IPC diagnostic work below and the first GPU-free trial are
complete. Their observations do not satisfy stable-server acceptance.
Continue to measure world progress against wall time, CPU, and UI/MD callbacks;
retain startup and cleanup evidence. Do not remove guards or increase
deadlines merely to make a test pass.

The user clarified the deployment objective: the server must eventually run
on rented game-server hardware, naming Nitrado and 4NetPlayers as examples.
These are examples, not a selected product or authorization to rent/contact
a provider. GPU-free operation and unattended deployment are therefore
portability requirements. The short local observation does not establish a
remote CPU/RAM requirement, independent Steam startup, or hosting acceptance.

Retaining a CPU Vulkan implementation and a virtual display is technically
compatible with a GPU-free Linux target in principle. Removing all graphics
libraries is not itself required by absence of GPU hardware. The user has now
approved **GPU-free Linux with internal graphics libraries** as the next
development stage. Preserve resource lifetimes while suppressing scene
rendering; a stable implementation is still to be demonstrated.
Also distinguish an administrable Linux server from a managed
game-server plan: the reviewed [Nitrado FAQ](https://server.nitrado.net/faqs/index/)
and [4NetPlayers FTP documentation](https://www.4netplayers.com/en/wiki/allgemein/ftp-area/)
describe supported-game files/mods, not a general promise of arbitrary
executables or system dependencies. No provider prohibition or acceptance is
inferred from that documentation gap.

Software Vulkan and a virtual display may remain internally under this decision.
It does not authorize treating the current native experiment as a stable server
or claiming support for a hosting provider. The retired submission-discard
layer does not preserve copies or query semantics and must not be reused
unchanged.

Any decision to adopt sector-wide ownership, change the ownership of economy
or combat, or commit to a new server execution model must be discussed with
the user. A useful first selective-simulation experiment would involve a
single enrolled free ship, continued progress elsewhere, imported state, and
resumption of that ship. Its controls must demonstrate behavior rather than
merely acknowledge a setter. Do not rerun a complete multi-X4 scenario just
to investigate a local IPC failure.

## Bounded offline result

An actual localhost UDP test of the throttle receiver now queues valid
STARTED/STOPPED receipts and injects elapsed time into its external guard.
The receiver times out before reading STARTED, after sending GO exactly once.
This reproduces a possible failure mechanism, not the historical native
failure. Fixed call counts and elapsed times for external guards, socket-owner
checks and pumping are now included in the redacted uncertainty report.
Pump time includes its nested guard work; these counters do not cover every
part of the receiver or measure CPU time. Protocol, deadlines and ownership
checks are unchanged. All 16 tests in the impacted module passed; no full-suite
or X4 rerun was performed.

The retained full-suite run failed at the apply worker's **initial participant
HELLO ownership check**, before sample selection or a server resume. Both
stand-ins independently expired after 20 seconds, while the worker's 18-second
deadline started after process setup. A single diagnostic rerun of
`test_fourth_real_sample_is_selected` passed in 0.616 seconds without an
ownership rejection, so the historical failure's cause remains unproven.

The apply-worker tests now explicitly keep both stand-ins alive until their
parent closes a control pipe. Other users of the shared fixture retain their
existing lifetime unless they opt in. A regression leaves actual UDP HELLOs
queued for 21 seconds, checks the live processes and their socket ownership
through the production `/proc` checks, receives resume receipts, and verifies
clean exits on EOF. This removes a demonstrated fixture lifetime hazard without
changing production guards or deadlines. All 24 selected tests passed in
32.241 seconds using `python -m unittest discover -s tests -p
'test_authority_client*worker.py' -v` in the isolated worktree. The complete
suite has not been rerun and remains unverified.

## Design review for flight and combat, 4 December 2026

The design calls for friends to fly independently, fight, and return to one
shared world. A decision about what a pilot sees can have a different answer
from a decision about what the server saves. The changes proposed below need
the owner's agreement before they affect gameplay.

| Decision to revisit | Reason and proposed player experience |
| --- | --- |
| When the victim sees a hit | The shooter decides whether a round hit. The server applies accepted hits once, in order, against its current shield and hull. Our implementation also waits for a native health read before the victim sees its shield change. In one real reciprocal exchange that took 1.33 and 2.50 seconds from first socket write, after impact. The owner approved an internal trial on a well-shielded fighter. Show the victim the hit as soon as the server accepts it, temporarily lower the displayed shield, then reconcile in either direction when server X4 confirms the actual value. Hull, destruction and the saved state remain authoritative. The display must also recover if the victim changes seats or confirmation fails. [Duel timing](../reports/AUTHORITY-MOVING-PVP-20261204.md#projectile-flight-and-damage-latency-with-two-native-cockpits) |
| Where a pilot first appears after a gate | Verify the ship, sector and radar range, then consider placing it at the newer pilot position that also passed the range checks. The current two-step placement produced a measured 3.42 km change in 103 ms. The newer position already available to the server was 147 m from the next flight sample. The 147 m figure is a comparison on the recorded track. [Gate trace](../reports/AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md#combined-native-radar-receipt-and-placement-trace) |
| Five seconds of flight without a new sample | Preserve a short interruption without making a pilot disappear. Consider shortening the visible prediction when the trajectory becomes uncertain while retaining the pilot's seat. The recorded turn and braking comparison below quantifies the trade-off. A confirmed departure, a missed motion update and losing radar contact are distinct events. The five-second rule has not been shown to cause the measured gate jump. |
| Ownership of an entire occupied sector | Two friends can be at opposite ends of one sector with different nearby encounters. Opening the map can add an observer without adding a simulator. Keep background NPC simulation on the server and one writer per local encounter as the design target. Whole-sector delegation is an earlier proposal. It would also require evidence that the displaced server work actually stops. [Sector ownership](#sector-ownership-proposal) |

Keep the four-seat limit and the fifth player's session-full response.
Use two actual pilots for the first flight and firing acceptance. The trial
with one outstanding position per ship reached all twelve routes at a
modeled 80 ms RTT. At 120 ms the publisher replaced eleven of sixty samples
before transmission. This makes ten updates per second a target to evaluate
in play. It supplies no reason to delay a confirmed hit until the next
movement update. [Four-pilot measurements](../reports/AUTHORITY-COMPANY-MOTION-20261124.md#four-pilots-publishing-and-watching-each-other)

Keep the shared Company and account, exclusive player seats, pause and
confirmed save on last exit, and independent play in different sectors.
Retain the base-game, GPU-free GOG hosting requirement and the in-game join
menu. These address actual player or host needs. For purchases the existing
recovery distinguishes the pilot's testimony about the basket from proof
that money or goods changed hands, and never repeats the purchase. Asking
again even for a better price is a later UX choice. For NPC creation, an
acknowledgement from one slow client need not become a permanent barrier
for every other pilot. Keep the durable identity and reliable creation
event, and revisit delivery if the sequential trial blocks real play.
Neither policy explains the measured two-pilot damage delay.

The earlier 50, 250 and 300 m movement limits were experiments under
specific observation conditions. A ship that remains in reliable radar
contact should stay trackable at travel speed. The team can tune correction
sizes, receipt windows and test cadence against that requirement. A change
that permits a visible jump, temporarily shows an uncertain shield value,
alters who decides a kill or spends shared credits needs a design decision.
Keep the confirmed server undock before releasing the player's controls
unless play shows that the resulting wait warrants another decision.

In the subsequent Fedora GOG encounter two Linux cockpits pursued one
another and fired at 1.49 km. The opponent's first drop appeared about
2.10 seconds after the trigger in both cockpits. The shooter's first
local contact was readable at 0.92–0.94 seconds, and went to its first
socket write another 21–41 ms later. This run used the confirmed display
only. Faster delivery of old positions or a higher network tick rate
alone cannot remove the time spent waiting for X4 to confirm a hit.
In the four-pilot transport experiment all receivers obtained every
accepted position, with a median capture-to-callback delay of 84.5 ms
at 80 ms simulated RTT. That experiment ended before in-game playback.
[Reciprocal fire](../reports/AUTHORITY-MOVING-PVP-20261204.md#stock-pursuit-and-one-reciprocal-burst-with-twelve-fedora-workers)

The approved preview subsequently reached both target cockpits during one
real reciprocal Bolt burst. The auxiliary shield display preceded
matching native confirmation by 0.519 s and 0.857 s. The second report
spent 0.392 s from parsing to selection on Fedora, while the first
report was still being settled. A private loopback experiment sent the
second preview as soon as its place in the queue could be reserved.
With a deliberately delayed first operation it removed about 0.394 s
from the second preview. Revoking the queued shooter's grant then
showed the cost: the victim could see a temporary hit for which the
server never issued a damage command. Earlier preview of queued hits
is a separate proposal. The live trial used preview only after selection.
[Live preview and confirmation](../reports/AUTHORITY-MOVING-PVP-20261204.md)

In the recorded BBS turn and brake, we modeled loss of all subsequent
position messages at 22 different instants above 1,000 m/s. Holding the last
reported velocity gave median position errors of **27 m after half a second**,
**85 m after one second** and **2,496 m after five seconds**. The largest
five-second error was 5,199 m. These are counterfactuals on one maneuver.
No clients lost their connection for this comparison. Each estimate uses
the same 22 sender samples in one sector and helm window. The reference
interpolates between consecutive sender captures at most 250 ms apart. All
five comparison times (0.25, 0.5, 1, 2 and 5 s) had to fit within the flight
and have a valid reference. Source `pilot-1/native-ack.jsonl` in the
private 125 ms coast trial has SHA-256
`506d8c71822557c809a1542e5a4006bec6a9a57503af123f671a28c560de22cb`.
[Recorded travel maneuver](../reports/AUTHORITY-TRAVEL-TURN-20261204.md)

If prompt presentation still leaves the actual combat simulation too far
behind, a separate architectural option is to let the owner of the local
encounter resolve *all* its competing hits and report the resulting state
to the persistent server. This would change the earlier decision that
server X4 applies each shooter's hit to its current state. Handover during
a fight, overlapping NPC damage and an owner disconnect would have to be
resolved before adopting it.
