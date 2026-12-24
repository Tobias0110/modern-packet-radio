<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0091 V.5: V3b equaliser, off against on in the two-modem loop

**Superseded by `analysis/results/h4_rerun_0091/report.md` for the ON rows' decode time** (V.5 used decode `pi` for ON; the Pi with V3b needs c2 +17 .. +24 %, decode `pi_v3b`; corrected headline there: time-varying 1 MB acceptance rows median +20.71, range +2.43 .. +26.93 instead of +22.97 / +2.57 .. +27.35).

Existing: `analysis/loop_scan_0090.py`, `tools/loop_table.py`, `analysis/harness_fix_0091_run.sh` (harness, rows, profile). Reused: `loop_table.one` / `POINTS`, the box procedure, `MODEM_V3B` of `cpp/tools/v3b_env.h` (read by `rx_chain.h`, so `modem_server`; the child process inherits the worker's environment). New: `analysis/v3b_loop_0091.py` (off / on variants of ONE binary, fd 1, 2, 3, 5 Hz, ALPINE 20 / 30, STRESS 25 / 35), `analysis/v3b_loop_0091_run.sh`, `tests/test_v3b_loop_0091.py`.
Redundancy check: no protocol change.

Setup: tree 81f694b built on the sim-box (`cpp/build-box-v3b`, native release vext, 12 s), the same `modem_server` for both variants; `MODEM_V3B=0` against `1`; fixed harness; `--hw pi4_hat150`; chip RX 0.031 ms / TX 0; scan 10 ms / 4096; policy auto; seeds 1..8 paired; 1504 transfers (752 pairs), `--jobs 54`, one job, loop wall 4814 s (80 min). Full table: `summary.md` (`summary_small.json`; the 2.5 MB `table.json` with per-transfer rows is not for git).

## Headline (kbit/s, ON minus OFF, paired median per row)

- Time-varying, 1 MB, ALPINE 20 and STRESS 25 (the acceptance rows): fd 1 / 2 / 3 / 5 Hz = ALPINE +27.35 / +24.17 / +19.87 / +15.19, STRESS +26.58 / +22.89 / +23.05 / +2.57. Median +22.97, range +2.57 .. +27.35 (seed ranges in `summary.md`; all 8 seeds positive except STRESS 25 5 Hz: 2/8 negative).
- All time-varying 1 MB rows (also ALPINE 30, STRESS 35): median +22.98, range +0.81 .. +49.91. Absolute: OFF 6-15 kbit/s, ON 6.5-64 kbit/s (e.g. ALPINE 30 1 Hz: 15.2 -> 64.0).
- The weak spots are 5 Hz STRESS at 1 MB (25: 6.05 -> 8.48; 35: 6.37 -> 6.53, seeds -1.5 .. +10.6): the gain nearly disappears there (at 100 kB the same rows gain +17 / +18).

## Groups (paired median per row, then min / median / max over the rows, kbit/s)

| group | rows | min | median | max |
|---|---|---|---|---|
| time-varying, long (100 kB, 1 MB) | 32 | +0.81 | +24.67 | +49.91 |
| time-varying, short (1 kB .. 10 kB) | 32 | -0.45 | +2.39 | +20.57 |
| static, long (100 kB, 1 MB) | 12 | -0.19 | +0.06 | +3.89 |
| static, short (1 B .. 10 kB) | 18 | 0.00 | 0.00 | 0.00 |

Static: STRESS 35 gains +2.90 (100 kB) and +3.89 (1 MB, all 8 seeds positive), STRESS 25 1 MB +1.58; AWGN 30, ALPINE 30 and every short row are unchanged.

## Rows whose median went down (goodput rule), 7 of 126

| row | kbit/s | off -> on |
|---|---|---|
| static ALPINE 20, 100 kB | -0.13 | 47.37 -> 43.99 (seeds -4.4 .. +9.6, 4/8 down) |
| static AWGN 15, 1 MB | -0.19 | 63.77 -> 63.56 (-0.4 .. +0.2, 6/8 down) |
| 1 Hz ALPINE 30, 1 kB | -0.002 | 9.56 -> 9.59 |
| 2 Hz ALPINE 20, 1 kB | -0.004 | 7.74 -> 7.43 |
| 2 Hz ALPINE 30, 1 kB | -0.002 | 7.76 -> 8.42 |
| 3 Hz ALPINE 20, 1 kB | -0.15 | 6.69 -> 6.68 |
| 3 Hz ALPINE 30, 1 kB | -0.45 | 6.10 -> 5.92 (-3.4 .. +4.1, 5/8 down) |

No static row loses more than 0.19 kbit/s (AWGN 15, 1 MB, 0.3 %); the two static decreases are within the seed noise except possibly AWGN 15, where 6 of 8 seeds are slightly lower (-0.4 .. +0.2). The 1 kB time-varying decreases are 0 .. -0.45 kbit/s (seed-level noise: a 1 kB transfer is one or two bursts, a different decode instant of one burst changes the exchange). The ALPINE 20 100 kB static median is a case where per-seed differences are large in both directions (-4.4 .. +9.6): that row is noisy with 8 seeds, not a systematic loss.

## Contradictions with the expectation

None for the direction: the loop gain at 1-3 Hz is larger than the receiver-level +30 % codewords suggested (OFF is badly damaged in the time-varying rows, so the goodput gain is a factor 2-4 there). Points to note: the gain at 5 Hz STRESS 1 MB is small (see above); short time-varying rows (1 kB) are unchanged within noise, 10 kB rows gain +3 .. +20 with seed ranges reaching -20 (a single burst decides).
