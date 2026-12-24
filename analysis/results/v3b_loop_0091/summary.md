<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0091 V.5: V3b off against on in the two-modem loop

`analysis/v3b_loop_0091.py`, sim-box 2026-12-11 13:27, 4814.0 s, 1504 transfers, commit 81f694b (script commit; the box has no .git), seeds [1, 2, 3, 4, 5, 6, 7, 8], policy auto, scan 10 ms / 4096, profile pi4_hat150, chip RX 0.031 ms / TX 0. Delivered kbit/s, median of the seeds; diff = paired ON minus OFF (median, range over the seeds); neg = seeds where ON < OFF.

| channel | point | size B | off | on | diff median | range | neg |
|---|---|---|---|---|---|---|---|
| per attempt | ALPINE 20 | 1 | 0.01 | 0.01 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | ALPINE 20 | 1000 | 9.44 | 9.01 | +0.00 | -4.2 .. +0.0 | 2/8 |
| per attempt | ALPINE 20 | 10000 | 39.33 | 39.33 | +0.00 | -11.5 .. +0.3 | 1/8 |
| per attempt | ALPINE 20 | 100000 | 47.37 | 43.99 | -0.13 | -4.4 .. +9.6 | 4/8 |
| per attempt | ALPINE 20 | 1000000 | 43.21 | 43.86 | +0.43 | -1.4 .. +2.9 | 3/8 |
| per attempt | ALPINE 30 | 1 | 0.01 | 0.01 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | ALPINE 30 | 1000 | 9.59 | 9.59 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | ALPINE 30 | 10000 | 50.05 | 50.05 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | ALPINE 30 | 100000 | 76.99 | 76.99 | +0.00 | -0.2 .. +0.0 | 1/8 |
| per attempt | ALPINE 30 | 1000000 | 80.36 | 80.64 | +0.13 | -0.8 .. +0.5 | 2/8 |
| per attempt | AWGN 15 | 1 | 0.01 | 0.01 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | AWGN 15 | 1000 | 8.99 | 8.99 | +0.00 | -0.3 .. +0.3 | 2/8 |
| per attempt | AWGN 15 | 10000 | 36.36 | 36.36 | +0.00 | -1.9 .. +1.9 | 2/8 |
| per attempt | AWGN 15 | 100000 | 59.72 | 59.72 | +0.00 | -1.0 .. +0.7 | 2/8 |
| per attempt | AWGN 15 | 1000000 | 63.77 | 63.56 | -0.19 | -0.4 .. +0.2 | 6/8 |
| per attempt | AWGN 30 | 1 | 0.01 | 0.01 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | AWGN 30 | 1000 | 9.59 | 9.59 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | AWGN 30 | 10000 | 50.05 | 50.05 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | AWGN 30 | 100000 | 82.64 | 82.64 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | AWGN 30 | 1000000 | 87.83 | 87.83 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | STRESS 25 | 1 | 0.01 | 0.01 | +0.00 | -0.0 .. +0.0 | 1/8 |
| per attempt | STRESS 25 | 1000 | 8.30 | 8.13 | +0.00 | -1.6 .. +2.2 | 2/8 |
| per attempt | STRESS 25 | 10000 | 33.53 | 33.53 | +0.00 | +0.0 .. +0.4 | 0/8 |
| per attempt | STRESS 25 | 100000 | 39.04 | 36.55 | +0.29 | -6.1 .. +3.3 | 3/8 |
| per attempt | STRESS 25 | 1000000 | 39.44 | 39.76 | +1.58 | -0.9 .. +2.3 | 1/8 |
| per attempt | STRESS 35 | 1 | 0.01 | 0.01 | +0.00 | +0.0 .. +0.0 | 0/8 |
| per attempt | STRESS 35 | 1000 | 8.13 | 8.13 | +0.00 | -0.6 .. +0.0 | 1/8 |
| per attempt | STRESS 35 | 10000 | 40.59 | 40.59 | +0.00 | +0.0 .. +1.9 | 0/8 |
| per attempt | STRESS 35 | 100000 | 46.81 | 49.07 | +2.90 | -0.7 .. +7.5 | 1/8 |
| per attempt | STRESS 35 | 1000000 | 46.85 | 50.84 | +3.89 | +2.7 .. +6.2 | 0/8 |
| varying_norm 1 Hz | ALPINE 20 | 1000 | 9.14 | 8.44 | +0.00 | -1.8 .. +0.7 | 3/8 |
| varying_norm 1 Hz | ALPINE 20 | 10000 | 19.27 | 34.91 | +10.12 | -7.4 .. +23.7 | 1/8 |
| varying_norm 1 Hz | ALPINE 20 | 100000 | 12.08 | 39.67 | +25.28 | +20.9 .. +36.9 | 0/8 |
| varying_norm 1 Hz | ALPINE 20 | 1000000 | 14.87 | 41.92 | +27.35 | +23.9 .. +31.4 | 0/8 |
| varying_norm 1 Hz | ALPINE 30 | 1000 | 9.56 | 9.59 | -0.00 | -2.1 .. +2.0 | 4/8 |
| varying_norm 1 Hz | ALPINE 30 | 10000 | 28.30 | 43.70 | +11.88 | -20.8 .. +31.0 | 1/8 |
| varying_norm 1 Hz | ALPINE 30 | 100000 | 12.81 | 59.05 | +49.53 | +40.7 .. +58.7 | 0/8 |
| varying_norm 1 Hz | ALPINE 30 | 1000000 | 15.16 | 64.02 | +49.91 | +45.1 .. +55.0 | 0/8 |
| varying_norm 1 Hz | STRESS 25 | 1000 | 5.58 | 7.59 | +0.85 | +0.0 .. +6.6 | 0/8 |
| varying_norm 1 Hz | STRESS 25 | 10000 | 6.60 | 27.50 | +19.15 | +9.2 .. +25.5 | 0/8 |
| varying_norm 1 Hz | STRESS 25 | 100000 | 5.79 | 36.59 | +30.69 | +15.2 .. +35.4 | 0/8 |
| varying_norm 1 Hz | STRESS 25 | 1000000 | 6.97 | 33.54 | +26.58 | +22.5 .. +29.6 | 0/8 |
| varying_norm 1 Hz | STRESS 35 | 1000 | 7.51 | 8.71 | +0.08 | -0.9 .. +2.2 | 1/8 |
| varying_norm 1 Hz | STRESS 35 | 10000 | 11.77 | 32.01 | +19.50 | +8.7 .. +25.3 | 0/8 |
| varying_norm 1 Hz | STRESS 35 | 100000 | 6.03 | 38.38 | +31.96 | +16.3 .. +41.2 | 0/8 |
| varying_norm 1 Hz | STRESS 35 | 1000000 | 7.39 | 35.11 | +27.59 | +23.1 .. +32.7 | 0/8 |
| varying_norm 2 Hz | ALPINE 20 | 1000 | 7.74 | 7.43 | -0.00 | -2.9 .. +2.0 | 4/8 |
| varying_norm 2 Hz | ALPINE 20 | 10000 | 12.93 | 27.48 | +14.64 | +0.8 .. +22.3 | 0/8 |
| varying_norm 2 Hz | ALPINE 20 | 100000 | 8.30 | 37.46 | +28.70 | +8.7 .. +32.8 | 0/8 |
| varying_norm 2 Hz | ALPINE 20 | 1000000 | 13.30 | 37.16 | +24.17 | +22.4 .. +25.3 | 0/8 |
| varying_norm 2 Hz | ALPINE 30 | 1000 | 7.76 | 8.42 | -0.00 | -0.4 .. +2.0 | 4/8 |
| varying_norm 2 Hz | ALPINE 30 | 10000 | 11.07 | 36.16 | +20.05 | -0.0 .. +31.7 | 1/8 |
| varying_norm 2 Hz | ALPINE 30 | 100000 | 9.86 | 50.04 | +39.10 | +18.8 .. +49.9 | 0/8 |
| varying_norm 2 Hz | ALPINE 30 | 1000000 | 13.16 | 50.86 | +38.39 | +31.5 .. +40.5 | 0/8 |
| varying_norm 2 Hz | STRESS 25 | 1000 | 4.95 | 6.16 | +0.82 | -1.1 .. +3.6 | 1/8 |
| varying_norm 2 Hz | STRESS 25 | 10000 | 4.81 | 27.28 | +20.57 | +11.8 .. +36.4 | 0/8 |
| varying_norm 2 Hz | STRESS 25 | 100000 | 5.54 | 32.12 | +26.55 | +23.5 .. +31.0 | 0/8 |
| varying_norm 2 Hz | STRESS 25 | 1000000 | 6.66 | 29.39 | +22.89 | +17.7 .. +26.1 | 0/8 |
| varying_norm 2 Hz | STRESS 35 | 1000 | 4.97 | 6.96 | +1.78 | +0.0 .. +2.8 | 0/8 |
| varying_norm 2 Hz | STRESS 35 | 10000 | 5.99 | 26.53 | +17.83 | +9.9 .. +35.9 | 0/8 |
| varying_norm 2 Hz | STRESS 35 | 100000 | 5.72 | 31.59 | +25.97 | +3.2 .. +31.4 | 0/8 |
| varying_norm 2 Hz | STRESS 35 | 1000000 | 6.82 | 29.75 | +22.91 | +15.6 .. +25.7 | 0/8 |
| varying_norm 3 Hz | ALPINE 20 | 1000 | 6.69 | 6.68 | -0.15 | -2.1 .. +2.6 | 4/8 |
| varying_norm 3 Hz | ALPINE 20 | 10000 | 13.22 | 21.06 | +6.38 | -4.2 .. +27.1 | 2/8 |
| varying_norm 3 Hz | ALPINE 20 | 100000 | 12.33 | 33.19 | +20.32 | +8.8 .. +28.8 | 0/8 |
| varying_norm 3 Hz | ALPINE 20 | 1000000 | 13.68 | 34.20 | +19.87 | +18.7 .. +22.0 | 0/8 |
| varying_norm 3 Hz | ALPINE 30 | 1000 | 6.10 | 5.92 | -0.45 | -3.4 .. +4.1 | 5/8 |
| varying_norm 3 Hz | ALPINE 30 | 10000 | 10.26 | 22.24 | +12.21 | -10.7 .. +27.9 | 1/8 |
| varying_norm 3 Hz | ALPINE 30 | 100000 | 11.69 | 43.45 | +31.76 | +11.1 .. +38.5 | 0/8 |
| varying_norm 3 Hz | ALPINE 30 | 1000000 | 14.72 | 42.63 | +28.54 | +24.3 .. +30.9 | 0/8 |
| varying_norm 3 Hz | STRESS 25 | 1000 | 6.10 | 6.41 | +1.47 | -0.9 .. +3.1 | 2/8 |
| varying_norm 3 Hz | STRESS 25 | 10000 | 4.99 | 23.09 | +18.30 | +12.0 .. +26.2 | 0/8 |
| varying_norm 3 Hz | STRESS 25 | 100000 | 5.47 | 30.61 | +25.16 | +7.8 .. +28.5 | 0/8 |
| varying_norm 3 Hz | STRESS 25 | 1000000 | 6.59 | 29.69 | +23.05 | +8.5 .. +25.6 | 0/8 |
| varying_norm 3 Hz | STRESS 35 | 1000 | 4.93 | 6.37 | +1.31 | -0.9 .. +5.4 | 1/8 |
| varying_norm 3 Hz | STRESS 35 | 10000 | 4.96 | 24.20 | +20.22 | +9.8 .. +26.9 | 0/8 |
| varying_norm 3 Hz | STRESS 35 | 100000 | 5.47 | 29.08 | +23.81 | +9.6 .. +30.6 | 0/8 |
| varying_norm 3 Hz | STRESS 35 | 1000000 | 6.48 | 21.83 | +15.32 | +6.2 .. +23.2 | 0/8 |
| varying_norm 5 Hz | ALPINE 20 | 1000 | 5.97 | 5.80 | +0.06 | -0.3 .. +1.7 | 3/8 |
| varying_norm 5 Hz | ALPINE 20 | 10000 | 10.62 | 15.99 | +4.10 | -11.0 .. +17.0 | 3/8 |
| varying_norm 5 Hz | ALPINE 20 | 100000 | 13.06 | 29.77 | +19.32 | +7.4 .. +28.8 | 0/8 |
| varying_norm 5 Hz | ALPINE 20 | 1000000 | 13.69 | 29.80 | +15.19 | +5.6 .. +20.1 | 0/8 |
| varying_norm 5 Hz | ALPINE 30 | 1000 | 6.54 | 5.92 | +0.12 | -1.7 .. +0.8 | 2/8 |
| varying_norm 5 Hz | ALPINE 30 | 10000 | 10.78 | 17.50 | +3.01 | -11.3 .. +20.4 | 2/8 |
| varying_norm 5 Hz | ALPINE 30 | 100000 | 11.17 | 34.69 | +22.61 | +6.3 .. +33.5 | 0/8 |
| varying_norm 5 Hz | ALPINE 30 | 1000000 | 13.86 | 35.04 | +19.59 | +4.0 .. +22.5 | 0/8 |
| varying_norm 5 Hz | STRESS 25 | 1000 | 5.31 | 6.45 | +1.38 | -1.3 .. +3.1 | 1/8 |
| varying_norm 5 Hz | STRESS 25 | 10000 | 4.28 | 21.59 | +17.16 | +2.4 .. +20.0 | 0/8 |
| varying_norm 5 Hz | STRESS 25 | 100000 | 5.19 | 22.84 | +17.43 | -0.2 .. +21.7 | 1/8 |
| varying_norm 5 Hz | STRESS 25 | 1000000 | 6.05 | 8.48 | +2.57 | -0.8 .. +5.3 | 2/8 |
| varying_norm 5 Hz | STRESS 35 | 1000 | 5.31 | 7.55 | +1.44 | -0.2 .. +5.9 | 2/8 |
| varying_norm 5 Hz | STRESS 35 | 10000 | 4.78 | 19.41 | +13.92 | +1.2 .. +21.0 | 0/8 |
| varying_norm 5 Hz | STRESS 35 | 100000 | 5.22 | 23.38 | +18.19 | +5.7 .. +28.0 | 0/8 |
| varying_norm 5 Hz | STRESS 35 | 1000000 | 6.37 | 6.53 | +0.81 | -1.5 .. +10.6 | 1/8 |

## Groups (paired median per row, then over the rows, kbit/s)

| group | rows | min | median | max |
|---|---|---|---|---|
| static, long (100 kB, 1 MB) | 12 | -0.19 | +0.06 | +3.89 |
| static, short (1 B .. 10 kB) | 18 | +0.00 | +0.00 | +0.00 |
| time-varying, long (100 kB, 1 MB) | 32 | +0.81 | +24.67 | +49.91 |
| time-varying, short (1 B .. 10 kB) | 32 | -0.45 | +2.39 | +20.57 |

## Rows whose median went down (7)

- per attempt, ALPINE 20, 100000 B: -0.131 kbit/s (47.37 -> 43.99; range -4.40 .. +9.60)
- per attempt, AWGN 15, 1000000 B: -0.194 kbit/s (63.77 -> 63.56; range -0.39 .. +0.23)
- varying_norm 1 Hz, ALPINE 30, 1000 B: -0.002 kbit/s (9.56 -> 9.59; range -2.06 .. +1.99)
- varying_norm 2 Hz, ALPINE 20, 1000 B: -0.004 kbit/s (7.74 -> 7.43; range -2.86 .. +1.96)
- varying_norm 2 Hz, ALPINE 30, 1000 B: -0.002 kbit/s (7.76 -> 8.42; range -0.41 .. +1.99)
- varying_norm 3 Hz, ALPINE 20, 1000 B: -0.151 kbit/s (6.69 -> 6.68; range -2.12 .. +2.57)
- varying_norm 3 Hz, ALPINE 30, 1000 B: -0.450 kbit/s (6.10 -> 5.92; range -3.43 .. +4.05)
