<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0091 H: the loop-harness fix and the re-made tables

1. **Fix** (`sim/iqloop/medium.py::IqEnv._find`, commit e98a23b): a decoded event of the burst wins over an earlier failed one (HEADER_FAILED ...); the feed goes on after a failed event until a decoded one, `limit` or the derived cutoff; `t_done` is the winner's. A burst whose first event is decoded stops the feed where it always did.
2. **Every figure that changed went up or stayed; no median fell by more than 0.30 kbit/s** (rows with a lower median: 7 distinct ones, the biggest -0.30; all fading or 1 MB rows within the seed scatter or the profile effect, listed below). Published table (pi4_hat150, 100/4096): long auto rows median **+0.57** (range -0.01 .. +3.64) kbit/s, short rows 0; Table 2 (10/1024 against 100/4096) long **+7.14**, short **+4.18** kbit/s median.
3. **The 10/1024 rows gained most** (published long rows +3.5 .. +15.6, median +7.1 kbit/s; knobs 10/1024 per attempt long +0.8 .. +10.6, median +7.8): the artefact was a 1024-block effect. 10/4096 changed little (R1 per attempt long median 0, max +3.2; time-varying long median +0.98, max +4.2).
4. **The 0090 R1 caveat is gone:** with the fixed harness, 10/4096 against 100/4096 in the time-varying long rows is **+0.10 kbit/s median (range -1.14 .. +1.05)**, against -1.34 (-3.00 .. -0.38) before; per attempt long +6.76 (+1.94 .. +12.21), short +3.46 (0 .. +15.99), time-varying short +1.75 (-1.78 .. +6.79).
5. **1024 against 4096 (scan 10 ms)** from the R1 rows: 10/1024 minus 10/4096 per attempt long **+1.21** (-0.71 .. +2.83), short **+0.79** (0 .. +2.47), time-varying long +0.16 (-0.89 .. +1.30), short +0.74 (-0.01 .. +3.93) kbit/s median. Small and positive in the static rows, zero in the fading rows. Recommendation and the Pi CPU cost at 1024 are H.3's (main session); no receiver default changed.

Existing: `analysis/results/late_ack_0090/report.md` (cause), `scan_0090_fix`, `knobs_0089`, `loop_0089_g5`, `published_0090` (the old rows). Reused: `tools/loop_table.py`, `analysis/loop_grid_0089.py`, `analysis/loop_scan_0090.py`, `analysis/loop_published_0088.py`, `analysis/loop_grid_0089_summary.py`. New: `analysis/harness_fix_0091.py` (comparison), `analysis/harness_fix_0091_run.sh` (the sim-box job), `tests/test_iqloop_find_0091.py`; options `--hw` (loop_table), `--with-1024` (loop_scan_0090), `--dir` (grid summary). Redundancy check: no protocol field changed (harness only).

## The rule (H.1)
* **A burst's events:** an event of the wanted type (DATA for the data wait, ACK for the ACK wait) whose start lies within 4096 device samples of the burst's placed start. The two candidates of a split burst start 15-770 core samples apart (60 in `late_ack_0090`; the first, failed candidate in the 1024-block probe starts up to 700 device samples before the burst's reported start); other bursts are seconds away.
* **Verdict:** the first event of the burst with `header_ok` wins over every earlier failed one (HEADER_FAILED, NO_HEADER, ...). A header-ok event that fails later (PAYLOAD_TRUNCATED ...) is a verdict as before. If nothing decodes, the first failed event is returned. `t_done` / `t_decoded` come from the returned event.
* **Feed:** stops at the chunk of a decoded event (identical feed stop for a burst whose first event decodes). After a failed event it goes on until a decoded event, `limit`, or `cutoff = max(done_dev of the failed event, burst end) + 2 scan periods + one block`: a duplicate comes from the next scan window (the effective window is below 2 scan periods, 566 z = 13.65 ms at 10 ms) and is decoded in the block in which the stream has reached its look-ahead (burst end) or, for a short burst, at once. Counters: `events_unattributed` only for events of other bursts or types; `events_failed_same_burst` for the superseded failed ones; `finding_burst_decoded_twice` only for two decoded events.
* **Tests** (`tests/test_iqloop_find_0091.py`, 7 passed in 2.7 s; `test_iqloop_0086.py` and `test_iqloop_lo_0089.py` 9 passed): scripted stream with 1024 blocks (decoded wins, feed stops at its chunk, counted as same-burst not unattributed); genuinely failed burst stays failed and the feed stops at the cutoff; no event feeds to the limit; first event decoded stops as before and an other burst's event is unattributed; 4096 block with both events in one call; two decoded events = finding; and the real chain (scan 10 ms, 1024 blocks, AWGN 30 dB, 16 bursts, fixed seed: several are split in two candidates, all get a decoded verdict, 0 unattributed).

## What was run (sim-box, `--jobs 54`, one job `harnessfix0091`, `analysis/harness_fix_0091_run.sh`, tree 2733cb6)
| step | what | server | transfers | wall |
|---|---|---|---|---|
| a1 | published table, config of `loop_0089_g5` (pi4_batch_neon), chip delay 0.031 / 0 ms | old (69de741^: hand-over margin, the receiver of 0089 / 0090 P) | 720 | 293 s |
| a2 | the same with **pi4_hat150** (as the task says) | old | 720 | 291 s |
| b | B.3 knob factorial (`loop_grid_0089.py knobs`) | old | 896 | 3483 s |
| c | R1 rows: old 100/4096, new 100/4096, new 10/4096 and **new 10/1024** | old + new (2f90875) | 1472 | 3673 s |
Both servers are the prebuilt ones of task 0090 (`/work/old-tree/cpp/build-old`, `/work/modern-packet-radio/cpp/build-box-fix`), so the receivers are exactly those of the old tables and only the harness differs. The profile contradiction: 0090 P made the table with `pi4_batch_neon` and noted it did not match the task's `pi4_hat150`. Now both were run: a1 isolates the harness fix against `loop_0089_g5`, a2 is the published table as the task asks. The profile alone (a2 against a1) changes the goodput by at most -0.17 .. +1.23 kbit/s per row (median 0 in every group; section "the profile difference alone" below). The published table is `published/published.md` (a2, with `decomposition.md`, `delta.md` against `loop_0089_g5`). Not compared: a small local re-run (sanity step of the sim-box procedure) was replaced by the fact that rows whose first event decodes are unchanged (most 4096 short rows and every row of old 100/4096 short: 0.00 difference) and the unit test of the real chain.

## Deltas, new minus old (kbit/s, paired median per row, then min / median / max over the rows of a group)
**a, published table** (`table_hat150` against `loop_0089_g5`, goodput; 90 rows):
| group | rows | changed | min | median | max |
|---|---|---|---|---|---|
| auto, 100/4096, long (100 kB, 1 MB) | 12 | 12 | -0.01 | **+0.57** | +3.64 |
| auto, 100/4096, short (<= 10 kB) | 18 | 13 | -0.00 | 0.00 | +0.01 |
| fixed, 100/4096, long | 12 | 12 | 0.00 | +1.38 | +7.25 |
| fixed, 100/4096, short | 18 | 9 | -0.17 | 0.00 | +4.12 |
| auto, 10/1024, long (Table 2) | 12 | 12 | +3.54 | **+7.11** | +15.62 |
| auto, 10/1024, short | 18 | 10 | 0.00 | 0.00 | 0.00 |
With `pi4_batch_neon` (a1, harness effect alone) the same groups: auto long median +0.14 (0 .. +3.64), fixed long +1.50 (0 .. +6.79), fixed short max +3.69, 10/1024 long +7.11 (+3.54 .. +15.62). Published rows with a change (auto, 100/4096, hat150): ALPINE 20 1 MB 38.8 -> 41.8 (+1.38); ALPINE 30 1 MB 67.1 -> 71.4 (+3.64); AWGN 15 1 MB 55.5 -> 56.2 (+1.27); AWGN 30 1 MB 75.6 -> 77.7 (+2.07); STRESS 25 1 MB 35.1 -> 38.0 (+1.89); STRESS 35 1 MB 42.7 -> 44.3 (+1.14); all other published rows unchanged to 0.01.
**b, knob factorial** (old server, delivered; 112 rows): 10/1024 per attempt long +0.77 .. +10.64 (median +7.81), 100/1024 long +0.50 .. +10.13 (+3.35), 10/4096 long 0 .. +6.42 (+1.36), 100/4096 long 0 .. +2.65 (+0.22), short rows 0 (median); time-varying 10/1024 long +0.60 .. +8.66 (+1.20), 10/4096 long 0 .. +1.89 (+0.63), 100/1024 long 0 .. +0.47, 100/4096 long -0.23 .. +0.50 (median 0).
**c, R1 rows** (per variant against `scan_0090_fix`; 138 rows): new 10/4096 per attempt long 0 .. +3.23 (median 0), short 0 .. +0.59, time-varying long +0.31 .. +4.18 (+0.98); new 100/4096 per attempt long 0 .. +6.84 (+1.53), time-varying long -0.09 .. +0.91; old 100/4096 per attempt long 0 .. +3.64 (+0.14).

## Figures that went down (goodput rule), kbit/s, paired median per row, new minus old
| row | old | new | diff | seeds lower |
|---|---|---|---|---|
| a2 AWGN 15 dB fixed 1 kB 100/4096 (profile effect, not the harness: also in a2 against a1) | 4.46 | 4.29 | -0.17 | 8 / 8 |
| a2 AWGN 30 dB auto 100 kB 100/4096 | 70.43 | 70.42 | -0.01 | 6 / 8 |
| a2 / a1 AWGN 15 dB fixed 1 MB (profile) | 31.39 | 31.38 | -0.01 | 5 / 8 |
| b varying 1 Hz ALPINE 20 100 kB 100/4096 | 14.13 | 13.92 | -0.01 (seed range -2.3 .. 0) | 4 / 8 |
| b varying 1 Hz ALPINE 20 1 MB 100/4096 | 14.55 | 15.25 | -0.23 (plain medians rose; seed range -1.3 .. +2.1) | 6 / 8 |
| c varying 1 Hz ALPINE 20 1 MB new 100/4096 | 13.66 | 14.52 | -0.09 (-1.0 .. +6.8) | 4 / 8 |
| c varying 5 Hz ALPINE 20 1 MB old 100/4096 | 13.59 | 13.29 | -0.30 (-1.7 .. +2.5) | 5 / 8 |
The harness fix cannot lower a transfer by design (an extra result is only added after a failed one), but a later decoded event moves the ACK and therefore the later random draws of a fading transfer, so single seeds in the long fading rows move both ways (seed ranges in the tables); the medians above are inside that scatter. No goodput-reducing decision is involved.

## 1024 against 4096 (rows of the table, kbit/s, paired median per row; min / median / max over the rows of the group)
From the R1 rows (new server, fixed harness; `c` below), the published-table rows plus the time-varying rows:
| group | 10/1024 - 10/4096 | 10/4096 - 100/4096 | 10/1024 - 100/4096 |
|---|---|---|---|
| per attempt long (12) | -0.71 / **+1.21** / +2.83 | +0.67 / +5.38 / +8.28 | +1.06 / +6.60 / +11.11 |
| per attempt short (18) | 0.00 / **+0.79** / +2.47 | 0.00 / +3.46 / +15.99 | 0.00 / +4.48 / +15.24 |
| time-varying long (8) | -0.89 / **+0.16** / +1.30 | -0.48 / +0.08 / +0.55 | -1.51 / +0.05 / +1.13 |
| time-varying short (8) | -0.01 / **+0.74** / +3.93 | -1.68 / +1.27 / +6.79 | -1.59 / +2.85 / +12.68 |
From the knob factorial (old receiver, fixed harness): 10/1024 - 10/4096 per attempt long +0.22 / +1.07 / +3.27, short +0.46 / +0.65 / +2.78, time-varying long -0.29 / -0.05 / +0.31 (5 of 8 rows lower), short -0.33 / +0.30 / +1.92. Table 2 of the published run (10/1024 against 100/4096, old receiver, hat150): auto long +1.98 / +7.14 / +13.76, short 0 / +4.18 / +16.48.
Reading: with the artefact removed, 1024 blocks are a small gain over 4096 at scan 10 ms in the static rows (about +1.2 kbit/s on long, +0.8 on short transfers: 1.5-3 % of 40-75 kbit/s) and neutral in the fading rows (+-1 kbit/s, 2 of 8 long rows lower, the lowest -0.89). The remaining difference is the shorter wait of the 1024 block (late_ack_0090: 16.7 against 30 ms for long bursts). Whether it is worth the Pi CPU at 1024 is H.3 (A1 limit 0.95, 4096 highest second 0.316), not decided here; the receiver defaults stay 10 ms / 4096.

## Not done / caveats
* H.4 and the Pi CPU check of H.3 are the main session's. The receiver-side merge (`add_candidate`) is not touched (item H.5: record in the trigger research).
* `decode_c0_s` / `rx_latency_s` of the pi4 presets were not changed here (H.4): the tables use the presets as they were.
* `analysis/late_ack_0090.py`'s `_patched_find` got the new `end` argument only (the old experiment mode "ignore HEADER_FAILED" still works; its results are superseded by the fix).
* The ACK path (`_find` for the sender's ACK wait) uses the same rule with the ACK's own length as the burst end; no scripted test of it beyond the shared code.
* Sanity check against a local run with the same seed was not made (unit tests with the real chain stand in); the old rows of unchanged cases reproduce to 0.00 (4 of 18 short rows in `c` old 100/4096 changed at all).

# Appendix: every row (the changed rows only; `rows.md`)

## a: published table, `table_batch_neon` against loop_0089_g5 (goodput, kbit/s; 90 rows, changed rows only)

| group | rows | rows changed | rows down | min | median | max |
|---|---|---|---|---|---|---|
| per attempt, auto, 10/1024, long (100 kB, 1 MB) | 12 | 12 | 0 | +3.54 | +7.11 | +15.62 |
| per attempt, auto, 10/1024, short (<= 10 kB) | 18 | 9 | 0 | +0.00 | +0.00 | +0.00 |
| per attempt, auto, long (100 kB, 1 MB) | 12 | 12 | 0 | +0.00 | +0.14 | +3.64 |
| per attempt, auto, short (<= 10 kB) | 18 | 4 | 0 | +0.00 | +0.00 | +0.00 |
| per attempt, fixed, long (100 kB, 1 MB) | 12 | 12 | 0 | +0.00 | +1.50 | +6.79 |
| per attempt, fixed, short (<= 10 kB) | 18 | 4 | 0 | +0.00 | +0.00 | +3.69 |

| row | old | new | diff (range) | seeds changed / down | retries old -> new |
|---|---|---|---|---|---|
| per attempt | ALPINE 20 | auto | 1000 | 10/1024 | 8.89 | 9.45 | +0.00 (+0.0 .. +2.5) | 2 / 0 of 8 | 0.8 -> 0.6 |
| per attempt | ALPINE 20 | auto | 100000 | 10/1024 | 40.91 | 45.27 | +5.02 (-22.2 .. +20.3) | 6 / 1 of 8 | 5.0 -> 3.5 |
| per attempt | ALPINE 20 | auto | 100000 | 100/4096 | 40.83 | 41.00 | +0.00 (-7.9 .. +2.4) | 4 / 2 of 8 | 6.1 -> 7.1 |
| per attempt | ALPINE 20 | auto | 1000000 | 10/1024 | 37.12 | 43.72 | +6.55 (+0.1 .. +17.9) | 8 / 0 of 8 | 34.8 -> 23.0 |
| per attempt | ALPINE 20 | auto | 1000000 | 100/4096 | 38.80 | 40.87 | +0.94 (-3.1 .. +3.4) | 8 / 2 of 8 | 28.0 -> 25.9 |
| per attempt | ALPINE 20 | fixed | 100000 | 100/4096 | 47.59 | 49.03 | +0.00 (-9.2 .. +2.6) | 3 / 1 of 8 | 9.0 -> 9.6 |
| per attempt | ALPINE 20 | fixed | 1000000 | 100/4096 | 48.73 | 50.52 | +1.38 (+0.3 .. +3.9) | 8 / 0 of 8 | 31.5 -> 26.8 |
| per attempt | ALPINE 30 | auto | 1000 | 10/1024 | 10.27 | 10.27 | +0.00 (+0.0 .. +0.7) | 1 / 0 of 8 | 0.2 -> 0.2 |
| per attempt | ALPINE 30 | auto | 10000 | 100/4096 | 36.38 | 36.38 | +0.00 (+0.0 .. +14.1) | 1 / 0 of 8 | 4.4 -> 4.1 |
| per attempt | ALPINE 30 | auto | 100000 | 10/1024 | 64.28 | 78.41 | +9.53 (-4.6 .. +26.7) | 7 / 1 of 8 | 3.9 -> 1.4 |
| per attempt | ALPINE 30 | auto | 100000 | 100/4096 | 61.65 | 65.84 | +0.00 (+0.0 .. +10.5) | 2 / 0 of 8 | 6.4 -> 5.8 |
| per attempt | ALPINE 30 | auto | 1000000 | 10/1024 | 68.70 | 81.47 | +15.62 (+4.2 .. +30.8) | 8 / 0 of 8 | 30.9 -> 11.8 |
| per attempt | ALPINE 30 | auto | 1000000 | 100/4096 | 67.05 | 71.39 | +3.64 (+0.2 .. +6.5) | 8 / 0 of 8 | 24.1 -> 16.1 |
| per attempt | ALPINE 30 | fixed | 1000 | 100/4096 | 4.21 | 4.39 | +0.19 (+0.0 .. +0.8) | 4 / 0 of 8 | 10.0 -> 9.5 |
| per attempt | ALPINE 30 | fixed | 10000 | 100/4096 | 23.52 | 23.91 | +0.00 (+0.0 .. +8.5) | 2 / 0 of 8 | 10.0 -> 9.9 |
| per attempt | ALPINE 30 | fixed | 100000 | 100/4096 | 59.05 | 59.25 | +0.07 (-5.4 .. +6.6) | 5 / 1 of 8 | 12.4 -> 12.1 |
| per attempt | ALPINE 30 | fixed | 1000000 | 100/4096 | 68.46 | 71.22 | +3.02 (+0.7 .. +5.2) | 8 / 0 of 8 | 28.2 -> 24.0 |
| per attempt | AWGN 15 | auto | 1000 | 10/1024 | 9.58 | 9.58 | +0.00 (+0.0 .. +3.9) | 1 / 0 of 8 | 0.2 -> 0.0 |
| per attempt | AWGN 15 | auto | 10000 | 10/1024 | 37.89 | 37.95 | +0.00 (+0.0 .. +14.2) | 1 / 0 of 8 | 0.1 -> 0.0 |
| per attempt | AWGN 15 | auto | 100000 | 10/1024 | 54.14 | 60.21 | +6.11 (+0.0 .. +9.7) | 6 / 0 of 8 | 1.2 -> 0.0 |
| per attempt | AWGN 15 | auto | 100000 | 100/4096 | 52.71 | 53.24 | +0.00 (+0.0 .. +8.9) | 1 / 0 of 8 | 3.6 -> 3.0 |
| per attempt | AWGN 15 | auto | 1000000 | 10/1024 | 57.80 | 64.19 | +6.44 (+5.0 .. +8.9) | 8 / 0 of 8 | 15.8 -> 2.5 |
| per attempt | AWGN 15 | auto | 1000000 | 100/4096 | 55.50 | 56.34 | +1.25 (-1.4 .. +4.1) | 8 / 2 of 8 | 12.6 -> 9.0 |
| per attempt | AWGN 15 | fixed | 100000 | 100/4096 | 29.84 | 29.84 | +0.00 (+0.0 .. +2.3) | 1 / 0 of 8 | 6.5 -> 6.0 |
| per attempt | AWGN 15 | fixed | 1000000 | 100/4096 | 30.75 | 31.39 | +0.63 (+0.0 .. +1.5) | 6 / 0 of 8 | 9.9 -> 6.0 |
| per attempt | AWGN 30 | auto | 1000 | 10/1024 | 10.27 | 10.27 | +0.00 (+0.0 .. +2.3) | 2 / 0 of 8 | 0.2 -> 0.0 |
| per attempt | AWGN 30 | auto | 10000 | 100/4096 | 36.38 | 36.38 | +0.00 (+0.0 .. +10.2) | 1 / 0 of 8 | 4.1 -> 4.0 |
| per attempt | AWGN 30 | auto | 100000 | 10/1024 | 72.98 | 84.18 | +11.20 (+0.0 .. +41.3) | 6 / 0 of 8 | 2.6 -> 0.0 |
| per attempt | AWGN 30 | auto | 100000 | 100/4096 | 70.43 | 70.43 | +0.00 (+0.0 .. +3.2) | 1 / 0 of 8 | 4.1 -> 4.0 |
| per attempt | AWGN 30 | auto | 1000000 | 10/1024 | 76.27 | 89.11 | +12.84 (+7.3 .. +16.7) | 8 / 0 of 8 | 19.9 -> 0.0 |
| per attempt | AWGN 30 | auto | 1000000 | 100/4096 | 75.61 | 77.68 | +2.07 (+1.2 .. +3.6) | 8 / 0 of 8 | 8.2 -> 4.0 |
| per attempt | AWGN 30 | fixed | 100000 | 100/4096 | 62.39 | 63.69 | +1.97 (+0.0 .. +10.2) | 4 / 0 of 8 | 11.0 -> 10.0 |
| per attempt | AWGN 30 | fixed | 1000000 | 100/4096 | 73.98 | 77.23 | +3.25 (+1.4 .. +5.5) | 8 / 0 of 8 | 16.0 -> 10.0 |
| per attempt | STRESS 25 | auto | 1000 | 10/1024 | 8.65 | 8.65 | +0.00 (+0.0 .. +2.0) | 2 / 0 of 8 | 1.5 -> 1.1 |
| per attempt | STRESS 25 | auto | 10000 | 10/1024 | 34.50 | 34.46 | +0.00 (-0.5 .. +7.8) | 3 / 1 of 8 | 2.2 -> 1.9 |
| per attempt | STRESS 25 | auto | 10000 | 100/4096 | 18.77 | 21.91 | +0.00 (+0.0 .. +7.9) | 1 / 0 of 8 | 6.9 -> 6.8 |
| per attempt | STRESS 25 | auto | 100000 | 10/1024 | 33.97 | 37.22 | +4.32 (-5.1 .. +28.9) | 7 / 2 of 8 | 5.6 -> 4.4 |
| per attempt | STRESS 25 | auto | 100000 | 100/4096 | 35.11 | 34.41 | +0.00 (-10.1 .. +6.0) | 4 / 1 of 8 | 8.8 -> 8.1 |
| per attempt | STRESS 25 | auto | 1000000 | 10/1024 | 31.32 | 40.32 | +8.16 (+3.0 .. +12.4) | 8 / 0 of 8 | 39.6 -> 23.5 |
| per attempt | STRESS 25 | auto | 1000000 | 100/4096 | 35.12 | 37.40 | +0.27 (-4.2 .. +5.7) | 8 / 3 of 8 | 31.0 -> 27.5 |
| per attempt | STRESS 25 | fixed | 100000 | 100/4096 | 41.89 | 45.52 | +0.00 (-3.1 .. +6.3) | 4 / 1 of 8 | 11.0 -> 10.2 |
| per attempt | STRESS 25 | fixed | 1000000 | 100/4096 | 44.30 | 46.12 | +1.63 (-3.4 .. +4.8) | 8 / 2 of 8 | 49.9 -> 45.9 |
| per attempt | STRESS 35 | auto | 1000 | 10/1024 | 8.32 | 8.65 | +0.00 (+0.0 .. +6.2) | 3 / 0 of 8 | 2.4 -> 0.9 |
| per attempt | STRESS 35 | auto | 10000 | 10/1024 | 39.81 | 41.17 | +0.00 (+0.0 .. +2.7) | 1 / 0 of 8 | 2.0 -> 1.9 |
| per attempt | STRESS 35 | auto | 10000 | 100/4096 | 25.23 | 26.16 | +0.00 (+0.0 .. +10.1) | 1 / 0 of 8 | 5.8 -> 5.5 |
| per attempt | STRESS 35 | auto | 100000 | 10/1024 | 40.19 | 46.00 | +3.54 (+0.0 .. +15.5) | 5 / 0 of 8 | 6.8 -> 4.2 |
| per attempt | STRESS 35 | auto | 100000 | 100/4096 | 42.86 | 43.20 | +0.00 (-22.3 .. +10.7) | 4 / 1 of 8 | 9.4 -> 9.2 |
| per attempt | STRESS 35 | auto | 1000000 | 10/1024 | 38.44 | 47.39 | +7.68 (-3.0 .. +13.7) | 8 / 1 of 8 | 48.4 -> 30.1 |
| per attempt | STRESS 35 | auto | 1000000 | 100/4096 | 42.72 | 44.30 | +1.14 (-3.6 .. +5.4) | 8 / 3 of 8 | 37.9 -> 34.6 |
| per attempt | STRESS 35 | fixed | 1000 | 100/4096 | 3.41 | 3.91 | +0.19 (+0.0 .. +1.6) | 4 / 0 of 8 | 11.9 -> 11.1 |
| per attempt | STRESS 35 | fixed | 10000 | 100/4096 | 18.79 | 25.23 | +3.69 (+0.0 .. +13.2) | 4 / 0 of 8 | 12.4 -> 11.2 |
| per attempt | STRESS 35 | fixed | 100000 | 100/4096 | 40.33 | 49.95 | +6.79 (-7.0 .. +18.4) | 8 / 1 of 8 | 20.4 -> 16.4 |
| per attempt | STRESS 35 | fixed | 1000000 | 100/4096 | 50.30 | 54.09 | +2.78 (+1.1 .. +9.3) | 8 / 0 of 8 | 87.8 -> 74.1 |

## a: published table, `table_hat150` against loop_0089_g5 (goodput, kbit/s; 90 rows, changed rows only)

| group | rows | rows changed | rows down | min | median | max |
|---|---|---|---|---|---|---|
| per attempt, auto, 10/1024, long (100 kB, 1 MB) | 12 | 12 | 0 | +3.54 | +7.11 | +15.62 |
| per attempt, auto, 10/1024, short (<= 10 kB) | 18 | 10 | 0 | +0.00 | +0.00 | +0.00 |
| per attempt, auto, long (100 kB, 1 MB) | 12 | 12 | 1 | -0.01 | +0.57 | +3.64 |
| per attempt, auto, short (<= 10 kB) | 18 | 13 | 0 | -0.00 | +0.00 | +0.01 |
| per attempt, fixed, long (100 kB, 1 MB) | 12 | 12 | 0 | +0.00 | +1.38 | +7.25 |
| per attempt, fixed, short (<= 10 kB) | 18 | 9 | 1 | -0.17 | +0.00 | +4.12 |

| row | old | new | diff (range) | seeds changed / down | retries old -> new |
|---|---|---|---|---|---|
| per attempt | ALPINE 20 | auto | 1 | 100/4096 | 0.01 | 0.01 | +0.00 (+0.0 .. +0.0) | 1 / 0 of 8 | 4.1 -> 3.0 |
| per attempt | ALPINE 20 | auto | 1000 | 10/1024 | 8.89 | 9.45 | +0.00 (+0.0 .. +2.5) | 2 / 0 of 8 | 0.8 -> 0.6 |
| per attempt | ALPINE 20 | auto | 1000 | 100/4096 | 6.16 | 5.84 | +0.00 (-1.2 .. +0.0) | 1 / 1 of 8 | 2.8 -> 1.8 |
| per attempt | ALPINE 20 | auto | 10000 | 10/1024 | 42.42 | 42.42 | +0.00 (-0.0 .. +0.0) | 1 / 1 of 8 | 0.8 -> 0.8 |
| per attempt | ALPINE 20 | auto | 10000 | 100/4096 | 32.73 | 32.99 | +0.00 (-0.9 .. +1.5) | 4 / 3 of 8 | 3.2 -> 2.1 |
| per attempt | ALPINE 20 | auto | 100000 | 10/1024 | 40.91 | 45.27 | +5.02 (-22.2 .. +20.3) | 6 / 1 of 8 | 5.0 -> 3.5 |
| per attempt | ALPINE 20 | auto | 100000 | 100/4096 | 40.83 | 45.92 | +0.00 (-7.9 .. +10.2) | 4 / 2 of 8 | 6.1 -> 5.6 |
| per attempt | ALPINE 20 | auto | 1000000 | 10/1024 | 37.12 | 43.72 | +6.55 (+0.1 .. +17.9) | 8 / 0 of 8 | 34.8 -> 23.0 |
| per attempt | ALPINE 20 | auto | 1000000 | 100/4096 | 38.80 | 41.84 | +1.38 (-3.1 .. +5.2) | 8 / 2 of 8 | 28.0 -> 27.1 |
| per attempt | ALPINE 20 | fixed | 1000 | 100/4096 | 4.21 | 4.30 | +0.09 (-0.7 .. +0.7) | 8 / 1 of 8 | 7.0 -> 9.0 |
| per attempt | ALPINE 20 | fixed | 100000 | 100/4096 | 47.59 | 49.03 | +0.00 (-9.2 .. +2.6) | 3 / 1 of 8 | 9.0 -> 9.6 |
| per attempt | ALPINE 20 | fixed | 1000000 | 100/4096 | 48.73 | 50.77 | +1.63 (+0.2 .. +3.9) | 8 / 0 of 8 | 31.5 -> 26.5 |
| per attempt | ALPINE 30 | auto | 1 | 100/4096 | 0.00 | 0.01 | +0.01 (+0.0 .. +0.0) | 7 / 0 of 8 | 7.0 -> 1.8 |
| per attempt | ALPINE 30 | auto | 1000 | 10/1024 | 10.27 | 10.27 | +0.00 (+0.0 .. +0.6) | 1 / 0 of 8 | 0.2 -> 0.2 |
| per attempt | ALPINE 30 | auto | 10000 | 100/4096 | 36.38 | 36.38 | +0.00 (-0.0 .. +14.1) | 2 / 1 of 8 | 4.4 -> 1.5 |
| per attempt | ALPINE 30 | auto | 100000 | 10/1024 | 64.28 | 78.41 | +9.53 (-4.6 .. +26.7) | 7 / 1 of 8 | 3.9 -> 1.4 |
| per attempt | ALPINE 30 | auto | 100000 | 100/4096 | 61.65 | 65.84 | +0.00 (-0.0 .. +10.5) | 3 / 1 of 8 | 6.4 -> 4.2 |
| per attempt | ALPINE 30 | auto | 1000000 | 10/1024 | 68.70 | 81.47 | +15.62 (+4.2 .. +30.8) | 8 / 0 of 8 | 30.9 -> 11.8 |
| per attempt | ALPINE 30 | auto | 1000000 | 100/4096 | 67.05 | 71.39 | +3.64 (+0.2 .. +6.5) | 8 / 0 of 8 | 24.1 -> 14.6 |
| per attempt | ALPINE 30 | fixed | 1000 | 100/4096 | 4.21 | 4.21 | +0.00 (-0.0 .. +0.8) | 3 / 1 of 8 | 10.0 -> 7.5 |
| per attempt | ALPINE 30 | fixed | 10000 | 100/4096 | 23.52 | 23.91 | +0.00 (+0.0 .. +8.5) | 2 / 0 of 8 | 10.0 -> 7.2 |
| per attempt | ALPINE 30 | fixed | 100000 | 100/4096 | 59.05 | 59.25 | +0.07 (-5.4 .. +6.6) | 7 / 3 of 8 | 12.4 -> 12.1 |
| per attempt | ALPINE 30 | fixed | 1000000 | 100/4096 | 68.46 | 71.22 | +3.05 (+0.7 .. +4.7) | 8 / 0 of 8 | 28.2 -> 22.0 |
| per attempt | AWGN 15 | auto | 1000 | 10/1024 | 9.58 | 9.58 | +0.00 (+0.0 .. +3.9) | 1 / 0 of 8 | 0.2 -> 0.0 |
| per attempt | AWGN 15 | auto | 10000 | 10/1024 | 37.89 | 37.95 | +0.00 (+0.0 .. +14.2) | 1 / 0 of 8 | 0.1 -> 0.0 |
| per attempt | AWGN 15 | auto | 10000 | 100/4096 | 26.74 | 26.73 | +0.00 (-3.0 .. +0.0) | 2 / 2 of 8 | 1.0 -> 1.0 |
| per attempt | AWGN 15 | auto | 100000 | 10/1024 | 54.14 | 60.21 | +6.11 (+0.0 .. +9.7) | 6 / 0 of 8 | 1.2 -> 0.0 |
| per attempt | AWGN 15 | auto | 100000 | 100/4096 | 52.71 | 53.24 | +0.00 (-1.1 .. +7.9) | 5 / 2 of 8 | 3.6 -> 2.6 |
| per attempt | AWGN 15 | auto | 1000000 | 10/1024 | 57.80 | 64.19 | +6.44 (+5.0 .. +8.9) | 8 / 0 of 8 | 15.8 -> 2.5 |
| per attempt | AWGN 15 | auto | 1000000 | 100/4096 | 55.50 | 56.19 | +1.27 (-1.4 .. +4.1) | 8 / 2 of 8 | 12.6 -> 8.8 |
| per attempt | AWGN 15 | fixed | 1000 | 100/4096 | 4.46 | 4.29 | -0.17 (-0.2 .. -0.2) | 8 / 8 of 8 | 6.0 -> 8.0 |
| per attempt | AWGN 15 | fixed | 10000 | 100/4096 | 18.75 | 19.98 | +1.23 (+1.2 .. +1.2) | 8 / 0 of 8 | 9.0 -> 5.0 |
| per attempt | AWGN 15 | fixed | 100000 | 100/4096 | 29.84 | 29.97 | +0.13 (+0.1 .. +2.4) | 8 / 0 of 8 | 6.5 -> 5.0 |
| per attempt | AWGN 15 | fixed | 1000000 | 100/4096 | 30.75 | 31.38 | +0.62 (-0.0 .. +1.5) | 7 / 1 of 8 | 9.9 -> 8.0 |
| per attempt | AWGN 30 | auto | 1 | 100/4096 | 0.00 | 0.01 | +0.01 (+0.0 .. +0.0) | 8 / 0 of 8 | 7.0 -> 1.0 |
| per attempt | AWGN 30 | auto | 1000 | 10/1024 | 10.27 | 10.27 | +0.00 (+0.0 .. +2.3) | 2 / 0 of 8 | 0.2 -> 0.0 |
| per attempt | AWGN 30 | auto | 10000 | 100/4096 | 36.38 | 36.38 | +0.00 (+0.0 .. +10.2) | 1 / 0 of 8 | 4.1 -> 1.0 |
| per attempt | AWGN 30 | auto | 100000 | 10/1024 | 72.98 | 84.18 | +11.20 (+0.0 .. +41.3) | 6 / 0 of 8 | 2.6 -> 0.0 |
| per attempt | AWGN 30 | auto | 100000 | 100/4096 | 70.43 | 70.42 | -0.01 (-0.0 .. +3.2) | 7 / 6 of 8 | 4.1 -> 4.0 |
| per attempt | AWGN 30 | auto | 1000000 | 10/1024 | 76.27 | 89.11 | +12.84 (+7.3 .. +16.7) | 8 / 0 of 8 | 19.9 -> 0.0 |
| per attempt | AWGN 30 | auto | 1000000 | 100/4096 | 75.61 | 77.68 | +2.07 (+1.2 .. +3.6) | 8 / 0 of 8 | 8.2 -> 1.0 |
| per attempt | AWGN 30 | fixed | 100000 | 100/4096 | 62.39 | 63.69 | +1.97 (-0.0 .. +10.2) | 7 / 3 of 8 | 11.0 -> 8.9 |
| per attempt | AWGN 30 | fixed | 1000000 | 100/4096 | 73.98 | 77.23 | +3.25 (+1.4 .. +5.5) | 8 / 0 of 8 | 16.0 -> 7.8 |
| per attempt | STRESS 25 | auto | 1 | 100/4096 | 0.00 | 0.00 | +0.00 (+0.0 .. +0.0) | 1 / 0 of 8 | 7.2 -> 5.1 |
| per attempt | STRESS 25 | auto | 1000 | 10/1024 | 8.65 | 8.64 | +0.00 (-0.0 .. +2.0) | 4 / 2 of 8 | 1.5 -> 1.1 |
| per attempt | STRESS 25 | auto | 1000 | 100/4096 | 4.11 | 4.11 | +0.00 (-0.0 .. +0.0) | 1 / 1 of 8 | 7.0 -> 4.8 |
| per attempt | STRESS 25 | auto | 10000 | 10/1024 | 34.50 | 34.50 | +0.00 (-0.0 .. +7.8) | 4 / 1 of 8 | 2.2 -> 1.8 |
| per attempt | STRESS 25 | auto | 10000 | 100/4096 | 18.77 | 24.89 | +0.00 (-11.2 .. +14.5) | 4 / 1 of 8 | 6.9 -> 5.2 |
| per attempt | STRESS 25 | auto | 100000 | 10/1024 | 33.97 | 37.22 | +4.32 (-5.1 .. +28.9) | 7 / 2 of 8 | 5.6 -> 4.4 |
| per attempt | STRESS 25 | auto | 100000 | 100/4096 | 35.11 | 35.39 | +0.00 (-9.8 .. +6.0) | 5 / 2 of 8 | 8.8 -> 7.4 |
| per attempt | STRESS 25 | auto | 1000000 | 10/1024 | 31.32 | 40.32 | +8.16 (+3.0 .. +12.4) | 8 / 0 of 8 | 39.6 -> 23.5 |
| per attempt | STRESS 25 | auto | 1000000 | 100/4096 | 35.12 | 37.98 | +1.89 (-4.1 .. +6.3) | 8 / 2 of 8 | 31.0 -> 27.0 |
| per attempt | STRESS 25 | fixed | 1000 | 100/4096 | 4.05 | 4.06 | +0.01 (-0.6 .. +0.9) | 8 / 4 of 8 | 8.6 -> 9.0 |
| per attempt | STRESS 25 | fixed | 10000 | 100/4096 | 26.74 | 24.30 | +0.00 (-9.4 .. +0.0) | 1 / 1 of 8 | 7.2 -> 7.5 |
| per attempt | STRESS 25 | fixed | 100000 | 100/4096 | 41.89 | 43.62 | +0.00 (-3.1 .. +6.1) | 3 / 1 of 8 | 11.0 -> 10.5 |
| per attempt | STRESS 25 | fixed | 1000000 | 100/4096 | 44.30 | 45.45 | +1.14 (-3.3 .. +4.8) | 8 / 3 of 8 | 49.9 -> 48.4 |
| per attempt | STRESS 35 | auto | 1 | 100/4096 | 0.00 | 0.00 | +0.00 (+0.0 .. +0.0) | 3 / 0 of 8 | 7.1 -> 5.1 |
| per attempt | STRESS 35 | auto | 1000 | 10/1024 | 8.32 | 8.64 | +0.00 (-0.0 .. +6.2) | 4 / 1 of 8 | 2.4 -> 0.9 |
| per attempt | STRESS 35 | auto | 10000 | 10/1024 | 39.81 | 41.16 | +0.00 (-0.0 .. +2.7) | 2 / 1 of 8 | 2.0 -> 1.9 |
| per attempt | STRESS 35 | auto | 10000 | 100/4096 | 25.23 | 26.15 | -0.00 (-0.0 .. +10.1) | 5 / 4 of 8 | 5.8 -> 4.8 |
| per attempt | STRESS 35 | auto | 100000 | 10/1024 | 40.19 | 46.00 | +3.54 (+0.0 .. +15.5) | 5 / 0 of 8 | 6.8 -> 4.2 |
| per attempt | STRESS 35 | auto | 100000 | 100/4096 | 42.86 | 43.20 | +0.00 (-22.3 .. +10.7) | 6 / 3 of 8 | 9.4 -> 7.8 |
| per attempt | STRESS 35 | auto | 1000000 | 10/1024 | 38.44 | 47.39 | +7.68 (-3.0 .. +13.7) | 8 / 1 of 8 | 48.4 -> 30.1 |
| per attempt | STRESS 35 | auto | 1000000 | 100/4096 | 42.72 | 44.30 | +1.14 (-5.4 .. +5.4) | 8 / 3 of 8 | 37.9 -> 34.8 |
| per attempt | STRESS 35 | fixed | 1000 | 100/4096 | 3.41 | 3.91 | +0.01 (-0.6 .. +1.6) | 5 / 1 of 8 | 11.9 -> 10.1 |
| per attempt | STRESS 35 | fixed | 10000 | 100/4096 | 18.79 | 25.23 | +4.12 (-0.0 .. +13.2) | 6 / 1 of 8 | 12.4 -> 9.6 |
| per attempt | STRESS 35 | fixed | 100000 | 100/4096 | 40.33 | 49.95 | +7.25 (-7.0 .. +18.4) | 8 / 1 of 8 | 20.4 -> 14.2 |
| per attempt | STRESS 35 | fixed | 1000000 | 100/4096 | 50.30 | 54.09 | +3.05 (+1.1 .. +9.3) | 8 / 0 of 8 | 87.8 -> 70.9 |

## a: the profile difference alone, `pi4_hat150` against `pi4_batch_neon` (both with the fixed harness, goodput kbit/s)

| group | rows | rows changed | rows down | min | median | max |
|---|---|---|---|---|---|---|
| per attempt, auto, 10/1024, long (100 kB, 1 MB) | 12 | 2 | 0 | +0.00 | +0.00 | +0.00 |
| per attempt, auto, 10/1024, short (<= 10 kB) | 18 | 6 | 0 | +0.00 | +0.00 | +0.00 |
| per attempt, auto, long (100 kB, 1 MB) | 12 | 10 | 1 | -0.01 | +0.00 | +0.25 |
| per attempt, auto, short (<= 10 kB) | 18 | 12 | 0 | -0.00 | +0.00 | +0.01 |
| per attempt, fixed, long (100 kB, 1 MB) | 12 | 11 | 1 | -0.01 | +0.00 | +0.13 |
| per attempt, fixed, short (<= 10 kB) | 18 | 9 | 1 | -0.17 | +0.00 | +1.23 |

| row | old | new | diff (range) | seeds changed / down | retries old -> new |
|---|---|---|---|---|---|
| per attempt | ALPINE 20 | auto | 1 | 100/4096 | 0.01 | 0.01 | +0.00 (+0.0 .. +0.0) | 1 / 0 of 8 | 4.1 -> 3.0 |
| per attempt | ALPINE 20 | auto | 1000 | 100/4096 | 6.16 | 5.84 | +0.00 (-1.2 .. +0.0) | 1 / 1 of 8 | 2.8 -> 1.8 |
| per attempt | ALPINE 20 | auto | 10000 | 10/1024 | 42.42 | 42.42 | +0.00 (-0.0 .. +0.0) | 1 / 1 of 8 | 0.8 -> 0.8 |
| per attempt | ALPINE 20 | auto | 10000 | 100/4096 | 32.73 | 32.99 | +0.00 (-0.9 .. +1.5) | 4 / 3 of 8 | 3.2 -> 2.1 |
| per attempt | ALPINE 20 | auto | 100000 | 10/1024 | 45.27 | 45.27 | +0.00 (-0.0 .. +0.0) | 1 / 1 of 8 | 3.5 -> 3.5 |
| per attempt | ALPINE 20 | auto | 100000 | 100/4096 | 41.00 | 45.92 | +0.00 (-1.7 .. +9.8) | 2 / 1 of 8 | 7.1 -> 5.6 |
| per attempt | ALPINE 20 | auto | 1000000 | 100/4096 | 40.87 | 41.84 | +0.00 (-0.0 .. +4.6) | 3 / 1 of 8 | 25.9 -> 27.1 |
| per attempt | ALPINE 20 | fixed | 1000 | 100/4096 | 4.21 | 4.30 | +0.09 (-0.7 .. +0.7) | 8 / 1 of 8 | 7.0 -> 9.0 |
| per attempt | ALPINE 20 | fixed | 100000 | 100/4096 | 49.03 | 49.03 | +0.00 (-0.0 .. +0.0) | 1 / 1 of 8 | 9.6 -> 9.6 |
| per attempt | ALPINE 20 | fixed | 1000000 | 100/4096 | 50.52 | 50.77 | +0.00 (-0.5 .. +0.6) | 3 / 2 of 8 | 26.8 -> 26.5 |
| per attempt | ALPINE 30 | auto | 1 | 100/4096 | 0.00 | 0.01 | +0.01 (+0.0 .. +0.0) | 7 / 0 of 8 | 7.0 -> 1.8 |
| per attempt | ALPINE 30 | auto | 1000 | 10/1024 | 10.27 | 10.27 | +0.00 (-0.0 .. +0.0) | 1 / 1 of 8 | 0.2 -> 0.2 |
| per attempt | ALPINE 30 | auto | 10000 | 100/4096 | 36.38 | 36.38 | +0.00 (-0.0 .. +0.0) | 1 / 1 of 8 | 4.1 -> 1.5 |
| per attempt | ALPINE 30 | auto | 100000 | 100/4096 | 65.84 | 65.84 | +0.00 (-0.0 .. +0.0) | 2 / 2 of 8 | 5.8 -> 4.2 |
| per attempt | ALPINE 30 | fixed | 1000 | 100/4096 | 4.39 | 4.21 | +0.00 (-0.8 .. +0.0) | 3 / 3 of 8 | 9.5 -> 7.5 |
| per attempt | ALPINE 30 | fixed | 10000 | 100/4096 | 23.91 | 23.91 | +0.00 (-0.0 .. +0.0) | 1 / 1 of 8 | 9.9 -> 7.2 |
| per attempt | ALPINE 30 | fixed | 100000 | 100/4096 | 59.25 | 59.25 | -0.00 (-0.0 .. +0.0) | 4 / 4 of 8 | 12.1 -> 12.1 |
| per attempt | ALPINE 30 | fixed | 1000000 | 100/4096 | 71.22 | 71.22 | +0.00 (-0.5 .. +0.6) | 2 / 1 of 8 | 24.0 -> 22.0 |
| per attempt | AWGN 15 | auto | 10000 | 100/4096 | 26.74 | 26.73 | +0.00 (-3.0 .. +0.0) | 2 / 2 of 8 | 1.0 -> 1.0 |
| per attempt | AWGN 15 | auto | 100000 | 100/4096 | 53.24 | 53.24 | +0.00 (-1.1 .. +1.1) | 5 / 3 of 8 | 3.0 -> 2.6 |
| per attempt | AWGN 15 | auto | 1000000 | 100/4096 | 56.34 | 56.19 | +0.00 (-0.7 .. +0.0) | 2 / 1 of 8 | 9.0 -> 8.8 |
| per attempt | AWGN 15 | fixed | 1000 | 100/4096 | 4.46 | 4.29 | -0.17 (-0.2 .. -0.2) | 8 / 8 of 8 | 6.0 -> 8.0 |
| per attempt | AWGN 15 | fixed | 10000 | 100/4096 | 18.75 | 19.98 | +1.23 (+1.2 .. +1.2) | 8 / 0 of 8 | 9.0 -> 5.0 |
| per attempt | AWGN 15 | fixed | 100000 | 100/4096 | 29.84 | 29.97 | +0.13 (+0.1 .. +0.1) | 8 / 0 of 8 | 6.0 -> 5.0 |
| per attempt | AWGN 15 | fixed | 1000000 | 100/4096 | 31.39 | 31.38 | -0.01 (-0.0 .. +0.0) | 5 / 5 of 8 | 6.0 -> 8.0 |
| per attempt | AWGN 30 | auto | 1 | 100/4096 | 0.00 | 0.01 | +0.01 (+0.0 .. +0.0) | 8 / 0 of 8 | 7.0 -> 1.0 |
| per attempt | AWGN 30 | auto | 100000 | 100/4096 | 70.43 | 70.42 | -0.01 (-0.0 .. +0.0) | 7 / 7 of 8 | 4.0 -> 4.0 |
| per attempt | AWGN 30 | fixed | 100000 | 100/4096 | 63.69 | 63.69 | +0.00 (-0.0 .. +0.0) | 3 / 3 of 8 | 10.0 -> 8.9 |
| per attempt | STRESS 25 | auto | 1 | 100/4096 | 0.00 | 0.00 | +0.00 (+0.0 .. +0.0) | 1 / 0 of 8 | 7.2 -> 5.1 |
| per attempt | STRESS 25 | auto | 1000 | 10/1024 | 8.65 | 8.64 | +0.00 (-0.0 .. +0.0) | 2 / 2 of 8 | 1.1 -> 1.1 |
| per attempt | STRESS 25 | auto | 1000 | 100/4096 | 4.11 | 4.11 | +0.00 (-0.0 .. +0.0) | 1 / 1 of 8 | 7.0 -> 4.8 |
| per attempt | STRESS 25 | auto | 10000 | 10/1024 | 34.46 | 34.50 | +0.00 (-0.0 .. +3.2) | 2 / 1 of 8 | 1.9 -> 1.8 |
| per attempt | STRESS 25 | auto | 10000 | 100/4096 | 21.91 | 24.89 | +0.00 (-11.2 .. +14.5) | 4 / 2 of 8 | 6.8 -> 5.2 |
| per attempt | STRESS 25 | auto | 100000 | 100/4096 | 34.41 | 35.39 | +0.00 (-0.8 .. +1.6) | 3 / 1 of 8 | 8.1 -> 7.4 |
| per attempt | STRESS 25 | auto | 1000000 | 10/1024 | 40.32 | 40.32 | +0.00 (-0.0 .. +0.0) | 1 / 1 of 8 | 23.5 -> 23.5 |
| per attempt | STRESS 25 | auto | 1000000 | 100/4096 | 37.40 | 37.98 | +0.25 (-0.8 .. +3.1) | 7 / 2 of 8 | 27.5 -> 27.0 |
| per attempt | STRESS 25 | fixed | 1000 | 100/4096 | 4.05 | 4.06 | +0.01 (-0.6 .. +0.9) | 8 / 4 of 8 | 8.6 -> 9.0 |
| per attempt | STRESS 25 | fixed | 10000 | 100/4096 | 26.74 | 24.30 | +0.00 (-9.4 .. +0.0) | 1 / 1 of 8 | 7.2 -> 7.5 |
| per attempt | STRESS 25 | fixed | 100000 | 100/4096 | 45.52 | 43.62 | +0.00 (-6.3 .. +0.0) | 1 / 1 of 8 | 10.2 -> 10.5 |
| per attempt | STRESS 25 | fixed | 1000000 | 100/4096 | 46.12 | 45.45 | +0.00 (-6.5 .. +1.1) | 3 / 1 of 8 | 45.9 -> 48.4 |
| per attempt | STRESS 35 | auto | 1 | 100/4096 | 0.00 | 0.00 | +0.00 (+0.0 .. +0.0) | 3 / 0 of 8 | 7.1 -> 5.1 |
| per attempt | STRESS 35 | auto | 1000 | 10/1024 | 8.65 | 8.64 | +0.00 (-0.0 .. +0.0) | 3 / 3 of 8 | 0.9 -> 0.9 |
| per attempt | STRESS 35 | auto | 10000 | 10/1024 | 41.17 | 41.16 | +0.00 (-0.0 .. +0.0) | 2 / 2 of 8 | 1.9 -> 1.9 |
| per attempt | STRESS 35 | auto | 10000 | 100/4096 | 26.16 | 26.15 | -0.00 (-0.0 .. +0.0) | 4 / 4 of 8 | 5.5 -> 4.8 |
| per attempt | STRESS 35 | auto | 100000 | 100/4096 | 43.20 | 43.20 | +0.00 (-0.0 .. +0.0) | 2 / 2 of 8 | 9.2 -> 7.8 |
| per attempt | STRESS 35 | auto | 1000000 | 100/4096 | 44.30 | 44.30 | +0.00 (-2.1 .. +1.3) | 2 / 1 of 8 | 34.6 -> 34.8 |
| per attempt | STRESS 35 | fixed | 1000 | 100/4096 | 3.91 | 3.91 | +0.00 (-0.6 .. +0.0) | 3 / 2 of 8 | 11.1 -> 10.1 |
| per attempt | STRESS 35 | fixed | 10000 | 100/4096 | 25.23 | 25.23 | +0.00 (-0.0 .. +0.9) | 4 / 3 of 8 | 11.2 -> 9.6 |
| per attempt | STRESS 35 | fixed | 100000 | 100/4096 | 49.95 | 49.95 | +0.00 (-0.0 .. +4.0) | 2 / 1 of 8 | 16.4 -> 14.2 |
| per attempt | STRESS 35 | fixed | 1000000 | 100/4096 | 54.09 | 54.09 | +0.00 (-0.0 .. +0.9) | 3 / 1 of 8 | 74.1 -> 70.9 |

## a: Table 2 of the published run (old receiver server): scan 10 / 1024 against 100 / 4096, auto rows (goodput kbit/s)

`10/1024 - 100/4096` per row (paired median over seeds); min / median / max over the rows of the group

| group | rows | rows down | min | median | max |
|---|---|---|---|---|---|
| per attempt, auto, long (100 kB, 1 MB) | 12 | 0 | +1.98 | +7.14 | +13.76 |
| per attempt, auto, short (<= 10 kB) | 18 | 0 | +0.00 | +4.18 | +16.48 |

| row | 10/1024 | 100/4096 | 10/1024 - 100/4096 |
|---|---|---|---|
| per attempt | ALPINE 20 | auto | 1 | 0.01 | 0.01 | +0.00 (+0.0 .. +0.0) |
| per attempt | ALPINE 20 | auto | 1000 | 9.45 | 5.84 | +3.87 (+1.0 .. +4.7) |
| per attempt | ALPINE 20 | auto | 10000 | 42.42 | 32.99 | +9.67 (-3.8 .. +20.8) |
| per attempt | ALPINE 20 | auto | 100000 | 45.27 | 45.92 | +6.98 (-6.5 .. +13.4) |
| per attempt | ALPINE 20 | auto | 1000000 | 43.72 | 41.84 | +3.10 (-2.8 .. +6.3) |
| per attempt | ALPINE 30 | auto | 1 | 0.01 | 0.01 | +0.00 (+0.0 .. +0.0) |
| per attempt | ALPINE 30 | auto | 1000 | 10.27 | 6.16 | +4.11 (+1.8 .. +4.4) |
| per attempt | ALPINE 30 | auto | 10000 | 51.14 | 36.38 | +14.98 (-0.7 .. +16.6) |
| per attempt | ALPINE 30 | auto | 100000 | 78.41 | 65.84 | +11.45 (+6.4 .. +21.4) |
| per attempt | ALPINE 30 | auto | 1000000 | 81.47 | 71.39 | +9.95 (+9.1 .. +12.4) |
| per attempt | AWGN 15 | auto | 1 | 0.01 | 0.01 | +0.00 (+0.0 .. +0.0) |
| per attempt | AWGN 15 | auto | 1000 | 9.58 | 5.13 | +4.45 (+4.5 .. +4.7) |
| per attempt | AWGN 15 | auto | 10000 | 37.95 | 26.73 | +11.68 (+8.3 .. +13.4) |
| per attempt | AWGN 15 | auto | 100000 | 60.21 | 53.24 | +7.29 (+6.3 .. +23.4) |
| per attempt | AWGN 15 | auto | 1000000 | 64.19 | 56.19 | +7.96 (+4.1 .. +10.1) |
| per attempt | AWGN 30 | auto | 1 | 0.01 | 0.01 | +0.00 (+0.0 .. +0.0) |
| per attempt | AWGN 30 | auto | 1000 | 10.27 | 6.16 | +4.11 (+4.1 .. +4.2) |
| per attempt | AWGN 30 | auto | 10000 | 51.14 | 36.38 | +14.76 (+14.8 .. +15.2) |
| per attempt | AWGN 30 | auto | 100000 | 84.18 | 70.42 | +13.76 (+13.7 .. +13.8) |
| per attempt | AWGN 30 | auto | 1000000 | 89.11 | 77.68 | +11.43 (+11.2 .. +11.5) |
| per attempt | STRESS 25 | auto | 1 | 0.01 | 0.00 | +0.01 (+0.0 .. +0.0) |
| per attempt | STRESS 25 | auto | 1000 | 8.64 | 4.11 | +4.98 (+1.5 .. +8.9) |
| per attempt | STRESS 25 | auto | 10000 | 34.50 | 24.89 | +15.33 (-1.3 .. +38.4) |
| per attempt | STRESS 25 | auto | 100000 | 37.22 | 35.39 | +4.29 (-6.5 .. +26.1) |
| per attempt | STRESS 25 | auto | 1000000 | 40.32 | 37.98 | +1.98 (-1.0 .. +3.5) |
| per attempt | STRESS 35 | auto | 1 | 0.01 | 0.00 | +0.01 (+0.0 .. +0.0) |
| per attempt | STRESS 35 | auto | 1000 | 8.64 | 5.00 | +4.24 (+1.5 .. +5.0) |
| per attempt | STRESS 35 | auto | 10000 | 41.16 | 26.15 | +16.48 (+0.5 .. +19.1) |
| per attempt | STRESS 35 | auto | 100000 | 46.00 | 43.20 | +6.10 (-1.8 .. +15.0) |
| per attempt | STRESS 35 | auto | 1000000 | 47.39 | 44.30 | +2.80 (+1.7 .. +6.0) |

## b: B.3 knob factorial (old server, delivered kbit/s; 112 rows, changed rows only)

| group | rows | rows changed | rows down | min | median | max |
|---|---|---|---|---|---|---|
| per attempt, auto, 10/1024, long (100 kB, 1 MB) | 6 | 6 | 0 | +0.77 | +7.81 | +10.64 |
| per attempt, auto, 10/1024, short (<= 10 kB) | 6 | 6 | 0 | +0.00 | +0.00 | +0.00 |
| per attempt, auto, 10/4096, long (100 kB, 1 MB) | 6 | 5 | 0 | +0.00 | +1.36 | +6.42 |
| per attempt, auto, 10/4096, short (<= 10 kB) | 6 | 1 | 0 | +0.00 | +0.00 | +0.00 |
| per attempt, auto, 100/1024, long (100 kB, 1 MB) | 6 | 6 | 0 | +0.50 | +3.35 | +10.13 |
| per attempt, auto, 100/1024, short (<= 10 kB) | 6 | 3 | 0 | +0.00 | +0.00 | +0.00 |
| per attempt, auto, long (100 kB, 1 MB) | 6 | 6 | 0 | +0.00 | +0.22 | +2.65 |
| per attempt, auto, short (<= 10 kB) | 6 | 2 | 0 | +0.00 | +0.00 | +0.00 |
| time-varying, auto, 10/1024, long (100 kB, 1 MB) | 8 | 8 | 0 | +0.60 | +1.20 | +8.66 |
| time-varying, auto, 10/1024, short (<= 10 kB) | 8 | 8 | 0 | +0.00 | +0.00 | +0.67 |
| time-varying, auto, 10/4096, long (100 kB, 1 MB) | 8 | 8 | 0 | +0.00 | +0.63 | +1.89 |
| time-varying, auto, 10/4096, short (<= 10 kB) | 8 | 5 | 0 | +0.00 | +0.00 | +0.00 |
| time-varying, auto, 100/1024, long (100 kB, 1 MB) | 8 | 8 | 0 | +0.00 | +0.10 | +0.47 |
| time-varying, auto, 100/1024, short (<= 10 kB) | 8 | 5 | 0 | +0.00 | +0.00 | +0.00 |
| time-varying, auto, long (100 kB, 1 MB) | 8 | 8 | 2 | -0.23 | +0.00 | +0.50 |
| time-varying, auto, short (<= 10 kB) | 8 | 2 | 0 | +0.00 | +0.00 | +0.00 |

| row | old | new | diff (range) | seeds changed / down | retries old -> new |
|---|---|---|---|---|---|
| per attempt | ALPINE 20 | auto | 1000 | 10/1024 | 8.01 | 9.22 | +0.00 (+0.0 .. +4.0) | 3 / 0 of 8 | 1.8 -> 1.2 |
| per attempt | ALPINE 20 | auto | 10000 | 10/1024 | 36.27 | 41.09 | +0.00 (+0.0 .. +19.0) | 3 / 0 of 8 | 2.4 -> 1.9 |
| per attempt | ALPINE 20 | auto | 10000 | 100/1024 | 27.25 | 32.08 | +0.00 (+0.0 .. +21.4) | 3 / 0 of 8 | 2.4 -> 2.4 |
| per attempt | ALPINE 20 | auto | 100000 | 10/1024 | 44.36 | 42.62 | +7.36 (-12.2 .. +14.8) | 8 / 2 of 8 | 7.2 -> 5.0 |
| per attempt | ALPINE 20 | auto | 100000 | 10/4096 | 40.69 | 42.77 | +0.00 (+0.0 .. +7.2) | 2 / 0 of 8 | 5.4 -> 4.8 |
| per attempt | ALPINE 20 | auto | 100000 | 100/1024 | 35.87 | 47.62 | +0.50 (-5.5 .. +25.0) | 5 / 1 of 8 | 6.1 -> 4.9 |
| per attempt | ALPINE 20 | auto | 100000 | 100/4096 | 36.50 | 37.91 | +0.00 (+0.0 .. +5.5) | 3 / 0 of 8 | 10.1 -> 9.8 |
| per attempt | ALPINE 20 | auto | 1000000 | 10/1024 | 34.70 | 43.12 | +7.88 (+1.4 .. +17.3) | 8 / 0 of 8 | 38.5 -> 25.0 |
| per attempt | ALPINE 20 | auto | 1000000 | 10/4096 | 38.43 | 43.01 | +4.80 (-1.6 .. +11.6) | 8 / 1 of 8 | 28.9 -> 25.1 |
| per attempt | ALPINE 20 | auto | 1000000 | 100/1024 | 39.23 | 43.33 | +2.16 (-2.1 .. +8.2) | 8 / 3 of 8 | 30.9 -> 25.2 |
| per attempt | ALPINE 20 | auto | 1000000 | 100/4096 | 40.48 | 39.17 | +0.43 (-5.4 .. +5.6) | 7 / 2 of 8 | 29.5 -> 28.8 |
| per attempt | AWGN 30 | auto | 1000 | 10/1024 | 9.75 | 9.75 | +0.00 (+0.0 .. +1.9) | 3 / 0 of 8 | 3.0 -> 2.5 |
| per attempt | AWGN 30 | auto | 10000 | 10/1024 | 49.63 | 49.63 | +0.00 (+0.0 .. +15.6) | 3 / 0 of 8 | 1.2 -> 0.9 |
| per attempt | AWGN 30 | auto | 10000 | 100/1024 | 42.28 | 42.28 | +0.00 (+0.0 .. +11.4) | 2 / 0 of 8 | 3.2 -> 3.0 |
| per attempt | AWGN 30 | auto | 100000 | 10/1024 | 72.05 | 82.69 | +10.64 (+5.9 .. +23.2) | 8 / 0 of 8 | 4.6 -> 0.1 |
| per attempt | AWGN 30 | auto | 100000 | 100/1024 | 63.34 | 73.47 | +10.13 (+0.0 .. +17.9) | 7 / 0 of 8 | 4.6 -> 3.0 |
| per attempt | AWGN 30 | auto | 100000 | 100/4096 | 68.61 | 68.61 | +0.00 (+0.0 .. +6.1) | 3 / 0 of 8 | 5.8 -> 5.2 |
| per attempt | AWGN 30 | auto | 1000000 | 10/1024 | 77.61 | 87.81 | +10.19 (+8.2 .. +15.8) | 8 / 0 of 8 | 18.6 -> 2.2 |
| per attempt | AWGN 30 | auto | 1000000 | 10/4096 | 84.21 | 84.54 | +0.33 (+0.0 .. +1.9) | 4 / 0 of 8 | 2.2 -> 1.0 |
| per attempt | AWGN 30 | auto | 1000000 | 100/1024 | 71.57 | 77.90 | +6.34 (+5.4 .. +10.6) | 8 / 0 of 8 | 17.4 -> 0.4 |
| per attempt | AWGN 30 | auto | 1000000 | 100/4096 | 75.01 | 77.45 | +2.41 (+1.5 .. +4.6) | 8 / 0 of 8 | 10.5 -> 5.4 |
| per attempt | STRESS 25 | auto | 1000 | 10/1024 | 8.27 | 8.27 | +0.00 (-1.1 .. +0.0) | 2 / 2 of 8 | 2.4 -> 2.5 |
| per attempt | STRESS 25 | auto | 1000 | 100/4096 | 3.46 | 3.64 | +0.00 (+0.0 .. +0.9) | 1 / 0 of 8 | 8.1 -> 7.9 |
| per attempt | STRESS 25 | auto | 10000 | 10/1024 | 34.61 | 33.16 | +0.00 (-2.9 .. +5.0) | 4 / 2 of 8 | 2.5 -> 3.0 |
| per attempt | STRESS 25 | auto | 10000 | 10/4096 | 27.92 | 30.97 | +0.00 (+0.0 .. +6.8) | 1 / 0 of 8 | 3.4 -> 3.6 |
| per attempt | STRESS 25 | auto | 10000 | 100/1024 | 25.86 | 27.55 | +0.00 (+0.0 .. +14.6) | 2 / 0 of 8 | 3.2 -> 3.0 |
| per attempt | STRESS 25 | auto | 10000 | 100/4096 | 22.68 | 22.68 | +0.00 (-2.1 .. +0.0) | 1 / 1 of 8 | 7.6 -> 7.6 |
| per attempt | STRESS 25 | auto | 100000 | 10/1024 | 40.63 | 38.09 | +0.77 (-13.4 .. +20.2) | 7 / 3 of 8 | 5.5 -> 4.9 |
| per attempt | STRESS 25 | auto | 100000 | 10/4096 | 33.78 | 39.82 | +6.42 (-2.7 .. +18.4) | 6 / 1 of 8 | 6.2 -> 5.0 |
| per attempt | STRESS 25 | auto | 100000 | 100/1024 | 32.95 | 36.80 | +3.77 (+0.0 .. +21.8) | 6 / 0 of 8 | 7.1 -> 6.6 |
| per attempt | STRESS 25 | auto | 100000 | 100/4096 | 35.05 | 35.05 | +0.00 (-25.1 .. +18.3) | 2 / 1 of 8 | 9.2 -> 9.2 |
| per attempt | STRESS 25 | auto | 1000000 | 10/1024 | 31.14 | 39.42 | +7.75 (+3.8 .. +10.7) | 8 / 0 of 8 | 39.0 -> 23.5 |
| per attempt | STRESS 25 | auto | 1000000 | 10/4096 | 35.19 | 38.79 | +2.39 (-1.6 .. +9.7) | 8 / 1 of 8 | 31.1 -> 24.1 |
| per attempt | STRESS 25 | auto | 1000000 | 100/1024 | 34.62 | 38.07 | +2.93 (-0.8 .. +4.2) | 8 / 1 of 8 | 29.6 -> 25.9 |
| per attempt | STRESS 25 | auto | 1000000 | 100/4096 | 34.91 | 37.01 | +2.65 (-1.1 .. +4.6) | 8 / 2 of 8 | 34.2 -> 28.1 |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000 | 10/1024 | 9.21 | 9.36 | +0.00 (+0.0 .. +3.3) | 1 / 0 of 8 | 1.0 -> 0.8 |
| varying_norm 1 Hz | ALPINE 20 | auto | 10000 | 10/1024 | 17.56 | 24.96 | +0.00 (+0.0 .. +15.2) | 1 / 0 of 8 | 3.5 -> 3.1 |
| varying_norm 1 Hz | ALPINE 20 | auto | 10000 | 100/1024 | 16.37 | 16.37 | +0.00 (-5.0 .. +0.0) | 2 / 2 of 8 | 3.6 -> 3.9 |
| varying_norm 1 Hz | ALPINE 20 | auto | 10000 | 100/4096 | 12.19 | 13.81 | +0.00 (+0.0 .. +6.5) | 1 / 0 of 8 | 8.0 -> 8.1 |
| varying_norm 1 Hz | ALPINE 20 | auto | 100000 | 10/1024 | 12.33 | 11.25 | +0.90 (-5.8 .. +5.9) | 7 / 2 of 8 | 12.0 -> 9.9 |
| varying_norm 1 Hz | ALPINE 20 | auto | 100000 | 10/4096 | 10.96 | 11.24 | +0.00 (-0.0 .. +2.8) | 4 / 1 of 8 | 11.0 -> 10.4 |
| varying_norm 1 Hz | ALPINE 20 | auto | 100000 | 100/1024 | 9.20 | 9.20 | +0.00 (+0.0 .. +10.0) | 2 / 0 of 8 | 8.1 -> 8.6 |
| varying_norm 1 Hz | ALPINE 20 | auto | 100000 | 100/4096 | 14.13 | 13.92 | -0.01 (-2.3 .. +0.0) | 4 / 4 of 8 | 14.8 -> 14.9 |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000000 | 10/1024 | 7.50 | 15.61 | +8.66 (+5.6 .. +10.5) | 8 / 0 of 8 | 79.0 -> 82.2 |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000000 | 10/4096 | 13.32 | 14.99 | +1.04 (-0.5 .. +3.9) | 8 / 1 of 8 | 83.9 -> 81.0 |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000000 | 100/1024 | 13.60 | 14.20 | +0.47 (-2.1 .. +3.2) | 8 / 1 of 8 | 79.4 -> 77.2 |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000000 | 100/4096 | 14.55 | 15.25 | -0.23 (-1.3 .. +2.1) | 8 / 6 of 8 | 85.8 -> 83.8 |
| varying_norm 1 Hz | STRESS 25 | auto | 1000 | 10/1024 | 7.17 | 7.17 | +0.00 (+0.0 .. +1.1) | 2 / 0 of 8 | 3.4 -> 2.8 |
| varying_norm 1 Hz | STRESS 25 | auto | 1000 | 100/1024 | 4.29 | 4.29 | +0.00 (+0.0 .. +0.3) | 1 / 0 of 8 | 6.0 -> 6.0 |
| varying_norm 1 Hz | STRESS 25 | auto | 10000 | 10/1024 | 5.89 | 7.47 | +0.67 (+0.0 .. +6.3) | 5 / 0 of 8 | 6.4 -> 4.8 |
| varying_norm 1 Hz | STRESS 25 | auto | 10000 | 10/4096 | 6.82 | 6.84 | +0.00 (+0.0 .. +0.4) | 2 / 0 of 8 | 6.1 -> 6.1 |
| varying_norm 1 Hz | STRESS 25 | auto | 10000 | 100/1024 | 12.16 | 11.32 | +0.00 (-7.7 .. +0.0) | 3 / 3 of 8 | 6.0 -> 5.8 |
| varying_norm 1 Hz | STRESS 25 | auto | 100000 | 10/1024 | 5.28 | 6.01 | +0.79 (+0.1 .. +1.9) | 8 / 0 of 8 | 14.5 -> 7.5 |
| varying_norm 1 Hz | STRESS 25 | auto | 100000 | 10/4096 | 5.78 | 5.99 | +0.07 (+0.0 .. +0.3) | 5 / 0 of 8 | 9.4 -> 9.0 |
| varying_norm 1 Hz | STRESS 25 | auto | 100000 | 100/1024 | 6.12 | 5.88 | +0.00 (-1.8 .. +0.1) | 4 / 3 of 8 | 8.1 -> 8.4 |
| varying_norm 1 Hz | STRESS 25 | auto | 100000 | 100/4096 | 5.88 | 5.92 | +0.00 (+0.0 .. +0.2) | 3 / 0 of 8 | 13.1 -> 11.8 |
| varying_norm 1 Hz | STRESS 25 | auto | 1000000 | 10/1024 | 5.07 | 7.04 | +1.84 (+1.3 .. +2.5) | 8 / 0 of 8 | 56.6 -> 64.9 |
| varying_norm 1 Hz | STRESS 25 | auto | 1000000 | 10/4096 | 6.23 | 6.94 | +0.77 (+0.3 .. +1.4) | 8 / 0 of 8 | 58.8 -> 62.6 |
| varying_norm 1 Hz | STRESS 25 | auto | 1000000 | 100/1024 | 6.88 | 6.96 | +0.21 (-0.5 .. +1.0) | 8 / 3 of 8 | 61.1 -> 62.2 |
| varying_norm 1 Hz | STRESS 25 | auto | 1000000 | 100/4096 | 6.60 | 7.16 | +0.50 (-0.1 .. +0.9) | 8 / 1 of 8 | 65.6 -> 68.9 |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000 | 10/1024 | 5.98 | 5.98 | +0.00 (+0.0 .. +0.4) | 1 / 0 of 8 | 1.6 -> 1.6 |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000 | 10/4096 | 5.57 | 5.57 | +0.00 (-0.2 .. +0.0) | 1 / 1 of 8 | 3.2 -> 3.4 |
| varying_norm 5 Hz | ALPINE 20 | auto | 10000 | 10/1024 | 7.55 | 7.57 | +0.00 (-1.1 .. +1.9) | 4 / 2 of 8 | 3.1 -> 2.9 |
| varying_norm 5 Hz | ALPINE 20 | auto | 10000 | 10/4096 | 11.30 | 11.99 | +0.00 (+0.0 .. +1.4) | 1 / 0 of 8 | 4.0 -> 3.9 |
| varying_norm 5 Hz | ALPINE 20 | auto | 10000 | 100/1024 | 12.09 | 12.09 | +0.00 (+0.0 .. +1.4) | 1 / 0 of 8 | 3.0 -> 2.9 |
| varying_norm 5 Hz | ALPINE 20 | auto | 100000 | 10/1024 | 7.84 | 9.43 | +1.22 (+0.0 .. +7.2) | 7 / 0 of 8 | 11.1 -> 6.4 |
| varying_norm 5 Hz | ALPINE 20 | auto | 100000 | 10/4096 | 13.07 | 14.89 | +0.53 (+0.0 .. +5.1) | 5 / 0 of 8 | 9.2 -> 8.4 |
| varying_norm 5 Hz | ALPINE 20 | auto | 100000 | 100/1024 | 13.69 | 13.69 | +0.00 (-0.9 .. +0.3) | 2 / 1 of 8 | 7.8 -> 8.0 |
| varying_norm 5 Hz | ALPINE 20 | auto | 100000 | 100/4096 | 12.89 | 12.89 | +0.00 (-1.3 .. +1.5) | 4 / 1 of 8 | 12.2 -> 12.0 |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000000 | 10/1024 | 6.18 | 13.00 | +6.57 (+3.5 .. +9.4) | 8 / 0 of 8 | 60.6 -> 72.0 |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000000 | 10/4096 | 12.91 | 14.77 | +1.89 (+0.9 .. +4.0) | 8 / 0 of 8 | 68.8 -> 73.2 |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000000 | 100/1024 | 13.27 | 13.77 | +0.47 (-0.3 .. +2.1) | 6 / 1 of 8 | 72.4 -> 72.1 |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000000 | 100/4096 | 14.03 | 13.47 | +0.16 (-1.7 .. +1.3) | 8 / 4 of 8 | 81.0 -> 76.6 |
| varying_norm 5 Hz | STRESS 25 | auto | 1000 | 10/1024 | 4.65 | 4.65 | +0.00 (-1.2 .. +0.0) | 3 / 2 of 8 | 3.0 -> 3.9 |
| varying_norm 5 Hz | STRESS 25 | auto | 1000 | 10/4096 | 4.74 | 4.46 | +0.00 (-0.6 .. +0.0) | 1 / 1 of 8 | 5.5 -> 5.8 |
| varying_norm 5 Hz | STRESS 25 | auto | 1000 | 100/4096 | 3.11 | 3.58 | +0.00 (+0.0 .. +2.0) | 1 / 0 of 8 | 7.0 -> 6.6 |
| varying_norm 5 Hz | STRESS 25 | auto | 10000 | 10/1024 | 4.53 | 4.60 | +0.00 (-1.0 .. +1.3) | 4 / 2 of 8 | 4.5 -> 4.4 |
| varying_norm 5 Hz | STRESS 25 | auto | 10000 | 10/4096 | 4.74 | 4.74 | +0.00 (-4.9 .. +0.6) | 2 / 1 of 8 | 5.8 -> 5.9 |
| varying_norm 5 Hz | STRESS 25 | auto | 10000 | 100/1024 | 4.45 | 4.48 | +0.00 (-0.4 .. +0.1) | 2 / 1 of 8 | 4.4 -> 4.8 |
| varying_norm 5 Hz | STRESS 25 | auto | 100000 | 10/1024 | 4.75 | 5.38 | +0.60 (+0.4 .. +1.1) | 8 / 0 of 8 | 16.9 -> 9.1 |
| varying_norm 5 Hz | STRESS 25 | auto | 100000 | 10/4096 | 5.38 | 5.32 | +0.00 (-0.4 .. +0.8) | 6 / 3 of 8 | 12.0 -> 9.9 |
| varying_norm 5 Hz | STRESS 25 | auto | 100000 | 100/1024 | 5.29 | 5.26 | +0.00 (-0.2 .. +0.0) | 2 / 2 of 8 | 9.2 -> 9.1 |
| varying_norm 5 Hz | STRESS 25 | auto | 100000 | 100/4096 | 5.44 | 5.60 | +0.00 (+0.0 .. +0.3) | 2 / 0 of 8 | 14.9 -> 14.1 |
| varying_norm 5 Hz | STRESS 25 | auto | 1000000 | 10/1024 | 4.77 | 6.03 | +1.18 (+0.4 .. +1.8) | 8 / 0 of 8 | 63.9 -> 53.2 |
| varying_norm 5 Hz | STRESS 25 | auto | 1000000 | 10/4096 | 5.48 | 6.22 | +0.72 (-0.1 .. +1.8) | 7 / 1 of 8 | 49.0 -> 52.6 |
| varying_norm 5 Hz | STRESS 25 | auto | 1000000 | 100/1024 | 5.55 | 5.82 | +0.37 (+0.0 .. +0.8) | 7 / 0 of 8 | 47.8 -> 49.2 |
| varying_norm 5 Hz | STRESS 25 | auto | 1000000 | 100/4096 | 5.78 | 5.98 | +0.25 (-0.6 .. +0.9) | 7 / 2 of 8 | 56.4 -> 58.6 |

## b: knobs after the fix, 1024 against 4096 blocks (delivered kbit/s)

`10/1024 - 10/4096` per row (paired median over seeds); min / median / max over the rows of the group

| group | rows | rows down | min | median | max |
|---|---|---|---|---|---|
| per attempt, auto, long (100 kB, 1 MB) | 6 | 0 | +0.22 | +1.07 | +3.27 |
| per attempt, auto, short (<= 10 kB) | 6 | 0 | +0.46 | +0.65 | +2.78 |
| time-varying, auto, long (100 kB, 1 MB) | 8 | 5 | -0.29 | -0.05 | +0.31 |
| time-varying, auto, short (<= 10 kB) | 8 | 3 | -0.33 | +0.30 | +1.92 |

`10/1024 - 100/4096` per row (paired median over seeds); min / median / max over the rows of the group

| group | rows | rows down | min | median | max |
|---|---|---|---|---|---|
| per attempt, auto, long (100 kB, 1 MB) | 6 | 0 | +1.57 | +5.37 | +14.08 |
| per attempt, auto, short (<= 10 kB) | 6 | 0 | +4.47 | +8.47 | +19.42 |
| time-varying, auto, long (100 kB, 1 MB) | 8 | 4 | -0.41 | +0.07 | +1.25 |
| time-varying, auto, short (<= 10 kB) | 8 | 2 | -2.90 | +1.98 | +8.38 |

`10/4096 - 100/4096` per row (paired median over seeds); min / median / max over the rows of the group

| group | rows | rows down | min | median | max |
|---|---|---|---|---|---|
| per attempt, auto, long (100 kB, 1 MB) | 6 | 1 | -0.12 | +4.56 | +10.88 |
| per attempt, auto, short (<= 10 kB) | 6 | 0 | +3.43 | +7.63 | +16.64 |
| time-varying, auto, long (100 kB, 1 MB) | 8 | 4 | -1.87 | -0.07 | +1.51 |
| time-varying, auto, short (<= 10 kB) | 8 | 2 | -1.49 | +2.01 | +4.43 |

| row | 10/1024 | 10/4096 | 100/4096 | 10/1024 - 10/4096 | 10/1024 - 100/4096 | 10/4096 - 100/4096 |
|---|---|---|---|---|---|---|
| per attempt | ALPINE 20 | auto | 1000 | 9.22 | 8.51 | 3.90 | +0.48 (+0.3 .. +1.1) | +5.19 (+1.9 .. +8.4) | +4.60 (+1.4 .. +7.8) |
| per attempt | ALPINE 20 | auto | 10000 | 41.09 | 38.54 | 27.11 | +1.53 (+0.5 .. +4.5) | +14.46 (-0.1 .. +23.2) | +12.72 (-2.8 .. +18.7) |
| per attempt | ALPINE 20 | auto | 100000 | 42.62 | 42.77 | 37.91 | +1.22 (-21.1 .. +13.7) | +2.61 (-4.0 .. +24.0) | -0.12 (-9.7 .. +26.5) |
| per attempt | ALPINE 20 | auto | 1000000 | 43.12 | 43.01 | 39.17 | +0.24 (-1.3 .. +7.1) | +5.33 (+0.2 .. +7.8) | +4.13 (-2.0 .. +8.0) |
| per attempt | AWGN 30 | auto | 1000 | 9.75 | 9.29 | 3.83 | +0.46 (+0.3 .. +0.5) | +5.85 (+5.3 .. +5.9) | +5.46 (+4.8 .. +5.5) |
| per attempt | AWGN 30 | auto | 10000 | 49.63 | 46.85 | 30.20 | +2.78 (+2.8 .. +3.2) | +19.42 (+15.6 .. +19.4) | +16.64 (+12.8 .. +16.6) |
| per attempt | AWGN 30 | auto | 100000 | 82.69 | 79.50 | 68.61 | +3.20 (-2.5 .. +3.2) | +14.08 (+6.6 .. +14.1) | +10.88 (+9.1 .. +10.9) |
| per attempt | AWGN 30 | auto | 1000000 | 87.81 | 84.54 | 77.45 | +3.27 (+2.6 .. +3.3) | +10.24 (+9.4 .. +11.1) | +7.09 (+6.9 .. +7.8) |
| per attempt | STRESS 25 | auto | 1000 | 8.27 | 6.96 | 3.64 | +0.48 (-0.1 .. +3.9) | +4.47 (+2.4 .. +6.8) | +3.43 (+0.5 .. +6.3) |
| per attempt | STRESS 25 | auto | 10000 | 33.16 | 30.97 | 22.68 | +0.82 (-7.0 .. +2.3) | +11.09 (-7.4 .. +21.2) | +9.80 (-7.8 .. +27.2) |
| per attempt | STRESS 25 | auto | 100000 | 38.09 | 39.82 | 35.05 | +0.92 (-4.7 .. +6.0) | +5.41 (-15.0 .. +30.2) | +4.99 (-14.9 .. +28.8) |
| per attempt | STRESS 25 | auto | 1000000 | 39.42 | 38.79 | 37.01 | +0.22 (-2.4 .. +2.3) | +1.57 (-0.9 .. +4.8) | +1.07 (-2.4 .. +5.3) |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000 | 9.36 | 8.71 | 4.10 | +0.51 (+0.4 .. +4.1) | +5.05 (+3.3 .. +6.0) | +4.43 (+1.1 .. +5.5) |
| varying_norm 1 Hz | ALPINE 20 | auto | 10000 | 24.96 | 17.56 | 13.81 | +1.92 (-8.1 .. +19.3) | +8.38 (-4.0 .. +19.1) | +3.75 (-1.9 .. +15.0) |
| varying_norm 1 Hz | ALPINE 20 | auto | 100000 | 11.25 | 11.24 | 13.92 | -0.20 (-3.3 .. +7.4) | +0.20 (-9.6 .. +10.6) | -1.56 (-9.2 .. +7.6) |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000000 | 15.61 | 14.99 | 15.25 | +0.31 (-1.8 .. +2.8) | +1.25 (-2.1 .. +3.5) | +0.53 (-4.3 .. +3.3) |
| varying_norm 1 Hz | STRESS 25 | auto | 1000 | 7.17 | 5.51 | 3.58 | +0.40 (-0.8 .. +3.5) | +3.92 (-0.1 .. +6.5) | +2.03 (-0.1 .. +6.1) |
| varying_norm 1 Hz | STRESS 25 | auto | 10000 | 7.47 | 6.84 | 6.89 | -0.31 (-5.7 .. +9.3) | +1.17 (-10.1 .. +9.8) | -0.95 (-4.5 .. +9.9) |
| varying_norm 1 Hz | STRESS 25 | auto | 100000 | 6.01 | 5.99 | 5.92 | +0.21 (-0.5 .. +1.4) | +0.18 (-1.2 .. +1.3) | -0.15 (-1.1 .. +0.9) |
| varying_norm 1 Hz | STRESS 25 | auto | 1000000 | 7.04 | 6.94 | 7.16 | +0.03 (-0.4 .. +0.8) | -0.10 (-1.0 .. +0.6) | +0.01 (-0.8 .. +0.4) |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000 | 5.98 | 5.57 | 3.29 | +0.21 (-1.4 .. +2.8) | +2.79 (+1.1 .. +4.9) | +2.28 (+0.0 .. +6.2) |
| varying_norm 5 Hz | ALPINE 20 | auto | 10000 | 7.57 | 11.99 | 12.00 | -0.23 (-10.4 .. +1.6) | -2.90 (-8.6 .. +12.9) | +1.99 (-8.1 .. +14.3) |
| varying_norm 5 Hz | ALPINE 20 | auto | 100000 | 9.43 | 14.89 | 12.89 | -0.03 (-7.7 .. +3.5) | -0.41 (-11.5 .. +7.9) | -1.87 (-9.5 .. +11.8) |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000000 | 13.00 | 14.77 | 13.47 | -0.29 (-3.2 .. +2.2) | +0.56 (-3.4 .. +2.1) | +1.51 (-4.4 .. +3.7) |
| varying_norm 5 Hz | STRESS 25 | auto | 1000 | 4.65 | 4.46 | 3.58 | +0.38 (-3.6 .. +4.4) | +1.04 (-2.8 .. +6.3) | +1.29 (-2.8 .. +2.6) |
| varying_norm 5 Hz | STRESS 25 | auto | 10000 | 4.60 | 4.74 | 6.46 | -0.33 (-1.9 .. +7.8) | -2.33 (-6.0 .. +9.0) | -1.49 (-5.2 .. +5.6) |
| varying_norm 5 Hz | STRESS 25 | auto | 100000 | 5.38 | 5.32 | 5.60 | -0.07 (-1.3 .. +0.5) | -0.41 (-2.2 .. +0.4) | -0.17 (-1.9 .. +1.1) |
| varying_norm 5 Hz | STRESS 25 | auto | 1000000 | 6.03 | 6.22 | 5.98 | -0.20 (-1.0 .. +0.9) | -0.04 (-1.3 .. +0.5) | +0.09 (-0.5 .. +0.6) |

## c: R1 scan rows, per variant, scan_0090_fix against the re-run (delivered kbit/s; 138 rows, changed rows only)

| group | rows | rows changed | rows down | min | median | max |
|---|---|---|---|---|---|---|
| per attempt, auto, new 10/4096, long (100 kB, 1 MB) | 12 | 12 | 0 | +0.00 | +0.00 | +3.23 |
| per attempt, auto, new 10/4096, short (<= 10 kB) | 18 | 11 | 0 | +0.00 | +0.00 | +0.59 |
| per attempt, auto, new 100/4096, long (100 kB, 1 MB) | 12 | 12 | 0 | +0.00 | +1.53 | +6.84 |
| per attempt, auto, new 100/4096, short (<= 10 kB) | 18 | 4 | 0 | +0.00 | +0.00 | +0.00 |
| per attempt, auto, old 100/4096, long (100 kB, 1 MB) | 12 | 12 | 0 | +0.00 | +0.14 | +3.64 |
| per attempt, auto, old 100/4096, short (<= 10 kB) | 18 | 4 | 0 | +0.00 | +0.00 | +0.00 |
| time-varying, auto, new 10/4096, long (100 kB, 1 MB) | 8 | 8 | 0 | +0.31 | +0.98 | +4.18 |
| time-varying, auto, new 10/4096, short (<= 10 kB) | 8 | 8 | 0 | +0.00 | +0.00 | +0.07 |
| time-varying, auto, new 100/4096, long (100 kB, 1 MB) | 8 | 8 | 1 | -0.09 | +0.00 | +0.91 |
| time-varying, auto, new 100/4096, short (<= 10 kB) | 8 | 3 | 0 | +0.00 | +0.00 | +0.00 |
| time-varying, auto, old 100/4096, long (100 kB, 1 MB) | 8 | 7 | 1 | -0.30 | +0.00 | +0.52 |
| time-varying, auto, old 100/4096, short (<= 10 kB) | 8 | 3 | 0 | +0.00 | +0.00 | +0.00 |

| row | old | new | diff (range) | seeds changed / down | retries old -> new |
|---|---|---|---|---|---|
| per attempt | ALPINE 20 | auto | 1000 | new 10/4096 | 9.44 | 9.44 | +0.00 (+0.0 .. +2.6) | 1 / 0 of 8 | 0.8 -> 0.5 |
| per attempt | ALPINE 20 | auto | 10000 | new 10/4096 | 39.21 | 39.33 | +0.00 (+0.0 .. +9.4) | 1 / 0 of 8 | 1.1 -> 1.1 |
| per attempt | ALPINE 20 | auto | 100000 | new 10/4096 | 44.98 | 47.37 | +0.14 (-13.2 .. +8.0) | 5 / 1 of 8 | 4.2 -> 4.2 |
| per attempt | ALPINE 20 | auto | 100000 | new 100/4096 | 37.05 | 35.85 | +0.00 (-8.0 .. +4.3) | 3 / 1 of 8 | 7.8 -> 7.5 |
| per attempt | ALPINE 20 | auto | 100000 | old 100/4096 | 40.83 | 41.00 | +0.00 (-8.0 .. +2.4) | 4 / 2 of 8 | 6.1 -> 7.1 |
| per attempt | ALPINE 20 | auto | 1000000 | new 10/4096 | 40.21 | 43.21 | +2.27 (-3.0 .. +10.4) | 8 / 1 of 8 | 25.4 -> 23.2 |
| per attempt | ALPINE 20 | auto | 1000000 | new 100/4096 | 39.02 | 40.25 | +0.45 (-2.6 .. +3.7) | 8 / 4 of 8 | 27.5 -> 28.0 |
| per attempt | ALPINE 20 | auto | 1000000 | old 100/4096 | 38.80 | 40.87 | +0.94 (-3.1 .. +3.4) | 8 / 2 of 8 | 28.0 -> 25.9 |
| per attempt | ALPINE 30 | auto | 1000 | new 10/4096 | 9.59 | 9.59 | +0.00 (+0.0 .. +1.4) | 1 / 0 of 8 | 1.4 -> 1.1 |
| per attempt | ALPINE 30 | auto | 10000 | new 10/4096 | 45.79 | 50.05 | +0.59 (+0.0 .. +14.1) | 4 / 0 of 8 | 1.8 -> 1.2 |
| per attempt | ALPINE 30 | auto | 10000 | new 100/4096 | 38.28 | 38.28 | +0.00 (+0.0 .. +16.0) | 2 / 0 of 8 | 4.5 -> 4.1 |
| per attempt | ALPINE 30 | auto | 10000 | old 100/4096 | 36.38 | 36.38 | +0.00 (+0.0 .. +14.1) | 1 / 0 of 8 | 4.4 -> 4.1 |
| per attempt | ALPINE 30 | auto | 100000 | new 10/4096 | 75.72 | 76.99 | +0.00 (+0.0 .. +2.5) | 2 / 0 of 8 | 2.5 -> 2.2 |
| per attempt | ALPINE 30 | auto | 100000 | new 100/4096 | 63.62 | 70.30 | +4.19 (+0.0 .. +14.4) | 6 / 0 of 8 | 6.5 -> 5.2 |
| per attempt | ALPINE 30 | auto | 100000 | old 100/4096 | 61.65 | 65.84 | +0.00 (+0.0 .. +10.5) | 2 / 0 of 8 | 6.4 -> 5.8 |
| per attempt | ALPINE 30 | auto | 1000000 | new 10/4096 | 80.45 | 80.36 | +0.00 (-6.1 .. +3.2) | 5 / 2 of 8 | 14.5 -> 12.9 |
| per attempt | ALPINE 30 | auto | 1000000 | new 100/4096 | 70.07 | 74.90 | +6.84 (+1.4 .. +10.9) | 8 / 0 of 8 | 24.8 -> 15.9 |
| per attempt | ALPINE 30 | auto | 1000000 | old 100/4096 | 67.05 | 71.40 | +3.64 (+0.2 .. +6.5) | 8 / 0 of 8 | 24.1 -> 16.1 |
| per attempt | AWGN 15 | auto | 1000 | new 10/4096 | 8.99 | 8.99 | +0.00 (+0.0 .. +1.4) | 1 / 0 of 8 | 0.1 -> 0.0 |
| per attempt | AWGN 15 | auto | 10000 | new 10/4096 | 35.92 | 36.36 | +0.00 (+0.0 .. +2.6) | 3 / 0 of 8 | 0.4 -> 0.0 |
| per attempt | AWGN 15 | auto | 100000 | new 10/4096 | 59.72 | 59.72 | +0.00 (+0.0 .. +1.4) | 1 / 0 of 8 | 0.5 -> 0.2 |
| per attempt | AWGN 15 | auto | 100000 | new 100/4096 | 53.45 | 53.58 | +0.00 (-11.9 .. +7.9) | 3 / 1 of 8 | 3.8 -> 3.0 |
| per attempt | AWGN 15 | auto | 100000 | old 100/4096 | 52.71 | 53.24 | +0.00 (+0.0 .. +8.9) | 1 / 0 of 8 | 3.6 -> 3.0 |
| per attempt | AWGN 15 | auto | 1000000 | new 10/4096 | 63.66 | 63.77 | +0.00 (-0.1 .. +0.4) | 3 / 1 of 8 | 4.0 -> 3.2 |
| per attempt | AWGN 15 | auto | 1000000 | new 100/4096 | 57.36 | 58.47 | +1.16 (-6.6 .. +6.8) | 8 / 2 of 8 | 13.5 -> 9.2 |
| per attempt | AWGN 15 | auto | 1000000 | old 100/4096 | 55.49 | 56.34 | +1.26 (-1.4 .. +4.1) | 8 / 2 of 8 | 12.6 -> 9.0 |
| per attempt | AWGN 30 | auto | 1000 | new 10/4096 | 9.59 | 9.59 | +0.00 (+0.0 .. +2.9) | 1 / 0 of 8 | 1.2 -> 1.0 |
| per attempt | AWGN 30 | auto | 10000 | new 10/4096 | 50.05 | 50.05 | +0.00 (+0.0 .. +9.1) | 3 / 0 of 8 | 1.5 -> 1.0 |
| per attempt | AWGN 30 | auto | 10000 | new 100/4096 | 38.28 | 38.28 | +0.00 (+0.0 .. +12.1) | 2 / 0 of 8 | 4.2 -> 4.0 |
| per attempt | AWGN 30 | auto | 10000 | old 100/4096 | 36.38 | 36.38 | +0.00 (+0.0 .. +10.2) | 1 / 0 of 8 | 4.1 -> 4.0 |
| per attempt | AWGN 30 | auto | 100000 | new 10/4096 | 82.63 | 82.64 | +0.00 (+0.0 .. +2.9) | 1 / 0 of 8 | 1.2 -> 1.0 |
| per attempt | AWGN 30 | auto | 100000 | new 100/4096 | 70.17 | 74.36 | +4.98 (+0.0 .. +9.1) | 6 / 0 of 8 | 5.1 -> 4.0 |
| per attempt | AWGN 30 | auto | 100000 | old 100/4096 | 70.43 | 70.43 | +0.00 (+0.0 .. +3.2) | 1 / 0 of 8 | 4.1 -> 4.0 |
| per attempt | AWGN 30 | auto | 1000000 | new 10/4096 | 87.82 | 87.83 | +0.00 (+0.0 .. +0.7) | 2 / 0 of 8 | 1.4 -> 1.0 |
| per attempt | AWGN 30 | auto | 1000000 | new 100/4096 | 77.77 | 82.47 | +5.02 (+3.5 .. +6.5) | 8 / 0 of 8 | 12.1 -> 4.0 |
| per attempt | AWGN 30 | auto | 1000000 | old 100/4096 | 75.61 | 77.68 | +2.06 (+1.2 .. +3.6) | 8 / 0 of 8 | 8.2 -> 4.0 |
| per attempt | STRESS 25 | auto | 10000 | new 10/4096 | 32.01 | 33.53 | +0.00 (+0.0 .. +13.8) | 3 / 0 of 8 | 3.4 -> 2.6 |
| per attempt | STRESS 25 | auto | 10000 | new 100/4096 | 19.16 | 22.31 | +0.00 (+0.0 .. +8.0) | 1 / 0 of 8 | 6.8 -> 6.6 |
| per attempt | STRESS 25 | auto | 10000 | old 100/4096 | 18.77 | 21.91 | +0.00 (+0.0 .. +7.9) | 1 / 0 of 8 | 6.9 -> 6.8 |
| per attempt | STRESS 25 | auto | 100000 | new 10/4096 | 36.01 | 39.04 | +0.00 (-4.7 .. +10.6) | 4 / 1 of 8 | 5.5 -> 4.5 |
| per attempt | STRESS 25 | auto | 100000 | new 100/4096 | 34.06 | 33.78 | +0.84 (-11.4 .. +6.2) | 5 / 1 of 8 | 8.8 -> 8.2 |
| per attempt | STRESS 25 | auto | 100000 | old 100/4096 | 35.11 | 34.41 | +0.00 (-10.1 .. +6.0) | 4 / 1 of 8 | 8.8 -> 8.1 |
| per attempt | STRESS 25 | auto | 1000000 | new 10/4096 | 34.44 | 39.44 | +2.20 (-4.0 .. +8.4) | 8 / 3 of 8 | 26.6 -> 22.6 |
| per attempt | STRESS 25 | auto | 1000000 | new 100/4096 | 35.56 | 38.55 | +3.45 (+1.1 .. +6.8) | 8 / 0 of 8 | 31.5 -> 28.0 |
| per attempt | STRESS 25 | auto | 1000000 | old 100/4096 | 35.13 | 37.40 | +0.27 (-4.2 .. +5.7) | 8 / 3 of 8 | 31.0 -> 27.5 |
| per attempt | STRESS 35 | auto | 1000 | new 10/4096 | 8.14 | 8.14 | +0.00 (+0.0 .. +2.2) | 1 / 0 of 8 | 2.0 -> 1.8 |
| per attempt | STRESS 35 | auto | 10000 | new 10/4096 | 36.17 | 40.60 | +0.30 (+0.0 .. +13.2) | 4 / 0 of 8 | 3.9 -> 3.1 |
| per attempt | STRESS 35 | auto | 10000 | new 100/4096 | 25.23 | 26.16 | +0.00 (+0.0 .. +16.4) | 2 / 0 of 8 | 5.8 -> 5.4 |
| per attempt | STRESS 35 | auto | 10000 | old 100/4096 | 25.23 | 26.16 | +0.00 (+0.0 .. +10.1) | 1 / 0 of 8 | 5.8 -> 5.5 |
| per attempt | STRESS 35 | auto | 100000 | new 10/4096 | 49.75 | 46.81 | +0.00 (-23.0 .. +9.3) | 6 / 3 of 8 | 6.1 -> 6.5 |
| per attempt | STRESS 35 | auto | 100000 | new 100/4096 | 41.73 | 45.67 | +0.00 (-22.8 .. +30.5) | 4 / 1 of 8 | 9.2 -> 8.5 |
| per attempt | STRESS 35 | auto | 100000 | old 100/4096 | 42.86 | 43.20 | +0.00 (-22.3 .. +10.7) | 4 / 1 of 8 | 9.4 -> 9.2 |
| per attempt | STRESS 35 | auto | 1000000 | new 10/4096 | 44.39 | 46.85 | +3.23 (-0.7 .. +10.6) | 8 / 1 of 8 | 35.4 -> 31.4 |
| per attempt | STRESS 35 | auto | 1000000 | new 100/4096 | 41.80 | 44.27 | +1.89 (-6.0 .. +10.5) | 8 / 2 of 8 | 40.6 -> 36.4 |
| per attempt | STRESS 35 | auto | 1000000 | old 100/4096 | 42.72 | 44.31 | +1.14 (-3.7 .. +5.4) | 8 / 3 of 8 | 37.9 -> 34.6 |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000 | new 10/4096 | 8.30 | 9.14 | +0.00 (+0.0 .. +2.7) | 1 / 0 of 8 | 1.8 -> 1.5 |
| varying_norm 1 Hz | ALPINE 20 | auto | 10000 | new 10/4096 | 19.35 | 19.27 | +0.00 (-0.6 .. +7.8) | 4 / 3 of 8 | 3.8 -> 3.4 |
| varying_norm 1 Hz | ALPINE 20 | auto | 100000 | new 10/4096 | 9.48 | 12.08 | +2.45 (-1.9 .. +8.8) | 7 / 2 of 8 | 12.4 -> 10.4 |
| varying_norm 1 Hz | ALPINE 20 | auto | 100000 | new 100/4096 | 10.50 | 11.01 | +0.00 (+0.0 .. +3.2) | 3 / 0 of 8 | 12.9 -> 12.8 |
| varying_norm 1 Hz | ALPINE 20 | auto | 100000 | old 100/4096 | 12.87 | 12.87 | +0.00 (+0.0 .. +6.9) | 2 / 0 of 8 | 12.0 -> 12.6 |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000000 | new 10/4096 | 11.94 | 14.73 | +2.87 (+1.4 .. +6.7) | 8 / 0 of 8 | 83.2 -> 83.1 |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000000 | new 100/4096 | 13.66 | 14.52 | -0.09 (-1.0 .. +6.8) | 7 / 4 of 8 | 85.4 -> 83.1 |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000000 | old 100/4096 | 13.74 | 14.18 | +0.16 (-1.2 .. +2.1) | 8 / 4 of 8 | 85.5 -> 81.6 |
| varying_norm 1 Hz | STRESS 25 | auto | 1000 | new 10/4096 | 5.35 | 5.93 | +0.00 (+0.0 .. +1.8) | 2 / 0 of 8 | 3.1 -> 3.1 |
| varying_norm 1 Hz | STRESS 25 | auto | 10000 | new 10/4096 | 6.82 | 6.60 | +0.04 (-5.7 .. +1.0) | 6 / 2 of 8 | 6.2 -> 4.8 |
| varying_norm 1 Hz | STRESS 25 | auto | 10000 | new 100/4096 | 7.24 | 7.24 | +0.00 (+0.0 .. +1.6) | 1 / 0 of 8 | 8.4 -> 8.2 |
| varying_norm 1 Hz | STRESS 25 | auto | 10000 | old 100/4096 | 6.64 | 6.64 | +0.00 (+0.0 .. +1.7) | 1 / 0 of 8 | 8.0 -> 7.9 |
| varying_norm 1 Hz | STRESS 25 | auto | 100000 | new 10/4096 | 5.37 | 5.79 | +0.52 (+0.2 .. +2.4) | 8 / 0 of 8 | 13.1 -> 9.1 |
| varying_norm 1 Hz | STRESS 25 | auto | 100000 | new 100/4096 | 5.91 | 5.91 | +0.00 (+0.0 .. +0.2) | 1 / 0 of 8 | 11.2 -> 10.9 |
| varying_norm 1 Hz | STRESS 25 | auto | 100000 | old 100/4096 | 5.78 | 5.78 | +0.00 (-0.0 .. +0.1) | 2 / 1 of 8 | 10.8 -> 10.6 |
| varying_norm 1 Hz | STRESS 25 | auto | 1000000 | new 10/4096 | 5.84 | 7.11 | +1.33 (+0.7 .. +2.2) | 8 / 0 of 8 | 56.5 -> 67.9 |
| varying_norm 1 Hz | STRESS 25 | auto | 1000000 | new 100/4096 | 6.70 | 6.94 | +0.51 (-0.5 .. +0.9) | 8 / 3 of 8 | 62.5 -> 66.4 |
| varying_norm 1 Hz | STRESS 25 | auto | 1000000 | old 100/4096 | 6.62 | 6.82 | +0.52 (-0.5 .. +1.2) | 8 / 3 of 8 | 60.1 -> 63.0 |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000 | new 10/4096 | 6.54 | 5.97 | +0.00 (-1.9 .. +0.0) | 1 / 1 of 8 | 1.2 -> 1.5 |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000 | new 100/4096 | 3.65 | 3.65 | +0.00 (+0.0 .. +0.8) | 1 / 0 of 8 | 4.5 -> 4.0 |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000 | old 100/4096 | 3.65 | 3.65 | +0.00 (+0.0 .. +0.8) | 1 / 0 of 8 | 4.5 -> 4.0 |
| varying_norm 5 Hz | ALPINE 20 | auto | 10000 | new 10/4096 | 11.47 | 10.62 | +0.00 (-6.0 .. +2.1) | 4 / 1 of 8 | 4.1 -> 3.5 |
| varying_norm 5 Hz | ALPINE 20 | auto | 10000 | new 100/4096 | 8.33 | 8.93 | +0.00 (+0.0 .. +1.6) | 1 / 0 of 8 | 5.9 -> 5.9 |
| varying_norm 5 Hz | ALPINE 20 | auto | 10000 | old 100/4096 | 8.33 | 8.93 | +0.00 (+0.0 .. +1.6) | 1 / 0 of 8 | 5.6 -> 5.6 |
| varying_norm 5 Hz | ALPINE 20 | auto | 100000 | new 10/4096 | 9.80 | 13.13 | +0.31 (+0.0 .. +5.8) | 6 / 0 of 8 | 10.0 -> 7.1 |
| varying_norm 5 Hz | ALPINE 20 | auto | 100000 | new 100/4096 | 10.85 | 10.38 | +0.00 (-4.0 .. +0.0) | 1 / 1 of 8 | 7.9 -> 7.6 |
| varying_norm 5 Hz | ALPINE 20 | auto | 100000 | old 100/4096 | 10.96 | 10.50 | +0.00 (-4.0 .. +0.0) | 1 / 1 of 8 | 8.6 -> 8.4 |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000000 | new 10/4096 | 10.86 | 14.58 | +4.18 (+0.2 .. +6.7) | 8 / 0 of 8 | 67.8 -> 74.2 |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000000 | new 100/4096 | 13.06 | 13.40 | +0.91 (-1.3 .. +1.9) | 8 / 3 of 8 | 73.8 -> 70.4 |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000000 | old 100/4096 | 13.59 | 13.29 | -0.30 (-1.7 .. +2.5) | 8 / 5 of 8 | 77.4 -> 75.6 |
| varying_norm 5 Hz | STRESS 25 | auto | 1000 | new 10/4096 | 4.68 | 5.31 | +0.07 (+0.0 .. +3.7) | 4 / 0 of 8 | 3.2 -> 2.4 |
| varying_norm 5 Hz | STRESS 25 | auto | 10000 | new 10/4096 | 3.67 | 4.07 | +0.00 (-5.1 .. +1.3) | 4 / 2 of 8 | 5.4 -> 4.6 |
| varying_norm 5 Hz | STRESS 25 | auto | 100000 | new 10/4096 | 4.75 | 5.23 | +0.39 (+0.3 .. +1.8) | 8 / 0 of 8 | 14.1 -> 8.4 |
| varying_norm 5 Hz | STRESS 25 | auto | 100000 | new 100/4096 | 5.63 | 5.60 | +0.00 (-0.1 .. +0.0) | 1 / 1 of 8 | 11.6 -> 11.2 |
| varying_norm 5 Hz | STRESS 25 | auto | 1000000 | new 10/4096 | 5.04 | 5.69 | +0.62 (-0.6 .. +1.1) | 8 / 2 of 8 | 54.0 -> 44.9 |
| varying_norm 5 Hz | STRESS 25 | auto | 1000000 | new 100/4096 | 5.46 | 6.03 | +0.03 (+0.0 .. +0.8) | 6 / 0 of 8 | 52.6 -> 54.4 |
| varying_norm 5 Hz | STRESS 25 | auto | 1000000 | old 100/4096 | 5.44 | 5.92 | +0.30 (+0.0 .. +1.3) | 6 / 0 of 8 | 50.8 -> 56.0 |

## c: R1 rows after the fix, 1024 against 4096 blocks (delivered kbit/s; `new 100/4096` = new server at scan 100 ms)

`new 10/1024 - new 10/4096` per row (paired median over seeds); min / median / max over the rows of the group

| group | rows | rows down | min | median | max |
|---|---|---|---|---|---|
| per attempt, auto, long (100 kB, 1 MB) | 12 | 1 | -0.71 | +1.21 | +2.83 |
| per attempt, auto, short (<= 10 kB) | 18 | 0 | +0.00 | +0.79 | +2.47 |
| time-varying, auto, long (100 kB, 1 MB) | 8 | 2 | -0.89 | +0.16 | +1.30 |
| time-varying, auto, short (<= 10 kB) | 8 | 1 | -0.01 | +0.74 | +3.93 |

`new 10/1024 - new 100/4096` per row (paired median over seeds); min / median / max over the rows of the group

| group | rows | rows down | min | median | max |
|---|---|---|---|---|---|
| per attempt, auto, long (100 kB, 1 MB) | 12 | 0 | +1.06 | +6.60 | +11.11 |
| per attempt, auto, short (<= 10 kB) | 18 | 0 | +0.00 | +4.48 | +15.24 |
| time-varying, auto, long (100 kB, 1 MB) | 8 | 2 | -1.51 | +0.05 | +1.13 |
| time-varying, auto, short (<= 10 kB) | 8 | 1 | -1.59 | +2.85 | +12.68 |

`new 10/4096 - new 100/4096` per row (paired median over seeds); min / median / max over the rows of the group

| group | rows | rows down | min | median | max |
|---|---|---|---|---|---|
| per attempt, auto, long (100 kB, 1 MB) | 12 | 0 | +0.67 | +5.38 | +8.28 |
| per attempt, auto, short (<= 10 kB) | 18 | 0 | +0.00 | +3.46 | +15.99 |
| time-varying, auto, long (100 kB, 1 MB) | 8 | 2 | -0.48 | +0.08 | +0.55 |
| time-varying, auto, short (<= 10 kB) | 8 | 1 | -1.68 | +1.27 | +6.79 |

| row | new 10/1024 | new 10/4096 | new 100/4096 | new 10/1024 - new 10/4096 | new 10/1024 - new 100/4096 | new 10/4096 - new 100/4096 |
|---|---|---|---|---|---|---|
| per attempt | ALPINE 20 | auto | 1 | 0.01 | 0.01 | 0.01 | +0.00 (+0.0 .. +0.0) | +0.00 (+0.0 .. +0.0) | +0.00 (+0.0 .. +0.0) |
| per attempt | ALPINE 20 | auto | 1000 | 9.72 | 9.44 | 6.15 | +0.75 (-3.4 .. +1.0) | +4.14 (+0.1 .. +4.8) | +3.43 (+1.3 .. +4.1) |
| per attempt | ALPINE 20 | auto | 10000 | 41.25 | 39.33 | 32.73 | +1.91 (-4.8 .. +5.6) | +11.15 (-5.3 .. +21.6) | +9.40 (-1.9 .. +16.0) |
| per attempt | ALPINE 20 | auto | 100000 | 44.44 | 47.37 | 35.85 | -0.71 (-4.6 .. +7.4) | +3.96 (-4.6 .. +27.1) | +7.28 (-1.3 .. +19.7) |
| per attempt | ALPINE 20 | auto | 1000000 | 45.72 | 43.21 | 40.25 | +0.69 (-1.5 .. +4.9) | +6.37 (+1.2 .. +8.5) | +3.50 (+0.4 .. +9.2) |
| per attempt | ALPINE 30 | auto | 1 | 0.01 | 0.01 | 0.00 | +0.00 (+0.0 .. +0.0) | +0.01 (+0.0 .. +0.0) | +0.00 (+0.0 .. +0.0) |
| per attempt | ALPINE 30 | auto | 1000 | 10.64 | 9.59 | 6.16 | +1.05 (+0.7 .. +1.0) | +4.48 (+2.1 .. +4.5) | +3.43 (+1.2 .. +3.4) |
| per attempt | ALPINE 30 | auto | 10000 | 52.52 | 50.05 | 38.28 | +2.47 (+1.7 .. +2.5) | +14.24 (-1.9 .. +17.7) | +11.77 (-3.6 .. +16.0) |
| per attempt | ALPINE 30 | auto | 100000 | 79.63 | 76.99 | 70.30 | +2.60 (+2.1 .. +3.4) | +10.09 (+3.2 .. +11.4) | +7.83 (+0.9 .. +8.5) |
| per attempt | ALPINE 30 | auto | 1000000 | 82.80 | 80.36 | 74.90 | +2.09 (+0.9 .. +2.9) | +6.83 (+4.8 .. +8.4) | +4.39 (+2.5 .. +6.4) |
| per attempt | AWGN 15 | auto | 1 | 0.01 | 0.01 | 0.01 | +0.00 (+0.0 .. +0.0) | +0.00 (+0.0 .. +0.0) | +0.00 (+0.0 .. +0.0) |
| per attempt | AWGN 15 | auto | 1000 | 9.82 | 8.99 | 5.13 | +0.83 (+0.5 .. +1.1) | +4.69 (+4.7 .. +4.9) | +3.86 (+3.9 .. +4.1) |
| per attempt | AWGN 15 | auto | 10000 | 38.26 | 36.36 | 26.73 | +1.59 (-0.0 .. +4.6) | +11.21 (+8.5 .. +11.5) | +9.40 (+6.2 .. +11.5) |
| per attempt | AWGN 15 | auto | 100000 | 60.74 | 59.72 | 53.58 | +1.02 (+0.1 .. +2.5) | +7.06 (+5.8 .. +22.8) | +6.27 (+3.2 .. +22.3) |
| per attempt | AWGN 15 | auto | 1000000 | 64.73 | 63.77 | 58.47 | +0.89 (+0.6 .. +1.6) | +6.22 (+3.5 .. +11.8) | +5.39 (+2.0 .. +10.7) |
| per attempt | AWGN 30 | auto | 1 | 0.01 | 0.01 | 0.00 | +0.00 (+0.0 .. +0.0) | +0.01 (+0.0 .. +0.0) | +0.00 (+0.0 .. +0.0) |
| per attempt | AWGN 30 | auto | 1000 | 10.64 | 9.59 | 6.16 | +1.05 (+1.0 .. +1.0) | +4.48 (+4.5 .. +4.5) | +3.43 (+3.4 .. +3.4) |
| per attempt | AWGN 30 | auto | 10000 | 52.52 | 50.05 | 38.28 | +2.47 (+2.5 .. +2.5) | +14.24 (+14.2 .. +14.2) | +11.77 (+11.8 .. +11.8) |
| per attempt | AWGN 30 | auto | 100000 | 85.47 | 82.64 | 74.36 | +2.83 (+2.5 .. +2.8) | +11.11 (+9.1 .. +11.1) | +8.28 (+6.4 .. +8.5) |
| per attempt | AWGN 30 | auto | 1000000 | 90.24 | 87.83 | 82.47 | +2.42 (+2.4 .. +2.6) | +7.76 (+7.1 .. +8.2) | +5.36 (+4.5 .. +5.7) |
| per attempt | STRESS 25 | auto | 1 | 0.01 | 0.01 | 0.00 | +0.00 (+0.0 .. +0.0) | +0.00 (+0.0 .. +0.0) | +0.00 (+0.0 .. +0.0) |
| per attempt | STRESS 25 | auto | 1000 | 8.94 | 8.31 | 4.11 | +0.72 (+0.4 .. +1.0) | +5.16 (+1.7 .. +9.3) | +4.39 (+1.0 .. +8.3) |
| per attempt | STRESS 25 | auto | 10000 | 32.14 | 33.53 | 22.31 | +1.23 (-4.9 .. +2.4) | +13.86 (-2.6 .. +30.8) | +15.99 (-2.2 .. +29.3) |
| per attempt | STRESS 25 | auto | 100000 | 43.39 | 39.04 | 33.78 | +1.28 (-1.1 .. +11.3) | +9.61 (-7.4 .. +35.1) | +6.47 (-8.4 .. +33.6) |
| per attempt | STRESS 25 | auto | 1000000 | 39.79 | 39.44 | 38.55 | +0.32 (-2.7 .. +3.0) | +1.06 (-1.7 .. +3.5) | +0.67 (-1.5 .. +2.7) |
| per attempt | STRESS 35 | auto | 1 | 0.01 | 0.01 | 0.00 | +0.00 (+0.0 .. +0.0) | +0.01 (+0.0 .. +0.0) | +0.00 (+0.0 .. +0.0) |
| per attempt | STRESS 35 | auto | 1000 | 8.88 | 8.14 | 5.00 | +0.74 (+0.7 .. +1.0) | +4.48 (+1.8 .. +5.2) | +3.50 (+1.0 .. +4.5) |
| per attempt | STRESS 35 | auto | 10000 | 42.38 | 40.60 | 26.16 | +1.62 (+1.2 .. +2.5) | +15.24 (+0.8 .. +18.0) | +13.05 (-0.4 .. +16.0) |
| per attempt | STRESS 35 | auto | 100000 | 47.30 | 46.81 | 45.67 | +1.14 (-1.4 .. +5.1) | +4.90 (-3.4 .. +14.6) | +2.56 (-4.4 .. +12.3) |
| per attempt | STRESS 35 | auto | 1000000 | 47.62 | 46.85 | 44.27 | +1.36 (-1.3 .. +3.5) | +3.76 (-0.0 .. +6.0) | +2.38 (-2.0 .. +3.6) |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000 | 10.08 | 9.14 | 5.26 | +0.80 (-2.6 .. +2.9) | +3.92 (+0.0 .. +6.4) | +2.98 (+0.1 .. +5.4) |
| varying_norm 1 Hz | ALPINE 20 | auto | 10000 | 21.21 | 19.27 | 12.18 | +3.93 (-12.0 .. +21.0) | +12.68 (-9.8 .. +33.5) | +6.79 (-5.1 .. +24.1) |
| varying_norm 1 Hz | ALPINE 20 | auto | 100000 | 10.92 | 12.08 | 11.01 | +0.33 (-12.4 .. +2.3) | -1.51 (-15.9 .. +10.8) | +0.12 (-10.1 .. +8.4) |
| varying_norm 1 Hz | ALPINE 20 | auto | 1000000 | 14.99 | 14.73 | 14.52 | +0.13 (-1.9 .. +2.8) | +0.06 (-1.7 .. +3.0) | +0.08 (-2.2 .. +2.3) |
| varying_norm 1 Hz | STRESS 25 | auto | 1000 | 6.52 | 5.93 | 3.94 | +1.23 (-1.1 .. +4.4) | +3.37 (-0.3 .. +7.0) | +1.32 (-1.9 .. +5.9) |
| varying_norm 1 Hz | STRESS 25 | auto | 10000 | 8.73 | 6.60 | 7.24 | +0.00 (-2.1 .. +5.0) | +0.20 (-6.6 .. +8.9) | +1.08 (-6.8 .. +5.4) |
| varying_norm 1 Hz | STRESS 25 | auto | 100000 | 6.21 | 5.79 | 5.91 | +0.18 (-1.7 .. +0.6) | +0.23 (-0.8 .. +1.6) | +0.04 (-0.8 .. +2.1) |
| varying_norm 1 Hz | STRESS 25 | auto | 1000000 | 7.17 | 7.11 | 6.94 | -0.14 (-0.4 .. +0.7) | +0.03 (-0.4 .. +1.1) | +0.14 (-0.2 .. +1.0) |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000 | 7.60 | 5.97 | 3.65 | +0.69 (+0.2 .. +4.3) | +3.21 (+0.8 .. +6.7) | +2.17 (-0.5 .. +4.8) |
| varying_norm 5 Hz | ALPINE 20 | auto | 10000 | 7.76 | 10.62 | 8.93 | -0.01 (-6.1 .. +1.3) | +0.03 (-8.4 .. +11.3) | +1.23 (-6.8 .. +11.2) |
| varying_norm 5 Hz | ALPINE 20 | auto | 100000 | 11.02 | 13.13 | 10.38 | +1.30 (-6.7 .. +6.5) | +1.13 (-9.6 .. +9.4) | +0.08 (-8.8 .. +7.4) |
| varying_norm 5 Hz | ALPINE 20 | auto | 1000000 | 13.55 | 14.58 | 13.40 | -0.89 (-3.0 .. +1.4) | +0.04 (-2.1 .. +2.6) | +0.55 (-0.9 .. +4.5) |
| varying_norm 5 Hz | STRESS 25 | auto | 1000 | 7.56 | 5.31 | 3.43 | +1.14 (-0.6 .. +6.8) | +2.49 (-0.9 .. +7.0) | +0.58 (-0.3 .. +5.0) |
| varying_norm 5 Hz | STRESS 25 | auto | 10000 | 4.56 | 4.07 | 6.35 | +0.67 (-0.6 .. +8.0) | -1.59 (-7.6 .. +11.3) | -1.68 (-8.6 .. +3.3) |
| varying_norm 5 Hz | STRESS 25 | auto | 100000 | 5.13 | 5.23 | 5.60 | +0.00 (-0.5 .. +1.9) | -0.55 (-1.8 .. +2.0) | -0.37 (-1.8 .. +1.4) |
| varying_norm 5 Hz | STRESS 25 | auto | 1000000 | 6.19 | 5.69 | 6.03 | +0.53 (-0.5 .. +1.3) | +0.17 (-0.8 .. +1.5) | -0.48 (-1.0 .. +0.9) |

