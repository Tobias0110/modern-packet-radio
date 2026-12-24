<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0089 B.4a: the burst cap of ADR 0016 with a time-varying channel (present receiver)

Made by `analysis/loop_grid_0089_summary.py caps` from `analysis/loop_grid_0089.py caps` (sim-box, 2026-12-09 00:53, 3351.7 s, seeds [1, 2, 3, 4, 5, 6, 7, 8], varying_norm, scan 100 ms / 4096, policy auto, max_s 900 s). Pilot spacing is fixed at 16 by frame v1 (no header field): pilot overhead 1/17 of the payload symbols in every row; spacing is studied in `study_summary.md` only.

| fd Hz | point | size B | cap B | rate kbit/s | diff to 7936 | seeds better | capped | data bursts |
|---|---|---|---|---|---|---|---|---|
| 1 | ALPINE 20 | 100000 | 7936 | 14.1 | +0.0 | 0 | 0 | 38 |
| 1 | ALPINE 20 | 100000 | 2048 | 14.8 | +0.7 | 4 | 0 | 76 |
| 1 | ALPINE 20 | 100000 | 512 | 7.9 | -6.0 | 1 | 0 | 244 |
| 1 | ALPINE 20 | 1000000 | 7936 | 14.5 | +0.0 | 0 | 0 | 279 |
| 1 | ALPINE 20 | 1000000 | 2048 | 13.6 | -0.6 | 3 | 0 | 634 |
| 1 | ALPINE 20 | 1000000 | 512 | 8.2 | -6.3 | 0 | 5 | 2090 |
| 1 | STRESS 25 | 100000 | 7936 | 5.9 | +0.0 | 0 | 0 | 63 |
| 1 | STRESS 25 | 100000 | 2048 | 6.8 | +0.9 | 7 | 0 | 74 |
| 1 | STRESS 25 | 100000 | 512 | 5.3 | -0.6 | 1 | 0 | 244 |
| 1 | STRESS 25 | 1000000 | 7936 | 6.6 | +0.0 | 0 | 8 | 376 |
| 1 | STRESS 25 | 1000000 | 2048 | 7.4 | +0.9 | 8 | 8 | 540 |
| 1 | STRESS 25 | 1000000 | 512 | 5.5 | -1.2 | 1 | 8 | 1394 |
| 2 | ALPINE 20 | 100000 | 7936 | 9.5 | +0.0 | 0 | 0 | 46 |
| 2 | ALPINE 20 | 100000 | 2048 | 11.6 | +1.0 | 4 | 0 | 77 |
| 2 | ALPINE 20 | 100000 | 512 | 5.9 | -3.6 | 1 | 0 | 244 |
| 2 | ALPINE 20 | 1000000 | 7936 | 13.9 | +0.0 | 0 | 0 | 290 |
| 2 | ALPINE 20 | 1000000 | 2048 | 12.1 | -1.9 | 3 | 0 | 644 |
| 2 | ALPINE 20 | 1000000 | 512 | 5.9 | -8.0 | 0 | 8 | 1488 |
| 2 | STRESS 25 | 100000 | 7936 | 5.6 | +0.0 | 0 | 0 | 64 |
| 2 | STRESS 25 | 100000 | 2048 | 6.2 | +0.4 | 7 | 0 | 72 |
| 2 | STRESS 25 | 100000 | 512 | 4.3 | -1.4 | 0 | 0 | 242 |
| 2 | STRESS 25 | 1000000 | 7936 | 6.2 | +0.0 | 0 | 8 | 364 |
| 2 | STRESS 25 | 1000000 | 2048 | 6.5 | +0.5 | 7 | 8 | 460 |
| 2 | STRESS 25 | 1000000 | 512 | 4.4 | -1.5 | 0 | 8 | 1106 |
| 5 | ALPINE 20 | 100000 | 7936 | 12.9 | +0.0 | 0 | 0 | 36 |
| 5 | ALPINE 20 | 100000 | 2048 | 11.2 | -0.7 | 3 | 0 | 72 |
| 5 | ALPINE 20 | 100000 | 512 | 4.5 | -7.6 | 0 | 0 | 238 |
| 5 | ALPINE 20 | 1000000 | 7936 | 14.0 | +0.0 | 0 | 0 | 278 |
| 5 | ALPINE 20 | 1000000 | 2048 | 11.8 | -2.0 | 0 | 0 | 632 |
| 5 | ALPINE 20 | 1000000 | 512 | 5.1 | -8.8 | 0 | 8 | 1270 |
| 5 | STRESS 25 | 100000 | 7936 | 5.4 | +0.0 | 0 | 0 | 64 |
| 5 | STRESS 25 | 100000 | 2048 | 5.8 | +0.1 | 6 | 0 | 72 |
| 5 | STRESS 25 | 100000 | 512 | 4.0 | -1.5 | 0 | 0 | 246 |
| 5 | STRESS 25 | 1000000 | 7936 | 5.8 | +0.0 | 0 | 8 | 362 |
| 5 | STRESS 25 | 1000000 | 2048 | 6.0 | +0.1 | 6 | 8 | 418 |
| 5 | STRESS 25 | 1000000 | 512 | 4.0 | -1.9 | 0 | 8 | 1026 |
