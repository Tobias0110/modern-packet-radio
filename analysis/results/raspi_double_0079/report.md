Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
Written for: the project owner, Matthias and the planning chat (task 0079 item 2).

**Batch decode, test configuration: goodput numbers are modelled, not an accepted goodput. Nothing was built or changed in the receiver.**

# Double precision in the decoder on the Raspberry Pi 4: how much time it takes, what GCC already vectorises, what vectorising could give

Reused: the 0078 NEON binary (`cpp/build-pi78/aarch64-neon/bin/demod_bench`, sha1 14098e8f..., the binary of `analysis/results/raspi_0078/`), the stage timers of `analysis/results/raspi_0078/report.md` section 2, the Pi NEON candidate profile of `analysis/decode_model_pi_0079.py` (item 4) and the goodput method of task 0077 (`analysis/a1_worker_0077.py`: `scaled_profile`, `goodput_job`, 4000 exchanges, conservative and protocol columns). New: `cpp/tools/run_board_perf.sh` (board run), `analysis/perf_class_0079.py` (instruction classes from perf samples and the disassembly), `analysis/raspi_double_0079.py` (tables, bound, goodput), `vectorize_gcc.md` (GCC's vectoriser report).

**Placement:** `demod_bench` on core 3, SCHED_FIFO 70, alone on its core; the perf tool on core 2, SCHED_OTHER; kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1`, isolated 2-3, RT runtime 950 000 / 1 000 000 us; governor performance, 1 500 000 kHz at every reading, 38.5 -> 42.4 degC, `get_throttled` 0x0 at start and end; product configuration: yes (`board_perf0079.log`, 2026-11-27 10:57 - 10:59).

## Facts

1. **Method (2a).** `perf` is installed on the Pi (`linux-perf`); `kernel.perf_event_paranoid` = 2 allows counting and flat sampling of our own user-space process, so **no package or sysctl was needed from the owner.** Call-graph sampling (`--call-graph dwarf` / `fp`) is refused at paranoid 2; it would need `kernel.perf_event_paranoid=1` set by the owner (optional, only for a cleaner grid / payload split of the shared functions, see the grid section). Per cell: (i) exact counts per `demodulate()` of the A72 events (perf stat; (41 runs - 1 run) / 40 removes the burst generation of the bench); (ii) `perf record -e cycles:u` and `-e instructions:u`, every sampled instruction address classified from the AArch64 disassembly of the same binary: **scalar double FP** (FP instruction with a `d` register), **scalar single FP** (`s` registers only), **NEON** (vector registers `v.4s`, `v.2d`, ...), **loads and stores** (all `ld*` / `st*`, also of FP and NEON registers), **other** (integer, branches, moves).
2. **Cells:** 7936 B QPSK 1/2 (mode 0, rate 0) 250.9 ms per decode (counted cycles at 1.5 GHz; 0078: 255.6 ms), 7936 B 64-QAM 5/6 (mode 10, rate 0) 56.6 ms (0078: 56.9), 512 B QPSK 1/2 19.1 ms (0078: 19.2).
3. **Class shares (samples, cycles / instructions):**

| class | 7936 B QPSK 1/2 | 7936 B 64-QAM 5/6 | 512 B QPSK 1/2 |
|---|---:|---:|---:|
| scalar double FP | 19.0 / 19.3 % | 18.2 / 15.9 % | 20.0 / 18.4 % |
| scalar single FP | 0.2 / 0.3 % | 0.9 / 0.9 % | 0.3 / 0.3 % |
| NEON arithmetic | 2.6 / 1.7 % | 4.0 / 3.2 % | 2.4 / 1.5 % |
| loads and stores | 61.8 / 61.0 % | 60.3 / 63.1 % | 60.1 / 62.9 % |
| other | 16.3 / 17.7 % | 16.6 / 16.9 % | 17.2 / 16.9 % |

   Counted per decode (7936 B QPSK 1/2): 485 M instructions, 376 M cycles (1.29 instructions per cycle); VFP_SPEC (scalar FP) 193 M = 39.8 % of the instructions, ASE_SPEC (NEON) 43 M = 8.9 %, LD_SPEC 13.2 %, ST_SPEC 5.4 %, DP_SPEC (integer) 25.3 %. The A72 events overlap (their sum is above 100 %): VFP_SPEC (40 %) matches the sampled scalar FP arithmetic (19.6 %) plus the FP-register loads and stores (about 20 %), so the A72 counts FP loads and stores as FP work too. The other two cells give the same picture (`tables.md`).
4. **Reading:** the scalar double **arithmetic** itself is **16 - 20 %** of the instructions and of the cycles; **about 60 % of the cycles fall on loads and stores**, most of them loads of float samples and FP registers in the double code (`lagrange_at` 80 % ld/st: four `Cf` samples per output, converted to double). Caveat: cycle samples carry skid (the A72 charges a stall to an instruction near the one that waits), so "60 % on loads" is time near loads, not proven memory-bound time; the instruction samples (unbiased mix) give the same 61 - 63 %.
5. **Hot functions** (7936 B QPSK 1/2, share of the decode time): `lagrange_at` 19.4 %, PFFFT `passf4_ps` 14.0 % (already NEON, float), `eq_regressors` 12.0 %, `train_core` 8.2 %, **`__divdc3` 7.6 %** (the libgcc routine of `std::complex<double>` division, called per tap and row: `clock_grid.cpp:183` `row[j] / g`, `demodulator.cpp:418` and `:574`), `__sincos` 5.4 %, `PilotTracker::local_fit` 5.4 %, `estimate_ramp` 4.6 %, `eq_apply` 3.4 %. In 64-QAM 5/6 the Viterbi (already NEON) rises to 8.2 %; the double functions keep their order.
6. **What GCC already does (2b, `vectorize_gcc.md`):** of about 95 double / `complex<double>` loops, **13 are vectorised** (all element-wise: fills, double-to-float copies, position tables, one divide loop); **9 reductions are refused only because of the FP order** (they vectorise with `-fassociative-math`, which is not allowed: it changes results); **16 other sums** and **57 other loops** are refused for other reasons, mostly **"unsupported data-type complex double"** (every `std::complex<double>` loop), libm calls (cos / sin / atan2 have no vector version in the build), phasor recursions and early returns. With **`-fcx-limited-range`** (allowed by CLAUDE.md, not used by the build) three equaliser loops vectorise, among them the **normal-matrix accumulation** `A[j*p+k] += conj(fn[j]) * fn[k]` (`equalizer.cpp:63`): element-wise across matrix entries, the sum over rows stays in order per entry. That GCC refuses them because of the `__muldc3` / `__divdc3` NaN fallback is probable, not confirmed.

## Bound per function (2c; arithmetic, nothing built)

Saving = function time x (1 - 1/F) for F = 1.0 (nothing; the measured goodput), 1.5 and 2.0. Goodput by the 0077 method with the Pi NEON candidate profile of item 4 scaled to the cell's new decode time; kbit/s, conservative / protocol. Kind: **element-wise** = independent outputs, two lanes keep each result bit-identical; **reduction** = a sum whose order changes when it is split into lanes (bit-identical only when the two lanes are two different outputs with the same order each); **libcall** = libgcc / libm.

| function | kind | 7936 B QPSK 1/2: ms, saving 1.5x / 2.0x ms | 7936 B 64-QAM 5/6: ms, saving 1.5x / 2.0x | 512 B QPSK 1/2: ms, saving 1.5x / 2.0x |
|---|---|---|---|---|
| `lagrange_at` (equalizer.cpp) | element-wise (4-term sum in fixed order per output) | 48.8: 16.3 / 24.4 | 9.32: 3.11 / 4.66 | 2.60: 0.87 / 1.30 |
| `eq_regressors` (equalizer.cpp) | element-wise (positions, range check per tap) | 30.2: 10.1 / 15.1 | 6.15: 2.05 / 3.08 | 2.10: 0.70 / 1.05 |
| `train_core` (equalizer.cpp) | reduction per matrix entry (lanes = entries keep the order); Cholesky 9x9 sequential | 20.6: 6.9 / 10.3 | 4.64: 1.55 / 2.32 | 1.92: 0.64 / 0.96 |
| `__divdc3` (libgcc) | libcall, element-wise (division per tap and row) | 19.1: 6.4 / 9.5 | 3.79: 1.26 / 1.90 | 1.23: 0.41 / 0.62 |
| `__sincos` (libm) | libcall, element-wise | 13.6: 4.5 / 6.8 | 2.80: 0.93 / 1.40 | 0.88: 0.29 / 0.44 |
| `PilotTracker::local_fit` (tracking.cpp) | reduction (window sums) | 13.5: 4.5 / 6.7 | 2.67: 0.89 / 1.34 | 0.89: 0.30 / 0.44 |
| `PilotTracker::estimate_ramp` | mixed (element-wise ramp, peak search) | 11.6: 3.9 / 5.8 | 1.57: 0.52 / 0.79 | 0.59: 0.20 / 0.29 |
| `eq_apply` (equalizer.cpp) | reduction over 9 taps (lanes = two outputs keep the order) | 8.5: 2.8 / 4.3 | 1.71: 0.57 / 0.86 | 0.60: 0.20 / 0.30 |
| `Demodulator::matched_filter` | element-wise (double phase rotation) | 5.3: 1.8 / 2.6 | 1.05: 0.35 / 0.53 | 0.46: 0.15 / 0.23 |
| **all hot double functions above (and the smaller ones of `tables.md`)** | | **saving 59.9 / 89.8 ms; goodput +0.45 / +0.68 cons, +0.46 / +0.70 prot** (21.59 / 21.87 measured) | **11.8 / 17.7 ms; +1.49 / +2.25 cons, +1.66 / +2.51 prot** (88.66 / 93.46) | **4.1 / 6.2 ms; +0.16 / +0.24 cons, +0.20 / +0.30 prot** (12.39 / 13.94) |
| **only the scalar double arithmetic instructions** (the 16 - 20 % of item 3) | | **17.1 / 25.7 ms; +0.13 / +0.19 cons, +0.13 / +0.20 prot** | **3.7 / 5.5 ms; +0.46 / +0.69 cons, +0.51 / +0.77 prot** | **1.4 / 2.1 ms; +0.05 / +0.08 cons, +0.07 / +0.10 prot** |

The per-function goodput columns for every cell are in `tables.md`. The two bold rows bracket the answer: **if only the double arithmetic ran twice as fast, goodput rises by at most 0.08 - 0.77 kbit/s; if the whole hot double functions (their loads, conversions, calls) became twice as fast, by 0.24 - 2.51 kbit/s** (largest in 64-QAM 5/6 7936 B: 88.66 -> 90.91 cons). A 2.0x speed-up of whole functions from 2-lane double vectors is the optimistic end: loads and stores (60 %) do not get faster by double lanes.

**Not known:** cache and memory effects (the 60 % near loads: misses or only latency? no cache-miss counts were taken; L1D refill events exist on the A72 and could be counted in a second run); how fast a vectorised `complex<double>` division or `sincos` would be (both are library calls; a bit-identical vector version of `__divdc3` would have to copy libgcc's scaling branches); the Cholesky solve of the 9x9 system (sequential, its share is inside `train_core`'s 8 %, not separable without debug info); the effect of the skid on the per-class split of cycles; divisions (`fdiv` 0.1 % of the instruction samples, `__divdc3` counted above).

## Clock grid only (the owner does not want the grid touched)

The flat profile has no call graph, and the hot double functions are shared: `lagrange_at` / `eq_regressors`, `train_core`, `eq_apply` and the tracker run in the clock grid **and** in the header and payload stages. Only `ClockGrid::cost` (0.1 - 0.4 %) and the ramp FFT of the grid are grid-only code. The grid part of a shared function is taken from the 0078 stage timers (same binary, same cells; same code, so the same instruction mix is assumed in both callers):

| shared function group | grid stage / payload stage (0078 timers) | grid part, 7936 B QPSK 1/2 | grid part, 7936 B 64-QAM 5/6 |
|---|---|---:|---:|
| `lagrange_at`, `eq_regressors` (+ `eq_apply` in the payload rows) | grid regressors / payload equaliser rows | 28.5 / 49.3 ms = 37 % | 5.4 / 9.9 ms = 35 % |
| `train_core` (PRESS, training, Cholesky) | grid PRESS+training / payload training | 12.7 / 10.5 ms = 55 % | 2.8 / 2.2 ms = 56 % |
| tracker (`local_fit`, `estimate_ramp`, `__sincos`, `__divdc3` in part) | grid tracking + grid rest / payload tracking + its ramp | 47.0 / 25.5 ms = 65 % | 8.7 / 4.4 ms = 66 % |
| **clock grid in all** (0078) | | **122.3 ms = 48 % of the call** | **19.3 ms = 34 %** |

**Numbers that refer to grid code:** the grid share above of every row of the bound table, `ClockGrid::cost`, the grid ramp FFT (PFFFT, float, already NEON), the loops listed under "Clock-grid code" in `vectorize_gcc.md` (31 double loops; among them `clock_grid.cpp:179/183`, the per-tap `__divdc3`). To exclude the grid, multiply each function's saving by (1 - grid part); e.g. the "all hot, 2.0x" saving of 89.8 ms in 7936 B QPSK 1/2 becomes about 45 ms outside the grid (about +0.3 kbit/s). A clean per-caller split needs a call-graph run (`kernel.perf_event_paranoid=1`, owner, one run) or a build with debug info.

## What would have to be built and tested (nothing of it is proposed for now)

1. **A second kernel set** for the double code (2-lane `float64x2` NEON next to the scalar specification, as the float kernels have): `lagrange_at` / `eq_regressors` (element-wise), the normal-matrix accumulation and `eq_apply` with lanes over entries / outputs (order per output kept), the complex divisions (a vector copy of libgcc's `__divdc3` algorithm, or one reciprocal of the gain per row: the latter changes results). Element-wise kernels can be **bit-exact** against the scalar reference; any reduction split across lanes cannot.
2. **Or the compiler route:** `-fcx-limited-range` (allowed) lets GCC vectorise three equaliser loops by itself; for complex multiplication it drops only the NaN recovery, for division it changes the algorithm (results change in the last bits). Needs the same tests.
3. **Tests:** the scalar kernel stays the specification; bit-exact unit tests for element-wise kernels, stated relative error for others; the demod differential (300 cases) with the NEON and the scalar build; the sim-box runs of the receiver (`--jobs 54`) if any result changes; the clock-grid tests only if the owner allows grid code to be touched (excluded now).
4. **A float32 study** only if anyone proposes float32 for these stages (`modem/precision.py` exists for the Python side); not proposed here.
5. A board run of the result in the product configuration and the decode-model refit (item 4 method).

Redundancy check: no protocol field changed. Goodput: no on-air change; the kbit/s above are modelled bounds, batch decode, test configuration.

Files: `board_perf0079.log` (board log), `ips/*.ips` (sampled addresses, folded), `perf_classes.json`, `results.json`, `tables.md`, `vectorize_gcc.md`. The disassembly (15 MB) is not committed: `aarch64-linux-gnu-objdump -d --no-show-raw-insn -C` of the binary in the docker image `raspi-spike-cross`.
