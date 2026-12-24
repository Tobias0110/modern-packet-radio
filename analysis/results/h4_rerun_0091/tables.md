<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0091 H.4: published table, new minus old (delivered kbit/s, paired median per row over 8 seeds)

old = `harness_fix_0091/table_hat150` (old preset, old server, V3b off, decode `pi`); new = updated pi4_hat150, V3b ON, decode `pi_v3b`; preset only = updated pi4_hat150, V3b OFF, decode `pi` (same server binary as new).

## A. total: new (V3b on, pi_v3b) minus old

| group | rows | changed | min | median | max |
|---|---|---|---|---|---|
| auto, scan/block 10/1024, long (100 kB, 1 MB) | 12 | 12 | -0.34 | +0.01 | +3.75 |
| auto, scan/block 10/1024, short (1 B .. 10 kB) | 18 | 12 | -0.00 | +0.32 | +1.16 |
| auto, scan/block 100/4096, long (100 kB, 1 MB) | 12 | 11 | -2.71 | +2.33 | +4.25 |
| auto, scan/block 100/4096, short (1 B .. 10 kB) | 18 | 12 | -5.20 | -0.00 | +5.03 |
| fixed, scan/block 100/4096, long (100 kB, 1 MB) | 12 | 12 | -3.90 | +0.32 | +6.48 |
| fixed, scan/block 100/4096, short (1 B .. 10 kB) | 18 | 12 | -0.93 | +0.39 | +9.95 |

Rows whose median went down: 22 of 90 (below -0.005 kbit/s)

- AWGN / 30 / auto / 10000 / 100/4096: -5.20 kbit/s (36.38 -> 31.18; seeds -5.2 .. -5.2)
- ALPINE / 30 / auto / 10000 / 100/4096: -5.20 kbit/s (36.38 -> 31.18; seeds -31.0 .. +5.0)
- STRESS / 35 / fixed / 100000 / 100/4096: -3.90 kbit/s (49.95 -> 43.84; seeds -30.7 .. +11.9)
- AWGN / 15 / auto / 100000 / 100/4096: -2.71 kbit/s (53.24 -> 50.99; seeds -5.1 .. +14.2)
- AWGN / 30 / auto / 1000 / 100/4096: -2.51 kbit/s (6.16 -> 3.66; seeds -2.5 .. -2.5)
- ALPINE / 30 / auto / 1000 / 100/4096: -2.51 kbit/s (6.16 -> 3.66; seeds -5.2 .. -1.3)
- AWGN / 15 / auto / 10000 / 100/4096: -2.43 kbit/s (26.73 -> 24.30; seeds -5.4 .. -1.5)
- ALPINE / 20 / auto / 10000 / 100/4096: -2.19 kbit/s (32.99 -> 32.00; seeds -13.5 .. +9.7)
- STRESS / 35 / auto / 1000 / 100/4096: -1.61 kbit/s (5.00 -> 3.66; seeds -3.0 .. +1.7)
- ALPINE / 20 / auto / 1000 / 100/4096: -1.37 kbit/s (5.84 -> 3.93; seeds -4.9 .. +0.4)
- ALPINE / 20 / fixed / 100000 / 100/4096: -1.13 kbit/s (49.03 -> 45.28; seeds -30.1 .. +10.9)
- STRESS / 25 / auto / 100000 / 100/4096: -0.93 kbit/s (35.39 -> 35.64; seeds -12.5 .. +26.8)
- STRESS / 25 / fixed / 10000 / 100/4096: -0.93 kbit/s (24.29 -> 24.06; seeds -24.3 .. +11.2)
- AWGN / 15 / fixed / 1000 / 100/4096: -0.78 kbit/s (4.29 -> 3.51; seeds -0.8 .. -0.8)
- ALPINE / 20 / auto / 100000 / 10/1024: -0.34 kbit/s (45.27 -> 48.61; seeds -5.6 .. +6.8)
- STRESS / 35 / fixed / 1000000 / 100/4096: -0.31 kbit/s (54.09 -> 54.54; seeds -13.2 .. +7.3)
- AWGN / 15 / auto / 1000000 / 10/1024: -0.26 kbit/s (64.20 -> 63.80; seeds -0.6 .. +0.1)
- AWGN / 15 / fixed / 100000 / 100/4096: -0.21 kbit/s (29.97 -> 29.76; seeds -0.2 .. -0.2)
- AWGN / 30 / auto / 1000000 / 10/1024: -0.19 kbit/s (89.11 -> 89.01; seeds -0.8 .. +0.3)
- AWGN / 15 / auto / 100000 / 10/1024: -0.14 kbit/s (60.21 -> 60.06; seeds -1.8 .. +0.8)
- ALPINE / 20 / auto / 1000000 / 10/1024: -0.12 kbit/s (43.72 -> 44.59; seeds -1.7 .. +4.0)
- ALPINE / 30 / auto / 1000000 / 10/1024: -0.11 kbit/s (81.46 -> 81.81; seeds -1.9 .. +1.0)

Largest gains: AWGN / 30 / fixed / 10000 / 100/4096 +9.95 (23.5 -> 33.5); ALPINE / 30 / fixed / 10000 / 100/4096 +9.56 (23.9 -> 33.5); AWGN / 30 / fixed / 100000 / 100/4096 +6.48 (63.7 -> 70.2); ALPINE / 30 / fixed / 100000 / 100/4096 +5.08 (59.2 -> 62.9); STRESS / 35 / auto / 10000 / 100/4096 +5.03 (26.2 -> 31.2)

## B. preset + server only: V3b off, pi, minus old

| group | rows | changed | min | median | max |
|---|---|---|---|---|---|
| auto, scan/block 10/1024, long (100 kB, 1 MB) | 12 | 12 | -0.67 | +0.63 | +1.29 |
| auto, scan/block 10/1024, short (1 B .. 10 kB) | 18 | 12 | -0.00 | +0.32 | +1.38 |
| auto, scan/block 100/4096, long (100 kB, 1 MB) | 12 | 12 | -3.31 | +0.16 | +4.92 |
| auto, scan/block 100/4096, short (1 B .. 10 kB) | 18 | 12 | -4.16 | -0.01 | +3.81 |
| fixed, scan/block 100/4096, long (100 kB, 1 MB) | 12 | 12 | -6.78 | +0.17 | +6.48 |
| fixed, scan/block 100/4096, short (1 B .. 10 kB) | 18 | 12 | -0.78 | +0.50 | +9.94 |

Rows whose median went down: 25 of 90 (below -0.005 kbit/s)

- STRESS / 35 / fixed / 100000 / 100/4096: -6.78 kbit/s (49.95 -> 42.15; seeds -36.2 .. +11.9)
- ALPINE / 30 / auto / 10000 / 100/4096: -4.16 kbit/s (36.38 -> 32.22; seeds -31.0 .. +10.2)
- STRESS / 35 / auto / 100000 / 100/4096: -3.31 kbit/s (43.20 -> 41.13; seeds -28.6 .. +30.7)
- AWGN / 15 / auto / 100000 / 100/4096: -3.28 kbit/s (53.24 -> 50.41; seeds -4.4 .. +12.7)
- STRESS / 25 / auto / 100000 / 100/4096: -3.02 kbit/s (35.39 -> 32.51; seeds -13.4 .. +24.5)
- AWGN / 30 / auto / 10000 / 100/4096: -2.60 kbit/s (36.38 -> 33.78; seeds -5.2 .. +1.9)
- ALPINE / 20 / auto / 10000 / 100/4096: -2.60 kbit/s (32.99 -> 28.62; seeds -13.5 .. +3.1)
- AWGN / 30 / auto / 1000 / 100/4096: -2.51 kbit/s (6.16 -> 3.66; seeds -2.5 .. -2.5)
- ALPINE / 30 / auto / 1000 / 100/4096: -2.51 kbit/s (6.16 -> 3.66; seeds -5.2 .. -1.3)
- AWGN / 15 / auto / 10000 / 100/4096: -2.44 kbit/s (26.73 -> 24.30; seeds -5.4 .. -1.5)
- STRESS / 25 / auto / 1000000 / 100/4096: -2.03 kbit/s (37.98 -> 36.87; seeds -5.2 .. +4.8)
- STRESS / 35 / auto / 1000 / 100/4096: -1.61 kbit/s (5.00 -> 3.66; seeds -3.0 .. +1.7)
- STRESS / 25 / fixed / 100000 / 100/4096: -1.60 kbit/s (43.62 -> 38.98; seeds -30.3 .. +6.2)
- ALPINE / 20 / auto / 1000 / 100/4096: -1.37 kbit/s (5.84 -> 3.92; seeds -5.0 .. +0.4)
- ALPINE / 20 / fixed / 100000 / 100/4096: -1.30 kbit/s (49.03 -> 46.07; seeds -30.1 .. +10.9)
- STRESS / 35 / fixed / 1000000 / 100/4096: -0.86 kbit/s (54.09 -> 53.28; seeds -4.7 .. +3.3)
- AWGN / 15 / fixed / 1000 / 100/4096: -0.78 kbit/s (4.29 -> 3.51; seeds -0.8 .. -0.8)
- ALPINE / 20 / auto / 1000000 / 100/4096: -0.69 kbit/s (41.84 -> 41.97; seeds -3.8 .. +6.9)
- ALPINE / 20 / auto / 100000 / 10/1024: -0.67 kbit/s (45.27 -> 44.44; seeds -12.5 .. +3.1)
- ALPINE / 30 / auto / 1000000 / 100/4096: -0.58 kbit/s (71.40 -> 69.90; seeds -5.4 .. +9.7)
- STRESS / 25 / auto / 1000000 / 10/1024: -0.36 kbit/s (40.32 -> 39.68; seeds -1.9 .. +2.4)
- AWGN / 15 / fixed / 100000 / 100/4096: -0.21 kbit/s (29.97 -> 29.76; seeds -0.2 .. -0.2)
- STRESS / 35 / fixed / 1000 / 100/4096: -0.03 kbit/s (3.90 -> 3.73; seeds -4.7 .. +2.4)
- STRESS / 25 / auto / 1000 / 100/4096: -0.02 kbit/s (4.11 -> 3.65; seeds -4.0 .. +2.6)
- AWGN / 15 / fixed / 1000000 / 100/4096: -0.02 kbit/s (31.38 -> 31.36; seeds -0.5 .. +0.0)

Largest gains: AWGN / 30 / fixed / 10000 / 100/4096 +9.94 (23.5 -> 33.5); ALPINE / 30 / fixed / 10000 / 100/4096 +9.55 (23.9 -> 33.5); AWGN / 30 / fixed / 100000 / 100/4096 +6.48 (63.7 -> 70.2); ALPINE / 30 / fixed / 100000 / 100/4096 +5.08 (59.2 -> 62.9); AWGN / 15 / auto / 1000000 / 100/4096 +4.92 (56.2 -> 60.9)

## C. V3b effect: new (V3b on, pi_v3b) minus V3b off

| group | rows | changed | min | median | max |
|---|---|---|---|---|---|
| auto, scan/block 10/1024, long (100 kB, 1 MB) | 12 | 12 | -1.24 | -0.48 | +3.35 |
| auto, scan/block 10/1024, short (1 B .. 10 kB) | 18 | 10 | -0.36 | +0.00 | +0.53 |
| auto, scan/block 100/4096, long (100 kB, 1 MB) | 12 | 11 | -1.47 | +0.52 | +2.26 |
| auto, scan/block 100/4096, short (1 B .. 10 kB) | 18 | 4 | -2.60 | +0.00 | +0.29 |
| fixed, scan/block 100/4096, long (100 kB, 1 MB) | 12 | 6 | +0.00 | +0.05 | +1.35 |
| fixed, scan/block 100/4096, short (1 B .. 10 kB) | 18 | 3 | +0.00 | +0.00 | +0.01 |

Rows whose median went down: 15 of 90 (below -0.005 kbit/s)

- AWGN / 30 / auto / 10000 / 100/4096: -2.60 kbit/s (33.78 -> 31.18; seeds -7.1 .. +0.0)
- AWGN / 30 / auto / 1000000 / 100/4096: -1.47 kbit/s (82.20 -> 81.00; seeds -3.1 .. -0.9)
- AWGN / 30 / auto / 1000000 / 10/1024: -1.24 kbit/s (90.24 -> 89.01; seeds -1.9 .. -1.2)
- AWGN / 30 / auto / 100000 / 10/1024: -1.10 kbit/s (85.47 -> 84.27; seeds -1.3 .. -1.0)
- ALPINE / 30 / auto / 100000 / 10/1024: -1.08 kbit/s (79.63 -> 78.57; seeds -1.2 .. -0.2)
- AWGN / 15 / auto / 1000000 / 10/1024: -0.88 kbit/s (64.73 -> 63.80; seeds -1.1 .. -0.6)
- ALPINE / 30 / auto / 1000000 / 10/1024: -0.82 kbit/s (82.80 -> 81.81; seeds -2.4 .. -0.3)
- AWGN / 15 / auto / 1000000 / 100/4096: -0.64 kbit/s (60.87 -> 60.26; seeds -1.1 .. -0.0)
- AWGN / 15 / auto / 100000 / 10/1024: -0.50 kbit/s (60.74 -> 60.06; seeds -2.3 .. +0.2)
- ALPINE / 20 / auto / 1000000 / 10/1024: -0.45 kbit/s (45.72 -> 44.59; seeds -2.8 .. +0.6)
- STRESS / 25 / auto / 100000 / 10/1024: -0.39 kbit/s (43.44 -> 39.08; seeds -9.1 .. +1.2)
- ALPINE / 20 / auto / 10000 / 10/1024: -0.36 kbit/s (41.45 -> 42.68; seeds -10.8 .. +9.3)
- STRESS / 35 / auto / 10000 / 10/1024: -0.22 kbit/s (42.58 -> 42.36; seeds -0.3 .. +0.0)
- AWGN / 30 / auto / 10000 / 10/1024: -0.22 kbit/s (52.52 -> 52.30; seeds -0.2 .. -0.2)
- ALPINE / 30 / auto / 10000 / 10/1024: -0.22 kbit/s (52.52 -> 52.30; seeds -0.3 .. -0.2)

Largest gains: STRESS / 35 / auto / 1000000 / 10/1024 +3.35 (47.6 -> 51.1); STRESS / 35 / auto / 100000 / 10/1024 +2.71 (47.3 -> 49.7); STRESS / 35 / auto / 100000 / 100/4096 +2.26 (41.1 -> 45.7); STRESS / 35 / auto / 1000000 / 100/4096 +2.11 (44.9 -> 46.6); ALPINE / 30 / auto / 1000000 / 100/4096 +1.49 (69.9 -> 72.6)

## Published rows (auto, 100/4096)

| scenario | Es/N0 | size B | old | new (V3b on) | diff | preset only |
|---|---|---|---|---|---|---|
| ALPINE | 20 | 1 | 0.01 | 0.00 | -0.00 | -0.00 |
| ALPINE | 20 | 1000 | 5.84 | 3.93 | -1.37 | -1.37 |
| ALPINE | 20 | 10000 | 32.99 | 32.00 | -2.19 | -2.60 |
| ALPINE | 20 | 100000 | 45.92 | 40.93 | +0.90 | +3.00 |
| ALPINE | 20 | 1000000 | 41.84 | 41.64 | +0.10 | -0.69 |
| ALPINE | 30 | 1 | 0.01 | 0.00 | -0.00 | -0.00 |
| ALPINE | 30 | 1000 | 6.16 | 3.66 | -2.51 | -2.51 |
| ALPINE | 30 | 10000 | 36.38 | 31.18 | -5.20 | -4.16 |
| ALPINE | 30 | 100000 | 65.84 | 68.69 | +3.26 | +2.50 |
| ALPINE | 30 | 1000000 | 71.40 | 72.60 | +2.91 | -0.58 |
| AWGN | 15 | 1 | 0.01 | 0.00 | -0.00 | -0.00 |
| AWGN | 15 | 1000 | 5.13 | 5.37 | +0.24 | +0.24 |
| AWGN | 15 | 10000 | 26.73 | 24.30 | -2.43 | -2.44 |
| AWGN | 15 | 100000 | 53.24 | 50.99 | -2.71 | -3.28 |
| AWGN | 15 | 1000000 | 56.18 | 60.26 | +4.25 | +4.92 |
| AWGN | 30 | 1 | 0.01 | 0.00 | -0.00 | -0.00 |
| AWGN | 30 | 1000 | 6.16 | 3.66 | -2.51 | -2.51 |
| AWGN | 30 | 10000 | 36.38 | 31.18 | -5.20 | -2.60 |
| AWGN | 30 | 100000 | 70.42 | 74.07 | +3.65 | +3.42 |
| AWGN | 30 | 1000000 | 77.68 | 81.00 | +3.32 | +4.52 |
| STRESS | 25 | 1 | 0.01 | 0.00 | -0.00 | -0.00 |
| STRESS | 25 | 1000 | 4.11 | 3.66 | +0.19 | -0.02 |
| STRESS | 25 | 10000 | 24.89 | 26.86 | +4.20 | +3.81 |
| STRESS | 25 | 100000 | 35.39 | 35.64 | -0.93 | -3.02 |
| STRESS | 25 | 1000000 | 37.98 | 36.97 | -0.00 | -2.03 |
| STRESS | 35 | 1 | 0.01 | 0.00 | -0.00 | -0.00 |
| STRESS | 35 | 1000 | 5.00 | 3.66 | -1.61 | -1.61 |
| STRESS | 35 | 10000 | 26.15 | 31.18 | +5.03 | +2.88 |
| STRESS | 35 | 100000 | 43.20 | 45.72 | +2.15 | -3.31 |
| STRESS | 35 | 1000000 | 44.31 | 46.61 | +2.52 | +0.90 |

## V.5 acceptance rows: V3b ON (pi_v3b) minus OFF (pi), against the V.5 numbers (both pi)

| group | rows | min | median | max | V.5 min | V.5 median | V.5 max |
|---|---|---|---|---|---|---|---|
| static, long (100 kB, 1 MB) | 12 | -1.01 | +0.10 | +3.44 | -0.19 | +0.06 | +3.89 |
| static, short (1 B .. 10 kB) | 18 | -0.56 | +0.00 | +0.02 | +0.00 | +0.00 | +0.00 |
| time-varying, long (100 kB, 1 MB) | 32 | +2.43 | +24.51 | +51.69 | +0.81 | +24.67 | +49.91 |
| time-varying, short (1 B .. 10 kB) | 32 | -0.20 | +1.66 | +21.51 | -0.45 | +2.39 | +20.57 |

| set | rows | median new | range new | median V.5 | range V.5 |
|---|---|---|---|---|---|
| time-varying 1 MB, all (ALPINE 20/30, STRESS 25/35) | 16 | +23.39 | +2.43 .. +49.35 | +22.98 | +0.81 .. +49.91 |
| time-varying 1 MB, acceptance rows (ALPINE 20, STRESS 25) | 8 | +20.71 | +2.43 .. +26.93 | +22.97 | +2.57 .. +27.35 |

| row (time-varying 1 MB acceptance) | OFF new | ON new | diff new | diff V.5 |
|---|---|---|---|---|
| varying_norm 1 Hz ALPINE 20 | 14.53 | 41.85 | +26.01 | +27.35 |
| varying_norm 1 Hz STRESS 25 | 7.21 | 34.43 | +26.93 | +26.58 |
| varying_norm 2 Hz ALPINE 20 | 12.75 | 36.37 | +22.66 | +24.17 |
| varying_norm 2 Hz STRESS 25 | 6.57 | 31.31 | +24.63 | +22.89 |
| varying_norm 3 Hz ALPINE 20 | 14.30 | 33.71 | +18.75 | +19.87 |
| varying_norm 3 Hz STRESS 25 | 6.32 | 22.39 | +16.18 | +23.05 |
| varying_norm 5 Hz ALPINE 20 | 13.88 | 30.37 | +16.08 | +15.19 |
| varying_norm 5 Hz STRESS 25 | 5.96 | 8.36 | +2.43 | +2.57 |

Rows whose V3b ON-minus-OFF median went down (new run): 10 of 94

- per attempt, ALPINE 20, 10000 B: -0.558 kbit/s (39.40 -> 38.39)
- per attempt, ALPINE 20, 100000 B: -1.013 kbit/s (47.37 -> 46.13)
- per attempt, ALPINE 30, 100000 B: -0.084 kbit/s (76.99 -> 76.99)
- per attempt, AWGN 15, 100000 B: -0.538 kbit/s (59.72 -> 59.42)
- per attempt, AWGN 15, 1000000 B: -0.837 kbit/s (63.77 -> 62.92)
- per attempt, AWGN 30, 1000000 B: -0.026 kbit/s (87.83 -> 87.78)
- varying_norm 2 Hz, ALPINE 20, 1000 B: -0.000 kbit/s (7.83 -> 7.52)
- varying_norm 3 Hz, ALPINE 20, 1000 B: -0.151 kbit/s (6.69 -> 6.75)
- varying_norm 3 Hz, ALPINE 30, 1000 B: -0.204 kbit/s (6.10 -> 5.93)
- varying_norm 5 Hz, ALPINE 20, 1000 B: -0.003 kbit/s (5.97 -> 5.80)

ON rows, new (decode pi_v3b) minus V.5 (decode pi), paired by row median (the same seeds; OFF rows are the same decode as V.5):

- 94 rows: median +0.00, min -12.44, max +5.22 kbit/s; rows with a lower ON: 41
- OFF rows, new (updated preset) minus V.5: median +0.00, min -1.11, max +0.92
