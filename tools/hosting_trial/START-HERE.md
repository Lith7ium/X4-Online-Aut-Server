# X4 authority · private Linux operator kit

This experimental build runs the native X4 simulation on one Linux server.
The package includes a fresh base-game Creative checkpoint with four equipped
Company ships. Four network pilot slots are available. The dedicated server
uses no pilot slot. Use clients built from the same commit, in base-game mode.

## If the hosting plan uses GOG

This source revision supports the native Linux GOG installer for X4 9.00,
GOG build `59740224715189014`. Supply the installed `game/` directory to
`--game`. The provider verifies its executable and runs without Steam.
A native Linux Steam pilot joined this provider on a separate machine over
the LAN. The earlier published CPU trial archive still requires Steam.

To identify another installation without running X4, use Python 3.11 or
later and send the store's build label and this command's output.

```sh
python3 check-host.py --identify-x4 '/path/to/X4 Foundations/game/X4'
```

## Host requirements for the Steam runtime

- Unprivileged Linux x86-64 account with Python 3.11 or later and Bubblewrap
  with user namespaces. Source-only kits also require a C compiler and libc
  development headers on the provider.
- Xvfb, xauth, xdpyinfo, Mesa lavapipe, vulkaninfo, OpenSSL and the Linux
  runtime libraries required by X4. On a headless hosting plan, confirm the
  operator can run the graphical native Steam client with working X11 access.
- The operator supplies a licensed Linux Steam X4: Foundations 9.00
  installation, Steam build `23660954`. Keep native Steam running and
  authenticated under the same account. Its `~/.steam/steam.pid` must point
  to that user's live `steam` process. Stop other X4 instances. X4's executable
  SHA-256 must be
  `113f73d74570084f6ce18a659b365009eccf579fb66dbabb5dad2b1718045f20`.
  SteamCMD alone and Steam Offline Mode are unverified with this kit.
- An earlier workload used about 3.7 CPU cores and reached about 8.6 GiB
  service-tree RSS, excluding Steam and the OS. During a later stock travel
  flight with two Linux pilots on the same Ryzen 7 7800X3D host, server X4
  alone used a median of 11.12 logical CPUs over 35 seconds. Threads named
  `llvmpipe-N` accounted for 97.1% of its CPU time. The server process
  occupied about 7.05 GB RSS in the preceding flight. Six dedicated fast
  cores, 16 GiB RAM and 60 GB SSD are an initial trial configuration. Measure
  elapsed simulation time against real time on the host's actual CPU quota
  before choosing a service tier. The measured game install occupied about
  35 GB. Four-player WAN sessions and long-running use still need measurement.

The provider uses stock software Vulkan rendering in an isolated 640×360
Xvfb display. The wrapper checks that the game's namespace sees only the
Mesa CPU renderer. It still performs graphics work on the CPU. The kit
contains project code and the independent private test fixture. It does
not supply X4 files, Steam state or commercial-use approval.

## Check a hosting plan before installing X4

The hosting user can verify the provider UDP module, authenticated private X11 display,
Bubblewrap namespaces and CPU-only Mesa Vulkan before installing Steam or X4.
Extract the server archive and point the companion script at its top-level
directory. The script can sit beside the archive.

```sh
python3 check-host.py /path/to/extracted/X4-Authority-Host-Trial-1f376d25
```

The check uses temporary files and a local X11 socket. Once the licensed game
is installed, run the same check with the optional game directory before the
first world start.

```sh
python3 check-host.py /path/to/extracted/X4-Authority-Host-Trial-1f376d25 --game '/path/to/X4 Foundations'
```

This checks the executable against the kit's pinned hash, looks for the native
Steam process under the hosting account, and checks whether X4 is already
running. The server smoke test exercises the actual licensed game startup.
External connectivity and capacity with multiple players require separate tests.

## First launch · private loopback smoke test

Extract the complete kit to an operator-owned directory and verify SHA256SUMS
if supplied by the test owner. Run from the folder containing this guide.
Choose the actual absolute directory of the host's Linux X4 executable.

```sh
python3 -B run-operator.py start-smoke --game '/path/to/X4 Foundations'
```

This restores and verifies the seed once, then starts the provider in the
foreground. Its readiness file is the printed run folder's `endpoint.json`.
Both endpoints are bound to loopback. Keep the readiness file private.
Wait for readiness before stopping the test. Use Ctrl+C in the terminal for
an orderly stop and keep the resulting `result.json` and logs. A smoke
run can finish without creating a newer checkpoint.

## Network test · only after the smoke test passes

Choose the IPv4 bind address assigned to this server and the TCP port on
which it should listen. Advertise the address or DNS name that the test
pilots can reach. Omit `--advertise-port` if that port matches the listener.
Allow inbound TCP on that single listener port through the host's firewall.
If a provider uses port forwarding, the existing mapping must route the
advertised TCP port to the listener.

```sh
python3 -B run-operator.py start-network --game '/path/to/X4 Foundations' \
  --bind BIND_IPV4 --port TCP_PORT --advertise REACHABLE_ADDRESS
```

For the coordinated 3 December pilot test, add the flight and combat bundle
and use the matching client kit.

```sh
python3 -B run-operator.py start-network --game '/path/to/X4 Foundations' \
  --bind BIND_IPV4 --port TCP_PORT --advertise REACHABLE_ADDRESS \
  --flight-and-combat
```

This enables radar contact, recent flight history, direct Company combat,
ordered gun hits and the experimental PvP shield-burst mode. The burst mode
uses a confirmed direct Bolt hit and a bounded sequence of later shield
debits reported by the shooter as evidence. The server verifies the
active pair and world window and processes valid hits in order. Those
debits do not independently prove individual projectile contacts. Separate
human cockpit and provider checks are still required.

New TLS credentials stay in an owner-only local run directory. When the
provider is ready, privately send its generated `connection.json` to the
authorized testers. Keep the certificate private key, shared-key file and
other run files on the server. Pilots select four distinct Company ships
from the same checkpoint. For the first acceptance, record all four joins,
the fifth refusal if tested, a clean last exit and a restart into the latest
checkpoint. Use a fresh invitation after every restart.

## Preserve and restart the world

Ask every pilot to exit X4 normally. Wait for the provider's final save,
then stop the foreground process with Ctrl+C or send SIGTERM to
`run-operator.py`. Do not kill X4 directly. The run output is under
`x4-authority-test-server/.local/4np-operator/runs/`. Its `world/result.json`
should record success, a paused world and zero remaining owned processes.
A new final checkpoint ID and SHA-256 should appear after a session that
saved. Back up the entire private operator state with its run history.

The startup prerequisite check and TLS setup run before the operator reserves
a world run. If either fails, correct the reported error and rerun the same
command. Once world startup begins, an unfinished run needs review.

Rerun the same start command for the next session. The operator validates
the latest confirmed checkpoint and its source history. If a later run is
unfinished, if history differs, or if checkpoint confirmation is ambiguous,
it stops for review. Keep that state and contact the test owner. Use a
separate fresh extraction only when you intentionally want a new test world.


### Optional provider timing witness

Add `--provider-time-witness` to `start-network` to record server X4
game time and Linux monotonic time from the same provider update.
The provider logs `AUTH_PROVIDER_TIME` in the run's
`world/case/home/.config/EgoSoft/X4/45841/engine-output.log` at most
once every five seconds while unpaused. Compare two rows from the same
segment using the game-time change divided by the monotonic-time
change. Pauses observed by the provider and backwards game-clock
changes start a new segment. The monotonic timestamps can also align
with CPU samples taken on the same host and in the same time namespace.
These samples measure the server game clock while the world is running.
There is no extra network listener or gameplay action.


For the measured four-worker trial, add
`--trial-llvmpipe-four-workers --provider-time-witness` to the ordinary
`start-network` command. The first flag sets `LP_NUM_THREADS=4` inside
provider X4's software Vulkan namespace. To compare with the standard
renderer settings, use a separate private operator state starting from
the same confirmed checkpoint, with only `--provider-time-witness`.
Use the same host and workload, and compare the server clock and CPU
over the same running segment. The infrastructure preflight and pilot
launchers use their usual settings.
