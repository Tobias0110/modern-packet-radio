<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0093 V: published loop rows, 0093 minus 0092 (preset 92), delivered kbit/s, paired median per row over 8 seeds

## 0093 (A + E) minus 0092 preset 92, both 10/1024

| group | rows | changed | min | median | max |
|---|---|---|---|---|---|
| auto, scan/block X, long (100 kB, 1 MB) | 12 | 0 | -0.00 | +0.00 | +0.00 |
| auto, scan/block X, short (1 B .. 10 kB) | 18 | 0 | +0.00 | +0.00 | +0.00 |
| fixed, scan/block X, long (100 kB, 1 MB) | 12 | 1 | -0.10 | +0.00 | +0.00 |
| fixed, scan/block X, short (1 B .. 10 kB) | 18 | 0 | +0.00 | +0.00 | +0.00 |

Rows whose median went down: 1 of 60 (below -0.005 kbit/s)

- STRESS / 35 / fixed / 1000000 / X: -0.10 kbit/s (61.05 -> 60.93; seeds -0.6 .. +0.0)

Largest gains: AWGN / 15 / auto / 1 / X +0.00 (0.0 -> 0.0); AWGN / 15 / auto / 1000 / X +0.00 (9.8 -> 9.8); AWGN / 15 / auto / 10000 / X +0.00 (40.0 -> 40.0); AWGN / 15 / auto / 100000 / X +0.00 (60.0 -> 60.1); AWGN / 15 / fixed / 1 / X +0.00 (0.0 -> 0.0)

Rows with a median change (seed range of the 0092 column for scale):

- STRESS / 35 / fixed / 1000000: -0.099 kbit/s, paired seeds -0.59 .. +0.00, 0092 range 3.87; beyond the range: no

All 60 rows: min -0.099, median +0.000, max +0.000

## Published auto rows: median of 8 seeds [min .. max], delivered kbit/s

| scenario | Es/N0 | size B | 0092 | 0093 | change |
|---|---|---|---|---|---|
| ALPINE | 30 | 1000 | 10.65 [8.2 .. 10.6] | 10.65 [8.2 .. 10.6] | +0.00 |
| ALPINE | 30 | 10000 | 52.30 [36.0 .. 52.3] | 52.30 [36.0 .. 52.3] | +0.00 |
| ALPINE | 30 | 100000 | 78.57 [69.8 .. 84.4] | 78.57 [69.8 .. 84.4] | +0.00 |
| ALPINE | 30 | 1000000 | 81.81 [75.3 .. 85.0] | 81.81 [75.3 .. 85.0] | +0.00 |
| AWGN | 30 | 1000 | 10.65 [10.6 .. 10.6] | 10.65 [10.6 .. 10.6] | +0.00 |
| AWGN | 30 | 10000 | 52.30 [52.3 .. 52.3] | 52.30 [52.3 .. 52.3] | +0.00 |
| AWGN | 30 | 100000 | 84.27 [84.1 .. 84.4] | 84.27 [84.1 .. 84.4] | +0.00 |
| AWGN | 30 | 1000000 | 89.01 [88.3 .. 89.2] | 89.01 [88.3 .. 89.2] | +0.00 |
| STRESS | 25 | 1000 | 8.99 [6.6 .. 10.6] | 8.99 [6.7 .. 10.6] | +0.00 |
| STRESS | 25 | 10000 | 34.86 [23.5 .. 52.3] | 34.86 [24.6 .. 52.3] | +0.00 |
| STRESS | 25 | 100000 | 39.01 [28.7 .. 56.3] | 39.01 [28.7 .. 56.3] | +0.00 |
| STRESS | 25 | 1000000 | 40.61 [37.6 .. 43.2] | 40.66 [37.6 .. 43.2] | +0.00 |
