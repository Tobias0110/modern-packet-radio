Written for: the project owner and Matthias (task 0076 item 3).

# Demodulator core: stage timers and the split of one `demodulate` call (task 0076 item 3)

Reused: `cpp/tools/demod_bench.cpp` (burst, noise and candidate set-up of task 0075 item 3b, unchanged), the stage names of `docs/cpp-port/signal-paths.md`, the PC callgrind split of the planning chat (task 0076 intro), the build script `cpp/build.sh` (new option `--define`).
Placement: **PC, not the board** (this section: native x86 `-O3`, `MODEM_SIMD=vext`, one process, not pinned, the PC had a load average of about 4 on 4 cores from other work while the numbers were taken: absolute ms are indicative, the shares are the result). The board numbers (pinned, core 3, product configuration) are in the last section.

## What was built

* `MODULE_STAGE_TIMING` (compile-time macro, `cpp/src/base/stage_timing.h`): off = the product build has no timer member, no call, and **the object code of `demodulator.o`, `clock_grid.o` and `tracking.o` is byte-identical to a build without the change** (checked with `objdump -d` at `-O3`). On = one `StageTimers` object per `Demodulator` (fixed arrays, no allocation after `create()`), 20 entries.
* Clock: **installed by the caller** (`StageTimers::set_clock`, a function returning nanoseconds), not read inside the library, because the core library has no operating-system dependency (ADR 0017 point 2). `demod_bench` installs `clock_gettime(CLOCK_MONOTONIC)`, the unit tests install a counting fake clock (the sums are then exact and deterministic). Without a clock the timers do nothing.
* **Exclusive times, no double counting:** a stage that starts takes the time since the last clock read away from the enclosing stage, so the entries partition the call exactly: **the 20 entries add up to the call time of the timers** (checked by a unit test with the fake clock and printed as "sum" by the bench). The clock grid is the entry `grid rest` around `ClockGrid::finish()` with the inner entries (regressors, PRESS + training, tracking, ramp FFT, ramp magnitude loop) taken out of it; the same for the ramp FFT and magnitude loop of the header and payload tracking (`tracking ramp FFT` / `tracking ramp magnitude`), which are taken out of `header tracking` / `payload tracking`. `other` is the rest of `demodulate` (result set-up, pilot tables, `ClockGrid::begin`, glue).
* Build: `bash cpp/build.sh release --define MODULE_STAGE_TIMING --build-dir <own dir>` (native), `bash cpp/build.sh cross --simd neon --define MODULE_STAGE_TIMING --build-dir <absolute dir inside the repository>` (armhf). `--define` is also accepted by `test` and `cross-test`: the whole test suite then runs with the timers compiled in.
* `demod_bench --stages` prints, per mode, the split of the call that took the median time (ms, share, entries), the sum, the clock grid as a whole, the number of timer pairs and their overhead, and a `RESULT` line with `stages_ms` and `entries`. In a build without the macro it stops with a message (exit 2).

## Timer overhead (PC)

One `begin` + `end` pair costs **33 ns** (minimum of 9 batches of 20 000, vDSO `clock_gettime`; 43 ns in the first cell where the machine was busy). A call has 136 to 1529 pairs (the matched-filter blocks and the 13 grid points dominate), i.e. **0.004 to 0.05 ms, 0.02 to 0.06 % of the call**. Measured directly: the call with timers against the product build, same cells, median of 7: differences of -0.5 % to +0.2 % (below the run-to-run noise of the loaded PC). The smallest stage (`header decode`, 10 to 20 us) is about 300 pairs long, so the timers are fine-grained enough; the smallest entries are the header ones. On the A7 the pair will cost more (a syscall-free vDSO read is not guaranteed on the board's kernel): the bench prints the measured pair cost on the machine it runs on, so the board report carries its own overhead figure.

## PC split

Cells: 7936 B and 2048 B user bytes, modes 0 (QPSK 1/2) and 10 (64-QAM 5/6), payload rate index 0 (28.3 ksym/s) and 2 (7.08 ksym/s); burst at about 35 dB Es/N0, CFO 2000 Hz, one candidate cell. Command: `demod_bench --stages --bytes B --rate R --mode M --reps 7`; logs not committed; the tables are made by `analysis/results/demod_stages_0076/stage_table.py`.

Stage times in ms (median call of the cell; the entries are exclusive and add up to the call):

| stage | 7936 B r0 m0 | 7936 B r0 m10 | 7936 B r2 m0 | 7936 B r2 m10 | 2048 B r0 m0 | 2048 B r0 m10 | 2048 B r2 m0 | 2048 B r2 m10 |
|---|---|---|---|---|---|---|---|---|
| other | 0.46 | 0.09 | 0.48 | 0.10 | 0.17 | 0.03 | 0.14 | 0.03 |
| refine | 1.12 | 1.05 | 1.05 | 1.10 | 1.04 | 1.06 | 1.05 | 1.04 |
| header front | 0.24 | 0.21 | 0.21 | 0.21 | 0.21 | 0.21 | 0.21 | 0.21 |
| header equaliser | 0.12 | 0.11 | 0.17 | 0.11 | 0.11 | 0.11 | 0.11 | 0.11 |
| header tracking | 0.40 | 0.35 | 0.36 | 0.35 | 0.35 | 0.35 | 0.36 | 0.35 |
| header decode | 0.02 | 0.01 | 0.02 | 0.02 | 0.02 | 0.01 | 0.02 | 0.01 |
| grid regressors | 17.72 | 3.46 | 19.27 | 3.41 | 4.31 | 0.99 | 4.72 | 0.99 |
| grid PRESS+training | 4.76 | 1.02 | 4.57 | 1.05 | 1.28 | 0.36 | 1.29 | 0.36 |
| grid tracking | 17.16 | 3.16 | 10.91 | 1.90 | 4.24 | 0.81 | 2.52 | 0.47 |
| grid ramp FFT | 18.55 | 1.58 | 18.20 | 1.56 | 3.59 | 0.10 | 3.55 | 0.08 |
| grid ramp magnitude | 9.95 | 1.27 | 10.82 | 1.26 | 2.53 | 0.32 | 2.51 | 0.33 |
| grid rest | 7.01 | 1.40 | 6.84 | 1.40 | 1.82 | 0.36 | 1.82 | 0.36 |
| payload matched filter | 6.86 | 1.32 | 34.03 | 6.73 | 1.80 | 0.41 | 9.07 | 1.83 |
| payload equaliser rows | 42.01 | 8.26 | 42.57 | 8.76 | 10.80 | 2.19 | 10.90 | 2.16 |
| payload training | 4.24 | 0.92 | 4.67 | 0.87 | 1.20 | 0.26 | 1.24 | 0.26 |
| payload tracking | 10.87 | 2.16 | 6.59 | 1.28 | 2.74 | 0.56 | 1.71 | 0.34 |
| tracking ramp FFT | 3.10 | 0.28 | 2.89 | 0.23 | 0.53 | 0.01 | 0.58 | 0.01 |
| tracking ramp magnitude | 1.59 | 0.22 | 1.52 | 0.22 | 0.38 | 0.05 | 0.39 | 0.05 |
| payload decode | 4.85 | 4.10 | 4.78 | 4.15 | 1.19 | 1.05 | 1.21 | 1.09 |
| SINR | 1.74 | 1.13 | 1.73 | 1.05 | 0.45 | 0.27 | 0.45 | 0.27 |
| **call (timers)** | **152.77** | **32.11** | **171.65** | **35.77** | **38.77** | **9.51** | **43.82** | **10.36** |

Share of the call in percent:

| stage | 7936 B r0 m0 | 7936 B r0 m10 | 7936 B r2 m0 | 7936 B r2 m10 | 2048 B r0 m0 | 2048 B r0 m10 | 2048 B r2 m0 | 2048 B r2 m10 |
|---|---|---|---|---|---|---|---|---|
| other | 0.3 | 0.3 | 0.3 | 0.3 | 0.4 | 0.3 | 0.3 | 0.3 |
| refine | 0.7 | 3.3 | 0.6 | 3.1 | 2.7 | 11.1 | 2.4 | 10.1 |
| header front | 0.2 | 0.6 | 0.1 | 0.6 | 0.5 | 2.2 | 0.5 | 2.0 |
| header equaliser | 0.1 | 0.3 | 0.1 | 0.3 | 0.3 | 1.2 | 0.2 | 1.0 |
| header tracking | 0.3 | 1.1 | 0.2 | 1.0 | 0.9 | 3.7 | 0.8 | 3.4 |
| header decode | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.2 | 0.0 | 0.1 |
| grid regressors | 11.6 | 10.8 | 11.2 | 9.5 | 11.1 | 10.4 | 10.8 | 9.6 |
| grid PRESS+training | 3.1 | 3.2 | 2.7 | 2.9 | 3.3 | 3.8 | 2.9 | 3.4 |
| grid tracking | 11.2 | 9.9 | 6.4 | 5.3 | 10.9 | 8.5 | 5.7 | 4.5 |
| grid ramp FFT | 12.1 | 4.9 | 10.6 | 4.4 | 9.3 | 1.0 | 8.1 | 0.8 |
| grid ramp magnitude | 6.5 | 4.0 | 6.3 | 3.5 | 6.5 | 3.4 | 5.7 | 3.2 |
| grid rest | 4.6 | 4.4 | 4.0 | 3.9 | 4.7 | 3.8 | 4.2 | 3.5 |
| payload matched filter | 4.5 | 4.1 | 19.8 | 18.8 | 4.7 | 4.3 | 20.7 | 17.6 |
| payload equaliser rows | 27.5 | 25.7 | 24.8 | 24.5 | 27.8 | 23.0 | 24.9 | 20.8 |
| payload training | 2.8 | 2.9 | 2.7 | 2.4 | 3.1 | 2.7 | 2.8 | 2.5 |
| payload tracking | 7.1 | 6.7 | 3.8 | 3.6 | 7.1 | 5.9 | 3.9 | 3.3 |
| tracking ramp FFT | 2.0 | 0.9 | 1.7 | 0.6 | 1.4 | 0.2 | 1.3 | 0.1 |
| tracking ramp magnitude | 1.0 | 0.7 | 0.9 | 0.6 | 1.0 | 0.5 | 0.9 | 0.5 |
| payload decode | 3.2 | 12.8 | 2.8 | 11.6 | 3.1 | 11.0 | 2.8 | 10.6 |
| SINR | 1.1 | 3.5 | 1.0 | 2.9 | 1.2 | 2.8 | 1.0 | 2.6 |

Grouped like the callgrind split of the planning chat (percent of the call):

| group | 7936 B r0 m0 | 7936 B r0 m10 | 7936 B r2 m0 | 7936 B r2 m10 | 2048 B r0 m0 | 2048 B r0 m10 | 2048 B r2 m0 | 2048 B r2 m10 |
|---|---|---|---|---|---|---|---|---|
| clock grid in all | 49.2 | 37.1 | 41.1 | 29.6 | 45.8 | 30.9 | 37.4 | 25.0 |
|   of which ramp FFT | 12.1 | 4.9 | 10.6 | 4.4 | 9.3 | 1.0 | 8.1 | 0.8 |
|   of which ramp search without FFT (magnitude loop) | 6.5 | 4.0 | 6.3 | 3.5 | 6.5 | 3.4 | 5.7 | 3.2 |
| payload equaliser rows | 27.5 | 25.7 | 24.8 | 24.5 | 27.8 | 23.0 | 24.9 | 20.8 |
| payload training | 2.8 | 2.9 | 2.7 | 2.4 | 3.1 | 2.7 | 2.8 | 2.5 |
| payload tracking (with its ramp FFT) | 10.2 | 8.3 | 6.4 | 4.8 | 9.4 | 6.6 | 6.1 | 3.9 |
| header, refine, matched filter, decode, SINR, other | 10.3 | 26.1 | 24.9 | 38.6 | 13.8 | 36.8 | 28.8 | 47.8 |

Timer cost per cell:

| cell | timer pairs | pair ns | overhead ms | overhead % of call | call without timers (product build) ms | call with timers ms |
|---|---|---|---|---|---|---|
| 7936 B r0 m0 | 715 | 43.4 | 0.031 | 0.020 | 153.06 | 152.77 |
| 7936 B r0 m10 | 227 | 32.6 | 0.007 | 0.023 | 32.12 | 32.11 |
| 7936 B r2 m0 | 1529 | 32.6 | 0.050 | 0.029 | 172.56 | 171.65 |
| 7936 B r2 m10 | 389 | 32.6 | 0.013 | 0.035 | 35.82 | 35.77 |
| 2048 B r0 m0 | 262 | 33.2 | 0.009 | 0.022 | 39.03 | 38.77 |
| 2048 B r0 m10 | 136 | 32.6 | 0.004 | 0.047 | 9.55 | 9.51 |
| 2048 B r2 m0 | 473 | 33.5 | 0.016 | 0.036 | 43.76 | 43.82 |
| 2048 B r2 m10 | 178 | 32.6 | 0.006 | 0.056 | 10.45 | 10.36 |

### Comparison with the planning chat's callgrind split (7936 B QPSK 1/2, rate 0 = first column)

| item | callgrind (instructions) | stage timers (time, this PC) | remark |
|---|---|---|---|
| clock grid in all | 50 % | **49.2 %** | agrees |
| ramp FFT inside the grid | 19 % | 12.1 % | by time smaller than by instructions |
| ramp search without the FFT | `estimate_ramp` 30 % of the call in all (FFT, magnitude loop, `sincos` loop) | magnitude loop 6.5 %; the `sincos` loop is inside `grid tracking` (11.2 %) and not timed separately | FFT + magnitude loop = 18.6 % of the call; the `sincos` share is somewhere in the 11.2 % |
| `equalise_rows` | 18 % | **27.5 %** | by time larger than by instruction count |
| equaliser training (`train_core`) | 10 % | 2.8 % (payload training) + 3.1 % (grid PRESS + training) | not the same split: callgrind counted `train_core` wherever it ran |
| tracking | 9 % | 7.1 % payload + 2.0 + 1.0 % its ramp FFT / magnitude loop | agrees |
| header and the rest | 9 % | 10.3 % (all remaining entries) | agrees |

What the PC numbers say: **the clock grid is half of the call at 7936 B QPSK 1/2** (49 %; 37 % at mode 10, 25 to 31 % at 2048 B), the payload equaliser rows are the second largest block (21 to 28 %), and the ramp FFT of the grid is 12 % of the call at 7936 B QPSK (19 % by instructions in the planning split). The ramp FFT share falls to 1 % in the 2048 B mode 10 cell (few pilots, FFT at most 4096 points through `Fft`). At the slow rate (index 2, 4 times the samples per symbol) the payload matched filter grows from 4.5 % to 20 % of the call and the grid share drops accordingly; the ms of the grid stay about the same. The fixed part of a candidate (refine 1.0 to 1.1 ms, header stage about 0.7 ms) matters only for short and fast bursts (2048 B mode 10: 14 %). Why the shares differ from the instruction profile (memory behaviour of the Lagrange gathers, a loaded PC) is not examined here; the board split is the one that counts.

## Board (pinned, core 3): before the speed-ups
**Placement:** core 3, SCHED_FIFO 70, alone (no neighbours), kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1` (isolated 2-3), RT runtime 950 000 / 1 000 000 us, governor `performance`, 1296 MHz at start, after pass 1 and at the end, load at start 0.38 (the board's own wait for < 0.25 had passed; the 1-min average rose with the file sync just before: shares, not absolute times, are used from this run), two passes (`analysis/results/pinned_0076/board_runA0076.log`, section `stages_before`). Binary: the item-3 state (`--define MODULE_STAGE_TIMING`, the ramp search of the tracker still on the scalar radix-2 kernel above 4096 points). **Product configuration: yes.** Modes 0..10 were run; the table shows the key cells, shares of the median call (pass 1).

| stage | 7936 B r0 m0 | 7936 B r0 m10 | 7936 B r2 m0 | 2048 B r0 m0 | 2048 B r0 m10 |
|---|---:|---:|---:|---:|---:|
| **call ms** | **1905** | **313** | **2549** | **409** | **89** |
| other | 0.2 % | 0.2 % | 0.1 % | 0.2 % | 0.2 % |
| refine | 0.4 % | 2.6 % | 0.3 % | 2.0 % | 9.2 % |
| header front | 0.2 % | 1.0 % | 0.1 % | 0.8 % | 3.9 % |
| header equaliser | 0.1 % | 0.5 % | 0.1 % | 0.4 % | 1.9 % |
| header tracking | 0.2 % | 1.4 % | 0.2 % | 1.1 % | 4.9 % |
| header decode | 0.0 % | 0.1 % | 0.0 % | 0.0 % | 0.2 % |
| grid regressors | 7.8 % | 9.3 % | 8.5 % | 9.4 % | 7.5 % |
| grid PRESS+training | 3.9 % | 4.9 % | 3.0 % | 4.8 % | 5.8 % |
| grid tracking | 6.2 % | 6.7 % | 3.9 % | 6.9 % | 5.9 % |
| grid ramp FFT | 27.6 % | 8.7 % | 21.2 % | 16.3 % | 2.4 % |
| grid ramp magnitude | 7.2 % | 5.4 % | 5.4 % | 8.3 % | 4.8 % |
| grid rest | 4.8 % | 5.6 % | 3.6 % | 5.6 % | 5.0 % |
| payload matched filter | 6.5 % | 8.0 % | 27.7 % | 8.0 % | 7.8 % |
| payload equaliser rows | 18.1 % | 18.9 % | 14.0 % | 18.8 % | 17.1 % |
| payload training | 3.1 % | 3.8 % | 2.3 % | 3.8 % | 3.9 % |
| payload tracking | 4.7 % | 5.5 % | 3.0 % | 5.5 % | 4.9 % |
| tracking ramp FFT | 4.2 % | 1.5 % | 3.0 % | 2.6 % | 0.5 % |
| tracking ramp magnitude | 1.1 % | 0.8 % | 0.8 % | 1.3 % | 0.8 % |
| payload decode | 2.6 % | 12.1 % | 1.9 % | 3.0 % | 11.1 % |
| SINR | 1.1 % | 2.8 % | 0.8 % | 1.2 % | 2.3 % |
| **clock grid total** | **57.5 %** | **40.6 %** | **45.6 %** | **51.3 %** | **31.3 %** |
| **ramp FFT + magnitude (grid + tracking)** | **40.2 %** | **16.4 %** | **30.5 %** | **28.5 %** | **8.4 %** |

Timer pair cost on the board: 282.7 ns; pairs per call 136-1529.


**Board against PC (7936 B QPSK 1/2, rate 0):** the clock grid is 57.5 % of the call on the board (PC 49.2 %); the ramp FFT and its magnitude loop together (grid and payload tracking) are **40.2 %** on the board against 18.6 % on the PC: the scalar radix-2 FFT of 65 536 points does not fit the 512 kB L2 of the A7 and is relatively slower there; the payload equaliser rows are 18.1 % (PC 27.5 %). At rate 2 the payload matched filter is 27.7 % (FFT 2048 per block, 32 samples per symbol). For 64-QAM 5/6 the decode (Viterbi) and refine grow to 12 % and 2.6 % (short calls). The PC profile of the planning chat (clock grid 50 %, ramp FFT 19 %) holds for the grid but underestimates the ramp search on the A7 by a factor of two.

## Board (pinned, core 3): after the speed-ups
**Placement:** core 3, SCHED_FIFO 70, alone (no neighbours), kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1` (isolated 2-3), RT runtime 950 000 / 1 000 000 us, governor `performance`, 1296 MHz at start, after pass 1 and at the end (no throttling), temperature 28.3 degC at start, 38.0 after pass 1, 40.4 at the end, load average at start 0.08 / 0.78 / 1.07 (the 1-min value is below 0.25; the 5- and 15-min values include the file sync), at the end 1.07 / 1.28 / 1.25; 2026-11-21 13:48:31 - 13:55:03; two passes, 7 repetitions per cell (`analysis/results/pinned_0076/board_runB0076.log`, section `stages_after`). Binary: the item-2 state (`--define MODULE_STAGE_TIMING`; `FftBank` with PFFFT for the 8192 .. 131 072-point ramp FFT, |X|^2 argmax). **Product configuration: yes.** Modes 0..10 were run; the table shows the key cells, shares of the median call (pass 1), the same cells and the same rows as the "before" section.

| stage | 7936 B r0 m0 | 7936 B r0 m10 | 7936 B r2 m0 | 2048 B r0 m0 | 2048 B r0 m10 |
|---|---:|---:|---:|---:|---:|
| **call ms** | **1625** | **281** | **2156** | **341** | **85** |
| other | 0.2 % | 0.2 % | 0.2 % | 0.2 % | 0.2 % |
| refine | 0.5 % | 2.9 % | 0.4 % | 2.4 % | 9.6 % |
| header front | 0.2 % | 1.2 % | 0.2 % | 1.0 % | 3.9 % |
| header equaliser | 0.1 % | 0.6 % | 0.1 % | 0.5 % | 2.0 % |
| header tracking | 0.3 % | 1.6 % | 0.2 % | 1.3 % | 5.2 % |
| header decode | 0.0 % | 0.1 % | 0.0 % | 0.0 % | 0.2 % |
| grid regressors | 12.1 % | 10.4 % | 10.0 % | 11.4 % | 8.1 % |
| grid PRESS+training | 4.6 % | 5.5 % | 3.5 % | 5.8 % | 6.0 % |
| grid tracking | 7.2 % | 7.5 % | 4.6 % | 8.4 % | 6.2 % |
| grid ramp FFT | 21.9 % | 4.8 % | 16.4 % | 10.2 % | 2.5 % |
| grid ramp magnitude | 1.4 % | 0.9 % | 1.0 % | 1.5 % | 0.8 % |
| grid rest | 5.6 % | 6.3 % | 4.2 % | 6.8 % | 5.2 % |
| payload matched filter | 7.7 % | 9.1 % | 30.4 % | 9.8 % | 8.4 % |
| payload equaliser rows | 18.2 % | 21.1 % | 14.2 % | 22.5 % | 18.0 % |
| payload training | 3.6 % | 4.3 % | 2.8 % | 4.5 % | 4.0 % |
| payload tracking | 8.5 % | 6.2 % | 5.9 % | 6.6 % | 5.2 % |
| tracking ramp FFT | 3.3 % | 0.9 % | 2.5 % | 1.7 % | 0.5 % |
| tracking ramp magnitude | 0.2 % | 0.1 % | 0.2 % | 0.2 % | 0.1 % |
| payload decode | 3.0 % | 13.4 % | 2.3 % | 3.7 % | 11.5 % |
| SINR | 1.3 % | 2.9 % | 0.9 % | 1.4 % | 2.6 % |
| **clock grid total** | **52.8 %** | **35.4 %** | **39.8 %** | **44.1 %** | **28.6 %** |
| **ramp FFT + magnitude (grid + tracking)** | **26.8 %** | **6.8 %** | **20.2 %** | **13.6 %** | **3.8 %** |

Timer pair cost on the board: 282.7 ns; pairs per call 136-1529.

### Before -> after (pinned core 3, pass 1; before = `board_runA0076.log` section `stages_before`)

| cell | call before -> after (ms) | ratio | ramp FFT + magnitude before -> after (ms) | share before -> after | grid ramp FFT (ms) | tracking ramp FFT (ms) | grid + tracking magnitude (ms) |
|---|---|---:|---|---|---|---|---|
| 7936 B r0 m0 | 1905 -> 1625 | 0.853 | 765.1 -> 435.9 | 40.2 % -> 26.8 % | 526.5 -> 355.7 | 79.9 -> 54.2 | 158.7 -> 26.1 |
| 7936 B r0 m10 | 313 -> 281 | 0.897 | 51.4 -> 19.0 | 16.4 % -> 6.8 % | 27.3 -> 13.5 | 4.5 -> 2.5 | 19.5 -> 3.0 |
| 7936 B r2 m0 | 2549 -> 2156 | 0.846 | 776.5 -> 434.9 | 30.5 % -> 20.2 % | 541.2 -> 354.5 | 77.0 -> 54.4 | 158.4 -> 26.1 |
| 2048 B r0 m0 | 409 -> 341 | 0.833 | 116.3 -> 46.4 | 28.5 % -> 13.6 % | 66.6 -> 34.9 | 10.6 -> 5.7 | 39.1 -> 5.9 |
| 2048 B r0 m10 | 88.5 -> 84.7 | 0.957 | 7.4 -> 3.2 | 8.4 % -> 3.8 % | 2.1 -> 2.1 | 0.4 -> 0.4 | 4.9 -> 0.7 |

(Calls are those of the timed binary; the product build without timers, `demod_neon` section, gives 1627.6 / 282.7 / 2157.5 / 343.9 / 86.6 ms for the same cells, pass 1.)

* **7936 B QPSK 1/2 (the cell of the question): the call falls from 1905 to 1625 ms (-280 ms, -14.7 %); the ramp FFT and its magnitude loop from 765 ms (40.2 %) to 436 ms (26.8 %).** The saving is 171 ms in the 13 grid FFTs (526.5 -> 355.7 ms, PFFFT: 1.48 times), 26 ms in the 3 tracker FFTs (79.9 -> 54.2 ms), and 132 ms in the two magnitude loops (158.7 -> 26.1 ms, |X|^2 argmax: 6.1 times). Together -330 ms in the ramp stages.
* The FFT stage itself is still the largest single item of the grid (21.9 % of the call); per grid transform it is 27.4 ms (355.7 / 13) against 40.5 ms before; the sizes of the grid transforms are not in the log, but the numbers are those of the 65 536-point row of `fft_board_0076/report.md` section 5 (PFFFT NEON 27.0 ms against radix-2 37.8 - 39.0 ms; working set 1.5 MB against the 512 kB L2).
* **The net saving of the call differs from the ramp saving by about 50 ms in the 7936 B m0 cells, in opposite directions, because stages this task did not touch move by +/- 48-52 ms.** 7936 B r0 m0: grid regressors 149.2 -> 197.4 ms (+48.2), payload tracking 90.2 -> 138.3 ms (+48.0), payload equaliser rows 345.3 -> 296.4 ms (-48.9); the call falls by 280 ms while the ramp stages alone fall by 330 ms. 7936 B r2 m0: payload matched filter 707.3 -> 655.3 ms (-52.0), payload equaliser rows 356.2 -> 306.1 ms (-50.1), payload tracking +52.5 ms; the call falls by 393 ms while the ramp stages fall by 342 ms. In the 2048 B cells and at m10 these stages are unchanged (within 1 ms). The log does not say why (the number of timer entries is the same); not investigated. It does not change the ramp numbers above, but the call-time ratio of the two long m0 cells (0.853, 0.846) contains it, and the "before" run started at load 0.38 (see the "before" placement: shares, not absolute times, were used from that run); the pinned baseline of the same build (`board_base0076.log`, section `demod`, no stage timers) has 1910.9 ms for 7936 B r0 m0 against 1905 ms here.
* The shares of the clock grid fall from 57.5 % to 52.8 % (7936 B m0), 40.6 % to 35.4 % (m10), 45.6 % to 39.8 % (r2), 51.3 % to 44.1 % (2048 B m0), 31.3 % to 28.6 % (2048 B m10).
* At rate 2 the payload matched filter is 30.4 % of the call (655 ms; 707 ms before, see the shift above).
* Pass 2 against pass 1: the five key cells agree within 1.1 % (1626.2 / 281.0 / 2159.6 / 343.2 / 84.4 ms against 1624.7 / 280.6 / 2155.8 / 340.8 / 84.7); the largest difference over all 44 cells is 9.7 % (7936 B m6).
