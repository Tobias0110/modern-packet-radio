<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
Written for: the project owner, Matthias and the planning chat (task 0080 items 1-3).

# Raspberry Pi 4 profile: TX build model, the ACK chain (CHAIN_S), the pi4_* presets and the new defaults

**Nothing transmitted; no radio, no HAT, no GPIO beyond the loopback jumper already wired. No change of the receiver, the waveform, frame v1 or the native protocol. Redundancy check: a preset name is not sent on air and key 10 is unchanged; no protocol field changed. Batch decode is a test configuration: the goodput numbers below are modelled (clean channel, lossless exchange model of tasks 0076-0079) and not an accepted goodput.**

Reused: `cpp/tools/run_board_tx.sh` + `tx_bench` and the fit of task 0075 (`analysis/tx_build_model_0075.py`), `cpp/tools/run_board_a1.sh` + `a1_bench` (whole receiver, decode worker, task 0077), the 0078 AArch64 NEON binaries (`cpp/build-pi78`, `cpp/src` unchanged since), the Pi decode fit of task 0079 item 4 (`analysis/decode_model_pi_0079.py`), rule A and the exchange model of `analysis/decode_model_0076.py`, the I/O numbers of the task 0079 loopback (`analysis/results/pi_i2s_loopback_0079/`), the D1 table of board-spike addendum 4 S4 (the H3 CHAIN_S). Searches: `tools/find_existing.py` "tx build model", "ack chain", "unknown peer".
New: `analysis/pi_profile_0080.py` (all numbers and tables of this report: `results.json`, `tables.md`), `tests/test_pi_profile_0080.py`, the presets `pi4_batch_neon` / `pi4_batch_scalar` / `pi4_unknown_peer`, `image/raspi/files/etc/default/modem`.

**Placement:** read from the log headers. TX build: `tx_bench` pinned to **core 2, SCHED_FIFO 70**, alone on its core ("product_configuration yes"). A1: `a1_bench` process on **core 3, SCHED_FIFO 70** (RX thread), TX thread core 2 FIFO 70, I/O proxy core 2 FIFO 80, decode worker core 2 SCHED_OTHER nice 0 (variant A), monitor core 1 FIFO 80, 50 % busy loads on cores 0 and 1. Kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1`, isolated 2-3, RT runtime 950 000 / 1 000 000 us, governor performance, `get_throttled` 0x0 at every reading, 38.9 - 44.8 deg C. Raspberry Pi 4 Model B Rev 1.1, 2026-11-27 21:39 - 22:20. The first A1 sweep (started right after the TX run, load average 1.31: "board not idle") was discarded and repeated with an idle wait before each section; only the repeat is used (`board_a1_pi0080.log`).

## Facts

1. **TX build on the Pi (item 1):** 264 rows (11 modes x 7936 / 2048 / 512 / 64 B x 3 symbol rates x 2 passes, median of 21; the passes agree within 0.4 %). Fit with the method of task 0075: **t0 0.334 ms, t1 32.5 ns per information bit, t2 0.387 / 0.736 / 1.439 us per symbol** at 28.3 / 14.15 / 7.08 ksym/s; rms 3.9 %, largest -10.4 % (64 B, where the absolute error is below 0.1 ms; largest absolute error 0.59 ms). H3: t0 1.524 ms, t1 84.6 ns, t2 1.788 / 3.406 / 6.655 us (rms 2.7 %, largest 8.8 %). The Pi builds **4.5 times faster** (7936 B QPSK 1/2: 29.0 ms against 129.9 ms). The build code has no hand-written NEON (scalar float32 as on the H3); GCC may auto-vectorise at `-O3` on AArch64 (NEON is the AArch64 baseline), as it may on armhf with `-mfpu=neon`; no AArch64-specific difference showed (the residual pattern by size and rate is the H3's). `prep_s` stays 0.010 (LBT sensing; nothing on the Pi changes it).
2. **The H3 CHAIN_S, read (item 2):** `CHAIN_S = (6.55 + 0.73 - 2.1 - 1.14) ms = 4.04 ms`. 6.55 ms = the sum of addendum 4 S4 (RX period 0.67, I2S FIFOs + start offset 0.18, tail codeword + ACK build 3.55, TX adapter on the ACK 1.40, adapter group delays 0.08, TX period 0.67); + 0.73 = I/O wake-up lateness at 99.99 % (U5, 8a); - 2.1 = the NEON tail codeword (inside the measured decode); - 1.14 = the ACK build, subtracted because the spike-proxy model of task 0069 contained it. **Finding:** since task 0076 the H3 fit measures `demodulate()` alone, which contains no ACK build, so the H3 c0 lacks about 1.1 - 1.5 ms of ACK build; and the H3 chain has **no hand-over to the decode worker** (the worker came with task 0077). The `h3_*` presets are not changed (frozen reference, task instruction).
3. **The Pi CHAIN_S = 21.11 ms** (sum of the terms; measured on the Pi unless stated):

| term | ms | source |
|---|---:|---|
| I2S RX period (128 frames at 192 kS/s) | 0.667 | arithmetic |
| I/O wake-up lateness, p99.99 | 0.311 | task 0079 loopback, 1 h, product loads, resident decode (0.287 with 32-bit slots, 0.311 with 24-bit) |
| I2S FIFO / DMA round trip | 0.276 | task 0079 loopback: largest round trip of 2000 starts at 192 kS/s (53 frames; H3 34 frames) |
| hand-over to the decode worker | 18.310 | `a1_bench`: mean of (burst end -> decoded) - (worker wall) over the 20 cases found while on air (air > 2 x scan); range 15.5 - 23.0 ms. It is the wait until burst end + RX_PAD (700) + 2048 samples are in the stream (12.1 ms at 226.4 kS/s), the block granularity (4096 device samples = 21.3 ms), the copy (0.0 - 3.4 ms) and the queue (max 0.1 ms; 1.6 ms once) |
| ACK build + TX adapter after the decode | 0.799 | `a1_bench` `ack_after_decode` mean over all cases (max 1.26 ms); the TX adapter is the tool's proxy (226.4 -> 192, scalar): the library's TX adapter is not ported |
| adapter group delays RX + TX | 0.080 | design value of the filters (S4), the same code on both boards |
| I2S TX period | 0.667 | arithmetic |
| **sum** | **21.110** | H3: 4.04 |

   Not in CHAIN_S (as on the H3): the tail codeword (inside `demodulate()`), and the **SX1255 filter / decimator delay**: the simulations add 7 ms (`CHIP`): **H3-era assumption, confirm with the HAT.** The chain is stated at 192 kS/s; the HAT as built clocks 150 kS/s (38.4 MHz TCXO, 32-bit slots): the two periods become 0.853 ms each (+0.37 ms).
4. **Presets (item 3a)**, `tnc/hwprofile.py`, appended to `PRESETS`; the H3 presets unchanged:

| preset | c0 ms (fit + chain) | c1 us/bit | c2 us/symbol (28.3 / 14.15 / 7.08) | k | m ms | build |
|---|---:|---:|---|---:|---:|---|
| `pi4_batch_neon` | 25.718 (4.608 + 21.110) | 0.13950 | 3.190 / 3.692 / 4.732 | 1.0 | 10 | Pi fit (fact 1) |
| `pi4_batch_scalar` | 25.906 (4.796 + 21.110) | 0.77408 | 3.543 / 4.116 / 5.352 | 1.0 | 10 | Pi fit |
| `pi4_unknown_peer` | 25.718 | 0.13950 | 3.190 / 3.692 / 4.732 | **1.5** | 10 | Pi fit |

   Decode fit (task 0079 item 4, unchanged): NEON rms 2.2 %, largest -9.3 %; scalar rms 2.1 %, largest -6.5 %.
5. **Rule A (item 3d), 198 cells x 2 passes, receiver = Pi board time + Pi CHAIN_S: 0 too short for all three presets** (smallest margin: `pi4_batch_neon` 46.2 ms, `pi4_batch_scalar` 49.5 ms, `pi4_unknown_peer` 60.9 ms, all at 10:512:0). The H3 presets on the same Pi times: 0 short (margins 67.9 / 73.1 / 87.9 ms).
6. **Defaults (item 3b):** product image `image/raspi/files/etc/default/modem` = `MODEM_HW_PROFILE=pi4_batch_neon` (new file; `apply.sh` installs it, `verify.sh` checks the content and the preset name; the comment says batch = test configuration, streaming paused, `streaming` an option); `UNKNOWN_PEER_PRESET = "pi4_unknown_peer"`; the Python / PC default stays `protocol`. `image/nanopi/files/etc/default/modem` unchanged (`h3_batch_neon`, frozen). `tests/test_image_modem_default_0072.py` has one test per image tree (the Pi tree: full preset list; the NanoPi tree: the list of its time, a prefix of the append-only `PRESETS`).
7. **Goodput per cell against the H3 default on the same Pi times** (`tables.md`, 99 cells (11 modes x 3 sizes x 3 rates) of the NEON fit, real peer = the Pi NEON model, 4000 exchanges): **identical in every cell (0.00 kbit/s difference, 0 spurious time-outs for both)**. In the exchange model the ACK starts when the real receiver is ready; the sender's preset sets only its time-out, which never fires for a Pi peer with either preset. The default change therefore costs and gains **0 kbit/s** against a Pi peer.
8. **What the measured chain costs** (same Pi decode fit, H3 chain 4.04 ms as in the task 0079 candidate against the Pi chain 21.11 ms, matched, clean): **-0.14 to -4.09 kbit/s per cell** (conservative / protocol): 64-QAM 5/6 7936 B 91.62 -> 89.41 / 96.75 -> 94.29; 2048 B 56.52 -> 53.38 / 64.73 -> 60.64; 512 B 22.17 -> 20.29 / 27.67 -> 24.81; QPSK 1/2 7936 B 22.51 -> 22.37 / 22.80 -> 22.67. This is the receiver as built (batch, the 2048-sample margin, block-wise hand-over), not a decision; streaming removes the hand-over (`threading-model.md` 2c).
9. **Peer mismatch (item 3c), clean, rate 0, kbit/s conservative, spurious time-outs per exchange:**

| sender assumes -> real peer | 64-QAM 5/6 7936 / 2048 / 512 B | 16-QAM 3/4 7936 / 2048 / 512 B | QPSK 1/2 7936 / 2048 / 512 B |
|---|---|---|---|
| matched H3 (h3_batch_neon, H3 build) -> H3 NEON | 66.55 / 44.51 / 19.02 (0) | 43.53 / 32.86 / 16.50 (0) | 15.95 / 14.24 / 9.93 (0) |
| pi4_batch_neon -> H3 NEON | 20.40 (4.0) / 19.32 (1.7) / 19.26 (0) | 13.69 (4.0) / 9.38 (4.0) / 16.74 (0) | 5.18 (4.0) / 4.40 (4.0) / 3.08 (3.3) |
| pi4_batch_neon -> H3 scalar | 20.40 (4.0) / 12.33 (3.8) / 18.90 (0) | 13.69 (4.0) / 9.34 (4.0) / 16.44 (0) | 5.18 (4.0) / 4.40 (4.0) / 2.86 (3.7) |
| pi4_unknown_peer -> H3 NEON | 19.42 (4.0) / 43.19 (0.05) / 19.26 (0) | 13.08 (4.0) / 13.02 (2.0) / 16.74 (0) | 4.97 (4.0) / 4.21 (4.0) / 7.77 (0.3) |
| pi4_unknown_peer -> H3 scalar | 19.42 (4.0) / 22.61 (1.1) / 18.90 (0) | 13.08 (4.0) / 9.26 (3.7) / 16.46 (0) | 4.97 (4.0) / 4.21 (4.0) / 6.28 (0.7) |
| h3_unknown_peer (old default, Pi build) -> Pi NEON | 89.41 / 53.38 / 20.29 (0) | 59.63 / 41.10 / 18.21 (0) | 22.37 / 19.11 / 12.04 (0) |
| pi4_unknown_peer (new default) -> Pi NEON | 89.41 / 53.38 / 20.29 (0) | 59.63 / 41.10 / 18.21 (0) | 22.37 / 19.11 / 12.04 (0) |

   Reading: **a Pi default talking to an H3 peer fails**: the H3 decodes about 5 times slower than the Pi model, k 1.0 or 1.5 does not cover it, the sender times out up to the retry limit (4.0 per exchange) and the goodput falls to 20 - 30 % of the matched H3 link (64-QAM 5/6 7936 B: 66.55 -> 20.40 kbit/s). The old default `h3_unknown_peer` against a Pi peer costs nothing (0 kbit/s, longer time-outs that never fire). One table, no decision (the NanoPi is not used now, owner 2026-11-27). In the "-> Pi" rows the sender's build is the Pi's (the `h3_*` presets carry the H3 build; replaced so that only the decode model differs).
10. **The 100 ms search scan (not in any preset; a receiver property, outside this task):** a burst shorter than about two scans is found only at the next scan. On the Pi bench (`tables.md`, a1 section): burst end -> decoded is 59 - 115 ms beyond the worker time for 64-QAM / 16-QAM 512 B and the 1-byte bursts, and **an ACK is decoded 63 - 114 ms (mean) after its end, up to 169 ms**. With `--scan-ms 20` (section a1_scan20): 512 B 64-QAM 79.2 -> 34.4 ms beyond the decode, ACK 61 - 63 ms mean, 73 - 80 ms max, idle chain core 0.114 -> 0.116 (no visible cost). The presets inherit `rx_latency_s` 0.050 (end of burst to the frame at the TNC, from `protocol`), which the measured ACK latency exceeds with either scan. Rule A in fact 5 uses the stand-alone decode + chain and does **not** contain the scan wait: for short data bursts the real ACK can start up to about 100 ms later than the model. Options for the owner (none done): a shorter scan (20 ms measured above), a burst-end trigger that does not wait for the scan, or the scan wait as a term of the presets (it would cost goodput on the short bursts; not computed).

## H3-era fields still in the pi4_* presets (to confirm with the HAT)
* SX1255 filter / decimator delay: 7 ms in the simulations (`decode_model_0076.CHIP`), not in c0.
* `rx_latency_s` 0.050 and `tx_latency_s` 0.0 (from `protocol`); measured on the Pi bench: ACK decode 63 - 114 ms with the 100 ms scan (fact 10); the TX latency of the I2S path (TX period + FIFO, about 0.9 ms) is inside CHAIN_S.
* The exchange constants of `protocol` (`exchange_overhead_s` 90 ms, `ta_s`, `ack_s`, `min_ack_delay_s` 0 for the SX1255 turn-around: "to be measured on link stage C4").
* The spread 0.10 and the scheduler-event tail of the simulations (`decode_model_0076.SPREAD`, `HEAVY`, from the H3 I/O hour).
* The adapter group delays (design value) and the TX adapter cost (a proxy until the TX adapter is ported).

## Notes
* The worker's wall time on core 2 is 1.1 - 1.2 times its CPU time on the bench (preempted by the bench's own data-burst builds on core 2); the model uses the stand-alone call (as task 0079).
* `docs/cpp-port/performance-budget.md` has no measured memory row for the Pi (no resident-set measurement exists; the arena sizes are design numbers).
* `h3_streaming` is unchanged; there is no `pi4_streaming` (streaming paused).
* Goodput rule: the default change itself costs 0 kbit/s against a Pi peer (fact 7); the measured hand-over costs 0.14 - 4.09 kbit/s per cell against the 0079 candidate model (fact 8); a Pi default against an H3 peer collapses (fact 9).
