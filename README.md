# X4 Online — a shared universe for co-op

This independent fan project is developing multiplayer for X4: Foundations. A Linux server runs a licensed copy of X4 and owns the universe and its save. The goal is for up to four pilots to fly separate ships, travel to different sectors and share one Company, fleet and account. The world pauses and saves when the last pilot leaves.

**15 December 2026 · development checkpoint.** Two Linux clients joined a Fedora GOG server in different sectors. A separate run in the same sector confirmed both ship IDs and movement in the game logs. The Windows and Linux playtest exposed disconnects and visibility problems. The follow-up changes still need a cross-platform playtest.

The Windows loading-time change and live Company map sharing still need in-game verification. The last focused test run passed 483 of 484 checks. One Linux launcher test still expects exclusive fullscreen after the multiplayer profile switched to a borderless window. This source snapshot is for development. No new player package is included.

**27 November 2026 · weekend release on hold.** Two people joined the same Fedora-hosted world from Linux and Windows over the internet. They saw each other's ships move at close range. The flight was jerky, the heading was wrong, and the observing pilot lost movement when the other ship entered travel drive. The server recorded damage in both directions, but the pilots could not confirm incoming damage in their cockpits. [Human playtest](reports/AUTHORITY-HUMAN-PLAYTEST-20261126.md)

**3 December · internal Linux tests.** Two automated Bazzite pilots connected to a GPU-free Fedora GOG server over the LAN. One pilot flew 40.2 km in travel drive. The observer's X4 measured the ship at 2,607 m/s during the flight, and the server saved both ships at their final positions. In a separate test, one stock Bolt salvo produced six server-confirmed hits. The receiving cockpit showed the first 26 shield points lost after 2.53 seconds and the full 156-point loss after 3.64 seconds. The Windows internet retest remains open. [Travel and persistence](reports/AUTHORITY-GOG-PROVIDER-20261203.md#two-native-pilots-in-travel-drive-with-twelve-rendering-workers) · [Live salvo](reports/AUTHORITY-GOG-PROVIDER-20261203.md#a-stock-salvo-delivered-over-the-victims-combat-connection)

## What works today

The [gameplay status](docs/AUTHORITATIVE-STATUS.md) covers joining, persistence, flight, combat, trade, fleet orders and boarding. Each entry identifies who or what actually played. Readers looking for a co-op release should start there.

## Reading the code

| Follow one operation | Start here |
| --- | --- |
| Join a world, reserve a ship and recover a save | [Admission](src/authority/trusted_marker_load_session.py) and [checkpoints](src/authority/checkpoints.py) |
| Move a ship and choose which other ships to observe | [Movement service](src/authority/company_motion_service.py) and [client](src/authority/company_motion_client.py) |
| Follow a hit from the gun to the target cockpit | [Pilot sender](src/authority/company_combat_source.py), [server ordering](src/authority/company_combat_service.py), [X4 damage call](tools/dev/authority_company_gun_damage.xml) and [cockpit readback](src/authority/company_cockpit_health.py) |
| Spend shared credits or command another Company ship | [Trade ledger](src/authority/company_purchase_ledger.py) and [fleet dispatch](src/authority/company_fleet_dispatch.py) |
| Start the Linux server or a pilot | [Provider entry point](tools/dev/authority_provider_server.py), [Linux guide](docs/AUTHORITY-SERVER-PACKAGE.md) and [Windows guide](docs/AUTHORITY-WINDOWS-CLIENT-PACKAGE.md) |

Python owns the session and network protocols. Lua reads and updates the game UI. Mission Director XML resolves registered ships and asks X4 to perform actions. Tests under [tests](tests) exercise those boundaries. Dated [reports](reports) contain native-game observations and setup details.

## Developer checks

On Windows, use the [fresh-checkout steps](docs/AUTHORITY-WINDOWS-CLIENT-PACKAGE.md#start-from-a-fresh-clone)
to build the current UDP module and run a local check before arranging a game test.

Install Python 3 with virtual environment support, a C compiler (`cc`) and the standalone `luajit` command. From the repository root on Linux, run

```sh
python3 tools/dev/bootstrap.py
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -p test_authority_company_combat_service.py
.venv/bin/python tools/dev/check.py
```

The middle command exercises hit ordering, deduplication and health reads with a local test adapter. It needs no game installation. The final command runs the repository suite without starting X4. Some checks require locally built native tools, licensed game files or evidence from an earlier native run. The runner reports skipped checks and exits unsuccessfully for unapproved skips. The [CI workflow](.github/workflows/ci.yml) records its build prerequisites.

## Related work and license

Two approaches are in active development. This fork uses a central X4 simulation. Silver's lockstep implementation runs the simulation on each participant and synchronizes their inputs. Both grew out of the earlier multiplayer work. [Silver's project](https://github.com/Unofficially-Online/X4-Online) · [Lockstep architecture](docs/ARCHITECTURE.md) · [Early authority experiments](docs/AUTHORITY-EARLY-EXPERIMENTS.md)

Original project code is available under the [PolyForm Noncommercial License 1.0.0](LICENSE.md). See [licensing](LICENSING.md) and [third-party notices](NOTICE.txt). Players and server operators supply their own X4 installations.
