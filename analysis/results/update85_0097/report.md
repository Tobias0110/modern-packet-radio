<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0097 (planning update 85): worker mode on the Pi, ALSA, front end, service unit, step 2

## Owner summary
- **Done:** A, B, C, D, E (E.2 SPI timing, E.3 first transmission, E.4 LO correction), F, G.1 - G.3. **Slipped to update 86: G.4** (the 1 h duplex run of the layer with the realistic product load; `cpp-spike/src/i2s_duplex.cpp` therefore stays). Nothing else slipped.
- **First transmission of the layer on the board passed** (your go of 2026-12-19, PA allowed, cabling J2 -> 40 dB -> J1, PA only through the state machine): modes 0, 4, 8 and 10 decoded through the cable with the TX LO correction at the working point (dac 3 / mixer 4, 430 MHz), payload SINR 33.6 / 37.4 / 35.5 / 36.5 dB, 0 xruns, 0 clipped, chip back to MODE 0x03 after each run.
- **SPI timing criterion (stated before the run, `docs/cpp-port/spi-timing-criterion-0097.md`): met**, all four conditions; completion of a mode-register write p50 29.3 us, p99 49.9 us, p99.99 96.6 us, max 124.5 us over 100 000 writes with the RX loaded.
- **Memory:** the whole C++ process on the Pi locks 152.5 MiB (VmLck 156 108 kB; RSS 155 648 kB flat over 600 s). The first run with the old 128 MiB limit failed in `pthread_create` (mlockall also locks the thread stacks). The product process is Python with `modem_native` loaded; x86 proxy measurement (PC, worker object, imports numpy/scipy/modem): VmSize 283 MiB, RSS 205 MiB, and `mlockall` locks every mapping, so **256 MiB is too small: memlock raised to 512 MiB in `image/raspi` (limits file and `LimitMEMLOCK=512M`)**. **You must re-apply `image/raspi` (`apply.sh`) for this**; the 256 MiB applied earlier was provisional.
- **Blocker for G.4: the playback buffer.** With the default 20 ms playback buffer every ACK in worker mode on the Pi is dropped (the TX ring read position is `counter + tx_lead`, an ACK start before that is dropped), so step 2 on the Pi cannot complete an exchange as configured; only a buffer of at most about 2 periods (1.7 ms) fits the 7.1 ms turn-around, and xrun behaviour below 20 ms is unmeasured. G.4 depends on your decision (owner decision 1). Also: E.3 ran with a 10 ms driver lead and a 5 ms PA lead; the accepted L = 3.0 ms has not run on hardware yet.
- **Decisions needed from you** (section "Owner decisions").
- **To apply:** `image/raspi` (memlock 512 MiB, see above). `modem.service` is installed on the image tree, not enabled; enabling needs a binary at `/usr/local/bin/modem-service`, which does not exist yet.

## A. Housekeeping (`a_housekeeping.md`)
Strict loop table published (premise correction: the published table was the 0091 H.4 table; strict against it: paired median +0.95 kbit/s on auto rows, 2 of 30 auto rows lower, -0.13 and -0.24 kbit/s, due to the 12.5 ms ACK margin and 1024 blocks). `tools/remote-sim/` tracked (14 files, no secrets). GNOME memory notices: the only real kernel OOM kill was 2026-12-18 11:30 (before 0096); the others were the planted test, which no longer provokes a kill. A.4: a refused TX job returns its status; result slots (52) derived from a bound.

## B. `y_cap` from the configuration
Derived from the 3 s maximum burst (ADR 0026): 2 418 507 samples (18.45 MiB); one object 109.4 MiB (was 166 MiB).

## C. Worker mode on the PC
Four pthreads (I/O, TX, decode, RX), FILE back end. Step and worker give identical burst results and ACK decisions on one input. TSan (suites run 3 times each, final tree: 141 tests, 49 753 checks, 0 warnings, 0 failures), ASan+UBSan full build 0 failed, `a1_bench` worker mode under ASan+UBSan (3 cases, 0 sanitizer lines). 10 min soak (`c_soak_600s.log`): 370 bursts, 0 overflows, RSS flat 117.9 MB.

## D. Step 2 in C++
`ExchangeSender` (pure; shared vectors against `TxExchange` / `run_exchange`), `ReceivedAckQueue`, `OwnTxMarkQueue`, `EXCHANGE_DONE` event, switching order driver ON -> PA ON -> PA OFF -> driver OFF. **The loop with both sides in C++ is not identical seed by seed** (120 of 480 transfers; the noise realisation depends on the feed segmentation and a repeat after a time-out starts at the frontier). The Python exchange path reproduces the strict table with 0 differing values (full 480 at commit bad674c; re-checked on HEAD after the `tx_lead` and TX LO commits: 72 transfers, ALPINE and STRESS x sizes 1000 / 10000 / 100000 x 3 seeds, all identical in every field). Details: `loop_rows_cpp/cpp/d5_loop.md`.
**Goodput effect (rule of 2026-10-31):** C++ exchange mean 33.322 -> 32.950 kbit/s over 480 transfers (-0.372 kbit/s paired; 0.516 kbit/s is the frontier lag, 52.5 ms on average per time-out repeat); rows: 27 medians down, 6 up (worst -6.27, best +4.63 kbit/s). The Python exchange stays the harness default.

## E. Front end, SPI timing, first transmission
E.2 (Placement: TX thread core 2 FIFO 70, RX core 3 FIFO 70 loading cores 2/3, `isolcpus=2-3 irqaffinity=0-1`, governor performance, 37 degC, no throttling): numbers in the summary; `e2_spi_timing.log`. E.3: run 1 and 2 failed to decode because the TX stream was 3845 samples late (playback prefill 25.6 ms); fixed by making the TX ring read position `counter + tx_lead` (commit 1f5407e); run 3 passed (`e3_run3_pass_*.log`, max front-end lateness 0.28 - 0.69 ms, max SPI block 45 - 49 us). E.4: the TX LO correction as a constant in the I/O thread's conversion copy, scaled to headroom; c = (0.08177, 0.07675) FS from `tools/hat_txcal_lookup.py`; the higher modes need it (your tip confirmed). RX floor with the driver off at RXFE1 0x70: -64.9 dBFS, 0 dB difference before and after the burst.

## F. Service unit and memlock
`image/raspi/files/etc/systemd/system/modem.service` (User=klaus, SupplementaryGroups spi gpio audio video, CPUAffinity 0-3, LimitRTPRIO 80, LimitMEMLOCK 256M, no capabilities, ConditionPathExists on the binary, not enabled), `verify.sh` checks. Memlock from the whole-process measurement: 152.5 MiB for the C++ process on the Pi (`worker_soak`); the Pi has no Python headers, so the Python process was measured on the PC as an x86 proxy (VmSize 283 MiB, RSS 205 MiB; `/home/tobias/.cache/memlock_py.py` kept out of git, the numbers are above); final 512 MiB.

## G. ALSA back end and worker mode on the Pi
`IoBackend::ALSA` over an injectable `AlsaOs` table, `AlsaStream` with fault recovery; capture `hw:sx1255,0`, playback `hw:sx1255,1` (first guess `hw:sx1255,0` for playback was wrong). G.2: 600 s RX on the real I2S in product placement: 90 012 416 samples against 90 012 290 expected, 0 xruns, 0 faults, 0 errors, RX core 3 10.4 %. G.3 = E.2 + E.3. **G.4 slips to update 86.**

## Verification
| check | result |
|---|---|
| ASan+UBSan full C++ build, tests | 0 failed |
| TSan, 18 layer suites x3 (final tree) | 141 passed, 0 failed, 0 warnings each |
| `LayoutSweep` / `HeaderSweep` (slow, release) | 2 passed, 23 701 checks |
| qemu AArch64 (neon) / armhf (neon) | 615 passed, 0 failed, 15 skipped / 2 test programs, 0 failed |
| `a1_bench` worker under ASan+UBSan on the PC | 3 cases PASS, 0 sanitizer lines |
| Pi A1 (`pi_a1_0097.log`, 18 cases, two passes) | highest RT second **0.255** (limit 0.95; 0096 reference 0.2553), data 1098/1098, ACK 988/988, bad 0 |
| full suite via `tools/sync-report.sh` | see sync report |

Placement (A1): core 3 FIFO 70 (RX), core 2 (TX, I/O), cmdline `isolcpus=2-3 irqaffinity=0-1`, governor performance, 1.5 GHz, 36.5 degC start, 40.9 degC after pass 2, no throttling.

## Owner decisions
1. **Playback buffer and ACK policy.** With `tx_lead` = buffer, an ACK start before counter + `tx_lead` is dropped; the 20 ms default buffer would drop every ACK of the 7.1 ms turn-around. Only a buffer of at most about 2 periods (256 frames = 1.7 ms) fits; xruns at 20 ms were 2 per hour (0092 H.2), nothing is known below. Options: smaller buffer with xrun risk (measure in G.4), send an ACK at the read position instead of dropping it, or a longer turn-around. Not decided; default unchanged.
2. C++ exchange cost 0.516 kbit/s (frontier lag): keep the Python exchange as default, accept, or tighten the detection (the counterfactual recovers 0.372 kbit/s).
3. TX burst level: peak normalisation versus scale-down (E.3 used `--tx-peak-limit 0.5`): confirm.
4. Memlock 512 MiB: confirm and apply (`apply.sh`). A limit, not a reservation.
5. The next real `sim-start` still deletes 25 stale files (from 0096); four historical analysis scripts still import the old `modem_server` client.

## Premise corrections (for the documentation audit)
Published table was 0091 H.4, not 0095; a probe and the data burst are separate `run_exchange` calls; a retry starts TA/2 (7.1 ms) after the ACK, not 14 ms; the late-ACK rule is for data bursts only; the design says mode `"threads"` (implemented `"worker"`); no RX-reader skip / discontinuity flag exists; the HAT has no PA lead value of its own; `tools/hat_pa.py` uses libgpiod; mode value 0x07 already sets tx_enable (needs `--allow-tx`); the layer lacked the TX LO correction; `LayerServer` must force `mark_own_tx=False`; the frontier lag measured 52 - 57 ms, not 95 ms; no recorded HAT burst stream is in git; the Pi has no Python headers; "the D.4 sequence existed in 0096" held for the FrontEnd order only. Also: `mlockall(MCL_FUTURE)` locks thread stacks; the Pi's memlock needed raising for a product-placement start.

## Reused and redundancy check
Reused: `tools/hat_txcal_lookup.py` and `docs/hardware/sx1255-tx-calibration.md` (0088 / 0090 tables), the `hat_pa` state machine (ported), `tools/sx1255_ctl.py` (chip state), `cpp/tools/run_board_a1.sh`, `tools/loop_table.py`, `tools/raspi-board/*`, `tools/make_index.py`.
Redundancy check: no protocol change. The `EXCHANGE_DONE` event, `transmission_log`, `submit_exchange` and the new constructor arguments are in-process Python / C++ interfaces, not on-air or native-key messages (`docs/protocol-inventory.json` lists none of them); no frame field, header byte or session item changed, cost on air 0 kbit/s.

## Files
Review package `docs/cpp-port/review-package-0097.md`; logs in this folder; `docs/cpp-port/spi-timing-criterion-0097.md`; `docs/hardware/sx1255-tx-calibration.md` section 9.
