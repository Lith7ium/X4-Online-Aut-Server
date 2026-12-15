# Rejoining a persistent world in another Company ship

## Linux LAN witness on 14 December 2026

At `92a56b3f`, one scripted Bazzite Steam X4 process used the ordinary
Multiplayer menu twice. A persistent GOG X4 provider ran on Fedora.
The client used an isolated profile. Its process ID, start time and
executable identity remained unchanged, as did the provider process.

1. The pilot confirmed the server identity and chose BBS-493 (#1077).
   X4 confirmed control. The client received 101 motion acknowledgments
   for that seat in running window 1. The pilot returned to the title.
2. With no pilots connected, the provider paused and committed
   checkpoint `4bdbe0ee`. The client used the saved server entry without
   another trust prompt and selected EST-929 (#1078). The downloaded
   and installed digests matched the new checkpoint (`784e433b…`), and
   X4 reported its marker. This does not independently identify every
   byte read by X4 (`exact_loaded_file_proven=false`).
3. X4 confirmed the second seat. All 820 motion acknowledgments in
   window 3 were for EST. The motion generation changed and the
   registry epoch stayed the same. EST started at its saved position,
   moved 224.686 m, reached 53.092 m/s and braked. The last 118 measured
   velocities were zero.
4. The second title return produced checkpoint `35fd0797`. Its EST
   position differed by 0.824035 m from acknowledgment #822. The
   terminal position checker reported a match for EST and an unknown
   aggregate because BBS had no pilot in window 3. Comparing BBS with
   its own last accepted position in window 1 gave a 0.000375 m
   difference at both departures. Both saves passed marker and registry
   checks. The provider and client closed and released their resources.

This covers one client changing seats with the provider kept alive.
Cold recovery, simultaneous joins and Windows over the Internet are
separate tests.

## Local title return

Both returns displayed “Connection lost.” The participant socket
disappeared 338 and 367 ms before the client observed the respective
title markers. The session guard failed closed in both cases.
At `13e9df45` the Linux client reports a closed local participant as
“Multiplayer session ended.” The same immediate revocation applies.
Other network failures retain the disconnect notice. A new menu
attempt clears the prior seat and checkpoint fields. The 64 targeted
tests and two Lua menu scripts passed.

Private records are in
`.local/bazzite-reentry-92a56b3f.Hf2fTgTK/checkout/.local/pilots/reentry-proof.json`
and `.local/fedora-seat-return-92a56b3f.jMseyYkt/`.

## Return to title and time to ship selection

The [two moving cockpit trial](AUTHORITY-MOVING-PVP-20261204.md#two-moving-linux-cockpits-14-december-2026)
at `b3883b83` recorded the new “Multiplayer session ended” message on
EST's native X4 menu after a deliberate return to title. Both session
guards still logged a runtime error. BBS kept receiving motion
acknowledgements during EST's departure.

| Pilot | Waiting for world to selection | Until save copy | Copy to CURRENT | CURRENT to CONFIRMED | CONFIRMED to selection |
| --- | ---: | ---: | ---: | ---: | ---: |
| BBS, first join | 116.9 s | 40 s | 3 s | 39 s | 35 s |
| EST, later join | 122.8 s | 43 s | 4 s | 40 s | 36 s |

Totals use the local menu clock. The approximate breakdown uses file
timestamps on Fedora with one-second resolution and a measured clock
difference below 0.19 s after the run. Several checks run during
each interval. The table cannot isolate one parser's cost.

### Single registry verification for ship selection

At `955ed11a` the live pose trial collects the company ships and
captains during the final universe pass of the format-3 verification.
The inventory is usable only after the registry transition and native
observation checks pass, the store confirms that exact generation and
the compressed save digest matches again. The session still checks the
marker, live reservations and seat eligibility separately. Bad catalogue
data can block selection without invalidating the saved world. The
last departure also prepares a scan in case the next pilot joins that
paused baseline.

On Bazzite the archived EST offer took 18.10 s for separate registry
and captain-aware catalogue checks. A single combined verification
plus a fresh store check took 10.35 s. Both offline runs reported
5,055 issued entries, 5,049 available, 4,764 operational and the same
five company ships by catalogue digest. This fixture had no captain
seeds. Synthetic tests include crew and rejection cases. These two
single measurements cannot predict the savings for a live Fedora join.

Private records are in `.local/fedora-bolt-opposite-b3883b83.5ubHiWwk/`
under `menu-waits.json`, `admission-baseline.json` and
`combined-admission.json`.

### Fedora provider verification with two scripted pilots

The GOG server ran `955ed11a` with the live company position writer.
Two scripted clients used the normal TLS offer and ship reservation
path. No player X4 process or rendered menu ran in this comparison.

| Pilot | Offer request to ship list | CURRENT to CONFIRMED | CONFIRMED to list (approx.) | Offer received to list | Offered ships |
| --- | ---: | ---: | ---: | ---: | ---: |
| BBS | 93.032 s | 40.930 s | 8.950 s | 0.156 s | 5 |
| EST | 96.435 s | 41.520 s | 8.832 s | 0.106 s | 4 |

The reduction is concentrated after confirmation. The native save
and its publication checks still account for most of the delay.
The first reservation correctly removed BBS from the second list.
The final paused checkpoint was `15fc380c`. Both scripted pilots
and all owned provider processes closed. Timing evidence is in
`.local/fedora-scripted-catalogue-955ed11a.dFwbSvyj/admission-summary.json`.

## Sharing the registry pass for save identity

The recovered provider now validates the exact save name and game time
while reading the registry's Mission Director data. It still checks the
compressed digest, the registry transition, the native log, the marker
and final confirmation. Standalone verification remains available.

On one offline replay of the same first-join checkpoint `067a4cda`,
the identity and registry checks took 13.254 s separately and 9.386 s
together (13.173 and 9.329 CPU seconds). Both returned game time 153.374
and the same registry evidence for 5,055 entries. This measures a subset
of publication on Bazzite. It does not measure a Fedora join speedup.
The live session on `16f5fa71` still used separate checks. Its third
ship list took 96.838 s. Cancelling without reserving a ship resumed
both existing pilots in window 5 with their original ships and poses.

### Repeating the menu joins on Fedora

The GOG provider on `8a6d2e85` used the same donor and private staging
routine as `16f5fa71`. Two native Linux clients on `a9bf15b7` joined
from the X4 menu. A third, scripted connection opened the ship list
and cancelled. These are individual runs with independently advancing
worlds. The file timestamps measure the whole publication interval.

| Session event | Previous CURRENT to CONFIRMED | New CURRENT to CONFIRMED | New wait to ship selection |
|---|---:|---:|---:|
| BBS-493 | 39.100 s | 32.538 s | 84.771 s |
| XNA-002 | 39.740 s | 32.272 s | 88.051 s |
| Cancelled third offer | 40.231 s | 32.552 s | 90.083 s |
| Last logout | 40.842 s | 32.920 s | — |

During 245 seconds with both pilots connected after the cancellation,
the Fedora service used 7.51 logical CPUs on average, including 0.034
for the Python supervisor. The service group reached 7.86 GB during
that interval. During publication, Python used about one full logical
CPU across the five-second sampling intervals wholly inside each check.
These observations include X4 and software graphics. They do not set a
hardware minimum or describe four-player load on a hosting provider.
The disconnected test world stopped at `6c967a0d`.
