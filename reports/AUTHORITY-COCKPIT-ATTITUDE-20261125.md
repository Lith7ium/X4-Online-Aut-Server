# Cockpit position corrections preserve the observed ship's attitude

The receiving cockpit used to feed a local ship's yaw, pitch and roll
straight back into X4 when correcting its position. In the pinned X4 9.00
Linux and Windows executables, `GetObjectPositionInSector` returns radians
and `SetObjectSectorPos` accepts degrees. A 41° yaw would therefore become
about 0.72° on the first position write. The LAN client already converted
these angles. Commit `2ad3fc46` converts all three at the native setter
shared by ordinary writes and reacquisition.

In a disposable Linux X4 cockpit, archived motion samples moved WRN-302
by 16.59375 m. The fixture had set yaw to 41°, pitch to 17° and roll to
−23°. All 26 later native position readbacks across six distinct positions
retained the initial angles at getter precision. The pilot's own WOO-831
stayed in place. The marked source stayed intact and all owned processes
exited. An earlier attempt measured the initial attitude but issued no
playback writes because its archived replay omitted the local receipt
timestamp required by the receiver.

The native run exercised ordinary position writes in one Linux cockpit.
A LuaJIT test also exercised the larger reacquisition write. The Windows
evidence is static inspection of the two exported API functions. The V3
pilot stream still carries position and velocity. A remote pilot turning
in place is outside this result.

| Evidence | SHA-256 |
| --- | --- |
| Linux X4 executable | `113f73d74570084f6ce18a659b365009eccf579fb66dbabb5dad2b1718045f20` |
| Windows X4 executable | `19750a6563889a970f434b5566eb396c6b2dc29ff814bd3e336f838176ad6891` |
| Private Linux run 02, client result | `ae7bcd0477674e33a641abf65c674595aba5a66837d84582bc4f96198dc9f2c7` |
| Private Linux run 02, X4 engine log | `ede4f2e46dc1ce26e9c73045f182972e1562ee516539413e78fd80cc352158b6` |

## Orientation after rejoining HVC-420 on 15 December 2026

The original server pose bridge passed only sector and position to
the warp. A second cockpit could receive the correct flight attitude
over the movement connection even while the server saved a different
orientation.

The last acknowledged HVC-420 report from the
[Linux round trip](AUTHORITY-SUPERHIGHWAY-TRANSIT-20261125.md#two-pilots-recover-a-moving-contact-on-return-15-december-2026)
had yaw −85.5242°, pitch 0.2065° and roll −0.0052°. The final checkpoint
`28abd51f` and later offer `75763722` had no explicit rotation in HVC's
offset. The subsequent pilot on `5dd308a1` read zero for all three angles
after regaining the ship. Its first position was within 10 cm of the
endpoint. KHI-630, which stayed behind, retained a yaw near 180° in
the saved offsets. This comparison checks the endpoint of that flight.
It does not identify which position write changed the heading.

The private trial at `fd55c518` uses the pilot's existing version 4 angles.
The local provider bridge carries them in radians and the server UI
converts them to degrees for the Mission Director warp. The native
sector getter supplies the resulting angles in radians. A comparison
of rotations handles equivalent Euler representations. A wrong heading
can cause another read under the original verification deadline.
It never requests a second warp as a verification retry.

The read-only checker at `bfad7293` compares the reloaded orientation
with both the last verified pilot report and the paused native pose.
A turn at rest produces no translation evidence. The checker still
requires a verified movement in the saved session. The generated cue
passed stock schema validation. The 77 focused tests used synthetic
replies and a local bridge.

### Single scripted pilot on a live Fedora GOG server

The provider on `fd55c518` opened a private copy of `28abd51f`. A
scripted pilot received offer `46dc7432` and selected HVC-420 at index
1073. After the baseline, the pilot moved 32 m along sector X with
angles (0.5, 0.2, −0.1) radians, then held the new coordinates and
reported the three final angles of the recorded return flight.

The server acknowledged 281 of 281 version 4 motion reports. X4
separately confirmed one translation and one turn at rest. Another
39 inspections were within tolerance. No reports expired before a write.

The paused X4 read matched the last pilot angles at getter precision.
The final save `e5426e43` retained the 32 m displacement and recorded
yaw −85.52419°, pitch 0.206506° and roll −0.00518531°. The angular
difference from the pilot was about 0.0000101°. KHI-630 remained at
its saved position. Its saved yaw changed by 0.00002°. A protocol
pilot does not establish a rendered cockpit result.

The original comparison and input digests are in
`.local/return-motion-offline.vst4WC3X/rotation-before.sha256`.
See `.local/fedora-attitude-fd55c518.PVdmTrGM/verified-attitude.json`
for the live trial.

### Read-only restart of e5426e43

The fresh GOG server on `bfad7293` stayed paused with loopback only.
It observed the expected marker, checked the initial registry of
5,048 slots and verified movement of HVC-420 in Black Hole Sun IV.
The native UI read the orientation with a maximum angular difference
of 0.0000064° from the pilot and paused readings. Compared with the
ship's saved XML coordinates, the UI position was 0.477 mm away and
the Mission Director position was 0.867 mm away.

The cold check opened no pilot endpoint and made no new save. The
process closed cleanly. The launcher could not directly establish
which bytes the engine opened. These measurements do not establish
that a human pilot sees the same heading after a menu join.
See `.local/fedora-attitude-cold-bfad7293.lkvFWoL1/verified-reload.json`
and `cold-evidence.sha256`.

### Returning through the X4 menu after the attitude trial

A second Fedora GOG provider on `bfad7293` loaded a fresh copy of
`e5426e43` with the attitude trial enabled. One automated Bazzite
cockpit used the same archived client revision `5dd308a1` that had
previously rejoined facing 0°. Offer `7a56cbbf` preserved all three
saved angles. The download matched this offer, and the same X4 process
observed the marker and took control of HVC-420. Ship selection took
86.405 seconds from the waiting-for-world event. The first acknowledged
capture followed the seat check by 29.199 seconds.

| Degree values | Last scripted input | First native cockpit read |
|---|---:|---:|
| Yaw | −85.524200 | −85.524193 |
| Pitch | 0.206506 | 0.206468 |
| Roll | −0.005185 | −0.005233 |

All 120 acknowledged captures over 15.519 seconds showed the same
orientation and position, 0.477 mm from the saved coordinates. All
119 available velocity readings were zero. There was no steering input.
The client exited through the game menu and reported no owned processes
left. This was an automated Linux LAN rejoin. It cannot establish
Windows cockpit behavior or live smoothing in a turn.

See `.local/bazzite-rejoin-e5426e43.gjYwpMHY/verified-rejoin.json`
and `pilot-evidence.sha256` for the pilot measurements.

The final logout produced `0c8d2581`. All 17 server inspections passed
within tolerance. No translation or rotation was requested. At pause,
the angular separation between the cockpit and server was 0.000061°.
HVC's saved XYZ and three rotation fields stayed identical across the
source, offer and final checkpoint. KHI's position also stayed unchanged,
with 0.00001° of saved yaw drift. The provider confirmed the marker
and registry and shut down cleanly. The provider records are in
`.local/fedora-rejoin-bfad7293.weRSaov1/verified-rejoin.json`
and `full-evidence.sha256`.

### Precision of the angular comparison

The original cold proof used the inverse cosine of the absolute
quaternion dot product. Near zero that product can round to one.
The checker now uses the shorter chord between equivalent quaternion
signs. Recomputing the archived angles gives 0.00001004° for the save,
0.00000685° for the cold read and 0.00006117° between the returning
cockpit and the paused server. The original measurements above retain
their reported precision. The 0.1° tolerance and all three outcomes
are unchanged. See `.local/return-motion-offline.vst4WC3X/angle-precision.py`.
