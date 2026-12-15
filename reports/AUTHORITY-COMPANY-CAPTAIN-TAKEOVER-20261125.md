# Native Company captain relief and player takeover

An isolated Bazzite X4 9.00 client took the physical helm of WRN-302 while
the original Company captain stayed assigned and aboard. The stock Get Up
call then released the player from the helm. The captain was back in the
chair at the final sample, but the complete restoration check timed out.

The trial loaded a read-only copy of confirmed checkpoint
`checkpoint-1dac0e4056eb41739aeecd30dbb1f1ca`, SHA-256
`cec4cedd6c3aa39ae189163f9baae2fe3d03e7fc7fa09923eb33ce34d32914d5`.
Registry index 7354 mapped to WRN-302 externally docked at BIM-169. The
saved Company NPC is component `[0x15d9df]` with seed
`2211373338772438693` and the attached AI pilot post. The probe checked the
seed from the save and retained the exact runtime actor reference. Each
stage checked the registry in both directions, ship and NPC ownership,
`ship.assignedaipilot == captain`, and
`captain.assignedcontrolled == ship`. From boarding onward, the probe also
checked the captain's presence aboard through X4's ship and context reads.

| X4 game age (s) | Native observation |
| ---: | --- |
| 321.992 | Registry and assigned pilot matched. The stock teleport placed the player aboard on foot. |
| 325.085 | Player aboard and out of control. The captain occupied the chair. The probe sent the stock conversation's `npc__leave_post` signal. |
| 331.159 | Chair clear. The same assigned captain remained aboard in the busy state. The probe requested control through stock teleport. |
| 333.279 | Player occupied the chair. X4 reported the target ship as controlled, occupied and containing the player. The original captain remained aboard and assigned. |
| 334.242 | The stock Docked menu's `GetUp()` call cleared the player's control and chair. The player and the same assigned captain remained aboard. The probe sent `npc__return_to_post`. |
| 365.474 | The original captain was in the chair again and no longer busy. The player remained aboard on foot. |

Both stock teleport calls used the private research allowance. All steps ran
after X4 resumed. In particular, the captain's walk off the chair,
the later helm readback and the return check advanced simulation time.
This run leaves the paused client admission path unverified. The existing
paused native admission evidence applies to a captain-less ship in space.

The final sample came after the 30-second restoration deadline and the
harness returned exit code 1 with `failed_restore`. The receipt records
chair occupancy and the busy state. It does not expose `ship.pilot`, so
the evidence cannot establish when or whether X4 restored active AI control.
The earlier launch stopped before boarding because NPCs do not expose the
ship-only `idcode` property to Mission Director. The corrected run used
the saved NPC seed and exact runtime reference.

The isolated run opened no network session and wrote no checkpoint. The
source SHA-256 matched after cleanup, and no owned X4 processes remained.

## Follow-up with the world paused

A separate one-shot trial loaded the same confirmed copy and held the world
paused throughout. The MD baseline verified the same captain aboard and in
the chair, with the player outside the ship and out of control. The stock
teleport with `control=false` returned, and an independent native read
confirmed the player aboard on foot and the captain still in the chair.
All receipts stayed at X4 game age 321.60 s. The Lua observer also checked
the pause flag and unchanged game time on every observed frame.

The correlated relief request reached the MD cue. Its aggregate guard
refused before emitting `npc__leave_post`. The receipt did not identify
which guard condition failed. This confirms paused boarding and delivery
to the diagnostic cue. The stock NPC transition was never invoked, so
this trial leaves paused chair release and paused captain-seat admission
unverified.

An offline read of WRN's order queue in the confirmed source save found its
default `Wait` order and a temporary `TradePerform` order with
`state="critical"`. The trade debit and cargo were already in that save. The
relief guard also checked whether X4 allowed the current order to be
cancelled. The save identifies a possible cause of the refusal. The probe
did not log that individual predicate at the time of the request.

## Passenger admission through the Linux player launcher

The regular Linux player client downloaded the original checkpoint above
through a loopback TLS connection. The downloaded file matched the source
SHA-256. X4 reported the saved marker after loading and reported the paused
state. The seat module verified boarding on foot. At game age 321.60 s it
reported `aboard` for index 7354, and the session admitted the passenger.
The host retained that index for the sole participant.

Following one acknowledged resume, the client waited for stock seat relief.
At 330.51 s X4 reported `controlled` for index 7354. The crewed seat
check required the originally captured NPC to remain assigned and aboard,
the player to occupy the cockpit chair, and the local ship/control reads
to agree. After a normal disconnect the host released the reservation.
The client supervisor exited successfully with no owned processes remaining.

This run used a real native Linux client. The loopback host ran the normal
transfer, seat reservation and participant-control code with simulated world
pause, resume and save callbacks. The client stayed docked and issued no
purchase. It published zero acknowledged flight samples. The client verified
the load marker, and the launcher leaves `exact_loaded_file_proven` false.
Windows, simultaneous independent game simulations and disconnect during
the passenger wait still require separate evidence. Private client result
SHA-256: `0888628af4e3215a4abb261162c16c01149e2c80c053c546ac5c6d3cc2960898`.

## Captain still in the chair after resume, 15 December

The private Linux menu on `4365e1e7` admitted one passenger to EST-929
(1078) at UPV-940 in Black Hole Sun V. The Fedora GOG provider on
`bfad7293` offered `ae415f6d685e47d1a3fcf06d4bfbe4f3`. Its saved captain
PWC-396 occupied the seat with the default Wait order. The Bazzite client
still had no control after 243 game seconds. Its private save directory
rejected a diagnostic quicksave as read-only. The pilot returned to the
title. The launcher recorded a participant guard error during the return
and then exited normally. The last departure save
`ef00371ff49447a291665b9b76788d02` still held 160 Cr and zero Water
on EST-929. The ledger had zero purchases, challenges and sales.
Station Water stock changed from 4,040 to 2,354 during this run. The
stock difference alone cannot establish a player transaction.

Two fresh local clients loaded the same offered bytes through the direct
seat launcher. A loopback host simulated the world callbacks. A disposable
observer logged the native seat reply, occupant, captain status, pilot
and game time. Only the second diagnostic delayed the Get Up request.

| X4 game time (approximate) | Immediate request | Delayed request |
| --- | --- | --- |
| 10.013 s | Passenger aboard | Passenger aboard |
| 10.05 s | Get Up dispatched | Waiting for the game clock |
| 10.32 s | Captain busy, no longer the active pilot, still seated | Waiting |
| 13.08–13.09 s | Still seated | Get Up dispatched |
| 13.35–13.36 s | Still seated | Empty chair, X4 asked to give the player control |
| 13.63 s | Still seated | Player in the chair, control confirmed |

The immediate case still reported the seated captain at 126.913 s.
While exploring on foot the passenger lost the aboard condition at
127.188 s. The session stopped with `CAPTAIN_CONTEXT`. The delayed client
displayed the stock Docked menu and exited normally. The comparison
identifies a timing dependency on this save. It does not establish a
minimum delay or explain why X4 kept the chair occupied.

In `fed5b60f` the passenger waits for three **elapsed game seconds**
starting with the first running tick after admission. The client checks
the passenger context again before requesting relief. An occupied seat,
a changed captain or a protected order still blocks takeover. Selecting
an empty ship incurs no extra wait. The direct tests used no trade driver.
