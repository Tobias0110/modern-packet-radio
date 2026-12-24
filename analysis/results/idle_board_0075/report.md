# Idle chain with the RX rate adapter on the board (task 0075 items 2a, 2c, 2d, 2e)

Written for: the project owner (decision on the 0.25 criterion) and Matthias.
Reused: `cpp/tools/idle_bench.cpp` and `run_board_idle.sh` of task 0074 (extended: third synthetic input at 31 edges/s, `--adapter`, adapter passes), the C++ RX rate adapter of item 2b (`cpp/src/dsp/rate_adapter.*`, `rate_adapter_bench`), the recorded noise of 0074 (`tools/make_idle_noise.py`), `tools/nano-board/` helpers.

## 2a. What the 0.25 criterion counts
`docs/cpp-port/performance-budget.md` section 4, row 1 ("Idle search, noise only: share of one A7 core (`idle_search`) <= 25 %") is measured as "CPU time of one second of noise through the idle work set (... channel filter, blanker passes, 81-tap decimation, window sums, FFTs, matched filter)": the list of stages does **not** contain the RX rate adapter, and the row does not say whether it is inside. The only row that names it is **A1** ("target <= 0.70 of one core, hard <= 0.90, **resampler and front end included**"), which superseded row 1 as the binding criterion in update 51. Reading: **the 0.25 of row 1 does not include the adapter; the budget does not say it explicitly**, so both numbers are given below. Owner's call (owner 2026-11-20: a miss is not a deal breaker).

## 2c. Result (gate B, NEON build, idle board, core fractions of one core; both passes)
| input | without adapter | with adapter 192 kS/s | with adapter 150 kS/s | criterion |
|---|---:|---:|---:|---:|
| synthetic noise, 12 edges/s | 0.177 | 0.198 | 0.199 | 0.25 |
| synthetic noise, 27 edges/s | 0.237 | 0.258 (pass 2: 0.269) | 0.258 | 0.25 |
| synthetic noise, 31 edges/s (new; the top of the seed spread 12-31) | **0.256** | **0.277** | **0.278** | 0.25 |
| recorded noise (RTL-SDR excerpts, 23 edges/s) | 0.235 | **0.256** | **0.257** | 0.25 |
Gate D: 0.188 / 0.303 / 0.310 / 0.249 without, 0.210 / 0.324 / 0.331 / 0.271 with the 192 kS/s adapter. Gate off: 0.313 / 0.525 / 0.587 / 0.467 without.

* **Without the adapter** (row 1 as written): passes at 12 and 27 edges/s and on recorded noise (margins 0.073 / 0.013 / 0.015), **misses at 31 edges/s by 0.006**.
* **With the adapter**: passes only at 12 edges/s; misses by 0.008 (27), 0.027 (31), 0.006 (recorded).
* The adapter costs **0.021 core** (NEON kernel; 0.031 scalar), equal at 192 and 150 kS/s (both give 226.4 kS/s of output; the 150 kS/s table is 36 kB and leaves L1, no visible cost). Task 0067 scaled 0.033 NEON / 0.039 scalar.
* Split of the chain (recorded noise, gate B, ms per s): blanker 88, gate 73, fused filter 32, rate adapter 21, ranking 18, full searches 16, power edges 8. The gate cost grows with the edge rate (41 / 88 / 104 ms at 12 / 27 / 31 edges/s); the blanker is the largest line and half scalar (item 2d).
* RX rate adapter kernels on the board (`rate_adapter_bench`, ms per s of output): scalar 31.8-32.3, **NEON 22.2-22.5 (-30 %)**: kept as production in neon builds (10 % rule), `advance()` 21.0-21.4 ms.

## 2d, 2e. After the blanker work (final, valid run `board_blank0075b.log`, 15:46, load at start 0.28, 1296 MHz throughout, 39-46 degC)
Item 2d: the blanker substage split on the board (`blanker_bench`, noise, ms per s): block power 44.4 (NEON), running median 125 13.7, mixing 8.3, floor (log10 + histogram) 6.4, median 7 6.1, release copy 1.2, rest 4.8; total 82.5. Only the mixing is a NEON candidate: the NEON mixing kernel is 9.2 against 13.1 us per 1024 samples, but -0.5 ms = **-0.6 % of the blanker stage: below the 10 % rule, not selected** (built and tested). The ring write and release became `memcpy` pieces (bit-identical, all builds): **blanker 88 -> 83-84 ms per s**. Medians and the floor are data-dependent or libm-bound (no NEON).

| gate B, core fraction | without adapter | with adapter 192 kS/s | criterion |
|---|---:|---:|---:|
| 12 edges/s | 0.174 | 0.195 | 0.25 |
| 27 edges/s | 0.233 | **0.254** | 0.25 |
| 31 edges/s | **0.252** (pass 2: 0.257) | **0.274** | 0.25 |
| recorded noise, 23 edges/s | 0.231 | **0.251** | 0.25 |
Gate D: 0.185 / 0.299 / 0.306 / 0.245 without, 0.206 / 0.320 / 0.327 / 0.266 with the adapter.

**2e. Verdict: the idle chain with the adapter misses 0.25 by 0.001 (recorded noise), 0.004 (27 edges/s) and 0.024 (31 edges/s); without the adapter (row 1 as written) only 31 edges/s misses, by 0.002-0.007. Gate levels unchanged. Stopped here for the owner's decision** (owner 2026-11-20: a miss is not a deal breaker). Options (budget row 1 FAIL rule):
1. **NEON gate row / max-norm** (written and dropped in 0074 by the 10 % rule measured at 12 edges/s): the gate stage is 41 / 73 / 88 / 104 ms at 12 / 23 / 27 / 31 edges/s, the largest line above 23 edges/s; worth a re-measure at 27-31 edges/s. Cost: half a day (the kernels are in git history). Expected: some ms, probably enough for 27 edges/s and recorded noise, not for 31.
2. **Raise row 1 to 0.28 for the chain with the adapter** (or count the adapter outside row 1, as the row is written): no code; A1 (adapter included, 0.426 measured, target 0.70) stays the binding load criterion and is not affected.
3. A cheaper detector (changes the gate, which the owner accepted in task 0054) or another board: not proposed.

## Board conditions and validity
`nanopineo`, governor `performance`, 1296 MHz at start, after pass 1 and after pass 2, 38.6 / 46.4 / 47.0 degC, load at start 0.18 (idle check < 0.3): **valid** (`board_idle0075b.log`). A first run (14:40) was discarded: its start load was 0.30 (the file sync just before) and its blanker row included the adapter time (bench bug: the blanker timer started before the adapter stage; the totals were right; fixed in a68f71b). Builds: `cpp/build.sh cross --simd neon` (PFFFT NEON, NEON kernels: idle FIR, blanker block power, rate adapter), 15 repetitions per input, median.

## Options if the owner wants the 0.25 met with the adapter (row 1 FAIL rule: cheaper detector, higher limit, another board)
1. **NEON for the scalar part of the blanker** (item 2d, done: see above; it did not reach 0.25): at most about 0.02-0.03 of the 0.045 scalar remainder; would bring the recorded-noise case to about 0.23-0.24 with the adapter and 31 edges/s to about 0.25-0.26. Cost: about one day, no behaviour change.
2. **NEON gate row / max-norm** (dropped in 0074 by the 10 % rule at 12 edges/s): the gate is 73-104 ms at 23-31 edges/s; worth a re-measure at the higher edge rates. Cost: the kernels exist in git history (0074), half a day.
3. **Raise row 1 to 0.30 for the chain with the adapter**: the cores left for the rest: A1 (0.426 measured, adapter included) stays the binding criterion with 0.70 target; no code.
4. Gate levels B 0.20 / D 0.17 stay unchanged (no change to pass a timing criterion).
Goodput: 0 kbit/s (nothing on air changes).
