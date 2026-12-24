# Task 0045 items 1-2: re-run of the TNC emulator results after the PER-axis fix (2026-10-31; simulation only, nothing transmitted)

## Verdict (read this first)
**No decision changes.** Default ACK policy `urgent`, the aggregation window / T2 recommendation, the retry count of 3, the rate-controller (OLLA) thresholds in the TNC and the ADR 0026 defaults (7936 B / 3 s) all stay. No default was changed in code.

Why, in one paragraph: the fix (`tnc/per_tables.py`, commit b1a2e32, 2026-10-31 19:05) touches only code that reads the measured PER table, that is `tnc.radiolink.ChannelEnv` and what is built on it. **The aggregation study (`sim.tnc_aggregate`), the oracle check (`sim.tnc_aggregator_check`, `tests/test_tnc_oracle.py`) and with them the ACK-policy comparison, the window/T2 recommendation and the retry count were made with the study's own logistic loss curve and never read the table: they are not affected, and the re-run is byte-identical.** The ADR 0026 burst-size study used its own corrected reading (`StudyEnv`), now `ChannelEnv`: re-run byte-identical. The filexfer emulator results made before the fix used `tnc.links` (logistic) or the virtual backend, the `radio` backend (ChannelEnv) exists only since 98f646a (19:24, after the fix), so `max_rate_0044` is post-fix: re-run byte-identical. **The only results that really used the old reading of the table are the Tinybox runs** (`tools/tnc_tinybox_run.py`); they were re-run (real time, so they scatter): 22.9 s single / 5.4 s aggregated becomes 24.5 s (median 15.1 s, n = 9) single / 6.5 s (median 5.1 s, n = 9) aggregated at 16-QAM 3/4, 20 dB, 5 Hz. The direction is the same (aggregated 3.8x faster by mean, 3.0x by median; old 4.2x). The correction is only 0.8 dB at 28.3 ksym/s, which is why the fixed-mode 28.3k rows barely move; the 7.08k / 14.15k rows (3.8 / 6.8 dB) would move more, but no result used them with ChannelEnv except the automatic-rate Tinybox row (below).

No OLLA closed-loop table uses `ChannelEnv` (grep over the repository: users of `ChannelEnv` / `radiolink` / `per_tables` are `tnc/`, `apps/filexfer` (radio backend, since 98f646a), `analysis/burst_size_study.py`, `tools/tnc_tinybox_run.py` and tests). The closed-loop OLLA tables of tasks 0011 / 0013 / 0033 / 0038 come from `sim/`, `modem.olla` with real receiver runs or the channel emulator, not from the PER tables.

## What was run, where, how long
| Result | Used the PER table (ChannelEnv)? | Command | Where | Time | New folder | Outcome |
|---|---|---|---|---|---|---|
| Aggregation study + ACK policy + window/T2 + retry count (task 0037) | no (logistic curve 1.5/dB at the design threshold) | `python3 -m sim.tnc_aggregate --jobs 4 --out ...` (default 24 seeds) | PC, 4 jobs | 17.5 s | `analysis/results/tnc_aggregate_perfix_20261031/` | `results.json`, `results.md` byte-identical to `tnc_aggregate_20261030` |
| Oracle check (task 0040 item 4; `tests/test_tnc_oracle.py` runs its quick cells) | no (study's logistic curve, same random stream) | `python3 -m sim.tnc_aggregator_check --jobs 4 --seeds 12 --out ...` (12 seeds as in the original: the default 8 gives n = 24 instead of 36 and different numbers) | PC, 4 jobs | 2.5 s | `analysis/results/tnc_aggregator_perfix_20261031/results.json` | byte-identical to `tnc_aggregator_20261030/results.json` |
| Tinybox runs (task 0040, `tools/tnc_tinybox_run.py`) | **yes** | 12 rows x seeds 1 2 3 at 2048 B / 0.5 s (the limits of the original runs), plus seeds 4-9 for the 20 dB and 12 dB / 5 Hz rows, plus 3 rows at the new defaults 7936 B / 3 s | PC (real-time harness: one run = 15-30 s wall clock, ports fixed, needs `~/ext/Tinybox`; the box would not be faster and the checkout is outside `/work`) | 45 + 36 + 9 runs, about 17 + 13 + 3 min | `analysis/results/tnc_aggregator_perfix_20261031/tinybox.json` (+ `tinybox_runs/` per-run result.json / stats.json, logs removed) | table below |
| Burst-size study (task 0044 item 1, ADR 0026) | own reading, now ChannelEnv | `python3 -m analysis.burst_size_study --jobs 4 --seeds 3 --duration 300 --out ...` (full grid, 5112 cells, 15336 runs) | PC, 4 jobs | 8 min 6 s (original 512 s) | `analysis/results/burst_size_perfix_20261031/` (PNGs not copied) | `results.json`, `summary.csv` byte-identical; `tables.md` differs in the run-time line only |
| filexfer max-rate grid (task 0044 item 3, radio backend) | yes, but made after the fix (98f646a 19:24 against b1a2e32 19:05) | `python3 -m apps.filexfer.max_rate_grid --out ...` (3 seeds) | PC | 24 s | `apps/filexfer/results/max_rate_perfix_20261031/` | `results.json`, `table.md` byte-identical to `max_rate_0044` |
| Other filexfer results (virtual, `emulator` backend of `tnc/links.py`) | no (virtual / logistic) | not re-run | - | - | - | unaffected |

Nothing was sent to the sim box: every run is under 10 minutes on the 4-core PC (the longest, the burst-size grid, took 8 min 6 s), and the Tinybox harness is wall-clock bound.

## Goodput changes in kbit/s (goodput rule)
Aggregation study, ACK policy, oracle, burst-size study, filexfer max-rate: **0.00 kbit/s change in every cell** (byte-identical files). The 107.1 / 68.8 / 24.8 kbit/s max-rate figures, the +31 / +15 kbit/s of ADR 0026 and the ACK-policy ratios (median 0.72 against 1.00) stand as published.

Tinybox: transfer of the 8000-byte mail body; goodput = 8000 x 8 bit / time of the sync (mean of the sync times), headers of AX.25 / mail protocol not counted. Real-time harness: the seeds fix the fading and loss draws but the run is driven by wall-clock threads, so single runs scatter (one T1 time-out costs 10-50 s; the single-frame 20 dB row ranged 6.1-71.6 s). n = 3 as in the original, n = 9 where extended. Burst limits 2048 B / 0.5 s as in the original runs.

| Condition (fixed mode, SNR in 34 kHz, Doppler) | kind | old: time, n=3 (before the PER-axis fix, 2026-10-31) | old goodput kbit/s | new: time mean (median) [min-max], n | new goodput kbit/s | change kbit/s |
|---|---|---|---|---|---|---|
| QPSK 1/2 @ 28.3k, 22 dB, 5 Hz | single | 7.7 s | 8.31 | 7.6 s (7.1) [7.1-8.6], 3 | 8.42 | +0.11 |
| | aggregated (design ACK rule) | 6.2 s | 10.32 | 6.4 s (6.1) [6.0-7.1], 3 | 10.00 | -0.32 |
| QPSK 1/2 @ 28.3k, 12 dB, 5 Hz | single | 16.6 s | 3.86 | 15.7 s (15.6) [10.1-21.2], 9 | 4.07 | +0.21 |
| | aggregated | 12.3 s | 5.20 | 9.0 s (8.6) [6.6-11.6], 9 | 7.12 | +1.92 |
| | aggregated, ACK also for S/U (`urgent`) | 11.4 s | 5.61 | 9.4 s (7.6) [6.6-22.2], 9 | 6.82 | +1.21 |
| QPSK 1/2 @ 28.3k, 12 dB, 1 Hz | single | 14.3 s | 4.48 | 17.2 s (17.2) [12.6-21.7], 3 | 3.73 | -0.75 |
| | aggregated | 10.3 s | 6.21 | 10.3 s (11.1) [8.6-11.1], 3 | 6.23 | +0.02 |
| 16-QAM 3/4 @ 28.3k, 20 dB, 5 Hz | single | 22.9 s | 2.79 | 24.5 s (15.1) [6.1-71.6], 9 | 2.61 | -0.18 |
| | aggregated | 5.4 s | 11.85 | 6.5 s (5.1) [4.0-10.6], 9 | 9.85 | -2.00 |
| | aggregated, `urgent` (not run in 0040) | - | - | 5.2 s (5.0) [4.0-9.1], 9 | 12.20 | - |
| automatic rate (Olla), 22 dB, 5 Hz | single | 18.6 s | 3.44 | 17.7 s (17.7) [17.6-17.7], 3 | 3.62 | +0.18 |
| | aggregated | 10.9 s | 5.87 | 13.9 s (9.6) [4.5-27.7], 3 | 4.59 | -1.28 |

Same 16-QAM 3/4 20 dB row at the new defaults 7936 B / 3 s (n = 3): single 15.8 s (7.6-28.2), aggregated 6.7 s (4.5-8.6), aggregated `urgent` 7.7 s (5.0-11.6). The 8 kB mail is one window of 7 x 272 B, so the limits do not bind (design note section 13).

Reading: every change is inside the scatter of the real-time harness (the old rows had n = 3 and ranges as wide: 9.6-34.3 s for the 20 dB single row). The 12 dB aggregated rows came out faster (9.0 against 12.3 s) and the 12 dB / 1 Hz and 22 dB rows are unchanged, so no direction of a "too optimistic" emulator is visible at 28.3 ksym/s, where the correction is only 0.8 dB. The statement "aggregation is 1.2x (clean) to 4x (lossy, fast mode) faster" stands (new: 1.2x at 22 dB, 1.7x at 12 dB / 5 Hz, 1.7x at 12 dB / 1 Hz, 3.8x at 20 dB by mean, 3.0x by median). The statement in the profile "the old figure was mostly the logistic curve's higher loss" also stands (single on the table, 22 dB: 7.6 s). The automatic-rate row starts at the 7.08k base mode where the fix is 6.8 dB; with n = 3 and a 4.5-27.7 s range no change can be claimed.

Link statistics of the sender side (mean per run, new; original in brackets): 20 dB 16-QAM 3/4 single 66 data bursts (70), 6.3 codewords lost (7.3); aggregated 16 data + 8 ACK bursts (15 + 6), 4.0 lost (2.0), `gave_up` 0 in all 81 runs.

## Decision by decision
| Decision | Evidence used | Effect of the fix | Verdict |
|---|---|---|---|
| ACK policy `urgent` as default (owner 2026-10-30) | study logistic loss: ratio to ACK-always 0.93-1.00 (median 1.00) against 0.72 for `aggregated`; Tinybox 12 dB | none on the study (byte-identical). Tinybox on the fixed table, n = 9: `urgent` 9.4 s (median 7.6) against `aggregated` 9.0 s (8.6) at 12 dB, 5.2 s (5.0) against 6.5 s (5.1) at 20 dB: not worse, equal within the scatter, 13 against 8 ACK bursts per transfer | unchanged. Note for the record: the Tinybox runs cannot prove the benefit (8 kB mail, scatter 2-3x), the study does; the on-air closed-loop check (task 0038 item 3) stays the test |
| Aggregation window / T2 recommendation | study, logistic, lossless transfers mostly | none (byte-identical) | unchanged |
| Retry count 3 | study E2 and tests, logistic | none; no `gave_up` in 81 Tinybox runs on the fixed table | unchanged |
| Rate-controller (OLLA) thresholds in the TNC | `modem.olla`, real receiver thresholds (`real_threshold_20261028`), not ChannelEnv | none: the thresholds are measured real-receiver values (`real_threshold_20261028`), they are inputs of the emulator and are not read back from it; the fix only made the emulator consistent with them | unchanged |
| ADR 0026 defaults 7936 B / 3 s | `burst_size_0044` with its own reading, now ChannelEnv | none (byte-identical JSON and CSV) | unchanged |

Recommendation: none beyond the documents (item 2). A follow-up that would sharpen the Tinybox numbers is a virtual-clock variant of the harness (deterministic, many seeds); not done, not needed for any decision above.

## Files
`tools/tnc_tinybox_run.py` got two optional arguments (`--max-burst-bytes`, `--max-burst-airtime-s`; default = code defaults) so that the original limits 2048 B / 0.5 s can be reproduced, and records the limits in each result. Seeds of the original Tinybox runs were not stored (`tinybox.json` has only sync times): 1 2 3 assumed (the harness default is seed 1 and the doc says 3 seeds).
