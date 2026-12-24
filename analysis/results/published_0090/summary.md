<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0090 P: the published goodput table at the measured chip delay

Written for: the project owner and the planning chat. Existing: `analysis/results/loop_0089_g5/` (the re-run), `analysis/loop_published_0088.py` and `analysis/loop_decomp_0088.py` (table, model column, decomposition). Reused: both scripts unchanged in their method; `loop_published_0088.py` got three options (`--title`, `--note`, `--prev-table`) and the stale label fix. New: `delta.md`.

**What was done.** The published table of `docs/competition-vara-fm.md` and `docs/tnc-design.md` (section 3) is replaced by the re-run of task 0089 C.1 (`loop_0089_g5`: 720 transfers, chip delay 0.031 ms measured on the HAT in group 5 instead of the 7 ms H3-era assumption). `published.md`, `decomposition.md` (+ png), `published.json` and `delta.md` were regenerated from `loop_0089_g5/table.json` with `python3 analysis/loop_published_0088.py --table analysis/results/loop_0089_g5/table.json --out analysis/results/published_0090 --commit f1ff29f --prev-table analysis/results/loop_0088/table.json --title ... --note ...`. The loop was not re-run; the model column and the shares come from the same run's rows. The previous table is marked Superseded and has a row in `docs/goodput-figures-status.md`. Nothing for scan 10 ms / 4096 is published here (a later separate version).

**Profile, stated exactly.** The loop ran with the link-layer time-outs of `pi4_batch_neon` and the chain at 150 kS/s with the measured chip delay; the preset `pi4_hat150` (c0 + 0.373 ms, the two I2S periods at 150 kS/s) was not run, because `loop_table.py` has no profile option and the loop is not re-run in this task. It would lengthen the sender's time-out by 0.75 ms (task 0089 C.1, rule A). The table header therefore says "measured on the HAT (group 5)" and names this profile, not `pi4_hat150` alone. (Contradiction with the wording of task 0090 P, which expects `pi4_hat150`.)

**Change per row (kbit/s, paired median over the 8 seeds, new minus old).**
* Auto rows (the published policy): median **+1.06**, range **-2.30 .. +6.18** (30 rows).
* Fixed-mode rows: median **0.00**, range **-5.10 .. +2.35** (30 rows; largest drop AWGN 30 dB fixed 10 kB, 7 of 8 seeds lower).
* Published rows (auto), medians before -> now (paired difference):
  * AWGN 30 dB: 1 kB 3.8 -> 6.2 (+2.33); 10 kB 30.2 -> 36.4 (+4.25); 100 kB 68.6 -> 70.4 (+1.82); 1 MB 75.0 -> 75.6 (+0.26).
  * AWGN 15 dB: 4.3 -> 5.1 (+0.83); 22.5 -> 26.7 (+3.75); 51.0 -> 52.7 (+2.18); 52.1 -> 55.5 (+2.83).
  * ALPINE 30 dB: 3.8 -> 6.2 (+2.33); 30.2 -> 36.4 (+6.18); 62.4 -> 61.7 (+1.08 paired; the plain medians fall); 65.6 -> 67.1 (-1.35).
  * ALPINE 20 dB: 3.9 -> 6.2 (+1.72); 27.1 -> 32.7 (+5.62); 36.5 -> 40.8 (+5.00); 40.5 -> 38.8 (+3.12 paired; the plain medians fall: seed scatter).
  * STRESS 35 dB: 3.7 -> 5.0 (+1.04); 24.5 -> 25.2 (+0.16); 40.5 -> 42.9 (+2.18); 41.6 -> 42.7 (+0.43).
  * STRESS 25 dB: 3.5 -> 4.1 (+0.83); 22.7 -> 18.8 (-2.30); 35.1 -> 35.1 (-0.32); 34.9 -> 35.1 (+2.39).
* All 60 rows with medians, paired differences and the seeds lower: `delta.md`. The paired median and the difference of the medians can differ in sign (a row with a skewed seed distribution); the paired value is the one to quote.
* Meaning: the measured delay takes 7 ms off every reception, so fewer decodes and ACKs come late (time-outs per transfer 1-8 against 6-11 in the 7 ms table); short and medium transfers gain (+0.8 to +6.2), long fading ones are within the seed scatter.

**Effect on the VARA comparison.** Transfers of 1 kB are now 4.1-6.2 kbit/s (3.5-4.3 before), at the lower edge of VARA FM wide's 5-10 kbit/s real; 10 kB and above stay 2-7 times above it in the static-per-burst channels (the fading rows with an evolving channel, task 0088 B.3, are unchanged: not part of this table). A 1-byte file takes 1.3-1.9 s (2.0 s before).

**Where the 7 ms assumption was corrected** (statements about the assumed delay of the published figures): `docs/competition-vara-fm.md` (published paragraph, table, VARA conclusion), `docs/tnc-design.md` section 3 (paragraph and table), `docs/goodput-figures-status.md` (new row), `analysis/results/accounting_fix_0088/published.md` (Superseded line), the stale label of the chip note in `analysis/loop_published_0088.py` (replaces "H3-era assumption ... until HAT group 5 measures it" in the header of the generated table; the label inside `tools/loop_table.py` and `loop_0089_g5/table.md` stays, as the summary of that run says). Historical records left as they are: `docs/cpp-port/review-package-0086.md`, `analysis/results/pi_profile_0080`, `scan_wait_0081`, `analysis/loop_summary_0087.py`, the tasks; `hwprofile.py` already points to the measured value in the `PI4_HAT150` comment. Still stating the old condition, not changed (not published figures): `docs/hardware/sx1255-interface.md` line 99 (the filter delay "unknown": the group 5 value is 0.031 ms in total) and the D1 sentences in `docs/cpp-port/performance-budget.md` ("chip filter delays unknown"); the ROADMAP lines are yours.

**Decomposition** (`decomposition.md`): same groups as 0088; the scan wait falls to 2-12 % of a 1 B / 1 kB transfer and the time-out column to 3-41 %.

## Auto rows, per row
| ALPINE | 20 | auto | 1 | 0.00 | 0.01 | +0.01 | 0 / 8 |
| ALPINE | 20 | auto | 1000 | 3.91 | 6.16 | +1.72 | 0 / 8 |
| ALPINE | 20 | auto | 10000 | 27.11 | 32.73 | +5.62 | 2 / 8 |
| ALPINE | 20 | auto | 100000 | 36.50 | 40.83 | +5.00 | 3 / 8 |
| ALPINE | 20 | auto | 1000000 | 40.48 | 38.80 | +3.12 | 2 / 8 |
| ALPINE | 30 | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| ALPINE | 30 | auto | 1000 | 3.83 | 6.16 | +2.33 | 0 / 8 |
| ALPINE | 30 | auto | 10000 | 30.20 | 36.38 | +6.18 | 2 / 8 |
| ALPINE | 30 | auto | 100000 | 62.37 | 61.65 | +1.08 | 3 / 8 |
| ALPINE | 30 | auto | 1000000 | 65.57 | 67.05 | -1.35 | 5 / 8 |
| AWGN | 15 | auto | 1 | 0.00 | 0.01 | +0.01 | 0 / 8 |
| AWGN | 15 | auto | 1000 | 4.30 | 5.13 | +0.83 | 0 / 8 |
| AWGN | 15 | auto | 10000 | 22.51 | 26.74 | +3.75 | 0 / 8 |
| AWGN | 15 | auto | 100000 | 50.98 | 52.71 | +2.18 | 2 / 8 |
| AWGN | 15 | auto | 1000000 | 52.11 | 55.50 | +2.83 | 2 / 8 |
| AWGN | 30 | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| AWGN | 30 | auto | 1000 | 3.83 | 6.16 | +2.33 | 0 / 8 |
| AWGN | 30 | auto | 10000 | 30.20 | 36.38 | +4.25 | 1 / 8 |
| AWGN | 30 | auto | 100000 | 68.61 | 70.43 | +1.82 | 1 / 8 |
| AWGN | 30 | auto | 1000000 | 75.00 | 75.61 | +0.26 | 2 / 8 |
| STRESS | 25 | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| STRESS | 25 | auto | 1000 | 3.46 | 4.11 | +0.83 | 2 / 8 |
| STRESS | 25 | auto | 10000 | 22.68 | 18.77 | -2.30 | 4 / 8 |
| STRESS | 25 | auto | 100000 | 35.05 | 35.11 | -0.32 | 5 / 8 |
| STRESS | 25 | auto | 1000000 | 34.91 | 35.12 | +2.39 | 3 / 8 |
| STRESS | 35 | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| STRESS | 35 | auto | 1000 | 3.70 | 5.00 | +1.04 | 2 / 8 |
| STRESS | 35 | auto | 10000 | 24.54 | 25.23 | +0.16 | 3 / 8 |
| STRESS | 35 | auto | 100000 | 40.45 | 42.86 | +2.18 | 2 / 8 |
| STRESS | 35 | auto | 1000000 | 41.59 | 42.72 | +0.43 | 4 / 8 |
