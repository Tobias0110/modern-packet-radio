Written for: the project owner and Matthias (task 0076 item 2).

# PFFFT for every FFT size that profits (task 0076 item 2, PC part)

Reused: `cpp/src/dsp/fft.*` and `fft_kernel_*.cpp` (the PFFFT wrapper of task 0074, unchanged for the sizes up to 4096), `cpp/third_party/pffft` (unchanged), the table layout and the sizes of `analysis/results/fft_board_0074/report.md`, `rx_bench fft` of task 0074 (extended, no new tool), `demod_bench --stages` and the stage timers of item 3, `analysis/demod_port_0075` (differential driver) and `cpp/tools/tie_rule.h`, the placement script of item 1 (`cpp/tools/board_placement.sh`, already used by `run_board_fft.sh`).

**Placement:** board run B, `analysis/results/pinned_0076/board_runB0076.log`, section `fft` (`cpp/tools/run_board_fft.sh`, `rx_bench fft`, 31 repetitions x 200 calls per size, median). Core 3, SCHED_FIFO 70, alone (no neighbour threads), kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1` (isolated 2-3), RT runtime 950 000 / 1 000 000 us, governor `performance`, 1296 MHz at start, after pass 1 and after pass 2 (no throttling). Temperature 27.7 degC at start, 38.7 after pass 1, 39.2 after pass 2; load average at start 0.09 / 0.83 / 1.12, at the end 1.77 / 1.43 / 1.31 (the file sync and the earlier sections of the same run). 2026-11-21 13:40:54 - 13:45:30. Two passes; within each pass four builds in the order NEON build with PFFFT, NEON build with the scalar radix-2 kernel (`--ref`), scalar build (`--simd none`) with PFFFT, scalar build with radix-2. **Product configuration: yes.** Build: the item-2 state (`FftBank`, PFFFT for 8192 .. 131 072 by `TRACK_RAMP_FFT_PFFFT_MASK`).

## 1. Survey (2a): every FFT of the receiver and the transmitter

All transforms are complex float32, forward unless said, N a power of two. "Kernel today" is the state after this task (before: the same, except the last row).

| # | Place (file, stage) | N | Calls | Kernel today |
|---|---|---|---|---|
| 1 | `rx/idle_gate.cpp` `IdleGate::statistic`, idle gate (stage 12) | 64 | 241 per gated hypothesis, at most 3 hypotheses per edge: up to 723 per edge; the idle chain has 12 / 27 / 31 edges/s | PFFFT through `Fft` |
| 2 | `rx/search.cpp` `rank_hypotheses`, hypothesis ranking (stage 3), zero-padded from 2048 | 2048 | 2 per edge | PFFFT through `Fft` |
| 3 | `rx/search.cpp` `coarse`, preamble correlation (stage 6), zero-padded from 64 | 128 | 481 per coarse map (one map per ranked hypothesis) | PFFFT through `Fft` |
| 4 | `rx/search.cpp` `fine` (stage 7), zero-padded from 64 | 1024 | 3 per cell | PFFFT through `Fft` |
| 5 | `rx/matched_filter.cpp` `MatchedFilter::run`, fast convolution of the demodulator (header front, payload matched filter): one forward and one inverse per block of 896 / 1792 / 1536 outputs | 1024 (8 sps = rate 0), 2048 (16 and 32 sps = rates 1, 2) | 2 per block, 613 blocks (1226 FFTs) for 7936 B QPSK 1/2 at rate 0 (the "payload matched filter" entries of `--stages`) | PFFFT through `Fft` |
| 6 | `rx/tracking.cpp` `PilotTracker::estimate_ramp`, ramp search, sizes 2^ceil(log2(8 (m-1))) for m pilots, small sizes | 32 .. 4096 | header: 14 pilots, N = 128 (header tracking, 2 entries per candidate); payload up to 512 pilots | PFFFT through `Fft` (eight instances per tracker) |
| 7 | the same, large sizes (payloads of more than 512 pilots): 7936 B QPSK 1/2 rate 0 about 4560 pilots, N = 65 536; 7936 B mode 10 about 860 pilots, N = 8192; 2048 B mode 0 about 1100 pilots, N = 16 384; the longest burst (9085 pilots at spacing 8), N = 131 072 | 8192 .. 131 072 | 13 in the clock grid (one per grid point, `grid ramp FFT`) + 1 payload tracking (`tracking ramp FFT`): 14 per candidate | **before: scalar radix-2 (`fft_transform_scalar`, tables `m_big`); now PFFFT through the new `FftBank` (per size switchable)** |
| 8 | `rx/refine.cpp`, fine timing and CFO | - | none: direct dot products | no FFT |
| 9 | `rx/decimator.cpp`, `fused_filter.cpp`, `blanker.cpp`, `rate_adapter.cpp`, `floor_tracker.cpp`, equaliser, demap, Viterbi | - | no FFT (polyphase / FIR / time domain) | no FFT |
| 10 | transmitter `tx/*` (mapper, pilots, RRC pulse shaping `pulse.cpp`, burst builder), `frame/*`, `fec/*` | - | none: the pulse is an FIR on the symbol grid, nothing in the TX path includes `dsp/fft.h` | no FFT |

Sizes below 16 (kernel limit of PFFFT) or not a power of two: none in the receiver or transmitter (the scalar kernel still serves 2, 4, 8 in `Fft`, used by tests only). A non-power-of-two PFFFT size (for example 3 x 2^k to lower the 65 536 of the ramp search to 49 152) would change the zero-padding length, hence the bin grid of the ramp search against Python: a behaviour change, not done.

Result of the survey: the only FFT on the scalar kernel was row 7 (the ramp search above 4096 points). The planning chat's callgrind finding is confirmed by the stage timers on the PC: the 13 ramp FFTs of the clock grid took 18.6 ms of 152 ms (7936 B QPSK 1/2, rate 0), plus 2.8 ms in the payload tracking.

## 2. Design of the large-size path (2c)

New class `FftBank` (`cpp/src/dsp/fft_bank.h/.cpp`, test `fft_bank.test.cpp`, 16 421 checks): the sizes 8192 .. 131 072 in one object, created in `PilotTracker::create()` for 8192 .. nfft_max (nfft_max from the pilot count as before; an empty bank up to 4096).

* One shared work array of 2 N_max floats for all sizes (a bank never runs two transforms at the same time, as `Fft`: one bank per thread), PFFFT setups per size (8 N bytes each, read-only). No staging array (the ramp spectrum is a `Buffer`, 64-byte aligned; a misaligned array is a programming error and aborts via `MODULE_ASSERT`).
* Everything is allocated in `create()`; `forward(n, data)` allocates nothing, works in place, scaling = `np.fft.fft`.
* **Choice per size:** `TRACK_RAMP_FFT_PFFFT_MASK` in `rx/tracking.h` (bit k = size 2^k; product value: all PFFFT). A cleared bit gives that size the scalar radix-2 kernel with its own tables (the old behaviour, kept in the bank), so the board result of 2b is applied by changing one constant, nothing else. `rx_bench fft --ref` times exactly the two alternatives.
* Why not one `Fft` per size: an `Fft` owns work (8 N bytes) + staging (8 N) + scalar tables (8 N) + PFFFT setup (8 N) = 32 N bytes; for 8192 .. 131 072 that is 8.1 MB per tracker where the bank needs 3.0 MB (and one `Fft` per size would have needed the two arrays 5 times). `Fft` itself is unchanged for the callers (new accessor `memory_bytes()` for the bench; `FFT_MAX_SIZE` of `Fft` stays 4096, the kernels accept up to `FFT_LARGE_MAX_SIZE` = 131 072).

### Memory

| Item | per tracker, nfft_max = 131 072 (9085 pilots) | per tracker, nfft_max = 65 536 (default 3 s demodulator) |
|---|---|---|
| PFFFT setups 8192 .. nfft_max (8 N each) | 1984 kB | 960 kB |
| shared work array (8 N_max) | 1024 kB | 512 kB |
| bank total | **3008 kB** | **1472 kB** |
| the scalar tables it replaces (4 N twiddles + 4 N bit reversal) | 1984 kB | 960 kB |
| **change per tracker** | **+1024 kB** | **+512 kB** |

The demodulator has two trackers (`Demodulator::m_tracker`, and the one inside `ClockGrid`), so the change is +2.0 MB (longest burst) or +1.0 MB (default 3 s configuration; `Demodulator::memory_bytes()` of `create(680664 samples)`: 11.70 MB before, 12.75 MB after; the test limit is 16 MB). Total bank memory of the two trackers: 6.0 MB / 2.9 MB. The setups could be shared between the two trackers (read-only) and saved (-1.0 MB / -2.0 MB); not done (one object per thread, simple ownership); the Demodulator is one thread, so this is possible later if the arena is tight. The estimate in `demodulator.cpp` got the work arrays added (the PFFFT setups have the size of the old tables).

Cache (A7 L2 = 512 kB; the arrays of one transform are data 8 N + work 8 N + setup/twiddles up to 8 N): N = 8192 192 kB (fits), 16 384 384 kB (borderline), 32 768 768 kB, 65 536 1.5 MB, 131 072 3 MB (exceed L2: the board decides, section 5). On the PC (larger caches) PFFFT wins 2.9 to 4.1 times at every size, but the PC does not answer the question for the A7.

### Magnitude loop: |X| against |X|^2

Implemented. The old loop called `hypot` for each of up to 131 072 bins; the new loop compares `re^2 + im^2` in double (float32 inputs, exact products, one rounding of the sum) and takes `hypot` only for the winner, the runner-up and the two parabola neighbours. This was a clear gain on the PC: `grid ramp magnitude` + `tracking ramp magnitude` 11.55 ms -> 1.59 ms (7936 B QPSK 1/2, rate 0), 7.6 % -> 1.2 % of the call. It is a float32-tie matter (two bins whose squares differ by less than one double rounding could order differently from `hypot`): the `ramp_argmax` tie kind of `tie_rule.h` counts it. Result in section 4: 0 ramp ties in all runs.

## 3. fft_bench (2b): `rx_bench fft`

Extended (no new tool): default sizes 32, 64, 128, 256, 512, 1024, 2048, 4096, 8192, 16 384, 32 768, 65 536, 131 072 (every N of the survey), scalar radix-2 (`--ref`) against PFFFT, median of the repetitions, one memory line per size (data array, kernel memory as a stand-alone instance, bytes owned by the `Fft` / `FftBank` object), `path` and `kernel_bytes` in the RESULT line; the number of calls per repetition shrinks above 2048 points; the bank transforms in place, so the input is copied before each call and the time of that copy, measured alone, is subtracted. `cpp/tools/run_board_fft.sh` needed no change besides its header comment (it calls `rx_bench fft` with the default sizes in both builds, scalar and PFFFT, pinned to core 3 by `board_placement.sh`); the coarse batch 481 x 128 stays.

PC result (x86-64, PFFFT-SSE, release, one core, 21 repetitions; microseconds per forward transform; the PC is NOT the decision for the A7):

| N | scalar radix-2 | PFFFT | scalar / PFFFT |
|---|---|---|---|
| 32 | 0.30 | 0.07 | 4.1x |
| 64 | 0.54 | 0.17 | 3.2x |
| 128 | 1.28 | 0.34 | 3.8x |
| 256 | 2.60 | 0.68 | 3.8x |
| 512 | 5.05 | 1.36 | 3.7x |
| 1024 | 11.43 | 2.77 | 4.1x |
| 2048 | 22.97 | 7.00 | 3.3x |
| 4096 | 54.21 | 16.67 | 3.3x |
| 8192 | 117.63 | 37.49 | 3.1x |
| 16 384 | 273.85 | 81.42 | 3.4x |
| 32 768 | 603.51 | 205.32 | 2.9x |
| 65 536 | 1439.63 | 418.63 | 3.4x |
| 131 072 | 3216.98 | 917.91 | 3.5x |
| coarse batch 481 x 128 (ms) | 0.575 | 0.156 | 3.7x |

Board command (do not run before the baseline measurement has finished; PC part only here):
`bash cpp/build.sh cross --simd neon --build-dir $PWD/cpp/build-board76` and `bash cpp/build.sh cross --simd none --build-dir $PWD/cpp/build-board76`, copy both `bin` directories (`armhf-neon/bin`, `armhf-none/bin`) with `tools/nano-board/nano-sync-up`, then `tools/nano-board/nano-run fft0076 bash cpp/tools/run_board_fft.sh <neon bin dir> <none bin dir> 31` (pinned: core 3, SCHED_FIFO 70, two passes, A/B/B/A). Large sizes take a few seconds each on the A7 (scalar 131 072: about 100 ms per call).

## 4. Acceptance on the PC (2d)

Builds (all with `-Werror`, ASan + UBSan where debug): `bash cpp/build.sh test` (own `--build-dir cpp/build-fft0076`, 47 test programs, 0 failed), `--simd none` (47, 0 failed), `cross-test` (armhf NEON under qemu, 47, 0 failed), release build and the timing variant `--define MODULE_STAGE_TIMING` (stage timers around the ramp FFT and the magnitude loop work; `demod_bench --stages` runs).

Accuracy against the bounds of review package 0075 sections 6-7 (vector tests, `tracking.test` / `clock_grid.test`):

| Quantity | bound | before (0075) | after vext / none / armhf |
|---|---|---|---|
| tracking `rho` | 1e-5 | 6.4e-6 (one figure for all builds) | 5.21e-6 / 4.39e-6 / 6.42e-6 |
| tracking gain (relative to |g|) | 1e-5 | 1.3e-7 | 1.33e-7 / 7.15e-8 / 1.33e-7 |
| tie kinds ramp_argmax, global_argmax, static_local | - | 0 | 0 / 0 / 0 |
| tie kind half_window (bisected, 1e-8 from the 1.1x boundary) | - | 6 / 9 / 8 | 6 / 9 / 8 |
| clock grid costs, relative | 1e-5 | 1.7e-6 | 1.71e-6 (all three builds) |
| clock grid ppm against the Python costs | 0.05 | 3.2e-4 | 3.200e-4 |

(The 0075 numbers are those of the review package; the armhf `rho` is the same figure as before to the digit shown.) The `rho` vectors exercise the large sizes (the big cases are rebuilt from xorshift parameters), so the PFFFT path is covered by them.

Differential driver against Python (`analysis.demod_port_0075`, this machine, 2 jobs):

| Run | Result | Ties (all kinds) | worst clock_cost_rel | worst sfo_ppm |
|---|---|---|---|---|
| `--cases 2000` | PASS, 0 failures (2040 candidate groups, 1528 payload decodes) | 0 (ramp_argmax 0) | 9.08e-5 | 0.0040 |
| `--large --cases 300` (4000 .. 7936 B, rates 0 and 1) | PASS, 0 failures (297 groups) | 0 (ramp_argmax 0) | 7.011e-4 | 0.000275 |
| `--large --cases 300`, baseline binary (source before this task) | PASS | 0 | 7.011e-4 | 0.000275 |

The `--large` figures equal the baseline binary on the same cases to the digit shown (clock_cost_rel 7.01066e-4 before, 7.01124e-4 after; pay_sinr_db 5.70e-6 / 5.69e-6): the 7e-4 maximum of the clock costs is an existing property of the float32 chain of the Python comparison, not a new effect. No new tie kind appeared, so nothing needed a hand check. The 0075 baseline of 54 classified ties belongs to the sim-box run of 10^6 cases; its comparison with the new run is the overnight run:

`python3 -m analysis.demod_port_0075 --cases 100000 --jobs 54 --build-dir /work/demod0076_build --out <dir>` and `... --large --cases 20000 ...` on the sim-box as in `docs/sim-box-procedure.md` (not started here); ASan + UBSan 20 000 cases with `--binary <asan build>/demod_port_check` as in 0075 item 3d.

Native timing of `demod_bench` (PC, release, core 2, 7 repetitions, median ms of one `Demodulator::demodulate`; baseline measured twice and the new build twice, in the order base / new / base / new):

| bytes | rate | mode | before (2 runs) | after (2 runs) | change |
|---|---|---|---|---|---|
| 7936 | 0 | 0 | 158.7 / 154.2 | 127.9 / 127.9 | -17 % |
| 7936 | 0 | 10 | 32.1 / 32.2 | 29.6 / 29.7 | -8 % |
| 7936 | 2 | 0 | 172.4 / 172.3 | 147.1 / 148.4 | -14 % |
| 7936 | 2 | 10 | 35.8 / 35.9 | 33.7 / 33.1 | -7 % |
| 2048 | 0 | 0 | 39.0 / 39.0 | 33.4 / 33.4 | -14 % |
| 2048 | 0 | 10 | 9.5 / 9.5 | 9.2 / 9.4 | -2 % |
| 2048 | 2 | 0 | 43.9 / 43.8 | 38.8 / 38.4 | -12 % |
| 2048 | 2 | 10 | 10.4 / 10.4 | 10.2 / 10.0 | -3 % |

Every burst decodes in both builds. (The PC is shared with other work: the runs agree to 1 %, the best-of-7 minima say the same.)

Stage split (`--stages`, timing builds, same cells; ms and share of the call) for the ramp search:

| bytes / rate / mode | call before -> after | ramp FFT (grid + tracking) before | after | ramp magnitude before | after |
|---|---|---|---|---|---|
| 7936 / 0 / 0 | 152.5 -> 129.1 | 21.4 ms (14.1 %) | 6.6 ms (5.1 %) | 11.6 ms (7.6 %) | 1.6 ms (1.2 %) |
| 7936 / 0 / 10 | 32.2 -> 29.9 | 1.8 (5.6 %) | 0.6 (2.0 %) | 1.4 (4.5 %) | 0.2 (0.7 %) |
| 7936 / 2 / 0 | 172.6 -> 148.9 | 21.4 (12.4 %) | 6.7 (4.5 %) | 11.3 (6.5 %) | 1.6 (1.1 %) |
| 7936 / 2 / 10 | 35.8 -> 33.5 | 1.8 (4.9 %) | 0.6 (1.8 %) | 1.5 (4.1 %) | 0.2 (0.6 %) |
| 2048 / 0 / 0 | 38.9 -> 33.6 | 4.3 (10.9 %) | 1.2 (3.7 %) | 2.9 (7.4 %) | 0.4 (1.2 %) |
| 2048 / 2 / 0 | 43.7 -> 39.8 | 4.1 (9.4 %) | 1.3 (3.2 %) | 2.8 (6.4 %) | 0.4 (1.1 %) |
| 2048 / 0 / 10 | 9.5 -> 9.2 | 0.1 (1.1 %) | 0.1 (1.1 %) | 0.4 (4.0 %) | 0.05 (0.6 %) |
| 2048 / 2 / 10 | 10.5 -> 10.1 | 0.1 (0.9 %) | 0.1 (1.0 %) | 0.4 (3.5 %) | 0.05 (0.5 %) |

PC conclusion: the ramp search (FFT plus magnitude loop) was 21.6 % of the decode of the longest burst at rate 0 (18.9 % at rate 2; the FFT alone 14.1 % / 12.4 %, the planning chat had 19 % for it) and is now 6.4 % / 5.6 %; the decode time of the long QPSK 1/2 bursts drops by 14 to 17 % on the PC; the short bursts of mode 10 gain 2 to 8 %. Goodput: 0 on air; the effect on the decode time is the table above (the board numbers replace it after the pinned run).

## 5. Choice per size on the board (measured, pinned)

Microseconds per forward transform, median of 31 repetitions, pass 1 / pass 2. "radix-2" is the scalar radix-2 kernel (`--ref`), the old behaviour of the tracker above 4096 points; it is the same code in both builds and is shown as the range of its four runs (two builds x two passes). Speed-up = radix-2 range divided by the PFFFT range (smallest to largest ratio over the runs).

| N | radix-2 (us, A7) | PFFFT NEON build (us) | PFFFT scalar build (us) | radix-2 / PFFFT NEON | radix-2 / PFFFT scalar | decision (`TRACK_RAMP_FFT_PFFFT_MASK` bit) |
|---|---|---|---|---|---|---|
| 8192 | 1881 - 1917 | 725 / 720 | 839 / 847 | 2.59 - 2.66 | 2.22 - 2.28 | PFFFT (bit kept) |
| 16 384 | 4549 - 4684 | 2154 / 2268 | 2300 / 2563 (pass difference 10.3 %) | 2.01 - 2.17 | 1.77 - 2.04 | PFFFT (bit kept) |
| 32 768 | 12 278 - 13 284 | 8565 / 8764 | 8931 / 8974 | 1.40 - 1.55 | 1.37 - 1.49 | PFFFT (bit kept) |
| 65 536 | 37 764 - 38 992 | 27 072 / 26 996 | 23 801 / 23 889 | 1.39 - 1.44 | 1.58 - 1.64 | PFFFT (bit kept) |
| 131 072 | 130 127 - 131 596 | 69 344 / 69 335 | 62 259 / 61 648 | 1.88 - 1.90 | 2.09 - 2.13 | PFFFT (bit kept) |

Sizes up to 4096 (through `Fft`, for the record): PFFFT NEON 1024 59.7 / 60.4 us, 2048 140.9 / 141.4, 4096 329.5 / 327.8 against radix-2 164.3, 365.4 / 362.4, 821.6 / 825.6 (2.5 - 2.8 times); the coarse batch 481 x 128: radix-2 7.455 ms, PFFFT NEON 2.819 ms, PFFFT scalar 3.165 ms.

**Result: PFFFT is faster than the scalar radix-2 kernel at every size 8192 .. 131 072, in the NEON build (1.40 - 2.66 times) and in the scalar build (1.37 - 2.28 times), in both passes. No bit of `TRACK_RAMP_FFT_PFFFT_MASK` was cleared; the constant stays `FftBank::ALL_PFFFT`.** (So `cpp/build.sh test --build-dir cpp/build-mask0076` and the extra cross-test were not needed: nothing changed in the source.)

### Cache behaviour against the L2 of 512 kB (measured)

The working set of one transform is data 8 N + work 8 N + setup 8 N bytes (section 2): 192 kB at 8192, 384 kB at 16 384, 768 kB at 32 768, 1.5 MB at 65 536, 3 MB at 131 072. Time per point (us / N, pass 1) shows where the arrays leave the cache; a pure N log N law would grow it by 1.08 (8192 -> 16 384) and 1.07 (16 384 -> 32 768):

| N | PFFFT NEON us / point | Mflop/s (log) | PFFFT scalar us / point | radix-2 us / point | radix-2 Mflop/s |
|---|---|---|---|---|---|
| 4096 | 0.080 | 746 | 0.085 | 0.200 | 299 |
| 8192 | 0.089 | 734 | 0.102 | 0.230 | 282 |
| 16 384 | 0.132 | 532 | 0.140 | 0.286 | 250 |
| 32 768 | 0.261 | 287 | 0.273 | 0.396 | 197 |
| 65 536 | 0.413 | 194 | 0.363 | 0.589 | 139 |
| 131 072 | 0.529 | 161 | 0.475 | 0.999 | 85 |

* PFFFT NEON loses 28 % of its Mflop/s between 8192 and 16 384 (the 384 kB working set is below the 512 kB L2 on paper; the log does not say why the rate already drops there), 46 % between 16 384 and 32 768 (768 kB, past the L2), and reaches 22 % of its 8192 rate at 131 072. The radix-2 kernel degrades in the same places (282 -> 85 Mflop/s), so the PFFFT advantage shrinks from 2.6 at 8192 to 1.4 at 32 768 - 65 536 and then grows again to 1.9 at 131 072 (radix-2 falls faster there).
* The 65 536-point FFT of the default 3 s burst is the case the owner's question named: it takes 27.0 ms (PFFFT NEON) against 37.8 - 39.0 ms (radix-2) on the A7 (PC: 0.42 ms against 1.44 ms, section 3); its working set (1.5 MB) is three times the L2.
* **Observation not acted on:** at 65 536 and 131 072 the **scalar-build PFFFT is 11 - 14 % faster than the NEON-build PFFFT** (23.8 vs 27.0 ms and 62.3 vs 69.3 ms, both passes; at 8192 - 32 768 NEON is 3 - 15 % faster). The mask chooses only between PFFFT and radix-2, so this does not touch the decision above; the cause is not in the log (memory-bound sizes), and nothing was changed.

### Memory (as measured by the `memory` lines of the log)

`FftBank` of 8192 .. N owns, as predicted in section 2: 128 kB (N = 8192), 320 kB (16 384), 704 kB (32 768), 1472 kB (65 536, the default 3 s demodulator), 3008 kB (131 072); the radix-2 bank owns 64 / 192 / 448 / 960 / 1984 kB. The change per tracker is therefore +512 kB (65 536) and +1024 kB (131 072), as in the memory table of section 2; the PFFFT kernel alone (setup + work) is 128 kB .. 2048 kB for a stand-alone instance.

### Checks of the log

No `#warning` line, governor `performance`, 1296 MHz at all three readings. One pass difference above 10 %: PFFFT scalar build at 16 384 (2300 against 2563 us, 10.3 %); every other size / build cell, coarse batch included, is within 5 % between the passes. It does not touch the decision (radix-2 is 4549 - 4684 us there).

Goodput: 0 kbit/s (measurement).
