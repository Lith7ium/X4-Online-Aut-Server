# Company controls from the in-game Multiplayer menu

## Fleet order

On 15 December a Linux pilot joined through the private X4 start menu,
selected **EST-929** and sent **Fly and Wait** to **BBS-493** from the
stock map. The GOG provider accepted the order. The pilot returned to
the title in the same X4 process.

## What ran

- One Bazzite Steam X4 9.00 pilot on `4365e1e7`, one Fedora GOG provider
  on `bfad7293`, direct TLS on a private LAN. Both used the base game.
- The client used the internal Linux menu launcher with the travel trial
  and `--company-purchases --company-trade-view --company-sales --company-fleet-orders`.
  The provider enabled purchases, sales and Fleet orders. These capabilities
  are opt-in. The shared control connection negotiates them after ship
  selection and before the download.
- Test automation entered the connection details, checked the certificate
  fingerprint, selected the ship and operated X4's map. A disposable Lua
  driver opened the map and invoked the mounted **Keep** and **Fly and Wait**
  controls. The ordinary client resolved the ship in the saved registry,
  sent the request and processed the receipt. The driver neither constructed
  the order packet nor edited the ship's queue.

## Observations

The original world was `924ab73caa75491d97598b73b85de645`. Fedora offered
`e393642cba164374a5832d7afef31317`. The archived offer, download and
installed private save slot matched byte for byte. The ship list arrived
78.956 seconds after the menu began waiting for the world. The same process
identity was recorded at the title, helm and return to the title.

The pilot selected ship 1078. Target 1077 had an NPC captain, no explicit
orders and a starting position of (20000, 100000, −1495) m in Black Hole
Sun V. The destination was (50000, 100000, 53505) m in that sector.
The map reported **pending** then **accepted** for the same order ID
1.62 game seconds apart. The local queue was empty before opening the
map, before and after the click, and at acknowledgement. The client
recorded 305 movement acknowledgements, including 304 with velocity.
There was no second pilot in this run.

## Last departure

The client logged the same order ID that the provider recorded as accepted.
When the pilot returned to the title, X4 released the participant socket
before the second menu-ready event. The companion recorded that disconnect
at the participant guard. The title became available in the original
process, the pilot exited normally and both launchers returned zero.

The server saved `77c5d873c547477494266efa48ec445a`. Independent XML
inspection found one matching attempt marker, one explicit MoveWait order
in state `started`, the original captain and the exact requested destination.
The ship was at (50002.408, 100000, 53509.382) m, 62.65 km from its starting
point and 5.00 m from the requested point. This measures server progress.
The test did not track the moving ship on the pilot's map.

The saved marker, registry, empty trade ledger and previous-source check
passed. The save SHA-256 was
`846779b844364875bc07b563dbaf9ae5a1ec15a4b5bd563f5b7ca62d7e3e3e1a`.
Starting a fresh provider and observing continuation remains open.

## Windows menu rehearsal on Linux

The Windows menu code from `2e18a323` completed two scripted seat
selections in an isolated test. The rehearsal also passed from an
extracted Windows development package, using only its Python and Lua
sources and the test harness. The private evening flight build stays
on its earlier revision.

The test ran the real menu join routine, temporary profile and game
view, Lua session descriptor, peer validator and loopback UDP sockets.
The Windows process table, TLS owner, ship catalogue, X4 session and
server replies were simulated. The placeholder DLL was never loaded.

- Both selections received a market page, a sale receipt and the
  response to an appended fleet order. A repeated order was forwarded
  once. A different process ID and the previous seat's packets were
  rejected. The sockets, descriptor and temporary save were retired
  between attempts.
- A closed control connection and a rejected response during Company
  negotiation both stopped the join before download. The menu kept the
  server address, cleared the password and allowed a fresh attempt.
- The native Windows PowerShell launcher and the Windows UDP owner
  table still need a Windows run. The rehearsal does not demonstrate
  an actual Windows trade, fleet manoeuvre or internet session.

## Limits

The server negotiated the market and sales capabilities. This pilot
stayed undocked and made no purchase or sale. The separate undock
experiment was added to the private menu later, in `a18291c2`.
A Windows client and a human
internet session still need verification. The earlier two-pilot
[queue comparison](AUTHORITY-STOCK-FLEET-TWO-PILOTS-20261125.md#two-native-cockpits-on-bazzite-and-a-fedora-gog-provider-5-december)
used direct seat selection outside the Multiplayer menu.

## Water purchase after boarding as a passenger

A new copy of base-game world `033948435626435a8296d2bab32036e9`
started with 160 Cr. EST-929 was docked at UPV-940 in Black Hole Sun V.
The [first attempt and local comparison](AUTHORITY-COMPANY-CAPTAIN-TAKEOVER-20261125.md#captain-still-in-the-chair-after-resume-15-december)
led to a three-game-second delay before requesting captain relief.

The repeat used private Bazzite client `fed5b60f` and Fedora GOG provider
`bfad7293`. Purchases, market views and sales were enabled. Neither side
used motion, combat or Fleet control. Automated input filled in the real
connection form. The observed fingerprint matched the private invitation.
Ship selection appeared after 100.04 real seconds. The pilot selected
1078. The provider offer `99b0f3492e41478fa46851496f475dd5`, download
and private save slot matched byte for byte.

X4 confirmed the passenger at game time 10.01 s and control at 13.61 s.
A private driver invoked the stock Docked Trade control, set the mounted
Water slider to two units and invoked Confirm once. The request went
pending at 22.14 s and the receipt arrived at 32.40 s. These timestamps
are from the client game clock. The driver closed the map and invoked
Docked Trade again. Two distinct server views supplied these values.

| X4 observation | Before | After reopening |
| --- | ---: | ---: |
| Company balance in the trade footer | 160 Cr | 54 Cr |
| Water aboard EST-929 in the trade window | 0 | 2 |
| Free cargo space in Water units | 25 | 23 |
| Maximum additional Water on the slider | 3 | 1 |
| Water available to sell | 0 | 2 |
| Water offered at 53 Cr | 4,040 | 4,038 |
| Underlying local balance and Water cargo | 160 Cr, none | 160 Cr, none |

The upper left map header still showed 160 Cr. The trade controls and
footer used the confirmed balance. No second trade was submitted. Client
process identity matched at the title, admission and return. The launcher
recorded a `guard_participant` error during return and exited with code 0.

Fedora paused and saved `10d19135a3464a478e57b0c0249f5c14`. Verification
found one confirmed purchase for 106 Cr, no challenges or sales, 54 Cr
in the Company account, two Water aboard EST-929 and 4,038 in station
storage. The captain remained assigned. The save marker and registry
passed verification. SHA-256 was
`e67829eac05314fa85f429821047d108f61907d496369d24f4f85f34a96c5a1a`.
This was one automated Linux pilot on a private LAN.

## Selling the same Water after a cold restart

The Fedora GOG provider started a new process from the verified purchase
checkpoint `10d19135a3464a478e57b0c0249f5c14`. Its new offer was
`7d1442bb29844356aafee2eec3c9f36e`. The client download and private slot
matched the archived offer. The ledger retained the original purchase.
EST-929 was still docked at UPV-940 with two Water and 54 Cr.

The Bazzite pilot used private build `bc4a3bb0` and the same in-game menu
path. X4 reported the passenger at 112.29 s and control at 115.88 s.
The driver selected both units on the mounted slider and confirmed once
at 127.54 s. The receipt arrived at 143.53 s. Reopening the window
fetched a distinct server view at 153.20 s.

| Observation | Before sale | After reopening |
| --- | ---: | ---: |
| Map header in the trade window | 54 Cr | 158 Cr |
| Company balance in the footer | 54 Cr | 158 Cr |
| Water aboard EST-929 in the trade window | 2 | 0 |
| Free cargo space in Water units | 23 | 25 |
| Water slider range | −2 to +1 | 0 to +2 |
| Underlying local balance and Water cargo | 54 Cr, 2 | 54 Cr, 2 |

The display change applies only to the active trade window with an
observed Company market. The stock header in that window uses the same
balance as the slider. Other screens and the local economy can still be
out of date. The trade window also showed a red item warning with no
new order selected. Its cause is unverified.

The same X4 process returned to the title. The participant guard again
recorded a socket loss on return. The launcher exited with code 0.
After the last departure, Fedora saved
`6bb0af9f11a84d8eb5ed9b7798320dfd`. The ledger contained the original
purchase and one confirmed sale for 104 Cr with no challenges. The save
held 158 Cr, zero Water on EST-929 and 4,040 Water at the station.
Marker and registry verification passed. The save SHA-256 was
`acd5cfc26ea5b1da31addb8af456a893323ac9a899b8f03b63ada040fa019a4a`.

## Rejoining after the sale and attempting to undock

Fedora GOG `0f1fd5d3` restarted from the sealed sale checkpoint. Its
first admission, `d15602c74d9f4879bc8ec816733ff704`, matched the download
and the private save slot. One Bazzite Steam client at `a18291c2` used the
Multiplayer menu with the optional `--company-undock-test` enabled on both
sides. EST-929 passed from passenger to controlled after 3.58 game seconds.
The stock market displayed 158 Cr, zero Water aboard and a limit of two
units at 53 Cr each. One confirmation bought both. The client saw a
106 Cr receipt and a balance of 52 Cr after 10.75 game seconds.

The client observer identified the occupied bay. The local undock hold
was never confirmed. The automated driver timed out after 110 real
seconds without invoking Undock. Fedora received no departure request.
The original X4 process returned to the title. The participant guard
recorded a socket loss on return and the launcher exited with code 0.

Fedora paused and saved `926cea8f08f44bcd8e2f1e0eff556ebf` with SHA-256
`7a7d36863cdfa5b5726a32b6f826ec74c9cb0c154d16f3a1e5944d3d53333742`.
The original purchase and sale survived. The second purchase appeared
once. EST-929 was still docked with its captain PWC-396, two Water and
52 Cr in the shared account. X4 measured two fewer units at the station
across the purchase itself. Its stock changed by much more across the
full session, so comparing the two saves would misstate this transaction.

### Why the first departure never reached Fedora

Two disposable Linux clients then loaded the same admission bytes
individually through the direct launcher. The loopback host simulated
world callbacks. The first client remained a passenger for over one
minute after resume. The second took control. Its trace showed all of
the following in X4 before any new transaction.

* X4 granted undock permission. The player was the pilot.
* The external trade bay at UPV-940 returned the seed `0` with macros
  `dockingbay_arg_s_01_hightech_macro` and
  `dockarea_arg_m_station_01_hightech_macro`.
* The seat parser discarded the snapshot. The local purchase bridge
  and server would also have rejected this seed.

At `99a1ffd9` a literal zero is valid for departure. It must match
exactly. The bridge and server share the request validator. The client
also checks the X4 bay object at each read and lock change. That object
reference stays in the client process. The provider independently
verifies its own ship, captain, station and occupied bay before dispatch.
Swapping the local bay for a different object with identical seed and
macros blocked both dispatch and release in the Lua fixture.

### Confirmed departure from UPV-940

The comparison used a **new copy of the same sale checkpoint** and
`99a1ffd9` on both computers. It did not spend the 52 Cr left in the
previous test. The pilot reached ship selection in 83.38 real seconds.
The offered save `3321a98e973b4dbb8117a809fdf065ce`, private download
and installed slot had identical hashes. This was an automated test of
the stock menu callbacks with one pilot on the LAN.

| Client event | Client game age in seconds |
| --- | ---: |
| Boarded EST-929 as a passenger | 211.53 |
| Took control and received the local undock lock | 215.11 and 215.15 |
| Submitted one purchase for two Water at 53 Cr each | 225.91 |
| Received the 106 Cr receipt, 52 Cr balance and two Water aboard | 236.83 |
| Invoked the registered Undock button once | 236.85 |
| Released the local lock on server confirmation | 261.15 |
| Observed native start and end events on the bound ship and bay | 261.522 and 265.530 |
| Verified physical departure including assignment clearance | 321.211 |

The client waited **24.30 game seconds** for clearance. On Fedora's own
clock, X4 dispatched the order at 239.145, matched the native undock
event at 248.242 and verified the empty bay and cleared assignment at
260.740. The two game clocks cannot measure network transit time.

At 3, 15 and 32 seconds after the client's undock event, X4 reported
the same controlled ship in a zone, outside storage, with no physical
dock and no entry in the old bay's docked list. The bay was still
assigned to the pilot. After a short forward thrust and brake input the
observer confirmed that both sides of that assignment had cleared.
This explains why the earlier observer could wait beyond the undock
event. It does not show that thrust is necessary at every station.

The same client process returned to the title. The participant guard
again recorded a socket loss on return. The launcher reported exit 0
and verified cleanup. Pilot motion forwarding was disabled in this
trade test, so it cannot establish persistence of the short client flight.

On last departure Fedora paused and saved
`bf80cd7846d34300a7ee8a95ccea2159`. Its SHA-256 was
`70cd1468db77fc48104324a7f04e07426629fb72b7419e0c7973de5732f08e0e`.
The purchase and undock records identified the same ship, station and
bay on the provider. Independent inspection of the saved world found
EST-929 undocked with PWC-396, two Water, 52 Cr, two purchases, one
sale and zero challenges. The marker and registry passed verification.
This last save has not itself been loaded in another game session.

## Flight after a purchase and confirmed undock

On 15 December a new pair of base-game Linux X4 processes ran
`f739fd75` on a private LAN. Fedora GOG started from a separate copy of
the earlier sale (`6bb0af9f`). A Bazzite Steam pilot connected through
the Multiplayer entry in the start menu. Ship selection took 83.49
real seconds from the waiting-for-world event. The offered checkpoint,
download and local slot matched byte for byte (`5b3610d4`).

The pilot selected **EST-929** at UPV-940. This time the pilot sent
flight data, with both motion wake options enabled. The provider
enabled Company ship positions, attitude and the stationary successor
trial. In the client, the pilot can hold the controls while docked.
Position sampling waits until X4 reports free flight. Lua fixtures
also covered docking during a pending measurement. The client discarded
it and reset the velocity baseline before sampling again. The live pilot
did not return to the dock.

| Client event | X4 game seconds |
| --- | ---: |
| On board as passenger | 211.53 |
| Took control | 215.11 |
| Confirmed two Water at 53 Cr each | 224.67 |
| Received the purchase receipt, 52 Cr left | 235.88 |
| Requested undock through the stock widget | 235.90 |
| Received server clearance | 260.98 |
| Local undock began and ended | 261.13 to 265.14 |
| First acknowledged flight sample, by capture time | 288.85 |
| X4 confirmed release of the local bay assignment | 289.06 |

The bay remained assigned 15 game seconds after the local undock
ended. A short forward thrust followed by braking cleared the bay.
The pilot recorded 228 acknowledged samples, 227 with velocity.
The peak measured speed was 50.23 m/s. The ship moved 91.09 m between
the first and last acknowledged samples and stayed at rest for the
last 26.88 game seconds. This distance excludes the initial motion
out of the docking bay.

The pilot returned to the title in the same X4 process. As before,
the participant guard detected a local socket closure before the title
event. The launcher reported exit 0 and confirmed cleanup.

Fedora accepted 228 samples and checked two position writes in X4.
The recorded 90 m move used sample 19, when the ship was still braking.
The server found the ship within its one-metre tolerance 26 times.
At pause the target matched the pilot's last sample (234).
The ship had moved 90.40 m from its first server position.

| Comparison with the last acknowledged sample | Distance | Rotation difference |
| --- | ---: | ---: |
| Paused X4 readback | 0.691 m | 0° |
| Saved X4 world | 0.690 m | 0.000003° |

Checkpoint `642bd57ae15f4a6faed1f7ff1719f875` passed the marker and
registry checks. EST-929 was in space with its original captain
PWC-396, two Water and a Company balance of 52 Cr. The ledger retained
the original purchase and sale and recorded the new purchase once.
The station lost two Water at the transaction. Its stock continued
changing during the session, so comparing only the two save files
would overstate the size of the purchase.

This test covers one scripted Linux pilot leaving a station. A second
pilot did not observe the manoeuvre. There was no Windows or internet
leg.

### Taking the helm after a cold restart

Fedora started a new GOG X4 process on a copy of `642bd57a`. The new
offer `241f2144` preserved the position and rotation in the saved XML.
PWC-396 was still at the helm. Two Water, 52 Cr and all three ledger
entries matched. The Bazzite client used a fresh profile with the same
options and no automatic trade or flight inputs. The list appeared after
84.37 real seconds. The client downloaded the new offer, verified its
local slot and observed the matching marker in X4. The test did not
inspect the exact bytes read by the engine.

The pilot boarded as a passenger at game time 337.42 and took control
at 341.00. The first acknowledged position came 29.83 real seconds after
the seat check. All 175 samples over 23.39 real seconds were within
0.44 mm of the XML position and 0.691 m of the previous pilot endpoint.
The maximum difference on any rotation axis was 0.000003°. All 174
velocity measurements were zero. The first sample has no velocity.
The pilot returned to the title in the same process, again with a local
participant socket closure. The launcher exited with code 0 and verified
cleanup.

The server accepted all 175 samples. In 28 inspections the ship was
already within tolerance. The server issued no position or rotation
writes. After the last pilot left, the server paused and confirmed
`3a0d5bc0a3424ee8905c13d209b9d5ed`. The ship's saved position and
rotation matched the previous save exactly. The captain, two Water,
52 Cr and all ledger entries were unchanged. The provider exited with
code 0. No subsequent load of this final checkpoint was attempted.

### Identifying a berth on a later admission

The original departure trial checks for a confirmed trade on the current
reservation. A pilot who left while docked may therefore be unable to
depart without trading again. A receipt alone cannot establish the
ship's present berth.

An offline catalogue check used `include_berths=True` during the normal
registry scan. In saves `6bb0af9f`, `5b3610d4` and `3321a98e`, EST-929
and BBS-493 occupied neighbouring external bays at UPV-940. Both bays
had the same bay and dock area macros. Neither had a saved seed
attribute. Their connection names differed by a trailing `1`. The two
bay component references were also distinct in `3321a98e`. Those
references are local to a single save.

After departure, saves `642bd57a` and `bf80cd78` still located BBS-493
in the bay and found no station berth for EST-929. This read-only
observation records a missing seed as unknown. It neither grants
departure nor substitutes for checking the occupied bay in both
running games.

### Leaving a saved berth without trading again

On 15 December, server and pilot at `1d6e2db4` used another isolated
copy of the earlier sale (`6bb0af9f`). The Fedora provider additionally
enabled `--trial-saved-berth-undock`. The client used the existing
undock and flight options. The pilot selected EST-929 from the X4
menu after 83.73 real seconds of waiting for the ship list. The local
slot matched the downloaded offer `febc6be1`.

The optional server check uses the berth from the verified admission
snapshot and looks for a native confirmation of a purchase or sale by
the same registered ship at the same station and sector. The ledger
showed such a trade for EST-929 only, despite BBS-493 being docked
next to it. A historical receipt can predate the current visit. It
does not identify the physical bay. If the seed is absent from the
save, only a live report of zero proceeds to the native checks.
The existing captain, reservation, order and live occupancy checks
still apply. A confirmed departure consumes the fallback for that seat.

The automated widget driver stopped before invoking the button because
its private logging helper was missing. The normal client hold was
already active. A single pointer click on the grey **Undock** button
in the isolated X4 window requested departure. The client did not open
the market. The provider observed one undock event for the same ship,
station and bay. X4 reported an empty, unassigned bay and no queued
orders after 22.467 server game seconds from dispatch. The client
released its hold at local game time 257.95 and began undocking at
258.13. These clocks are independent.

After a short thrust and braking manoeuvre the pilot had 247
acknowledged positions covering 90.62 m. Peak speed was 50.21 m/s.
At pause, the target matched the last sample (249). Checkpoint
`6be0a3514c004238828b5bbacbdba2ba` passed the marker and registry checks.
The saved ship was 0.376 m from that target. The original purchase and
sale remained, with zero new transactions, 158 Cr and no Water aboard.
The pilot returned to the title in the same process, again recording
a local socket closure. Both launchers exited cleanly.

This is one Linux LAN departure at UPV-940 after a prior trade. The
final save has not been reloaded. The pointer click was automated.
Windows and human interaction remain untested. Client notices added
later at `39537e6e` have Lua fixture coverage only.

## Timing and resource limits

The ship list took 100.04 real seconds on the purchase run and 107.34
on the sale run, measured from the client's waiting-for-world event.
Confirmation took 10.26 and 15.99 **game seconds** respectively.
These are whole transactions including the X4 simulation.

| Fedora service | Purchase run | Sale run |
| --- | ---: | ---: |
| Ready, no pilots, 65 s sampled | 7.53 | 7.53 |
| Preparing the ship list, 95 and 105 s sampled | 7.78 | 7.72 |
| One pilot in the trade session, 90 s sampled | 7.49 | 7.57 |

Values are CPU seconds per second over complete five-second intervals.
The service includes X4, software rendering and helpers. Python used
about 0.60 CPU seconds per second during list preparation and 0.06
during the trade sessions. These measurements do not separate the
renderer from the simulation. No internet or Windows pilot participated.

## Reusing the verified ship catalogue

The two live trade runs above used a provider that parsed the saved
registry a second time for ship selection. Only live position tracking
already reused the verified scan. The provider now collects Company ships
during publication for every session that requires ship selection.
The catalogue is tied to the exact confirmed checkpoint. Admission still
rehashes its bytes, checks the marker and filters occupied ships.
Captain seeds are collected for position tracking or the undock trial.

One offline comparison on Bazzite used the retained offer `7d1442bb`
with 5,055 registry entries. Separate registry verification and catalogue
construction took 7.863 and 8.091 real seconds. Collecting ships during
verification and rechecking the confirmed digest took 9.303 seconds.
The full registry evidence and all five Company ship records matched.
That comparison measures local parsing only.

In the next Fedora session the ship list appeared after 84.13 real
seconds. The provider's Python process used 2.49 CPU seconds over the
30 seconds following the first observed checkpoint confirmation, versus
22.57 and 25.55 for the previous two runs. Process samples were five
seconds apart and could miss the exact confirmation time by one interval.
The whole service still consumed 7.62 CPU seconds per second during list
preparation and 7.54 with one pilot in the trade session. These three
sessions used successive saves and different options. They do not
establish a guaranteed speedup or a lower hardware requirement.
The repeat with the zero seed fix took 83.38 seconds to ship selection.
Over the corresponding samples the service used 7.59 CPU seconds per
second during list preparation and 7.22 with the pilot in the session.

## Two pilots spending the same 158 Cr

Two isolated native X4 9.00 clients ran on one Bazzite machine at
`4966ad84`. They used the private in-game menu over TLS on the LAN.
A separate Fedora laptop ran the GOG provider at `5721675d` with
software Vulkan. The source was a copy of `6bb0af9f`. Company trading,
sales, fleet orders, departure control, movement and cockpit playback
were enabled. The harness also enabled the motion wakeups, saved-berth
trial on the provider and server position writes. It exercised the
underlying menu clients with private automation, not the distribution
launchers. No combat or travel trial was active.

| Pilot | Offer checkpoint | Time to ship selection | Water ordered | Result | Water in final save |
| --- | --- | ---: | ---: | --- | ---: |
| EST-929 | `63ca4e42` | 86.01 s | 2 × 53 Cr | Confirmed | 2 |
| BBS-493 | `fde2fd51` | 88.14 s | 2 × 53 Cr | Refused | 0 |

Each pilot reached ship selection from the waiting-for-world event.
EST was absent from the second pilot's four remaining choices. Each
download matched its offer. Both pilots observed the expected marker
and pause, then took the controls at UPV-940 in Black Hole Sun V. The
process identity matched at title, admission and return. A matching
marker alone cannot identify the exact file X4 opened.

### What needed intervention

The harness released the stock DockedMenu trade callbacks about 11 ms
apart. BBS assembled 40 rows in about 22 seconds. EST hit the first
page timeout after 20 seconds and needed another opening. The pending
sale authorization on BBS expired while waiting. The automated cart
check stopped before submitting either purchase. The two stock carts
visibly showed 158 Cr available and a debit of 106 Cr each. Both still
displayed a misleading missing-item warning.

Two private input helpers then clicked the ordinary confirmation buttons.
Their start times differed by 0.17 ms. This measures the input helpers,
not the arrival order on the server. Each local purchase statement matched
its own server ledger entry by full order ID, ship, station, ware, quantity
and price. The confirmed deal debited 106 Cr, added two water and removed
two from the station. The second returned `not_tradeable`. The two orders
together exceeded the account balance. The refusal covers several checks,
so it does not identify insufficient funds as the only possible cause.

After reopening each trade window separately, both trade windows and
both map headers showed 52 Cr. On closing trade, the BBS station menu
showed the old 158 Cr again. This run does not demonstrate automatic
cross-client balance refresh.

### Last departure and save

EST used the stock Undock action once. The server recorded one undock,
and the client resumed flying after clearance. BBS returned to the
title first. EST then accelerated and stopped 85.62 m from its previous
rest position on the pilot trace, with another 234 acknowledged motion
samples including the stationary period. The session recorded 2,004
received samples, 2,003 with velocity, and four verified position writes.
A transport acknowledgement is not an X4 write.

The two clients each returned to the title in their original process,
then exited to desktop normally. Their local guards recorded
`local_participant_unverified` during the return. The provider observed
the other pilot continuing after BBS left, then paused, saved and
published `25812a72` after EST left. The saved XML and ledger agreed on
52 Cr and the two cargo outcomes above. Previous ledger entries were
unchanged. BBS stayed docked with its captain and four energy cells.
EST retained its captain in free flight. The last acknowledged position
(sequence 2066) and the position in the save differed by 2.003 mm.
Both launchers and the provider reported no owned processes remaining.
No cold reload of this save, Windows session or internet test was part
of this run.

### Follow-up on the initial timeout

The first page can wait for an earlier pilot and a native survey with a
35-second timeout of its own. The client now uses the existing 90-second
total budget for the first page. Later pages keep the eight-second limit
and cannot extend that budget. Offline Lua tests cover the queued read,
delayed last packets and loss of the active seat. The live results above
predate this change.

## Cold restart, purchase and resale

The Fedora GOG provider at `5721675d` restarted from a copy of
`25812a72` and its sealed ledger. One native Bazzite pilot ran at
`4a96f37b` with the previous menu options. The private overlay recorded
callbacks and account values. Pointer and keyboard input was confined to
the isolated game display.

* The first offer `f2a83dc5` retained 52 Cr, both captains, both cargo
  inventories and the saved pose of EST-929. All five ships were listed.
  The first ship selection was accidentally cancelled with the keyboard.
  Reopening the pinned server in the same process offered the very same
  checkpoint. Ship selection took 86.45 seconds initially and 0.34 seconds
  on reuse. The downloaded and installed files matched the archived offer.
  X4 showed the marker and pause, with BBS-493 controlled at UPV-940.
* The first board delivered 38 rows in 23.57 seconds. BBS had four energy
  cells with no corresponding station offer. It could buy food rations.
  Selecting one unit showed a 21 Cr debit and no missing-item warning.
  The provider confirmed the purchase after 12.04 real seconds on the
  client clock. Closing trade showed **31 Cr** in Dock Interactions while
  the unmodified local wallet still read 52 Cr.
* Reopening took 16.32 seconds. The stock slider allowed the pilot to sell
  the newly acquired unit for 20 Cr. The pilot closed trade before the
  receipt arrived. During the wait the station reverted to the local
  52 Cr. At confirmation, 14.11 seconds from pending, the station header
  switched to **51 Cr**. A follow-up change retains the observed 31 Cr
  pending settlement. Only the offline fixture has exercised that change.
* The pilot clicked Undock once. The server refused before dispatch.
  The final save contains a BBS request with status
  `duplicate_or_attempted` and an order ID distinct from EST's earlier
  departure. The old script retained EST's nonempty attempt identifier
  across the restart and refused **every** subsequent departure. The
  first installed row and the row after trading both referenced the
  current menu callback in this run. An early-bound button on a different
  startup sequence remains a separate concern.
* After the last pilot returned to the title, the provider paused, saved
  and published `ce1db845`. Both sides reported clean shutdown. The final
  save had 51 Cr, BBS docked with four energy cells and no food, and EST
  with two water. All prior ledger entries were intact. Unpiloted EST
  moved 0.447 m and turned 0.428° between admission and the final save.
  There were no pilot position writes in this run.

Both boards completed in this single-pilot run. The concurrent first-page
timeout from the previous test still needs a simultaneous two-pilot check.

## Offline check of repeated local page requests

The provider's local market reader retries every 250 ms. Its X4 Lua
counterpart used to receive at most one packet per update. A delayed
update could spend its whole turn answering an old request while newer
offsets waited. The new reader drains at most 16 packets, answers each
identical request once per update and stops when a new native survey
starts. Retries on later updates still work.

A LuaJIT fixture used 38 short mock rows, one response to the initial
survey on update two, and a request every 250 ms for the current page.
The following times are simulated through receipt of all 38 rows by the
provider. They exclude the pilot connection and X4's actual survey work.

| Simulated X4 update interval | One packet per update | Bounded drain |
| --- | ---: | ---: |
| 250 ms | 1.25 s | 1.25 s |
| 500 ms | 11.50 s | 2.50 s |
| 750 ms | 32 of 38 rows by 34.50 s | 3.75 s |

Each case triggered just one native survey. The test demonstrates a
queueing effect under the specified timing model. It does not measure
the frame intervals or explain the full trading delay on Fedora.

## Two first openings and a second departure attempt

Two clean Bazzite pilots and Fedora used `f8ff0656` on a new copy of
`6bb0af9f`, before any undock attempt. The two stock requests appeared
at the same displayed simulation time, 293.66 seconds. Both pilots
obtained all 37 offers on the first opening. Client-clock waits were
23.91 s for EST and 55.56 s for BBS. The 90-second overall budget was
in place. This run preceded the bounded drain of local retries.

BBS bought one food ration and closed the map while payment was pending.
Dock Interactions rendered 158 Cr, then 137 Cr on confirmation. The
native balance on the client remained 158 Cr. EST used the saved berth
and an existing purchase instead of making a new one. It left, flew
and braked. The server accepted 1,355 samples through sequence 1402.

The first version of the new completion check failed in X4. It tried to
use the raw request ID as an MD table key. X4 reported a failed write
after the physical departure. The table remained empty and BBS received
`duplicate_or_attempted` before dispatch. Both pilots returned to the
title and exited. Checkpoint `6837ab0d` preserved 137 Cr, the food purchase,
BBS at the berth and EST in free flight within 3.1 mm of its last report.
This checkpoint is retained as failure evidence.

The next version records stable request IDs as **list values**. It checks
the appended ID before confirming the corresponding dispatch nonce. A
standalone departure without a provider ID remains single-use. A nonempty
legacy attempt with no matching completion retains the hold. The separate
idle NPC pose experiment accepts only the standalone confirmation.

## Two confirmed departures, one confirmed flight

The next run used revision `271538bb` and another copy of the clean
158 Cr donor. Two private Linux X4 clients on one Bazzite machine joined
the GOG server on Fedora over the LAN. EST-929 joined first. Its seat
was absent from the second ship list, where the second pilot chose BBS-493.
Each client verified its own offered checkpoint and reached the helm at
UPV-940. The two ship lists took 85.24 and 86.92 seconds to arrive.

Both opened Trade together. Each saw 38 entries on the first attempt.
EST waited 21.95 seconds and BBS waited 21.45 seconds. The earlier run
had 37 entries and a different simulation schedule. This is one paired
observation, insufficient to attribute the change to the retry limit.
BBS bought one food ration for 21 Cr and closed the panel before the
receipt. Its dock header changed to 137 Cr while its native wallet and
the other pilot's last observed balance remained at 158 Cr.

Each pilot clicked Undock once, EST first. Both waited for clearance.
Server X4 verified both departures and persisted the two request IDs
in order. The latest confirmation nonce matched the attempted nonce.
Both local clients entered flight and received brief throttle and brake
inputs. Only EST supplied confirmed motion. The server accepted 1,260
samples through sequence 1,306, including 1,259 with velocity. BBS
had zero acknowledged samples and neither observer received a snapshot.
Both clients reported controlled seats. The missing BBS flight remains
an open defect.

BBS returned to the title first. EST continued sending. After EST left,
confirmed checkpoint `8147facd` held both ships in space, the two releases,
137 Cr and one food ration plus four energy cells on BBS. The EST endpoint
was within 4.3 mm of its last report. The BBS position proves server
departure only. Both clients reached the title in their original X4
processes and exited. The provider stopped and its listener closed.
This run provides no Windows, Internet or human flight acceptance.

## Cold return of the pilot with no motion

The follow-up used revision `0653b549` with a copy of `8147facd`. BBS-493
joined alone, first and in space. This removes both the late admission
and the local departure transition. It cannot distinguish those two
variables.

The Fedora GOG server offered `d4705a31` after restart. Both XML positions,
the completed departures, cargo, ledger and 137 Cr survived. The archived,
downloaded and installed save hashes agreed. The client observed the
marker and pause, but did not independently prove which exact file X4
read. Its first BBS sample was 1.22 mm from the saved coordinates.

The new startup diagnostics recorded the seat and profile check, free
flight and local send. The launcher then matched a datagram, verified
the local peer and validated its own ship's position. A short throttle
input followed by braking displaced BBS by 82.91 m. Peak reported speed
was 73.88 m/s. The last report showed zero velocity. The client recorded
231 acknowledgements through sequence 235, including 230 with velocity.
It returned to the title in the same process, exited with code zero and
confirmed cleanup.

The server accepted the same 231 samples. Its final input and paused
position check both reached sequence 235. It made two verified writes
and 30 checks within the existing one-metre tolerance. After the last
exit, checkpoint `5099c581` placed BBS 0.1164 m from the pilot's last
position. EST's position, both earlier departure IDs, the confirmation
nonce, cargo, ledger and 137 Cr were unchanged. The saved gzip hash
matched the confirmed manifest. The provider and private display closed.

## Late return in open space

The two-client comparison used revision `0653b549` with a separate copy
of `5099c581`. Both ships started in space about 1,593 m apart. EST joined
first and BBS second. The pilot lists reported each other's correct
index. Both logged the complete flight startup sequence. BBS flew 82.90 m
and braked. EST turned at the station. The server accepted 1,434 samples
from EST and 587 from BBS. Late admission alone did not reproduce the
missing BBS stream. A docked repeat with the new diagnostics is still
needed to locate the earlier failure.

Neither client subscribed to any ship. Both received zero snapshots.
The admission XML showed an NPC captain in the pilot chair on each ship.
The active pilot selection in MD and the local cockpit reader both
excluded such ships even when the other pilot was on the roster.

**No new final save** was confirmed in this comparison. After BBS left,
verification of an EST pose write for sample 1,460 expired within the
running session. The last successful check covered sample 1,454. The
provider reported a four-second verification timeout before EST returned
to the title. No final pause receipt was recorded. The failed work area
retains the confirmed late admission `7ca0749d` and the unmodified donor
remains separate. The exact native attitude at failure was unavailable.

Revision `85642e0e` permits a read-only radar observation of a crewed
ship on the current active pilot roster during a menu session. It keeps
the sector, range, registry, ownership, crew and local visibility checks.
The ordinary nearby search still skips crewed ships. These contacts may
acknowledge a position but cannot enter local flight playback. The
read-only flag stays local. A roster removal drops the contact and an
eligibility change requires a fresh view. The MD schema and 81 targeted
tests passed, including simulated crew changes, loss of visibility,
acknowledgement and exclusion from local playback.

## Live radar reception with NPC captains

The repeat used `85642e0e` and another copy of `5099c581`. It kept the
same provider configuration, first pilot EST and late pilot BBS. The
two admissions were `c3b2a918` and `eaa3f5b6`. Both ships had NPC
captains on both admissions. The pilots were about 1.59 km apart. BBS
flew and braked. EST stayed still this time. The earlier failed turn
was not repeated.

| Observer | Other pilot | Received | Span | Updates per second | Median delay | 95th percentile |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| EST | BBS | 273 | 35.36 s | 7.69 | 79.9 ms | 161.7 ms |
| BBS | EST | 272 | 35.05 s | 7.73 | 88.0 ms | 177.4 ms |

Both clients used the same Bazzite host clock. Delays run from native
capture to processing the snapshot in the receiving Python client, via
the Fedora server on the LAN. They exclude rendering. The largest
intervals between received updates were 269.8 ms and 353.7 ms respectively.

All 545 observed snapshots matched the other pilot's acknowledged index,
sequence, XYZ and velocity exactly. Every acknowledged sample between
the first and last received sequences was accounted for. The source
sequence numbers themselves were not contiguous. EST received 32 BBS
samples with nonzero velocity. BBS moved 87.08 m and reached 76.68 m/s.
Only one ship moved, and the observer intentionally did not write the
ship's local position or velocity. This establishes bidirectional
transport for these contacts. Visual playback, Internet latency and
Windows gameplay still need separate tests.

The server counted one nonempty view for each pilot and confirmed
273 and 272 snapshot receipts. After BBS left, EST continued publishing.
Both launchers verified a return to the title in the original process
and clean exits. Confirmed checkpoint `fb23e416` retained 137 Cr, the
two purchases and one sale, four energy cells and one food ration on
BBS. The stored positions were within 0.53 mm (BBS) and 0.35 mm (EST)
of the final pilot reports. Marker, registry and save hash checks passed.
This successful save does not resolve the earlier turn timeout.

The next step for crewed flight is to prove that a client can move the
observed Company ship while its existing NPC captain remains assigned.
An active pilot entry alone gives no authority to take the controls
away from a working captain. The first experiment should use an idle
captain on a disposable save and verify that leaving the view stops
playback and preserves the crew and orders.

## Following a remote pilot with an idle captain

Revision `f40d9f9b` adds a narrow playback path for the same-process
menu with cockpit playback enabled. The remote pilot must appear on
the authenticated roster and the same ship must be on local radar.
The local Mission Director checks for an idle Company captain on
the bridge, Wait as both current and default order, no trade, and
an empty queue. The proof expires 250 ms after the request. Lua
rechecks the actual NPC, seat, queue and roster revision before each
write. A changed assignment or a newly queued order blocks the write.
The other MD-only conditions can change between polls. This path
does not issue orders, take over a seat, set native velocity or place
a ship across sectors. A crewed contact without the proof remains
available for observation.

The 85 focused tests passed, including simulated captain replacement,
expired proof, loss of roster and a new order between reading and
writing. The observer XML passed the game's MD schema.

### Same-sector live trial

The Fedora GOG server started from a fresh copy of `5099c581`. Two
Linux clients on Bazzite connected via the menu over the LAN.
EST-929 joined first (`cf2a04e6`) and remained at the controls without
flight input. BBS-493 joined later (`71557fb4`), accelerated straight
ahead, coasted and braked. Both ships had NPC captains on admission.

| Observer | Peer | Matched snapshots | Updates per second | Median delay | 95th percentile |
| --- | --- | ---: | ---: | ---: | ---: |
| EST | BBS | 206 | 7.71 | 79.1 ms | 136.5 ms |
| BBS | EST | 206 | 7.86 | 79.5 ms | 142.9 ms |

Both observations matched every confirmed peer sample in the observed
interval by index, sequence, XYZ and velocity. Timing here still ends
at receipt in Python. BBS travelled 84.987 m, peaking at 74.43 m/s.
EST's local X4 read BBS back at 84.986 m from its origin. The last
logged native position was 1.95 mm from the pilot's final report.

The observer counted 254 native readbacks across 11 logged examples.
The largest difference between the requested and actual position in
those examples was 1.90 mm rounded up. This measures setter accuracy.
When comparing the same readbacks to a linear interpolation of pilot
samples at the observer's actual read time, the estimated separation
reached 12.66 m. Capture to readback took 76.7–228.9 ms. The two
clients shared a monotonic clock. No display latency was measured.

After BBS left, EST logged the five-second stale-data cutoff and a
withdrawal. Both returned to their original title process and exited
cleanly. This short run did not test a human view, a turn, travel mode,
the native speed display, a Windows client or an Internet link.

The final confirmed checkpoint `c4d1bd38` preserved seated captains
YRK-852 on BBS and PWC-396 on EST, 137 Cr, the previous trade ledger
and cargo. The stored positions were 0.0785 mm and 2.13 cm respectively
from the final reports. The provider stopped cleanly. Save inspection
does not attest to every intermediate client-side order or prove a
subsequent cold load of this new checkpoint.

## Cold restart and native speed trial

A cold Fedora launch restored a copy of `c4d1bd38` on revision
`674c8531`. The two subsequent admission saves (`9ef6fa54`, then
`46238aff`) preserved XYZ and attitude of both ships. The first
controlled poses of EST and BBS differed by 0.41 mm and 0.079 mm
respectively from the saved coordinates. The earlier BBS flight ended
at the same position as its first sample on rejoining.

This test added continuous playback, the short flight trail and native
velocity on the clients. The server enabled the flight trail. A local
preflight still expected these options to be off. It stopped before
the first connection and was corrected to require the trial flags.
The two clients then received 225 and 229 matching peer samples.
The observer followed the full 82.025 m BBS flight in position.

**Native velocity failed on this revision.** The first set returned
0.015 m/s. X4 could not store the captain under a raw string slot
key in an MD table. All 384 later attempts were refused, and the
stop result remained uncertain. The static XML schema and mocks
had accepted this syntax. Revision `947994d6` stores the captain
in one named field per slot, alongside the existing lease fields.
The first trial still produced confirmed checkpoint `5cd4a00c` with
both crew positions retained and each ship less than 0.5 mm from
its reported endpoint. The velocity failure occurred on the observer.

### Repeating the velocity trial with named slots

A fresh copy of the same `c4d1bd38` world was used. The runtime change
was limited to the velocity MD file. First and late admissions
`282f8ccf` and `843a2f90` preserved both ship poses. The two clients
each received 109 matching snapshots. BBS reached 77.32 m/s. EST's X4
followed BBS for 89.385 m and confirmed native velocity repeatedly.
The tenth successful set logged 59.771 m/s for a 59.772 m/s command.
Only the first three and every tenth successful set were logged.
No velocity refusal or uncertain stop appeared. These samples do not
establish the HUD reading, the peak native speed or an emergency stop
while still moving.

The 15 logged position examples covered 352 readbacks. Maximum error
to the requested pose was 1.344 m rounded up, including motion between
write and readback. The last logged pose matched the final pilot XYZ.
The estimated largest separation from the simultaneous interpolated
pilot track was 13.53 m. Median capture to native readback was 182.6 ms.

**Server failure.** The server received both clients' final positions,
but the ship pose bridge discarded a reply with the matching request
prefix for BBS sample 66 at 2.11147 s, past its two-second apply
deadline. The payload was never checked. No server write was verified.
Both movement grants were revoked. Clients returned to title and exited
cleanly. The provider stopped without publishing a final save. The last
confirmed state is the late admission, before this flight. This is a
different phase from the earlier four-second verification timeout.

## A late dispatch and two flight legs

Revision `cea5855a` gives a same-sector apply callback four seconds
from issue, inside the host's seven-second response window. It never
reissues the write. Ship identity, status and the independent follow-up
verification still have to pass. Transfer and locate retain their
two-second deadlines. A regression using the recorded 2.11147 s delay
failed on the previous bridge. The callback payload in that test is
synthetic. Valid callbacks at 2.11147 and 3.99 seconds pass, a wrong
actor or expiry fences the writer, and duplicate callbacks do not
dispatch another move. All 64 targeted pose tests passed.

A fresh copy of `c4d1bd38` on the Fedora GOG server admitted EST and BBS
at `f94133d4` and `c842e3bc`. The two Linux clients were on the same
Bazzite host over the LAN. The server accepted a validated BBS dispatch
at 2.05335 s, beyond the previous deadline. Seven writes were verified.
No timeouts occurred. BBS flew 87.330 m, braked, flew another 3,223.587 m
and braked again. Its peak reported speed was 339.07 m/s. EST did not
move. Neither ship changed sector or used travel drive.

| Observer | Peer | Matched snapshots | Updates per second | Median delay | 95th percentile |
| --- | --- | ---: | ---: | ---: | ---: |
| EST | BBS | 501 | 7.73 | 85.8 ms | 167.3 ms |
| BBS | EST | 513 | 7.97 | 88.7 ms | 173.4 ms |

Every observed sequence matched a peer acknowledgement in position,
velocity and identity. Arrival in Python excludes on-screen latency.
The longest gap between received samples was 456 ms on EST. The
measured distance between the pilots increased from 1,652.10 m to
4,634.45 m. The observer received 244 snapshots beyond 3 km. X4 on EST
returned seven sampled distances between 2 and 3 km and seven between
3 and 4 km, all increasing. The last logged position matched the
reported endpoint. This is native position evidence on a single radar
track. It does not establish smooth rendering or correct HUD speed.

The apparent 9.49 s gap in *verified* readbacks during acceleration
needs separate treatment. The observer was still reading positions.
Its counter reached at least 563 deviations. In all 21 rate-limited
examples, the ship was within 2.12 mm of the last requested position.
After including expected movement at the acknowledged native speed,
the error was as large as 8.67 m. The velocity receipts and the elapsed
game time were insufficient to certify that physical movement. Some
sampled replay speeds also exceeded the source peak (362.44 m/s versus
339.07 m/s). The two clocks and samples were not aligned for this
peak comparison.

Checkpoint `40d48091` was confirmed after the last pilot left. Both
positions in the XML were within 0.42 mm of their final pilot reports.
Both captains, cargo, 137 Cr, two purchases and one sale survived.
Clients and provider exited cleanly.

## Continuing the visual blend when X4 repeats a position

Revision `dff0049f` keeps the visual estimate across a short frame
when the returned position is within 1 cm of the requested position.
The native velocity acknowledgement must still be present, the frame
must take at most 50 ms, and the continuous flight-trail trial must be
active without the private crossing path. The observation remains a
deviation. It cannot certify native motion. A missing acknowledgement,
larger displacement or longer frame still resets the blend.

Offline replay used actual BBS positions, speed vectors projected into
the flight plane, capture times and Python arrival times with a synthetic
frame clock. The simulated engine returned the setter pose rounded to
single precision. It acknowledged speed every frame or about every
100 ms. At 60 frames per second with per-frame acknowledgements, median
distance from the time-matched linear pilot track fell from 95.21 m to
56.09 m. The 95th percentile absolute error in distance travelled per
frame fell from 1.34 m to 0.68 m. The worst step error moved from
5.49 m to 5.52 m. These results do not prove an improvement in the
worst stutter. All 86 targeted playback and transport tests passed.

### Live flight with the revised blend

The same Linux pair on `dff0049f` admitted EST at `782bf862` and BBS at
`9ade288f`, starting from another copy of `c4d1bd38`. EST stayed put.

| BBS leg | Distance flown | Peak pilot speed | Final separation |
| --- | ---: | ---: | ---: |
| Short acceleration and brake | 83.19 m | 72.96 m/s | 1.71 km |
| Ordinary flight and brake | 3,223.13 m | 337.52 m/s | 4.63 km |
| Travel drive and brake | 6,310.81 m | 853.86 m/s | 10.86 km |

On the second leg the observer retained visual interpolation in all
21 logged deviations. Maximum distance from the requested pose was
2.10 mm in those examples. Across 29 moving observations, the median
distance from the time-matched linear pilot track was 62.30 m and the
largest was 84.05 m. The preceding run lacked timestamps on deviation
records, so the two live medians cannot be directly compared.

**Velocity failed after contact recovery.** While both ships were
stationary, the acknowledged BBS sequence jumped from 387 to 427.
The gap between captures was 5.129 s and between snapshots 5.054 s.
The EST cockpit correctly cut off prediction and reacquired BBS at
zero distance from its local position. During the next flight the
observer still followed BBS to the correct final XYZ, but MD refused
569 speed requests and the final stop at its operation check. The
travel leg had a peak sampled separation from the time-matched pilot
track of 158.73 m. Neither receipt of positions nor a matching
endpoint establishes correct native velocity during that leg.

EST received 769 snapshots and BBS received 802. All matched the
other pilot's acknowledged data. BBS did not receive 22 of the 824
acknowledged EST samples between its first and last observed sequences.
The GOG server verified 12 writes, including a run with a 2.02813 s
dispatch. Checkpoint `2c340732` preserved both endpoints within 0.52 mm,
137 Cr, the previous trade ledger and cargo. Both clients and the
provider exited.

### Releasing the speed assignment after braking

Lua considered a confirmed zero-speed SET sufficient to forget the
assignment. The MD slot remains bound until STOP. The old slot can
therefore block a subsequent command from the new assignment. The
trace recorded an operation refusal, without exposing the exact
predicate. The mismatch was reproduced with a simulated MD slot.
Revision `7f570355` explicitly closes a retained captain's confirmed
assignment even when already stationary. It waits for the matching
STOP receipt before admitting another SET. The regression uses the
5.054 s gap, exercises the pending stop and confirms the next
assignment. All 87 focused tests passed.

## Leaving, returning and accelerating again

At `b52d2aba` the Fedora GOG server started from another private copy of
`c4d1bd38`. Two isolated native Linux clients shared the Bazzite machine.
Each admission used the Multiplayer menu and stayed in the same X4 process
from the menu to the cockpit and back. BBS exited to the desktop between
its two admissions. EST stayed connected throughout. Each archived save,
download and installed copy had the same SHA-256 within its admission.

| Admission | Checkpoint | Waiting for world to ship selection | Outcome |
| --- | --- | ---: | --- |
| EST-929 | `9cff1cc5` | 85.08 s | Stationary observer |
| BBS-493 | `24f48c70` | 89.86 s | Two legs, then a solo logout |
| BBS-493 again | `b0f72df3` | 91.54 s | Travel drive and braking |

EST was absent from both guest ship lists. The first BBS flight ended
3,299.69 m from its start. The return save was 0.532 mm from the last
confirmed position. The returning pilot's first XYZ equalled its previous
last XYZ. The generation changed, the sequence restarted at 1 after ending at 467
and EST reacquired BBS at sequence 2 with zero displacement. All three
admissions shared one registry epoch.

Both departures triggered the five-second stale event while BBS was
stationary. EST received a zero-speed STOP receipt with zero snapback
for assignment 1, applied native speed on assignment 2, then received
the second STOP receipt. The largest logged native speed on EST was
845.23 m/s. No operation refusal or uncertain velocity was logged.
This tests release and reuse across a real departure. The earlier
unexplained stall within one admission was not reproduced.

### Motion samples and flight error

All 1,503 received positions matched their sender's acknowledged XYZ,
sequence, velocity, ship and window. Each direction covered every
acknowledged sample between its first and last observed sequence.
The two BBS sessions were separated at the returning pilot's first
capture on the shared Bazzite monotonic clock.

| From and to | Matched | Capture to receive median / p95 / max (ms) | Longest interval (ms) |
| --- | ---: | ---: | ---: |
| BBS to EST | 466 | 76.7 / 140.7 / 336.6 | 433.9 |
| EST to BBS | 472 | 80.2 / 147.7 / 305.8 | 328.9 |
| Returning BBS to EST | 281 | 89.1 / 163.2 / 242.5 | 335.4 |
| EST to returning BBS | 284 | 83.9 / 173.4 / 230.1 | 334.1 |

For the 281 return samples, median capture to selection took 7.7 ms,
selection to first write 0.1 ms, and first write to observer decode
77.6 ms. These medians describe separate intervals. The last interval
includes relay work and polling on both sides. The observer timing
buffer overwrote 1,560 earlier events, leaving 271 first-flight samples
with paired write and decode times. The independent route log covered
both flights in full.

The travel leg covered 6,367.22 m, peaked at 857.42 m/s on the pilot
and ended 10,904.72 m from EST. At 37 moving readbacks, EST's local
position for BBS differed from the linearly interpolated pilot track
at the same instant by a median 61.82 m and maximum 167.77 m. This
includes intentional playback delay. The last observed endpoint matched
exactly. A correct endpoint cannot establish smooth rendering or combat
accuracy. The run did not exercise Windows, WAN, sector transfers or
combat.

### Final save

The provider accounted for 3,163 acknowledged samples, including 3,158
with velocity. It closed all three grants without dropping a participant
record. Twelve position writes passed verification. One candidate
expired after inspection at age 3.0123 s, before a write. No dispatch
timed out. The last departure paused the world and produced confirmed
checkpoint `8baf6edd`. The saved XYZ differed from the last acknowledged
positions by 0.413 mm for EST and 0.378 mm for BBS. The marker and
registry checks passed. The account held 137 Cr and the ledger retained
three earlier entries. Both clients and the provider stopped cleanly.
This run did not cold-start the final checkpoint.

The provider used its normal motion polling loop. The
[earlier loopback experiment](AUTHORITY-TRAVEL-TURN-20261204.md#provider-wake-during-a-pending-position-read-14-december-2026)
suggests a comparison with `--trial-provider-motion-wake` under the same
two-client load. Measure delivery, server CPU and native pose completion
together.

## Waking the server on pilot input

The GOG provider at `77fd324a` used the same donor, seats, nine original
options and flight procedure as `b52d2aba`. The only new server option was
`--trial-provider-motion-wake`. The versions differ only in the report.
Both runs enabled transport timing on both Linux clients. The second run
also compared both X4 processes' Linux time namespaces and offsets with
the local harness. All these intervals use the clients' shared clock.
No interval subtracts a Fedora timestamp from a Bazzite timestamp.

| Capture to receipt | Normal median / p95 (ms) | Wake median / p95 (ms) | Wake samples |
| --- | ---: | ---: | ---: |
| BBS to EST | 76.7 / 140.7 | 20.2 / 54.9 | 364 |
| EST to BBS | 80.2 / 147.7 | 20.6 / 57.0 | 374 |
| Returning BBS to EST | 89.1 / 163.2 | 20.8 / 54.6 | 293 |
| EST to returning BBS | 83.9 / 173.4 | 20.7 / 55.3 | 298 |

The rejoining pilot's capture to first write took a median 7.92 ms.
First write to observer decode fell from 77.6 to 10.54 ms, with a
204.88 ms maximum in the wake run. All 293 samples paired across both
timing traces. The separate route log measures receipt after decode.
It retained the entire first flight, including the earlier samples
that had fallen out of the observer's bounded timing trace.

**A late receipt accounted for the only count mismatch.** All 1,329
admitted snapshots matched the other pilot's acknowledged positions,
velocities and windows. The provider counted one more receipt on the
returning BBS connection. The original check treated every return from
the receive function as an admitted position and failed. In the last
route event, EST sequence 2146 arrived 12.127 ms after BBS closed its
view. Its payload matched the sender, the accepted count stayed at 298
and the complete client timing trace ended at 2145. The client
acknowledges outstanding traffic after view withdrawal without passing
it to playback. The provider recorded no per-receipt timestamp.

The provider made 3,838 early polls in 3,282 eligible passes. A pending
position request overlapped 3,100 passes. Multiple polls can share one
control deadline. During intervals with two connected pilots, the
provider process averaged 0.071 logical CPUs over 125 s in the control
and 0.073 over 115 s with wake. The respective totals including X4,
software Vulkan and virtual display were 7.39 and 7.33. With one run
per option, different durations and five-second process samples, small
differences in load and simulation rate are inconclusive.

The second guest admission started at the exact last acknowledged
position. Its 6,311.01 m travel leg peaked at 856.77 m/s. Over 35 moving
readbacks, simultaneous separation from the estimated pilot track had
a median of 61.22 m and maximum of 159.14 m. The earlier flight measured
61.82 m and 167.77 m. Faster delivery alone left substantial playback
lag. The server accepted 3,080 samples, verified 13 writes, dropped no
write candidate and saved `ce3c42ef` on last leave. EST was within
0.413 mm and BBS within 2.412 mm of the final pilot positions. Both
clients and the provider exited cleanly.

### Comparing playback on the two recordings

[LibreLancer's correction threshold](https://github.com/Librelancer/Librelancer/blob/68cc540ee41ed296a6bb6f99e1cfb0b055b21c10/src/LibreLancer/Client/CGameSession.cs#L492-L508)
uses distance travelled in a fraction of a second. Its
[physics component](https://github.com/Librelancer/Librelancer/blob/68cc540ee41ed296a6bb6f99e1cfb0b055b21c10/src/LibreLancer/World/Components/PhysicsComponent.cs#L60-L110)
can reduce a visual offset separately from the physics update. This is
an open reimplementation of Freelancer. We have no equivalent evidence
for the original Freelancer or Elite Dangerous implementations.

The offline X4 comparison used the existing Lua flight fixture, the
two real sets of arrival times and a synthetic 60 Hz render cadence.
It used the two axes of the horizontal flight, a simulated speed
receipt about every 100 ms and linear interpolation between pilot
captures. The measured interval runs from the first to last pilot
sample at 1 m/s or more. Step error compares the displacement vectors
over one frame. These results exclude X4 physics and display cadence.

| Replayed policy | Ordinary arrivals, median position / p95 step error (m) | Wake arrivals, median position / p95 step error (m) |
| --- | ---: | ---: |
| Current 150 ms buffer | 66.79 / 1.25 | 62.89 / 1.05 |
| Speed-dependent smoothing | 66.99 / 1.32 | 62.89 / 1.05 |
| Bounded arrival compensation, 125 ms | 55.91 / 0.86 | 54.34 / 1.01 |
| Same compensation, 100 ms | 46.41 / 1.20 | 45.87 / 0.79 |
| Same compensation, 75 ms | 37.89 / 1.35 | 37.42 / 0.60 |

The speed variant reduced the smoothing time from 150 toward 60 ms
as the remaining correction approached 0.33 seconds of travel, using
a one-metre minimum scale. It kept the existing continuity checks.
That adaptation alone did not help. A 75 ms buffer reduced the median
distance on both recordings but increased the worst frame-to-frame
change in step length from 1.78 to 2.78 m on ordinary arrivals. Both
recordings are straight flights. Keep the existing client defaults
until turns, braking and gaps are covered. No Windows, WAN or combat
acceptance follows from this comparison.

### Checking the shorter buffers against turns

The archived [two turning flights](AUTHORITY-TRAVEL-TURN-20261204.md#bounded-compensation-for-irregular-arrivals-15-december-2026)
reproduced 2,469 and 2,570 measured renders with their original code.
The replay then substituted the current playback module at the recorded
arrival and render times. For each trace, the table covers 201 and 223
frames respectively above 1,000 m/s. The step error measures the
difference between the displayed and reference displacement vectors
over a frame lasting at most 50 ms.

| Policy | First turn median / worst step (m) | Second turn median / worst step (m) | Frames extrapolated, first / second |
| --- | ---: | ---: | ---: |
| Current 150 ms buffer | 226.48 / 2.83 | 210.78 / 7.74 | 129 / 126 |
| Speed-dependent smoothing | 226.48 / 2.83 | 210.84 / 8.54 | 129 / 126 |
| 125 ms buffer only | 203.61 / 4.48 | 186.94 / 10.54 | 164 / 167 |
| 125 ms with bounded compensation | 198.24 / 2.80 | 181.33 / 4.85 | 164 / 167 |
| 100 ms with bounded compensation | 170.43 / 2.83 | 154.40 / 7.65 | 189 / 195 |
| 75 ms with bounded compensation | 147.35 / 4.40 | 130.13 / 10.46 | 198 / 212 |

The first number in each distance column is the median position
error against the pilot at the same instant. The second is the worst
single-frame step error. The 75 ms setting extrapolated for 98.5%
and 95.1% of the fast frames. Of the variants compared here, 125 ms
with bounded compensation lowered both median distance and worst step
error on both turns and on the two straight replays at 60 Hz. It is the
first candidate for a two-client test with early provider polling.
These are offline comparisons. No production playback policy changed.

## Bounded arrival compensation with two live pilots

Revision `4740cf51` adds `--trial-arrival-compensation` to the private
Linux and Windows developer menu clients. The launcher can add the
setting only to a fully validated flight descriptor. The source cannot
enable the receiver setting. Lua requires a true boolean, cockpit radar,
continuous playback, native velocity and flight history. Normal playback
keeps the existing buffer. The developer option changes no wire format
or velocity limits. The Windows CLI and descriptor checks ran on Linux.
No Windows binary or distribution package was tested here.

Both native Linux cockpits recorded `buffer_ms=125 arrival_limit_ms=50`
with the same early-polling Fedora GOG server setup as before. EST used
`93b37a9a` and BBS used `5955fd21`. From waiting for the world to ship
selection, they took 85.50 and 89.46 seconds. The clients shared a
verified monotonic clock. The observer received 329 BBS samples and
the moving client received 333 EST samples. All matched the opposite
pilot's confirmed data. Median capture to receipt was 22.9 and 22.1 ms.
BBS flew 86.97 m then 3,221.37 m. During the longer leg, 28 moving
observations showed a median spatial difference of 51.05 m and a maximum
of 57.19 m. The preceding 150 ms run yielded 57.60 m and 64.10 m over
28 observations. The first 125 ms attempt did not reach travel drive.

**Unexpected observer disconnect.** EST stopped after sequence 846,
while its X4 process was still in the cockpit. The Linux client reported
`RuntimeError` in `poll_session`. Its sockets closed first and BBS
remained connected through sequence 394 until it returned to the menu.
The server processed 1,213 samples and verified six position writes.
It paused and saved `f5013b7d` with both endpoints within 0.7 mm. Both
clients exited cleanly later. A successful launcher exit does not prove
that a session remained connected until the player chose to leave.

A regression test reproduced the same error classification by splitting
a log line across the post-poll check. The original trace lacked the
exception text and the unfinished line, so the exact cause of the native
disconnect remains unconfirmed. Revision `43c712f2` waits one millisecond
on that incomplete read and repeats the existing ownership and log
checks once. It never repeats the control poll. A persistent fragment or
completed fault still closes the session. Command and motion callbacks
retain their original checks. A Linux result records `poll_log_rechecks`.
A stuck fragment now identifies its operation as `finish_poll_log`.
The targeted regression group passed 77 tests.

### Travel drive after rejoining

With revision `43c712f2`, two Bazzite clients joined the GOG server
over the LAN. EST stayed connected while BBS left, restarted X4 and
rejoined. Each admission went from menu to cockpit in one process.
The installed saves matched checkpoints `a04f207f`, `2870b746` and
`786041be` respectively. Ship selection took 89.23, 94.23 and 95.67 s
from the start of the world wait. All three admissions used the new
timing settings and ended by choice. All three reported zero log
rechecks. The split-line recovery remains covered only by regression tests.

The clients shared a verified monotonic clock. For the two BBS sessions,
EST received 398 and 287 matching snapshots. BBS received 405 and 289
from EST during active observation. Across these four sets the median
time from capture to receipt ranged from 21.9 to 24.0 ms and the 95th
percentile from 54.9 to 63.9 ms. An extra EST frame arrived 15 ms after
the view closed and did not enter playback. Receipt counts alone do not
measure cockpit motion.

BBS flew 81.53 m and then 3.22 km before leaving. The provider accepted
the final position exactly. The rejoining pilot loaded 0.207 m short of
that position. The server allows up to one metre of position error. The
final report retains only the latest native write for each ship, so the
specific write that produced this offset is unknown.

After rejoining, BBS travelled 6,369 m at up to 862 m/s. EST tracked it
out to 10.91 km. The earlier `77fd324a` comparison covered 6,311 m at
up to 857 m/s. Both servers woke on pilot input. We estimated delay by
finding when the pilot passed the position X4 read on the observer,
interpolating along each straight flight and excluding source gaps above
300 ms. The spatial gap compares both ships' records of BBS at the same
instant. The table covers motion above 100 m/s except for the final row.

| Observer measurement | 150 ms | 125 ms with bounded compensation |
| --- | ---: | ---: |
| Paired observations | 31 | 30 |
| Median / maximum delay (ms) | 185.93 / 195.41 | 160.14 / 173.65 |
| Median spatial gap (m) | 64.04 | 56.60 |
| Median above 600 m/s (six samples each, m) | 135.24 | 120.96 |
| Median braking gap (six and five samples, m) | 49.99 | 34.84 |
| First reading after stopping (ms later / residual m) | 184.7 / 0.006 | 196.4 / 0.008 |

Neither run showed overshoot in the sampled positions. One straight
flight per setting with different peaks and sample times cannot establish
visual smoothness, performance in turns, WAN behaviour or hit accuracy.
The default buffer stays at 150 ms.

The provider accepted 3,192 pilot samples, verified 12 position writes
and paused on last departure. Checkpoint `a3b978dd` preserved both
captains, the 137 Cr balance and the cargo. The saved endpoints differed
from the final accepted positions by 0.134 mm for BBS and 0.413 mm for
EST. The server shut down cleanly.

## Offline validation scope

The strict suite started at `2a33fd37` with historical reference images
that matched the existing Linux and Windows pins. It ran 6,664 tests,
with 6,638 passes, zero failures or errors and 26 skips. The command
exited with status 1. Fourteen checks require Windows, eleven require
additional x4-re reference files and one requires the released lane tool.
The installed Linux executable differs from the historical gate fixture.
No pin or skip rule was changed.

Subsequent targeted runs passed 29 checks for the dock row and its
release guard and 79 for motion startup and menu integration. These sets
overlap. The redraw check models the game's row binding in LuaJIT.
Its purpose is to replace an already visible stock callback without
disturbing a scheduled menu refresh. It still needs a native docked
comparison. No Windows gameplay was exercised.
