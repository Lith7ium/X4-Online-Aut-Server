# Internal Windows authority client diagnostic

This package runs the Windows fixture diagnostic with a matching authority test
server. A run observes the join, checkpoint, and participant control. Company
ship selection requires a matching server and client revision. The package is
for internal diagnostic trials.

## Prepare the Windows source checkout

Use Git, Python 3.11 or later, and Zig 0.15.2. Open PowerShell in the
organizer-supplied checkout for this trial. Compare the commit printed below
with the organizer's revision, then run the offline native-builder checks.
The menu revision contains `X4 Multiplayer.cmd` at the repository root.

```powershell
git rev-parse HEAD
python -m unittest discover -s tests -p test_native_build_output.py
```

Follow the [current DLL build steps](../tools/dev/AUTHORITY-WINDOWS-FIXTURE-CLIENT.md#build-the-current-network-dll)
to produce the two inputs for `-NetworkDll` and `-NetworkDllSha256`.
Use the same source revision as the server operator for a shared game test.

## Build the ZIP

Run this from the diagnostic checkout with Git and Python 3.11 or later.
Choose a committed revision containing the desired Windows client features.

```bash
python tools/make_authority_windows_client_package.py --ref HEAD \
  --out /path/to/new/x4-authority-windows-diagnostic.zip
```

To include the project-built UDP module, add `--recorded-network-dll` pointing
to the retained `x4lan_net_64.dll` from the
[November 18 build](../reports/AUTHORITY-WINDOWS-NETWORK-BUILD-20261118.md).
The builder checks that DLL's recorded SHA-256 and the selected revision's
two corresponding source digests. Otherwise the operator supplies a verified
current-source build when running the package. The ZIP reads committed Git
blobs, so checkout line-ending conversion does not change its inputs. The ZIP
records the source commit and the DLL provenance when bundled. Share the
printed ZIP SHA-256 with the tester. For the in-game menu, supply the host,
port and expected certificate fingerprint. Invitation-based diagnostics also
require the server's private `connection.json` through a trusted channel.
The package uses the tester's installed X4, Steam, and Python.

## Run on Windows

For the base-game Multiplayer menu, double-click **X4 Multiplayer.cmd**
in the extracted internal kit that includes the verified network DLL.
Follow [START-HERE.txt](../START-HERE.txt). The PowerShell commands below
remain available for invitation-based and other diagnostics.

In this checkout, `Join-Pilot.ps1` accepts `-MenuCockpitFlight`,
`-MenuMapMarker` and `-MenuCombat` for the corresponding internal menu
trials. With a compatible provider, `-MenuCombat` enables PvP gun reports
and incoming shield and hull updates in the cockpit. Native Windows
verification of cockpit damage readback is pending. The native two-pilot
menu flight has been verified on Linux.
[Menu trial options](AUTHORITY-NATIVE-CLIENT.md#start-from-the-multiplayer-menu)

For the internal radar trial, add `-CompanyRadarPlacement` to
`-MenuCockpitFlight`. It allows a first visible position correction after
a verified sector crossing. The provider needs the radar-contact,
Company-position and flight-trail options described in the
[Linux menu guide](AUTHORITY-NATIVE-CLIENT.md#start-from-the-multiplayer-menu).
Native Windows verification of this gate crossing is pending.

With `-MenuCockpitFlight`, a visible pilot can also jump to a fresh server
position when playback starts or resumes in the same zone. The client
checks the pilot, radar range and resulting position before following
the reported velocity. This recovery still needs an in-game Windows test.

For a round trip on the development checkout, use
`.\Join-Pilot.ps1 -TrialMenuTravel`. This includes the radar trial and
renews the observed route when a pilot returns to a sector. It requires
a compatible [travel server](AUTHORITY-NATIVE-CLIENT.md#start-from-the-multiplayer-menu).
Earlier Windows kits may lack this switch. The Linux rejoin used this
configuration. A native Windows round trip is pending.

On a private server running `--trial-coalesced-return`, the matching
development launcher also accepts
`.\Join-Pilot.ps1 -TrialMenuTravel -TrialCoalescedReturn`. Use both
switches to test a return when the pilot observed a short visit to
another sector but its positions never reached the server.

For [shared Company controls](AUTHORITY-NATIVE-CLIENT.md#shared-company-controls-on-a-private-test-world),
add `-TrialMenuCompany` to the menu launcher. This requests server-backed
trade, sales, fleet orders and confirmed undocking in one session.
Use a matching private provider and test save. Windows gameplay with
this combination still needs verification.

### Join the two-pilot flight and shield trial on Steam build 27093066

Extract the organizer's matching kit with its bundled, verified network DLL.
Start Steam, close X4 and open PowerShell in the folder containing
`Join-Pilot.ps1`. Run

```powershell
.\Join-Pilot.ps1 -StockSteamBuild 27093066 -MenuCockpitFlight -CompanyRadarPlacement -MenuCombat -TrialShieldPreview
```

Open **Multiplayer** in X4. Enter the server address and port and supply
the password if the host set one. Compare the fingerprint with the one
from the organizer before trusting the server. Choose a free Company ship.

For a saved server, choose **Open**, enter the password again and choose
**Connect**. To remove an address, choose **Open**, **Delete Server**, then
**Confirm Delete**. The client keeps the certificate fingerprint so it can
still warn if the server identity changes.

If **Multiplayer disconnected** appears, stop playing that local copy.
Choose **Return to Start Menu** and rejoin through **Multiplayer**.
While a sync or connection check is pending, keep X4 visible. The client
can only display the warning when X4 is processing interface updates.

The host must enable radar contact and position writing for arrivals, flight
trails for cockpit playback, and the two-pilot shield-burst and shield-preview
trials for provisional shield feedback. A Windows operator still needs to
verify the complete sequence over the internet. Use **Return to Start Menu**
to leave and **Exit to Desktop** to close X4. The launch report records the
verified executable hash and the number of admitted sessions.

### Other internal trials

For the isolated one-pilot NPC salvo trial, run
`.\Join-Pilot.ps1 -MenuCombat -TrialPveTargetIndex 943`. Use the registry
index supplied by the host for that world. In the MFQ-419 test save it is
943. Select the corresponding visible ship in the cockpit and fire the stock
Bolt Repeater. The provider must have the ordered-hit and NPC shield-salvo
trials enabled for that ship. A native Windows firing test is still pending.

For an internal Windows timing comparison, run
`.\Join-Pilot.ps1 -MenuCockpitFlight -TrialMotionWake` against a provider
started with `--flight-trail-trial`. The optional switch lets motion
traffic wake the client between its regular polls. Omit it for the
100 ms polling baseline.
The private `-TrialNativeMotionWake` switch additionally wakes on the
verified cockpit's local movement socket. Use it independently of
`-TrialMotionWake` in an in-game menu session with Company motion.

Extract the ZIP and open PowerShell in `x4-authority-windows-diagnostic`.
Use Python 3.11+, running Steam, the pinned Windows executable from Steam
build 23660954, and the server's private `connection.json`. Close X4 first.
The 9.00 version label alone is insufficient. If the launcher rejects
`X4.exe`, give the installed size and SHA-256 it reports to the test organizer
so they can identify a matching kit. The actual `Documents\Egosoft\X4` root
must already exist.
By default it creates profile `45841` and stops if that path already exists.

If X4 reports `checkpoint_extensions_unavailable` after the download, check
which DLCs the hosted world requires. The base-game flight uses the bundled
four-fighter checkpoint. A world saved with required DLCs can have the same
9.00 version and still be unavailable to a base-game pilot.

For a Company pilot using the advanced launcher, add `-FreshCompanyProfile`
to the flight command. It creates the first unused launcher
profile, starting with `45841` and then checking the reserved Company test
IDs. Occupied profiles can stay in place. The run report records the selected
`profile_id`. If every reserved slot is occupied, setup stops before joining.

An interactive Company launch reads the active Steam account's X4 graphics
settings into the new test profile. You can also pass the full path to your
normal `config.xml` with `-GraphicsConfig`.

Compare the archive SHA-256 with the build operator's value. The optional
connection check contacts both authenticated server services with the supplied
file. It can run before opening X4.

```powershell
python .\tools\dev\authority_connection_check.py --connection-file C:\X4Test\connection.json

.\tools\run_authority_windows_client.ps1 `
  -ConnectionFile 'C:\X4Test\connection.json'
```

During the join, the console emits one `pilot_progress` line per confirmed event.
A ship reservation identifies the selected registry index. The world marker
and cockpit control each have a separate native receipt. The server's accepted
reply confirms `participant_admitted` and can grant Company movement for the
selected ship. `first_local_resume_confirmed` records X4's first confirmed
resume after the final session check. The local motion stages distinguish
a datagram with the expected prefix, an X4-owned sender, and a valid pose
for the selected ship. `first_own_sample_acknowledged` records the server's first
acknowledgment of a local movement sample. `first_remote_pose_received`
records an incoming pose for another ship in the selected view. The final
console JSON includes `confirmed_stages` on success and on failure.

If a Windows session ends with an exception or a handled Ctrl+C, look for
`result.json` in the private run directory. When counters are available,
the launcher tries to save them after closing the workspace. A partial
report has `status: failed`, `success: false`, an error type and selected
counts for movement, observation, combat or cockpit health. A missing
count means it was unavailable. The report excludes raw log lines,
exception messages, credentials, ship positions and hit details.

An early startup failure, forced termination or unavailable run directory
can leave no report. A handled disconnect that brings the player back to
the menu does not by itself end the launcher. Each new menu join clears
the previous attempt's diagnostic counters.

Without `-Game`, the launcher checks Steam's configured libraries for
X4 Foundations. Pass `-Game 'D:\SteamLibrary\steamapps\common\X4 Foundations'`
to select a specific installation. The same pinned executable check applies
in both cases.

`-WorkRoot` is an existing writable directory on the game drive. The default
is the parent of the X4 installation. Each invocation picks fresh sibling
view and run paths there. The Python workspace creates them with private ACLs
and preserves them after the run.

Add `-ChooseCompanyShip` when the operator confirms that the packaged client
and server both support company ship selection. Use an interactive PowerShell
terminal so the Python client can read the choice. After admission, a Company pilot stays connected until they exit X4.
The join and individual network operations still have time limits.
For a timed diagnostic, pass `-ObserveSeconds` and `-TimeoutSeconds`
to set the observation and total run durations (up to one hour). Omit the flag for the
ordinary fixture join. For a source-only package, add `-NetworkDll` with the
trusted Windows UDP module path and `-NetworkDllSha256` with the hash supplied
by its trusted builder. The [fixture guide](../tools/dev/AUTHORITY-WINDOWS-FIXTURE-CLIENT.md)
covers the current-source DLL build, connection file, and retained artifacts.


For an internal base-game flight with visible remote cockpit movement, use a
matching package and a server with Company motion enabled.

```powershell
.\tools\run_authority_windows_client.ps1 `
  -ConnectionFile 'C:\X4Test\connection.json' `
  -BaseGameOnly -CompanyMotion -CompanyCockpitPlayback
```

Select a free ship at the terminal prompt. The same command applies to the
two- and four-Pulsar worlds. With matching builds, automatic cockpit
playback gives visible pilot ships priority over idle Company ships in
its three slots. The server sends the active pilots' ship indices and
your cockpit checks local visibility. Older providers use HUD and proximity.
After admission, motion uses a separate stream through the pinned TLS endpoint.
Target a Company ship in the cockpit or select a rendered Company ship on
the open map. Both views can stay active
while the map shows another sector. The player result records sent movement
counts and a `company_observer` section with native confirmations by view.
A confirmation identifies the remote pilot's sample and the local hull that
X4 matched. Native Windows flight and visible playback require separate
gameplay verification. The temporary motion credential stays
in memory.

For an internal flight tracking active pilots automatically, the development
branch supports `-CompanyMotion -CompanyCockpitPlayback -CompanyCockpitContinuousPlayback`.
The [continuous cockpit playback guide](AUTHORITY-SERVER-PACKAGE.md#continuous-cockpit-playback-on-the-development-branch)
covers acquisition, travel speed and the five-second prediction deadline.

### Try native velocity in the receiving cockpit

For an organizer-led comparison on a matching build, use the advanced launcher.

```powershell
.\tools\run_authority_windows_client.ps1 `
  -ConnectionFile 'C:\X4Test\connection.json' `
  -BaseGameOnly -FreshCompanyProfile -CompanyMotion -CompanyCockpitPlayback `
  -CompanyCockpitContinuousPlayback -CompanyCockpitNativeVelocity
```

The velocity switch applies X4's native velocity to visible remote ships in
the receiving cockpit. It requires automatic Company cockpit playback and a
fresh Company profile, and is off unless requested. Continuous playback
reproduces the setup used in the isolated Windows trial with a scripted
sender. The launcher leaves the optional flight-trail and radar-placement
experiments off unless requested separately.

### Try an opt-in Company purchase

Use a matching Windows package and a private `connection.json` from a provider
started with `--company-purchases`. Add `-CompanyPurchases` to the PowerShell
command above and select your reserved Company ship. Open Trade from the
stock Docked menu, choose a single ware and quantity, review the offer, and
confirm once. The server must also see the ship at that station's external
trading berth with its Company NPC pilot aboard and an empty order queue.
Isolated native tests verified individual water purchases by WRN-302 (7354)
at BIM-169. The provider processes purchases serially and waits for native
confirmation and a committed ledger entry before a following order. The
Windows cockpit flow and consecutive orders still need live verification.
Reopen and review the stock offer before confirming again after any price
change, including a lower price. If the server refuses the booking because
it cannot verify the berth, needs a captain, or is busy, resolve the issue
and reopen Trade before submitting a fresh basket.

Add `-CompanyTradeView` alongside `-CompanyPurchases` to see the server's
offers, shared balance and available cargo space in the stock trade window.
For a sale, the host also enables `--company-sales` and you add
`-CompanySales` on Windows. Dock at a station buying a ware you carry,
choose one ware and confirm the quantity once. Reopen Trade to refresh
an expired sell offer. The sale and the refreshed balance have been
observed on Linux. This Windows flow still needs an in-game test.

If the game says it is awaiting reconciliation, leave the request pending.
With the original local basket record, the same Windows account and device
can answer fresh server checks even after reconnecting in another Company
ship. Use the same server certificate and Company registry. A pilot-reported
notice records the basket amount you saw. Native confirmation is required to
verify the actual debit, balance and cargo. A missing local record leaves the
purchase unresolved. The server retains supported purchase decisions with its
verified checkpoints. This route has offline integration coverage. A live
two-player Windows purchase awaits verification.

If you disconnect while waiting for a receipt, reopen the Company trade
window after rejoining. Check the balance and cargo before ordering again.
A confirmed purchase can be saved even if its receipt missed your cockpit.

For the separate server-confirmed departure experiment, use a matching
build that lists `-CompanyUndockTest` in addition to `-CompanyPurchases`.
The previously distributed `d0756d51` Windows package predates this
option. Native Windows departure still needs verification.
[Departure test instructions](AUTHORITY-SERVER-PACKAGE.md#try-server-confirmed-undocking-after-a-purchase)

### Observe a short cross-sector flight

For the older parked-ship fixture, the Windows observer chooses WOO-831 (1970)
and the Linux pilot chooses WRN-302 (7354). After both cockpits are admitted
and the session resumes, the observer opens WRN's sector on the stock map
and selects WRN. Keep that selection while the pilot flies briefly and stops.
Allow the player sessions to finish normally.

In the Windows result, `company_observer.slots.map.last_confirmed` shows
the latest confirmed sample, which may already be stationary. The same
slot's `last_nonzero_velocity_confirmed` preserves the latest confirmed
sample that carried a nonzero velocity, including its ship, sector,
generation, sequence, clocks, position and velocity. It is `null` until a
matching sample is confirmed in that slot. In builds with sender receipts,
the pilot's result records the last sample acknowledged by the movement
service under `company_motion.last_acknowledged_sample`. The field
`last_nonzero_velocity_acknowledged` retains the last acknowledged sample
with a nonzero velocity even after the pilot stops. Each field first appears
after its corresponding acknowledgement. Match the registry epoch, ship
index, generation and sequence when comparing a sender receipt with a
confirmation from the observer. This measures delivery to the selected local
hull. Verifying visible motion also requires a later read of its actual pose.

### Two-pilot cockpit playback

Use this invocation with the original two-Pulsar seed to select KHI-630
(1074) and follow the other pilot in HVC-420 (1073). For the four-Pulsar
world or another checkpoint, use the two pilots' indices from the offered
ship list.

```powershell
.\tools\run_authority_windows_client.ps1 `
  -ConnectionFile 'C:\X4Test\connection.json' `
  -BaseGameOnly -CompanyMotion -CompanyShipIndex 1074 -CompanyCockpitPlaybackIndex 1073
```

Start with both ships near their saved positions in the same sector. Target
the other pilot on the HUD, then clear the target once movement is visible
and check that playback continues within radar range. The map remains
separately selectable. The game log records `AUTH_COMPANY_COCKPIT_READBACK`
with the active HUD or radar mode. If the other pilot disconnects during
steady flight, check that the visible ship stops receiving corrections within
five real seconds of the last usable sample. Two-machine validation is pending.

The provider report lists each reserved ship under `company_motion_participants`.
During a flight, compare that ship's `max_source_step_metres` (largest change
between consecutive positions in the same sector) and `max_reported_speed_mps`
with the observing game's `AUTH_COMPANY_COCKPIT_READBACK` entries.
A zero measures a stationary sample or pair. A null means the provider had
no eligible pair of positions or no reported velocity for that measurement.

### Capture native hits on the admitted ship (diagnostic)

`-CombatCapture` records hits while you control the Company ship you selected.
In the example below, replace the work directory with an existing directory
on your game's drive and use a ship index from your own world.

```powershell
.\tools\run_authority_windows_client.ps1 `
  -ConnectionFile 'C:\X4Test\connection.json' `
  -WorkRoot 'D:\SteamLibrary\steamapps\common' `
  -FreshCompanyProfile -CompanyShipIndex 1074 -CombatCapture
```

After X4 stops, the launcher reads the verified pilot log and writes
`combat-capture-receipt.json` in the private run directory. Its
`combat_capture` result names the checkpoint ID, SHA-256, registry
epoch, reserved ship index, receipt path and captured damage sequences.
If the diagnostic fails, `receipt_error` records the error type.

Keep the receipt and the original pilot log together. On the provider,
`tools/dev/authority_combat_hit_evidence.py` checks the capture window
and the ship identities in the offered save. Pass `--capture-epoch`
and `--piloted-ship-index` to verify all hits in one scan.

To rebuild a receipt from a retained log, run the packaged utility. Take the
four values from the `combat_capture` block. The utility never overwrites an
existing receipt:

```powershell
python .\tools\dev\authority_combat_capture_receipt.py --checkpoint checkpoint-... `
  --sha256 ... --registry-epoch ... --piloted-ship-index 1074 `
  --log "$env:USERPROFILE\Documents\Egosoft\X4\45851\x4authority.log" --out C:\X4Test\receipt.json
```

### Run the isolated HUD playback diagnostic

Use an isolated world and matching playback-capable packages. Get both pilots
into the same sector and within cockpit sensor range. The observer flying
WOO-831 uses `-CompanyMotion -CompanyHullPlaybackIndex 7354` as the motion
and playback options, then selects WRN-302 in the cockpit HUD. For other saves,
use the registry index offered for the other pilot's company ship.

The trial follows that existing ship and reads its position back on a
later game update. It excludes the locally controlled ship and map-only
selections. If motion data stops arriving while the ship remains visible,
the observer can predict for up to five real seconds from the last complete
sample using its measured velocity. The experiment limits each position
correction to 50 m. After five seconds the ship receives no more position
corrections until a newer complete sample from the same pilot passes the
cockpit and distance checks again. An ordinary socket close during play
uses the same local timeout as an interrupted link. The server releases
the departing pilot's seat immediately. A pause, a lost HUD binding or a
confirmed change of pilot ends the trial. The native log records the first
position readback and the first readback showing at least one metre of displacement under
`AUTH_COMPANY_SHIP_PLAYBACK_READBACK`. The Windows game path awaits a
two-machine trial.
