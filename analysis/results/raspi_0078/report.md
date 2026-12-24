Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
Written for: the project owner and the planning chat (task 0078 item 2).

**Batch decode, test configuration: not an accepted goodput; the product needs streaming (owner 2026-11-21).**

# Raspberry Pi 4 against the NanoPi NEO Core (H3): decode time, stage split, whole receiver, idle chain, jitter, goodput, 70 cm arithmetic (task 0078 item 2e)

Reused: `analysis/results/raspi_0078/board_pi0078.log` (the Pi run of 2026-11-26 16:00 - 16:26, binaries `cpp/build.sh cross-a64`, build dir `cpp/build-pi78`, NEON and scalar, `-O3 -mcpu=cortex-a72`, static, `-ffp-contract=fast`), the H3 references `analysis/results/pinned_0076/board_runB0076.log` (sections demod_neon, demod_none, idle, stages_after; build after item 2 of task 0076) and `analysis/results/a1_worker_0077/board_w0077b.log` (section A, worker on core 2, SCHED_OTHER nice 0), `analysis/a1_worker_0077.py` (parsers, load tables, goodput method, `CELL`), `analysis/decode_model_0076.py` (`preset_ready`, `run_exchange` through `W.goodput_job`), `tnc/hwprofile.py` preset `H3_BATCH_NEON` (unchanged), `image/nanopi/jitter-matrix.md` and `cpp-spike/results/jitter-20261110-S3-isolcpus23.txt` for the H3 jitter. New: `analysis/raspi_0078.py` (writes `tables.md`, `results.json`; `python3 -m analysis.raspi_0078 --jobs 2`).

**Code state:** the only commit under `cpp/src` since the H3 reference run (2026-11-21 13:04) is 77a2b58 (three new files `rx/burst_queue.*`, the worker queue of task 0077); the demodulator, idle chain and kernels of the Pi binaries are the code of the H3 reference. Factor below always means **H3 time / Pi time (above 1: the Pi is faster)**. No preset refitted, `tnc/hwprofile.py` and the C++ untouched, nothing transmitted, no board access for this report.

## Placement (one line per section; all read from the `#info` header lines of the log)

* Common to every section: Raspberry Pi 4 Model B Rev 1.1 (the log's `#info host` prints `modem`), kernel arguments read from the board **`isolcpus=2-3 irqaffinity=0-1`**, `/sys/devices/system/cpu/isolated` 2-3, RT runtime 950 000 / 1 000 000 us, governor `performance`, **1 500 000 kHz at every sysfs reading** (`vcgencmd measure_clk` does not work on this firmware: "Command not registered"; the sysfs lines are used), `vcgencmd get_throttled` 0x0 at every reading, `product_configuration: yes` in every header, board otherwise idle (1-minute load average at start 0.01 - 0.19).
* **demod_neon** (2026-11-26 16:00:35 - 16:02:05): `demod_bench` NEON build, **core 3, SCHED_FIFO 70**, no neighbours; 43.3 -> 45.3 degC; 100 cells x 2 passes.
* **demod_none** (16:04:05 - 16:06:04): scalar build (`MODULE_SIMD` none), **core 3, SCHED_FIFO 70**, no neighbours; 39.9 -> 44.8 degC.
* **demod_neon_core2** (16:08:05 - 16:08:29): NEON build, **core 2, SCHED_FIFO 70**, no neighbours; 39.4 -> 42.8 degC; 34 cells (rate 0, three sizes, header-only) x 2 passes.
* **stages** (16:10:29 - 16:11:43): `demod_bench --stages` (timer build, NEON), **core 3, SCHED_FIFO 70**, no neighbours; 39.4 -> 43.8 degC; one begin+end timer pair costs 120.7 ns (H3: 282.7 ns), 0.03 % of a call.
* **a1** (16:13:43 - 16:20:49): `a1_bench` whole receiver, worker variant A; process pinned to core 3, SCHED_FIFO 70; RX thread **core 3, FIFO 70 (inherited)**; TX thread **core 2, FIFO 70**; I/O proxy **core 2, FIFO 80**; decode worker **core 2, SCHED_OTHER nice 0** (read from `#info worker_thread`); monitor thread **core 1, FIFO 80**; housekeeping load threads **cores 0 and 1, duty 0.50** (synthetic busy loops, 0.50 core each, not a result of the receiver); device rate 192 000 with the rate adapter 283 / 240, block 4096, scan 100 ms, gate B, real-time pacing, noise file `idle_noise_226k.iq32`; 38.9 -> 45.7 degC.
* **idle** (16:22:49 - 16:25:35): `idle_bench` and `rate_adapter_bench`, adapters none / 192 000 / 150 000, **core 3, SCHED_FIFO 70**, no neighbours; 40.9 -> 44.8 degC.
* **jitter** (about 16:26): `cpp-spike` `jitter`, SCHED_FIFO 80, mlock, 1 ms grid, **60 s (59 999 wake-ups)** per scenario, on core 3 and on core 2 idle, then each with `jitter --memload` on cores 0 and 1. **This section has no `#info` header of its own;** kernel arguments, governor and frequency are those of the neighbouring sections of the same boot (the run is one script, 16:00 - 16:26); the log shows `throttled=0x0` and 46.2 degC at the end, 38.9 and 39.4 degC at the start of the two idle scenarios.

**Product configuration: yes for all seven sections.** Validity table in section 8.

## Result in ten lines

1. **Decode time: the Pi is 4.65 - 6.37 times faster than the H3, median 5.00** (NEON build, 99 burst cells, pass 1; pass 2 4.66 - 6.39, median 5.01); header-only 4.40 times (19.10 -> 4.34 ms). Scalar build: 3.46 - 5.37, median 4.09. The factor is not constant: **QPSK 1/2 long bursts gain most (6.37 at 7936 B), 64-QAM short bursts least (4.65 at 512 B)**. This replaces the arithmetic 1.5 / 2 / 3 times table of task 0077: every measured cell is above 3 times.
2. Pinned on core 2 or on core 3 makes no difference: core 2 / core 3 0.995 - 1.005 (median 0.999) over the 34 cells.
3. **Stage split:** the ramp FFT of the clock grid gains most (9.7 times over the 44 stage cells, 11.6 in the 7936 B QPSK 1/2 cell) and of the tracking (11.0); `refine` (3.2), `other` (3.6), SINR (3.6) and grid tracking (4.4) least; all stages 5.51.
4. **A1, variant A (worker on core 2):** highest core-3 load **0.225** (H3 0.930), highest core-2 load **0.118** (H3 0.680), highest RT second 0.246 on core 3 and 0.061 on core 2 (limit 0.95; H3 1.00 and 0.40), I/O proxy lateness max 0.10 ms (limit 5 ms), ring backlog max 0.030 s (limit 0.5 s; H3 0.521), all verdicts PASS (H3: two FAIL, one tight). **0 dropped** (`burst_dropped_busy` 0 in all 36 results, `burst_too_big` 0); queue wait mean at most 0.1 ms, maximum 1.6 ms (H3 5.8 ms mean, 22.3 ms maximum); `a1_sum_old` at most 0.255 (H3 1.09). The two 1-byte flood cases (the known cases above 0.90 on the H3) are 0.224 and 0.217 on the Pi.
5. Idle line (idle chain in the whole receiver, core 3): **0.070** (H3 0.260; row 1 criterion 0.25 met on the Pi). Idle chain bench: 0.049 - 0.074 core against 0.173 - 0.273 (factor 3.5 - 3.9); the 0.25 criterion is met in all 12 inputs x adapters. Rate adapter 5.84 ms per second (0.0058 core) against 20.98 (3.6 times).
6. Jitter of the I/O proxy tool: idle max 18.9 us (core 3) and 26.9 us (core 2); under memory load on cores 0 and 1 max 83.3 / 86.2 us, 99.99 % 80 / 83 us, no wake-up above 1 ms. H3 with the same tool and the same load placement (step 3a, 10 minutes): 99.99 % 175 us, max 192 us. Details and what differs in section 5.
7. **Goodput (modelled, clean channel, batch decode, not accepted):** at the stand-alone decode time of the Pi the protocol column rises against the H3 stand-alone by +2.9 to +23.3 kbit/s (+14 to +47 %); 64-QAM 5/6 7936 B conservative 67.4 -> 88.6 kbit/s, QPSK 1/2 7936 B 14.7 -> 21.6. The worker's wall-time penalty (task 0077: -6.9 kbit/s on the H3 for 64-QAM 5/6 7936 B) is -1.8 kbit/s on the Pi. No goodput is reduced by anything in this report.
8. **70 cm arithmetic only:** with the measured cost per symbol (3.4 - 3.9 us on the Pi, 18.9 - 23.5 us on the H3) a decode that must finish within the burst's air time (decode / air <= 1.0) allows symbol rates up to about 255 - 296 ksym/s on the Pi (9 - 10.5 times 28.3) against 42 - 52 ksym/s on the H3; for decode / air <= 0.7 about 178 - 207 against 29 - 36 ksym/s. The idle chain, if it scales linearly with the sample rate, takes 0.062 core per 226.4 kS/s on the Pi (0.245 on the H3). Assumptions in section 7. No conclusion about hardware.
9. **No invalid run:** no throttling, no warning, no REFUSED, no cell failed to decode, pass-to-pass differences at most 1.0 % (NEON), 2.2 % (scalar), 0.8 % (core 2); the scalar build is slower than NEON in every cell. Items to read: section 8.
10. Goodput rule: nothing here lowers goodput; every change against the H3 is an increase in the model, and the live product still needs streaming.

## 1. Decode time per cell, Pi 4 against H3 (NEON build; also scalar)

Median of 5 repetitions per cell, pass 1, `demod_bench` 18 key cells of the tables of task 0076 plus header-only (the H3 column is `board_runB0076.log`, after item 2 of task 0076, the numbers of `pinned_0076/report.md`). Pi / air and H3 / air use the `air ms` of the bench.

| size, rate | mode | H3 ms | Pi 4 ms | factor | Pi pass 2 ms | Pi / air | H3 / air | Pi scalar ms | H3 scalar ms | factor scalar |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 7936 B, rate 0 | 0 | 1627.6 | 255.6 | 6.37 | 254.2 | 0.104 | 0.663 | 309.8 | 1664.3 | 5.37 |
| 7936 B, rate 0 | 10 | 282.7 | 56.9 | 4.97 | 56.9 | 0.109 | 0.540 | 99.9 | 345.7 | 3.46 |
| 7936 B, rate 1 | 0 | 1806.3 | 285.2 | 6.33 | 285.8 | 0.059 | 0.371 | 347.7 | 1843.4 | 5.30 |
| 7936 B, rate 1 | 10 | 320.3 | 63.8 | 5.02 | 63.8 | 0.063 | 0.318 | 107.7 | 383.3 | 3.56 |
| 7936 B, rate 2 | 0 | 2157.5 | 354.7 | 6.08 | 354.5 | 0.037 | 0.222 | 430.6 | 2207.1 | 5.13 |
| 7936 B, rate 2 | 10 | 389.7 | 77.9 | 5.00 | 77.6 | 0.039 | 0.197 | 124.6 | 455.4 | 3.65 |
| 2048 B, rate 0 | 0 | 343.9 | 64.5 | 5.33 | 64.2 | 0.097 | 0.518 | 81.0 | 372.5 | 4.60 |
| 2048 B, rate 0 | 10 | 86.6 | 18.0 | 4.80 | 18.0 | 0.110 | 0.526 | 29.3 | 102.1 | 3.49 |
| 2048 B, rate 1 | 0 | 390.3 | 72.8 | 5.36 | 73.0 | 0.056 | 0.302 | 90.5 | 415.7 | 4.60 |
| 2048 B, rate 1 | 10 | 96.2 | 19.8 | 4.87 | 19.8 | 0.068 | 0.330 | 31.3 | 112.2 | 3.58 |
| 2048 B, rate 2 | 0 | 528.2 | 91.8 | 5.75 | 91.1 | 0.036 | 0.208 | 112.9 | 508.0 | 4.50 |
| 2048 B, rate 2 | 10 | 115.4 | 23.7 | 4.86 | 23.5 | 0.044 | 0.212 | 35.8 | 132.6 | 3.70 |
| 512 B, rate 0 | 0 | 95.8 | 19.2 | 4.99 | 19.3 | 0.098 | 0.487 | 23.3 | 100.2 | 4.30 |
| 512 B, rate 0 | 10 | 38.6 | 8.3 | 4.65 | 8.3 | 0.117 | 0.544 | 11.3 | 43.0 | 3.81 |
| 512 B, rate 1 | 0 | 109.0 | 21.6 | 5.05 | 21.6 | 0.061 | 0.307 | 26.0 | 113.6 | 4.37 |
| 512 B, rate 1 | 10 | 41.3 | 8.8 | 4.67 | 8.8 | 0.085 | 0.397 | 11.9 | 45.7 | 3.84 |
| 512 B, rate 2 | 0 | 132.8 | 26.6 | 4.99 | 26.4 | 0.039 | 0.197 | 31.7 | 138.4 | 4.37 |
| 512 B, rate 2 | 10 | 46.2 | 9.8 | 4.73 | 9.7 | 0.057 | 0.271 | 13.3 | 50.6 | 3.79 |
| **header-only** | - | 19.10 | 4.34 | 4.40 | 4.34 | - | - | 4.57 | 19.39 | 4.25 |

Factor statistics over the 99 burst cells (3 sizes x 3 rates x 11 modes), by build and pass:

| build, pass | cells | min factor (cell) | median | max factor (cell) | mean | header-only factor |
|---|---:|---|---:|---|---:|---:|
| NEON, pass 1 | 99 | 4.65 (512 B r0 m10) | 5.00 | 6.37 (7936 B r0 m0) | 5.16 | 4.40 |
| NEON, pass 2 | 99 | 4.66 (512 B r0 m10) | 5.01 | 6.39 (7936 B r0 m0) | 5.17 | 4.40 |
| scalar, pass 1 | 99 | 3.46 (7936 B r0 m10) | 4.09 | 5.37 (7936 B r0 m0) | 4.09 | 4.25 |
| scalar, pass 2 | 99 | 3.47 (7936 B r0 m9) | 4.04 | 5.37 (7936 B r0 m0) | 4.09 | 4.22 |

Median factor by group (NEON, pass 1):

| group | cells | median factor | min | max |
|---|---:|---:|---:|---:|
| size 7936 B | 33 | 5.68 | 4.97 | 6.37 |
| size 2048 B | 33 | 5.02 | 4.80 | 5.75 |
| size 512 B | 33 | 4.77 | 4.65 | 5.05 |
| rate 0 (8 samples/symbol) | 33 | 4.98 | 4.65 | 6.37 |
| rate 1 (16) | 33 | 5.02 | 4.67 | 6.33 |
| rate 2 (32) | 33 | 4.99 | 4.72 | 6.08 |
| mode 0 | 9 | 5.36 | 4.99 | 6.37 |
| mode 1 | 9 | 5.14 | 4.87 | 5.79 |
| mode 2 | 9 | 5.15 | 4.85 | 5.85 |
| mode 3 | 9 | 5.15 | 4.84 | 5.90 |
| mode 4 | 9 | 5.11 | 4.79 | 5.97 |
| mode 5 | 9 | 4.98 | 4.75 | 5.68 |
| mode 6 | 9 | 4.95 | 4.73 | 5.73 |
| mode 7 | 9 | 4.94 | 4.72 | 5.77 |
| mode 8 | 9 | 4.91 | 4.70 | 5.81 |
| mode 9 | 9 | 4.88 | 4.69 | 5.03 |
| mode 10 | 9 | 4.86 | 4.65 | 5.02 |

Reading: the factor grows with the burst length and with the share of the clock grid and ramp FFT (7936 B QPSK 1/2: 6.37), and is smallest for the short 64-QAM cells, where the payload decode (4.4 times) and the small fixed parts (3.2 - 4.0 times) weigh most (section 2). The scalar build gains less (3.5 - 5.4) because the NEON build gains more on the A72 than on the A7: scalar / NEON is 1.05 - 1.75 (median 1.35) on the Pi against 0.96 - 1.32 (median 1.09) on the H3.

**Core 2 against core 3** (NEON, same cells at rate 0, 34 cells, both passes; the H3 has no core-2 pass of this kind):

| cell (rate 0) | core 3 pass 1 ms | core 3 pass 2 ms | core 2 pass 1 ms | core 2 pass 2 ms | core 2 / core 3 (pass 1) | pass 2 |
|---|---:|---:|---:|---:|---:|---:|
| 7936 B m0 | 255.57 | 254.17 | 254.34 | 252.25 | 0.995 | 0.992 |
| 7936 B m10 | 56.93 | 56.93 | 56.97 | 56.93 | 1.001 | 1.000 |
| 2048 B m0 | 64.48 | 64.24 | 64.35 | 64.24 | 0.998 | 1.000 |
| 2048 B m10 | 18.02 | 17.98 | 18.00 | 18.00 | 0.999 | 1.001 |
| 512 B m0 | 19.19 | 19.27 | 19.19 | 19.19 | 1.000 | 0.996 |
| 512 B m10 | 8.30 | 8.30 | 8.26 | 8.28 | 0.995 | 0.998 |
| header-only | 4.34 | 4.34 | 4.32 | 4.33 | 0.996 | 0.999 |
| **all 34 cells: min / median / max** | | | | | 0.995 / 0.999 / 1.005 | 0.992 / 1.000 / 1.003 |

Core 2 and core 3 give the same time to within 0.8 % in every cell (the two isolated cores are equivalent for the decoder; the rule "RX alone on core 3, worker and TX on core 2" does not cost decode speed on either core).

The complete per-cell list (99 cells and header-only, NEON and scalar, both builds, pass 1) is in section 9 (annex).

## 2. Stage split, Pi against H3 (timer builds, core 3, median of 7, pass 1)

Two key cells in full (7936 B, rate 0), mode 0 (QPSK 1/2) and mode 10 (64-QAM 5/6):

| stage | H3 ms | H3 share | Pi ms | Pi share | factor |
|---|---:|---:|---:|---:|---:|
| other | 3.16 | 0.2 % | 0.87 | 0.3 % | 3.65 |
| refine | 8.13 | 0.5 % | 2.58 | 1.0 % | 3.15 |
| header front | 3.28 | 0.2 % | 0.61 | 0.2 % | 5.38 |
| header equaliser | 1.73 | 0.1 % | 0.32 | 0.1 % | 5.36 |
| header tracking | 4.33 | 0.3 % | 0.86 | 0.3 % | 5.02 |
| header decode | 0.16 | 0.0 % | 0.04 | 0.0 % | 4.07 |
| grid regressors | 197.38 | 12.1 % | 28.52 | 11.2 % | 6.92 |
| grid PRESS+training | 74.23 | 4.6 % | 12.67 | 5.0 % | 5.86 |
| grid tracking | 117.13 | 7.2 % | 26.88 | 10.6 % | 4.36 |
| grid ramp FFT | 355.65 | 21.9 % | 30.73 | 12.1 % | 11.58 |
| grid ramp magnitude | 22.62 | 1.4 % | 3.40 | 1.3 % | 6.66 |
| grid rest | 90.54 | 5.6 % | 20.09 | 7.9 % | 4.51 |
| payload matched filter | 125.61 | 7.7 % | 26.23 | 10.3 % | 4.79 |
| payload equaliser rows | 296.42 | 18.2 % | 49.34 | 19.5 % | 6.01 |
| payload training | 58.76 | 3.6 % | 10.48 | 4.1 % | 5.61 |
| payload tracking | 138.26 | 8.5 % | 20.26 | 8.0 % | 6.83 |
| tracking ramp FFT | 54.18 | 3.3 % | 4.66 | 1.8 % | 11.62 |
| tracking ramp magnitude | 3.48 | 0.2 % | 0.53 | 0.2 % | 6.63 |
| payload decode | 49.24 | 3.0 % | 9.90 | 3.9 % | 4.98 |
| SINR | 20.37 | 1.3 % | 4.54 | 1.8 % | 4.48 |
| **call (timers)** | 1624.7 | | 253.5 | | 6.41 |

| stage | H3 ms | H3 share | Pi ms | Pi share | factor |
|---|---:|---:|---:|---:|---:|
| other | 0.68 | 0.2 % | 0.18 | 0.3 % | 3.72 |
| refine | 8.18 | 2.9 % | 2.59 | 4.5 % | 3.16 |
| header front | 3.27 | 1.2 % | 0.62 | 1.1 % | 5.24 |
| header equaliser | 1.69 | 0.6 % | 0.33 | 0.6 % | 5.14 |
| header tracking | 4.36 | 1.6 % | 0.85 | 1.5 % | 5.12 |
| header decode | 0.16 | 0.1 % | 0.05 | 0.1 % | 3.07 |
| grid regressors | 29.18 | 10.4 % | 5.37 | 9.4 % | 5.43 |
| grid PRESS+training | 15.39 | 5.5 % | 2.80 | 4.9 % | 5.50 |
| grid tracking | 21.10 | 7.5 % | 4.67 | 8.2 % | 4.52 |
| grid ramp FFT | 13.51 | 4.8 % | 2.07 | 3.6 % | 6.54 |
| grid ramp magnitude | 2.58 | 0.9 % | 0.42 | 0.7 % | 6.15 |
| grid rest | 17.63 | 6.3 % | 4.02 | 7.1 % | 4.39 |
| payload matched filter | 25.45 | 9.1 % | 5.36 | 9.4 % | 4.75 |
| payload equaliser rows | 59.30 | 21.1 % | 9.86 | 17.3 % | 6.01 |
| payload training | 11.95 | 4.3 % | 2.19 | 3.8 % | 5.45 |
| payload tracking | 17.41 | 6.2 % | 3.98 | 7.0 % | 4.38 |
| tracking ramp FFT | 2.50 | 0.9 % | 0.37 | 0.6 % | 6.83 |
| tracking ramp magnitude | 0.40 | 0.1 % | 0.07 | 0.1 % | 6.03 |
| payload decode | 37.65 | 13.4 % | 8.56 | 15.0 % | 4.40 |
| SINR | 8.25 | 2.9 % | 2.67 | 4.7 % | 3.10 |
| **call (timers)** | 280.6 | | 57.0 | | 4.92 |

Grouped stage times, H3 / Pi in ms with the share of the call (H3 / Pi) and the factor of the group, eight key cells:

| group | 7936 B r0 m0 | 7936 B r0 m10 | 7936 B r2 m0 | 7936 B r2 m10 | 2048 B r0 m0 | 2048 B r0 m10 | 2048 B r2 m0 | 2048 B r2 m10 |
|---|---|---|---|---|---|---|---|---|
| clock grid in all | 857.6 / 122.3 ms (53 / 48 %), x7.0 | 99.4 / 19.3 ms (35 / 34 %), x5.1 | 857.9 / 121.3 ms (40 / 34 %), x7.1 | 103.7 / 19.9 ms (27 / 25 %), x5.2 | 150.1 / 27.5 ms (44 / 43 %), x5.5 | 24.2 / 4.9 ms (29 / 27 %), x4.9 | 149.2 / 28.0 ms (28 / 31 %), x5.3 | 25.7 / 5.0 ms (22 / 21 %), x5.1 |
|   of which ramp FFT | 355.7 / 30.7 ms (22 / 12 %), x11.6 | 13.5 / 2.1 ms (5 / 4 %), x6.5 | 354.5 / 30.4 ms (16 / 8 %), x11.7 | 15.4 / 2.1 ms (4 / 3 %), x7.3 | 34.9 / 4.4 ms (10 / 7 %), x8.0 | 2.1 / 0.4 ms (2 / 2 %), x5.3 | 33.5 / 4.4 ms (6 / 5 %), x7.7 | 2.3 / 0.4 ms (2 / 2 %), x5.5 |
|   of which ramp magnitude loop | 22.6 / 3.4 ms (1 / 1 %), x6.7 | 2.6 / 0.4 ms (1 / 1 %), x6.1 | 22.6 / 3.4 ms (1 / 1 %), x6.6 | 2.6 / 0.4 ms (1 / 1 %), x6.1 | 5.1 / 0.8 ms (1 / 1 %), x6.1 | 0.6 / 0.1 ms (1 / 1 %), x5.8 | 5.2 / 0.8 ms (1 / 1 %), x6.2 | 0.7 / 0.1 ms (1 / 0 %), x5.9 |
| payload equaliser rows | 296.4 / 49.3 ms (18 / 19 %), x6.0 | 59.3 / 9.9 ms (21 / 17 %), x6.0 | 306.1 / 51.7 ms (14 / 14 %), x5.9 | 61.4 / 10.4 ms (16 / 13 %), x5.9 | 76.7 / 12.7 ms (22 / 20 %), x6.0 | 15.2 / 2.5 ms (18 / 14 %), x6.0 | 129.3 / 13.4 ms (24 / 15 %), x9.7 | 15.9 / 2.7 ms (14 / 12 %), x5.9 |
| payload training | 58.8 / 10.5 ms (4 / 4 %), x5.6 | 12.0 / 2.2 ms (4 / 4 %), x5.5 | 60.4 / 10.5 ms (3 / 3 %), x5.7 | 12.0 / 2.2 ms (3 / 3 %), x5.4 | 15.4 / 2.8 ms (5 / 4 %), x5.5 | 3.4 / 0.6 ms (4 / 3 %), x5.5 | 15.5 / 2.9 ms (3 / 3 %), x5.4 | 3.5 / 0.6 ms (3 / 3 %), x5.5 |
| payload tracking (with its ramp FFT) | 195.9 / 25.4 ms (12 / 10 %), x7.7 | 20.3 / 4.4 ms (7 / 8 %), x4.6 | 186.1 / 22.8 ms (9 / 6 %), x8.2 | 17.6 / 3.8 ms (5 / 5 %), x4.6 | 29.1 / 6.1 ms (9 / 9 %), x4.8 | 4.9 / 1.1 ms (6 / 6 %), x4.4 | 25.7 / 5.3 ms (5 / 6 %), x4.8 | 4.2 / 1.0 ms (4 / 4 %), x4.3 |
| payload matched filter | 125.6 / 26.2 ms (8 / 10 %), x4.8 | 25.4 / 5.4 ms (9 / 9 %), x4.7 | 655.3 / 132.9 ms (30 / 37 %), x4.9 | 131.9 / 26.8 ms (34 / 34 %), x4.9 | 33.5 / 6.6 ms (10 / 10 %), x5.1 | 7.1 / 1.4 ms (8 / 8 %), x5.0 | 173.4 / 32.8 ms (33 / 36 %), x5.3 | 35.5 / 6.7 ms (31 / 29 %), x5.3 |
| payload decode + SINR | 69.6 / 14.4 ms (4 / 6 %), x4.8 | 45.9 / 11.2 ms (16 / 20 %), x4.1 | 69.0 / 14.4 ms (3 / 4 %), x4.8 | 45.9 / 11.2 ms (12 / 14 %), x4.1 | 17.3 / 3.8 ms (5 / 6 %), x4.5 | 11.9 / 3.0 ms (14 / 16 %), x4.0 | 17.2 / 3.9 ms (3 / 4 %), x4.5 | 12.0 / 2.9 ms (10 / 13 %), x4.1 |
| header, refine, other | 20.8 / 5.3 ms (1 / 2 %), x3.9 | 18.3 / 4.6 ms (7 / 8 %), x4.0 | 21.0 / 5.4 ms (1 / 1 %), x3.9 | 18.4 / 4.6 ms (5 / 6 %), x3.9 | 18.6 / 4.7 ms (5 / 7 %), x4.0 | 17.9 / 4.5 ms (21 / 25 %), x4.0 | 18.7 / 4.7 ms (4 / 5 %), x4.0 | 17.9 / 4.5 ms (16 / 19 %), x4.0 |
| call | 1624.7 / 253.5 ms, x6.41 | 280.6 / 57.0 ms, x4.92 | 2155.8 / 359.0 ms, x6.00 | 390.9 / 78.9 ms, x4.95 | 340.8 / 64.1 ms, x5.31 | 84.7 / 18.0 ms, x4.70 | 529.0 / 90.9 ms, x5.82 | 114.7 / 23.5 ms, x4.88 |

Aggregated over all 44 timer cells (sum of the stage times of the cells; sorted by the factor, largest gain first):

| stage | sum H3 ms (44 cells) | sum Pi ms | factor | H3 share | Pi share |
|---|---:|---:|---:|---:|---:|
| tracking ramp FFT | 397 | 36 | 10.99 | 1.8 % | 0.9 % |
| grid ramp FFT | 2147 | 221 | 9.70 | 9.6 % | 5.4 % |
| header front | 196 | 28 | 7.09 | 0.9 % | 0.7 % |
| grid ramp magnitude | 226 | 36 | 6.27 | 1.0 % | 0.9 % |
| tracking ramp magnitude | 35 | 6 | 6.23 | 0.2 % | 0.1 % |
| payload equaliser rows | 4054 | 660 | 6.14 | 18.1 % | 16.2 % |
| payload training | 834 | 142 | 5.87 | 3.7 % | 3.5 % |
| grid PRESS+training | 998 | 177 | 5.64 | 4.4 % | 4.3 % |
| grid regressors | 2167 | 394 | 5.50 | 9.7 % | 9.7 % |
| header equaliser | 75 | 14 | 5.23 | 0.3 % | 0.4 % |
| payload matched filter | 5300 | 1036 | 5.12 | 23.6 % | 25.4 % |
| header tracking | 192 | 38 | 5.11 | 0.9 % | 0.9 % |
| payload tracking | 1221 | 243 | 5.02 | 5.4 % | 6.0 % |
| payload decode | 1231 | 249 | 4.94 | 5.5 % | 6.1 % |
| grid rest | 1275 | 263 | 4.84 | 5.7 % | 6.5 % |
| grid tracking | 1350 | 307 | 4.39 | 6.0 % | 7.5 % |
| header decode | 7 | 2 | 4.20 | 0.0 % | 0.0 % |
| SINR | 331 | 92 | 3.59 | 1.5 % | 2.3 % |
| other | 44 | 12 | 3.55 | 0.2 % | 0.3 % |
| refine | 359 | 113 | 3.17 | 1.6 % | 2.8 % |
| **all stages** | 22438 | 4071 | 5.51 | | |

Where the A72 gains most: the **ramp FFTs** (grid 9.7 times, tracking 11.0 times; in the 7936 B QPSK 1/2 cell 355.7 -> 30.7 ms, 11.6 times, which takes the share of the clock grid from 53 % to 48 %), then the magnitude loops (6.2 - 6.3), the payload equaliser rows and training (5.9 - 6.1). Where it gains least: `refine` 3.2, `other` 3.6, SINR 3.6, header decode 4.2, grid tracking 4.4, i.e. the small fixed parts and the grid tracking. The shares stay close (matched filter 23.6 % of all time on the H3, 25.4 % on the Pi; payload equaliser 18.1 / 16.2 %), so no stage changes its role: the split does not need to be redone for the Pi. The large gain of the large FFTs (up to 131 072 points) is a candidate for the larger caches and memory of the BCM2711 against the H3; it was not analysed here (no counters measured).

## 3. A1, variant A on the Pi: the whole receiver with the decode worker

Load definition of task 0077 (CPU time of the test's threads on the core over the wall time of the window, end of lead to end of tail, one clock; cores 0 and 1 carry the synthetic housekeeping load of 0.50 each). RT second = highest 1 s interval of the real-time threads (limit 0.95). Pairs "x / y" are pass 1 / pass 2. Verdict words as before: PASS <= 0.70 (target), tight <= 0.90, FAIL > 0.90.

**Decision 1 (owner, 2026-11-26): dropped bursts and queue wait.** `burst_dropped_busy` = **0 in all 18 cases and both passes ("0 dropped")**, `burst_too_big` 0, `cap_exceeded` 0; `queue_max_waiting` 1 in the 15 cases that decode on the worker (the one waiting slot was used at least once, never overflowed), 0 in the idle and the two 1-byte cases (those stay on the RX thread). Queue wait (mean / max, ms): mean at most 0.1, **maximum 1.6 ms** (10:512:0, pass 2; all other maxima 0.0 - 0.6 ms). H3 (variant A): mean up to 5.8 ms, maximum 22.3 ms, also 0 dropped. `a1_sum_old` is printed in the last column.

| case | burst_dropped_busy pass 1 / 2 | burst_too_big | queue_max_waiting | queue wait ms mean / max (pass 1 ; pass 2) | pushed | a1_sum_old (pass 1 / 2) |
|---|---|---|---|---|---|---|
| idle | 0 / 0 | 0 / 0 | 0 / 0 | 0.0 / 0.0 ; 0.0 / 0.0 | 0 / 0 | 0.070 / 0.070 |
| 10:7936:0 | 0 / 0 | 0 / 0 | 1 / 1 | 0.0 / 0.1 ; 0.0 / 0.1 | 14 / 14 | 0.182 / 0.183 |
| 10:2048:0 | 0 / 0 | 0 / 0 | 1 / 1 | 0.0 / 0.1 ; 0.0 / 0.0 | 37 / 37 | 0.212 / 0.213 |
| 10:512:0 | 0 / 0 | 0 / 0 | 1 / 1 | 0.0 / 0.1 ; 0.1 / 1.6 | 65 / 65 | 0.255 / 0.255 |
| 10:1:0 | 0 / 0 | 0 / 0 | 0 / 0 | 0.0 / 0.0 ; 0.0 / 0.0 | 0 / 0 | 0.233 / 0.235 |
| 6:7936:0 | 0 / 0 | 0 / 0 | 1 / 1 | 0.1 / 0.1 ; 0.1 / 0.1 | 9 / 9 | 0.170 / 0.172 |
| 6:2048:0 | 0 / 0 | 0 / 0 | 1 / 1 | 0.0 / 0.1 ; 0.0 / 0.1 | 27 / 27 | 0.191 / 0.191 |
| 6:512:0 | 0 / 0 | 0 / 0 | 1 / 1 | 0.0 / 0.0 ; 0.0 / 0.1 | 56 / 56 | 0.236 / 0.238 |
| 0:7936:0 | 0 / 0 | 0 / 0 | 1 / 1 | 0.1 / 0.1 ; 0.1 / 0.1 | 4 / 4 | 0.165 / 0.164 |
| 0:2048:0 | 0 / 0 | 0 / 0 | 1 / 1 | 0.1 / 0.1 ; 0.1 / 0.1 | 12 / 12 | 0.168 / 0.170 |
| 0:512:0 | 0 / 0 | 0 / 0 | 1 / 1 | 0.0 / 0.0 ; 0.0 / 0.1 | 32 / 32 | 0.195 / 0.194 |
| 0:1:0 | 0 / 0 | 0 / 0 | 0 / 0 | 0.0 / 0.0 ; 0.0 / 0.0 | 0 / 0 | 0.228 / 0.227 |
| 10:max:1 | 0 / 0 | 0 / 0 | 1 / 1 | 0.1 / 0.1 ; 0.1 / 0.1 | 8 / 8 | 0.129 / 0.129 |
| 10:max:2 | 0 / 0 | 0 / 0 | 1 / 1 | 0.1 / 0.1 ; 0.1 / 0.1 | 4 / 4 | 0.100 / 0.100 |
| 10:7936:0r | 0 / 0 | 0 / 0 | 1 / 1 | 0.0 / 0.1 ; 0.0 / 0.1 | 14 / 14 | 0.175 / 0.176 |
| 10:512:0r | 0 / 0 | 0 / 0 | 1 / 1 | 0.0 / 0.5 ; 0.1 / 0.6 | 64 / 64 | 0.221 / 0.221 |
| 6:2048:0r | 0 / 0 | 0 / 0 | 1 / 1 | 0.0 / 0.1 ; 0.0 / 0.1 | 28 / 28 | 0.178 / 0.178 |
| 0:7936:0r | 0 / 0 | 0 / 0 | 1 / 1 | 0.1 / 0.1 ; 0.1 / 0.1 | 4 / 4 | 0.162 / 0.160 |

Load per core, verdicts, RT second, lateness, backlog, drops, decoded (the two tables of `analysis/a1_worker_0077.py`, same columns as in the report of task 0077):

| case | core 3 (RX) | core 2 | core 1 | core 0 | verdict core 2 / core 3 | idle chain (row 1 <= 0.25) | RT s core 2 / core 3 | I/O late max / p99.99 ms | backlog max s | dropped | data / ACK decoded of sent |
|---|---|---|---|---|---|---|---|---|---|---|---|
| idle | 0.070 | 0.007 | 0.50 | 0.50 | PASS / PASS | 0.070 | 0.01 / 0.09 | 0.02 / 0.10 ; 0.01 / 0.10 | 0.011 | 0 / 0 | 0/0, 0/0 ; 0/0, 0/0 |
| 10:7936:0 | 0.079 | 0.117 / 0.118 | 0.50 | 0.50 | PASS / PASS | 0.064 | 0.04 / 0.09 | 0.06 / 0.10 ; 0.05 / 0.10 | 0.020 | 0 / 0 | 14/14, 14/14 ; 14/14, 14/14 |
| 10:2048:0 | 0.123 / 0.125 | 0.103 | 0.50 | 0.50 | PASS / PASS | 0.086 / 0.087 | 0.03 / 0.14 | 0.02 / 0.10 ; 0.03 / 0.10 | 0.020 | 0 / 0 | 37/37, 37/37 ; 37/37, 37/37 |
| 10:512:0 | 0.178 / 0.179 | 0.088 / 0.089 | 0.50 | 0.50 | PASS / PASS | 0.114 / 0.115 | 0.03 / 0.20 | 0.02 / 0.10 ; 0.03 / 0.10 | 0.020 | 0 / 0 | 65/65, 65/65 ; 65/65, 65/65 |
| 10:1:0 | 0.223 / 0.225 | 0.025 | 0.50 | 0.50 | PASS / PASS | 0.136 / 0.137 | 0.03 / 0.24 / 0.25 | 0.01 / 0.10 ; 0.02 / 0.10 | 0.030 | 0 / 0 | 86/86, 86/86 ; 86/86, 86/86 |
| 6:7936:0 | 0.069 / 0.070 | 0.113 / 0.114 | 0.50 | 0.50 | PASS / PASS | 0.060 | 0.05 / 0.08 / 0.09 | 0.06 / 0.10 ; 0.05 / 0.10 | 0.019 | 0 / 0 | 9/9, 9/9 ; 9/9, 9/9 |
| 6:2048:0 | 0.103 | 0.103 / 0.104 | 0.50 | 0.50 | PASS / PASS | 0.075 / 0.076 | 0.03 / 0.12 | 0.05 / 0.10 | 0.019 | 0 / 0 | 27/27, 27/27 ; 27/27, 27/27 |
| 6:512:0 | 0.158 / 0.160 | 0.090 | 0.50 | 0.50 | PASS / PASS | 0.103 / 0.105 | 0.03 / 0.18 | 0.05 / 0.10 ; 0.03 / 0.10 | 0.020 | 0 / 0 | 56/56, 56/56 ; 56/56, 56/56 |
| 0:7936:0 | 0.058 | 0.111 / 0.110 | 0.50 | 0.50 | PASS / PASS | 0.054 | 0.06 / 0.10 | 0.06 / 0.10 | 0.011 | 0 / 0 | 4/4, 4/4 ; 4/4, 4/4 |
| 0:2048:0 | 0.073 / 0.075 | 0.108 | 0.50 | 0.50 | PASS / PASS | 0.061 / 0.063 | 0.04 / 0.09 | 0.05 / 0.10 ; 0.07 / 0.10 | 0.018 / 0.019 | 0 / 0 | 12/12, 12/12 ; 12/12, 12/12 |
| 0:512:0 | 0.113 | 0.096 | 0.50 | 0.50 | PASS / PASS | 0.080 | 0.03 / 0.12 | 0.03 / 0.10 | 0.019 | 0 / 0 | 32/32, 32/32 ; 32/32, 32/32 |
| 0:1:0 | 0.217 | 0.025 | 0.50 | 0.50 | PASS / PASS | 0.130 | 0.03 / 0.24 | 0.02 / 0.10 ; 0.01 / 0.10 | 0.029 | 0 / 0 | 85/85, 85/85 ; 85/85, 85/85 |
| 10:max:1 | 0.066 / 0.067 | 0.079 | 0.50 | 0.50 | PASS / PASS | 0.058 | 0.03 / 0.09 | 0.06 / 0.10 ; 0.05 / 0.10 | 0.020 | 0 / 0 | 8/8, 8/8 ; 8/8, 8/8 |
| 10:max:2 | 0.060 / 0.059 | 0.059 | 0.50 | 0.50 | PASS / PASS | 0.055 | 0.05 / 0.09 | 0.06 / 0.10 ; 0.10 / 0.10 | 0.020 | 0 / 0 | 4/4, 4/4 ; 4/4, 4/4 |
| 10:7936:0r | 0.072 | 0.107 | 0.50 | 0.50 | PASS / PASS | 0.060 / 0.061 | 0.02 / 0.08 | 0.05 / 0.10 | 0.019 | 0 / 0 | 14/14, 7/7 ; 14/14, 7/7 |
| 10:512:0r | 0.148 | 0.080 | 0.50 | 0.50 | PASS / PASS | 0.099 / 0.098 | 0.02 / 0.17 | 0.02 / 0.10 | 0.022 | 0 / 0 | 64/64, 32/32 ; 64/64, 32/32 |
| 6:2048:0r | 0.092 | 0.094 / 0.093 | 0.50 | 0.50 | PASS / PASS | 0.071 | 0.02 / 0.10 | 0.05 / 0.10 | 0.019 | 0 / 0 | 28/28, 14/14 ; 28/28, 14/14 |
| 0:7936:0r | 0.057 | 0.098 / 0.097 | 0.50 | 0.50 | PASS / PASS | 0.053 | 0.06 / 0.10 | 0.07 / 0.10 | 0.011 | 0 / 0 | 4/4, 2/2 ; 4/4, 2/2 |

| case | decode on the worker CPU ms (data) | worker wall ms (data) | ACK decode ms | queue wait ms mean / max | copy ms | data build ms mean / max | ACK build ms mean / max | ack_after_decode ms mean / max | data latency s (burst end to decoded) |
|---|---|---|---|---|---|---|---|---|---|
| 10:7936:0 | 58.5 / 58.6 | 71.4 / 71.5 | 4.5 | 0.0 / 0.1 | 0.7 | 11.8 / 11.9 ; 11.9 / 11.9 | 0.8 / 0.8 | 0.8 / 0.8 | 0.094 / 0.095 |
| 10:2048:0 | 18.2 | 19.2 | 4.5 | 0.0 / 0.1 ; 0.0 / 0.0 | 0.2 | 3.6 / 3.7 | 0.8 / 0.8 | 0.8 / 0.8 | 0.037 |
| 10:512:0 | 8.6 / 8.5 | 8.8 | 4.4 | 0.0 / 0.1 ; 0.1 / 1.6 | 0.1 | 1.5 / 1.5 ; 1.5 / 1.6 | 0.8 / 0.8 | 0.8 / 0.8 | 0.088 |
| 10:1:0 | 4.7 | - | 4.4 | 0.0 / 0.0 | 0.0 | 0.8 / 0.8 | 0.8 / 0.8 | 0.8 / 1.3 ; 0.8 / 1.2 | 0.114 / 0.115 |
| 6:7936:0 | 89.5 / 90.0 | 109.0 / 109.5 | 4.5 | 0.1 / 0.1 | 1.1 / 1.2 | 17.8 / 17.9 ; 17.9 / 17.9 | 0.8 / 0.8 | 0.8 / 0.8 | 0.125 / 0.126 |
| 6:2048:0 | 25.6 | 28.3 / 28.4 | 4.5 | 0.0 / 0.1 | 0.3 | 5.2 / 5.2 ; 5.2 / 5.3 | 0.8 / 0.8 | 0.8 / 0.8 | 0.044 |
| 6:512:0 | 10.3 | 10.8 / 10.7 | 4.5 | 0.0 / 0.0 ; 0.0 / 0.1 | 0.1 | 1.9 / 1.9 ; 1.9 / 2.0 | 0.8 / 0.8 | 0.8 / 0.8 | 0.070 |
| 0:7936:0 | 266.7 / 264.1 | 320.2 / 317.7 | 4.5 | 0.1 / 0.1 | 3.4 | 47.8 / 48.0 ; 47.9 / 48.1 | 0.8 / 0.8 | 0.8 / 0.8 | 0.341 / 0.338 |
| 0:2048:0 | 66.9 / 67.3 | 81.2 / 81.6 | 4.5 | 0.1 / 0.1 | 0.9 | 13.0 / 13.0 ; 13.0 / 13.1 | 0.8 / 0.8 | 0.8 / 0.8 | 0.097 / 0.098 |
| 0:512:0 | 19.5 / 19.4 | 20.5 / 20.4 | 4.5 | 0.0 / 0.0 ; 0.0 / 0.1 | 0.3 | 3.8 / 3.9 ; 3.9 / 3.9 | 0.8 / 0.8 | 0.8 / 0.8 | 0.037 |
| 0:1:0 | 4.8 | - | 4.4 | 0.0 / 0.0 | 0.0 | 0.8 / 0.8 | 0.8 / 0.8 | 0.8 / 0.8 ; 0.8 / 0.9 | 0.111 |
| 10:max:1 | 65.0 / 65.1 | 86.7 / 86.8 | 4.5 | 0.1 / 0.1 | 1.3 | 20.3 / 20.5 ; 20.4 / 20.4 | 0.8 / 0.8 | 0.8 / 0.8 | 0.105 |
| 10:max:2 | 79.5 / 80.1 | 118.9 / 119.5 | 4.5 | 0.1 / 0.1 | 2.7 | 37.5 / 37.6 ; 37.5 / 37.5 | 0.8 / 0.8 | 0.8 / 0.8 | 0.139 |
| 10:7936:0r | 58.8 / 59.1 | 65.7 / 66.0 | 4.5 | 0.0 / 0.1 | 0.7 | 11.8 / 11.9 | 0.8 / 0.8 | 0.8 / 0.8 | 0.083 |
| 10:512:0r | 8.5 | 8.7 | 4.4 / 4.5 | 0.0 / 0.5 ; 0.1 / 0.6 | 0.1 | 1.5 / 1.6 | 0.8 / 0.8 | 0.8 / 0.8 | 0.083 |
| 6:2048:0r | 25.5 / 25.4 | 27.0 / 26.9 | 4.5 | 0.0 / 0.1 | 0.3 | 5.2 / 5.3 | 0.8 / 0.8 | 0.8 / 0.8 | 0.043 |
| 0:7936:0r | 262.0 / 259.4 | 291.0 / 288.5 | 4.5 | 0.1 / 0.1 | 3.4 / 3.3 | 47.8 / 47.9 ; 47.9 / 48.0 | 0.8 / 0.8 | 0.8 / 0.8 | 0.311 / 0.309 |

**Against the H3 numbers of task 0077 (variant A; both passes averaged, RT second and lateness the larger of the two passes):**

| case | core 3 Pi / H3 | core 2 Pi / H3 | RT s core 3 Pi / H3 | RT s core 2 Pi / H3 | I/O late max ms Pi / H3 | backlog max s Pi / H3 | worker decode CPU ms Pi / H3 | factor | a1_sum_old Pi / H3 | idle chain Pi / H3 |
|---|---|---|---|---|---|---|---|---:|---|---|
| idle | 0.070 / 0.262 | 0.007 / 0.020 | 0.09 / 0.36 | 0.01 / 0.02 | 0.02 / 0.05 | 0.011 / 0.045 | 0.0 / 0.0 | 0.00 | 0.070 / 0.260 | 0.070 / 0.260 |
| 10:7936:0 | 0.079 / 0.302 | 0.117 / 0.613 | 0.09 / 0.34 | 0.04 / 0.20 | 0.06 / 0.10 | 0.020 / 0.088 | 58.5 / 298.0 | 5.09 | 0.183 / 0.828 | 0.064 / 0.238 |
| 10:2048:0 | 0.124 / 0.491 | 0.103 / 0.523 | 0.14 / 0.55 | 0.03 / 0.18 | 0.03 / 0.11 | 0.020 / 0.085 | 18.2 / 90.2 | 4.95 | 0.212 / 0.927 | 0.087 / 0.329 |
| 10:512:0 | 0.179 / 0.728 | 0.089 / 0.432 | 0.20 / 0.81 | 0.03 / 0.16 | 0.03 / 0.14 | 0.020 / 0.090 | 8.5 / 40.4 | 4.73 | 0.255 / 1.089 | 0.114 / 0.447 |
| 10:1:0 | 0.224 / 0.929 | 0.025 / 0.125 | 0.25 / 1.00 | 0.03 / 0.13 | 0.02 / 0.08 | 0.030 / 0.521 | 4.7 / 20.7 | 4.45 | 0.234 / 0.976 | 0.136 / 0.542 |
| 6:7936:0 | 0.070 / 0.262 | 0.113 / 0.608 | 0.09 / 0.33 | 0.05 / 0.24 | 0.06 / 0.09 | 0.019 / 0.082 | 89.8 / 472.7 | 5.27 | 0.171 / 0.795 | 0.060 / 0.221 |
| 6:2048:0 | 0.103 / 0.402 | 0.104 / 0.544 | 0.12 / 0.46 | 0.03 / 0.19 | 0.05 / 0.12 | 0.019 / 0.081 | 25.6 / 131.5 | 5.13 | 0.191 / 0.855 | 0.075 / 0.284 |
| 6:512:0 | 0.159 / 0.643 | 0.090 / 0.448 | 0.18 / 0.70 | 0.03 / 0.16 | 0.05 / 0.10 | 0.020 / 0.085 | 10.3 / 49.7 | 4.82 | 0.237 / 1.016 | 0.104 / 0.402 |
| 0:7936:0 | 0.058 / 0.212 | 0.110 / 0.679 | 0.10 / 0.39 | 0.06 / 0.40 | 0.06 / 0.12 | 0.011 / 0.045 | 265.4 / 1619.0 | 6.10 | 0.164 / 0.860 | 0.054 / 0.195 |
| 0:2048:0 | 0.074 / 0.277 | 0.108 / 0.601 | 0.09 / 0.36 | 0.04 / 0.23 | 0.07 / 0.10 | 0.019 / 0.082 | 67.1 / 362.9 | 5.41 | 0.169 / 0.790 | 0.062 / 0.225 |
| 0:512:0 | 0.113 / 0.445 | 0.096 / 0.509 | 0.12 / 0.47 | 0.03 / 0.17 | 0.03 / 0.09 | 0.019 / 0.081 | 19.5 / 101.3 | 5.20 | 0.194 / 0.868 | 0.080 / 0.303 |
| 0:1:0 | 0.217 / 0.900 | 0.025 / 0.126 | 0.24 / 0.98 | 0.03 / 0.14 | 0.02 / 0.06 | 0.029 / 0.298 | 4.8 / 21.2 | 4.46 | 0.227 / 0.948 | 0.130 / 0.516 |
| 10:max:1 | 0.067 / 0.249 | 0.079 / 0.427 | 0.09 / 0.36 | 0.03 / 0.19 | 0.06 / 0.09 | 0.020 / 0.088 | 65.0 / 337.7 | 5.19 | 0.129 / 0.572 | 0.058 / 0.213 |
| 10:max:2 | 0.060 / 0.219 | 0.059 / 0.324 | 0.09 / 0.36 | 0.05 / 0.31 | 0.10 / 0.11 | 0.020 / 0.087 | 79.8 / 411.6 | 5.16 | 0.100 / 0.426 | 0.055 / 0.200 |
| 10:7936:0r | 0.072 / 0.271 | 0.107 / 0.544 | 0.08 / 0.32 | 0.02 / 0.12 | 0.05 / 0.12 | 0.019 / 0.082 | 58.9 / 298.6 | 5.07 | 0.175 / 0.794 | 0.061 / 0.223 |
| 10:512:0r | 0.148 / 0.597 | 0.080 / 0.383 | 0.17 / 0.70 | 0.02 / 0.11 | 0.02 / 0.11 | 0.022 / 0.101 | 8.5 / 40.4 | 4.74 | 0.221 / 0.942 | 0.098 / 0.382 |
| 6:2048:0r | 0.092 / 0.356 | 0.093 / 0.481 | 0.10 / 0.42 | 0.02 / 0.12 | 0.05 / 0.15 | 0.019 / 0.081 | 25.4 / 130.6 | 5.14 | 0.178 / 0.797 | 0.071 / 0.266 |
| 0:7936:0r | 0.057 / 0.207 | 0.097 / 0.600 | 0.10 / 0.38 | 0.06 / 0.39 | 0.07 / 0.10 | 0.011 / 0.045 | 260.7 / 1623.2 | 6.23 | 0.161 / 0.854 | 0.053 / 0.192 |

Highest values over all cases and passes, Pi / H3: core 3 load 0.225 / 0.930 (10:1:0), core 2 0.118 / 0.680, RT second core 3 0.246 / 1.000, RT second core 2 0.061 / 0.396, I/O proxy lateness max 0.101 / 0.149 ms (99.99 % bin 0.1 / 0.2 ms; wake-ups above 5 ms: 0 / 0), ring backlog 0.030 / 0.521 s, data latency (burst end to decoded) 0.346 / 2.128 s, sum of the four cores 1.27 / 2.15 (including 1.0 of synthetic housekeeping load), idle chain of the whole case 0.136 (10:1:0) at most (H3 0.544); every data frame and ACK decoded (0 bad, 0 unfinished) in both. **The verdict is PASS on cores 2 and 3 in every case on the Pi**, where the H3 has FAIL on core 3 in the two 1-byte flood cases (0.929 / 0.900) and "tight" in 10:512:0.

Pi load of the 1-byte flood cases (the known case of decision 2, no work on a cheaper burst search was done): **10:1:0 core 3 0.224, 0:1:0 0.217** (H3 0.929 / 0.900); 4.1 times lower, the same factor as the idle chain.

Decode time on the worker against the stand-alone call (worker CPU time stays within 1 - 4 % of the stand-alone call on the Pi, as on the H3 (0 - 6 %); the wall time is 6 - 53 % longer because the worker is SCHED_OTHER on core 2 and the TX build and the I/O proxy (FIFO) preempt it, H3 11 - 80 %):

| case | Pi stand-alone ms (core 3) | Pi worker CPU ms | CPU / stand-alone | Pi worker wall ms | wall / stand-alone | H3 stand-alone ms | H3 worker CPU / stand-alone | H3 wall / stand-alone |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 10:7936:0 | 56.9 | 58.5 | 1.028 | 71.5 | 1.255 | 282.7 | 1.054 | 1.378 |
| 10:2048:0 | 18.0 | 18.2 | 1.010 | 19.2 | 1.065 | 86.6 | 1.042 | 1.223 |
| 10:512:0 | 8.3 | 8.6 | 1.030 | 8.8 | 1.061 | 38.6 | 1.047 | 1.237 |
| 6:7936:0 | 86.8 | 89.8 | 1.034 | 109.2 | 1.259 | 448.3 | 1.055 | 1.382 |
| 6:2048:0 | 25.1 | 25.6 | 1.019 | 28.4 | 1.128 | 124.5 | 1.057 | 1.384 |
| 6:512:0 | 10.0 | 10.3 | 1.028 | 10.8 | 1.072 | 47.5 | 1.045 | 1.107 |
| 0:7936:0 | 255.6 | 265.4 | 1.038 | 318.9 | 1.248 | 1627.6 | 0.995 | 1.276 |
| 0:2048:0 | 64.5 | 67.1 | 1.041 | 81.4 | 1.262 | 343.9 | 1.055 | 1.381 |
| 0:512:0 | 19.2 | 19.4 | 1.014 | 20.4 | 1.066 | 95.8 | 1.057 | 1.381 |
| 10:max:1 | 63.8 | 65.0 | 1.020 | 86.8 | 1.360 | 320.3 | 1.054 | 1.547 |
| 10:max:2 | 77.9 | 79.8 | 1.024 | 119.2 | 1.530 | 389.7 | 1.056 | 1.798 |

Headroom (mean of both passes; "left" = 1 - load per core; cores 0 and 1 carry the synthetic 0.5 load each):

| case | core 0 | core 1 | core 2 | core 3 (RX) | sum | left of 4 | left core 0 / 1 / 2 / 3 | highest RT second core 2 | highest RT second core 3 | highest 1 s of all threads core 2 |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| idle | 0.499 | 0.499 | 0.007 | 0.070 | 1.076 | 2.924 | 0.50 / 0.50 / 0.99 / 0.93 | 0.007 | 0.093 | 0.007 |
| 10:7936:0 | 0.500 | 0.499 | 0.117 | 0.079 | 1.195 | 2.805 | 0.50 / 0.50 / 0.88 / 0.92 | 0.036 | 0.089 | 0.153 |
| 10:2048:0 | 0.499 | 0.499 | 0.103 | 0.124 | 1.225 | 2.775 | 0.50 / 0.50 / 0.90 / 0.88 | 0.032 | 0.137 | 0.123 |
| 10:512:0 | 0.498 | 0.500 | 0.089 | 0.179 | 1.266 | 2.734 | 0.50 / 0.50 / 0.91 / 0.82 | 0.029 | 0.197 | 0.098 |
| 10:1:0 | 0.499 | 0.499 | 0.025 | 0.224 | 1.247 | 2.753 | 0.50 / 0.50 / 0.98 / 0.78 | 0.026 | 0.246 | 0.026 |
| 6:7936:0 | 0.499 | 0.500 | 0.113 | 0.070 | 1.182 | 2.818 | 0.50 / 0.50 / 0.89 / 0.93 | 0.046 | 0.085 | 0.137 |
| 6:2048:0 | 0.499 | 0.499 | 0.104 | 0.103 | 1.205 | 2.795 | 0.50 / 0.50 / 0.90 / 0.90 | 0.034 | 0.116 | 0.136 |
| 6:512:0 | 0.498 | 0.498 | 0.090 | 0.159 | 1.246 | 2.754 | 0.50 / 0.50 / 0.91 / 0.84 | 0.029 | 0.180 | 0.102 |
| 0:7936:0 | 0.499 | 0.500 | 0.110 | 0.058 | 1.167 | 2.833 | 0.50 / 0.50 / 0.89 / 0.94 | 0.061 | 0.097 | 0.328 |
| 0:2048:0 | 0.498 | 0.500 | 0.108 | 0.074 | 1.181 | 2.819 | 0.50 / 0.50 / 0.89 / 0.93 | 0.038 | 0.095 | 0.173 |
| 0:512:0 | 0.499 | 0.500 | 0.096 | 0.113 | 1.207 | 2.793 | 0.50 / 0.50 / 0.90 / 0.89 | 0.028 | 0.118 | 0.107 |
| 0:1:0 | 0.498 | 0.500 | 0.025 | 0.217 | 1.240 | 2.760 | 0.50 / 0.50 / 0.98 / 0.78 | 0.027 | 0.242 | 0.027 |
| 10:max:1 | 0.499 | 0.500 | 0.079 | 0.067 | 1.145 | 2.855 | 0.50 / 0.50 / 0.92 / 0.93 | 0.031 | 0.092 | 0.097 |
| 10:max:2 | 0.498 | 0.500 | 0.059 | 0.060 | 1.117 | 2.883 | 0.50 / 0.50 / 0.94 / 0.94 | 0.049 | 0.093 | 0.129 |
| 10:7936:0r | 0.498 | 0.500 | 0.107 | 0.072 | 1.178 | 2.822 | 0.50 / 0.50 / 0.89 / 0.93 | 0.023 | 0.083 | 0.141 |
| 10:512:0r | 0.499 | 0.500 | 0.080 | 0.148 | 1.227 | 2.773 | 0.50 / 0.50 / 0.92 / 0.85 | 0.021 | 0.171 | 0.090 |
| 6:2048:0r | 0.499 | 0.500 | 0.093 | 0.092 | 1.184 | 2.816 | 0.50 / 0.50 / 0.91 / 0.91 | 0.023 | 0.103 | 0.125 |
| 0:7936:0r | 0.500 | 0.499 | 0.097 | 0.057 | 1.152 | 2.848 | 0.50 / 0.50 / 0.90 / 0.94 | 0.060 | 0.096 | 0.324 |

The idle line of the table above (`idle`): core 3 **0.070 / 0.070** (rx), core 2 0.007 (I/O proxy only), backlog 0.011 s; the H3 idle line is 0.262 / 0.261.

## 4. Idle chain and rate adapters, per component (core fraction)

`idle_bench` (core 3, SCHED_FIFO 70, median of 15 passes, gate B = the product setting), mean of both passes, core fraction of one core at 226.4 kS/s input. H3: `board_runB0076.log` section idle (run B). The Pi **meets the 0.25 criterion everywhere**; the H3 misses it at 27 and 31 edges/s with an adapter (0.251 - 0.273) and with the recorded noise (0.265).

| input | adapter | Pi core fraction (gate B) | H3 | factor | Pi gate D | H3 gate D | Pi gate off | H3 gate off |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 12 edges/s | none | 0.0486 | 0.1730 | 3.56 | 0.0512 | 0.1841 | 0.0805 | 0.3070 |
| 12 edges/s | 192000 | 0.0545 | 0.1938 | 3.56 | 0.0571 | 0.2050 | 0.0864 | 0.3285 |
| 12 edges/s | 150000 | 0.0551 | 0.1947 | 3.53 | 0.0578 | 0.2059 | 0.0868 | 0.3320 |
| 27 edges/s | none | 0.0626 | 0.2321 | 3.71 | 0.0782 | 0.2993 | 0.1302 | 0.5766 |
| 27 edges/s | 192000 | 0.0684 | 0.2527 | 3.69 | 0.0841 | 0.3203 | 0.1367 | 0.6001 |
| 27 edges/s | 150000 | 0.0698 | 0.2531 | 3.63 | 0.0856 | 0.3190 | 0.1381 | 0.5904 |
| 31 edges/s | none | 0.0669 | 0.2514 | 3.76 | 0.0799 | 0.3052 | 0.1465 | 0.6309 |
| 31 edges/s | 192000 | 0.0729 | 0.2718 | 3.73 | 0.0857 | 0.3255 | 0.1519 | 0.6484 |
| 31 edges/s | 150000 | 0.0738 | 0.2729 | 3.70 | 0.0865 | 0.3273 | 0.1513 | 0.6539 |
| recorded_rtlsdr_noise | none | 0.0624 | 0.2448 | 3.92 | 0.0658 | 0.2589 | 0.1172 | 0.4896 |
| recorded_rtlsdr_noise | 192000 | 0.0680 | 0.2647 | 3.90 | 0.0713 | 0.2789 | 0.1223 | 0.5089 |
| recorded_rtlsdr_noise | 150000 | 0.0689 | 0.2653 | 3.85 | 0.0723 | 0.2796 | 0.1232 | 0.5125 |

Per component (ms of CPU per second of input = core fraction x 1000; gate B), the recorded noise and one synthetic input, without and with the 192 kS/s adapter:

| input, adapter | module | Pi ms per s of input (core x 1000) | H3 | factor | Pi share of total | H3 share |
|---|---|---:|---:|---:|---:|---:|
| recorded_rtlsdr_noise, none | blanker | 28.30 | 83.88 | 2.96 | 45.3 % | 34.3 % |
| recorded_rtlsdr_noise, none | fused_filter | 6.35 | 32.36 | 5.09 | 10.2 % | 13.2 % |
| recorded_rtlsdr_noise, none | power_edges | 2.32 | 7.88 | 3.39 | 3.7 % | 3.2 % |
| recorded_rtlsdr_noise, none | ranking | 3.84 | 18.13 | 4.72 | 6.2 % | 7.4 % |
| recorded_rtlsdr_noise, none | gate | 17.86 | 72.87 | 4.08 | 28.6 % | 29.8 % |
| recorded_rtlsdr_noise, none | search_on_passing_edges | 3.74 | 15.52 | 4.15 | 6.0 % | 6.3 % |
| recorded_rtlsdr_noise, none | merge | 0.00 | 0.00 | nan | 0.0 % | 0.0 % |
| recorded_rtlsdr_noise, 192000 | blanker | 28.29 | 83.46 | 2.95 | 41.6 % | 31.5 % |
| recorded_rtlsdr_noise, 192000 | fused_filter | 6.37 | 31.54 | 4.95 | 9.4 % | 11.9 % |
| recorded_rtlsdr_noise, 192000 | power_edges | 2.32 | 7.84 | 3.39 | 3.4 % | 3.0 % |
| recorded_rtlsdr_noise, 192000 | ranking | 3.82 | 18.11 | 4.74 | 5.6 % | 6.8 % |
| recorded_rtlsdr_noise, 192000 | gate | 17.50 | 72.88 | 4.16 | 25.7 % | 27.5 % |
| recorded_rtlsdr_noise, 192000 | search_on_passing_edges | 3.70 | 15.49 | 4.19 | 5.4 % | 5.9 % |
| recorded_rtlsdr_noise, 192000 | merge | 0.00 | 0.00 | nan | 0.0 % | 0.0 % |
| recorded_rtlsdr_noise, 192000 | rate_adapter | 5.96 | 21.01 | 3.52 | 8.8 % | 7.9 % |
| 27 edges/s, 192000 | blanker | 28.44 | 83.80 | 2.95 | 41.5 % | 33.2 % |
| 27 edges/s, 192000 | fused_filter | 6.35 | 31.73 | 5.00 | 9.3 % | 12.6 % |
| 27 edges/s, 192000 | power_edges | 2.07 | 6.96 | 3.37 | 3.0 % | 2.8 % |
| 27 edges/s, 192000 | ranking | 4.48 | 21.53 | 4.81 | 6.5 % | 8.5 % |
| 27 edges/s, 192000 | gate | 21.06 | 87.48 | 4.15 | 30.8 % | 34.6 % |
| 27 edges/s, 192000 | rate_adapter | 6.04 | 20.97 | 3.47 | 8.8 % | 8.3 % |

The **blanker gains least (2.95 times) and is the largest block on the Pi (41 - 45 % of the chain, H3 31 - 34 %)**; the filter gains 5.0, ranking 4.7 - 4.8, the gate 4.1 - 4.2, the rate adapter 3.5 - 3.6. Rate adapter bench (`rate_adapter_bench`, 4096-sample blocks, median of 21):

| device rate Hz | L / M | Pi advance() ms per s (core fraction x 1000) | H3 | factor | Pi neon kernel ms/s | H3 neon kernel | Pi scalar kernel | H3 scalar kernel |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 192000 | 283 / 240 | 5.840 | 20.978 | 3.59 | 5.478 | 22.092 | 5.606 | 31.641 |
| 150000 | 566 / 375 | 6.984 | 21.215 | 3.04 | 7.291 | 22.240 | 7.417 | 32.067 |
| 200000 | 283 / 250 | 5.869 | 21.101 | 3.60 | 5.507 | 22.256 | 5.634 | 31.872 |

## 5. Jitter

The tool is the `cpp-spike` `jitter` bench (SCHED_FIFO 80, mlock, 1 ms absolute grid) as in `image/nanopi/jitter-matrix.md`; it works unchanged on the Pi with `isolcpus=2-3` (no change of the tool). The Pi runs were **60 s** per scenario (one pass, as ordered), the H3 runs 10 minutes.

| Pi 4 scenario (60 s, 59 999 wake-ups, SCHED_FIFO 80, 1 ms grid) | core | median us | p99.9 us | p99.99 us | max us | >= 1 ms | memload copies of 16 MB (cores 0, 1) |
|---|---:|---:|---:|---:|---:|---:|---|
| idle core 3 | 3 | 4 | 9 | 14 | 18.9 | 0 | - |
| idle core 2 | 2 | 4 | 10 | 16 | 26.9 | 0 | - |
| memload cores 0-1, core 3 | 3 | 50 | 77 | 80 | 83.3 | 0 | 6501 / 3428 |
| memload cores 0-1, core 2 | 2 | 50 | 77 | 83 | 86.2 | 0 | 6448 / 3499 |

| H3 (NanoPi NEO Core, same `jitter` tool, 600 000 wake-ups; `image/nanopi/jitter-matrix.md`) | median us | p99.9 us | p99.99 us | max us |
|---|---:|---:|---:|---:|
| step 2, core 3, isolcpus=3, cores 0-2 busy + memcpy, 10 min | 114 | 224 | 237 | 263 |
| step 3a, core 3 alone, isolcpus=2-3, cores 0-1 memcpy, 10 min | 87 | 157 | 175 | 192 |
| step 3b, RX proxy core 3 with TX proxy on core 2 | 54 | 145 | 196 | 339 |
| step 3b, TX proxy core 2 (restarted bench_tx loop on the core) | 133 | 234 | 783 | 1600 |

Like with like: the nearest H3 line is **step 3a (same tool, same `isolcpus=2-3 irqaffinity=0-1`, RT thread alone on core 3, memory load on cores 0 and 1)**: median 87, 99.99 % 175, max 192 us against the Pi 50 / 80 / 83.3 us under memory load: the Pi's tail is 2.2 - 2.3 times shorter. What differs, to be read before using the comparison:

* **The H3 "max 263 us" of the task text is step 2 (isolcpus=3, three cores busy plus memcpy, 10 minutes), not an idle run;** there is no H3 idle run of this tool (all H3 matrix steps had load). The Pi idle numbers (max 18.9 / 26.9 us) have no H3 counterpart.
* **Run length:** 59 999 wake-ups against 599 999 (H3): the maximum of a 60 s run is a smaller sample of the tail; the Pi's max and 99.99 % would be expected to grow somewhat in a 10 minute run. Nothing here proves the Pi's tail to stay below 100 us over an hour.
* **Memory load is not the same:** `memload` copies of 16 MB in the run: Pi 6501 + 3428 in 60 s (two threads on cores 0 and 1, uneven: 165 copies per second together), H3 5348 in 600 s (9 per second). The Pi's load moved about 18 times more data per second than the H3's, so the Pi was tested under a heavier memory load (and the uneven count of the two Pi threads is not explained).
* **The H3 "5.27 ms lateness under load" (threading model, step 8a) is not this tool.** It is the I/O thread of a one-hour run on the real I2S (ALSA duplex handle, DMA interrupts on cores 0-1, TX thread on the same core 2, RX proxy on core 3 with 0.43 / 0.55 load, housekeeping load and memcpy). There is no I2S on the Pi board (nothing wired), so **no Pi number exists for that figure.** The nearest Pi quantity is the I/O proxy lateness inside `a1_bench` (FIFO 80 on core 2 with the TX thread, a timer-driven proxy, no ALSA): max 0.101 ms, 99.99 % bin 0.1 ms over 36 results of 10 - 14 s (H3 with the same proxy: max 0.149 ms; the 5.27 ms of the real I2S run is 35 times that proxy figure on the H3, too).
* The rows with the larger "tail" on the H3 came with a process start and exit of the proxy load (step 3b note); the Pi runs have no such events.

## 6. Goodput, modelled (kbit/s; conservative and protocol columns)

Method of `analysis/a1_worker_0077.py` (not changed): the exchange model of `analysis/decode_model_0076.py` (`run_exchange`, clean channel, 4000 exchanges per cell, preset `h3_batch_neon` of `tnc/hwprofile.py` as sender and receiver, **not refitted**) is run with the decode model scaled by **one factor per cell** (c0 - 4.04 ms chain, c1, c2) so that the cell's decode-ready time equals the target = measured decode time + the 4.04 ms chain. Targets: the H3 stand-alone call (`pinned_0076` run B, pass 1: reproduces the 0077 table, e.g. 0:7936:0 14.71 / 14.84 and 10:7936:0 67.40 / 70.13), the Pi stand-alone call (pass 1 of `demod_neon`, core 3), the Pi worker CPU time and the Pi worker wall time per decode (variant A, both passes averaged); the H3 worker wall time of task 0077 is the last column for comparison. Conservative = with the extra overhead per burst (`OVH_EXTRA`), protocol = without. **The decode of the ACK scales with the same factor as the data decode** (one factor per cell, as in task 0077), the 4.04 ms chain and the radio turn-around are unchanged. This is an exchange model on a clean channel with a batch decoder: a **test configuration, not an accepted goodput**, and no field number; the product needs streaming.

Conservative column (decode-ready ms and kbit/s, change against the H3 stand-alone in brackets):

| cell | decode-ready ms: H3 stand-alone / Pi stand-alone / Pi worker A (CPU) / Pi worker A (wall) | conservative kbit/s: H3 stand-alone | Pi stand-alone | Pi worker A CPU | Pi worker A wall | H3 worker A wall (0077) |
|---|---|---:|---:|---:|---:|---:|
| 10:7936:0 | 286.7 / 61.0 / 62.6 / 75.5 | 67.40 | 88.63 (+21.23) | 88.43 (+21.03) | 86.87 (+19.47) | 60.53 |
| 10:2048:0 | 90.6 / 22.1 / 22.2 / 23.2 | 44.87 | 55.23 (+10.36) | 55.20 (+10.33) | 55.01 (+10.15) | 42.61 |
| 10:512:0 | 42.6 / 12.3 / 12.6 / 12.8 | 18.80 | 21.83 (+3.03) | 21.80 (+3.00) | 21.77 (+2.97) | 18.04 |
| 6:7936:0 | 452.3 / 90.8 / 93.8 / 113.3 | 43.91 | 58.54 (+14.63) | 58.38 (+14.47) | 57.35 (+13.44) | 39.27 |
| 6:2048:0 | 128.5 / 29.2 / 29.6 / 32.4 | 33.40 | 41.88 (+8.48) | 41.83 (+8.43) | 41.53 (+8.13) | 30.44 |
| 6:512:0 | 51.5 / 14.1 / 14.3 / 14.8 | 16.46 | 19.38 (+2.92) | 19.35 (+2.89) | 19.31 (+2.85) | 16.13 |
| 0:7936:0 | 1631.7 / 259.6 / 269.4 / 323.0 | 14.71 | 21.56 (+6.85) | 21.49 (+6.78) | 21.10 (+6.40) | 13.32 |
| 0:2048:0 | 347.9 / 68.5 / 71.1 / 85.4 | 14.28 | 18.87 (+4.59) | 18.82 (+4.54) | 18.51 (+4.23) | 12.82 |
| 0:512:0 | 99.8 / 23.2 / 23.5 / 24.5 | 10.06 | 12.39 (+2.33) | 12.38 (+2.32) | 12.34 (+2.28) | 9.23 |
| 10:max:1 | 324.3 / 67.8 / 69.1 / 90.8 | 42.70 | 51.60 (+8.90) | 51.55 (+8.84) | 50.65 (+7.95) | 38.20 |
| 10:max:2 | 393.8 / 81.9 / 83.8 / 123.2 | 24.70 | 28.10 (+3.41) | 28.08 (+3.38) | 27.60 (+2.90) | 22.03 |

Protocol column:

| cell | protocol kbit/s: H3 stand-alone | Pi stand-alone | Pi worker A CPU | Pi worker A wall | H3 worker A wall (0077) | Pi stand-alone minus H3 stand-alone | relative |
|---|---:|---:|---:|---:|---:|---:|---:|
| 10:7936:0 | 70.13 | 93.42 | 93.20 | 91.47 | 62.73 | +23.29 | +33.2 % |
| 10:2048:0 | 49.89 | 63.04 | 63.00 | 62.76 | 47.12 | +13.15 | +26.4 % |
| 10:512:0 | 22.61 | 27.14 | 27.10 | 27.05 | 21.52 | +4.54 | +20.1 % |
| 6:7936:0 | 45.06 | 60.59 | 60.42 | 59.32 | 40.18 | +15.54 | +34.5 % |
| 6:2048:0 | 36.11 | 46.22 | 46.16 | 45.80 | 32.67 | +10.11 | +28.0 % |
| 6:512:0 | 19.31 | 23.45 | 23.42 | 23.36 | 18.86 | +4.14 | +21.4 % |
| 0:7936:0 | 14.84 | 21.83 | 21.76 | 21.37 | 13.43 | +7.00 | +47.2 % |
| 0:2048:0 | 14.75 | 19.71 | 19.65 | 19.32 | 13.20 | +4.96 | +33.6 % |
| 0:512:0 | 11.06 | 13.94 | 13.92 | 13.88 | 10.07 | +2.88 | +26.1 % |
| 10:max:1 | 43.78 | 53.19 | 53.13 | 52.19 | 39.06 | +9.40 | +21.5 % |
| 10:max:2 | 25.05 | 28.57 | 28.54 | 28.05 | 22.32 | +3.51 | +14.0 % |

**Goodput statement (owner rule 2026-10-31):** the faster decode **raises** the modelled goodput against the H3 stand-alone by, conservative / protocol: **64-QAM 5/6 7936 B +21.2 / +23.3 kbit/s** (67.4 -> 88.6, 70.1 -> 93.4), 64-QAM 5/6 2048 B +10.4 / +13.2, 512 B +3.0 / +4.5; 16-QAM 3/4 7936 B +14.6 / +15.5; **QPSK 1/2 7936 B +6.9 / +7.0** (14.7 -> 21.6 conservative), 2048 B +4.6 / +5.0, 512 B +2.3 / +2.9; 64-QAM 5/6 at rate 1 (7936 B) +8.9 / +9.4 and at rate 2 +3.4 / +3.5. The gain is the decode-ready time, which on the H3 was 0.20 - 0.66 of the air time in the 7936 B cells of the key table and is 0.04 - 0.12 on the Pi, so the exchange no longer waits for the decoder; the gain is largest where the decode was largest against the air time and smallest where the air time dominates (QPSK 1/2 at rate 0 is already air-limited). At the worker's **measured wall time** (SCHED_OTHER on core 2, preempted by the TX build and the I/O proxy) the Pi loses only 0.05 - 1.8 kbit/s against its own stand-alone call (64-QAM 5/6 7936 B 88.6 -> 86.9 conservative; the H3 lost 6.9 for the same cell in task 0077). The worker still costs goodput against the stand-alone call on both boards, by far less on the Pi. No preset was refitted and `tnc/hwprofile.py` was not changed: these numbers say what the existing model gives for the measured times, and the profile of the Pi would be a refit (task for the planning chat), not done here.

## 7. 70 cm: arithmetic only

**What is computed.** From the measured decode time per symbol of the Pi (and the H3), the symbol rate at which the batch decode of one burst of a stated air duration T still finishes within the air duration (decode / air <= 1.0) and within 0.7 of it (the 0.70 load target of the per-core verdict). Assumptions (all of them arithmetic, none measured at a higher symbol rate):

1. Cost model decode(N) = H + t x N for a burst of N symbols, with H = the header-only call (Pi 4.34 ms, H3 19.10 ms; pass average) and t = (decode time of the 7936 B burst at rate 0 - H) / N. The 7936 B burst is the longest measured; the 2048 B cells have a **lower or equal** t (e.g. QPSK 1/2: 3.39 against 3.66 us on the Pi, 18.32 against 23.49 on the H3) because the ramp FFT of the clock grid grows with the burst, so t of the 7936 B burst is the high end for shorter bursts and an **extrapolation** beyond 68 407 symbols (QPSK 1/2) for the longer ones (a 1 s burst at 270 ksym/s is 270 000 symbols, four times the longest measured). The extrapolation is optimistic for the long bursts if the ramp search grows faster than linearly (the H3 stage table shows 22 % of the QPSK 1/2 call in the ramp FFT).
2. The symbol rate is raised **with the sample rate in proportion** (8 samples per symbol, the rate-0 setting), so the work per symbol stays the measured one. At a fixed sample rate with fewer samples per symbol the work per symbol would be lower (the measured rate-1 and rate-2 cells have 16 and 32 samples per symbol and a higher cost per symbol, 285 / 355 ms against 256 ms for the same 7936 B QPSK 1/2 burst, i.e. 1.12 / 1.39 times).
3. Air duration T = N / symbol rate (without the ramps and guards of the bench's `air ms`, which adds about 1.5 %); burst lengths 1 s and 3 s. Decode on one core alone (core 3 or 2, no other load). Nothing else is included: no I/O, no TX build, no link layer, no memory limit, no FEC change.
4. The table of cost per symbol and the rates is for every mode; the families are QPSK (modes 0 - 3), 16-QAM (4 - 7), 64-QAM (8 - 10).

Per mode (maximum symbol rate in ksym/s, Pi / H3):

| mode | name | symbols (7936 B) | us per symbol 7936 B: Pi / H3 | us per symbol 2048 B: Pi / H3 | decode / air at 28.3 ksym/s, 7936 B: Pi / H3 | max ksym/s for decode <= 1.0 x air, burst 1 s: Pi / H3 | 3 s: Pi / H3 | for decode <= 0.7 x air, 1 s: Pi / H3 | 3 s: Pi / H3 |
|---:|---|---:|---|---|---|---|---|---|---|
| 0 | QPSK 1/2 | 68407 | 3.66 / 23.49 | 3.39 / 18.32 | 0.105 / 0.673 | 272 / 42 | 273 / 42 | 190 / 29 | 191 / 30 |
| 1 | QPSK 2/3 | 51323 | 3.37 / 19.44 | 3.27 / 17.07 | 0.098 / 0.561 | 296 / 50 | 296 / 51 | 207 / 35 | 207 / 36 |
| 2 | QPSK 3/4 | 45623 | 3.42 / 19.94 | 3.30 / 17.32 | 0.099 / 0.576 | 291 / 49 | 292 / 50 | 203 / 34 | 204 / 35 |
| 3 | QPSK 5/6 | 41066 | 3.48 / 20.45 | 3.33 / 17.51 | 0.101 / 0.592 | 286 / 48 | 287 / 49 | 200 / 33 | 201 / 34 |
| 4 | 16-QAM 1/2 | 34222 | 3.68 / 21.90 | 3.52 / 18.34 | 0.108 / 0.636 | 270 / 45 | 271 / 45 | 189 / 31 | 190 / 32 |
| 5 | 16-QAM 2/3 | 25689 | 3.55 / 20.31 | 3.44 / 17.50 | 0.105 / 0.596 | 281 / 48 | 281 / 49 | 196 / 34 | 197 / 34 |
| 6 | 16-QAM 3/4 | 22839 | 3.61 / 19.80 | 3.50 / 17.75 | 0.108 / 0.584 | 276 / 50 | 277 / 50 | 193 / 34 | 193 / 35 |
| 7 | 16-QAM 5/6 | 20552 | 3.67 / 21.44 | 3.57 / 18.06 | 0.110 / 0.633 | 271 / 46 | 272 / 46 | 189 / 32 | 190 / 32 |
| 8 | 64-QAM 2/3 | 17138 | 3.91 / 20.21 | 3.82 / 19.11 | 0.118 / 0.603 | 255 / 49 | 255 / 49 | 178 / 34 | 179 / 34 |
| 9 | 64-QAM 3/4 | 15244 | 3.76 / 18.92 | 3.74 / 20.08 | 0.115 / 0.571 | 265 / 52 | 265 / 53 | 185 / 36 | 186 / 37 |
| 10 | 64-QAM 5/6 | 13725 | 3.83 / 19.18 | 3.82 / 20.26 | 0.117 / 0.582 | 260 / 51 | 261 / 52 | 182 / 35 | 182 / 36 |

Per family: decode / air at today's 28.3 ksym/s (7936 B): QPSK 0.098 - 0.105 (Pi) against 0.561 - 0.673 (H3), 16-QAM 0.105 - 0.110 against 0.584 - 0.636, 64-QAM 0.115 - 0.118 against 0.571 - 0.603. Maximum symbol rate for decode <= air: **QPSK 272 - 296 ksym/s (Pi) against 42 - 50 (H3); 16-QAM 270 - 281 against 45 - 50; 64-QAM 255 - 265 against 49 - 52**; for decode <= 0.7 x air: QPSK 190 - 207 against 29 - 35, 16-QAM 189 - 196 against 31 - 34, 64-QAM 178 - 185 against 34 - 36 ksym/s. The burst length (1 s or 3 s) changes the result by less than 1 % because the fixed part H is small against it.

**What the RX front end would cost at a higher sample rate**, if it scales linearly with the sample rate (assumption: every block of the chain - blanker, filter, power edges, ranking, gate - costs per input sample, with the number of edges per second and so the search load unchanged; the real search load scales with the edge rate and with the number of samples per ramp search, which is not modelled; rate adapter and the I/O cost not included). Measured at 226.4 kS/s: recorded noise, gate B, no adapter: **Pi 0.062 core, H3 0.245 core**; with the 192 kS/s adapter 0.068 / 0.265. The decode / air column assumes the same 7936 B payload at a k times higher symbol rate: the decode time does not change (constant work per symbol), the air time shrinks by k, so the ratio is k times today's.

| factor k | sample rate kS/s | symbol rate ksym/s (8 samples/symbol) | idle chain Pi core fraction (recorded noise, gate B, no adapter) | H3 | decode / air of a 7936 B burst, mode 0: Pi / H3 | mode 6 | mode 10 |
|---:|---:|---:|---:|---:|---|---|---|
| 1 | 226.4 | 28.3 | 0.062 | 0.245 | 0.11 / 0.67 | 0.11 / 0.58 | 0.12 / 0.58 |
| 2 | 452.8 | 56.6 | 0.125 | 0.490 | 0.21 / 1.35 | 0.22 / 1.17 | 0.23 / 1.16 |
| 3 | 679.2 | 84.9 | 0.187 | 0.734 | 0.32 / 2.02 | 0.32 / 1.75 | 0.35 / 1.75 |
| 4 | 905.6 | 113.2 | 0.250 | 0.979 | 0.42 / 2.69 | 0.43 / 2.34 | 0.47 / 2.33 |
| 6 | 1358.4 | 169.8 | 0.375 | 1.469 | 0.63 / 4.04 | 0.65 / 3.50 | 0.70 / 3.49 |
| 8 | 1811.2 | 226.4 | 0.499 | 1.958 | 0.84 / 5.38 | 0.86 / 4.67 | 0.94 / 4.66 |

At k = 4 (113 ksym/s, 906 kS/s) the idle chain alone would be 0.25 core on the Pi and 0.98 on the H3 under this assumption; at k = 8 0.50 / 1.96. These are arithmetic results; **no conclusion about hardware** is drawn here (the planning chat does that with the owner). The receiver sample-rate rule of CLAUDE.md (as low as possible, higher rates make the final modem hardware more expensive) applies to any use of this table.

## 8. Invalid or suspicious items

Validity of every section (from the `#info` lines; "-" = not logged in that section):

| section | cpu_pin | policy | isolcpus / irqaffinity | board | throttled (start / after pass 1 / after pass 2 / end) | temp start .. end | freq kHz (start / pass 1 / pass 2 / end) | governor | load average at start | other #info flags |
|---|---|---|---|---|---|---|---|---|---|---|
| demod_neon | 3 (wanted 3) | SCHED_FIFO 70 | 2-3 / 0-1 | Raspberry Pi 4 Model B Rev 1.1 | 0x0 / 0x0 / - / 0x0 | 43.3 .. 45.3 degC | 1500000 / 1500000 / - / 1500000 | performance | 0.01 0.04 0.03 | product_configuration: yes (core 3, SCHED_FIFO 70, isolcpus 2-3) |
| demod_none | 3 (wanted 3) | SCHED_FIFO 70 | 2-3 / 0-1 | Raspberry Pi 4 Model B Rev 1.1 | 0x0 / 0x0 / - / 0x0 | 39.9 .. 44.8 degC | 1500000 / 1500000 / - / 1500000 | performance | 0.16 0.28 0.14 | product_configuration: yes (core 3, SCHED_FIFO 70, isolcpus 2-3) |
| demod_neon_core2 | 2 (wanted 2) | SCHED_FIFO 70 | 2-3 / 0-1 | Raspberry Pi 4 Model B Rev 1.1 | 0x0 / 0x0 / - / 0x0 | 39.4 .. 42.8 degC | 1500000 / 1500000 / - / 1500000 | performance | 0.19 0.46 0.27 | product_configuration: yes (core 2, SCHED_FIFO 70, isolcpus 2-3) |
| stages | 3 (wanted 3) | SCHED_FIFO 70 | 2-3 / 0-1 | Raspberry Pi 4 Model B Rev 1.1 | 0x0 / 0x0 / - / 0x0 | 39.4 .. 43.8 degC | 1500000 / 1500000 / - / 1500000 | performance | 0.10 0.38 0.27 | product_configuration: yes (core 3, SCHED_FIFO 70, isolcpus 2-3) |
| a1 | 3 (wanted 3) | SCHED_FIFO 70 | 2-3 / 0-1 | Raspberry Pi 4 Model B Rev 1.1 | 0x0 / 0x0 / 0x0 / - | 38.9 .. 45.3 degC | 1500000 / 1500000 / 1500000 / - | performance | 0.14 0.40 0.31 | product_configuration: yes (core 3, SCHED_FIFO 70, isolcpus 2-3) |
| idle | 3 (wanted 3) | SCHED_FIFO 70 | 2-3 / 0-1 | Raspberry Pi 4 Model B Rev 1.1 | 0x0 / 0x0 / 0x0 / - | 40.9 .. 44.8 degC | 1500000 / 1500000 / 1500000 / - | performance | 0.17 0.70 0.58 | product_configuration: yes (core 3, SCHED_FIFO 70, isolcpus 2-3) |
| jitter | - | - | - / - | - | - / - / - / - | - | - / - / - / - | - | - | product_configuration: - |

* **Throttling: none.** `get_throttled` 0x0 at every logged reading of every section (demod and stages: start, after pass 1, end; a1 and idle: start, after pass 1, after pass 2; jitter: end), 1 500 000 kHz at every sysfs reading (18 readings), highest temperature 46.2 degC (end of the jitter section; 45.7 degC in the receiver runs, a1 pass 2). No run was discarded.
* **Warnings:** none (`#warning`, `REFUSED`, errors) in the log. The only non-`#info` line repeated in every header is `error=1 error_msg="Command not registered"` of `vcgencmd measure_clk arm` (the firmware does not register it): the ARM clock is read from sysfs. Known and handled (the task text expects it).
* **Pass-to-pass differences above 10 %: none.** Largest difference between pass 1 and pass 2 (median of 5 per cell, 99 + 1 cells): **1.03 % NEON, 2.21 % scalar, 0.82 % core 2.** (The H3 runs had 4 - 6 cells above 10 %, up to 12.5 %.) The Pi is the quieter board, so the small effects between builds on the Pi are not noise limited, but note the 5 repetitions only.
* **Scalar build faster than NEON: nowhere on the Pi** (scalar / NEON 1.05 - 1.75 in both passes). On the H3 reference one cell is faster in the scalar build (2048 B rate 2 mode 0, pass 1: 0.96; pass 2 1.01), which is a property of the H3 data, not of this run.
* **Nothing decoded wrongly:** `decoded` 1 in every demod cell (both builds, both passes); 0 bad / 0 unfinished in all 36 a1 results; every data frame and ACK decoded.
* **The Pi ran at 1.5 GHz** (sysfs 1 500 000 kHz and the governor `performance`), **not at 1.8 GHz**, the figure of the Pi 4 product brief that `docs/hardware/host-candidates.md` item 4 of its list uses for the "at most 1.2 times" correction to the CM4S. The measured numbers are therefore at the CM4S clock (1.5 GHz): no clock correction applies to the CM4S; the board record of this Pi (rev 1.1) is the evidence. Item 4 of that file is not changed here (only the measured-decode-speed row was).
* **Jitter run is 60 s, with no header of its own** (placement inferred from the neighbouring sections, see Placement), and the two memory-load threads moved unequal amounts (6501 / 3428 copies); not a defect of the report's numbers but a limit on how strongly the jitter comparison can be read.
* **Contradiction found between documents:** the task text for item 2d quotes the H3 "max 263 us idle"; `image/nanopi/jitter-matrix.md` and `threading-model.md` (step 2 row) give 263 us for isolcpus=3 with **three busy cores plus memcpy**, i.e. under load. Used as such here (section 5).
* **The 1-byte flood cases (decision 2)** are 0.224 / 0.217 on the Pi: no longer above 0.90 here; nothing was done about the burst search (decision 2: not now).
* The H3 numbers of the a1 comparison are `board_w0077b.log` (rerun after the booking fix, variant A), the stand-alone H3 times are `pinned_0076` run B; they come from two runs 1 day apart on the same board.
* **Not measured on the Pi** (by order, and not in this report): the real I2S path (no HAT, nothing wired), TX/RX with a radio, the one-hour I2S lateness, a cheaper burst search, own-TX decode (decision 3), streaming (decision 4). The CM4S is not measured (same SoC and clock as this Pi).

## 9. Annex: all cells, Pi against H3

Pass 1, median of 5 ms. `symbols` is the demodulator's symbol count of the cell; the scalar / NEON columns show where the NEON build pays.

| size | rate | mode | symbols | H3 NEON ms | Pi NEON ms | factor | H3 scalar ms | Pi scalar ms | factor | Pi scalar / NEON | H3 scalar / NEON |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 7936 | 0 | 0 | 68407 | 1627.6 | 255.6 | 6.37 | 1664.3 | 309.8 | 5.37 | 1.212 | 1.023 |
| 7936 (header only) | 0 | 0 | 0 | 19.1 | 4.3 | 4.40 | 19.4 | 4.6 | 4.25 | 1.052 | 1.015 |
| 7936 | 0 | 1 | 51323 | 1025.7 | 177.1 | 5.79 | 1102.1 | 235.6 | 4.68 | 1.330 | 1.075 |
| 7936 | 0 | 2 | 45623 | 937.0 | 160.2 | 5.85 | 1013.1 | 217.4 | 4.66 | 1.357 | 1.081 |
| 7936 | 0 | 3 | 41066 | 866.9 | 147.0 | 5.90 | 941.7 | 201.1 | 4.68 | 1.368 | 1.086 |
| 7936 | 0 | 4 | 34222 | 776.7 | 130.1 | 5.97 | 850.5 | 187.8 | 4.53 | 1.444 | 1.095 |
| 7936 | 0 | 5 | 25689 | 542.5 | 95.6 | 5.68 | 612.1 | 148.7 | 4.12 | 1.556 | 1.128 |
| 7936 | 0 | 6 | 22839 | 448.3 | 86.8 | 5.16 | 566.6 | 138.1 | 4.10 | 1.591 | 1.264 |
| 7936 | 0 | 7 | 20552 | 460.4 | 79.8 | 5.77 | 530.8 | 127.9 | 4.15 | 1.601 | 1.153 |
| 7936 | 0 | 8 | 17138 | 366.6 | 71.4 | 5.13 | 436.2 | 119.7 | 3.64 | 1.676 | 1.190 |
| 7936 | 0 | 9 | 15244 | 308.0 | 61.7 | 4.99 | 371.0 | 106.9 | 3.47 | 1.731 | 1.205 |
| 7936 | 0 | 10 | 13725 | 282.7 | 56.9 | 4.97 | 345.7 | 99.9 | 3.46 | 1.754 | 1.223 |
| 7936 | 1 | 0 | 68407 | 1806.3 | 285.2 | 6.33 | 1843.4 | 347.7 | 5.30 | 1.219 | 1.021 |
| 7936 | 1 | 1 | 51323 | 1157.8 | 200.8 | 5.77 | 1225.1 | 263.1 | 4.66 | 1.310 | 1.058 |
| 7936 | 1 | 2 | 45623 | 1055.8 | 180.8 | 5.84 | 1118.8 | 241.4 | 4.63 | 1.335 | 1.060 |
| 7936 | 1 | 3 | 41066 | 971.6 | 165.2 | 5.88 | 1037.0 | 222.5 | 4.66 | 1.347 | 1.067 |
| 7936 | 1 | 4 | 34222 | 864.3 | 145.4 | 5.94 | 927.7 | 205.7 | 4.51 | 1.414 | 1.073 |
| 7936 | 1 | 5 | 25689 | 609.5 | 107.4 | 5.68 | 680.4 | 162.6 | 4.19 | 1.514 | 1.116 |
| 7936 | 1 | 6 | 22839 | 557.7 | 97.3 | 5.73 | 627.1 | 150.4 | 4.17 | 1.545 | 1.124 |
| 7936 | 1 | 7 | 20552 | 516.5 | 89.5 | 5.77 | 536.8 | 139.0 | 3.86 | 1.554 | 1.039 |
| 7936 | 1 | 8 | 17138 | 462.2 | 79.5 | 5.81 | 529.0 | 129.2 | 4.10 | 1.624 | 1.145 |
| 7936 | 1 | 9 | 15244 | 347.9 | 69.2 | 5.03 | 459.8 | 115.4 | 3.98 | 1.669 | 1.322 |
| 7936 | 1 | 10 | 13725 | 320.3 | 63.8 | 5.02 | 383.3 | 107.7 | 3.56 | 1.689 | 1.197 |
| 7936 | 2 | 0 | 68407 | 2157.5 | 354.7 | 6.08 | 2207.1 | 430.6 | 5.13 | 1.214 | 1.023 |
| 7936 | 2 | 1 | 51323 | 1412.9 | 253.8 | 5.57 | 1556.5 | 327.0 | 4.76 | 1.288 | 1.102 |
| 7936 | 2 | 2 | 45623 | 1278.7 | 228.0 | 5.61 | 1376.5 | 298.3 | 4.61 | 1.308 | 1.077 |
| 7936 | 2 | 3 | 41066 | 1174.1 | 207.7 | 5.65 | 1268.5 | 273.5 | 4.64 | 1.317 | 1.080 |
| 7936 | 2 | 4 | 34222 | 1026.7 | 181.5 | 5.66 | 1114.9 | 249.0 | 4.48 | 1.372 | 1.086 |
| 7936 | 2 | 5 | 25689 | 743.1 | 134.2 | 5.54 | 817.9 | 194.5 | 4.21 | 1.449 | 1.101 |
| 7936 | 2 | 6 | 22839 | 676.2 | 121.2 | 5.58 | 747.9 | 178.7 | 4.19 | 1.475 | 1.106 |
| 7936 | 2 | 7 | 20552 | 622.2 | 110.9 | 5.61 | 693.9 | 164.6 | 4.22 | 1.484 | 1.115 |
| 7936 | 2 | 8 | 17138 | 550.6 | 97.4 | 5.66 | 619.2 | 150.4 | 4.12 | 1.545 | 1.125 |
| 7936 | 2 | 9 | 15244 | 426.9 | 85.0 | 5.02 | 541.2 | 134.3 | 4.03 | 1.580 | 1.268 |
| 7936 | 2 | 10 | 13725 | 389.7 | 77.9 | 5.00 | 455.4 | 124.6 | 3.65 | 1.599 | 1.168 |
| 2048 | 0 | 0 | 17716 | 343.9 | 64.5 | 5.33 | 372.5 | 81.0 | 4.60 | 1.256 | 1.083 |
| 2048 | 0 | 1 | 13299 | 246.3 | 47.9 | 5.14 | 265.1 | 63.0 | 4.21 | 1.314 | 1.076 |
| 2048 | 0 | 2 | 11824 | 224.0 | 43.5 | 5.15 | 242.2 | 58.3 | 4.16 | 1.340 | 1.081 |
| 2048 | 0 | 3 | 10645 | 205.6 | 39.9 | 5.15 | 223.8 | 53.9 | 4.15 | 1.350 | 1.088 |
| 2048 | 0 | 4 | 8877 | 182.0 | 35.5 | 5.12 | 200.2 | 50.5 | 3.96 | 1.422 | 1.100 |
| 2048 | 0 | 5 | 6671 | 136.0 | 27.3 | 4.98 | 152.5 | 41.1 | 3.71 | 1.505 | 1.121 |
| 2048 | 0 | 6 | 5932 | 124.5 | 25.1 | 4.95 | 140.7 | 38.3 | 3.67 | 1.525 | 1.131 |
| 2048 | 0 | 7 | 5343 | 115.8 | 23.4 | 4.94 | 132.0 | 35.8 | 3.69 | 1.528 | 1.140 |
| 2048 | 0 | 8 | 4460 | 104.4 | 21.4 | 4.88 | 120.4 | 33.9 | 3.55 | 1.583 | 1.153 |
| 2048 | 0 | 9 | 3969 | 92.6 | 19.2 | 4.83 | 108.2 | 31.0 | 3.49 | 1.615 | 1.168 |
| 2048 | 0 | 10 | 3575 | 86.6 | 18.0 | 4.80 | 102.1 | 29.3 | 3.49 | 1.626 | 1.180 |
| 2048 | 1 | 0 | 17716 | 390.3 | 72.8 | 5.36 | 415.7 | 90.5 | 4.60 | 1.243 | 1.065 |
| 2048 | 1 | 1 | 13299 | 282.1 | 54.4 | 5.18 | 300.8 | 70.5 | 4.27 | 1.294 | 1.066 |
| 2048 | 1 | 2 | 11824 | 256.0 | 49.5 | 5.17 | 276.5 | 65.0 | 4.25 | 1.314 | 1.080 |
| 2048 | 1 | 3 | 10645 | 234.8 | 45.6 | 5.15 | 253.0 | 60.1 | 4.21 | 1.320 | 1.078 |
| 2048 | 1 | 4 | 8877 | 207.3 | 40.6 | 5.11 | 225.4 | 55.9 | 4.03 | 1.378 | 1.088 |
| 2048 | 1 | 5 | 6671 | 155.7 | 31.0 | 5.02 | 172.1 | 45.1 | 3.81 | 1.454 | 1.106 |
| 2048 | 1 | 6 | 5932 | 142.2 | 28.3 | 5.02 | 158.4 | 42.0 | 3.77 | 1.481 | 1.114 |
| 2048 | 1 | 7 | 5343 | 131.5 | 26.3 | 5.00 | 147.6 | 39.1 | 3.78 | 1.485 | 1.122 |
| 2048 | 1 | 8 | 4460 | 117.5 | 23.7 | 4.96 | 133.7 | 36.5 | 3.66 | 1.542 | 1.139 |
| 2048 | 1 | 9 | 3969 | 103.5 | 21.2 | 4.89 | 119.5 | 33.3 | 3.59 | 1.575 | 1.155 |
| 2048 | 1 | 10 | 3575 | 96.2 | 19.8 | 4.87 | 112.2 | 31.3 | 3.58 | 1.585 | 1.166 |
| 2048 | 2 | 0 | 17716 | 528.2 | 91.8 | 5.75 | 508.0 | 112.9 | 4.50 | 1.229 | 0.962 |
| 2048 | 2 | 1 | 13299 | 349.0 | 68.6 | 5.09 | 372.3 | 86.9 | 4.28 | 1.266 | 1.067 |
| 2048 | 2 | 2 | 11824 | 315.1 | 62.0 | 5.08 | 338.0 | 79.6 | 4.24 | 1.284 | 1.073 |
| 2048 | 2 | 3 | 10645 | 288.1 | 56.8 | 5.07 | 310.5 | 73.3 | 4.24 | 1.290 | 1.078 |
| 2048 | 2 | 4 | 8877 | 251.4 | 49.9 | 5.04 | 273.6 | 66.8 | 4.09 | 1.340 | 1.088 |
| 2048 | 2 | 5 | 6671 | 188.9 | 38.2 | 4.95 | 207.5 | 53.4 | 3.88 | 1.399 | 1.098 |
| 2048 | 2 | 6 | 5932 | 172.3 | 34.8 | 4.94 | 190.6 | 49.4 | 3.86 | 1.416 | 1.107 |
| 2048 | 2 | 7 | 5343 | 159.1 | 32.2 | 4.94 | 176.8 | 45.8 | 3.86 | 1.421 | 1.111 |
| 2048 | 2 | 8 | 4460 | 140.6 | 28.6 | 4.91 | 158.2 | 42.1 | 3.75 | 1.471 | 1.125 |
| 2048 | 2 | 9 | 3969 | 124.3 | 25.5 | 4.88 | 141.7 | 38.3 | 3.70 | 1.500 | 1.140 |
| 2048 | 2 | 10 | 3575 | 115.4 | 23.7 | 4.86 | 132.6 | 35.8 | 3.70 | 1.510 | 1.149 |
| 512 | 0 | 0 | 4488 | 95.8 | 19.2 | 4.99 | 100.2 | 23.3 | 4.30 | 1.216 | 1.046 |
| 512 | 0 | 1 | 3376 | 74.9 | 15.4 | 4.87 | 79.9 | 19.3 | 4.14 | 1.255 | 1.067 |
| 512 | 0 | 2 | 3005 | 69.7 | 14.4 | 4.85 | 74.5 | 18.2 | 4.09 | 1.268 | 1.070 |
| 512 | 0 | 3 | 2708 | 65.4 | 13.5 | 4.84 | 70.2 | 17.1 | 4.10 | 1.270 | 1.074 |
| 512 | 0 | 4 | 2263 | 60.0 | 12.5 | 4.79 | 64.8 | 16.4 | 3.95 | 1.310 | 1.079 |
| 512 | 0 | 5 | 1708 | 50.1 | 10.5 | 4.75 | 54.7 | 14.2 | 3.85 | 1.348 | 1.092 |
| 512 | 0 | 6 | 1522 | 47.5 | 10.0 | 4.74 | 52.1 | 13.6 | 3.84 | 1.352 | 1.097 |
| 512 | 0 | 7 | 1373 | 45.3 | 9.6 | 4.72 | 49.8 | 12.9 | 3.87 | 1.345 | 1.100 |
| 512 | 0 | 8 | 1151 | 42.7 | 9.1 | 4.70 | 47.1 | 12.4 | 3.79 | 1.369 | 1.104 |
| 512 | 0 | 9 | 1027 | 40.0 | 8.5 | 4.69 | 44.5 | 11.7 | 3.80 | 1.368 | 1.110 |
| 512 | 0 | 10 | 929 | 38.6 | 8.3 | 4.65 | 43.0 | 11.3 | 3.81 | 1.359 | 1.114 |
| 512 | 1 | 0 | 4488 | 109.0 | 21.6 | 5.05 | 113.6 | 26.0 | 4.37 | 1.204 | 1.042 |
| 512 | 1 | 1 | 3376 | 84.2 | 17.1 | 4.93 | 89.1 | 21.2 | 4.20 | 1.243 | 1.059 |
| 512 | 1 | 2 | 3005 | 77.9 | 15.9 | 4.90 | 82.6 | 19.9 | 4.14 | 1.255 | 1.061 |
| 512 | 1 | 3 | 2708 | 72.6 | 14.9 | 4.88 | 77.2 | 18.7 | 4.12 | 1.258 | 1.063 |
| 512 | 1 | 4 | 2263 | 65.9 | 13.7 | 4.81 | 70.7 | 17.7 | 3.99 | 1.293 | 1.073 |
| 512 | 1 | 5 | 1708 | 54.8 | 11.5 | 4.75 | 59.3 | 15.3 | 3.87 | 1.328 | 1.082 |
| 512 | 1 | 6 | 1522 | 51.5 | 10.9 | 4.73 | 56.0 | 14.5 | 3.87 | 1.332 | 1.087 |
| 512 | 1 | 7 | 1373 | 49.1 | 10.4 | 4.73 | 53.8 | 13.8 | 3.90 | 1.328 | 1.096 |
| 512 | 1 | 8 | 1151 | 46.0 | 9.8 | 4.70 | 50.3 | 13.2 | 3.82 | 1.348 | 1.094 |
| 512 | 1 | 9 | 1027 | 42.7 | 9.1 | 4.69 | 47.0 | 12.3 | 3.81 | 1.354 | 1.101 |
| 512 | 1 | 10 | 929 | 41.3 | 8.8 | 4.67 | 45.7 | 11.9 | 3.84 | 1.348 | 1.108 |
| 512 | 2 | 0 | 4488 | 132.8 | 26.6 | 4.99 | 138.4 | 31.7 | 4.37 | 1.193 | 1.043 |
| 512 | 2 | 1 | 3376 | 103.0 | 20.8 | 4.94 | 108.6 | 25.6 | 4.25 | 1.227 | 1.054 |
| 512 | 2 | 2 | 3005 | 94.4 | 19.2 | 4.93 | 100.0 | 23.7 | 4.22 | 1.238 | 1.059 |
| 512 | 2 | 3 | 2708 | 87.7 | 17.9 | 4.91 | 93.1 | 22.1 | 4.21 | 1.237 | 1.061 |
| 512 | 2 | 4 | 2263 | 78.8 | 16.2 | 4.88 | 84.0 | 20.5 | 4.09 | 1.271 | 1.066 |
| 512 | 2 | 5 | 1708 | 63.7 | 13.3 | 4.79 | 68.6 | 17.3 | 3.96 | 1.304 | 1.078 |
| 512 | 2 | 6 | 1522 | 59.3 | 12.4 | 4.77 | 64.3 | 16.3 | 3.95 | 1.308 | 1.084 |
| 512 | 2 | 7 | 1373 | 56.0 | 11.8 | 4.75 | 60.9 | 15.4 | 3.96 | 1.306 | 1.088 |
| 512 | 2 | 8 | 1151 | 51.5 | 10.9 | 4.72 | 56.2 | 14.5 | 3.88 | 1.329 | 1.093 |
| 512 | 2 | 9 | 1027 | 48.2 | 10.2 | 4.72 | 52.8 | 13.6 | 3.89 | 1.331 | 1.097 |
| 512 | 2 | 10 | 929 | 46.2 | 9.8 | 4.73 | 50.6 | 13.3 | 3.79 | 1.365 | 1.095 |

Files: `analysis/raspi_0078.py`, `analysis/results/raspi_0078/tables.md` (all tables), `analysis/results/raspi_0078/results.json` (statistics, goodput per cell, drops, arithmetic), `analysis/results/raspi_0078/board_pi0078.log` (the log).
