# Linux authority client

## Start from the Multiplayer menu

In the extracted internal Linux kit, open **X4 Multiplayer.desktop** from its
own folder. Confirm your file manager's launch prompt if shown. Keep the
shortcut alongside the kit files. The launcher uses the native Steam
installation and reads only graphics settings from the normal X4 profile.
It starts the game in a separate profile with its own saves. Choose
**Multiplayer** in the X4 main menu, add the host and port, enter a password
if required, and compare the server fingerprint before accepting it.
Choose a free Company ship when the server offers its current world. For a
return visit, pick the saved address. X4 remembers the certificate and asks
again if the server identity changes. **Exit to Start Menu** leaves the
session. Open **Multiplayer** again from that menu to select a server in the
same X4 process.

To remove a saved address, choose **Open** next to it, then **Delete Server**.
Check the saved host and port before choosing **Confirm Delete**. The client
keeps the certificate fingerprint so it can still warn about a changed server.
Enter the password on each visit. **Save Server** saves only the address.

If **Multiplayer disconnected** appears in flight, further actions in that
copy of the game will not reach the server. Return to the start menu and
rejoin through **Multiplayer**. The notice repeats until you leave the
world. **Connection unconfirmed** and **Waiting for multiplayer sync**
are temporary warnings. Keep X4 visible while another pilot joins.

You may see **Multiplayer session ended** on return if X4 released its
local control socket before the start menu appeared. The launcher also
ends the session if it can no longer verify that socket. If this happens
while flying, return to the start menu and reconnect. Only the server
can confirm that it saved the world.

When the server offers movement, the normal shortcut sends your flight and
follows visible Company pilots in your cockpit. For an internal timing trial,
start `tools/run_authority_pilot.py --trial-motion-wake` to let arriving
movement wake the client while it waits for a control message.
Use `--trial-native-motion-wake` to wake on the admitted cockpit's
process-verified local movement socket. The two switches can be enabled
independently in a menu session with Company motion.
To select the pinned native GOG installation explicitly, pass
`--game '/path/to/X4 Foundations/game'` with the directory containing the
`X4` executable.

The development launcher also offers opt-in menu trials. Use
`--menu-cockpit-flight` for continuous cockpit movement with native velocity
on a server started with `--flight-trail-trial`. Use `--menu-map-marker`
to mark a selected ship's received position on the map. Use `--menu-combat`
to send eligible gun contacts to a combat-enabled server. On Linux this trial
also requests the selected pilot's shield and hull from the server. It binds
those updates to the ship and session confirmed at admission. Two Linux
menu clients confirmed the full 22- and 16-hit salvos in a reciprocal flight.
The first shield loss appeared 2.49 and 3.67 seconds after the respective
trigger. The final values appeared after 4.84 and 5.93 seconds.
[Native cockpit and server measurements](../reports/AUTHORITY-MOVING-PVP-20261204.md)

For the internal gate-exit trial, combine `--menu-cockpit-flight` with
`--menu-radar-placement`. Enable `--flight-trail-trial`,
`--radar-contact-trial` and `--company-ship-positions` on the provider.
When X4 verifies that the remote ship has entered the observer's sector
and radar range, its first fresh position with velocity can produce one
visible jump. The client then follows the reported flight.

When cockpit playback starts or resumes for an already visible pilot,
the client can also correct a gap larger than 50 m in the same X4 zone.
Both positions must be inside radar range. The pilot's latest server
update must include velocity and have arrived within 250 ms. X4 must
confirm the new position within 3 m before velocity playback starts.
This recovery has passed offline tests only.

For the internal round-trip test, start one of these from the project root.

| Pilot | Command |
|---|---|
| Linux | `python3 tools/run_authority_pilot.py --trial-menu-travel` |
| Windows PowerShell | `.\Join-Pilot.ps1 -TrialMenuTravel` |

Use the multiplayer menu with the base game and automatic cockpit
playback. Select a free Company ship. This option enables the flight
trail, continuous cockpit playback, both movement wakeups, native
velocity up to 5,000 m/s, local zone crossings, radar placement and
renewal of the observed route after a sector change. It leaves combat
and experimental delay compensation off. To include combat, add
`--menu-combat` or `-MenuCombat` on a combat-enabled server.

The matching provider trial uses `--company-motion`,
`--company-ship-positions`, `--flight-trail-trial`, `--radar-contact-trial`,
`--trial-radar-pilot-placement` and `--trial-live-pilot-radar`. Use a
private copy of a supported world. The Linux round trip used two
independent Linux pilots. Windows still needs a native round trip.

For the optional short visit test, keep the travel options above and add
`--trial-coalesced-return` to the provider and the Linux pilot. Add
`-TrialCoalescedReturn` to the Windows pilot. This lets the observer
start a new flight path if X4 sampled another sector but no position
there reached the server before the pilot returned. A gap without such
a measurement is insufficient. Only offline replays and local socket
tests have exercised this option so far.

[Recorded gate-exit comparison](../reports/AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md#rechecking-the-gap-before-playback-on-4-december)

On Windows, `-MenuCombat` enables both hit reports and incoming shield
and hull updates for the selected pilot. The receiver's file handling
and session binding passed portable tests. An in-game Windows readback
is still outstanding.

### Shared Company controls on a private test world

| Pilot | Start from the development checkout |
|---|---|
| Linux | `python3 tools/run_authority_pilot.py --trial-menu-company` |
| Windows PowerShell | `.\Join-Pilot.ps1 -TrialMenuCompany` |

Use the in-game Multiplayer menu with a matching TLS provider running
`--company-purchases --company-sales --company-fleet-orders --company-undock-test`.
The pilot requests all four capabilities and the current market view
before downloading the save. An incompatible provider can refuse the join.
These options can accompany the travel trial. Older launchers may lack them.

If the menu says **Company controls unconfirmed**, the connection did
not confirm the requested Company features after ship selection. A
provider with different options or an interrupted connection can cause
this. Check the provider settings with the host and reconnect. The
menu keeps the server address and clears the password. The failed
attempt stops before downloading the save.

Use a copy with a Company ship at a verified trading berth and an NPC
captain. Open **Trade** to see the server balance and offers. Reopen
the window after a transaction. The stock **Undock** button waits for
the server. The departure test requires a confirmed trade in the current
admission unless the provider can verify a previously saved berth and
trade with `--trial-saved-berth-undock`. Use **Fly and Wait** on an
unreserved Company ship with a captain to test fleet orders.

## Invitation and diagnostics

Run from the project checkout as your Steam desktop user. The server operator
provides an owner-only `connection.json` containing the endpoint, pinned TLS
fingerprint and access credentials. The server must offer format-3 checkpoints
and enable company ship selection. Install the same official DLC as the server
and use the pinned native X4 9.00 install, Steam, Python 3, bubblewrap and a C
compiler. The launcher builds the project's UDP module locally.

The Linux authority pilot also accepts native Steam build `27093066` for
internal trials. A pilot on this build joined a native Fedora GOG server over
the LAN, loaded its checkpoint and took the helm of Company ship 1077.
The session confirmed position and velocity delivery from this pilot.

```sh
tools/run_authority_client.sh \
  --connection-file /private/connection.json \
  --game '/path/to/X4 Foundations' \
  --out .local/player-01
```

The terminal lists the free company ships and keeps the offer alive while you
choose. Use `--company-ship-index N` to request a known free index. The server
reserves the selection while the client downloads and verifies the checkpoint.
X4 loads a read-only copy in a disposable windowed profile. The client checks
the live checkpoint marker and full registry. Its admission claim follows a
correlated cockpit-control receipt for the chosen ship and a paused-state
receipt. Close the game window or press Ctrl-C in the client terminal to leave.
The default one-hour run limit includes joining.

Add `--company-motion` when the server operator has enabled company motion.
After admission, the launcher opens a separate stream to the same pinned TLS
endpoint and publishes samples for the reserved ship. The run result records
movement counts. The temporary motion credential stays in memory.

The client uses the current authenticated X11 or Xwayland `DISPLAY` by default.
Use `--display :N` when launching on another authenticated local display.
The launcher isolates the game's file lock and profile from any local server
process. It keeps the chosen display socket available inside the sandbox and
only stops processes belonging to its own launch. Outputs are retained in the
new private run directory. Use a fresh run name to reconnect.

This path supplies native client admission and server-directed pause/resume.
A remote Internet run and a native same-host server-and-client session through
this entry point still need verification.

## Internal native client diagnostic

`tools/dev/authority_client_native.py` keeps one authenticated pinned-TLS offer
connection alive through verified download, private-profile X4 load, marker/pause
observation, cooperative claim and server-directed pause/resume polling. The main
thread owns X4 and the client owner. A joined background thread serves TLS only.
No local server or coordinator is constructed. The staging-only CLI is unchanged.

A bounded native Linux observation passed on 17 November 2026: downloaded
checkpoint load, inspected marker, cooperative admission and one confirmed
server-directed resume/pause cycle. The server engine was simulated and TLS
was local. See the [evidence and limits](../reports/AUTHORITY-NATIVE-CLIENT-20261117.md).

```sh
python tools/dev/authority_client_native.py --internal-native-client \
  --game '/path/to/X4 Foundations' --display :1 --out .local/new-native-client \
  --host SERVER --port 4433 --fingerprint CERTIFICATE_SHA256 \
  --shared-key-file /private/key.hex --file-token-file /private/token.hex --slot 1 \
  --native-library /private/x4lan_net.so --native-library-sha256 LIBRARY_SHA256 \
  --timeout 600 --active-seconds 60 --keepalive-interval 5
```

Requires the pinned Linux executable, bubblewrap, an existing local X11 display,
readable `XAUTHORITY`, Steam identity and an explicitly hash-pinned existing native
UDP library. It never builds/downloads executable code. Secret-file formats match
the staging CLI. Keepalive requires matching server support and an interval below
its idle timeout. The output must be new and inside this checkout's `.local`.
The entire offered download/copy finishes before X4 starts; native save and probe
files are mounted read-only. Normal X4 profiles are never mounted writable.
The owner's copy operation also verifies the staged save. Do not repeat that
state transition or change the verified file's metadata before admission;
the claim checks its complete fingerprint, including change time.

A retained checkpoint may require its archived saved-state MD script. Only when
independently verified, supply `--archived-identity-fixture FILE`,
`--archived-identity-fixture-sha256 SHA256` and `--expected-content-sha256 SHA256`.
The generated private `content.xml` must match that pin. Exactly the checked script
bytes are copied/protected. No remote mod fetching or fixture UI observation is
added. The server/harness owns checkpoint provenance and content compatibility.
The expected checkpoint marker is never injected into the native configuration.

Success requires ordered ticket-bound load-request, native inspected-marker and
observed-pause receipts, accepted cooperative claim, at least one confirmed
server-directed native control, valid final evidence and confirmed owned cleanup.
Results expose separate server pause/resume confirmation counts, admission state,
fixed failure phase/type/code, fixture installation and cleanup failures. An
accepted claim alone is not session success. `exact_loaded_file_proven` remains
false. This does not establish playable multiplayer, Windows or Internet behavior.
Increase `--active-seconds` for a later explicitly authorized bounded session;
Ctrl-C stops only owned processes. Uncertain native operations are not retried.

Owned X4 cleanup finishes before client/TLS release and lock removal. Cleanup
failure prevents success and retains the private lock when cleanup is uncertain.
Downloaded/partial files and private logs remain for inspection; outputs are never
automatically deleted, reused or loaded into a normal profile.

An additional private playback path is documented in
[Buffered client playback](AUTHORITY-CLIENT-PLAYBACK.md). It requires an explicit
pinned configuration and a Python driver callback; the default CLI above remains
load/control only. Use a current, independently smoke-tested native UDP library:
a digest pin alone does not establish the required `socket.pending` capability.
See [the playback integration evidence](../reports/AUTHORITY-CLIENT-PLAYBACK-20261117.md)
for the failed attempts and bounded one-ship success with a private motion-control
intervention; these are not a passed gameplay test.
