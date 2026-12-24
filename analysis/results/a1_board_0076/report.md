Written for: the project owner and Matthias (task 0076 item 4, the A1 case).

**Batch decode, test configuration: not an accepted goodput; the product needs streaming (owner 2026-11-21).** (task 0077 item 1; the h3 batch numbers below describe the batch decoder as a test configuration.)

# A1 on the board: the whole receiver, idle chain and decode on core 3 (task 0076 item 4)

Reused: `cpp/tools/a1_bench.cpp` and `cpp/tools/run_board_a1.sh` (commit 774bac5; the real C++ modules: rate adapter, blanker, fused filter, power edges, ranking, gate B, burst search, `Demodulator`), `cpp/tools/board_placement.sh` (item 1), `BurstBuilder` for the stream, `tools/make_idle_noise.py` output `idle_noise_226k.iq32` (recorded RTL-SDR noise), the budget rows of `docs/cpp-port/performance-budget.md` section 5 (A1, row 1), `docs/cpp-port/threading-model.md` sections 2, 2b, 5, `docs/cpp-port/clock-grid-summary-0076.md`, the pinned demodulator and idle tables of `analysis/results/pinned_0076/report.md`. Log: `analysis/results/pinned_0076/board_runB0076.log`, section `a1` (build after item 2: PFFFT ramp FFT, |X|^2 argmax). Nothing was transmitted; no device was used.

**Placement:** product configuration, **yes**. RX thread (idle chain and decode together, one thread): **core 3, SCHED_FIFO 70** (the whole process is pinned there by `board_placement.sh`; the RX thread inherits it, "asked: core -1 fifo 0, as inherited"). TX neighbour started by the tool: **core 2, SCHED_FIFO 70** (one burst build per exchange, `BurstBuilder`, plus the 226.4 -> 192 kS/s adapter proxy; 0.046 - 0.137 core). I/O proxy: **core 2, SCHED_FIFO 80** (a copy loop with a 128-frame wake-up; 0.019 - 0.039 core). Load: busy-loop threads on **cores 0 and 1** (`--load-cores 0,1 --load-duty 0.5`: 50 % duty, SCHED_OTHER, per `run_board_a1.sh`; the neighbours of step 8a of `image/nanopi/jitter-matrix.md`). Kernel arguments read from the board: `isolcpus=2-3 irqaffinity=0-1` (isolated 2-3), RT runtime 950 000 / 1 000 000 us. Governor `performance`, **1296 MHz at start, after pass 1 and after pass 2** (no throttling). Temperature 28.0 degC at start, 40.9 after pass 1, 42.3 after pass 2. Load average at start 0.05 / 0.69 / 1.02, at the end 1.85 / 1.65 / 1.36 (the load threads); MemAvailable 400 476 kB at start. 2026-11-21 13:58:04 - 14:06:22. Options: `--span 8 --tx-core 2 --tx-fifo 70 --io-fifo 80 --load-cores 0,1 --load-duty 0.5 --noise-file idle_noise_226k.iq32` (recorded noise, 6 362 944 bytes = 3.5 s, looped). Device rate 192 kS/s, block 4096 samples (21.3 ms), scan every 100 ms, gate B, real-time pacing, cap 0.5 s. Kernels: PFFFT NEON, idle NEON (FIR), scalar gate_row / max_norm / window_sums, NEON blanker and rate adapter. Two passes (the second is the throttling check); 18 cases each.

## What was measured

Per case the stream is 1 s of noise (lead), then exchanges back to back at **100 % channel occupancy** (data burst, 14.2 ms turn-around, header-only ACK burst; exchange = burst + 53.25 ms, `tnc/airtime.py`; at least 8 s of exchanges, at least 2), Es/N0 35 dB, carrier offset 2000 Hz (data) / -1500 Hz (ACK), then a tail. Case names are `mode:bytes:rate` (mode 0 = QPSK 1/2, 10 = 64-QAM 5/6, rate 0 = 28.3 ksym/s; `max` = 7936 B, the largest burst under the 3 s limit at that rate; `r` = lost-ACK variant: the data burst is sent twice per exchange, the ACK once). **A1 = idle fraction + decode fraction** of the RX thread's CPU time.

## Table 1 - core fractions

core fractions (pass 1 / pass 2; one value where both passes print the same)

| case (mode:bytes:rate, r = lost-ACK variant) | burst air ms | exchange ms | exchanges | idle fraction | decode fraction | **A1** (sum) | verdict (target 0.70, hard 0.90) | idle <= 0.25 (row 1) | RX thread CPU / wall |
|---|---:|---:|---:|---:|---:|---:|---|---|---:|
| idle | 0 | 0 | 0 | 0.258 / 0.259 | 0.000 | **0.258 / 0.259** | PASS | no | 0.260 / 0.261 |
| 10:7936:0 | 523 | 576 | 14 | 0.231 / 0.232 | 0.556 / 0.558 | **0.787 / 0.789** | PASS(tight) | yes | 0.701 / 0.703 |
| 10:2048:0 | 164 | 218 | 37 | 0.325 / 0.326 | 0.533 | **0.858 / 0.859** | PASS(tight) | no | 0.792 / 0.793 |
| 10:512:0 | 71 | 124 | 65 | 0.441 / 0.442 | 0.441 | **0.882 / 0.884** | PASS(tight) | no | 0.832 / 0.833 |
| 10:1:0 | 40 | 93 | 86 | 0.539 / 0.538 | 0.395 / 0.394 | **0.934 / 0.932** | FAIL | no | 0.892 / 0.890 |
| 6:7936:0 | 845 | 898 | 9 | 0.214 | 0.540 / 0.542 | **0.754 / 0.756** | PASS(tight) | yes | 0.655 / 0.656 |
| 6:2048:0 | 248 | 301 | 27 | 0.280 | 0.534 | **0.814** | PASS(tight) | no | 0.744 |
| 6:512:0 | 92 | 145 | 56 | 0.398 | 0.438 | **0.835 / 0.836** | PASS(tight) | no | 0.785 / 0.786 |
| 0:7936:0 | 2455 | 2509 | 4 | 0.189 / 0.186 | 0.633 / 0.634 | **0.821 / 0.820** | PASS(tight) | yes | 0.661 / 0.659 |
| 0:2048:0 | 664 | 717 | 12 | 0.218 / 0.220 | 0.530 | **0.748 / 0.750** | PASS(tight) | yes | 0.664 / 0.666 |
| 0:512:0 | 197 | 250 | 32 | 0.297 / 0.298 | 0.526 / 0.525 | **0.823 / 0.824** | PASS(tight) | no | 0.757 / 0.758 |
| 0:1:0 | 41 | 94 | 85 | 0.513 / 0.517 | 0.394 / 0.395 | **0.907 / 0.912** | FAIL | no | 0.863 / 0.868 |
| 10:max:1 | 1008 | 1062 | 8 | 0.209 | 0.340 / 0.341 | **0.549 / 0.550** | PASS | yes | 0.485 / 0.486 |
| 10:max:2 | 1979 | 2032 | 4 | 0.196 | 0.213 | **0.409 / 0.410** | PASS | yes | 0.354 |
| 10:7936:0r | 523 | 1158 | 7 | 0.217 / 0.218 | 0.535 | **0.752 / 0.753** | PASS(tight) | yes | 0.669 / 0.670 |
| 10:512:0r | 71 | 253 | 32 | 0.383 / 0.376 | 0.375 / 0.369 | **0.758 / 0.745** | PASS(tight) | no | 0.716 / 0.704 |
| 6:2048:0r | 248 | 607 | 14 | 0.263 / 0.262 | 0.497 | **0.760 / 0.759** | PASS(tight) | no | 0.699 / 0.697 |
| 0:7936:0r | 2455 | 5022 | 2 | 0.185 | 0.627 | **0.812** | PASS(tight) | yes | 0.653 |

## Table 2 - backlog, completeness, neighbours

backlog, completeness and the neighbours (pass 1 / pass 2)

| case | backlog max s | backlog p99 s | blocks over the 0.5 s cap | data decoded / sent | ACK decoded / sent | TX thread CPU (core 2) | I/O proxy CPU | I/O proxy lateness max ms |
|---|---:|---:|---:|---|---|---:|---:|---:|
| idle | 0.04 | 0.04 | 0 | 0 / 0 | 0 / 0 | 0.001 | 0.018 / 0.019 | 0.15 / 0.04 |
| 10:7936:0 | 0.29 | 0.29 | 0 | 14 / 14 | 14 / 14 | 0.120 | 0.033 | 0.08 / 0.07 |
| 10:2048:0 | 0.13 | 0.13 | 0 | 37 / 37 | 37 / 37 | 0.107 | 0.030 / 0.031 | 0.07 / 0.06 |
| 10:512:0 | 0.12 | 0.12 | 0 | 65 / 65 | 65 / 65 | 0.093 / 0.094 | 0.031 / 0.030 | 0.08 / 0.06 |
| 10:1:0 | 0.19 / 0.17 | 0.19 / 0.16 | 0 | 86 / 86 | 86 / 86 | 0.085 | 0.028 / 0.031 | 0.07 / 0.14 |
| 6:7936:0 | 0.45 / 0.46 | 0.46 | 0 | 9 / 9 | 9 / 9 | 0.127 | 0.033 / 0.034 | 0.10 / 0.12 |
| 6:2048:0 | 0.13 | 0.13 | 0 | 27 / 27 | 27 / 27 | 0.111 | 0.032 | 0.08 / 0.11 |
| 6:512:0 | 0.11 | 0.11 | 0 | 56 / 56 | 56 / 56 | 0.096 | 0.030 | 0.06 |
| 0:7936:0 | 1.60 / 1.61 | 1.57 / 1.59 | 256 / 259 | 4 / 4 | 4 / 4 | 0.137 | 0.039 | 0.17 / 0.31 |
| 0:2048:0 | 0.35 | 0.35 | 0 | 12 / 12 | 12 / 12 | 0.119 | 0.034 | 0.12 |
| 0:512:0 | 0.12 | 0.11 | 0 | 32 / 32 | 32 / 32 | 0.104 | 0.031 / 0.032 | 0.07 |
| 0:1:0 | 0.12 | 0.12 | 0 | 85 / 85 | 85 / 85 | 0.086 | 0.029 | 0.06 / 0.07 |
| 10:max:1 | 0.33 | 0.33 | 0 | 8 / 8 | 8 / 8 | 0.117 | 0.032 | 0.09 / 0.08 |
| 10:max:2 | 0.40 | 0.39 | 0 | 4 / 4 | 4 / 4 | 0.126 | 0.031 | 0.10 / 0.07 |
| 10:7936:0r | 0.29 | 0.29 | 0 | 14 / 14 | 7 / 7 | 0.062 | 0.026 / 0.029 | 0.10 / 0.11 |
| 10:512:0r | 0.13 / 0.11 | 0.11 / 0.10 | 0 | 64 / 64 | 32 / 32 | 0.047 / 0.046 | 0.029 / 0.025 | 0.10 / 0.08 |
| 6:2048:0r | 0.13 | 0.13 | 0 | 28 / 28 | 14 / 14 | 0.056 | 0.026 / 0.025 | 0.08 / 0.07 |
| 0:7936:0r | 1.59 / 1.61 | 1.56 / 1.58 | 252 / 255 | 4 / 4 | 2 / 2 | 0.067 | 0.033 / 0.032 | 0.16 / 0.17 |

Notes on Table 1: every exchange of every case decoded (data and ACK, all 18 cases, both passes); the pass-to-pass difference of A1 is at most 0.012 (10:512:0r) and 0.005 otherwise, so no pass was discarded. In the 10:512:0r case one candidate failed its header check in both passes (`header_failed` 1; nothing was lost: 64 / 64 data and 32 / 32 ACK decoded). The idle line (noise only, recorded noise, with adapter and blanker) is 0.258 / 0.259 and so above the 0.25 of row 1 (the pinned idle bench gives 0.265 for the same chain with the recorded noise; this tool's number is 0.007 lower). For the exchange cases the column "idle <= 0.25" is not a row-1 test: the tool's idle fraction includes the search on the real bursts (see the verdict).

The I/O side: the I/O proxy was never later than 0.31 ms (no wake-up above 1 ms in any case; threshold of the budget row D1 is 5 ms), the TX thread never overflowed its ring, no `#warning` in the section.

## Verdict against the budget

Budget: A1 target <= 0.70, hard <= 0.90 of one core, resampler and front end included (row A1); row 1: idle chain <= 0.25 (the owner decides on FAIL).

* **Fail the hard limit: the two 1-byte cases**, 10:1:0 **0.934 / 0.932** and 0:1:0 **0.907 / 0.912** (smallest data burst, 40 ms of air, exchange 93 - 94 ms, 85 - 86 exchanges in 8 s). The cross-check "RX thread CPU / wall" is 0.892 / 0.890 and 0.863 / 0.868 for the same cases, i.e. below 0.90 (see the interpretations: this number has a longer denominator than the A1 sum; the tool's verdict uses the sum). What dominates: from the `cpu_s` and `calls` fields, in 10:1:0 the **idle-chain categories add 0.539 core**, the decode 0.395. Of the idle part, the burst search `search` alone is 0.285 core (174 searches of 14.8 ms each: **172 candidates, 174 gate passes of 203 gate evaluations**, i.e. nearly every burst and every ACK of the exchange passes the gate and goes into a full search), rank + gate 0.105, blanker 0.085, fused filter 0.033, adapter 0.025, edges 0.007. The noise-only idle chain of the same tool is 0.258 (search 0.017, rank + gate 0.094). So the surplus of the short exchanges is the search on the real bursts (about 21 per second, 2 per exchange), not the noise gate; the decode of a 1-byte burst (19.0 ms) and of its ACK (17.8 ms) adds 0.395. For 512 B the same split is search 0.204, decode 0.441 (10:512:0 A1 0.882 / 0.884, 0.016 below the hard limit).
* **Exceed the target 0.70 but stay below 0.90 ("tight")**: all other exchange cases except two, 13 of 17: 10:7936 0.787, 10:2048 0.858, 10:512 0.882, 6:7936 0.754, 6:2048 0.814, 6:512 0.835, 0:7936 0.821, 0:2048 0.748, 0:512 0.823, and the lost-ACK lines 10:7936r 0.752, 10:512r 0.758 / 0.745, 6:2048r 0.760 / 0.759, 0:7936r 0.812. Only 10:max:1 (0.549 / 0.550), 10:max:2 (0.409 / 0.410) and the noise-only line (0.258) are within the target.
* Row 1 (idle <= 0.25): the noise-only line misses it (0.258 / 0.259). That is the same finding as the pinned idle bench (recorded noise 0.265 with the adapter; 27 / 31 edges per second 0.253 / 0.272).

### The backlog of 7936 B QPSK 1/2 (0:7936:0 and 0:7936:0r)

Backlog maximum **1.60 / 1.61 s** (p99 1.57 / 1.59 s), **256 / 259 blocks over the 0.5 s cap** in 4 exchanges (64 blocks per exchange, 1.36 s of stream); the lost-ACK variant 1.59 / 1.61 s and 252 / 255 blocks. All other cases stay below the cap; the next largest are 6:7936:0 at 0.45 / 0.46 s (0.04 s under the cap), 10:max:2 at 0.40 s, 0:2048:0 at 0.35 s, 10:max:1 at 0.33 s, 10:7936:0 at 0.29 s.

Why: the receiver decodes **a whole burst in one `Demodulator::demodulate` call after the burst end is in the stream** (batch decode, one RX thread). For this case the call is 1552 ms on average (1558 ms maximum; the stand-alone pinned call is 1627.6 ms, `pinned_0076/report.md`), plus the header probe (17.9 ms) before it. While it runs, the RX thread takes no block from the ring: blocks of 21.3 ms pile up, and the block that completes the burst waits until the call returns, so the backlog is the call time (1.60 s = 75 blocks). The decode latency (end of burst in the stream to decoded) is 1.596 s on average, the ACK is decoded 1.59 s after its end. The RX thread is not overloaded on average (thread CPU / wall 0.66, A1 0.82); the problem is the single long non-interruptible call, which is a peak, not a sustained load: it is the budget row A2 / `threading-model.md` section 5 case. That section's cap is 0.5 s of backlog (owner, 2026-11-15) and its basis was a largest conforming backlog of **303 ms** for whole-burst decode (QPSK 3/4, 14.15 ksym/s, 7285 B), "per-codeword streaming 12 ms". With the measured decode times, the QPSK 1/2 burst at 28.3 ksym/s with 7936 B (2455 ms of air) gives 1.6 s, five times that figure. **The tool counts the blocks over the cap but does not drop them** (all 4 / 4 data and ACK bursts decode); in the product the rule of section 5 applies: when the thread is behind by more than 0.5 s the adapter drops the oldest whole blocks, counts them, flags a `discontinuity` and the core ends every burst in progress and resets its search state. What that would cost for this burst and for the ACK that follows it 14 ms after the burst end is not measured here.

Options (listed without choosing; every number is from the documents or this log):

1. **Streaming decode** (per-codeword delivery, the model of `docs/cpp-port/streaming-rx-0054.md`; option (iv) of `clock-grid-summary-0076.md`): backlog 12 ms for conforming traffic (`threading-model.md` section 5, `analysis/rx_backlog_conforming_0066.py`), which would also permit a 0.3 s cap there. Cost per the documents: the grid becomes a checkpoint model with a grow schedule of 256 / 512 / 1024 / 2048 pilots, **AWGN 0.07 dB mean (0.21 max); Rician 13.4 Hz QPSK 1/2 4096 B about 1.1 dB, removed by the carried offset (-0.16 / +0.23 dB)**; the owner accepted the streaming form on 2026-11-06 (task 0057 header). The C++ port today is the batch form; a streaming C++ receiver is a new design, and the goodput in kbit/s is "pending" in the summary (`analysis/streaming_goodput_0056.py` gives the conversion).
2. **Clock-grid options** (`clock-grid-summary-0076.md` section 5): they shorten the call but cannot remove the backlog by themselves: the grid is 52.8 % = 858 ms of this call (`demod_stages_0076`), so even a grid of zero cost leaves 767 ms of call, more than the cap. `rec` (7 evaluations below 20 000 symbols) saves nothing for this burst (68 407 symbols get the full grid); `refine7` on all lengths: 7 of 13 evaluations, **+0.12 dB mean / +0.48 max at 7936 B (+0.17 dB at +-50 ppm)**, grid 150 against 277 ms on the sim-box; `proposal` (5 points): +0.91 / +3.14 dB, up to -34 / -15 / -12 / -3 kbit/s burst-only at 4096 B, +-50 ppm (ADR 0025 addendum). The full grid is the C++ specification (owner 2026-11-06); no change of the grid was made in this task.
3. **A deeper ring / a larger cap**: the cap is the owner's 0.5 s (2026-11-15); a cap above 1.6 s would hold this burst. The document's recovery rule is bound x A / (1 - A): 0.38 s at 0.5 s with A = 0.43 (the old proxy); with the A1 of 0:7936:0 (0.82) the same formula gives 4.6 times the bound (2.3 s at a 0.5 s cap, 7.3 s at 1.6 s), against the A2 limit of recovery <= 1 s. This is arithmetic on the document's formula, not a measurement; the memory of the larger ring is not in the documents.
4. **Decode on another core** (a worker thread of the core, "optional optimisation, porting guide item 5", `threading-model.md` section 2): core 3 would then hold only the idle chain (0.19 - 0.54 core here) and the ring would be served while a decode runs elsewhere. Candidate places by the documents: core 2 carries the TX thread and the I/O thread (FIFO 80; rule: the I/O thread never shares a core with a thread whose load can reach 100 %, RT load of its core below 0.95 in every second; TX 0.07 - 0.14 and I/O 0.03 - 0.04 core in this log), cores 0 and 1 carry the link layer, host interfaces, service and the DMA interrupt (not RT cores). A decode of 1.55 s would be 1.55 s of one of those cores. Not measured; the cost is the change of the thread layout and the placement rule, and the effect on the D1/D2 criteria would have to be measured.

## Interpretations of the tool that matter

(From the header of `cpp/tools/a1_bench.cpp` and the commit message of 774bac5, which lists no deviation of its own; the review package `docs/cpp-port/review-package-0076.md` does not exist yet.)

1. **Two denominators for the A1 sum.** The idle fraction is the CPU time of the six idle-chain categories (adapter, blanker, fused filter, power edges, rank + gate, search) divided by the stream seconds after the lead (stream time of the whole case, 9.0 - 13.5 s here, tail included); the decode fraction is the CPU time of probe + data + ACK + failed decodes divided by the **occupancy window** (n x exchange: 8.0 - 10.0 s). The occupancy window is shorter than the idle window, so the sum is higher than the plain thread CPU over wall time (the last column of Table 1, 0.04 - 0.16 lower in the exchange cases; 0.16 at 0:7936:0 where the decode occupies most of the window). The A1 verdict uses the sum, as budget row A1 reads ("the gated idle search plus the protocol-conformant worst case"); the thread CPU / wall is a cross check. For the two failing 1-byte cases the cross-check is 0.892 and 0.863, below 0.90.
2. **The probe decode.** A burst with a payload is first decoded once as soon as its header is in the stream (the call comes back truncated with the header, which gives the burst end), then once more in full when the burst is complete. The probe is counted in the decode fraction (about 18 ms per data burst: 0.031 core at 10:7936, 0.007 at 0:7936); `decode_frac_no_probe` in the RESULT line excludes it (for example 0.525 instead of 0.556 at 10:7936:0). ACK bursts are decoded once, and the 1-byte cases show 0 probe calls in the log.
3. **The window search.** Every 100 ms (`--scan-ms`) the idle chain looks at a window of S + 2 W z samples plus 4096 samples of look-ahead (the header's words; S the scan step, W the edge window); an edge inside a burst already being decoded is skipped (busy rule, `skipped_busy` in the log). The gate is B.
4. **Ideal ring, no dropping.** The queue model counts the lag of every block (time its processing ends minus the time it became available) and the blocks above the cap; it does not drop blocks (see above). The I/O proxy only copies; the real I2S driver is not in the loop.
5. **Sensitivity (`r`) as built is not a worse case.** The tool builds "a lost ACK per exchange: the data burst is sent twice, the ACK once", with an exchange of burst + 58.2 ms (TA + ACK + 5 ms margin, the sender's wait) + burst + 53.25 ms. The A1 values are then lower than the plain lines: 10:7936 0.787 -> 0.752, 10:512 0.882 -> 0.758, 6:2048 0.814 -> 0.760, 0:7936 0.821 -> 0.812, because one ACK decode (17.8 ms) and one set of idle searches fewer are needed per two data bursts and the exchange is longer. The old proxy's sensitivity line ("share of expensive bursts doubled") was higher than the plain line (0.550 against 0.426). If the owner wants the sensitivity line to be the worst case again, its definition has to change; nothing was changed.
6. **Noise and the generator.** The stream is made with the C++ transmitter at Es/N0 35 dB over recorded noise, then converted to 192 kS/s by the tool's own polyphase resampler (16 taps per phase, 283 / 240), the design of the RX adapter in the other direction; the TX thread on core 2 is a load neighbour. The header names only noise and a carrier offset as impairments (no fading, no sample-clock offset).

## Against the old proxy (A1 0.426)

The budget text (`performance-budget.md` section 5, measured 2026-11-08 late evening, task 0062, and update 54) has **A1 0.426 core (sensitivity 0.550; NEON fused filter, ACK decode estimated)** for the proxy, and 0.907 fully scalar (64-QAM 5/6, 28.3 ksym/s, 7936 B). The same cell, 64-QAM 5/6 7936 B at 28.3 ksym/s, is 10:7936:0 here: **0.787 / 0.789** with the real receiver (idle 0.231 + decode 0.556), 1.85 times the proxy; its sensitivity line is 0.752 (proxy 0.550; see interpretation 5). The worst A1 over this ladder is 0.934 (10:1:0, the smallest burst); the budget text does not say for which cell 0.426 is given beyond the 64-QAM 5/6 7936 B row quoted above. The budget text says of the proxy that it "replays the work of the Python receiver's stages with plain kernels on synthetic data ... it does not implement the receiver" and that the first translated module re-measures against the budget; the pinned demodulator of this port is 2 - 5.6 times the decode model the h3 presets used (`pinned_0076/report.md`, result line 2). This report is that re-measurement: **the measured decode time moves A1 from 0.43 to 0.79 for the 64-QAM 5/6 7936 B cell and gives 0.93 for the smallest burst; the receiver is above the 0.70 target in 15 of 17 exchange cases (all but 10:max:1 and 10:max:2) and above the hard limit by the tool's verdict in 2 (1-byte), and the 0.5 s backlog cap is exceeded in one case (7936 B QPSK 1/2).**

Goodput: 0 kbit/s (measurement). Not changed by this report; the options above (streaming, grid variants, ring depth) are the ones with a goodput or latency cost, and the numbers are those quoted from the documents.
