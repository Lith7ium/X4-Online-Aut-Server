# Native cockpit reacquisition after a motion-update gap

On 29 November 2026, four independent Bazzite X4 9.00 runs compared continuous cockpit playback with native velocity enabled. Each run loaded the same checkpoint into a disposable profile, verified the placement of HVC-420 inside KHI-630's radar range, and replayed the same translated Cobalt `travel_brake` curve. Within each pair, only the private `trial_cockpit_speed_limit` setting changed. All four runs completed and released their owned X4 process and stock lock.

The candidate was `f250cd472cf923b606a679591a326a1e6f3891b4`. The curve came from `1db50fc3a03f0d91aefdd5add60f51c01ef5226d`. The exported truth curve SHA-256 is `d8702e5ca4591abfd006776c54d5b8ff79501613376c67b908956d65963891ed`. The compressed checkpoint SHA-256 is `5a8f6b2a121236e1b3a800d3078d43dcaaef9d883096a9887a39c6bd1bb8de5b`.

| Gap | Correction | Peak stock speed | Longest moving freeze | Moving p95 position error | Final position error |
| --- | --- | ---: | ---: | ---: | ---: |
| Long | Off | 400 m/s | 3.000 s | 975.5 m | 995.75 m |
| Long | On | 494 m/s | 0.413 s | 986.9 m | 0.0035 m |
| Short | Off | 650 m/s | 0 s | 118.9 m | 0.0035 m |
| Short | On | 650 m/s | 0 s | 119.3 m | 0.0035 m |

The long trial omitted samples strictly between 5.0 and 10.5 s, spanning cruise and early braking. Both runs retired the stale track, received a native zero-speed STOP receipt, and confirmed realignment on sample 1105. With correction off, the next track exceeded the 50 m reacquisition bound by about 0.097 m. Continuous playback never resumed, and the target stood about 996 m short of the endpoint. With correction on, sample 1106 was accepted 5.597 s after the last accepted pre-gap sample and then read back natively. The target moved 2,229 m during the observed post-gap braking window and reached the expected endpoint. The whole-flight moving p95 includes the intentional gap and increased by 11.3 m with correction enabled. Peak speeds in this bracket reflect the missing cruise inputs.

The short trial omitted six samples at the 650 m/s cruise point. The gap between accepted arrivals measured 0.693 s with correction off and 0.707 s with it on. In each run all 17 stock-speed cruise reads were within 65 m/s of 650 m/s, and the target continued moving through the gap. The witness measured no forward braking overshoot in any arm. After the final accepted input, both short runs and the long run with correction on retired the track about five seconds later. All four tails showed stock speed 0 m/s and zero observed drift. The stationary tails supplied no additional native STOP receipt, so they establish standstill and anchoring only. The long run with correction off had already remained stationary after realignment.

A follow-up applied the 2% steady-speed threshold from Silver’s release check (`c39d1369`) to the recorded stock target-speed samples. In the shared interval from 7.5 through 9.3 s on the host monotonic timeline, the truth curve holds 650 m/s. Each arm had 17 native reads with a speed value. The number more than 13 m/s from truth was 2/17 with correction off and 1/17 with it on for the short gap, and 17/17 for both long-gap arms. Both long arms acquired the target and began playback before the gap. All their cruise reads held the 400 m/s of the last supplied sample because the gap removed the rest of the acceleration and all cruise inputs. The short-gap outliers were 634 and 585 m/s with correction off and 634 m/s with it on. This comparison uses native target-speed values. It does not measure the pilot’s own throttle or on-screen HUD rendering.

## Measurement and scope

The fixture sampled the synthetic curve at 10 Hz and kept the admitted TCP connection up during both gaps and for eight seconds after input ended. The independent X4 witness captured target sector position and stock target speed at about 10 Hz. Position error is the 3D distance to synthetic truth evaluated at the midpoint of each read on the same host monotonic clock as the publisher. Moving p95 uses reads with truth speed at least 100 m/s. A freeze is consecutive read intervals of at most 250 ms with movement of at most 2 m and truth speed at least 100 m/s at both ends. Forward overshoot measures positive along-track distance beyond the final truth position during and after braking. Post-input drift measures displacement from the first tail read at least 5.5 s after the last input.

Each arm exercised one native receiving cockpit, a synthetic remote publisher and the ordinary local Company motion transport. The fixture supplied the provider-side radar confirmations in place of a live X4 provider. The deliberate source gaps do not model WAN retransmission. Multiplayer operation with human pilots and cross-platform behavior remain unverified. [Windows native velocity trial](AUTHORITY-WINDOWS-COCKPIT-NATIVE-VELOCITY-20261127.md) · [Cockpit cadence replay](AUTHORITY-COCKPIT-RENDER-CADENCE-REPLAY.md)

The private protocol, seals and traces are under `shuttle-integration/.local/company-cobalt-travel-brake-ab-20261129/`. Each `native-travel-brake-<gap>-<arm>` directory holds `result.json`, the native engine log and `travel-brake-evidence.json`.

| Evidence JSON | SHA-256 |
| --- | --- |
| Long, off | `43ce2a71de6e8b8408e03ef4bb6ba7ec24b90897a9b837b1b56978e4e97c0da5` |
| Long, on | `cb38eabd5caa9ae12e1e638f4c57e4fccbcbadaf8bae6b35bf53e5ca0b2e29f7` |
| Short, off | `8d66a9aa050db3313eae97102e6058a4e0297e9bd1a2a5b17bf517140d00a30f` |
| Short, on | `34d2bb2ee4e96955342f2f272a641617d507f1da7836d81355d44b739320b4a9` |
