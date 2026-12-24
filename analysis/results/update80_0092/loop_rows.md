<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0092: published loop rows at scan 10 ms / 1024 (A: receiver DC removal, B: block 1024)

Existing: `tools/loop_table.py` (`--table1-scan 10/1024`, `--prev`), `analysis/h4_rerun_0091_run.sh` (model of the run), `analysis/h4_rerun_0091.py` (`load`, `paired`, `table`), the published 10/4096 table `analysis/results/h4_rerun_0091/table_hat150_v3b_104096` (0091 H.4 addendum). Reused: all of these, the box procedure (`sim-start`, one job, `--jobs 54`, `cpp/build.py release` as in 0091). New: `analysis/loop_rows_0092_run.sh`, `analysis/loop_rows_0092.py` (comparison, writes `loop_rows/compare.md`, `summary_small.json`), results in `loop_rows/`.

## What ran
- sim-box job `loop0092`, `--jobs 54`, one job (the box was free: the xdist test job `xd92b` of task 0092 T had finished; waited for it, nothing disturbed). Wall time: run a 294 s, run b 279 s, about 10 min with the start.
- Server `/work/modern-packet-radio/cpp/build-box-0092/native-release-vext/bin/modem_server`, built on the box with `python3 cpp/build.py release --build-dir cpp/build-box-0092 --jobs 20` (16 s) from the tree of commit 8eec9a4 (HEAD at the start; the working tree differed only in tests/ and tools/test_stamp.py; no file under `cpp/src` or `cpp/tools` newer than the binary, checked). The tables' "commit" field is empty (the box has no git).
- a: `MODEM_DC=1` (the product default), `MODEM_V3B=1`, `--hw pi4_hat150 --decode pi_v3b --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8`, sizes 1, 1000, 10000, 100000, 1000000, `--table1-scan 10/1024`, `--prev` the 0091 10/4096 table. 720 transfers, all `ok`.
- b: the same with `MODEM_DC=0` (the DC removal's effect alone at 10/1024), `--prev` = a. 720 transfers, all `ok`.
- Table 2 was **kept** (the option allows it), but with table 1 at 10/1024 it compares 10/1024 with 10/1024 (gain +0.00 everywhere): it is a duplicate and carries no information in this run. The tables' own "previous table" line (min/max) mixes rows of tables 1 and 2; the comparison below pairs table-1 rows only (`loop_rows/compare.md`).
- Metric: delivered kbit/s per transfer, paired by seed, median over the 8 seeds per row (as `h4_rerun_0091.py`); 60 rows (5 sizes x scenarios AWGN 15/30, ALPINE 20/30, STRESS 25/35 x policies auto/fixed). `table.json` (1.1 MB each) stays out of git (`.gitignore`); `table.md` (120 / 130 kB) and `compare.md`, `summary_small.json` are committed.
- **The hand-over preset `pi4_hat150` of runs a and b is the one measured at 10/4096 (8.34 ms)**; the Pi measurement at 10/1024 (7.404 ms, `pi_checks/summary.md`) is in the preset since b2b541d and in the preset-92 table below.

## Result
- **A (product now, 10/1024 with DC removal) against the published 10/4096 table:** all 60 rows: min -1.67, median about +0.8 (auto long +1.09, auto short +0.82, fixed long +0.63, fixed short +0.47), max +4.48 kbit/s. Rows with a lower median: **3 of 60**, none with the policy auto except one:
  - STRESS 25 auto 1 MB: **-0.17 kbit/s** (40.29 -> 40.61 in the table medians; paired seeds -1.5 .. +1.5; seed range of the reference 4.4): inside the scatter.
  - STRESS 25 fixed 100 kB: **-1.67 kbit/s** (paired seeds -14.0 .. +13.7; reference range 13.6): inside the scatter.
  - STRESS 35 fixed 100 kB: **-0.27 kbit/s** (paired seeds -12.5 .. +4.5; reference range 21.9): inside the scatter.
  No row has every seed lower and none drops by more than the seed range of the reference: **acceptance "no row below the seed scatter" met.** The block 1024 gives the gain predicted by the scan-wait model (shorter wait), up to +4.5 kbit/s on 10 kB.
- **B (DC removal effect, MODEM_DC=1 minus 0, both 10/1024):** 58 of 60 rows identical to 0.005 kbit/s; 2 lower: ALPINE 20 auto 1 MB **-0.14 kbit/s** (seeds -2.7 .. +2.0, reference range 7.9), AWGN 15 auto 1 kB **-0.13 kbit/s** (seeds -0.25 .. 0.00, reference range 0.26); both inside the scatter, none higher. The DC removal costs no measurable goodput in this loop (the loop channel has no HAT DC; its benefit is on the Pi/HAT, task 0092 A). The gain of A is therefore the block size (B of the task), not the DC.
- Goodput rule: the largest reduction anywhere is -1.67 kbit/s (STRESS 25 fixed 100 kB, noise); on the published auto rows it is -0.17 kbit/s (STRESS 25, 1 MB).

## Published auto rows (median of 8 seeds, delivered kbit/s; range over seeds in `compare.md`)
| scenario | size | 0091 10/4096 | a: 10/1024 + DC | a minus 0091 (paired median) | b: DC off |
|---|---|---|---|---|---|
| AWGN 30 | 1 kB | 9.60 | 10.65 | +1.05 | 10.65 |
| AWGN 30 | 10 kB | 50.07 | 52.30 | +2.23 | 52.30 |
| AWGN 30 | 100 kB | 82.64 | 84.27 | +1.63 | 84.27 |
| AWGN 30 | 1 MB | 87.78 | 89.01 | +1.22 | 89.01 |
| ALPINE 30 | 1 kB | 9.60 | 10.65 | +1.05 | 10.65 |
| ALPINE 30 | 10 kB | 50.07 | 52.30 | +2.23 | 52.30 |
| ALPINE 30 | 100 kB | 76.99 | 78.57 | +1.69 | 78.57 |
| ALPINE 30 | 1 MB | 80.41 | 81.81 | +0.83 | 81.81 |
| STRESS 25 | 1 kB | 8.05 | 8.77 | +0.70 | 8.77 |
| STRESS 25 | 10 kB | 33.54 | 34.86 | +1.18 | 34.86 |
| STRESS 25 | 100 kB | 39.25 | 39.01 | +0.36 | 39.08 |
| STRESS 25 | 1 MB | 40.29 | 40.61 | **-0.17** | 40.57 |

(The paired median of differences can differ in sign from the difference of the medians: STRESS 25 / 100 kB medians 39.25 -> 39.01 but paired median +0.36, seeds scatter 28 .. 58.)

## Odd points
- Table 2 duplicates table 1 (see above); next time use `--no-scan-table` for a 10/1024 table 1 and save half of the transfers.
- The tables' header line "commit" is empty because the job ran on the box.

## Preset 92: the PUBLISHED table of the product configuration (hand-over 7.404 ms)
Existing / Reused: as above plus commit b2b541d (the Pi measured the hand-over at 10 ms / 1024 as 7.404 ms instead of 8.34 ms: c0 of pi4_batch_neon / pi4_batch_scalar / pi4_hat150 -0.936 ms; `analysis/results/update80_0092/pi_checks/summary.md`). New: `analysis/loop_rows_0092_preset92_run.sh`, `compare_preset92.md` / `summary_small_preset92.json` (the `analysis/loop_rows_0092.py` preset mode), `loop_rows/table_dc1_preset92/table.md`.
- Run: sim-box job `loop0092p`, `--jobs 54`, one job (box free, checked), the same `build-box-0092` server (no cpp source newer than the binary, checked after syncing `tnc/hwprofile.py`), MODEM_DC=1, MODEM_V3B=1, pi4_hat150 (updated), pi_v3b, chip 0.031 / 0 ms, 8 seeds, all sizes, `--table1-scan 10/1024 --no-scan-table` (360 -> 480 table-1 transfers only), `--prev` the 0091 10/4096 table. All transfers ok. `table.json` stays out of git (`.gitignore`: `analysis/results/update80_0092/loop_rows/*/table.json`). **This table replaces run a (preset 8.34 ms) and the 10/4096 table as the published one; the preset in use is `pi4_hat150` with the 7.404 ms hand-over.**
- **Against 0091's 10/4096 (P1)**: policy auto: every row the same or higher except STRESS 25 auto 1 MB -0.17 kbit/s (seeds -1.5 .. +1.5, inside the scatter); auto medians +1.09 (long) / +0.82 (short), max +3.07. Policy fixed: min -4.35, medians +0.45 (long) / 0.00 (short), max +3.43. Lower rows (8 of 60), all fixed except the one above: STRESS 35 fixed 100 kB -4.35 (seeds -24.5 .. +17.8, reference range 21.9, inside); STRESS 35 fixed 10 kB -4.09 (-11.8 .. +2.1, range 12.2, inside); STRESS 25 fixed 100 kB -0.83 (-15.6 .. +13.7, range 13.6, inside); STRESS 35 fixed 1 kB -0.45 (-1.7 .. +3.6, range 4.4, inside); STRESS 25 fixed 1 kB -0.32 (-1.7 .. +0.8, range 0.9, inside); **AWGN 30 and ALPINE 30 fixed 1 kB -0.78 kbit/s (5.69 -> 4.90; seeds -0.79 .. +0.20; the 0091 reference has no seed scatter, range 0.00): outside the (zero) scatter of the reference, but not all seeds lower.** No row has every seed lower. Full list: `compare_preset92.md`.
- **Preset effect alone (P2, preset 92 minus run a)**: policy auto: 0.00 on every published auto row (largest change +0.01, STRESS 25 1 kB 8.77 -> 8.99 in the medians, +0.01 paired); the auto table is unchanged by the preset. Policy fixed: 18 rows lower, median -0.18 / -0.20, min -3.23 (STRESS 35 fixed 100 kB), -2.04 (AWGN / ALPINE 30 fixed 10 kB), all inside the paired seed range (no row has all seeds lower); max +0.19. The fixed policy is not the product (auto is); the shorter hand-over lowers the time-outs of the model and costs the fixed rows up to 2-3 kbit/s (noise-limited: seeds scatter 10-20 kbit/s).
- Goodput rule: on the published (auto) rows the preset costs nothing (0.00 kbit/s); the product configuration against 0091's 10/4096 is +0.83 .. +2.23 kbit/s on the AWGN / ALPINE rows, STRESS 25: +0.81, +1.20, +0.36, -0.17.

| scenario | size | 0091 10/4096 | **preset 92 (published)** | minus 0091 | run a (8.34 ms) | preset effect |
|---|---|---|---|---|---|---|
| AWGN 30 | 1 kB | 9.60 | **10.65** | +1.05 | 10.65 | 0.00 |
| AWGN 30 | 10 kB | 50.07 | **52.30** | +2.23 | 52.30 | 0.00 |
| AWGN 30 | 100 kB | 82.64 | **84.27** | +1.63 | 84.27 | 0.00 |
| AWGN 30 | 1 MB | 87.78 | **89.01** | +1.22 | 89.01 | 0.00 |
| ALPINE 30 | 1 kB | 9.60 | **10.65** | +1.05 | 10.65 | 0.00 |
| ALPINE 30 | 10 kB | 50.07 | **52.30** | +2.23 | 52.30 | 0.00 |
| ALPINE 30 | 100 kB | 76.99 | **78.57** | +1.69 | 78.57 | 0.00 |
| ALPINE 30 | 1 MB | 80.41 | **81.81** | +0.83 | 81.81 | 0.00 |
| STRESS 25 | 1 kB | 8.05 | **8.99** | +0.81 | 8.77 | +0.01 |
| STRESS 25 | 10 kB | 33.54 | **34.86** | +1.20 | 34.86 | 0.00 |
| STRESS 25 | 100 kB | 39.25 | **39.01** | +0.36 | 39.01 | 0.00 |
| STRESS 25 | 1 MB | 40.29 | **40.61** | -0.17 | 40.61 | 0.00 |
