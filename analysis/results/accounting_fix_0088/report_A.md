<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0088 A.4 / A.5 / A.6: the corrected goodput figures (one exchange definition)

Definition (A.1, `tnc.airtime`, `hwprofile.exchange_time_s`): **exchange = exact burst + TA (14.20 ms) + ACK (39.01 ms) = burst + 53.2 ms** (+ ACK-slot extra, + start delay of the profile). The old figures added 90 ms to a burst that already contains its own preamble and header (36.75 ms counted twice, plus 0.9 ms of ramp and ACK constants: 37.6 ms in total). Clean channel, 28.3 ksym/s unless said; "old" = the published figure, "new" = regenerated. Differences in kbit/s. Where a script was rerun, the new output is in a new folder `analysis/results/<old name>_0088/`; where the stored results allow it, the figure is recomputed from them by `analysis/accounting_fix_0088.py` (`recomputed.json` here). Nothing existing was deleted or overwritten; old reports carry the line "Superseded (task 0088)". The one-row-per-family list is `docs/goodput-figures-status.md`.

## 1. Exchange model, `competition-vara-fm.md` / `tnc-design.md` sections 3 and 13 / field-day 2026-11-01 (user bytes per burst)
| mode | bytes | old (burst + 90) | new | diff |
|---|---|---|---|---|
| 64-QAM 5/6 | 256 | 14.4 | 18.9 | +4.5 |
| 64-QAM 5/6 | 512 | 26.0 | 33.0 | +7.0 |
| 64-QAM 5/6 | 1024 | 43.4 | 52.7 | +9.3 |
| 64-QAM 5/6 | 2048 | 65.2 | 75.3 | +10.1 |
| 64-QAM 5/6 | 4096 | 87.2 | 95.7 | +8.5 |
| 64-QAM 5/6 | 7936 | 104.1 | 110.2 | +6.1 |
| 16-QAM 3/4 | 256 / 512 / 1024 | 13.4 / 22.9 / 35.5 | 17.2 / 28.2 / 41.6 | +3.8 / +5.3 / +6.1 |
| 16-QAM 3/4 | 2048 / 4096 / 7936 | 49.0 / 60.4 / 68.1 | 54.4 / 64.4 / 70.7 | +5.4 / +4.0 / +2.6 |
| QPSK 1/2 | 256 / 512 / 1024 | 10.0 / 14.4 / 18.6 | 12.0 / 16.4 / 20.2 | +2.0 / +2.0 / +1.6 |
| QPSK 1/2 | 2048 / 4096 / 7936 | 21.8 / 23.8 / 25.0 | 22.8 / 24.4 / 25.3 | +1.0 / +0.6 / +0.3 |

The field-day 2026-11-01 figures "65.2 / 87.2 / 104.1 kbit/s with the 90 ms exchange" (`items45_report.md`) become 75.3 / 95.7 / 110.2. The 37.4 kbit/s of the D1 table is burst-only and unchanged.

`tnc-design.md` section 13, AX.25 clients (64-QAM 5/6 / 16-QAM 3/4; old conservative; new exchange model; `accounting_fix_0088.py: ax25_tables`):
| client | old | new | diff (64-QAM) |
|---|---|---|---|
| window 7, unaggregated | 22.1 / 19.6 | 22.4 / 19.9 | +0.3 |
| window 7, aggregated | 30.4 / 26.0 | 35.5 / 29.6 | +5.1 |
| window 127, 28 frames | 69.6 / 50.4 | 75.8 / 53.6 | +6.2 |

Native-interface ping line (64-QAM 5/6, a header-only probe exchange of 92.2 ms before a long burst; a header-only burst has no payload, so its exchange is ACK + TA + ACK): 7936 B 104.1 -> 90.7 old, 110.2 -> 95.0 new; 2048 B 65.2 -> 48.0 old, 75.3 -> 52.9 new. ADR 0026 clean line (frames of 272 B aggregated up to the cap, frame-byte goodput): old 64.4 (2048 B cap) / 102.9 (7936 B), new 72.5 / 108.4.

## 2. Rule-A table (`tnc-design.md`, tasks 0069 / 0071 / 0076; `ack_ready_check_0071_0088`, `ack_ready_0069_0088`, `decode_model_0076` jobs)
In these scripts the "conservative" column is now equal to the "protocol" column (`OVH_EXTRA` = 0).
| case | old | new |
|---|---|---|
| 64-QAM 5/6, 7936 B, streaming | 103.31 | 110.06 |
| same, rule A `h3_batch_neon` | 90.36 | 95.48 |
| same, rule A `h3_batch_scalar` | 82.43 | 86.67 |
| same, fixed 90 ms ACK delay (a delay, not the overhead) | 85.14 | 89.99 |
| same, with TX build model: streaming / neon / scalar | 96.8 / 85.3 / 78.2 | 101.5 / 89.8 / 82.0 |
| same, board decode model (step 2): neon / scalar | 66.6 / 60.6 | 69.2 / 64.7 |
| QPSK 1/2, 7936 B: streaming / rule A neon / fixed 90 | 24.92 / 22.12 / 6.03 | 25.29 / 22.41 / 6.11 |
| ALPINE 18 dB OLLA, 7936 B cap: streaming / rule A / fixed 90 | 57.31 / 51.5 / 1.53 | 60.51 / 53.2 / 1.55 |
| closed-loop check `run_exchange`, ALPINE 18 dB / 26 dB / STRESS 18 dB (cons.) | 53.07 / 85.87 / 56.86 | 55.84 / 91.48 / 60.64 |
The cost of rule A grows in kbit/s with the scale (streaming -> neon: -12.95 old, -14.58 new) and falls in percent of the exchange time (12.5 -> 13.2 %: the fixed time per exchange is a larger share of a shorter exchange). No verdict changes: ranking streaming > A > fixed 90 and the "all spurious ACK" findings are identical.

## 3. HAT group 3 sensitivity table (`items123_goodput.py`, 254 B messages, AWGN, default profile; `items123_goodput_0088/hat_group3_sensitivity.json`)
| SNR dB | inside old | inside new | 437.7 MHz old | 437.7 MHz new | cost old | cost new |
|---|---|---|---|---|---|---|
| 0 | 4.59 | 4.96 | 0.00 | 0.00 | -4.59 | -4.96 |
| 5 | 9.95 | 11.90 | 0.00 | 0.00 | -9.95 | -11.90 |
| 10 | 11.74 | 14.57 | 0.00 | 0.00 | -11.74 | -14.57 |
| 15 | 13.35 | 17.12 | 0.00 | 0.00 | -13.35 | -17.12 |
| 20 | 14.15 | 18.46 | 5.58 | 6.13 | -8.57 | -12.34 |
| 25 | 14.33 | 18.76 | 9.95 | 11.90 | -4.38 | -6.86 |
| 30 | 14.33 | 18.76 | 11.74 | 14.57 | -2.58 | -4.20 |
| 35 | 14.33 | 18.76 | 13.58 | 17.50 | -0.75 | -1.26 |
| 40 | 14.33 | 18.76 | 14.15 | 18.47 | -0.17 | -0.30 |
The loss in dB (19.4) is unchanged. Mean goodput over SNR -2..26 of the lower_db candidates d = 0 / 1.0 / 1.3 / 1.5 dB: old 11.11 / 11.59 / 11.61 / 11.66, new 13.98 / 14.62 / 14.64 / 14.71; the ranking of the candidates is unchanged.

## 4. `native_goodput_0048` (rerun into `native_goodput_0048_0088`, 6 s; emulator runs from `run_exchange`, so the lossless "as emulated" column moves only by the 0.04 ms ACK constant)
| mode | bytes | old table_formula | new table_formula | measured lossless (emulated) new |
|---|---|---|---|---|
| 64-QAM 5/6 | 256 | 14.4 | 18.8 | 18.8 |
| 64-QAM 5/6 | 1024 | 43.4 | 52.6 | 52.5 |
| 64-QAM 5/6 | 2048 | 65.2 | 75.0 | 74.9 |
| 64-QAM 5/6 | 7902 | 104.1 | 109.7 | 109.6 |
| 16-QAM 3/4 | 256 | 13.4 | 17.2 | 17.1 |
| 16-QAM 3/4 | 2048 | 49.0 | 54.2 | 54.2 |
| 16-QAM 3/4 | 7902 | 68.1 | 70.4 | 70.3 |
Table and measurement now agree to 0.1-0.2 kbit/s (the former -25 % ... -4 % "residual against the air-time model" in the report was the double count). The `kbps_table_convention` column (header time added) still reproduces the old figures and is labelled "header counted twice". Aggregated default flags (256 / 512 / 1024 B messages): 106.0 / 106.2 / 106.3 -> 106.2 / 106.4 / 106.5 kbit/s (they come from `run_exchange` and moved only by the ACK and tail constants).

## 4b. `ack_delay_cost_0047` and `ack_delay_batch_0068` (new folders `ack_delay_0047_0088`, `ack_delay_batch_0068_0088`)
2048 B, minimum ACK delay 0 / 59.5 ms (HackRF):
| mode | old 0 ms | new 0 ms | old 59.5 ms | new 59.5 ms |
|---|---|---|---|---|
| 64-QAM 5/6 | 64.2 | 75.3 | 53.2 | 60.7 |
| 16-QAM 3/4 | 48.4 | 54.4 | 41.9 | 46.4 |
| QPSK 1/2 | 21.7 | 22.8 | 20.3 | 21.3 |
Cost of the HackRF delay at 64-QAM 5/6: old -10.9, new -14.6 kbit/s; at 45 ms: 7936 B -6.0 -> -6.8, 2048 B -8.3 -> -11.2 (the extra falls on a shorter exchange).
`ack_delay_batch_0068` answers table (streaming / batch NEON / batch scalar / fixed 90 ms delay): 2048 B 64.16 / 60.48 / 56.81 / 48.44 -> 75.26 / 70.25 / 65.34 / 54.50; 7936 B 103.40 / 91.83 / 83.63 / 91.10 -> 110.15 / 97.12 / 87.99 / 96.30; 250 B 13.72 / 13.72 / 13.72 / 8.75 -> 18.50 / 18.50 / 18.50 / 10.47.

## 5. Presets through `hwprofile.exchange_time_s` (`loopback_0075` goodput recomputed from the stored burst times and FER into `loopback_0075_0088`; no C++ rerun)
| profile | case | old | new | diff |
|---|---|---|---|---|
| protocol / h3_batch_neon / pi4_batch_neon | 64-QAM 5/6, 2048 B | 64.2 | 75.3 | +11.1 |
| same | QPSK 1/2, 1000 B | 18.3 | 20.1 | +1.7 |
| sdr-dev | 64-QAM 5/6, 2048 B | 25.8 | 27.5 | +1.7 |
| sdr-dev-stamped | 64-QAM 5/6, 2048 B | 63.9 | 74.9 | +11.0 |
| sdr-dev-burststart | 64-QAM 5/6, 2048 B | 59.5 | 68.9 | +9.4 |
`loopback_0075` cells (Python modem, clean, FER 0): `h3_batch_neon` QPSK 1/2 256 B 9.84 -> 11.95, QPSK 1/2 2048 B 21.72 -> 22.84, 64-QAM 5/6 2048 B (ALPINE 21.8 dB) 44.42 -> 51.93, 64-QAM 5/6 7936 B 69.38 -> 73.80; `sdr-dev` same cells 3.49 -> 3.72, 14.46 -> 14.94, 17.85 -> 18.95, 42.87 -> 44.52. Python and C++ modem still give the same goodput in every cell (the FER columns are unchanged): "no decision reduces goodput" holds. All cells: `loopback_0075_0088/report.md`.

## 6. `blanker_order_0063` end-to-end column (recomputed from the stored PER / burst samples; field rows by the algebra in `accounting_fix_0088.py`)
Simulation rows (burst model now exact, the stored old column is reproduced to 0 by the old ramp constant): 64-QAM 5/6, 250 B, A (blanker before decimation) 13.5 -> 18.3 kbit/s at 5 impulses/s (width 1); field e2e (aggregate, payload bursts, excluded overloaded): recording 20261107T134912Z 8.00 -> 9.65, 20261107T131010Z 9.39 -> 11.35 kbit/s (the burst-only "agg" column 13.75 / 16.26 does not change).
**Paired verdict unchanged.** Same bursts on both sides, so the difference B - A scales with the common factor (new/old exchange time of the cell, about 1.3 at 250 B). Example, 64-QAM 5/6, 250 B, 50 impulses/s, width 16 samples: gp A 11.88 -> 16.01, gp B - gp A = -0.0652 -> -0.0879 kbit/s (A still better, PER difference and CI unchanged). Over all 18 simulation rows with a non-zero B - A (14 of 18): the sign is the same in all 14, and the ranking A / B is the same in every row; the magnitudes grow by 1.2-1.35.

## 7. File engine (`apps/filexfer/linkrate.frame_airtime_s`, `engine.rate_hint` x 0.85, `simchannel`)
`frame_airtime_s` itself was changed in A.3 (TA + ACK on the exact burst). Block 256 / 1000 / 7875 B in one frame (frame = block + 27, burst of frame + 2 bytes):
| mode | block | frame ms old | new | ceiling old | new | rate hint old | new |
|---|---|---|---|---|---|---|---|
| QPSK 1/2 | 256 | 214 | 180 | 9.6 | 11.4 | 8.1 | 9.7 |
| QPSK 1/2 | 1000 | 441 | 407 | 18.1 | 19.6 | 15.4 | 16.7 |
| QPSK 1/2 | 7875 | 2532 | 2499 | 24.9 | 25.2 | 21.1 | 21.4 |
| 16-QAM 3/4 | 256 | 155 | 122 | 13.2 | 16.8 | 11.2 | 14.3 |
| 16-QAM 3/4 | 1000 | 231 | 198 | 34.6 | 40.5 | 29.4 | 34.4 |
| 16-QAM 3/4 | 7875 | 928 | 895 | 67.9 | 70.4 | 57.7 | 59.8 |
| 64-QAM 5/6 | 256 | 144 | 110 | 14.3 | 18.6 | 12.1 | 15.8 |
| 64-QAM 5/6 | 1000 | 189 | 156 | 42.3 | 51.4 | 35.9 | 43.7 |
| 64-QAM 5/6 | 7875 | 607 | 574 | 103.7 | 109.8 | 88.1 | 93.3 |
(All rows agree with section 4.6 of the 0087 accounting report.) `simchannel` has no radio ACK, so TA + ACK stands for the whole exchange there; its per-frame time follows `frame_airtime_s`. The four stored `apps/filexfer/results/*/summary.txt` "single-frame ceiling" lines carry the old figure and are marked. `links.EmulatedLink.send` is a latency model and follows the definition (A.3).

## 8. `docs/hardware/radio-interface-requirements.md`
Table "protocol value": `exchange_overhead_s` 90 ms -> 53.2 ms (derived); "how far each measured radio misses them", 2 kB 64-QAM 5/6: protocol 63.4 -> 75.3, stamped 63.1 -> 74.9, burst start 58.7 -> 68.9, stream 25.3 -> 27.5 kbit/s.

## 9. A.6: which published figure changes class
The published "conservative" column (burst + 90 ms: headline of `competition-vara-fm.md` / `tnc-design.md` since the owner decision of 2026-11-03) was **a model with a deliberate margin** (36.75 ms per exchange kept "as a safety margin": 5.5 % of the figure at 7936 B, 13.4 % at 2048 B and 23.8 % at 256 B, 64-QAM 5/6). It is replaced by **a model without a margin**, the exchange model (upper bound for an ideal receiver): the figures rise by 0.3 to +10 kbit/s (64-QAM 5/6 2048 B 65.2 -> 75.3). The old protocol column (burst + 53.25 ms) was the same model without the pilots / tail exactness (76.4 -> 75.3 at 2048 B, 110.8 -> 110.2 at 7936 B). The goodput rule is respected (nothing was reduced; every published figure rises or stays). Because a model without margin is an upper bound, it must not be the headline of a published claim; the next step (item B, task 0088) makes the measured two-modem loop value the headline, with this model next to it showing where the time goes.

## 10. Not regenerated (and why)
- `analysis/burst_size_study.py` / `results/burst_size_0044` (`OVERHEADS = (0.090, 0.400)`, ADR 0026 evidence grid: sim-box length, 512 s on 4 jobs, 90 ms is one of the grid's overheads) and `results/burst_size_perfix_20261031`: marked; the 90 ms row is the old convention (no 53.2 ms row exists in the grid); a rerun needs the sim-box.
- `analysis/pi_profile_0080`, `raspi_0078`, `raspi_double_0079`, `a1_worker_0077`, `scan_wait_0081`, `prep_s_0074`, `tx_start_0073`, `tx_build_model_0075`, `decode_model_0076`, `ack_mismatch_0072`, `streaming_goodput_0056`, `ping_fallback_0052`, `field_20261107/item2_headroom`: marked, goodput columns scale by the same fixed time per exchange (same bursts on both sides of every comparison); not rerun (closed-loop fading grids, minutes to hours each; the pinned tests of 0072 / 0075 / 0076 now carry the new clean-channel figures). `scan_wait_0081`'s "+0.4 to +8.7 kbit/s per cell" and the paired losses are differences at the same bursts: the sign and the ranking do not change, the magnitudes grow by about 30 % at the large cells.
- `ack_ready_check_0071_0088` and `ack_ready_0069_0088` ARE rerun (22 s and 80 s): JSON only (the old folders have no md).
- Result files in JSON / CSV (`two_column_0052/table.csv`, `ack_ready_check_0071*/results.json`, `exchange_convention_0051/*`) are not marked (no place for a first line without changing the file's format); `exchange_convention_0051/report.md` is the finding itself and is left as it is.
