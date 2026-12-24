# Idle chain on the board: core fractions, scalar and NEON (task 0074 items 4d, 4e)

Written for: the project owner and Matthias.
Reused: `cpp/tools/idle_bench.cpp` (chain per module, extended: blanker stage, two synthetic inputs, `kernels` and `scan` modes), `cpp/tools/run_board_idle.sh`, `tools/make_idle_noise.py` (recorded noise at 226.4 kS/s), `tools/nano-board/` helpers, `cpp/build.sh cross` (neon and none), PFFFT (NEON in the neon build), the 0073 figures (`analysis/results/rx_board_0073/report.md`), `docs/cpp-port/idle-load-0054.md` section 1 (61 searches per second), the NEON style of `cpp/src/fec/viterbi_kernel_neon.cpp`.

## Result in six lines
1. **Gate B, NEON build, the whole idle chain including the blanker: 0.178 core (12 edges/s), 0.237 (27 edges/s), 0.235 (recorded noise, 23 edges/s): all below the 0.25 criterion**, margins 0.07 / 0.013 / 0.015. Gate D: 0.189 / 0.304 / 0.249 (the 27 edges/s case misses, the recorded noise is on the line).
2. Scalar build, gate B: 0.251 / 0.317 / 0.315 (misses); ungated 0.399 / 0.638 / 0.569 (0073 without blanker: 0.416, same order).
3. **Two NEON kernels kept, three dropped or not written** (rule below): the decimating FIR (`idle_fir`, fused filter and gate matched filter) and the blanker block power. Gate row and max-norm were written, measured and deleted; the window sums have no NEON variant.
4. Searches per second with the gate: 61 (study, no gate) -> 0 (B) and 1 (D) on the 12-edge input, 0 and 5 on the 27-edge input, 1.4 (B) and 2.6 (D) on the recorded noise, against 12 / 27 / 23 without the gate (coarse maps 30 / 65 / 55 per second without gate; 0 / 0 / 3.7 with B).
5. The biggest single line is the **blanker (0.088 core NEON, 0.134 scalar)**, of which only 0.043 is the kernel: the other 0.045 (mixing, medians, floor, delay line) is scalar and was not touched.
6. Nothing is transmitted, no goodput effect. No threshold, gate level, fused filter or Python receiver was changed. Native (vext) builds keep the scalar kernels.

## Board conditions
Board `nanopineo` (H3), governor `performance`, **1296 MHz before and after every pass (no throttling, nothing discarded for temperature)**; no station or radio process, nothing else on the board (root `htop` from the owner's session only). Temperature: start 32.7 - 32.9 degC (31.6 for the repeat), after pass 1 42.7 - 46.6, after pass 2 43.7 - 46.6 degC. Load average at start (1 min): NEON 0.03, scalar 0.11, NEON-scalar-kernels repeat 0.07 (the idle check of the script is below 0.3). Each build: two passes, 15 repetitions per input and gate after one warm-up, median per module and per pass total; the tables give the mean of the two passes (the passes differ by less than 0.5 %). One run of the NEON build with scalar kernels started at load 0.33 (the previous run's tail): flagged by the script, **not used, repeated** (the log stays: `board_idle0074_all.log`, third section); the very first scalar run (load 0.33 at start, my own ssh traffic) is kept as `board_idle0074_scalar_run1.log` and agrees with the valid scalar run to 0.2 %. Logs: `board_idle0074_all.log` (NEON build, scalar build, kernel micro-benchmark), `board_idle0074_neon_scalarkernels.log` (repeat, valid), `board_kernels0074a.log` (micro-benchmark with the gate-row and max-norm NEON variants, before they were deleted).

Builds: `cpp/build.sh cross --simd neon` and `--simd none`, `-O3 -mcpu=cortex-a7 -mfpu=neon-vfpv4`, build dir `cpp/build-board`. "scalar" = the none build (PFFFT scalar, scalar kernels), "NEON build, scalar kernels" = the neon build as committed before this work (PFFFT NEON, scalar idle and blanker kernels), "NEON build, NEON kernels" = the same with the kept NEON kernels. (The neon build's scalar FIR is 9 % slower than the none build's, 59 against 54 ms per second: code placement, not looked at further.)

Inputs: synthetic xorshift noise, 1 s: seed index 183 gives **12 power edges per second** through the fused filter (as the 12 of 0073; found with `idle_bench scan --seeds 200`: the seeds give 12 .. 31 edges per second, mean 21; the 12 is a tail seed, chosen to match the task), the seed of `rx_bench` (index 0) gives **27**; recorded noise: `tools/make_idle_noise.py` (the five noise excerpts of `tests/data/excerpts`, 3.51 s at 226.4 kS/s, copied as `*.iq32` because `nano-sync-up` skips `*.cf32`), **23.1 edges per second**. The blanker runs on the input in blocks of 4096 and its output is timed and dropped; the fused filter reads the unblanked input (so the edge counts are the 0073 ones).

## Core fractions per module
(fraction of one A7 core = ms of CPU per second of input / 1000; criterion 0.25)

**Synthetic noise, 12 power edges per second (seed index 183)** (core fraction of one A7 core; mean of two passes)

| module | scalar off | scalar B | scalar D | NEON build, scalar kernels off | NEON build, scalar kernels B | NEON build, scalar kernels D | NEON build, NEON kernels off | NEON build, NEON kernels B | NEON build, NEON kernels D |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| blanker | 0.134 | 0.134 | 0.134 | 0.135 | 0.134 | 0.134 | 0.088 | 0.088 | 0.088 |
| fused filter | 0.054 | 0.054 | 0.054 | 0.059 | 0.059 | 0.059 | 0.032 | 0.032 | 0.032 |
| power edges | 0.007 | 0.007 | 0.007 | 0.007 | 0.007 | 0.007 | 0.007 | 0.007 | 0.007 |
| ranking | 0.010 | 0.010 | 0.010 | 0.011 | 0.010 | 0.010 | 0.010 | 0.010 | 0.010 |
| gate | 0.000 | 0.046 | 0.046 | 0.000 | 0.046 | 0.046 | 0.000 | 0.041 | 0.041 |
| search on passing edges | 0.194 | 0.000 | 0.012 | 0.189 | 0.000 | 0.012 | 0.176 | 0.000 | 0.011 |
| merge | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| **total** | **0.399** | **0.251** | **0.264** | **0.403** | **0.256** | **0.268** | **0.313** | **0.178** | **0.189** |

**Synthetic noise, 27 power edges per second (rx_bench seed)** (core fraction of one A7 core; mean of two passes)

| module | scalar off | scalar B | scalar D | NEON build, scalar kernels off | NEON build, scalar kernels B | NEON build, scalar kernels D | NEON build, NEON kernels off | NEON build, NEON kernels B | NEON build, NEON kernels D |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| blanker | 0.134 | 0.134 | 0.135 | 0.134 | 0.134 | 0.134 | 0.088 | 0.088 | 0.088 |
| fused filter | 0.054 | 0.054 | 0.054 | 0.059 | 0.059 | 0.059 | 0.032 | 0.032 | 0.032 |
| power edges | 0.007 | 0.007 | 0.007 | 0.007 | 0.007 | 0.007 | 0.007 | 0.007 | 0.007 |
| ranking | 0.023 | 0.022 | 0.022 | 0.022 | 0.022 | 0.022 | 0.022 | 0.022 | 0.022 |
| gate | 0.000 | 0.100 | 0.100 | 0.000 | 0.100 | 0.100 | 0.000 | 0.088 | 0.088 |
| search on passing edges | 0.420 | 0.000 | 0.073 | 0.400 | 0.000 | 0.070 | 0.379 | 0.000 | 0.066 |
| merge | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| **total** | **0.638** | **0.317** | **0.391** | **0.623** | **0.322** | **0.393** | **0.529** | **0.237** | **0.304** |

**Recorded RTL-SDR noise, 3.51 s, 23.1 power edges per second** (core fraction of one A7 core; mean of two passes)

| module | scalar off | scalar B | scalar D | NEON build, scalar kernels off | NEON build, scalar kernels B | NEON build, scalar kernels D | NEON build, NEON kernels off | NEON build, NEON kernels B | NEON build, NEON kernels D |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| blanker | 0.134 | 0.134 | 0.134 | 0.134 | 0.134 | 0.134 | 0.088 | 0.088 | 0.088 |
| fused filter | 0.054 | 0.054 | 0.054 | 0.059 | 0.059 | 0.059 | 0.032 | 0.032 | 0.032 |
| power edges | 0.008 | 0.008 | 0.008 | 0.008 | 0.008 | 0.008 | 0.008 | 0.008 | 0.008 |
| ranking | 0.019 | 0.019 | 0.018 | 0.019 | 0.018 | 0.018 | 0.019 | 0.018 | 0.018 |
| gate | 0.000 | 0.083 | 0.083 | 0.000 | 0.083 | 0.083 | 0.000 | 0.073 | 0.073 |
| search on passing edges | 0.355 | 0.017 | 0.033 | 0.340 | 0.017 | 0.032 | 0.321 | 0.016 | 0.030 |
| merge | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| **total** | **0.569** | **0.315** | **0.331** | **0.560** | **0.319** | **0.334** | **0.468** | **0.235** | **0.249** |

Searches per second (edges that pass the gate and get the full search; coarse maps in brackets):

| input | edges/s | gate off | gate B | gate D |
|---|---:|---:|---:|---:|
| Synthetic noise, 12 power edges per second (seed index 183) | 12.0 | 12.00 (30.0) | 0.00 (0.0) | 1.00 (2.0) |
| Synthetic noise, 27 power edges per second (rx_bench seed) | 27.0 | 27.00 (65.0) | 0.00 (0.0) | 5.00 (12.0) |
| Recorded RTL-SDR noise, 3.51 s | 23.1 | 23.06 (54.9) | 1.42 (3.7) | 2.56 (6.3) |

(0.000 for the merge: 5 microseconds per second.) The search column is the full coherent search of the edges that pass the gate (gate off: of every edge).

## NEON kernels: rule, numbers, decisions
**Rule:** a NEON kernel stays only if the board number of its stage improves by more than 10 %; scalar stays the reference; float kernels within 1e-5 of the output RMS of the scalar kernel (unit tests, qemu in cross-test); no `-ffast-math`. Stage = the module of the chain table that the kernel dominates; for the three small kernels of the gate (row, max-norm) the micro-benchmark per call decides, and the share in the gate stage is calculated.

| kernel | micro-benchmark per call, scalar -> NEON (board) | stage number, scalar kernels -> NEON | decision |
|---|---|---|---|
| `idle_fir`, 125 taps, step 4 (fused filter) | 907 -> 508 us per 1024 outputs (0.56) | fused filter stage 0.059 -> 0.032 (-46 %) | **kept** (`idle_kernel_neon.cpp`) |
| `idle_fir`, 129 taps, step 4 (gate matched filter) | 335 -> 189 us per 367 outputs (0.56) | gate stage 0.046 -> 0.041, 0.100 -> 0.088, 0.083 -> 0.073 (-12 %, this kernel alone) | kept (same function) |
| `blanker_block_power` (65 taps, 9-sample blocks) | 393 -> 191 us per 112 blocks (0.485) | blanker stage 0.134 -> 0.088 (-34 %, kernel 0.088 -> 0.043 of it) | **kept** (`blanker_kernel_neon.cpp`) |
| `idle_gate_row` (64 points, stride 2) | 1.01 -> 1.17 us (**slower**, 1.15) | n/a | **deleted again** (written, measured in `board_kernels0074a.log`) |
| `idle_max_norm` (64) | 0.91 -> 0.77 us (0.85) | about 3 % of the gate stage (per position: row 1.0 + FFT 2.5 + max-norm 0.9 us) | **deleted again** (below 10 %) |
| `idle_window_sums` (double running sums) | not written | power-edge stage 0.007, of which the sums 0.0023 | no NEON variant: the sums are double (A7 NEON has no double), the whole stage is below 1 % of a core |

Why the FIR gains only a factor 1.8: 508 us for 1024 x 125 complex MACs is 2.6 cycles per float MAC at 1296 MHz; the A7 NEON float multiply-accumulate is slow (the same limit that gave PFFFT NEON only 5-12 % over its scalar code, `analysis/results/fft_board_0074/report.md`). The kernel: 8 outputs at a time, one q register per output (even taps in lanes 0-1, odd taps in lanes 2-3, one 128-bit load of two consecutive samples), no fold of the symmetric taps (the fold needs an extra add per pair and the A7 does adds as slowly as multiply-adds). The blanker kernel works on the 65 taps without the fold and shares the loads between four register pairs of outputs.

Tests: new unit tests `test_neon_fir_edge_sizes` (tap counts 1 .. 256, counts around the 8-output block, steps 1 and 4, 1e-5 of output RMS) in `idle_kernel.test.cpp` and `test_neon_block_power` (1, 2, 3, 112 blocks, with pulses) in `blanker.test.cpp`, both only in builds with `MODEM_HAVE_NEON`. `bash cpp/build.sh cross-test --build-dir cpp/build-board`: **36 test programs, 0 failed**, including all vector programs (`run_vectors: 15988 checks, 0 failed`: the blanker, rx_idle and rx_search vectors with the NEON kernels, so the integer decisions are unchanged on the stored cases). Native `cpp/build.sh test` (vext, ASan + UBSan): 36 programs, 0 failed (the vext select files still use the scalar kernels). The long differential run of item 5 (10^5 cases) has not been repeated with the NEON kernels; it is the place where a float32 tie between scalar and NEON would show, and ties are counted there.

## Against the criteria
* **0.25 criterion (idle search, one A7 core):** gate B with the NEON kernels is inside on all three inputs, including the blanker (0.178 / 0.237 / 0.235). The worst case has 0.013 core of margin; at 12 edges per second the margin is 0.07. The scalar build misses with gate B (0.251 / 0.317 / 0.315), so the NEON FIR and blanker kernels are what makes the criterion; gate D misses at 27 edges per second (0.304) and sits at 0.249 on the recorded noise.
* **A1 (0.426 core total, task 0062; idle part 0.146 + resampler 0.033):** the idle chain without the blanker, gate B, NEON: 0.090 / 0.149 / 0.147 core, the same size as the 0.146 idle part measured in the spike; the blanker (0.088) and the rate adapter (0.033) are added on top in the final receiver, so the A1 total is not re-measured here (needs the traffic receiver, not the idle chain).
* **0073 ungated figure 0.416** (decimator + edges + search of every edge, no blanker, 12 edges/s): now 0.399 scalar with the blanker (0.265 without it) and 0.313 with the NEON kernels and the blanker (0.225 without it); the gate takes it to 0.178 (0.090 without the blanker).
* **Searches per second:** 61 coarse searches per second without gate in the study (`idle-load-0054.md`, 27-edge noise gives 65 coarse maps in our run); with gate B 0 / 0 / 1.4 full searches per second (coarse maps 0 / 0 / 3.7) on the 12-edge input, the 27-edge input and the recorded noise, with gate D 1 / 5 / 2.6 (coarse maps 2 / 12 / 6.3), against 12 / 27 / 23 full searches (30 / 65 / 55 coarse maps) without. The 0.9 per second of the study for gate B is of the same size as the 1.4 on the recorded noise.

## If the total must come down further (D at 27 edges per second: 0.304, margin needed 0.054; B worst case 0.237)
Numbers are from the NEON-kernel column (27 edges per second: blanker 0.088, filter 0.032, edges 0.007, ranking 0.022, gate 0.088, searches 0.066 with D).
1. **More NEON, blanker rest (no decision involved):** 0.045 of the blanker is scalar (mixing, medians, floor, delay line); halving it gives 0.022, enough alone only for the recorded-noise D case (0.249 -> 0.227).
2. **More NEON, FIR:** the fused filter (0.032) and the gate FIR (about 0.012) would need another factor 2 to save 0.022; the A7 NEON limit makes that unlikely without a different algorithm (polyphase with fewer taps is the fused filter's definition: not touched).
3. **An earlier / cheaper gate (owner's decision, not changed here):** the gate costs 3.3 ms per edge at 27 edges per second, 0.088 core; about half of it is the 64-point FFT of 241 positions x up to 3 hypotheses (2.5 us each). Gate on the best hypothesis only (study variant `gateC`) cuts the gate stage to about one third: about -0.059 at 27 edges per second, which brings D to 0.245 and B to 0.178. This changes the gate definition.
4. **A cheaper edge stage (owner's decision):** the number of edges per second drives ranking and gate (0.110 of the 0.237 at 27 edges); at the 12 edges per second of 0073 the B total is 0.178. A coarser edge ratio (study `edge1.20`) is a threshold change; the recorded noise gives 23 edges per second, so the realistic input is closer to 27 than to 12.
5. **Gate B instead of D** is already the default of the idle stage (`IDLE_GATE_THRESHOLD_B`); D (fallback) costs +0.011 (12 edges), +0.067 (27 edges) and +0.014 (recorded) core through its 1 to 5 additional full searches per second (13 ms each).

## Files
New or changed (nothing added to git, nothing committed): `cpp/src/rx/idle_kernel_neon.cpp`, `cpp/src/rx/blanker_kernel_neon.cpp` (new); `cpp/src/rx/idle_kernel.h`, `cpp/src/rx/blanker_kernel.h`, `cpp/src/rx/idle_select_neon.cpp`, `cpp/src/rx/blanker_select_neon.cpp`, `cpp/src/rx/idle_kernel.test.cpp`, `cpp/src/rx/blanker.test.cpp`, `cpp/tools/idle_bench.cpp`, `cpp/tools/run_board_idle.sh`; results and logs in `analysis/results/idle_board_0074/`.
