<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0091 V.5: V3b off against on in the two-modem loop

`analysis/v3b_loop_0091.py`, sim-box 2026-12-11 15:47, 4821.5 s, 1504 transfers, commit , seeds [1, 2, 3, 4, 5, 6, 7, 8], policy auto, scan 10 ms / 4096, profile pi4_hat150, chip RX 0.031 ms / TX 0. Delivered kbit/s, median of the seeds; diff = paired ON minus OFF (median, range over the seeds); neg = seeds where ON < OFF.

| channel | point | size B | off | on | diff median | range | neg |
|---|---|---|---|---|---|---|---|
| per attempt | ALPINE 20 | 1 | 0.01 | 0.01 | +0.00 | -0.0 .. +0.0 | 1/8 |
| per attempt | ALPINE 20 | 1000 | 9.44 | 8.89 | +0.00 | -4.1 .. +0.0 | 3/8 |
| per attempt | ALPINE 20 | 10000 | 39.40 | 38.39 | -0.56 | -11.9 .. +3.9 | 5/8 |
| per attempt | ALPINE 20 | 100000 | 47.37 | 46.13 | -1.01 | -6.9 .. +3.2 | 5/8 |
| per attempt | ALPINE 20 | 1000000 | 43.21 | 44.83 | +1.04 | -2.8 .. +2.5 | 3/8 |
| per attempt | ALPINE 30 | 1 | 0.01 | 0.01 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | ALPINE 30 | 1000 | 9.59 | 9.60 | +0.01 | +0.0 .. +0.0 | 0/8 |
| per attempt | ALPINE 30 | 10000 | 50.05 | 50.07 | +0.02 | +0.0 .. +0.0 | 0/8 |
| per attempt | ALPINE 30 | 100000 | 76.99 | 76.99 | -0.08 | -2.2 .. +0.2 | 4/8 |
| per attempt | ALPINE 30 | 1000000 | 80.36 | 80.41 | +0.19 | -0.2 .. +0.5 | 2/8 |
| per attempt | AWGN 15 | 1 | 0.01 | 0.01 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | AWGN 15 | 1000 | 8.99 | 9.00 | +0.01 | -0.5 .. +0.3 | 1/8 |
| per attempt | AWGN 15 | 10000 | 36.36 | 35.92 | +0.01 | -2.3 .. +1.9 | 3/8 |
| per attempt | AWGN 15 | 100000 | 59.72 | 59.42 | -0.54 | -1.8 .. +1.0 | 6/8 |
| per attempt | AWGN 15 | 1000000 | 63.77 | 62.92 | -0.84 | -1.2 .. -0.4 | 8/8 |
| per attempt | AWGN 30 | 1 | 0.01 | 0.01 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | AWGN 30 | 1000 | 9.59 | 9.60 | +0.01 | +0.0 .. +0.0 | 0/8 |
| per attempt | AWGN 30 | 10000 | 50.05 | 50.07 | +0.02 | +0.0 .. +0.0 | 0/8 |
| per attempt | AWGN 30 | 100000 | 82.64 | 82.64 | +0.01 | -0.2 .. +0.0 | 1/8 |
| per attempt | AWGN 30 | 1000000 | 87.83 | 87.78 | -0.03 | -0.1 .. -0.0 | 8/8 |
| per attempt | STRESS 25 | 1 | 0.01 | 0.01 | +0.00 | -0.0 .. +0.0 | 1/8 |
| per attempt | STRESS 25 | 1000 | 8.39 | 8.05 | +0.00 | -1.4 .. +5.1 | 3/8 |
| per attempt | STRESS 25 | 10000 | 33.50 | 33.54 | +0.01 | -0.7 .. +4.5 | 2/8 |
| per attempt | STRESS 25 | 100000 | 39.06 | 39.25 | +0.58 | -1.3 .. +3.8 | 3/8 |
| per attempt | STRESS 25 | 1000000 | 39.41 | 40.29 | +1.75 | -0.6 .. +3.4 | 2/8 |
| per attempt | STRESS 35 | 1 | 0.01 | 0.01 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | STRESS 35 | 1000 | 8.31 | 8.31 | +0.00 | -0.6 .. +0.8 | 1/8 |
| per attempt | STRESS 35 | 10000 | 40.79 | 40.80 | +0.01 | -0.2 .. +2.0 | 1/8 |
| per attempt | STRESS 35 | 100000 | 46.81 | 48.58 | +2.69 | -1.1 .. +10.8 | 1/8 |
| per attempt | STRESS 35 | 1000000 | 46.86 | 49.77 | +3.44 | +2.2 .. +4.4 | 0/8 |
| varying_norm 1 Hz | ALPINE 20 | 1000 | 9.14 | 9.29 | +0.00 | -1.8 .. +3.9 | 2/8 |
| varying_norm 1 Hz | ALPINE 20 | 10000 | 19.27 | 32.90 | +15.82 | -7.6 .. +23.9 | 2/8 |
| varying_norm 1 Hz | ALPINE 20 | 100000 | 13.00 | 40.23 | +25.73 | +14.3 .. +29.9 | 0/8 |
| varying_norm 1 Hz | ALPINE 20 | 1000000 | 14.53 | 41.85 | +26.01 | +23.5 .. +31.8 | 0/8 |
| varying_norm 1 Hz | ALPINE 30 | 1000 | 9.56 | 9.60 | +0.00 | -2.1 .. +2.0 | 3/8 |
| varying_norm 1 Hz | ALPINE 30 | 10000 | 28.73 | 43.71 | +11.90 | -21.2 .. +31.0 | 1/8 |
| varying_norm 1 Hz | ALPINE 30 | 100000 | 12.81 | 64.27 | +51.69 | +37.6 .. +58.7 | 0/8 |
| varying_norm 1 Hz | ALPINE 30 | 1000000 | 15.33 | 65.36 | +49.35 | +46.2 .. +54.6 | 0/8 |
| varying_norm 1 Hz | STRESS 25 | 1000 | 4.47 | 8.66 | +0.91 | -0.0 .. +8.2 | 1/8 |
| varying_norm 1 Hz | STRESS 25 | 10000 | 6.61 | 28.58 | +19.56 | +9.2 .. +27.0 | 0/8 |
| varying_norm 1 Hz | STRESS 25 | 100000 | 5.79 | 33.35 | +27.45 | +17.2 .. +36.2 | 0/8 |
| varying_norm 1 Hz | STRESS 25 | 1000000 | 7.21 | 34.43 | +26.93 | +22.8 .. +29.1 | 0/8 |
| varying_norm 1 Hz | STRESS 35 | 1000 | 7.51 | 8.80 | +0.10 | -0.9 .. +2.2 | 1/8 |
| varying_norm 1 Hz | STRESS 35 | 10000 | 11.79 | 31.84 | +17.65 | +0.7 .. +25.7 | 0/8 |
| varying_norm 1 Hz | STRESS 35 | 100000 | 6.03 | 36.28 | +30.28 | +14.9 .. +48.1 | 0/8 |
| varying_norm 1 Hz | STRESS 35 | 1000000 | 7.13 | 34.48 | +27.24 | +25.3 .. +29.5 | 0/8 |
| varying_norm 2 Hz | ALPINE 20 | 1000 | 7.83 | 7.52 | -0.00 | -1.3 .. +2.0 | 4/8 |
| varying_norm 2 Hz | ALPINE 20 | 10000 | 12.93 | 26.77 | +15.39 | +0.5 .. +22.4 | 0/8 |
| varying_norm 2 Hz | ALPINE 20 | 100000 | 8.30 | 35.84 | +27.42 | +3.9 .. +35.5 | 0/8 |
| varying_norm 2 Hz | ALPINE 20 | 1000000 | 12.75 | 36.37 | +22.66 | +14.8 .. +27.0 | 0/8 |
| varying_norm 2 Hz | ALPINE 30 | 1000 | 7.84 | 8.43 | +0.00 | -0.6 .. +2.0 | 4/8 |
| varying_norm 2 Hz | ALPINE 30 | 10000 | 11.07 | 36.17 | +18.73 | -0.0 .. +31.7 | 1/8 |
| varying_norm 2 Hz | ALPINE 30 | 100000 | 9.00 | 50.26 | +41.99 | +11.7 .. +52.7 | 0/8 |
| varying_norm 2 Hz | ALPINE 30 | 1000000 | 12.96 | 50.37 | +37.78 | +35.4 .. +41.2 | 0/8 |
| varying_norm 2 Hz | STRESS 25 | 1000 | 4.98 | 6.16 | +0.83 | -1.1 .. +3.6 | 1/8 |
| varying_norm 2 Hz | STRESS 25 | 10000 | 4.81 | 26.99 | +20.86 | +12.0 .. +36.4 | 0/8 |
| varying_norm 2 Hz | STRESS 25 | 100000 | 5.55 | 30.25 | +24.86 | +13.9 .. +29.1 | 0/8 |
| varying_norm 2 Hz | STRESS 25 | 1000000 | 6.57 | 31.31 | +24.63 | +18.1 .. +27.3 | 0/8 |
| varying_norm 2 Hz | STRESS 35 | 1000 | 4.98 | 7.02 | +1.72 | +0.0 .. +2.8 | 0/8 |
| varying_norm 2 Hz | STRESS 35 | 10000 | 5.99 | 24.86 | +17.07 | +10.4 .. +35.9 | 0/8 |
| varying_norm 2 Hz | STRESS 35 | 100000 | 5.76 | 32.11 | +26.46 | +4.1 .. +32.4 | 0/8 |
| varying_norm 2 Hz | STRESS 35 | 1000000 | 6.70 | 31.03 | +24.13 | +10.2 .. +27.5 | 0/8 |
| varying_norm 3 Hz | ALPINE 20 | 1000 | 6.69 | 6.75 | -0.15 | -2.1 .. +2.4 | 5/8 |
| varying_norm 3 Hz | ALPINE 20 | 10000 | 13.22 | 22.61 | +8.04 | -4.3 .. +27.1 | 3/8 |
| varying_norm 3 Hz | ALPINE 20 | 100000 | 12.33 | 31.69 | +19.51 | +11.1 .. +28.3 | 0/8 |
| varying_norm 3 Hz | ALPINE 20 | 1000000 | 14.30 | 33.71 | +18.75 | +17.1 .. +21.7 | 0/8 |
| varying_norm 3 Hz | ALPINE 30 | 1000 | 6.10 | 5.93 | -0.20 | -3.4 .. +4.1 | 5/8 |
| varying_norm 3 Hz | ALPINE 30 | 10000 | 10.26 | 21.94 | +10.68 | -10.7 .. +27.0 | 2/8 |
| varying_norm 3 Hz | ALPINE 30 | 100000 | 11.69 | 42.97 | +30.74 | +15.7 .. +38.0 | 0/8 |
| varying_norm 3 Hz | ALPINE 30 | 1000000 | 14.97 | 42.90 | +28.00 | +23.8 .. +31.5 | 0/8 |
| varying_norm 3 Hz | STRESS 25 | 1000 | 5.71 | 6.10 | +1.07 | -0.9 .. +3.1 | 2/8 |
| varying_norm 3 Hz | STRESS 25 | 10000 | 4.92 | 26.43 | +21.51 | +12.4 .. +26.2 | 0/8 |
| varying_norm 3 Hz | STRESS 25 | 100000 | 5.41 | 29.03 | +23.68 | +13.9 .. +26.6 | 0/8 |
| varying_norm 3 Hz | STRESS 25 | 1000000 | 6.32 | 22.39 | +16.18 | +7.0 .. +25.5 | 0/8 |
| varying_norm 3 Hz | STRESS 35 | 1000 | 4.93 | 6.37 | +1.61 | -0.9 .. +5.2 | 1/8 |
| varying_norm 3 Hz | STRESS 35 | 10000 | 4.82 | 23.07 | +18.18 | +12.6 .. +26.9 | 0/8 |
| varying_norm 3 Hz | STRESS 35 | 100000 | 5.47 | 27.94 | +22.48 | +10.0 .. +27.4 | 0/8 |
| varying_norm 3 Hz | STRESS 35 | 1000000 | 6.17 | 25.50 | +19.21 | +9.8 .. +25.9 | 0/8 |
| varying_norm 5 Hz | ALPINE 20 | 1000 | 5.97 | 5.80 | -0.00 | -1.9 .. +1.7 | 4/8 |
| varying_norm 5 Hz | ALPINE 20 | 10000 | 10.62 | 17.61 | +3.84 | -11.0 .. +22.9 | 3/8 |
| varying_norm 5 Hz | ALPINE 20 | 100000 | 13.13 | 30.65 | +17.68 | +2.0 .. +26.0 | 0/8 |
| varying_norm 5 Hz | ALPINE 20 | 1000000 | 13.88 | 30.37 | +16.08 | -0.6 .. +18.4 | 1/8 |
| varying_norm 5 Hz | ALPINE 30 | 1000 | 6.54 | 5.92 | +0.12 | -1.7 .. +0.8 | 3/8 |
| varying_norm 5 Hz | ALPINE 30 | 10000 | 10.78 | 17.48 | +1.52 | -11.3 .. +20.2 | 4/8 |
| varying_norm 5 Hz | ALPINE 30 | 100000 | 12.03 | 35.56 | +24.40 | +1.2 .. +29.8 | 0/8 |
| varying_norm 5 Hz | ALPINE 30 | 1000000 | 14.34 | 33.02 | +18.59 | +6.1 .. +21.8 | 0/8 |
| varying_norm 5 Hz | STRESS 25 | 1000 | 4.89 | 5.86 | +1.07 | -0.2 .. +3.1 | 2/8 |
| varying_norm 5 Hz | STRESS 25 | 10000 | 4.43 | 18.90 | +13.47 | +9.7 .. +20.8 | 0/8 |
| varying_norm 5 Hz | STRESS 25 | 100000 | 5.09 | 10.40 | +5.09 | +0.1 .. +23.5 | 0/8 |
| varying_norm 5 Hz | STRESS 25 | 1000000 | 5.96 | 8.36 | +2.43 | +0.1 .. +4.4 | 0/8 |
| varying_norm 5 Hz | STRESS 35 | 1000 | 4.89 | 7.01 | +1.22 | -0.5 .. +5.5 | 3/8 |
| varying_norm 5 Hz | STRESS 35 | 10000 | 4.40 | 18.78 | +14.58 | +10.9 .. +19.3 | 0/8 |
| varying_norm 5 Hz | STRESS 35 | 100000 | 5.21 | 17.84 | +12.68 | +0.7 .. +24.8 | 0/8 |
| varying_norm 5 Hz | STRESS 35 | 1000000 | 5.81 | 8.55 | +2.47 | -0.5 .. +22.9 | 2/8 |

## Groups (paired median per row, then over the rows, kbit/s)

| group | rows | min | median | max |
|---|---|---|---|---|
| static, long (100 kB, 1 MB) | 12 | -1.01 | +0.10 | +3.44 |
| static, short (1 B .. 10 kB) | 18 | -0.56 | +0.00 | +0.02 |
| time-varying, long (100 kB, 1 MB) | 32 | +2.43 | +24.51 | +51.69 |
| time-varying, short (1 B .. 10 kB) | 32 | -0.20 | +1.66 | +21.51 |

## Rows whose median went down (10)

- per attempt, ALPINE 20, 10000 B: -0.558 kbit/s (39.40 -> 38.39; range -11.90 .. +3.87)
- per attempt, ALPINE 20, 100000 B: -1.013 kbit/s (47.37 -> 46.13; range -6.85 .. +3.16)
- per attempt, ALPINE 30, 100000 B: -0.084 kbit/s (76.99 -> 76.99; range -2.25 .. +0.22)
- per attempt, AWGN 15, 100000 B: -0.538 kbit/s (59.72 -> 59.42; range -1.77 .. +0.96)
- per attempt, AWGN 15, 1000000 B: -0.837 kbit/s (63.77 -> 62.92; range -1.19 .. -0.35)
- per attempt, AWGN 30, 1000000 B: -0.026 kbit/s (87.83 -> 87.78; range -0.05 .. -0.03)
- varying_norm 2 Hz, ALPINE 20, 1000 B: -0.000 kbit/s (7.83 -> 7.52; range -1.35 .. +1.96)
- varying_norm 3 Hz, ALPINE 20, 1000 B: -0.151 kbit/s (6.69 -> 6.75; range -2.12 .. +2.38)
- varying_norm 3 Hz, ALPINE 30, 1000 B: -0.204 kbit/s (6.10 -> 5.93; range -3.43 .. +4.06)
- varying_norm 5 Hz, ALPINE 20, 1000 B: -0.003 kbit/s (5.97 -> 5.80; range -1.90 .. +1.70)
