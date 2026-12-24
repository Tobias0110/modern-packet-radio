<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0091 H.4: re-run with the measured hand-over (8.34 ms) and the V3b decode time

Existing: `analysis/harness_fix_0091_run.sh` (step a2), `analysis/v3b_loop_0091.py` (V.5), `tools/loop_table.py`, `analysis/results/pi_checks_0091/` (the measured numbers), `analysis/results/harness_fix_0091/table_hat150` and `analysis/results/v3b_loop_0091` (the old numbers). Reused: all of these, the box procedure (`sim-start`, one job, `--jobs 54`), the `cpp/build-box-v3b` server of V.5 (no `cpp/` change since commit 2fe2489, no source newer than the binary on the box). New: `pi4` preset values, decode model `pi_v3b` and `--decode` options (`sim/iqloop/timing.py`, `tools/loop_table.py`, `analysis/v3b_loop_0091.py --decode-on / --decode-off`), `analysis/h4_rerun_0091_run.sh`, `analysis/h4_rerun_0091.py` (tables), `tests/test_iqloop_decode_0091.py`.
Redundancy check: no protocol change.

## What changed in the presets (`tnc/hwprofile.py`, commit 5251cae)
| preset | decode_c0_s old -> new | c1, c2 |
|---|---|---|
| pi4_batch_neon | 0.025718 -> 0.015748 (hand-over 18.31 -> 8.34 ms, -9.97 ms) | unchanged (receiver without V3b) |
| pi4_batch_scalar | 0.025906 -> 0.015936 | unchanged |
| pi4_unknown_peer | follows pi4_batch_neon (0.015748), k 1.5 | unchanged |
| pi4_hat150 | 0.026091 -> 0.015567 (= 0.015194 + two I2S periods at 150 kS/s 0.373 ms; V3b-on c0_fit 4.054 ms + CHAIN_S 11.14 ms) | c1 1.395e-07 -> 1.3388e-07; c2 3.1902 / 3.6916 / 4.7319 -> 3.9473 / 4.3605 / 5.5444 us per symbol |
`rx_latency_s` (0.050) is unchanged: it is read only by the tnc emulator (`tnc/radiolink.py` RadioMedium, `sim/tnc_aggregate.py`), none of the IQ-loop rows uses it (the loop has its own stream-time chain).

Tests: `tests/test_pi_profile_0080.py::test_presets_equal_the_analysis` and `::test_rule_a_no_short_cell` now feed the analysis the chain minus the hand-over change (`HAND_OVER_CHANGE_S` = 18.31 - 8.34 ms): the measurement changed, the logs of task 0080 still give 21.11 ms; rule A still finds 0 of 198 short cells for all three. `tests/test_hat_group5.py::test_pi4_hat150_draft`: the preset c0 no longer equals the draft's (the draft is the V3b-off batch preset, a file in `bench/` that I must not touch); it now asserts the difference is the V3b-on minus V3b-off fit c0 (0.004054 - 0.004608). Property tests (build model, H3 untouched, image default, ack-ready, exchange accounting, hwprofile) pass unchanged: 147 passed in the touched modules (`tests/test_tx_build_model_0075.py::test_radiolink_start_delay_is_prep_s_plus_build_and_nothing_else_moves` failed once in the combined run and passed alone and again after, no connection to the change: it uses `h3_batch_neon`; not investigated further).

## What was run (sim-box, one job `h4rerun0091`, `--jobs 54`, server `cpp/build-box-v3b`, `analysis/h4_rerun_0091_run.sh`)
| step | what | transfers | wall |
|---|---|---|---|
| a | published table (`--hw pi4_hat150 --decode pi_v3b`, chip 0.031 / 0 ms, 8 seeds, sizes 1 B .. 1 MB; tables 1 and 2), server V3b ON | 720 | 287 s |
| a' | the same with `MODEM_V3B=0`, decode `pi` (preset effect without V3b) | 720 | 292 s |
| b | V.5 rows (`analysis/v3b_loop_0091.py run --decode-on pi_v3b --decode-off pi`), both sides the updated pi4_hat150 | 1504 | 4823 s |
Tables: `tables.md` (all groups and every row that went down), `summary_small.json`, `table_hat150_v3b/table.md`, `table_hat150_v3boff/table.md`, `v3b/summary.md`. Bulky `table.json` files stay out of git.
Confound to know: the old table (`harness_fix_0091/table_hat150`) was made with the OLD server (tree 69de741^: hand-over margin 2048, V3b off). Column B (preset + server only) therefore contains the server change as well as the preset; column C (A minus B on the same server) is the clean V3b effect with decode time pi_v3b.

## Published table (pi4_hat150, auto and fixed, scan/block 100/4096 and 10/1024): new minus old, kbit/s
Paired median per row over 8 seeds, then min / median / max per group (A = total; B = preset + server, V3b off; C = V3b effect).
| group | rows | A min / median / max | B min / median / max | C min / median / max |
|---|---|---|---|---|
| auto 100/4096 long | 12 | -2.71 / +2.33 / +4.25 | -3.31 / +0.16 / +4.92 | -1.47 / +0.52 / +2.26 |
| auto 100/4096 short | 18 | -5.20 / -0.00 / +5.03 | -4.16 / -0.01 / +3.81 | -2.60 / 0.00 / +0.29 |
| fixed 100/4096 long | 12 | -3.90 / +0.32 / +6.48 | -6.78 / +0.17 / +6.48 | 0.00 / +0.05 / +1.35 |
| fixed 100/4096 short | 18 | -0.93 / +0.39 / +9.95 | -0.78 / +0.50 / +9.94 | 0.00 / 0.00 / +0.01 |
| auto 10/1024 long | 12 | -0.34 / +0.01 / +3.75 | -0.67 / +0.63 / +1.29 | -1.24 / -0.48 / +3.35 |
| auto 10/1024 short | 18 | -0.00 / +0.32 / +1.16 | -0.00 / +0.32 / +1.38 | -0.36 / 0.00 / +0.53 |
Absolute published rows (auto, 100/4096, old -> new, kbit/s): AWGN 30: 100 kB 70.4 -> 74.1, 1 MB 77.7 -> 81.0; ALPINE 30: 100 kB 65.8 -> 68.7, 1 MB 71.4 -> 72.6; STRESS 25: 100 kB 35.4 -> 35.6, 1 MB 38.0 -> 37.0 (the paired median per row differs slightly from the difference of medians; full list in `tables.md`).

**Rows whose median went down (goodput rule), A, 22 of 90** (full list with seed ranges in `tables.md`): the largest are all scan 100/4096, short or mid size: AWGN 30 10 kB -5.20 (36.38 -> 31.18, all 8 seeds the same: a deterministic step), ALPINE 30 10 kB -5.20, STRESS 35 fixed 100 kB -3.90, AWGN 15 100 kB -2.71, AWGN 30 and ALPINE 30 1 kB -2.51 (6.16 -> 3.66), AWGN 15 10 kB -2.43, ALPINE 20 10 kB -2.19, STRESS 35 1 kB -1.61, ALPINE 20 1 kB -1.37, ALPINE 20 fixed 100 kB -1.13, STRESS 25 100 kB -0.93, STRESS 25 fixed 10 kB -0.93, AWGN 15 fixed 1 kB -0.78; the other eight are between -0.34 and -0.11 (all 10/1024 or fixed 1 MB / 100 kB). Seed ranges reach -30 kbit/s on single seeds in the 100 kB rows (single transfers lose a time-out).

Reading (cause, not a bug of the harness): the profile feeds the ACK scheduling (`ack_ready`, the receiver answers at decode time c0 + c1 n + c2 s), and the loop's scan 100 ms rows (table 1) still have the long hand-over of the old measurement (burst end to chain result 45.9 ms for 1 B, `wait_ms` in `table.md`), while the new c0 is the 8.34 ms measured at scan 10 ms / 4096. With scan 100 the receiver now answers earlier than its own stream delivers, so more ACKs arrive late and the sender times out (checked in `table.json`, AWGN 30, scan 100/4096: 1 kB time-outs per transfer 1 -> 10, retries 1 -> 8, ACK-late 1 -> 4; 10 kB time-outs 1 -> 5.75; at scan 10/1024 none, 0 -> 0). The product runs scan 10 / 4096, where the preset is measured; the scan 100/4096 table rows describe a configuration the product no longer uses and are the ones that go down. The V.5 rows (scan 10 / 4096, below) are the like-for-like case: OFF rows with the new preset against V.5 (old preset): median 0.00, range -1.11 .. +0.92 kbit/s.

## V.5 headline corrected (V3b ON with decode `pi_v3b` minus OFF with decode `pi`, updated pi4_hat150, scan 10 / 4096)
| set | rows | new median (range) | V.5 median (range) |
|---|---|---|---|
| time-varying 1 MB, acceptance rows (ALPINE 20, STRESS 25; fd 1, 2, 3, 5 Hz) | 8 | **+20.71 (+2.43 .. +26.93)** | +22.97 (+2.57 .. +27.35) |
| time-varying 1 MB, all four points | 16 | +23.39 (+2.43 .. +49.35) | +22.98 (+0.81 .. +49.91) |
Per row (new / V.5): ALPINE 20 fd 1 / 2 / 3 / 5 Hz +26.01 / +22.66 / +18.75 / +16.08 (V.5 +27.35 / +24.17 / +19.87 / +15.19); STRESS 25 +26.93 / +24.63 / +16.18 / +2.43 (V.5 +26.58 / +22.89 / +23.05 / +2.57). The slower decode of V3b on the Pi costs the 3 Hz STRESS 25 row 6.9 kbit/s (+23.05 -> +16.18, OFF 6.32 -> ON 22.39); the other acceptance rows move by -1.5 .. +1.7.
Groups (paired median per row, then min / median / max, kbit/s; V.5 in brackets): time-varying long (32 rows) +2.43 / +24.51 / +51.69 (+0.81 / +24.67 / +49.91); time-varying short (32) -0.20 / +1.66 / +21.51 (-0.45 / +2.39 / +20.57); static long (12) -1.01 / +0.10 / +3.44 (-0.19 / +0.06 / +3.89); static short (18) -0.56 / 0.00 / +0.02 (0.00 / 0.00 / 0.00).
ON rows with the V3b decode time against the V.5 ON rows (decode pi): 94 rows, median 0.00, range -12.44 .. +5.22 kbit/s, 41 lower.

**Rows whose ON-minus-OFF median is negative (10 of 94):** static ALPINE 20 10 kB -0.56, ALPINE 20 100 kB -1.01 (47.37 -> 46.13), ALPINE 30 100 kB -0.08, AWGN 15 100 kB -0.54, AWGN 15 1 MB -0.84 (63.77 -> 62.92), AWGN 30 1 MB -0.03; time-varying 1 kB: 2 Hz ALPINE 20 -0.000, 3 Hz ALPINE 20 -0.15, 3 Hz ALPINE 30 -0.20, 5 Hz ALPINE 20 -0.003. Compared with V.5 (7 rows, worst -0.45) the static losses are larger (worst -1.01 against -0.19): the static rows pay the +17 .. +24 % decode time of V3b (c2) when V3b gains nothing there. In the published table at scan 10/1024 (C) the long rows lose -0.48 kbit/s at the median (range -1.24 .. +3.35): AWGN 30 1 MB -1.24, ALPINE 30 -0.82, AWGN 15 -0.88: the cost of V3b on a clean channel is 0.5 - 1.5 kbit/s (about 1 - 2 %), the gain on STRESS 35 is +2.1 .. +3.4.

## Superseded / consequences
- The published goodput table of `harness_fix_0091` (table_hat150) is replaced by `table_hat150_v3b` for the product configuration (updated preset, V3b on, decode pi_v3b); see the row in `docs/goodput-figures-status.md`.
- The V.5 ON rows are superseded for their decode time (V.5 used `pi` for ON, which understated V3b's decode on the Pi).
- Open for the owner: the scan 100/4096 rows of the published table are no longer the product configuration (scan 10 / 4096) and now show the preset / hand-over mismatch described above; a published table at scan 10 / 4096 (V.5's static rows already are: `v3b/summary.md`, `per attempt`) would be the clean replacement; the `loop_table.py` second table is still 10/1024 (the 1024 block is replaced by 4096 in the product).

## Addendum (main session): the published table at the product configuration, scan 10 ms / 4096 (`table_hat150_v3b_104096/`)
The rows of table 1 above are at scan 100 ms, a configuration the product no longer has, and the preset measured at scan 10 ms makes them answer too early. `tools/loop_table.py --table1-scan 10/4096` (new option; default 100/4096 unchanged) puts table 1 at the product's scan / block, everything else as step a (pi4_hat150 updated, V3b on, decode `pi_v3b`, 8 seeds, 720 transfers, sim-box job `h4t104096`, 280 s; table 2 is then 10 / 4096 against 10 / 1024).
- **Against the old published table** (`harness_fix_0091/table_hat150`: scan 100 / 4096, old preset, V3b off): all 60 rows the same or higher, paired median per row **+3.45 kbit/s (0.00 .. +15.90), no row lower**.
- Published auto rows (median of 8 seeds, kbit/s; 1 kB / 10 kB / 100 kB / 1 MB): AWGN 30 dB 9.6 / 50.1 / 82.6 / 87.8; ALPINE 30 9.6 / 50.1 / 77.0 / 80.4; STRESS 25 8.0 / 33.5 / 39.3 / 40.3.
- The preset alone is neutral at this scan (V.5 OFF rows, new against old preset: median 0.00, -1.11 .. +0.92).
- **10 / 1024 against 10 / 4096** (table 2, auto rows, paired median per row): **+1.05 kbit/s** (-0.24 .. +4.29); e.g. AWGN 30 1 MB 87.8 -> 89.0, ALPINE 30 1 MB 80.4 -> 81.8, STRESS 25 1 MB 40.3 -> 40.6. The cause in the rows: at 4096 a 1 MB AWGN 30 transfer has 2 late ACKs and 2 data decodes after the time-out (3 retries); at 1024 none. The 4096 block adds up to one block (18.1 ms) to the wait of some bursts, beyond the 8.34 ms mean hand-over of the preset.
- This table replaces `table_hat150_v3b` (scan 100 rows) as the published table of the product configuration; `table_hat150_v3b` stays as the record of the preset / scan mismatch.
