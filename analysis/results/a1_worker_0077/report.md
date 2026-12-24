Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
Written for: the project owner and the planning chat (task 0077 items 3c, 3d).

**Batch decode, test configuration: not an accepted goodput; the product needs streaming (owner 2026-11-21).**

# Decode worker on core 2: the whole receiver on the board, three variants and the core-1 comparison (task 0077 items 3c, 3d)

Reused: `cpp/tools/a1_bench.cpp` and `cpp/tools/run_board_a1.sh` (commits 77a2b58, c2ed7bd, d72e1b8; worker, `BurstQueue`, monitor thread, load per core), `cpp/tools/board_placement.sh`, `tools/nano-board/nano-run`, `idle_noise_226k.iq32`, the stand-alone pinned decode times of `analysis/results/pinned_0076/` (run B, section `demod_neon`, pass 1), the decode model and exchange simulation of `analysis/decode_model_0076.py` (`preset_ready`, `run_exchange`, preset `h3_batch_neon` as in `tnc/hwprofile.py`, unchanged), the single-thread run of `analysis/results/a1_board_0076/report.md` for comparison, `docs/cpp-port/performance-budget.md` row A1 and the Update 65 note, `docs/cpp-port/threading-model.md` section 2c, `docs/cpp-port/review-package-0077.md`. New: `analysis/a1_worker_0077.py` (reads the log, writes `tables.md` and `results.json` next to it; `--jobs`). Logs: `analysis/results/a1_worker_0077/board_w0077b.log` (sections A, C, S: the rerun after the booking fix, commit d72e1b8; the numbers of this report) and `analysis/results/a1_worker_0077/board_w0077.log` (section K only, and the history). Nothing was transmitted; no radio or device was used; no code of the bench or the library and no preset was changed.

**Placement (all four sections, read from the log headers of both logs; identical except the worker policy):** product configuration **yes** (`board_placement.sh`: whole process pinned to **core 3, SCHED_FIFO 70**; kernel arguments `isolcpus=2-3 irqaffinity=0-1`, isolated 2-3; RT runtime 950 000 / 1 000 000 us; governor `performance`, **1296 MHz at the start and after both passes in every section of both logs**, no throttling). RX thread (idle chain, header probe, burst copy): core 3, SCHED_FIFO 70, inherited ("asked: core -1"). TX neighbour: **core 2, SCHED_FIFO 70**. I/O proxy: **core 2, SCHED_FIFO 80**. Monitor thread: **core 1, SCHED_FIFO 80**. Housekeeping load threads: **cores 0 and 1, 50 % duty, SCHED_OTHER**. Queue: one burst waiting plus the one in decode (2 slots of 5.56 MB). Options of every section: `--span 8 --tx-core 2 --tx-fifo 70 --io-fifo 80 --load-cores 0,1 --load-duty 0.5 --monitor-core 1`, recorded noise, device rate 192 kS/s, block 4096, scan 100 ms, gate B, real-time pacing, cap 0.5 s; two passes of 18 cases (second pass = throttling check), `all_ok` 1 in all 108 case results of the rerun and in both K results (every data and ACK burst decoded, 0 `burst_dropped_busy`, 0 `burst_too_big`).

| section | decode | worker placement (read from `#info worker_thread`) | date | temperature start / after pass 1 / after pass 2 (degC) |
|---|---|---|---|---|
| **A** | worker thread | **core 2, SCHED_OTHER, nice 0** | 2026-11-22 00:40:43 - 00:48:54 | 31.0 / 49.2 / 50.1 |
| **C** | worker thread | **core 2, SCHED_FIFO 60** (real-time) | 2026-11-22 00:51:54 - 01:00:06 | 32.1 / 49.3 / 49.6 |
| **S** | single thread (RX thread decodes, as task 0076) | none | 2026-11-22 01:03:06 - 01:11:16 | 33.8 / 47.8 / 50.5 |
| **K** (first run, `board_w0077.log`) | worker thread, one cell 0:7936:0 | **core 1, SCHED_OTHER, nice 0** | 2026-11-22 00:24:29 - 00:25:06 (first run) | 32.4 / 42.3 / 44.3 |

**Variant B (SCHED_OTHER, nice -10) was not run:** user `klaus` on the board has `ulimit -e` 0 (a nice value below 0 is refused). The limit `klaus - nice -10` is prepared in `image/nanopi` (commit c2ed7bd, with the check in `verify.sh` and the change-table row) and has to be applied by the owner with `apply.sh`; variant B can be run after that (`A1_EXTRA="--worker-policy nice:-10"`). Everything below is A, C, S and K.

## Read this first

Verdict words: PASS <= 0.70 (target), tight <= 0.90, FAIL > 0.90 (hard); loads are per core with the Update 65 definition. Pairs "x / y" are pass 1 / pass 2 (one value where both print the same). Cores 0 and 1 carry the synthetic housekeeping load (50 % duty busy loops, 0.50 each), so their verdict is not a result of the receiver; verdicts are for cores 2 and 3. In K the worker is on core 1 and shares it with the busy loop and the monitor thread. Row 1 (idle <= 0.25) is the tool's idle-chain fraction of the whole case: for the exchange cases it includes the search on the real bursts, so only the "idle" line is a pure row-1 test (0.259 - 0.260 in all variants, above 0.25, as in task 0076: 0.258 / 0.259). "(>)" marks a value above 0.25. Core 3 holds only the RX thread (inherited affinity, FIFO 70); core 3 numbers in A, C and S are the tool's `load_core["3"]` and `rt_second.core3` of the rerun.

### First run (board_w0077.log) and the booking defect (history)

The first run of the four sections (2026-11-21 23:50 - 00:25) booked the RX thread under "unpinned" because the tool did not treat an inherited single-core affinity as core 3 (`--rx-core` default -1): `load_core["3"]`, `rt_second.core3`, `cpu_second_max.core3` and so `a1_verdict_core3` / `a1_verdict` read 0.000 / PASS in all 110 results (the RX thread's CPU was in `load_core.unpinned`, equal to `load_threads.rx`). The defect was found while writing the first version of this report and fixed in commit d72e1b8; **A, C and S were rerun (board_w0077b.log) and are the numbers below; K was not rerun** (the worker on core 1 is unaffected) and comes from the first log, with the RX thread's own load as core 3. The first run's loads of cores 0, 1, 2, the worker times and the I/O lateness agree with the rerun (below); its core-3 values (`load_threads.rx`) are 0.5 - 3.4 % lower for the decode-heavy cells than the rerun's, and **10:1:0 is 0.894 / 0.895 (first run) against 0.928 / 0.930 (rerun), 0:1:0 0.866 / 0.868 against 0.899 / 0.900, in all three variants**. Both passes agree within each run (differences below 0.003), the idle chain is the same in both runs (0.262), the worker decode CPU time is +0.3 to +4.6 % in the rerun and **+9.2 % / +8.9 % for the 1-byte decodes** (data 19.0 -> 20.7 ms, 19.5 -> 21.2 ms; ACK 17.8 -> 19.6 ms); the table "Run to run" lists every case. **The cause of the run-to-run difference is unexplained** (same board, governor and frequency, temperatures 31 - 34 degC at the start of both runs; the log does not show a difference in placement). The first run had also one event that did not come back: A, 0:7936:0, pass 1, I/O proxy lateness 8.49 ms (6 wake-ups above 5 ms); in the rerun A's maximum is 0.149 ms.

## 1. Variants side by side (A, C, S; B not run)

Load per core with the Update 65 definition (CPU time of the test's threads on that core over the wall time end of lead to end of tail, one clock). RT second: highest 1 s interval of the threads that really run SCHED_FIFO, core 2 (A: TX + I/O proxy; C: TX + I/O proxy + worker; S: TX + I/O proxy) and core 3 (RX thread), limit 0.95. I/O proxy lateness: maximum and 99.99 % upper bin edge (ms) against the 5 ms of D1. Backlog = `lag_s.max` of the ring model (cap 0.5 s). The RT second of core 3 is the RX thread's own (the only real-time thread there); the column shows core 2 / core 3.

### Variant A: worker on core 2, SCHED_OTHER nice 0

| case | core 3 (RX) | core 2 | core 1 | core 0 | verdict core 2 / core 3 | idle chain (row 1 <= 0.25) | RT s core 2 / core 3 | I/O late max / p99.99 ms | backlog max s | dropped | data / ACK decoded of sent |
|---|---|---|---|---|---|---|---|---|---|---|---|
| idle | 0.262 / 0.261 | 0.020 | 0.50 | 0.50 | PASS / PASS | 0.260 / 0.259 (>) | 0.02 / 0.36 | 0.05 / 0.10 ; 0.04 / 0.10 | 0.044 / 0.045 | 0 / 0 | 0/0, 0/0 ; 0/0, 0/0 |
| 10:7936:0 | 0.302 | 0.612 / 0.613 | 0.50 | 0.49 / 0.50 | PASS / PASS | 0.238 / 0.239 | 0.20 / 0.34 | 0.10 / 0.10 ; 0.09 / 0.10 | 0.088 | 0 / 0 | 14/14, 14/14 ; 14/14, 14/14 |
| 10:2048:0 | 0.490 / 0.492 | 0.522 / 0.523 | 0.50 | 0.50 | PASS / PASS | 0.328 / 0.330 (>) | 0.18 / 0.55 | 0.11 / 0.10 | 0.085 | 0 / 0 | 37/37, 37/37 ; 37/37, 37/37 |
| 10:512:0 | 0.728 / 0.729 | 0.431 / 0.432 | 0.49 | 0.50 | PASS / tight | 0.446 / 0.447 (>) | 0.16 / 0.81 | 0.12 / 0.20 ; 0.14 / 0.20 | 0.089 / 0.090 | 0 / 0 | 65/65, 65/65 ; 65/65, 65/65 |
| 10:1:0 | 0.928 / 0.930 | 0.125 | 0.50 | 0.50 | PASS / FAIL | 0.541 / 0.544 (>) | 0.13 / 0.95 / 1.00 | 0.06 / 0.10 ; 0.08 / 0.10 | 0.508 / 0.521 | 0 / 0 | 86/86, 86/86 ; 86/86, 86/86 |
| 6:7936:0 | 0.263 / 0.262 | 0.608 / 0.607 | 0.50 / 0.49 | 0.50 | PASS / PASS | 0.221 | 0.24 / 0.33 | 0.09 / 0.10 ; 0.08 / 0.10 | 0.082 | 0 / 0 | 9/9, 9/9 ; 9/9, 9/9 |
| 6:2048:0 | 0.402 / 0.403 | 0.543 / 0.544 | 0.50 | 0.49 | PASS / PASS | 0.283 / 0.284 (>) | 0.19 / 0.46 | 0.12 / 0.20 ; 0.11 / 0.10 | 0.080 / 0.081 | 0 / 0 | 27/27, 27/27 ; 27/27, 27/27 |
| 6:512:0 | 0.643 | 0.447 / 0.448 | 0.50 | 0.49 | PASS / PASS | 0.402 (>) | 0.16 / 0.70 | 0.10 / 0.10 | 0.085 / 0.084 | 0 / 0 | 56/56, 56/56 ; 56/56, 56/56 |
| 0:7936:0 | 0.212 / 0.213 | 0.678 / 0.680 | 0.49 / 0.50 | 0.50 / 0.49 | PASS / PASS | 0.195 / 0.196 | 0.40 / 0.39 | 0.12 / 0.20 ; 0.10 / 0.10 | 0.045 | 0 / 0 | 4/4, 4/4 ; 4/4, 4/4 |
| 0:2048:0 | 0.277 | 0.602 / 0.600 | 0.49 / 0.50 | 0.50 / 0.49 | PASS / PASS | 0.225 | 0.23 / 0.36 | 0.09 / 0.10 ; 0.10 / 0.10 | 0.082 | 0 / 0 | 12/12, 12/12 ; 12/12, 12/12 |
| 0:512:0 | 0.445 | 0.509 | 0.49 / 0.50 | 0.50 / 0.49 | PASS / PASS | 0.303 (>) | 0.17 / 0.16 / 0.47 | 0.09 / 0.10 ; 0.08 / 0.10 | 0.081 | 0 / 0 | 32/32, 32/32 ; 32/32, 32/32 |
| 0:1:0 | 0.899 / 0.900 | 0.126 | 0.50 | 0.50 | PASS / FAIL | 0.515 / 0.516 (>) | 0.14 / 0.96 / 0.98 | 0.06 / 0.10 | 0.293 / 0.298 | 0 / 0 | 85/85, 85/85 ; 85/85, 85/85 |
| 10:max:1 | 0.249 | 0.427 / 0.426 | 0.50 / 0.49 | 0.49 / 0.50 | PASS / PASS | 0.213 | 0.19 / 0.36 | 0.09 / 0.10 | 0.088 | 0 / 0 | 8/8, 8/8 ; 8/8, 8/8 |
| 10:max:2 | 0.219 | 0.325 / 0.324 | 0.50 | 0.49 / 0.50 | PASS / PASS | 0.200 | 0.31 / 0.36 | 0.11 / 0.20 | 0.087 / 0.086 | 0 / 0 | 4/4, 4/4 ; 4/4, 4/4 |
| 10:7936:0r | 0.271 / 0.272 | 0.545 / 0.544 | 0.50 / 0.49 | 0.49 / 0.50 | PASS / PASS | 0.223 | 0.12 / 0.32 | 0.12 / 0.10 ; 0.09 / 0.10 | 0.082 | 0 / 0 | 14/14, 7/7 ; 14/14, 7/7 |
| 10:512:0r | 0.599 / 0.595 | 0.383 | 0.50 | 0.49 / 0.50 | PASS / PASS | 0.384 / 0.380 (>) | 0.11 / 0.70 | 0.09 / 0.10 ; 0.11 / 0.10 | 0.101 / 0.100 | 0 / 0 | 64/64, 32/32 ; 64/64, 32/32 |
| 6:2048:0r | 0.356 | 0.480 / 0.481 | 0.50 | 0.49 / 0.50 | PASS / PASS | 0.266 (>) | 0.12 / 0.42 | 0.09 / 0.10 ; 0.15 / 0.20 | 0.081 | 0 / 0 | 28/28, 14/14 ; 28/28, 14/14 |
| 0:7936:0r | 0.207 / 0.206 | 0.600 / 0.599 | 0.49 | 0.50 | PASS / PASS | 0.192 | 0.38 / 0.39 / 0.38 | 0.10 / 0.10 | 0.045 | 0 / 0 | 4/4, 2/2 ; 4/4, 2/2 |

| case | decode on the worker CPU ms (data) | worker wall ms (data) | ACK decode ms | queue wait ms mean / max | copy ms | data build ms mean / max | ACK build ms mean / max | ack_after_decode ms mean / max | data latency s (burst end to decoded) |
|---|---|---|---|---|---|---|---|---|---|
| 10:7936:0 | 297.9 / 298.0 | 389.5 / 389.6 | 19.9 | 0.1 / 0.2 | 2.1 | 70.9 / 72.9 ; 71.0 / 73.4 | 4.5 / 4.7 ; 4.5 / 4.6 | 4.7 / 5.0 | 0.416 |
| 10:2048:0 | 90.2 / 90.3 | 105.8 / 106.0 | 19.6 | 5.8 / 22.3 ; 5.7 / 21.9 | 0.8 | 21.5 / 22.5 | 4.5 / 4.8 | 4.8 / 5.2 ; 4.7 / 5.1 | 0.155 / 0.156 |
| 10:512:0 | 40.3 / 40.5 | 47.7 / 47.8 | 19.6 | 0.4 / 5.9 | 0.4 | 8.7 / 9.1 ; 8.7 / 9.3 | 4.4 / 4.6 ; 4.5 / 4.7 | 4.7 / 5.0 ; 4.7 / 5.1 | 0.181 |
| 10:1:0 | 20.7 | - | 19.6 | 0.0 / 0.0 | 0.0 | 4.6 / 4.9 | 4.5 / 4.8 | 4.9 / 9.6 ; 4.8 / 5.6 | 0.378 / 0.374 |
| 6:7936:0 | 472.8 / 472.7 | 619.6 / 619.2 | 19.8 / 19.9 | 0.1 / 0.2 | 3.3 | 112.4 / 115.7 ; 112.4 / 114.8 | 4.5 / 4.6 | 4.8 / 5.0 ; 4.8 / 4.9 | 0.640 |
| 6:2048:0 | 131.5 / 131.6 | 172.1 / 172.4 | 19.7 | 0.1 / 0.1 ; 0.1 / 0.2 | 1.1 | 31.8 / 32.6 ; 31.9 / 32.7 | 4.5 / 4.7 ; 4.4 / 4.6 | 4.7 / 5.1 ; 4.7 / 4.9 | 0.191 |
| 6:512:0 | 49.6 / 49.7 | 52.5 / 52.7 | 19.6 | 0.3 / 9.4 ; 0.3 / 9.3 | 0.5 | 11.2 / 11.7 ; 11.2 / 12.2 | 4.5 / 4.7 | 4.7 / 5.0 | 0.161 / 0.162 |
| 0:7936:0 | 1616.6 / 1621.4 | 2074.7 / 2079.8 | 19.8 | 0.1 / 0.1 ; 0.1 / 0.2 | 9.3 / 9.2 | 325.2 / 335.1 ; 325.8 / 335.8 | 4.6 / 4.7 | 4.9 / 5.0 ; 4.9 / 5.1 | 2.103 / 2.108 |
| 0:2048:0 | 363.8 / 362.0 | 475.8 / 474.2 | 19.9 | 0.1 / 0.1 ; 0.1 / 0.2 | 2.6 / 2.7 | 85.0 / 87.3 ; 85.3 / 87.1 | 4.5 / 4.6 | 4.8 / 5.0 ; 4.8 / 4.9 | 0.496 / 0.494 |
| 0:512:0 | 101.3 | 132.3 | 19.6 | 0.2 / 0.2 | 0.9 | 24.4 / 25.9 ; 24.3 / 25.1 | 4.5 / 4.6 | 4.7 / 5.0 ; 4.7 / 4.9 | 0.155 |
| 0:1:0 | 21.2 | - | 19.6 | 0.0 / 0.0 | 0.0 | 4.8 / 5.1 | 4.5 / 4.8 | 4.8 / 6.4 ; 4.8 / 6.8 | 0.248 / 0.249 |
| 10:max:1 | 338.3 / 337.2 | 496.3 / 494.9 | 19.8 | 0.1 / 0.2 | 3.9 | 131.0 / 134.6 ; 131.1 / 134.0 | 4.5 / 4.7 ; 4.5 / 4.6 | 4.8 / 5.0 ; 4.8 / 4.9 | 0.519 / 0.518 |
| 10:max:2 | 412.7 / 410.5 | 701.5 / 699.8 | 19.7 / 19.8 | 0.1 / 0.1 ; 0.1 / 0.2 | 7.5 | 253.1 / 259.3 ; 253.6 / 259.6 | 4.6 / 4.7 ; 4.5 / 4.6 | 4.9 / 5.0 ; 4.8 / 4.9 | 0.729 / 0.727 |
| 10:7936:0r | 299.2 / 297.9 | 351.3 / 350.2 | 19.9 / 19.8 | 0.1 / 0.2 | 2.1 / 2.2 | 69.9 / 70.8 ; 70.1 / 71.0 | 4.4 / 4.6 | 4.7 / 5.0 ; 4.7 / 4.8 | 0.372 / 0.371 |
| 10:512:0r | 40.4 | 45.1 | 19.5 | 0.5 / 8.6 ; 0.5 / 8.8 | 0.4 | 8.6 / 8.8 ; 8.6 / 9.1 | 4.4 / 4.7 ; 4.4 / 4.6 | 4.7 / 5.1 ; 4.6 / 4.9 | 0.164 / 0.163 |
| 6:2048:0r | 131.0 / 130.2 | 153.9 / 154.1 | 19.7 / 19.6 | 0.1 / 0.2 | 1.1 | 31.4 / 31.7 ; 31.4 / 32.0 | 4.4 / 4.5 | 4.6 / 4.8 ; 4.6 / 5.0 | 0.174 |
| 0:7936:0r | 1625.9 / 1620.5 | 1899.3 / 1894.6 | 19.8 | 0.1 / 0.1 ; 0.1 / 0.2 | 9.4 | 319.4 / 325.3 ; 319.6 / 326.0 | 4.5 / 4.8 | 4.8 / 5.2 | 1.928 / 1.924 |

### Variant C: worker on core 2, SCHED_FIFO 60

| case | core 3 (RX) | core 2 | core 1 | core 0 | verdict core 2 / core 3 | idle chain (row 1 <= 0.25) | RT s core 2 / core 3 | I/O late max / p99.99 ms | backlog max s | dropped | data / ACK decoded of sent |
|---|---|---|---|---|---|---|---|---|---|---|---|
| idle | 0.261 / 0.262 | 0.020 | 0.50 | 0.50 | PASS / PASS | 0.259 / 0.260 (>) | 0.02 / 0.36 | 0.05 / 0.10 | 0.044 / 0.045 | 0 / 0 | 0/0, 0/0 ; 0/0, 0/0 |
| 10:7936:0 | 0.301 / 0.302 | 0.603 | 0.50 | 0.50 | PASS / PASS | 0.238 | 0.78 / 0.34 | 0.12 / 0.20 ; 0.08 / 0.10 | 0.088 | 0 / 0 | 14/14, 14/14 ; 14/14, 14/14 |
| 10:2048:0 | 0.491 | 0.515 | 0.50 | 0.50 | PASS / PASS | 0.329 (>) | 0.61 / 0.55 | 0.09 / 0.10 ; 0.10 / 0.20 | 0.085 | 0 / 0 | 37/37, 37/37 ; 37/37, 37/37 |
| 10:512:0 | 0.731 | 0.425 | 0.50 / 0.49 | 0.50 | PASS / tight | 0.449 (>) | 0.48 / 0.81 | 0.10 / 0.10 ; 0.07 / 0.10 | 0.091 | 0 / 0 | 65/65, 65/65 ; 65/65, 65/65 |
| 10:1:0 | 0.929 / 0.931 | 0.125 / 0.126 | 0.50 / 0.49 | 0.50 | PASS / FAIL | 0.542 / 0.544 (>) | 0.13 / 0.99 / 0.95 | 0.11 / 0.10 ; 0.06 / 0.10 | 0.516 / 0.531 | 0 / 0 | 86/86, 86/86 ; 86/86, 86/86 |
| 6:7936:0 | 0.263 | 0.596 / 0.597 | 0.50 | 0.49 / 0.50 | PASS / PASS | 0.221 | 0.72 / 0.33 | 0.10 / 0.10 | 0.082 | 0 / 0 | 9/9, 9/9 ; 9/9, 9/9 |
| 6:2048:0 | 0.402 / 0.403 | 0.537 / 0.535 | 0.50 / 0.49 | 0.50 | PASS / PASS | 0.284 (>) | 0.64 / 0.46 | 0.12 / 0.20 ; 0.07 / 0.10 | 0.081 | 0 / 0 | 27/27, 27/27 ; 27/27, 27/27 |
| 6:512:0 | 0.643 / 0.644 | 0.442 | 0.50 | 0.50 | PASS / PASS | 0.401 / 0.402 (>) | 0.50 / 0.70 | 0.11 / 0.20 ; 0.07 / 0.10 | 0.084 / 0.085 | 0 / 0 | 56/56, 56/56 ; 56/56, 56/56 |
| 0:7936:0 | 0.212 / 0.214 | 0.666 / 0.672 | 0.50 / 0.48 | 0.49 | PASS / PASS | 0.195 / 0.197 | 1.00 / 0.99 / 0.39 | 48.95 / 30.10 ; 49.02 / 30.10 | 0.045 | 0 / 0 | 4/4, 4/4 ; 4/4, 4/4 |
| 0:2048:0 | 0.277 | 0.587 / 0.588 | 0.50 | 0.50 | PASS / PASS | 0.225 | 0.76 / 0.36 | 0.09 / 0.10 ; 0.13 / 0.20 | 0.082 | 0 / 0 | 12/12, 12/12 ; 12/12, 12/12 |
| 0:512:0 | 0.445 / 0.444 | 0.503 / 0.502 | 0.50 | 0.50 | PASS / PASS | 0.303 / 0.302 (>) | 0.57 / 0.47 / 0.46 | 0.08 / 0.10 ; 0.07 / 0.10 | 0.081 | 0 / 0 | 32/32, 32/32 ; 32/32, 32/32 |
| 0:1:0 | 0.899 / 0.900 | 0.126 | 0.50 | 0.50 | PASS / tight | 0.515 / 0.516 (>) | 0.13 / 0.14 / 0.98 / 0.96 | 0.09 / 0.10 ; 0.06 / 0.10 | 0.268 / 0.293 | 0 / 0 | 85/85, 85/85 ; 85/85, 85/85 |
| 10:max:1 | 0.249 | 0.421 | 0.50 | 0.50 | PASS / PASS | 0.213 / 0.214 | 0.52 / 0.36 | 0.09 / 0.10 ; 0.08 / 0.10 | 0.089 / 0.088 | 0 / 0 | 8/8, 8/8 ; 8/8, 8/8 |
| 10:max:2 | 0.218 | 0.320 / 0.321 | 0.50 | 0.50 | PASS / PASS | 0.199 | 0.71 / 0.36 | 0.09 / 0.10 ; 0.10 / 0.10 | 0.085 | 0 / 0 | 4/4, 4/4 ; 4/4, 4/4 |
| 10:7936:0r | 0.271 / 0.272 | 0.535 | 0.50 | 0.50 | PASS / PASS | 0.223 | 0.70 / 0.71 / 0.32 | 0.09 / 0.10 ; 0.08 / 0.10 | 0.082 | 0 / 0 | 14/14, 7/7 ; 14/14, 7/7 |
| 10:512:0r | 0.596 / 0.597 | 0.377 | 0.50 | 0.50 | PASS / PASS | 0.381 / 0.383 (>) | 0.42 / 0.70 | 0.08 / 0.10 ; 0.10 / 0.10 | 0.099 / 0.100 | 0 / 0 | 64/64, 32/32 ; 64/64, 32/32 |
| 6:2048:0r | 0.357 / 0.356 | 0.473 / 0.474 | 0.49 / 0.50 | 0.50 / 0.49 | PASS / PASS | 0.267 / 0.266 (>) | 0.59 / 0.42 | 0.07 / 0.10 ; 0.08 / 0.10 | 0.081 | 0 / 0 | 28/28, 14/14 ; 28/28, 14/14 |
| 0:7936:0r | 0.208 / 0.206 | 0.588 / 0.591 | 0.50 | 0.50 / 0.49 | PASS / PASS | 0.193 / 0.192 | 1.00 / 0.99 / 0.38 / 0.39 | 49.54 / 30.10 ; 48.80 / 30.10 | 0.045 | 0 / 0 | 4/4, 2/2 ; 4/4, 2/2 |

| case | decode on the worker CPU ms (data) | worker wall ms (data) | ACK decode ms | queue wait ms mean / max | copy ms | data build ms mean / max | ACK build ms mean / max | ack_after_decode ms mean / max | data latency s (burst end to decoded) |
|---|---|---|---|---|---|---|---|---|---|
| 10:7936:0 | 294.8 / 294.9 | 383.0 / 382.9 | 19.9 | 0.1 / 0.1 | 2.2 / 2.1 | 70.6 / 72.3 ; 70.6 / 72.1 | 4.5 / 4.7 ; 4.5 / 4.6 | 4.8 / 5.1 ; 4.8 / 5.0 | 0.410 / 0.409 |
| 10:2048:0 | 89.5 / 89.2 | 104.3 / 104.2 | 19.6 | 5.7 / 21.6 ; 5.7 / 22.1 | 0.8 | 21.5 / 22.4 ; 21.4 / 22.2 | 4.5 / 4.8 | 4.7 / 5.2 ; 4.7 / 5.3 | 0.154 |
| 10:512:0 | 40.1 | 46.8 / 46.6 | 19.6 | 0.3 / 6.2 ; 0.3 / 5.8 | 0.4 | 8.7 / 9.2 ; 8.7 / 9.1 | 4.4 / 4.7 ; 4.4 / 4.8 | 4.7 / 5.0 ; 4.7 / 5.2 | 0.180 |
| 10:1:0 | 20.8 | - | 19.6 | 0.0 / 0.0 | 0.0 | 4.6 / 4.9 ; 4.6 / 5.0 | 4.5 / 4.9 ; 4.5 / 4.8 | 4.8 / 7.1 ; 4.8 / 8.7 | 0.373 / 0.394 |
| 6:7936:0 | 465.5 / 466.3 | 605.9 / 607.0 | 19.9 | 0.1 / 0.1 | 3.3 | 112.1 / 114.4 ; 112.0 / 115.2 | 4.5 / 4.6 ; 4.5 / 4.7 | 4.8 / 4.9 ; 4.8 / 5.0 | 0.626 / 0.628 |
| 6:2048:0 | 130.1 / 129.9 | 169.5 / 169.0 | 19.7 | 0.1 / 0.2 ; 0.1 / 0.1 | 1.1 | 31.7 / 32.5 | 4.5 / 4.8 ; 4.5 / 4.6 | 4.7 / 5.1 ; 4.7 / 4.9 | 0.188 |
| 6:512:0 | 49.3 | 51.8 / 51.7 | 19.6 | 0.3 / 9.5 | 0.5 | 11.2 / 11.7 ; 11.2 / 11.9 | 4.5 / 4.7 | 4.7 / 5.0 | 0.161 |
| 0:7936:0 | 1600.5 / 1598.4 | 2085.8 / 2085.0 | 19.8 | 0.1 / 0.1 | 9.3 | 324.2 / 333.7 ; 328.8 / 340.7 | 4.6 / 4.8 | 4.9 / 5.1 ; 4.8 / 5.1 | 2.114 |
| 0:2048:0 | 356.3 / 357.1 | 463.1 / 464.2 | 19.9 | 0.1 / 0.1 | 2.7 / 2.6 | 84.9 / 87.2 | 4.5 / 4.6 ; 4.5 / 4.7 | 4.8 / 4.9 ; 4.8 / 5.0 | 0.483 / 0.484 |
| 0:512:0 | 100.4 / 100.2 | 130.4 / 130.1 | 19.6 | 0.1 / 0.1 ; 0.1 / 0.2 | 0.9 | 24.3 / 25.7 ; 24.3 / 25.4 | 4.4 / 4.6 | 4.7 / 4.9 ; 4.7 / 5.0 | 0.153 |
| 0:1:0 | 21.2 | - | 19.6 | 0.0 / 0.0 | 0.0 | 4.8 / 5.0 ; 4.8 / 5.1 | 4.5 / 4.7 ; 4.5 / 4.8 | 5.0 / 9.5 ; 4.9 / 8.7 | 0.243 / 0.249 |
| 10:max:1 | 334.6 / 333.9 | 487.8 / 487.5 | 19.8 | 0.1 / 0.1 | 3.9 | 130.4 / 133.0 ; 130.5 / 133.1 | 4.5 / 4.6 | 4.8 / 4.9 | 0.511 |
| 10:max:2 | 406.1 / 406.6 | 689.7 / 690.7 | 19.8 | 0.1 / 0.1 | 7.5 / 7.6 | 252.3 / 258.6 ; 252.6 / 258.6 | 4.5 / 4.6 | 4.8 / 4.9 | 0.717 / 0.718 |
| 10:7936:0r | 295.1 / 295.3 | 343.9 / 344.0 | 19.8 / 19.9 | 0.1 / 0.1 ; 0.1 / 0.2 | 2.2 / 2.1 | 69.6 / 69.8 ; 69.5 / 69.7 | 4.4 / 4.5 ; 4.4 / 4.4 | 4.6 / 4.8 ; 4.7 / 4.8 | 0.364 / 0.365 |
| 10:512:0r | 40.0 | 44.2 / 44.3 | 19.5 | 0.4 / 8.1 ; 0.4 / 8.6 | 0.4 | 8.6 / 8.8 ; 8.6 / 8.9 | 4.4 / 4.6 ; 4.4 / 4.7 | 4.6 / 5.0 | 0.162 / 0.163 |
| 6:2048:0r | 129.8 / 130.3 | 151.4 / 151.9 | 19.6 | 0.1 / 0.1 | 1.1 | 31.3 / 32.0 ; 31.4 / 31.8 | 4.4 / 4.6 | 4.6 / 5.0 ; 4.6 / 4.9 | 0.171 / 0.172 |
| 0:7936:0r | 1606.1 / 1612.8 | 1908.5 / 1916.2 | 19.9 / 19.8 | 0.1 / 0.1 | 9.5 / 9.4 | 318.8 / 324.5 ; 318.2 / 324.3 | 4.5 / 4.6 | 4.7 / 4.9 ; 4.7 / 5.0 | 1.938 / 1.945 |

### Variant S: single thread, decode on core 3 (the configuration of task 0076, same tool)

| case | core 3 (RX) | core 2 | core 1 | core 0 | verdict core 2 / core 3 | idle chain (row 1 <= 0.25) | RT s core 2 / core 3 | I/O late max / p99.99 ms | backlog max s | dropped | data / ACK decoded of sent |
|---|---|---|---|---|---|---|---|---|---|---|---|
| idle | 0.262 / 0.261 | 0.021 / 0.020 | 0.50 | 0.50 / 0.49 | PASS / PASS | 0.260 / 0.259 (>) | 0.02 / 0.36 | 0.06 / 0.10 ; 0.04 / 0.10 | 0.045 / 0.044 | 0 / 0 | 0/0, 0/0 ; 0/0, 0/0 |
| 10:7936:0 | 0.711 / 0.710 | 0.171 | 0.50 / 0.49 | 0.49 / 0.50 | PASS / tight | 0.233 / 0.232 | 0.20 / 0.86 | 0.07 / 0.10 ; 0.08 / 0.10 | 0.291 | 0 / 0 | 14/14, 14/14 ; 14/14, 14/14 |
| 10:2048:0 | 0.811 / 0.813 | 0.157 / 0.155 | 0.50 / 0.49 | 0.49 / 0.50 | PASS / tight | 0.326 / 0.327 (>) | 0.17 / 0.92 | 0.13 / 0.20 ; 0.06 / 0.10 | 0.137 / 0.135 | 0 / 0 | 37/37, 37/37 ; 37/37, 37/37 |
| 10:512:0 | 0.864 / 0.863 | 0.137 | 0.50 | 0.49 / 0.50 | PASS / tight | 0.448 / 0.447 (>) | 0.15 / 0.94 | 0.07 / 0.10 | 0.135 / 0.134 | 0 / 0 | 65/65, 65/65 ; 65/65, 65/65 |
| 10:1:0 | 0.928 | 0.125 | 0.50 | 0.49 / 0.50 | PASS / FAIL | 0.541 (>) | 0.13 / 0.95 | 0.09 / 0.10 ; 0.08 / 0.10 | 0.511 / 0.512 | 0 / 0 | 86/86, 86/86 ; 86/86, 86/86 |
| 6:7936:0 | 0.663 / 0.664 | 0.173 | 0.50 | 0.49 / 0.50 | PASS / PASS | 0.214 | 0.24 / 0.77 | 0.10 / 0.10 ; 0.11 / 0.20 | 0.459 / 0.461 | 0 / 0 | 9/9, 9/9 ; 9/9, 9/9 |
| 6:2048:0 | 0.761 | 0.160 | 0.49 | 0.50 | PASS / tight | 0.281 / 0.282 (>) | 0.19 / 0.86 | 0.08 / 0.10 ; 0.06 / 0.10 | 0.133 / 0.131 | 0 / 0 | 27/27, 27/27 ; 27/27, 27/27 |
| 6:512:0 | 0.810 / 0.811 | 0.140 | 0.49 | 0.50 | PASS / tight | 0.400 / 0.401 (>) | 0.15 / 0.89 | 0.06 / 0.10 ; 0.08 / 0.10 | 0.123 | 0 / 0 | 56/56, 56/56 ; 56/56, 56/56 |
| 0:7936:0 | 0.662 / 0.661 | 0.192 | 0.50 | 0.50 | PASS / PASS | 0.188 / 0.187 | 0.40 / 1.00 | 0.20 / 0.20 ; 0.18 / 0.20 | 1.609 | 0 / 0 | 4/4, 4/4 ; 4/4, 4/4 |
| 0:2048:0 | 0.672 / 0.671 | 0.170 | 0.50 | 0.49 / 0.50 | PASS / PASS | 0.220 / 0.219 | 0.22 / 0.81 / 0.80 | 0.11 / 0.20 | 0.353 | 0 / 0 | 12/12, 12/12 ; 12/12, 12/12 |
| 0:512:0 | 0.778 / 0.777 | 0.151 / 0.152 | 0.49 / 0.50 | 0.50 | PASS / tight | 0.299 (>) | 0.16 / 0.87 / 0.86 | 0.07 / 0.10 | 0.122 | 0 / 0 | 32/32, 32/32 ; 32/32, 32/32 |
| 0:1:0 | 0.902 / 0.900 | 0.126 | 0.49 | 0.50 | PASS / FAIL | 0.518 / 0.516 (>) | 0.14 / 0.13 / 0.98 | 0.07 / 0.10 ; 0.06 / 0.10 | 0.316 / 0.300 | 0 / 0 | 85/85, 85/85 ; 85/85, 85/85 |
| 10:max:1 | 0.491 / 0.490 | 0.166 | 0.50 / 0.49 | 0.49 / 0.50 | PASS / PASS | 0.209 | 0.18 / 0.57 | 0.09 / 0.10 | 0.335 / 0.333 | 0 / 0 | 8/8, 8/8 ; 8/8, 8/8 |
| 10:max:2 | 0.356 | 0.174 | 0.49 / 0.50 | 0.50 | PASS / PASS | 0.196 | 0.31 / 0.71 | 0.07 / 0.10 | 0.404 / 0.406 | 0 / 0 | 4/4, 4/4 ; 4/4, 4/4 |
| 10:7936:0r | 0.677 | 0.103 | 0.49 | 0.50 | PASS / PASS | 0.218 | 0.11 / 0.80 | 0.07 / 0.10 | 0.292 / 0.291 | 0 / 0 | 14/14, 7/7 ; 14/14, 7/7 |
| 10:512:0r | 0.727 / 0.726 | 0.095 | 0.49 / 0.50 | 0.50 | PASS / tight | 0.380 / 0.379 (>) | 0.10 / 0.84 | 0.06 / 0.10 ; 0.07 / 0.10 | 0.123 | 0 / 0 | 64/64, 32/32 ; 64/64, 32/32 |
| 6:2048:0r | 0.711 | 0.098 | 0.49 / 0.50 | 0.50 | PASS / tight | 0.263 (>) | 0.11 / 0.79 / 0.80 | 0.07 / 0.10 | 0.132 / 0.131 | 0 / 0 | 28/28, 14/14 ; 28/28, 14/14 |
| 0:7936:0r | 0.655 / 0.654 | 0.110 | 0.50 | 0.49 / 0.50 | PASS / PASS | 0.185 / 0.184 | 0.39 / 1.00 | 0.14 / 0.20 ; 0.16 / 0.20 | 1.613 | 0 / 0 | 4/4, 2/2 ; 4/4, 2/2 |

| case | decode on the worker CPU ms (data) | worker wall ms (data) | ACK decode ms | queue wait ms mean / max | copy ms | data build ms mean / max | ACK build ms mean / max | ack_after_decode ms mean / max | data latency s (burst end to decoded) |
|---|---|---|---|---|---|---|---|---|---|
| 10:7936:0 | 287.0 / 286.9 | - | 19.6 / 19.5 | 0.0 / 0.0 | 0.0 | 71.7 / 74.0 ; 71.7 / 73.5 | 4.6 / 4.8 | 5.0 / 5.1 ; 5.0 / 5.2 | 0.311 |
| 10:2048:0 | 86.8 / 87.0 | - | 19.5 / 19.6 | 0.0 / 0.0 | 0.0 | 21.6 / 22.2 ; 21.6 / 22.4 | 4.6 / 4.8 | 5.0 / 5.3 ; 4.9 / 5.3 | 0.125 |
| 10:512:0 | 38.8 | - | 19.6 | 0.0 / 0.0 | 0.0 | 8.7 / 9.1 ; 8.7 / 9.2 | 4.5 / 4.8 | 5.4 / 12.8 ; 5.5 / 14.0 | 0.158 |
| 10:1:0 | 20.8 | - | 19.6 | 0.0 / 0.0 | 0.0 | 4.6 / 4.9 ; 4.6 / 5.0 | 4.5 / 4.7 ; 4.5 / 4.9 | 4.9 / 8.8 ; 4.8 / 8.7 | 0.374 / 0.379 |
| 6:7936:0 | 454.5 / 456.0 | - | 19.6 | 0.0 / 0.0 | 0.0 | 113.8 / 116.7 ; 113.8 / 116.8 | 4.6 / 4.8 | 5.0 / 5.1 ; 5.0 / 5.2 | 0.472 / 0.473 |
| 6:2048:0 | 127.0 / 126.7 | - | 19.6 / 19.5 | 0.0 / 0.0 | 0.0 | 32.3 / 33.2 | 4.6 / 4.9 ; 4.6 / 4.8 | 5.0 / 5.4 ; 5.0 / 5.2 | 0.144 |
| 6:512:0 | 47.6 / 47.7 | - | 19.6 | 0.0 / 0.0 | 0.0 | 11.2 / 11.7 ; 11.2 / 11.8 | 4.6 / 5.0 ; 4.6 / 4.8 | 4.9 / 5.4 ; 4.9 / 5.3 | 0.138 |
| 0:7936:0 | 1557.1 / 1556.7 | - | 19.5 / 19.6 | 0.0 / 0.0 | 0.0 | 330.5 / 340.6 ; 330.2 / 339.9 | 4.7 / 4.8 | 5.1 / 5.2 | 1.625 / 1.600 |
| 0:2048:0 | 346.6 / 346.0 | - | 19.5 | 0.0 / 0.0 | 0.0 | 86.4 / 88.6 ; 86.5 / 89.7 | 4.7 / 4.8 ; 4.6 / 4.8 | 5.0 / 5.2 | 0.364 / 0.363 |
| 0:512:0 | 97.9 / 97.7 | - | 19.5 | 0.0 / 0.0 | 0.0 | 24.7 / 26.0 ; 24.7 / 25.4 | 4.6 / 4.8 ; 4.6 / 4.9 | 5.0 / 5.2 ; 5.0 / 5.3 | 0.119 |
| 0:1:0 | 21.2 | - | 19.6 | 0.0 / 0.0 | 0.0 | 4.8 / 5.0 ; 4.8 / 5.1 | 4.5 / 4.8 ; 4.5 / 4.7 | 4.8 / 8.3 ; 4.9 / 8.8 | 0.259 / 0.249 |
| 10:max:1 | 329.4 / 327.8 | - | 19.5 | 0.0 / 0.0 | 0.0 | 132.6 / 135.9 ; 132.5 / 135.8 | 4.7 / 4.8 ; 4.7 / 4.9 | 5.0 / 5.2 ; 5.0 / 5.4 | 0.349 / 0.347 |
| 10:max:2 | 399.7 / 400.4 | - | 19.5 / 19.6 | 0.0 / 0.0 | 0.0 | 254.9 / 259.6 ; 255.2 / 260.8 | 4.7 / 4.8 | 5.1 / 5.2 | 0.419 / 0.420 |
| 10:7936:0r | 285.4 | - | 19.5 | 0.0 / 0.0 | 0.0 | 70.5 / 71.1 ; 70.6 / 71.0 | 4.5 / 4.6 | 4.9 / 4.9 | 0.304 |
| 10:512:0r | 38.8 | - | 19.5 | 0.0 / 0.0 | 0.0 | 8.6 / 9.0 | 4.5 / 4.7 | 5.1 / 13.7 ; 5.1 / 13.9 | 0.140 / 0.139 |
| 6:2048:0r | 125.9 / 125.7 | - | 19.6 | 0.0 / 0.0 | 0.0 | 31.9 / 32.1 ; 31.8 / 32.0 | 4.5 / 4.8 ; 4.5 / 4.7 | 4.9 / 5.3 ; 4.9 / 5.1 | 0.144 |
| 0:7936:0r | 1551.0 / 1549.9 | - | 19.6 / 19.5 | 0.0 / 0.0 | 0.0 | 324.0 / 334.2 ; 324.7 / 335.7 | 4.6 / 4.7 | 4.9 / 5.0 ; 4.9 / 5.1 | 1.595 / 1.594 |

### What the tables say, per variant (facts, nothing chosen)

* **A (worker SCHED_OTHER, core 2).** Core 2 0.125 - 0.680 (0:7936:0 0.678 / 0.680, 10:7936:0 0.612 / 0.613), all within the target 0.70. Core 3 (RX): 0.206 - 0.302 for the 7936 B cells, 0.277 - 0.729 for 2048 / 512 B (10:512:0 0.728 / 0.729: tight), **10:1:0 0.928 / 0.930 (FAIL, above the hard limit 0.90 in both passes)** and **0:1:0 0.899 / 0.900 (at the limit: tight in pass 1, 0.9004 in pass 2)**. Cases above 0.70 on core 3: 3 of 17 (10:512:0, 10:1:0, 0:1:0). RT second: core 2 0.107 - 0.396 (highest 0:7936:0), never above 0.95; **core 3: 0.316 - 0.809 for all cells except the 1-byte cases, 10:1:0 0.952 / 1.000 and 0:1:0 0.957 / 0.978** (above 0.95; 1.000 is the RT throttle of 950 ms per second at the RX thread's FIFO priority). Highest 1 s of all threads on core 2 (including the non-RT worker): **1.000 for 0:7936:0 and 0:7936:0r**, 0.792 for 10:7936:0. Ring backlog 0.043 - 0.101 s for every case except the 1-byte ones; **10:1:0 0.508 / 0.521 s, 3 / 6 blocks over the 0.5 s cap** (0:1:0 0.293 / 0.298 s); data latency (burst end to decoded) 0.378 / 0.374 s for 10:1:0. Queue: one waiting burst at most, queue wait mean 0.0 - 5.8 ms, maximum 22.3 ms, 0 dropped. I/O proxy lateness 0.05 - 0.15 ms maximum in all 36 results, 0 wake-ups above 5 ms. TX: ACK build 4.4 - 4.8 ms, `ack_after_decode_ms` mean 4.6 - 4.9 ms, maximum 5.2 ms for the cases decoded on the worker and 9.6 ms for the 1-byte cases (decoded on core 3).
* **C (worker SCHED_FIFO 60, core 2).** Core 2 0.125 - 0.672, core 3 as in A (0.206 - 0.731; 1-byte 10:1:0 0.929 / 0.931, 0:1:0 0.899 / 0.900). **RT second core 2: 0.42 - 0.78 for the cells that decode on the worker, 1.000 / 0.994 (0:7936:0) and 1.000 / 0.993 (0:7936:0r): above 0.95** because the worker's 1.6 s FIFO decode is now in the RT sum. In exactly these two cases (both passes) the **I/O proxy lateness is 48.8 - 49.5 ms maximum, 99.99 % bin 30.1 ms, 273 - 283 wake-ups per result above 5 ms** (all other 32 results: 0.04 - 0.13 ms; the 49 ms is of the size of the throttling gap of the real-time runtime limit, 950 ms of 1000 ms, on a core where FIFO threads use 0.99 - 1.00 of a second). Core-3 RT second as in A (1-byte cases 0.952 - 0.992). Backlog 0.043 - 0.100 s except 10:1:0 0.516 / 0.531 s (4 / 14 blocks over the cap). 0 dropped, all decoded. Worker wall time 1.09 - 1.77 times the stand-alone call (section 3).
* **S (single thread, decode on core 3).** Core 2 0.095 - 0.192 (TX build and I/O proxy only); core 3 0.261 - 0.928: 0.654 - 0.664 for the QPSK 7936 B cells, 0.711 (10:7936:0), 0.811 / 0.813 (10:2048:0), 0.863 / 0.864 (10:512:0), **0.928 (10:1:0, FAIL)**, **0.902 / 0.900 (0:1:0, FAIL pass 1, 0.9004 pass 2)**; above 0.70 in 10 of 17 exchange cases (10:7936, 10:2048, 10:512, 6:2048, 6:512, 0:512, 10:512r, 6:2048r tight; 10:1:0 and 0:1:0 FAIL). **Core-3 RT second 1.000 for 0:7936:0 and 0:7936:0r (both passes; the 1.6 s decode at FIFO 70), 0.919 - 0.942 for 10:2048:0 and 10:512:0, 0.952 for 10:1:0, 0.977 / 0.981 for 0:1:0**, 0.57 - 0.89 for the others; core-2 RT second at most 0.403. **Backlog 1.609 / 1.609 s for 0:7936:0 and 1.613 / 1.613 s for 0:7936:0r (256 - 262 blocks over the 0.5 s cap)**, 10:1:0 0.511 / 0.513 s (3 / 4 blocks over), every other case 0.044 - 0.461 s. I/O lateness at most 0.20 ms. `ack_after_decode_ms` mean 4.8 - 5.5 ms, maximum up to 14.0 ms. All decoded.
* **All variants, 10:1:0:** core 3 0.928 - 0.931, the highest RT second of core 3 0.95 - 1.00 and the backlog 0.51 - 0.53 s (over the 0.5 s cap by 3 - 14 blocks) are the same in A, C and S, because the 1-byte bursts are decoded by the probe instance on core 3 in every variant (342 of 342 per section in A and C); the worker does not touch them. 0:1:0 is 0.899 - 0.902 with the RT second 0.957 - 0.981 and a backlog of 0.27 - 0.32 s.

### K: worker on core 1 instead of core 2 (0:7936:0, both passes), against A (rerun)

| variant, pass | core 0 | core 1 | core 2 | core 3 (RX) | worker CPU ms | worker wall ms | data latency s | queue wait ms mean / max | ack_after_decode ms mean / max | RT s core 2 | highest 1 s of all threads, core 1 / core 2 | I/O late max ms | backlog max s | decoded |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A, pass 1 | 0.499 | 0.493 | 0.678 | 0.212 | 1617 | 2075 | 2.103 | 0.1 / 0.1 | 4.9 / 5.0 | 0.396 | 0.500 / 1.000 | 0.12 | 0.045 | 4/4, 4/4 |
| A, pass 2 | 0.493 | 0.500 | 0.680 | 0.213 | 1621 | 2080 | 2.108 | 0.1 / 0.2 | 4.9 / 5.1 | 0.396 | 0.501 / 1.000 | 0.10 | 0.045 | 4/4, 4/4 |
| K, pass 1 | 0.496 | 0.860 | 0.193 | 0.212 | 1614 | 2469 | 2.499 | 1.1 / 4.2 | 4.9 / 5.1 | 0.394 | 0.999 / 0.394 | 0.18 | 0.044 | 4/4, 4/4 |
| K, pass 2 | 0.496 | 0.860 | 0.193 | 0.212 | 1609 | 2496 | 2.536 | 10.8 / 22.9 | 178.2 / 358.0 | 0.394 | 0.999 / 0.394 | 0.16 | 0.043 | 4/4, 4/4 |

Facts: with the worker on core 1 core 2 carries only TX build and the I/O proxy (0.193; RT second 0.394 = TX build burst), the worker's CPU time per decode is the same (1609 - 1614 ms against 1617 - 1621 ms in the A rerun), the **wall time rises to 2469 / 2496 ms (A rerun: 2075 / 2080 ms)** because the worker shares core 1 with the housekeeping busy loop (core 1 load 0.860 = worker 0.48 + busy loop about 0.38 (the busy loops together are 0.877 against 0.99 in A); all threads together 0.999 in the busiest second) and the monitor thread; data latency (burst end to decoded) 2.499 / 2.536 s (A rerun: 2.103 / 2.108 s). Queue wait 1.1 / 4.2 ms mean / max in pass 1 and 10.8 / 22.9 ms in pass 2. **In pass 2 `ack_after_decode_ms` is 178.2 mean / 358.0 max (pass 1: 4.9 / 5.1)**: the ACK build started 0.18 s on average after the decode request; the cause is not visible in the log (K was run only in the first run and has no other case to compare with; pass 1 of the same cell does not show it) and the ACK was still decoded 4 / 4 on the receive side of the bench. I/O proxy lateness 0.18 / 0.16 ms, backlog 0.044 / 0.043 s, 0 dropped, 4 / 4 data and ACK decoded.

## 2. Headroom (item 3d)

Per case: load of each of the four cores (mean of both passes; core 3 = RX thread, now the tool's own number), the sum, what is left of the four cores (4 - sum) and per core (1 - load), the highest RT second of core 2 and of core 3, and the highest 1 s of all threads on core 2. The housekeeping threads on cores 0 and 1 are synthetic (0.50 each), so "left of 4" includes 1.0 of core that the test itself keeps busy: the real cores are core 2 and core 3.

| case | core 0 | core 1 | core 2 | core 3 (RX) | sum | left of 4 | left core 0 / 1 / 2 / 3 | highest RT second core 2 | highest RT second core 3 | highest 1 s of all threads core 2 |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| idle | 0.497 | 0.498 | 0.020 | 0.262 | 1.277 | 2.723 | 0.50 / 0.50 / 0.98 / 0.74 | 0.021 | 0.360 | 0.021 |
| 10:7936:0 | 0.495 | 0.498 | 0.613 | 0.302 | 1.908 | 2.092 | 0.50 / 0.50 / 0.39 / 0.70 | 0.202 | 0.344 | 0.792 |
| 10:2048:0 | 0.497 | 0.496 | 0.523 | 0.491 | 2.007 | 1.993 | 0.50 / 0.50 / 0.48 / 0.51 | 0.178 | 0.554 | 0.621 |
| 10:512:0 | 0.500 | 0.493 | 0.432 | 0.728 | 2.152 | 1.848 | 0.50 / 0.51 / 0.57 / 0.27 | 0.161 | 0.809 | 0.492 |
| 10:1:0 | 0.497 | 0.497 | 0.125 | 0.929 | 2.049 | 1.951 | 0.50 / 0.50 / 0.87 / 0.07 | 0.134 | 1.000 | 0.134 |
| 6:7936:0 | 0.498 | 0.495 | 0.608 | 0.262 | 1.862 | 2.138 | 0.50 / 0.51 / 0.39 / 0.74 | 0.240 | 0.327 | 0.735 |
| 6:2048:0 | 0.494 | 0.499 | 0.544 | 0.402 | 1.939 | 2.061 | 0.51 / 0.50 / 0.46 / 0.60 | 0.194 | 0.462 | 0.655 |
| 6:512:0 | 0.494 | 0.499 | 0.448 | 0.643 | 2.084 | 1.916 | 0.51 / 0.50 / 0.55 / 0.36 | 0.159 | 0.698 | 0.509 |
| 0:7936:0 | 0.496 | 0.496 | 0.679 | 0.212 | 1.883 | 2.117 | 0.50 / 0.50 / 0.32 / 0.79 | 0.396 | 0.391 | 1.000 |
| 0:2048:0 | 0.497 | 0.495 | 0.601 | 0.277 | 1.870 | 2.130 | 0.50 / 0.50 / 0.40 / 0.72 | 0.229 | 0.361 | 0.767 |
| 0:512:0 | 0.496 | 0.496 | 0.509 | 0.445 | 1.947 | 2.053 | 0.50 / 0.50 / 0.49 / 0.56 | 0.166 | 0.466 | 0.584 |
| 0:1:0 | 0.497 | 0.498 | 0.126 | 0.900 | 2.020 | 1.980 | 0.50 / 0.50 / 0.87 / 0.10 | 0.140 | 0.978 | 0.140 |
| 10:max:1 | 0.497 | 0.497 | 0.427 | 0.249 | 1.669 | 2.331 | 0.50 / 0.50 / 0.57 / 0.75 | 0.187 | 0.359 | 0.525 |
| 10:max:2 | 0.496 | 0.498 | 0.324 | 0.219 | 1.537 | 2.463 | 0.50 / 0.50 / 0.68 / 0.78 | 0.312 | 0.357 | 0.728 |
| 10:7936:0r | 0.496 | 0.497 | 0.544 | 0.271 | 1.809 | 2.191 | 0.50 / 0.50 / 0.46 / 0.73 | 0.118 | 0.316 | 0.708 |
| 10:512:0r | 0.497 | 0.497 | 0.383 | 0.597 | 1.974 | 2.026 | 0.50 / 0.50 / 0.62 / 0.40 | 0.107 | 0.701 | 0.432 |
| 6:2048:0r | 0.495 | 0.499 | 0.481 | 0.356 | 1.831 | 2.169 | 0.50 / 0.50 / 0.52 / 0.64 | 0.121 | 0.418 | 0.595 |
| 0:7936:0r | 0.500 | 0.494 | 0.600 | 0.207 | 1.800 | 2.200 | 0.50 / 0.51 / 0.40 / 0.79 | 0.385 | 0.384 | 1.000 |

| case | core 0 | core 1 | core 2 | core 3 (RX) | sum | left of 4 | left core 0 / 1 / 2 / 3 | highest RT second core 2 | highest RT second core 3 | highest 1 s of all threads core 2 |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| idle | 0.498 | 0.498 | 0.020 | 0.262 | 1.278 | 2.722 | 0.50 / 0.50 / 0.98 / 0.74 | 0.021 | 0.361 | 0.021 |
| 10:7936:0 | 0.498 | 0.497 | 0.603 | 0.302 | 1.900 | 2.100 | 0.50 / 0.50 / 0.40 / 0.70 | 0.782 | 0.344 | 0.782 |
| 10:2048:0 | 0.499 | 0.496 | 0.515 | 0.491 | 2.002 | 1.998 | 0.50 / 0.50 / 0.48 / 0.51 | 0.613 | 0.553 | 0.613 |
| 10:512:0 | 0.500 | 0.495 | 0.425 | 0.731 | 2.150 | 1.850 | 0.50 / 0.51 / 0.58 / 0.27 | 0.483 | 0.809 | 0.483 |
| 10:1:0 | 0.500 | 0.495 | 0.125 | 0.930 | 2.051 | 1.949 | 0.50 / 0.50 / 0.87 / 0.07 | 0.133 | 0.992 | 0.133 |
| 6:7936:0 | 0.496 | 0.499 | 0.596 | 0.263 | 1.853 | 2.147 | 0.50 / 0.50 / 0.40 / 0.74 | 0.724 | 0.327 | 0.724 |
| 6:2048:0 | 0.498 | 0.497 | 0.536 | 0.402 | 1.934 | 2.066 | 0.50 / 0.50 / 0.46 / 0.60 | 0.643 | 0.461 | 0.643 |
| 6:512:0 | 0.496 | 0.499 | 0.442 | 0.644 | 2.081 | 1.919 | 0.50 / 0.50 / 0.56 / 0.36 | 0.501 | 0.699 | 0.501 |
| 0:7936:0 | 0.490 | 0.487 | 0.669 | 0.213 | 1.859 | 2.141 | 0.51 / 0.51 / 0.33 / 0.79 | 1.000 | 0.390 | 1.000 |
| 0:2048:0 | 0.495 | 0.500 | 0.588 | 0.277 | 1.860 | 2.140 | 0.50 / 0.50 / 0.41 / 0.72 | 0.757 | 0.362 | 0.757 |
| 0:512:0 | 0.496 | 0.500 | 0.502 | 0.444 | 1.942 | 2.058 | 0.50 / 0.50 / 0.50 / 0.56 | 0.574 | 0.465 | 0.574 |
| 0:1:0 | 0.496 | 0.500 | 0.126 | 0.900 | 2.021 | 1.979 | 0.50 / 0.50 / 0.87 / 0.10 | 0.140 | 0.979 | 0.140 |
| 10:max:1 | 0.495 | 0.500 | 0.421 | 0.249 | 1.665 | 2.335 | 0.50 / 0.50 / 0.58 / 0.75 | 0.518 | 0.359 | 0.518 |
| 10:max:2 | 0.497 | 0.498 | 0.320 | 0.218 | 1.534 | 2.466 | 0.50 / 0.50 / 0.68 / 0.78 | 0.715 | 0.358 | 0.715 |
| 10:7936:0r | 0.499 | 0.496 | 0.535 | 0.272 | 1.802 | 2.198 | 0.50 / 0.50 / 0.47 / 0.73 | 0.707 | 0.318 | 0.707 |
| 10:512:0r | 0.499 | 0.497 | 0.377 | 0.597 | 1.969 | 2.031 | 0.50 / 0.50 / 0.62 / 0.40 | 0.425 | 0.701 | 0.425 |
| 6:2048:0r | 0.497 | 0.497 | 0.474 | 0.356 | 1.824 | 2.176 | 0.50 / 0.50 / 0.53 / 0.64 | 0.588 | 0.417 | 0.588 |
| 0:7936:0r | 0.494 | 0.498 | 0.589 | 0.207 | 1.789 | 2.211 | 0.51 / 0.50 / 0.41 / 0.79 | 1.000 | 0.385 | 1.000 |

| case | core 0 | core 1 | core 2 | core 3 (RX) | sum | left of 4 | left core 0 / 1 / 2 / 3 | highest RT second core 2 | highest RT second core 3 | highest 1 s of all threads core 2 |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| idle | 0.497 | 0.498 | 0.021 | 0.261 | 1.276 | 2.724 | 0.50 / 0.50 / 0.98 / 0.74 | 0.021 | 0.361 | 0.021 |
| 10:7936:0 | 0.497 | 0.497 | 0.171 | 0.711 | 1.875 | 2.125 | 0.50 / 0.50 / 0.83 / 0.29 | 0.199 | 0.860 | 0.199 |
| 10:2048:0 | 0.497 | 0.497 | 0.156 | 0.812 | 1.962 | 2.038 | 0.50 / 0.50 / 0.84 / 0.19 | 0.171 | 0.922 | 0.171 |
| 10:512:0 | 0.496 | 0.499 | 0.137 | 0.863 | 1.996 | 2.004 | 0.50 / 0.50 / 0.86 / 0.14 | 0.150 | 0.942 | 0.150 |
| 10:1:0 | 0.497 | 0.498 | 0.125 | 0.928 | 2.048 | 1.952 | 0.50 / 0.50 / 0.88 / 0.07 | 0.132 | 0.952 | 0.132 |
| 6:7936:0 | 0.497 | 0.498 | 0.173 | 0.664 | 1.831 | 2.169 | 0.50 / 0.50 / 0.83 / 0.34 | 0.239 | 0.770 | 0.239 |
| 6:2048:0 | 0.500 | 0.494 | 0.160 | 0.761 | 1.915 | 2.085 | 0.50 / 0.51 / 0.84 / 0.24 | 0.189 | 0.858 | 0.189 |
| 6:512:0 | 0.500 | 0.494 | 0.140 | 0.810 | 1.946 | 2.054 | 0.50 / 0.51 / 0.86 / 0.19 | 0.153 | 0.888 | 0.153 |
| 0:7936:0 | 0.498 | 0.497 | 0.192 | 0.662 | 1.849 | 2.151 | 0.50 / 0.50 / 0.81 / 0.34 | 0.403 | 1.000 | 0.403 |
| 0:2048:0 | 0.495 | 0.499 | 0.170 | 0.671 | 1.836 | 2.164 | 0.50 / 0.50 / 0.83 / 0.33 | 0.225 | 0.807 | 0.225 |
| 0:512:0 | 0.498 | 0.497 | 0.152 | 0.778 | 1.924 | 2.076 | 0.50 / 0.50 / 0.85 / 0.22 | 0.162 | 0.865 | 0.162 |
| 0:1:0 | 0.500 | 0.495 | 0.126 | 0.901 | 2.022 | 1.978 | 0.50 / 0.51 / 0.87 / 0.10 | 0.139 | 0.981 | 0.139 |
| 10:max:1 | 0.497 | 0.497 | 0.166 | 0.491 | 1.651 | 2.349 | 0.50 / 0.50 / 0.83 / 0.51 | 0.182 | 0.566 | 0.182 |
| 10:max:2 | 0.500 | 0.495 | 0.174 | 0.356 | 1.525 | 2.475 | 0.50 / 0.51 / 0.83 / 0.64 | 0.308 | 0.713 | 0.308 |
| 10:7936:0r | 0.500 | 0.494 | 0.103 | 0.677 | 1.774 | 2.226 | 0.50 / 0.51 / 0.90 / 0.32 | 0.111 | 0.797 | 0.111 |
| 10:512:0r | 0.500 | 0.494 | 0.095 | 0.726 | 1.816 | 2.184 | 0.50 / 0.51 / 0.90 / 0.27 | 0.101 | 0.844 | 0.101 |
| 6:2048:0r | 0.498 | 0.497 | 0.098 | 0.711 | 1.804 | 2.196 | 0.50 / 0.50 / 0.90 / 0.29 | 0.113 | 0.796 | 0.113 |
| 0:7936:0r | 0.495 | 0.499 | 0.110 | 0.654 | 1.758 | 2.242 | 0.51 / 0.50 / 0.89 / 0.35 | 0.392 | 1.000 | 0.392 |

Highest RT second on cores 2 and 3 against the earlier jitter run (`threading-model.md` section 2 / budget row I/O: **0.58 on core 2, 0.61 on core 3**, step 8a of task 0065, 1 h):
* **Core 2:** A 0.396 at most (0.107 - 0.396), S 0.403 at most (below 0.58 everywhere); C 1.000 at most: 0.42 - 0.78 for the cases decoded on the worker (above 0.58 in 10:7936, 10:2048, 6:7936, 6:2048, 0:2048, 10:max:2, 10:7936:0r, 6:2048:0r, 0:7936 and 0:7936:0r, 0.59 - 1.00), 0.994 / 1.000 in 0:7936:0 and 0:7936:0r.
* **Core 3 (RX thread, now measured):** A and C: 0.316 - 0.809 (A), 0.317 - 0.809 (C) for all cells except the 1-byte cases, which have 0.952 - 1.000 (A: 10:1:0 0.952 / 1.000, 0:1:0 0.957 / 0.978; C: 10:1:0 0.952 / 0.992, 0:1:0 0.964 / 0.979); S: 1.000 in 0:7936:0 and 0:7936:0r, 0.92 - 0.94 in 10:2048:0 / 10:512:0, 0.95 - 0.98 in the 1-byte cases, 0.57 - 0.89 otherwise. Against 0.61: core 3 is above it in A and C in 10:512:0 (0.809), 6:512:0 (0.698), 10:512:0r (0.701) and the two 1-byte cases (0.95 - 1.00); in S in 16 of the 17 exchange cases (only 10:max:1, 0.566, is below).

### Arithmetic only: the two large cells if the CPU were 1.5 / 2 / 3 times faster

Assumption (arithmetic, no measurement): **all thread CPU times scale by 1 / factor** (decode, idle chain, TX build, I/O proxy), the stream and the exchange timing stay as in the test, the housekeeping busy loops (synthetic) are not scaled; decode CPU time = worker CPU time per data decode (mean of both passes); the "busiest real core" is the larger of core 2 and core 3 of that variant (rerun numbers, mean of both passes).

| cell | variant | decode CPU ms now | x1.5 | x2 | x3 | busiest real core now (core, load) | x1.5 | x2 | x3 |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|
| 0:7936:0 | A | 1619 | 1079 | 809 | 540 | 2, 0.679 | 0.453 | 0.339 | 0.226 |
| 0:7936:0 | S | 1557 | 1038 | 778 | 519 | 3, 0.662 | 0.441 | 0.331 | 0.221 |
| 10:7936:0 | A | 298 | 199 | 149 | 99 | 2, 0.613 | 0.408 | 0.306 | 0.204 |
| 10:7936:0 | S | 287 | 191 | 143 | 96 | 3, 0.711 | 0.474 | 0.355 | 0.237 |

No conclusion about the hardware is drawn here.

## 3. Decode time and goodput

### Decode time per cell on the worker against the stand-alone call

Stand-alone: `demod_bench` NEON pinned, run B of task 0076 (the state after item 2, same code as this run), pass 1 (pass 2 has one outlier, 10:2048:0 96.4 ms against 86.6 ms). Worker CPU time = the thread's CPU clock per decode; worker wall time = the decode call from start to end including the time the thread is preempted (by the TX build and the I/O proxy of core 2). Variant S column: the RX thread's CPU time per decode in the single-thread run (mean of both passes). All numbers: the rerun (board_w0077b.log).

| case | stand-alone pinned ms | worker A CPU ms | A CPU / stand-alone | worker A wall ms | A wall / stand-alone | worker C CPU ms | worker C wall ms | C wall / stand-alone | single thread S ms (RX thread) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10:7936:0 | 282.7 | 297.9 | 1.054 | 389.6 | 1.378 | 294.9 | 382.9 | 1.355 | 287.0 |
| 10:2048:0 | 86.6 | 90.2 | 1.042 | 105.9 | 1.223 | 89.3 | 104.2 | 1.204 | 86.9 |
| 10:512:0 | 38.6 | 40.4 | 1.047 | 47.8 | 1.237 | 40.1 | 46.7 | 1.210 | 38.8 |
| 6:7936:0 | 448.3 | 472.8 | 1.055 | 619.4 | 1.382 | 465.9 | 606.5 | 1.353 | 455.3 |
| 6:2048:0 | 124.5 | 131.6 | 1.057 | 172.2 | 1.384 | 130.0 | 169.2 | 1.360 | 126.8 |
| 6:512:0 | 47.5 | 49.7 | 1.045 | 52.6 | 1.107 | 49.3 | 51.8 | 1.090 | 47.7 |
| 0:7936:0 | 1627.6 | 1619.0 | 0.995 | 2077.2 | 1.276 | 1599.5 | 2085.4 | 1.281 | 1556.9 |
| 0:2048:0 | 343.9 | 362.9 | 1.055 | 475.0 | 1.381 | 356.7 | 463.6 | 1.348 | 346.3 |
| 0:512:0 | 95.8 | 101.3 | 1.057 | 132.3 | 1.381 | 100.3 | 130.2 | 1.360 | 97.8 |
| 10:max:1 | 320.3 | 337.8 | 1.054 | 495.6 | 1.547 | 334.2 | 487.6 | 1.522 | 328.6 |
| 10:max:2 | 389.7 | 411.6 | 1.056 | 700.6 | 1.798 | 406.4 | 690.2 | 1.771 | 400.1 |

Facts: the worker's **CPU time** is 0.99 - 1.06 times the stand-alone call (A) and 0.98 - 1.05 for C; the **wall time** is 1.11 - 1.80 times (A) and 1.09 - 1.77 (C), because the worker is preempted by the data-burst build (TX thread, FIFO 70, 71 ms for 10:7936:0, 326 ms for 0:7936:0, 253 ms for 10:max:2) and the ACK build (4.5 ms), and by the I/O proxy (0.03 - 0.05 core). For 10:7936:0 the extra 92 ms (389.6 - 297.9) is of the order of data build 70.9 + ACK build 4.5 + I/O proxy (0.043 x 0.4 s); the log does not break the preemption down per thread, so this is an agreement of sizes, not a measured split. For a SCHED_OTHER worker (A) and a FIFO 60 worker (C) the wall times are the same within 2.5 % (FIFO 60 is below the TX thread's 70 and I/O 80 on the same core). Data latency from burst end to decoded in the log (A): 0.416 s for 10:7936:0 (S: 0.311 s), 2.103 / 2.108 s for 0:7936:0 (S: 1.625 / 1.600 s), 0.155 s for 10:2048:0 (S: 0.125 s). The ACK is built 4.6 - 4.9 ms after the decode (`ack_after_decode_ms`) when the worker decodes.

### Goodput change in kbit/s (exchange model, clean channel, 4000 exchanges per cell)

Method (`analysis/a1_worker_0077.py`, `goodput()`): `run_exchange` of `analysis/decode_model_0076.py` with the preset `h3_batch_neon` (unchanged) as the sender's and the receiver's profile; for every cell with a stand-alone pinned decode time, the profile's decode model (c0 - 4.04 ms chain, c1, c2) is **scaled by one factor per cell** so that its decode-ready time equals the target: measured time + the 4.04 ms chain (as `decode_model_0076` does for c0). Targets: the stand-alone call (reference column), the worker's CPU time per decode (A cpu), the worker's wall time (A wall, C wall). The reference is the measured stand-alone call, not the fitted model (the preset's model gives 1295 ms for 0:7936:0 against the measured 1628 ms: fit error up to 20 % at the largest QPSK cell, `decode_model_0076`), so the "preset model" ms are shown only for orientation. The receiver's ready time has the preset's lognormal spread 0.10, the 7 ms chip delay and the rare scheduler events, as `decode_model_0076`; the receiver's wall time is used as the decode time (the model then adds the build and the exchange); the 1-byte and `r` cells have no stand-alone call and are not computed. The goodput table was **recomputed with the rerun's worker times** (the worker decode CPU time of the rerun is +0.3 to +4.6 % against the first run, above 2 % in 10:2048, 10:512, 6:512 and 10:512:0r). Numbers are kbit/s (change against the stand-alone column in brackets); "conservative" and "protocol" columns as in `decode_model_0076`.

| cell | decode-ready ms: preset model / stand-alone / worker A cpu / A wall / C wall (incl. 4.04 ms chain) | conservative kbit/s: stand-alone | A cpu | A wall | C wall | protocol kbit/s: stand-alone | A cpu | A wall | C wall |
|---|---|---|---|---|---|---|---|---|---|
| 10:7936:0 | 299 / 287 / 302 / 394 / 387 | 67.40 | 66.32 (-1.07) | 60.53 (-6.86) | 60.92 (-6.48) | 70.13 | 68.97 (-1.16) | 62.73 (-7.40) | 63.14 (-6.99) |
| 10:2048:0 | 94 / 91 / 94 / 110 / 108 | 44.87 | 44.42 (-0.45) | 42.61 (-2.25) | 42.80 (-2.07) | 49.89 | 49.34 (-0.55) | 47.12 (-2.77) | 47.34 (-2.55) |
| 10:512:0 | 40 / 43 / 44 / 52 / 51 | 18.80 | 18.64 (-0.16) | 18.04 (-0.76) | 18.12 (-0.67) | 22.61 | 22.38 (-0.22) | 21.52 (-1.09) | 21.64 (-0.97) |
| 6:7936:0 | 465 / 452 / 477 / 623 / 610 | 43.91 | 43.18 (-0.73) | 39.27 (-4.64) | 39.58 (-4.33) | 45.06 | 44.29 (-0.77) | 40.18 (-4.88) | 40.51 (-4.54) |
| 6:2048:0 | 137 / 129 / 136 / 176 / 173 | 33.40 | 32.93 (-0.48) | 30.44 (-2.96) | 30.61 (-2.79) | 36.11 | 35.55 (-0.55) | 32.67 (-3.44) | 32.86 (-3.24) |
| 6:512:0 | 51 / 52 / 54 / 57 / 56 | 16.46 | 16.32 (-0.14) | 16.13 (-0.33) | 16.18 (-0.28) | 19.31 | 19.12 (-0.19) | 18.86 (-0.45) | 18.93 (-0.38) |
| 0:7936:0 | 1295 / 1632 / 1623 / 2081 / 2089 | 14.71 | 14.74 (+0.03) | 13.32 (-1.39) | 13.30 (-1.41) | 14.84 | 14.87 (+0.03) | 13.43 (-1.41) | 13.40 (-1.43) |
| 0:2048:0 | 351 / 348 / 367 / 479 / 468 | 14.28 | 14.05 (-0.23) | 12.82 (-1.46) | 12.93 (-1.35) | 14.75 | 14.50 (-0.25) | 13.20 (-1.56) | 13.32 (-1.44) |
| 0:512:0 | 105 / 100 / 105 / 136 / 134 | 10.06 | 9.92 (-0.13) | 9.23 (-0.83) | 9.27 (-0.78) | 11.06 | 10.89 (-0.16) | 10.07 (-0.99) | 10.12 (-0.94) |
| 10:max:1 | 336 / 324 / 342 / 500 / 492 | 42.70 | 42.21 (-0.50) | 38.20 (-4.50) | 38.38 (-4.32) | 43.78 | 43.26 (-0.52) | 39.06 (-4.72) | 39.26 (-4.53) |
| 10:max:2 | 411 / 394 / 416 / 705 / 694 | 24.70 | 24.49 (-0.21) | 22.03 (-2.66) | 22.11 (-2.58) | 25.05 | 24.84 (-0.21) | 22.32 (-2.74) | 22.40 (-2.65) |

**Goodput statement (owner rule 2026-10-31):** a decode on the worker thread of core 2 at the **measured wall time** (preempted by the TX build and the I/O proxy) **lowers the modelled goodput against the same decode running alone** by, conservative / protocol column: **64-QAM 5/6 7936 B -6.9 / -7.4 kbit/s** (67.4 -> 60.5 / 70.1 -> 62.7), 64-QAM 5/6 2048 B -2.3 / -2.8, 64-QAM 5/6 512 B -0.8 / -1.1, 16-QAM 3/4 7936 B -4.6 / -4.9, 16-QAM 3/4 2048 B -3.0 / -3.4, 16-QAM 3/4 512 B -0.3 / -0.5, **QPSK 1/2 7936 B -1.4 / -1.4**, QPSK 1/2 2048 B -1.5 / -1.6, QPSK 1/2 512 B -0.8 / -1.0, 7936 B 64-QAM 5/6 at 14.15 / 7.08 ksym/s -4.5 / -2.7 (conservative; -4.7 / -2.7 protocol); the worker's **CPU time alone** (no preemption) changes the model by -1.07 to +0.03 kbit/s (conservative) and -1.16 to +0.03 (protocol). The C (FIFO 60) wall times give -6.5 / -7.0 for 64-QAM 5/6 7936 B. In every computed cell the modelled goodput stays above 5 kbit/s; only 0:512:0 (9.23 conservative with the worker, 10.06 alone) lies inside the 5-10 kbit/s real range of VARA FM wide, every other cell is above 10. These are the numbers of the batch decoder as a test configuration; the product needs streaming, and the streaming decoder has no whole-burst decode time to preempt. Not changed: no preset, no profile, no protocol field (Redundancy check: not applicable, nothing on air changed).


## 4. The old 1-byte cases (task item 4)

Per-core loads now (core 3 = RX thread, the tool's own number): **10:1:0 0.928 / 0.930 (A), 0.929 / 0.931 (C), 0.928 / 0.928 (S); 0:1:0 0.899 / 0.900 (A), 0.899 / 0.900 (C), 0.902 / 0.900 (S)**; core 2 0.125 - 0.126. **10:1:0 is above the hard limit 0.90 in every variant and both passes; 0:1:0 is at the limit** (0.899 - 0.902; "tight" or FAIL by the third decimal). With them: the highest RT second of core 3 is 0.952 - 1.000 (10:1:0) and 0.957 - 0.981 (0:1:0), and 10:1:0 builds a backlog of 0.508 - 0.531 s (3 - 14 blocks over the 0.5 s cap) while 0:1:0 stays at 0.27 - 0.32 s. All 86 / 85 exchanges per pass were decoded. The first run read 0.894 / 0.895 and 0.866 / 0.868 (history paragraph; difference unexplained).

**Where the time goes** (variant A, mean of both passes; category CPU of the RX thread over the window wall; the decode of a 1-byte burst runs on core 3 in every variant; nothing changed):

| case | adapter | blanker | fused_filter | power_edges | rank_gate | search | probe | demod_data | demod_ack | demod_failed | burst_copy | sum of categories | RX thread load | searches per pass (ms each) | data decode ms | ACK decode ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| idle | 0.024 | 0.085 | 0.032 | 0.007 | 0.095 | 0.017 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.260 | 0.262 | 10 (15.5) | 0.0 | 0.0 |
| 10:1:0 | 0.025 | 0.085 | 0.033 | 0.007 | 0.106 | 0.289 | 0.000 | 0.198 | 0.187 | 0.000 | 0.000 | 0.928 | 0.929 | 174 (15.0) | 20.7 | 19.6 |
| 0:1:0 | 0.025 | 0.085 | 0.033 | 0.007 | 0.098 | 0.268 | 0.000 | 0.199 | 0.184 | 0.000 | 0.000 | 0.898 | 0.900 | 172 (14.1) | 21.2 | 19.6 |

* 10:1:0 (0.928): the **idle-chain categories add 0.545** (adapter 0.025, blanker 0.085, fused filter 0.033, edges 0.007, rank + gate 0.106, **search 0.289**) and the **decode on core 3 adds 0.385** (data bursts 20.7 ms each = 0.198, ACK bursts 19.6 ms each = 0.187); 174 searches per pass of 15.0 ms each. 0:1:0 (0.898 by the categories): idle chain 0.518 (search 0.268: 172 searches of 14.1 ms), decode 0.383 (data 21.2 ms, ACK 19.6 ms). The noise-only chain of the same tool is 0.260 (search 0.017: 10 searches per pass, rank + gate 0.095), so the surplus of the short exchanges over the idle line is **the burst search on the real bursts (about 21 per second: every data burst and every ACK of the exchange goes through the gate into a full search, +0.27 core) and the whole-burst decode on core 3 (+0.385 core)**; the other idle categories are the same as in the idle line. The probe stage shows 0.000: a burst whose payload segment is at most 4096 samples is decoded whole by the probe instance, which is what the `demod_data` and `demod_ack` columns are here. Compared with task 0076's single-thread run (search 0.285, decode 0.395 at 10:1:0), the shares are the same; the rerun's decode times are 9 % longer (data 19.0 -> 20.7 ms) and the load is 0.034 higher.


## 5. Invalid or suspicious in the logs

* **First run, booking defect:** the core-3 fields and the verdicts of `board_w0077.log` for A, C and S were computed on 0.000 and are superseded by `board_w0077b.log` (history paragraph). K (first run) has the same defect in its core-3 / verdict fields; its worker and core-1 / core-2 numbers are valid.
* **Run-to-run difference, unexplained:** 10:1:0 core 3 0.894 (first run) against 0.928 (rerun), 0:1:0 0.866 against 0.899; the 1-byte decode times +9 %, 512 B decodes +2 - 5 %, larger cells +0.3 - 0.8 %; the idle chain unchanged (0.262); both passes of each run agree. The log headers show the same placement, governor and frequency; the cause is not visible in the logs.
* **The 1-byte cases are above or at the hard limit** (10:1:0 0.928 - 0.931, 0:1:0 0.899 - 0.902 in all variants), with a core-3 RT second of 0.95 - 1.00 and, for 10:1:0, a backlog of 0.51 - 0.53 s above the 0.5 s cap (3 - 14 blocks); in variant S the same is true for the 0:7936 cells (backlog 1.61 s, RT second 1.00).
* **Variant C: the RT limit is exceeded on core 2 in 0:7936:0 and 0:7936:0r** (RT second 0.993 - 1.000; I/O lateness 48.8 - 49.5 ms, 273 - 283 wake-ups above 5 ms per result, both passes): not a measurement error, the FIFO worker in a 1.6 s decode at the same core as the FIFO I/O thread.
* **Variant K pass 2: `ack_after_decode_ms` 178 mean / 358 max** against 4.9 / 5.1 in pass 1 (first run only; not repeated, K was not rerun).
* **Pass-to-pass differences above 10 % in the rerun: none** (the script's list is empty). Smaller points: the housekeeping loads of cores 0 / 1 are 0.475 - 0.49 instead of 0.50 in a few C results (0:7936:0, 0:7936:0r); `header_failed` 2 per section (one candidate in each pass of 10:512:0r, as in task 0076; nothing lost).
* No `#warning`, no REFUSED line in the sections of the two logs; the worker and the other threads got what they asked (A SCHED_OTHER nice 0, C SCHED_FIFO 60, K core 1); `all_ok` 1 in all 108 results of the rerun and in both K results; 0 `burst_dropped_busy`, 0 `burst_too_big`; no throttling (1296 MHz at every reading, 51.3 degC at most in the first run, 50.5 degC in the rerun). Variant B is the missing one (limit not applied).
