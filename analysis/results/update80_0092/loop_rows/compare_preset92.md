<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0092 B: published table at scan 10 / 1024 with the preset 92 (hand-over 7.404 ms), delivered kbit/s, paired median per row over 8 seeds

## P1. published (preset 92) minus 0091 published (10/4096)

| group | rows | changed | min | median | max |
|---|---|---|---|---|---|
| auto, scan/block X, long (100 kB, 1 MB) | 12 | 12 | -0.17 | +1.09 | +2.57 |
| auto, scan/block X, short (1 B .. 10 kB) | 18 | 12 | +0.00 | +0.82 | +3.07 |
| fixed, scan/block X, long (100 kB, 1 MB) | 12 | 12 | -4.35 | +0.45 | +1.14 |
| fixed, scan/block X, short (1 B .. 10 kB) | 18 | 12 | -4.09 | +0.00 | +3.43 |

Rows whose median went down: 8 of 60 (below -0.005 kbit/s)

- STRESS / 35 / fixed / 100000 / X: -4.35 kbit/s (58.50 -> 48.31; seeds -24.5 .. +17.8)
- STRESS / 35 / fixed / 10000 / X: -4.09 kbit/s (28.59 -> 25.33; seeds -11.8 .. +2.1)
- STRESS / 25 / fixed / 100000 / X: -0.83 kbit/s (48.37 -> 46.30; seeds -15.6 .. +13.7)
- AWGN / 30 / fixed / 1000 / X: -0.78 kbit/s (5.69 -> 4.90; seeds -0.8 .. +0.2)
- ALPINE / 30 / fixed / 1000 / X: -0.78 kbit/s (5.69 -> 4.90; seeds -0.8 .. +0.2)
- STRESS / 35 / fixed / 1000 / X: -0.45 kbit/s (5.16 -> 4.89; seeds -1.7 .. +3.6)
- STRESS / 25 / fixed / 1000 / X: -0.32 kbit/s (5.47 -> 5.15; seeds -1.7 .. +0.8)
- STRESS / 25 / auto / 1000000 / X: -0.17 kbit/s (40.29 -> 40.61; seeds -1.5 .. +1.5)

Largest gains: ALPINE / 20 / fixed / 10000 / X +3.43 (30.0 -> 33.5); AWGN / 15 / auto / 10000 / X +3.07 (35.9 -> 40.0); STRESS / 25 / fixed / 10000 / X +2.58 (29.3 -> 31.8); ALPINE / 20 / auto / 100000 / X +2.57 (46.1 -> 46.4); AWGN / 15 / fixed / 1000 / X +2.54 (6.7 -> 9.3)

Lower rows against the seed scatter (seed range of the reference column):

- ALPINE / 30 / fixed / 1000: -0.784 kbit/s, paired seeds -0.79 .. +0.20, reference range 0.00; all seeds lower: no; drop larger than the reference range: YES
- AWGN / 30 / fixed / 1000: -0.784 kbit/s, paired seeds -0.79 .. +0.20, reference range 0.00; all seeds lower: no; drop larger than the reference range: YES
- STRESS / 25 / auto / 1000000: -0.174 kbit/s, paired seeds -1.54 .. +1.52, reference range 4.41; all seeds lower: no; drop larger than the reference range: no
- STRESS / 25 / fixed / 100000: -0.829 kbit/s, paired seeds -15.56 .. +13.71, reference range 13.58; all seeds lower: no; drop larger than the reference range: no
- STRESS / 25 / fixed / 1000: -0.317 kbit/s, paired seeds -1.67 .. +0.79, reference range 0.86; all seeds lower: no; drop larger than the reference range: no
- STRESS / 35 / fixed / 100000: -4.349 kbit/s, paired seeds -24.53 .. +17.85, reference range 21.85; all seeds lower: no; drop larger than the reference range: no
- STRESS / 35 / fixed / 10000: -4.093 kbit/s, paired seeds -11.83 .. +2.08, reference range 12.16; all seeds lower: no; drop larger than the reference range: no
- STRESS / 35 / fixed / 1000: -0.447 kbit/s, paired seeds -1.66 .. +3.58, reference range 4.37; all seeds lower: no; drop larger than the reference range: no

## P2. preset effect alone: preset 92 minus run a (preset 8.34 ms), both 10/1024

| group | rows | changed | min | median | max |
|---|---|---|---|---|---|
| auto, scan/block X, long (100 kB, 1 MB) | 12 | 0 | +0.00 | +0.00 | +0.00 |
| auto, scan/block X, short (1 B .. 10 kB) | 18 | 2 | -0.00 | +0.00 | +0.01 |
| fixed, scan/block X, long (100 kB, 1 MB) | 12 | 10 | -3.23 | -0.18 | +0.09 |
| fixed, scan/block X, short (1 B .. 10 kB) | 18 | 10 | -2.04 | -0.20 | +0.19 |

Rows whose median went down: 18 of 60 (below -0.005 kbit/s)

- STRESS / 35 / fixed / 100000 / X: -3.23 kbit/s (56.63 -> 48.31; seeds -12.8 .. +18.0)
- ALPINE / 30 / fixed / 10000 / X: -2.04 kbit/s (37.43 -> 35.40; seeds -17.3 .. +3.5)
- AWGN / 30 / fixed / 10000 / X: -2.04 kbit/s (37.55 -> 35.40; seeds -8.8 .. +0.4)
- STRESS / 35 / fixed / 10000 / X: -1.59 kbit/s (30.24 -> 25.33; seeds -14.2 .. +5.6)
- ALPINE / 20 / fixed / 1000 / X: -1.40 kbit/s (6.87 -> 5.47; seeds -4.6 .. +0.7)
- ALPINE / 30 / fixed / 1000 / X: -1.26 kbit/s (6.17 -> 4.90; seeds -3.4 .. +1.2)
- STRESS / 35 / fixed / 1000 / X: -0.84 kbit/s (5.30 -> 4.89; seeds -2.2 .. +0.6)
- AWGN / 30 / fixed / 100000 / X: -0.84 kbit/s (74.35 -> 73.52; seeds -3.1 .. +0.3)
- AWGN / 30 / fixed / 1000 / X: -0.83 kbit/s (5.73 -> 4.90; seeds -3.4 .. +0.6)
- ALPINE / 30 / fixed / 100000 / X: -0.77 kbit/s (69.44 -> 71.12; seeds -4.6 .. +5.5)
- STRESS / 25 / fixed / 1000 / X: -0.73 kbit/s (6.20 -> 5.15; seeds -2.3 .. +0.0)
- ALPINE / 20 / fixed / 10000 / X: -0.40 kbit/s (33.86 -> 33.46; seeds -5.2 .. +10.3)
- ALPINE / 30 / fixed / 1000000 / X: -0.38 kbit/s (77.27 -> 75.92; seeds -4.0 .. +1.1)
- ALPINE / 20 / fixed / 1000000 / X: -0.35 kbit/s (54.35 -> 53.77; seeds -0.7 .. +1.1)
- AWGN / 30 / fixed / 1000000 / X: -0.22 kbit/s (82.03 -> 81.91; seeds -0.7 .. +0.0)
- STRESS / 25 / fixed / 100000 / X: -0.13 kbit/s (48.78 -> 46.30; seeds -11.6 .. +10.6)
- STRESS / 25 / fixed / 1000000 / X: -0.04 kbit/s (50.41 -> 50.11; seeds -1.3 .. +1.0)
- STRESS / 35 / fixed / 1000000 / X: -0.04 kbit/s (61.00 -> 61.05; seeds -1.7 .. +1.8)

Largest gains: STRESS / 25 / fixed / 10000 / X +0.19 (33.3 -> 31.8); ALPINE / 20 / fixed / 100000 / X +0.09 (53.5 -> 53.5); STRESS / 35 / auto / 1000 / X +0.01 (9.1 -> 9.1); STRESS / 25 / auto / 1000 / X +0.01 (8.8 -> 9.0); STRESS / 25 / auto / 100000 / X +0.00 (39.0 -> 39.0)

Lower rows against the seed scatter (seed range of the reference column):

- ALPINE / 20 / fixed / 1000000: -0.347 kbit/s, paired seeds -0.73 .. +1.07, reference range 2.68; all seeds lower: no; drop larger than the reference range: no
- ALPINE / 20 / fixed / 10000: -0.396 kbit/s, paired seeds -5.19 .. +10.27, reference range 15.45; all seeds lower: no; drop larger than the reference range: no
- ALPINE / 20 / fixed / 1000: -1.404 kbit/s, paired seeds -4.56 .. +0.74, reference range 4.45; all seeds lower: no; drop larger than the reference range: no
- ALPINE / 30 / fixed / 1000000: -0.382 kbit/s, paired seeds -4.03 .. +1.14, reference range 3.83; all seeds lower: no; drop larger than the reference range: no
- ALPINE / 30 / fixed / 100000: -0.769 kbit/s, paired seeds -4.56 .. +5.48, reference range 9.71; all seeds lower: no; drop larger than the reference range: no
- ALPINE / 30 / fixed / 10000: -2.035 kbit/s, paired seeds -17.33 .. +3.52, reference range 11.73; all seeds lower: no; drop larger than the reference range: no
- ALPINE / 30 / fixed / 1000: -1.263 kbit/s, paired seeds -3.40 .. +1.16, reference range 3.70; all seeds lower: no; drop larger than the reference range: no
- AWGN / 30 / fixed / 1000000: -0.220 kbit/s, paired seeds -0.72 .. +0.04, reference range 0.52; all seeds lower: no; drop larger than the reference range: no
- AWGN / 30 / fixed / 100000: -0.839 kbit/s, paired seeds -3.12 .. +0.33, reference range 2.58; all seeds lower: no; drop larger than the reference range: no
- AWGN / 30 / fixed / 10000: -2.035 kbit/s, paired seeds -8.81 .. +0.36, reference range 7.06; all seeds lower: no; drop larger than the reference range: no
- AWGN / 30 / fixed / 1000: -0.831 kbit/s, paired seeds -3.40 .. +0.58, reference range 3.12; all seeds lower: no; drop larger than the reference range: no
- STRESS / 25 / fixed / 1000000: -0.040 kbit/s, paired seeds -1.31 .. +0.99, reference range 4.32; all seeds lower: no; drop larger than the reference range: no
- STRESS / 25 / fixed / 100000: -0.130 kbit/s, paired seeds -11.63 .. +10.55, reference range 14.86; all seeds lower: no; drop larger than the reference range: no
- STRESS / 25 / fixed / 1000: -0.733 kbit/s, paired seeds -2.30 .. +0.02, reference range 4.04; all seeds lower: no; drop larger than the reference range: no
- STRESS / 35 / fixed / 1000000: -0.038 kbit/s, paired seeds -1.73 .. +1.83, reference range 5.11; all seeds lower: no; drop larger than the reference range: no
- STRESS / 35 / fixed / 100000: -3.228 kbit/s, paired seeds -12.85 .. +18.01, reference range 20.37; all seeds lower: no; drop larger than the reference range: no
- STRESS / 35 / fixed / 10000: -1.586 kbit/s, paired seeds -14.25 .. +5.60, reference range 23.64; all seeds lower: no; drop larger than the reference range: no
- STRESS / 35 / fixed / 1000: -0.842 kbit/s, paired seeds -2.16 .. +0.64, reference range 2.87; all seeds lower: no; drop larger than the reference range: no

## Published auto rows: median of 8 seeds [min .. max over seeds], delivered kbit/s

| scenario | Es/N0 | size B | 0091 10/4096 | preset 92 (published) | minus 0091 | run a (8.34 ms) | minus run a |
|---|---|---|---|---|---|---|---|
| ALPINE | 30 | 1000 | 9.60 [7.4 .. 9.6] | 10.65 [8.2 .. 10.6] | +1.05 | 10.65 [8.2 .. 10.6] | +0.00 |
| ALPINE | 30 | 10000 | 50.07 [34.7 .. 50.1] | 52.30 [36.0 .. 52.3] | +2.23 | 52.30 [36.0 .. 52.3] | +0.00 |
| ALPINE | 30 | 100000 | 76.99 [65.2 .. 82.6] | 78.57 [69.8 .. 84.4] | +1.69 | 78.57 [69.8 .. 84.4] | +0.00 |
| ALPINE | 30 | 1000000 | 80.41 [75.7 .. 83.4] | 81.81 [75.3 .. 85.0] | +0.83 | 81.81 [75.3 .. 85.0] | +0.00 |
| AWGN | 30 | 1000 | 9.60 [9.6 .. 9.6] | 10.65 [10.6 .. 10.6] | +1.05 | 10.65 [10.6 .. 10.6] | +0.00 |
| AWGN | 30 | 10000 | 50.07 [50.1 .. 50.1] | 52.30 [52.3 .. 52.3] | +2.23 | 52.30 [52.3 .. 52.3] | +0.00 |
| AWGN | 30 | 100000 | 82.64 [82.6 .. 82.6] | 84.27 [84.1 .. 84.4] | +1.63 | 84.27 [84.1 .. 84.4] | +0.00 |
| AWGN | 30 | 1000000 | 87.78 [87.8 .. 87.8] | 89.01 [88.3 .. 89.2] | +1.22 | 89.01 [88.3 .. 89.2] | +0.00 |
| STRESS | 25 | 1000 | 8.05 [6.0 .. 9.6] | 8.99 [6.6 .. 10.6] | +0.81 | 8.77 [6.6 .. 10.6] | +0.01 |
| STRESS | 25 | 10000 | 33.54 [24.1 .. 46.3] | 34.86 [23.5 .. 52.3] | +1.20 | 34.86 [23.5 .. 52.3] | +0.00 |
| STRESS | 25 | 100000 | 39.25 [28.1 .. 58.5] | 39.01 [28.7 .. 56.3] | +0.36 | 39.01 [28.6 .. 56.3] | +0.00 |
| STRESS | 25 | 1000000 | 40.29 [38.1 .. 42.5] | 40.61 [37.6 .. 43.2] | -0.17 | 40.61 [37.6 .. 43.2] | +0.00 |
