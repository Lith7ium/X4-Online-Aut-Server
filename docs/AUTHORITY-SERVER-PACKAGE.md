# Linux authority server and player source package

This is the source package for an isolated recovered X4 internal test. The
package contains the server, Linux player and pinned TLS gateway, plus the Lua
and MD files they install into disposable profiles. The package also contains
the UDP module source. The provider can use a module compiled when the package is built. The archive contains no X4
executable, game data, saves, Steam state, credentials or vendored runtime.
It uses the project's noncommercial terms and notices in the archive root.

## GOG on a headless container host

The managed server runs the Linux GOG game in an unprivileged x86-64 container.
The operator supplies the matching game installation and a writable volume
for the world, checkpoints and TLS identity. Xvfb and software Vulkan run
inside the container. Players open **X4 Multiplayer**, choose **Multiplayer**
in the X4 main menu and enter the server address, TCP port and optional
password. The first connection asks them to confirm the server fingerprint.

A Linux Steam pilot used that menu to take the helm on a Fedora GOG server
running under rootless Podman. The same client process ran throughout the
join. When the last pilot left, the server paused and saved the world.
The hosted Docker service and native Windows pilot still need field tests.
[Container setup and environment variables](../tools/hosting_trial/CONTAINER-INTERNAL.md)

**CPU sizing for a trial.** On the Fedora laptop, one stationary test pilot
and four llvmpipe workers advanced the world by 0.67 game seconds per real
second. With twelve workers the same scenario reached 0.99 and the server
averaged 10.28 logical CPUs over 30 s, with median cgroup memory of 6.18 GiB.
When two native pilots were connected, twelve llvmpipe threads accounted
for 9.73 of the 10.40 logical CPUs used by X4 in one 16 s sample. Measure
game time against real time on the operator's CPU allocation before sizing
a four-player instance. Reducing the virtual screen and configured game
size to 10×10 left the actual X4 window at 1280×720 and produced the
same CPU demand. [Fedora measurements](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#rendering-workers-simulation-speed-and-cpu-demand) · [10×10 comparison](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#server-display-size-on-fedora)

**Optional GOG software rendering setting.** Set
`X4_AUTHORITY_GOG_FSR1_PERFORMANCE=1` in the environment of
`tools/run_authority_server.sh`, or in the managed container's environment
file. This requests stock FSR 1 Performance in the disposable CPU-only
GOG provider profile. Omit the variable to keep the default. The provider
result records `provider_upscaling_requested`. That field describes the
profile request. Active mode and support depend on the running X4 build
and Vulkan device. On the Fedora laptop, this option with the native
launcher's `--trial-llvmpipe-four-workers` flag used 3.58 logical CPUs
and 6.14 GiB median cgroup memory at 0.999 game seconds per real second
with one stationary test pilot. With two connected native pilots, a
180 s interval including an approach and a short Bolt salvo averaged
3.70 logical CPUs and used 7.21 GiB median cgroup memory. The native
simulation ran at 0.999 game seconds per real second. [Measured FSR configurations](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#stock-fsr-1-in-the-software-rendered-game) · [Two-pilot sample](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#a-stock-salvo-delivered-over-the-victims-combat-connection)

For a recorded Bolt salvo on the same laptop, X4 confirmed the batch of
20 follow-up hits in 1.11 s with four workers and 0.82 s with twelve.
These are individual server receipt times from two scripted pilots.
[Combat timing comparison](../reports/AUTHORITY-MOVING-PVP-20261204.md#rendering-workers-and-damage-receipts)

For private measurements, the native server launcher accepts
`--trial-llvmpipe-workers 4` or `--trial-llvmpipe-workers 8`. The original
`--trial-llvmpipe-four-workers` remains an alias for four. Omit both
switches for Mesa's default. The server X4 process and its children
inherit the setting. The rendering preflight and pilot profiles stay unchanged.

On a disposable world only, `--trial-llvmpipe-no-raster` requests Mesa's
[`LP_NO_RAST`](https://docs.mesa3d.org/envvars.html#envvar-LP_NO_RAST)
for server X4 after the ordinary CPU Vulkan check. This leaves X4's
graphics command submission in place. Rendering results and queries may
change. The field `provider_no_raster_requested` records the request.
It cannot establish driver behavior or simulation equivalence. The
option is off by default and independent of the worker count.
With two moving Linux pilots this mode averaged 2.98 logical CPUs
over 310 s and peaked at 7.19 GiB of sampled group memory.
This covers one scene on one Fedora laptop.
[Two-pilot measurements](../reports/AUTHORITY-MOVING-PVP-20261204.md#two-moving-cockpits-with-the-mesa-trial-15-december-2026)

## Supported distribution

The native provider accepts two Linux x86-64 installations. It identifies
the executable before launching X4.

| Provider | Distribution build | Runtime |
| --- | --- | --- |
| GOG X4 9.00 (611726) | `59740224715189014` | Runs without a Steam client |
| Steam X4 9.00 | `23660954` | Requires the hosting user's authenticated native Steam client |

Two native Bazzite Steam clients on build `27093066` joined one Fedora GOG
server over the LAN through the multiplayer menu. They flew simultaneously
in Black Hole Sun V and Argon Prime. Both final positions were present in
the server save. Across the second join the first pilot went about four
minutes without a flight acknowledgement. Windows, four-player capacity
and commercial hosting require separate acceptance.
[Native GOG test results](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#two-native-joins-through-the-multiplayer-menu)

Previously distributed Steam-only archives still enforce their original
pins. See the [earlier stock build checks](../reports/AUTHORITY-HOSTING-TRIAL-20261202.md#public-steam-update-and-the-frozen-cpu-trial).

## Prepare the native host

Use an unprivileged Linux x86-64 account with Python 3.11+ and Bubblewrap
with user namespaces. A source-only archive also needs `cc` and libc
development headers on the provider. Install `Xvfb`, `xauth`,
`xdpyinfo`, `vulkaninfo`, `/usr/bin/find`, Mesa lavapipe and the Linux runtime
libraries required by X4. For the Steam provider, keep the native Steam client running and authenticated
under the same account. The supervisor checks that `~/.steam/steam.pid` names
that account's live `steam` process. Close existing X4 instances before the test.

For GOG, pass the installer’s `game/` directory, containing `X4` with SHA-256
`29c0d9ba16685ab1bf813fbabc2a4806e73acd60b610e5b8887f13ab7f4fcbf1`.
For Steam, use build 23660954 with executable SHA-256
`113f73d74570084f6ce18a659b365009eccf579fb66dbabb5dad2b1718045f20`.
It mounts the game and compatible installed DLC read-only. Keep the host's
normal Steam and X4 profile in place. The current two-Pulsar seed uses the
base game. Start the provider and both clients with their base-game-only
option. The older format-3 test seed used these official extension directories:

```text
ego_dlc_boron     ego_dlc_mini_01   ego_dlc_mini_02   ego_dlc_pirate
ego_dlc_split     ego_dlc_terran    ego_dlc_timelines  ego_dlc_ventures
```

The local Steam manifest reports 34,930,397,255 bytes for the game installation
used to build this seed. Provision a complete matching Linux installation
including its game data and bundled libraries. The provider package and seed
are separate downloads.

Extract into a directory owned by the operator and create the private working
directory.

```sh
tar -xzf /path/to/x4-authority-test-server.tar.gz
cd x4-authority-test-server
mkdir -m 700 -p .local
```

## Restore the disposable test world

Obtain the separate private format-3 seed ZIP from the test owner. Restore
it into a fresh directory under `.local`. The tool checks the seed's file
hashes, checkpoint marker and saved registry evidence.

```sh
python3 tools/dev/authority_portable_seed.py restore \
  --archive /path/to/private-format3-seed.zip --out .local/source-run
```

If the test owner supplies an ordinary confirmed supervisor fixture instead
of the format-3 ZIP, stage its source files with this layout.

```text
.local/source-run/
  result.json
  checkpoints/
    CURRENT
    CONFIRMED
    checkpoint-<id>/
      manifest.json
      save.xml.gz
  case/
    home/.config/EgoSoft/X4/45841/content.xml
    extensions/x4_lan_lab/md/
      authority_checkpoint_marker.xml
      authority_identity_fixture.xml
```

For a stopped provider with a format-3 registry snapshot, keep the same
layout plus `authority_ship_registry.xml` and
`authority_registry_availability_snapshot.xml` in the MD directory.
Keep the original `result.json`, `content.xml`, MD files and checkpoint
from the **same** stopped run. The server verifies the registry receipt
and content selection on restart. Copying only the checkpoint directory
and its two pointers is insufficient. Preserve any Company purchase
ledger attached to that checkpoint as well.

The saved marker, proof, script bytes and installed DLC selection must pass the
existing recovery checks. Keep source writers stopped. A normal player save or
a bare save file cannot bootstrap this supervisor. If the test owner supplies
the original pinned experiment fixture, preserve
`.local/authority-tcp-recovery-01/checkpoints` and its original proof layout.

## Launch the provider test

Run from the extracted `x4-authority-test-server` directory after staging the
verified fixture. Use a new output path for each run.

```sh
tools/run_authority_server.sh \
  --game '/path/to/X4 Foundations' \
  --store "$PWD/.local/source-run/checkpoints" \
  --out .local/provider-run-01 --timeout 1800 --require-registry-snapshot
```

Use `--require-registry-snapshot` for the portable format-3 seed. Omit it for
the ordinary fixture shown above. The saved DLC selection must match the
licensed game installation.

For a world that should still accept pilots the next day, add
`--persistent` to the provider command. The last departure pauses and
saves the world. The provider then waits for the next connection. In this
mode `--timeout` bounds startup. To shut down the provider, send SIGTERM
to its process or use Ctrl+C in its foreground terminal. Before restarting,
check the successful run's `result.json` for its `final_checkpoint_id`. If
present, use that run's `checkpoints` directory as `--store`. An empty run
that produced no checkpoint uses the previous source again. Always choose a
fresh `--out` directory.

### Automatic restart on a native Linux host

For a persistent format-3 world, replace `--out` with
`--world-directory`. Create a dedicated, owner-only directory once
under the provider's `.local` directory, separate from the seed.
Keep the original `--store` and the same world directory on every
launch. For example, to check a local installation before serving:

```sh
mkdir -m 700 .local/co-op
tools/run_authority_server.sh --game '/path/to/X4 Foundations' \
  --store "$PWD/.local/source-run/checkpoints" \
  --world-directory "$PWD/.local/co-op" --persistent --base-game-only --preflight
```

For the actual launch remove `--preflight` and include the normal
gameplay and TLS options. Keep the same certificate, private key and
access settings for returning pilots. Keep those files outside the
world directory. The native provider holds an exclusive directory lock
until shutdown. Preflight checks the source without allocating a run.

The first launch starts from the seed. Each launch reserves a fresh
`runs/run-NNNNNN/world` output. A clean stop with a confirmed save
advances the source. A clean run with no new checkpoint and an empty
checkpoint directory preserves the previous source. Stopping during
startup can leave an incomplete run. The server refuses to skip it,
so preserve the directory for inspection before attempting recovery.

Back up the seed, all runs and `latest-run` together while the server
is stopped. Keep their contents unchanged. Startup time grows with
the number of saved runs because the server verifies the history.
The container operator manages its own read-only history separately.

The wrapper starts a private Xvfb display. Before launching X4 it checks the
device list and Mesa software Vulkan inside the game's Bubblewrap namespace
and records the Vulkan probe in `.local/provider-run-01/software-vulkan.log`.
It detects Xvfb on `PATH` and the system lavapipe ICD. To specify installed
alternatives, pass `--xvfb /absolute/path/to/Xvfb` and
`--vulkan-icd /absolute/path/to/lvp_icd.json`.

The default publishes a private loopback `endpoint.json`. For a remote
fixture client, append `--tls-bind`, `--tls-port`, `--tls-advertise`,
`--tls-certificate`, `--tls-private-key` and `--tls-shared-key-file` to the
same provider command. Use a client-reachable advertised address and keep
the generated `connection.json` private.
See the [TLS settings](../tools/dev/AUTHORITY-RECOVERED-LOOPBACK-SERVER.md#optional-tls-gateway-for-the-windows-fixture-client).

Company sessions accept up to four concurrent pilots, including a host who
plays. A dedicated server avatar uses no pilot slot. A fifth pilot sees
`Session Full` before admission can pause the world. A pilot who leaves
releases their slot and ship.

A reservation identifies one ship in the shared fleet. For example, when a
pilot reserves WRN-302, their local X4 and the server each load WRN-302
from the checkpoint. The registry connects the local game objects across
processes. The server's saved ship carries the cargo, accounts for the trade
and retains the NPC assignment. The client supplies the human's flight input.

A pilot can reserve a Company ship with an assigned NPC captain. If the
captain is still completing a trade, the client can verify the player's
arrival aboard the reserved ship as a passenger while the world is paused.
After the session resumes, the client waits for X4 to allow the captain to
leave the pilot's chair. Local flight updates and purchases require X4 to
report that the human controls the ship. The existing captain remains aboard.
An empty ship can still be flown. Server flight-position writes currently
require an empty NPC helm.

A native Linux client joined as a passenger, received a resume and
acquired the helm on the same reservation. The loopback test host ran the
usual transfer and participant controls with simulated world operations. [Native seat takeover results](../reports/AUTHORITY-COMPANY-CAPTAIN-TAKEOVER-20261125.md)

For undocking after a trade, the agreed behaviour is to hold the client
at the berth until the server confirms departure of the reserved ship.
A queued order or a completed purchase receipt is insufficient to release
the local flight controls. This departure handshake is under development.

## Server positions for reserved Company ships

Use `--company-ship-positions` (also accepted as `--company-pose-trial`) to
apply a pilot's flight samples to their reserved ship. Admission and movement
use the same Company ship catalogue from the confirmed checkpoint. This also
works with the catalogue from a subsequent save. Before writing a position,
the server checks the current reservation, registry binding, ownership, seat
and sector in the live game. It reads the resulting position back through MD
and the native UI. After a position write, the provider allows four seconds
from the first verification request for both readings to confirm the expected
position. Subsequent read-only checks share that deadline. A sector change requires the same pilot to have reported
both the old and new sector. The server locates the reserved ship, transfers
it once and checks its position in the destination sector. A pilot's first
sample after joining cannot by itself trigger a transfer. A later
`--verify-company-pose` checks the saved positions against the recorded
movement after a cold start. The ordinary `--company-motion` option alone runs the relay. The human
flight used that relay. [Two-pilot flight report](../reports/AUTHORITY-BASE-GAME-HUMAN-FLIGHT-20261124.md)

In a separate native Linux trial, two synthetic pilots each sent one position
sample through the normal admission and motion channels. The provider
acknowledged both. HVC-420 moved 120 m along the sector X axis. After a cold
load, the native MD and UI readers both returned the requested position with
0 m error. KHI-630 remained at its original saved position after a requested
160 m move in the opposite direction. The run recorded no cause for the
missing second move.

A follow-up on `3d103f8a` recorded both native server phases with the
same two synthetic pilots. The first KHI-630 sample expired in the queue
after 3.145 seconds while X4 inspected, moved and verified HVC-420. With
continuing flight samples, HVC-420 finished 480 m and KHI-630 finished
520 m from their respective starting positions. After a cold load of
checkpoint `5bbb18fafd344559b8e32c79cfe93809`, MD and UI independently
reported zero metres of error for both. This measured server persistence.
Movement on a human pilot's screen still needs an independent client test.

On `601545f6`, a fresh native Linux provider started from that saved
generation. Two synthetic pilots reserved the same ships again and sent
new flight samples. After the last departure, the paused MD/UI readings
and the positions independently read from the next confirmed save agreed
for both ships (`checkpoint-4a14017bcb6741df8743143a6080e410`).

On `35567bf4`, two synthetic TLS pilots started together in the saved
world. HVC-420 stayed at (20720, 100000, -1340) in
`cluster_06_sector002_macro`. KHI-630 reported a sector change and the
native provider verified one transfer to `cluster_06_sector001_macro`.
After the last pilot left, KHI-630 was at (31520, 115000, -3960). Both
ships' MD and UI position readings matched the saved coordinates with
zero measured error. The confirmed checkpoint was
`checkpoint-90a606d278ee438b9d2d3f9fc63be0c6`. A fresh GPU-free Linux
X4 process then loaded that checkpoint. Both the UI and Mission Director
read back each ship in its saved sector with 0 m of position error. A gate
crossing in a real cockpit and its appearance to another pilot remain to be
tested.

For new pose trials, `company_pose_trial.application_drops` in `result.json`
counts observed discards and keeps the latest ship index, source sequence and
seconds since server acceptance under `by_reason`. The `last_reason` field
identifies the most recent discard across all reasons. `queued_expired` records
samples that reached the three-second freshness limit while waiting.
`queued_reassigned` and `queued_evicted` record removal on ship reassignment
and queue capacity eviction. Reasons beginning with `before_inspect_` or
`after_inspect_` distinguish expiry from a batch or running-window
invalidation at the named check. A disconnect can leave an already accepted
sample eligible until expiry or reassignment. Routine replacement of a
pending pose with a newer sample from the same ship is excluded.

### Internal pilot attitude trial

On a disposable copy using the development checkout, add
`--trial-company-attitude` to `--company-ship-positions`. Use pilots
that report yaw, pitch and roll in version 4 motion samples. The provider
skips position updates from older clients in this trial. Existing pilot
and server packages do not gain this option automatically.

The trial applies the pilot's orientation on movement and sector transfers.
A turn at the same position also triggers a write when the rotation differs
by more than 0.1°. Only translations and confirmed sector transfers count
as evidence of travel. Check `company_pose_trial.turns_verified` separately.
X4's native UI supplies the angle readback. The server still checks XYZ
through both Mission Director and the UI.

After at least one confirmed movement write and a final save, keep the
provider's original result alongside the checkpoint. Run the existing
`--verify-company-pose` mode on a copy. It automatically checks the recorded
angles if present. It installs a read-only cue and reports
`angular_error_deg` for each checked ship. An older position-only result
cannot establish orientation after reloading.
[Flight and orientation evidence](../reports/AUTHORITY-COCKPIT-ATTITUDE-20261125.md#orientation-after-rejoining-hvc-420-on-15-december-2026)

### Stationary pilots and saved position checks

For an internal stationary pilot trial, add `--trial-stationary-pose-successor`
to `--company-ship-positions`. If a same-sector inspection outlasts its
sample, the writer can use the newest fresh sample from the same connected
pilot while the world is running. Every accepted update since the inspected
sample must report the same XYZ and zero velocity. A movement interruption,
reassignment or sector transition ends eligibility. The provider reports the
inspected and replacement sequences in `company_pose_trial.last_stationary_successor`.
An actual write still needs the ordinary independent X4 position readback.

Provider reports from development revision `5a98e84a` also include
`last_accepted_position` for each entry in `company_motion_participants`.
It contains the sector, XYZ in metres and the running window of the last
accepted sample. It is `null` when the pilot sent no accepted sample.
Compare it with the native paused readback and the position in the final
checkpoint. A GOG run acknowledged 4,665 samples from a pilot while the
final save still contained that ship's starting position.
[Verified save discrepancy](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#receiver-velocity-above-2500-ms-on-the-gog-lan)

Development checkouts from `10285e53` can compare all reported pilot
endpoints with the final confirmed save offline. After the server exits,
run the following command using the paths from that run.

```sh
python3 tools/dev/authority_saved_company_positions.py /path/to/result.json /path/to/checkpoints
```

Exit code 0 means the observed pilots matched within one metre. Code 1
identifies at least one difference. Code 2 means the available evidence
was insufficient. The JSON includes a result for each observed ship.
The check resolves an undocked ship directly in its sector or in a
translated zone. Older reports, a reassigned ship and unsupported
coordinate frames can yield an indeterminate result. A ship that moved
under a later fleet order can legitimately differ from the last pilot
position.

## Starting ships for human flight tests

Choose the private two- or four-fighter seed when setting up a fresh test world.
Both start with **Pulsar Vanguards** in Black Hole Sun V. The pair starts 3 km
apart. The four-ship formation starts at the corners of a 3 km square.
Each fighter has six Bolt Repeaters Mk2, three Paranid combat engines Mk3,
a Teladi shield Mk3 and combat thrusters Mk3. The server avatar stays on a
station. Each pilot chooses a free ship from the shared Company at join.
Both Linux launchers take `--base-game-only`. The Windows PowerShell launcher
takes `-BaseGameOnly`. To generate a new four-fighter world with the development
tool, pass `--fighter-count 4` to `tools/dev/authority_vanilla_genesis.py`.
[Fighter equipment definition](../tools/dev/fixtures/vanilla-flight/libraries/loadouts.xml)

For internal boarding tests, add `--boarding-transport` to the genesis
command. It places a Company M transport with an NPC captain and eight
marines near the fighters before the universe census. The genesis result
records its code and sector under `vanilla_boarding_transport`. After
`--bootstrap-registry-snapshot` produces a confirmed format-3 checkpoint,
verify its saved registry entry and crew from the development checkout.

```sh
python3 tools/dev/authority_boarding_transport_evidence.py \
  --store "$confirmed_store" --checkpoint "$checkpoint_id" --sha256 "$checkpoint_sha256" \
  --code "$transport_code" --sector "$transport_sector"
```

### Earlier Timelines test world

This older fixture requires Timelines and uses
`ship_ter_s_xperimental_01_a_macro` for both seats.
For seed preparation, the [shared shuttle loadout](../tools/dev/fixtures/human-flight/libraries/loadouts.xml)
is the fixed equipment definition from the LAN flight tests. It fills all
six gun mounts with Gamma HEPTs, both engine mounts with Frontier engines
and the shield mount with a Frontier Mk5 shield. It includes Mk3 combat
thrusters, Mk2 docking and scanner software, flight assist, targeting and
trade software.

Start with the private parked format-3 archive from the November 24
WOO-831 / WRN-302 trial. Use a fresh directory for each run and keep the
source stopped. Set `game` to the pinned installation and `parked_archive`
to the archive's absolute path.

```sh
mkdir -p .local
python3 tools/dev/authority_portable_seed.py restore \
  --archive "$parked_archive" --out "$PWD/.local/shuttle-source"
tools/run_authority_server.sh --game "$game" \
  --store "$PWD/.local/shuttle-source/checkpoints" \
  --out "$PWD/.local/shuttle-prepare" --company-shuttle-pair prepare
tools/run_authority_server.sh --game "$game" \
  --store "$PWD/.local/shuttle-prepare/checkpoints" \
  --out "$PWD/.local/shuttle-verify" --company-shuttle-pair verify
```

Check `success` in both runs' `result.json`. The prepare run creates and
saves the pair. The verify run loads that checkpoint in a fresh X4 process
and reads the two hulls. Both runs use disposable profiles. The cold result
records each ship's code and index under `company_shuttle_pair.pair.ships`.
Copy the two verified indices into the Linux and Windows invitations, with
each observer targeting the other pilot's index. Check both seat choices and
mutual cockpit targeting with the actual clients.

Export the stopped preparation after the cold run succeeds. Use this private
archive for ordinary hosting.

```sh
python3 tools/dev/authority_portable_seed.py export \
  --source "$PWD/.local/shuttle-prepare" --archive "$PWD/.local/shuttle-pair.zip"
```

## Prepare the parked server avatar for the two-ship test

Use the specific confirmed two-ship format-3 seed supplied for this experiment.
The supervisor verifies its checkpoint identity before preparing a fresh copy.
Both modes use the provider's private software-rendered display. They run once
without opening a game-session listener or publishing `connection.json`.

Prepare from the restored seed, then run the read-only check from the stopped
preparation output. Keep the preparation directory until verification finishes.

```sh
game='/path/to/X4 Foundations'
tools/run_authority_server.sh --game "$game" \
  --store "$PWD/.local/source-run/checkpoints" \
  --out .local/station-park-prepare --park-server-avatar prepare
tools/run_authority_server.sh --game "$game" \
  --store "$PWD/.local/station-park-prepare/checkpoints" \
  --out .local/station-park-verify --park-server-avatar verify
```

Check both `result.json` files for success. The verify run reloads the parked
avatar and checks that the two Company ships remain available. It leaves the
prepared checkpoint unchanged. Use the prepare directory for the separate
portable export. Restore that archive normally and host without
`--park-server-avatar`.

```sh
python3 tools/dev/authority_portable_seed.py export \
  --source "$PWD/.local/station-park-prepare" \
  --archive "$PWD/.local/parked-two-ship-seed.zip"
```

## Join the two-ship Company test

Use matching server and client builds. For the base-game flight world,
start the provider with ship positions enabled. Substitute the server's LAN
address and public hostname, the private TLS files, and the ports from your
router's forwarding rule. The example forwards external TCP 47001 to 47448
on the server.

```sh
tools/run_authority_server.sh --game '/path/to/X4 Foundations' \
  --store "$PWD/.local/source-run/checkpoints" --out .local/flight-01 \
  --persistent --base-game-only --company-ship-positions \
  --tls-bind SERVER_LAN_IPV4 --tls-port 47448 \
  --tls-advertise PUBLIC_HOSTNAME --tls-advertise-port 47001 \
  --tls-certificate /path/to/server-cert.pem --tls-private-key /path/to/server-key.pem \
  --tls-shared-key-file /path/to/shared-key.hex
```

Control, save downloads and movement use the same advertised TCP port.
Supply `connection.json` to the testers over a private channel. Once this run has saved a confirmed
checkpoint and shut down cleanly, start the next one with
`--store "$PWD/.local/flight-01/checkpoints" --out .local/flight-02`.

On the Linux player machine, use the pinned X4 installation and matching DLC.
Start from a local X11 or Xwayland display with readable Xauthority. The
launcher creates a disposable profile and keeps the game window on that
display. For a base-game Company session, use the interactive pilot launcher:

```sh
python3 tools/run_authority_pilot.py --connection-file /path/to/connection.json \
  --game '/path/to/X4 Foundations'
```

If you are hosting and playing on the same PC, start the provider first and
wait for its invitation. Then start the pilot from the desktop session.
The pilot uses a fresh case and a separate in-game lock. The launcher
prevents an accidental second interactive pilot for the same Linux account.
For a planned diagnostic with multiple independent cases, use
`tools/run_authority_client.sh` with an explicit fresh `--out` for each case.
For the accompanying flight and combat trial, pass `--flight-and-combat`
to the interactive launcher when the server operator confirms matching options.

On Windows, run the matching player package from PowerShell.

```powershell
.\tools\run_authority_windows_client.ps1 `
  -ConnectionFile 'C:\X4Test\connection.json' `
  -BaseGameOnly -CompanyMotion -CompanyCockpitPlayback
```

On Linux, keep the connection file owner-readable only (`chmod 600`). Use
the ship prompt on either platform to select a free ship from the server's
checkpoint. The same commands apply to the two- and four-Pulsar worlds.
With matching builds, the server sends the registry indices of the other
active pilots. Your cockpit checks local visibility and gives those ships
priority over idle Company ships in its three observation slots. A visible
pilot you target gets first priority. Position updates still require a
visible ship. Older providers use HUD and proximity selection.

Interactive Linux and Windows pilots use their own X4 graphics settings in
their private test profiles. With multiple regular profiles, select the
desired `config.xml` using `--graphics-config PATH` on Linux or
`-GraphicsConfig PATH` in PowerShell. A new pilot profile with no saved
preferences uses X4's display defaults.

The Linux launcher allows up to an hour to connect and join. Once admitted,
close X4 or press Ctrl+C in the launcher terminal to leave. For a timed run,
add `--timeout SECONDS` (up to 3600), which covers both joining and playing.

With matching observer builds, the player can target a company ship in the
cockpit and select another company ship on the open map, including in another
sector. The cockpit target has to remain within sensor range and high
attention. The map selection has to appear in the native rendered list.
When a remote pilot occupies an observed hull, the movement channel forwards
its current sample. The receiver records a confirmation after X4 matches the
same hull again. On exit, `company_observer.slots.cockpit` and
`company_observer.slots.map` in the player result give the counts and last
confirmed sample for each view. Each slot also retains
`last_nonzero_velocity_confirmed` after a later stationary sample arrives.
For the separate relay-only test, see the
[two-pilot flight procedure](https://github.com/Lith7ium/X4-Online-Aut-Server/blob/experiment/authoritative-server-20261115/docs/AUTHORITY-WINDOWS-CLIENT-PACKAGE.md#observe-a-short-cross-sector-flight).

### Continuous cockpit playback on the development branch

For an internal flight comparison, pass `--trial-provider-motion-wake`
to the provider or to `run-operator.py start-network`. This asks the
server to process incoming pilot movement before its next control tick.
It is off by default and requires no pilot flag. Check
`provider_motion_wake_early_polls` in the completed server result to see
how often it ran. The [two-client comparison](../reports/AUTHORITY-MENU-COMPANY-20261215.md#waking-the-server-on-pilot-input)
measured faster delivery on a LAN. Playback delay remained visible in
position measurements. The smoke command does not accept this option.

To compare playback timing in the private multiplayer menu, run the
provider with `--flight-trail-trial`. Use the same provider wake setting
in both runs. The [Linux flight comparison](../reports/AUTHORITY-MENU-COMPANY-20261215.md#travel-drive-after-rejoining)
enabled `--trial-provider-motion-wake` for both. On the observing pilot,
use one of the following commands for the 125 ms trial.

- On Linux use `tools/run_authority_pilot.py --menu-cockpit-flight --trial-arrival-compensation`.
- On Windows use `.\Join-Pilot.ps1 -MenuCockpitFlight -TrialArrivalCompensation` (pending a Windows run).

Omit the arrival compensation flag for the 150 ms baseline. The trial
logs `buffer_ms=125 arrival_limit_ms=50` in X4 cockpit observations.
It limits the timing adjustment to 50 ms. It does not enable sector
crossings or change the speed limit. Pilots already using
`--trial-menu-travel` or `-TrialMenuTravel` can add the same timing
flag without also specifying the cockpit flight flag.

For the internal four-pilot test, add `--trial-independent-ship-receipts`
to the provider's Company motion options. Start observing Linux pilots
with `tools/run_authority_pilot.py --trial-independent-ship-receipts`
or Windows pilots with `.\Join-Pilot.ps1 -TrialIndependentShipReceipts`.
Use the in-game multiplayer menu to join. Each observer can then have
one position awaiting confirmation per visible ship, up to three ships.
When an older provider declines the request, the pilot reconnects using
one outstanding position in total.

The pilot's `company_motion.last_bound_snapshot_credit` records the limit
agreed on its last successful observer connection. The provider's
`peak_snapshots_awaiting_receipt` for that participant counts how many
distinct ships actually awaited an acknowledgement simultaneously.
Compare these with the cockpit readbacks to distinguish delivery from
movement rendered in X4. [Four-pilot transport measurements](../reports/AUTHORITY-COMPANY-MOTION-20261124.md#four-pilots-publishing-and-watching-each-other)

For the optional movement latency trial, pass `--trial-motion-wake`
to the Linux pilot or `-TrialMotionWake` to the Windows PowerShell
launcher with Company motion enabled. A readable movement socket wakes
the active control wait. The pilot services control first and then drains
movement through the existing channel. The frozen `1f376d25` clients
predate this option.

For an internal flight with matching builds, add `--company-cockpit-continuous-playback`
to the Linux client command above or `-CompanyCockpitContinuousPlayback` to the
PowerShell command. Both require the ordinary motion and automatic cockpit playback
options. Each pilot who wants to observe the other this way enables it locally.

Once the cockpit has identified a visible teammate, it uses fresh positions to
correct the displayed flight path. Between reports it advances the ship using
the last measured velocity in metres per real second. A ship moving at 1,500 m/s
can legitimately advance 600 m in a 0.4 s frame gap. The earlier 300 m recovery
experiment applied to a one-time realignment. A tracked ship in continuous mode
can cover that 600 m in one update. If samples fall silent, prediction ends five
real seconds after receipt of the last complete sample. Losing sight of the ship
or receiving a withdrawal of the pilot's authority ends the corresponding writes
as soon as the cockpit processes that change.

Version 4 also carries orientation. The observer interpolates between measured
attitudes and holds the last one during silence. This trial updates the ship's
pose in X4. In a two-pilot Linux travel run, stock target range and bearing
changed while the stock target-speed display stayed at zero. [Flight and braking measurements](../reports/AUTHORITY-HUMAN-PLAYTEST-20261126.md#travel-drive-and-braking-with-two-v4-clients)

For the receiving cockpit's native velocity trial, add
`--company-cockpit-native-velocity` to an automatic Company cockpit launch.
On Windows use `-CompanyCockpitNativeVelocity` with `-FreshCompanyProfile`.
The isolated Windows trial used continuous playback with a scripted sender.
The velocity switch is independent of the optional flight trail and radar
placement.

An over-cap native velocity STOP dispatch logs one
`AUTH_COMPANY_COCKPIT_VELOCITY_CAP_STOP` line. Match its `lease` and
`request` to the native `AUTH_COMPANY_COCKPIT_VELOCITY_STOP` receipt when
present. The diagnostic includes the selected rate norm and the proposed
output norm compared with the cap, in m/s. The source-clock norm is available
for a direct source rate or reconstructed from a known positive clock
adjustment. Missing source data is marked `unavailable`. For interpolated
rates, the source sequence identifies the rendered sample's endpoint.

### Two-pilot cockpit playback

For a controlled test, use the following commands with the original two-Pulsar
seed. Linux selects HVC-420 (1073) and follows KHI-630 (1074). Windows selects
KHI-630 and follows HVC-420. For the four-Pulsar world or another checkpoint,
use two distinct indices from the offered ship list.

```sh
tools/run_authority_client.sh --base-game-only --company-motion \
  --connection-file /path/to/connection.json \
  --game '/path/to/X4 Foundations' --out .local/player-run-02 \
  --company-ship-index 1073 --company-cockpit-playback-index 1074
```

```powershell
.\tools\run_authority_windows_client.ps1 `
  -ConnectionFile 'C:\X4Test\connection.json' `
  -BaseGameOnly -CompanyMotion -CompanyShipIndex 1074 -CompanyCockpitPlaybackIndex 1073
```

The cockpit observer requires an empty NPC helm and no assigned captain on
each observed ship. Map interest and the five-second motion timeout operate
independently of cockpit playback.

1. Join both cockpits and wait for the server to resume. Keep both ships in the
   same sector, within radar range, and near their starting positions.
2. Target the other pilot on the HUD. Have that pilot fly a short pass, then
   clear your target and check that the ship continues moving while it remains
   on radar. Swap roles and repeat on the other machine.
3. Open the map and select a Company ship independently. Check
   `company_observer.slots.map` in the launcher result for map receipts when
   the selected ship has a live pilot.
4. To check sample loss while the hull remains visible, have the other pilot
   disconnect during steady flight. Position predictions stop within five
   real seconds of the last usable sample. Check the receiving X4 log for
   `AUTH_COMPANY_COCKPIT_READBACK` with `mode=hud` and then `mode=radar`.
   Compare the last recorded position after loss with a later observation.
   Ordinary corrections are limited to 50 m, with one guarded alignment
   allowed on reacquisition after loss or withdrawal.

The initial playback bind also checks the 50 m bound. Establish the view before
the other pilot flies away from the receiver's saved position. Two-machine
validation is pending.

For the isolated same-sector playback trial, the Linux observer can also
pass `--company-hull-playback-index 7354` with `--company-motion`. Choose
WOO-831 as the local ship and target WRN-302 in the cockpit. Match the index
to your own world if using another test save. The ordinary map observer
continues to cover the selected remote sector. Both the trial receiver and
the provider must support the opt-in loss notifications.

## Record hits on a Linux pilot's ship

For the experimental primary-gun transfer, enable `--company-motion` and
`--company-combat` on the TLS provider and Linux pilot. On Windows use
`-CompanyMotion` and `-CompanyCombat`. Use the same connection file and
public TCP port as for ordinary flight. The combat stream uses the pilot's
current ship admission. On the server, X4 applies accepted damage to the
registered target in arrival order and returns its shield and hull values.
The sender retries the same report IDs after a lost reply.

When two pilots hit each other, each can have both a receipt and an
independently verified shield update waiting. After sending a complete
receipt, the server can send the update immediately. A partial write
keeps its place on the stream. The server checks admission and freshness
again before starting the update.

For an internal provider run, `--trial-ordered-gun-hits` also enables the
combat channel. With this option the provider can process multiple hits
from one pilot's frame in one X4 update. Each hit has its own server order,
target and receipt. The provider reads the final shield and hull of every
affected ship. If X4 proves a group made zero writes, the server may check
each hit individually. A missing or incomplete native confirmation leaves
the potentially applied hits unresolved and stops further damage writes.
The pilot uses the ordinary combat option. The [native server
experiment](../reports/AUTHORITY-SHIELD-REPLAY-20261126.md) records which
parts of this path have been exercised in X4.

With Company combat enabled, the optional provider flag
`--trial-provider-damage-wake` lets the control loop wake when the local
X4 impact socket becomes readable. The same loop still processes control
disconnects before checking the reply. Each native request can wake the
loop once per control interval. Periodic polling remains available for
late or unrelated datagrams. This does not change X4's update frequency,
receipt deadlines, or the pilot protocol.

For a private NPC duel, use one ready pilot and an operational NPC from
the confirmed base-game checkpoint. For MFQ-419 in the HVC-420 test world,
add `--base-game-only --company-motion --observe-registered-npc 943 MFQ-419
--trial-ordered-gun-hits --trial-npc-shield-salvo` to the provider.
On the Linux menu launcher, add `--base-game-only --company-motion
--company-cockpit-playback --company-combat --trial-pve-target-index 943`.
On Windows, use `.\Join-Pilot.ps1 -MenuCombat -TrialPveTargetIndex 943`.
Select the visible freighter and use the stock Bolt Repeater Mk2.

The pilot sends the directly observed hit immediately. If both builds
support the longer NPC salvo, the pilot can send up to 63 matching
shield debits together. Older providers use groups of up to 32. Each
hit has its own receipt. The shooter result records the selected NPC
index and negotiated `npc_tail_limit`. The provider's
`AUTH_COMPANY_GUN_TAIL_TIMING` records elapsed time from native dispatch
to the first hit callback, terminal callback and local receipt enqueue.
Those intervals include scheduling in X4. [NPC trial and live evidence](../reports/AUTHORITY-NPC-SHIELD-SALVO-20261204.md)

For the private PvP test, a shooter may keep tracking shield changes when
X4 reports a hit on a part of the target ship. On Linux use
`tools/run_authority_pilot.py --menu-combat --trial-pvp-target-component`.
On Windows use `.\Join-Pilot.ps1 -MenuCombat -TrialPvpTargetComponent`.
Both require the provider's Company motion and combat services. Enable
`--company-pvp-shield-burst` on the provider. The pilot option is off by
default and cannot be combined with a PvE target or a connection file.
Both X4 ownership checks must identify the same target. A matching part
does not add another hit. Look for `AUTH_PVP_SHIELD_COMPONENT_CONFIRMED`
in the shooter's X4 log, then compare the debit count with server receipts.

For a private two-pilot trial, `--trial-paired-shield-salvos` also requires
`--trial-ordered-gun-hits` and `--company-pvp-shield-burst`. When exactly
two pilots have loaded the same running world and control ships in the same
sector, the server can send an entire qualifying frame to X4 at once. The
first hit must be a directly reported 26-point Bolt hit. Every following
entry must refer to that hit and the same target. X4 checks that the shield
covers the entire frame, then verifies each stock hit before applying the
next. The target receives the final shield reading and the shooter receives
one receipt per hit. A proven zero-write refusal allows the original direct
hit to take the ordinary path. Its inferred extras are rejected. An
uncertain native outcome stops further damage writes for the session.

The separate private `--trial-opposite-directs` uses the same ordered-hit
and Company PvP opt-ins. It can submit two reciprocal direct reports already
queued from two current pilots in one X4 update. Both ships must have at least
26 shield points before the first stock call. The eligible weapon is the stock
S Bolt Repeater Mk2 (`weapon_gen_s_gatling_01_mk2_macro`), whose contact maps
to 26 damage in [the Company combat source](../src/authority/company_combat_source.py).
[Stock primary-gun contact evidence](../reports/AUTHORITY-COMPANY-BURST-REPLAY-20261126.md#direct-contacts-from-two-stock-primary-guns)
covers the Bolt and the 36-point Pulse profile. X4 checks the attacker and health
after each call. Independent final readings for both ships must agree with the
native receipts before either hit is confirmed. An uncertain outcome fences
further damage writes.

On the four-worker Fedora GOG server, both direct hits were confirmed at
1.08 s. The separate-operation comparison took 1.26 and 2.46 s.
[Native reciprocal hit comparison](../reports/AUTHORITY-MOVING-PVP-20261204.md#two-waiting-direct-hits-in-one-x4-update)

For the internal PvP shield trial, add `--trial-damage-readback-time`
alongside `--company-pvp-shield-burst` to time a cockpit update from
the server's independent final health read. X4 samples the server's
monotonic clock immediately before reading each living target. The
provider checks that the sample falls between dispatch and receipt for
that operation. If timing is unavailable, the two-second lifetime starts
at dispatch. The `pushes_with_native_capture_time` counter records how
many staged updates used a verified timestamp. For diagnosis, the same
option records the last 32 confirmed operations in
`company_combat_damage_pushes.recent_confirmed_operations`. Match their
`native_serial` to `AUTH_COMPANY_GUN_DISPATCH_TIME` in the server engine
log to separate queue time, native dispatch and final readback. These
timestamps share the server's monotonic clock. For each operation,
`pre_write_recipients` counts target ships without a matching combat
peer and reports which matching peers had an eligible damage subscription
before the stock write. The counts contain no player identifiers. [Measured two-pilot
salvos](../reports/AUTHORITY-GOG-PROVIDER-20261203.md#where-server-x4-spent-its-time-during-reciprocal-fire)

The first source supports X4's direct bullet-contact notification for
the unmodified vanilla S Bolt Repeater Mk2
(`weapon_gen_s_gatling_01_mk2_macro`). X4 throttles that notification,
so a sustained burst can produce more local hits than the server receives.
The pilot's launcher result includes the observed and confirmed report counts.
With the combat option enabled, an occupied and controlled Company cockpit
can request its own living ship's current shield and hull on the combat
connection. After a confirmed hit or a connection gap, the provider reads
the ship in X4. The client can correct either value upward or downward and
reads back the result from the game. During idle periods the client requests
a fresh native read after five seconds to pick up shield recharge and NPC
damage. Intermediate polls can reuse the acknowledged revision. A Windows cockpit applied lower and higher
fixture-supplied values in a native test. The full path from the authenticated
server to human Linux and Windows cockpits still needs a joint test.
In the pilot launcher's result, `company_cockpit_health.last_confirmed_readback`
records the server values alongside the local game's shield and hull, the
motion window and the revision. It appears after the first matching native
confirmation. The separate `delivered` count records delivery to the game.
When two confirmed snapshots of the same seat show a decrease in shield or
hull, `last_confirmed_decrease` keeps that pair even after the shield recharges.
The paired readings establish the change in health. Identifying the attacker
requires separate hit evidence.
Use this option on a disposable combat world.

Add `--combat-capture` to the normal Linux pilot command to record shield
and hull hits while the session is running and you control your reserved
ship. This local diagnostic uses the regular Company seat selection.
Its observations are available in the pilot's private run directory.

After leaving X4, take the checkpoint ID, SHA-256, registry epoch and ship
index from the launcher result's `combat_capture` object. Run the receipt
tool against that pilot's log, substituting the four values from the result:

```sh
python3 tools/dev/authority_combat_capture_receipt.py \
  --checkpoint "$checkpoint_id" --sha256 "$checkpoint_sha256" \
  --registry-epoch "$registry_epoch" --piloted-ship-index "$ship_index" \
  --log "$pilot_run/case/home/.config/EgoSoft/X4/45841/engine-output.log" \
  --out "$pilot_run/combat-receipt.json"
```

On the host, use the pilot's original log and the checkpoint offered at admission
to verify every captured hit in a single scan of the saved universe.

```sh
python3 tools/dev/authority_combat_hit_evidence.py \
  --store "$provider_store" --checkpoint "$checkpoint_id" --sha256 "$checkpoint_sha256" \
  --capture-epoch "$registry_epoch" --piloted-ship-index "$ship_index" --log "$pilot_log"
```

Add `--sequence NUMBER` to inspect one hit from the same capture window.
The report identifies which ship took damage in the pilot's own X4 instance.
The original log also records X4's separate `player_ship_hit` event when a
projectile strikes the watched ship. That event carries X4's attacker and
projectile fields. A damage callback can omit its attacker, so the report
keeps the callback's attacker separate from the ship's last known attacker.

To list the outgoing gun contacts recorded while the pilot held the helm,
use the same checkpoint and log.

```sh
python3 tools/dev/authority_combat_hit_evidence.py \
  --store "$provider_store" --checkpoint "$checkpoint_id" --sha256 "$checkpoint_sha256" \
  --capture-epoch "$registry_epoch" --shooter-ship-index "$ship_index" \
  --log "$pilot_log"
```

An empty `contacts` list means the capture was active on that ship and
recorded no matching contact. Add `--sequence NUMBER` to inspect a single
notification. X4 identifies the firing ship, target, damaged component and weapon in
this notification. The component and weapon handles belong to this
pilot's X4 process. X4 throttles the notifications during sustained fire.
Use the target's shield and hull callbacks to measure local health loss.
Overlapping volleys still need individual damage attribution.

## Observe a registered NPC in an internal test

Use matching provider and pilot builds of the NPC trial and an identified
operational NPC in the confirmed vanilla save. Both launchers need its
registry index and display code. In the HVC-420 cold-rejoin fixture,
index 943 is the Antigone freighter MFQ-419. These identifiers belong to
that world. At `e1c6a7bd` the Linux cockpit confirmed 51 server poses and
verified one physical correction with the separate alignment trial below.

- Add `--base-game-only --company-motion --observe-registered-npc 943 MFQ-419`
  to the pinned Linux provider and Linux pilot commands.
- On the Windows pilot, the corresponding PowerShell options are
  `-BaseGameOnly -CompanyMotion -ObserveRegisteredNpc @('943','MFQ-419')`.
  The Company ship selection still refers to the pilot's own seat.

One cockpit view checks X4's radar. The map view requires the selected ship
under the pointer in its sector. Only a current local observation can
acknowledge a server sample. This mode leaves the NPC under X4's local
control and records reception without changing its position on the pilot.
The provider samples the NPC during one running interval. After two seconds
without a fresh capture it ends the current movement stream. A fresh, ordered
capture of the same verified ship can open a new stream in that interval.
Its first position has no velocity. A pilot can receive subsequent positions
while its local radar or map still sees the ship. A world pause or loss of the
verified ship binding ends the observation.

Compare the provider's `registered_npc_observation` with the pilot's
`company_observer` by generation and sequence. A cockpit receipt confirms
which server position arrived for a locally visible ship. The separate
alignment trial below also checks a position change on the pilot.
[Native radar trial](../reports/AUTHORITY-REGISTERED-NPC-PAIR-LINUX-20261125.md#moving-positions-confirmed-by-the-bazzite-cockpit)

For the isolated HVC-420/MFQ-419 world, the Linux pilot can additionally
use `--trial-registered-npc-hold` with `--company-ship-index 1073`. After
the cockpit acknowledges its first server pose, this briefly holds the pilot's
local freighter and restores its NPC order. The provider keeps running the
freighter's original orders. In the X4 pilot log, look for `RESTORED` after
`HELD`, `CHECKED` and `RELEASING`. `UNCERTAIN` means release could not be
confirmed. Use a new disposable pilot copy for this test.
For one actual position correction on the disposable Linux pilot, choose
`--trial-registered-npc-align` as the trial option. Start from the same
confirmed world and use the same pilot and NPC indices. The cockpit waits
for a newer server sample after the hold check, verifies the target zone,
and checks native position and orientation after the write. A successful
run logs `ALIGNED` and later `RESTORED`. If `ALIGN_UNCERTAIN` appears, a
subsequent `RESTORED` confirms only the NPC order. The alignment trial
performs one correction per pilot process.
[Linux run and saved result](../reports/AUTHORITY-REGISTERED-NPC-PAIR-LINUX-20261125.md)

## Try a Company fleet order

Use matching provider and pilot packages from `1ad21866` for the stock map's
queue choices. Enable `--company-purchases --company-fleet-orders` on both
Linux launchers. On Windows use `-CompanyPurchases -CompanyFleetOrders`.
Orders use the pilot's authenticated control connection.

1. At the helm, select one registered, undocked Company ship with an NPC
   captain. All pilots share command of ships available for reservation.
2. Choose **Keep** or **Clear** in X4's order queue setting. The next
   context action uses the effective choice shown by X4.
3. Right-click a point in the selected ship's sector and choose **Fly and
   Wait**. Your own cockpit may be in another sector. Keeping orders appends
   the new destination.
   Clearing replaces orders X4 allows the player to cancel. Critical orders
   stay in the queue. Use a plain map point and the context menu. Group orders,
   priority commands, queue loops and the map shortcut are outside this trial.

The pilot receives **accepted** once the server reads back the new order and
its destination. The ship can still be en route. X4 chooses a safe stopping
position. In a single-instance stock flight the ship stopped 2.23 km from
the requested point. The pilot's map queue is local and can show an older
state. If a result is **unknown**, the provider keeps the affected ship
reserved and suspends further fleet orders until its next process start.
Other pilots can continue playing and the world can save. The saved journal
currently holds up to 4,096 attempted orders per world.
[Stock flight measurements](../reports/AUTHORITY-STOCK-FLEET-ORDER-LINUX-20261125.md)

With `1ad21866` a native Linux pilot exercised both settings on a cold
provider. The saved queue began with A, then held A and B after **Keep**.
After **Clear** it held C. The last-pilot save retained C and the original
captain. The pilot's own queue held its local copy of A throughout.
[Native queue and saved result](../reports/AUTHORITY-STOCK-FLEET-QUEUE-LINUX-20261125.md)

The earlier `494b470b` Linux test used an idle ship and one **Fly and Wait**
order. The server checkpoint retained the order after the last pilot left.
[Native pilot and server](../reports/AUTHORITY-STOCK-FLEET-PAIR-LINUX-20261125.md)

## Try an opt-in Company purchase

Use matching trade-capable server and player packages with the private
format-3 Company seed. Add `--company-purchases` to the normal provider
command with `--require-registry-snapshot` and the pinned TLS settings above.
On Linux, add `--company-purchases` and select the buyer's ship. On Windows,
add `-CompanyPurchases` and select the same index you reserved for that pilot.

To try the authority-backed trade window, also pass `--company-trade-view`
to the Linux player or `-CompanyTradeView` to the Windows player. The
provider uses its existing `--company-purchases` setting. Both packages
must support the trade-view capability. At the reserved ship's station,
open **Trade** from the Docked menu. After loading the server's offers,
the stock window uses the shared account and the ship's available space
to limit the quantity. A fresh opening requests a fresh observation.
Choose one ware per confirmation. To enable sales, add `--company-sales`
to the TLS provider and to each Linux pilot using `--company-trade-view`.
On Windows, add `-CompanySales` alongside `-CompanyPurchases -CompanyTradeView`.
Dock at a station that buys a ware in the reserved ship's hold. Confirm
the quantity in the stock trade window. A successful receipt shows the
actual credit, shared balance and remaining cargo. If the sell offer
expires, reopen Trade to fetch the current bid.

Open the stock Docked menu, choose Trade, select a single ware and quantity,
review the price, and confirm. The provider checks the reserved ship's
identity, external berth, assigned Company NPC pilot, empty order queue,
free cargo space, funds and current station offer. The human flies the ship
on their client. Its assigned NPC captain operates it in the server's world.
After a berth, captain or busy-provider refusal, resolve the condition and
reopen the offer to submit a fresh purchase. The bridge processes orders serially. A
completed order releases the next only after native verification and a
committed purchase ledger entry. A following order for the same ship waits
briefly for the previous stock order to leave its queue. An inconclusive receipt after dispatch
closes the bridge to further orders for that run. Isolated native tests
verified individual water purchases by WRN-302 (7354) at BIM-169 in
Grand Exchange I. In one native server run a simulated pilot confirmed two
successive purchases. X4 journalled four and five units of water separately,
and the world saved after disconnect contained the additional nine units and
the combined 525 Cr debit.
If the price changes in either direction, reopen and review the fresh stock
offer before confirming again. A pending request needs no second click.

A native confirmation can show the actual debit, Company balance and the
ship's resulting stock of that ware. If the native receipt is missing, the cockpit
can show **Company purchase accepted. Awaiting reconciliation with your
purchase record.** The provider queries the original recorded basket with
fresh challenges and requires two matching reports for the same purchase ID,
ware, quantity and basket total. The pilot-reported result records the
displayed basket price as trusted testimony. Only native confirmation can
establish the debit, balance and cargo readback. Reconciliation does not
dispatch another purchase.

For a later reconnect, use the same client OS account and device, the same
pinned server certificate and the same Company registry. The client can
recognize the original purchase after choosing another free ship. When the
server accepts the pilot's report for an earlier basket, the client stores a
separate cockpit notice with the ware, quantity, station and reported total.
The notice survives a client restart until the active cockpit acknowledges
showing it. The pilot can keep using a new basket during delivery. An absent or
unrecognized local record leaves the purchase unresolved. The host can
recover durable purchase decisions from a verified checkpoint with its
purchase-ledger sidecar. Keep the checkpoint and sidecar together.

If the server confirmed a purchase just before the pilot disconnected,
the receipt can miss that cockpit. After rejoining, reopen the Company
trade window to check the current balance and cargo before placing
another order. Reconnecting does not automatically display that earlier receipt.

Use this path in the disposable fixture. A live two-player purchase and
reconnect still require validation.


### Try server-confirmed undocking after a purchase

Use matching builds with `--company-undock-test` on the provider and
Linux pilot, or `-CompanyUndockTest` on the Windows pilot. Enable Company
purchases at both ends. Use a disposable world and profile for this
one-departure experiment. The test requires a ship with its saved
Company captain and the same verified external trading bay on both sides.

Complete a confirmed purchase during this admission. Open the stock
Docked menu and select **Undock** once. The pilot waits at the berth
until the server has checked the captain and ship, issued the stock
departure order, and read back physical disengagement. Closing the
Docked menu while waiting can invalidate the captured action.

In a [Linux menu test at UPV-940](../reports/AUTHORITY-MENU-COMPANY-20261215.md#confirmed-departure-from-upv-940)
one pilot waited 24.30 game seconds for clearance. The bay remained
assigned locally after liftoff. An independent X4 read confirmed full
release after a short flight. Windows departure remains unverified.
[Earlier direct-launch evidence](../reports/AUTHORITY-PURCHASE-AND-UNDOCK-LINUX-20261125.md)

To observe the subsequent flight in the private Linux menu trial, also
enable `--company-motion --trial-motion-wake --trial-native-motion-wake`
on the pilot and `--company-ship-positions --trial-company-attitude
--trial-stationary-pose-successor` on the provider. The pilot also used
`--company-trade-view` and both sides enabled `--company-sales`.
Taking the helm while docked allows trading. The client starts sending
positions when X4 reports free flight. In the [combined trial](../reports/AUTHORITY-MENU-COMPANY-20261215.md#flight-after-a-purchase-and-confirmed-undock)
the ship moved 91 m after the first sample. Fedora saved it within
0.70 m of the pilot's last acknowledged position.

For a pilot who left while docked after a trade, the internal provider
can also enable `--trial-saved-berth-undock` alongside
`--company-undock-test`. Use a separate test copy. Select the same
ship and click **Undock** once, even if it appears grey. Keep the menu
open while the provider checks the ship. The trial requires a verified
station berth, an assigned captain and a previously confirmed trade by
that ship at that station. The live checks still precede release.
[Linux rejoin and departure without a new transaction](../reports/AUTHORITY-MENU-COMPANY-20261215.md#leaving-a-saved-berth-without-trading-again)

## Check the deployment from the host

Start a loopback run as above. Once its private `endpoint.json` appears, use a
second shell in the extracted directory:

```sh
python3 tools/dev/authority_loopback_simulated_client.py \
  --endpoint .local/provider-run-01/endpoint.json \
  --out .local/provider-probe-01 --count 1 --hold-seconds 60 --timeout 1200
```

This downloads and verifies the first offered save. The probe simulates the
client load and its participant receipts, stays connected for 60 seconds after
the resume receipt, then disconnects. The server runs a real X4 throughout.
Allow time for the final native save and registry check. Use the server's
`checkpoints/CONFIRMED` pointer to see when the new checkpoint has been confirmed.
For an additional rejoin test, use a fresh probe output path.

In TLS mode the server publishes `connection.json`. The separate connection
check verifies the TLS pin and authenticates to both backend services without
claiming a participant or launching a client:

```sh
python3 tools/dev/authority_connection_check.py \
  --connection-file .local/provider-run-01/connection.json
```

With a source-only archive, the provider compiles `src/native/net.c` into
each disposable extension. Run `--preflight` in the same service
environment that starts the provider so it checks that service's `PATH`
for `cc`. To check that the compiler and libc headers can build the module,
build a copy outside the extraction with the same arguments:

```sh
build_dir=$(mktemp -d)
cc -std=c11 -O2 -Wall -Wextra -Werror -shared -fPIC \
  src/native/net.c -ldl -o "$build_dir/x4lan_net.so"
```

An archive built with `--prebuild-net` includes `native/x4lan_net.so` and
`native/x4lan_net.build.json`. The provider checks the module's ELF format and
the SHA-256 values of the module and its source before copying the verified
bytes into each disposable extension. The prebuilt module applies to the
provider. The separate Linux pilot build still needs a compiler.

Use Ctrl+C, SIGTERM or the configured timeout to stop the trial. Give the
supervisor time to settle participant departures and finish the final save.
In the server run's `result.json`, check `success: true`,
`final_world_state: "paused"`, an empty `owned_processes_remaining` and a
non-null `final_checkpoint_id`. The checkpoint should match the store's
`CONFIRMED` pointer.

## Build the archive again

From a Git checkout with the provider launcher and packaging commit:

```sh
python3 tools/make_authority_server_package.py --ref HEAD \
  --out /path/to/x4-authority-test-server.tar.gz
```

Add `--prebuild-net` when the provider host lacks a C compiler. Run this
option on a Linux x86-64 build host with `cc` and libc development headers.
It compiles the selected revision's `net.c`.

The packager reads committed source blobs. It includes Python imports of the
recovered supervisor and Linux player, including imports inside functions,
plus the Lua, MD and extension assets used to assemble their private overlays.
Some shared development modules are transitively imported by the supervisor. The
standalone development experiments remain outside the provider workflow.
The archive uses an ordered Git tar and a fixed gzip timestamp. The printed
commit ID and SHA-256 identify it.


### Receiver apply cadence

The existing pilot flight-trail trial (`--company-flight-trail`, or
`-CompanyFlightTrail` on Windows) also records a local timing summary.
Look for `AUTH_COMPANY_COCKPIT_APPLY_CADENCE` in the receiver's native
engine log. The summary is cumulative per slot and binding segment,
emitted every five seconds during successful observations and, if there
is new data, on an observed track stop. A rebind starts a new segment.

`intervals` counts elapsed receiver-monotonic time between the first
successful native readback for each successive distinct input sequence.
`median_bucket_ms` and `p95_bucket_ms` are upper bounds from fixed
histogram buckets. `max_ms` is the measured maximum, rounded to three
decimal places. `same_source` counts additional verified reads with
the same input sequence, including continuous playback.
`same_source_moved` counts those reads whose native position is more
than 1 mm from the preceding read. These counts do not establish rendered
frame cadence or visible motion. A period
without a new apply contributes an interval only if another distinct
input is later applied and read back within that segment.
