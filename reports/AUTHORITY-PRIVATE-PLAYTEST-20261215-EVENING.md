# Private two-pilot flight and PvP test, 15 December 2026

The Linux and Windows packages use checkpoint
`cfb5fabf2860330db9c1fdb4571902d708c33687`. The two pilots use the
Multiplayer menu and separate base-game profiles. The host starts the
GOG provider on Fedora manually. The Linux client takes BBS-493 first.
The Windows Steam client takes EST-929 after the first pilot is seated.
Both ships start in the same sector. The launcher checks the installed
Windows executable for Steam build 27093066.

| Private artifact | SHA-256 |
| --- | --- |
| X4-Windows-cfb5fabf.zip | `0ab79b75f91496074a6852fa6ae726fc6b0a867112c29ebd12f01aa616469685` |
| Linux-cfb5fabf.tar.gz | `35e81cb4d2e5a389af1c02d0432b2e63da531b8d81d0a6a87f89f1161eea96b7` |

The package check compared 286 shared source files, verified the
network DLL, tested archive integrity and checked the Windows ZIP
for private connection material. Seven packaging tests passed.
Two Windows-specific launcher tests were skipped on Linux.

Two Python clients imported the extracted packages and contacted an
isolated simulated world through TLS. Five connections traversed the
local forwarding proxy. The service accepted 85 flight samples.
Retrying two scripted hits produced two damage applications in total.
When the second pilot left, the first remained active. Last departure
produced a new paused checkpoint against the fixed donor.

The offline Fedora preflight verified the copied base-game save,
marker, registry, GOG prerequisites, private display and software
Vulkan. The starter checked the router mapping and the invitations.
The provider remained offline for the host to start. An external
Internet connection and actual Windows gameplay remain unverified.

The [shared NPC shield trial](AUTHORITY-NPC-HEALTH-20261215.md)
requires different seats and a separate Linux diagnostic mode.
It is disabled in this flight and PvP preset. Preserve the final
save on shutdown. The operator shortcut is for a single server run.
