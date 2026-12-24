<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0092: loop rows at scan 10 / 1024, delivered kbit/s, paired median per row over 8 seeds

## A. product (MODEM_DC=1, 10/1024) minus 0091 published (10/4096)

| group | rows | changed | min | median | max |
|---|---|---|---|---|---|
| auto, scan/block X, long (100 kB, 1 MB) | 12 | 12 | -0.17 | +1.09 | +2.57 |
| auto, scan/block X, short (1 B .. 10 kB) | 18 | 12 | +0.00 | +0.82 | +3.07 |
| fixed, scan/block X, long (100 kB, 1 MB) | 12 | 12 | -1.67 | +0.63 | +2.54 |
| fixed, scan/block X, short (1 B .. 10 kB) | 18 | 12 | +0.00 | +0.47 | +4.48 |

Rows whose median went down: 3 of 60 (below -0.005 kbit/s)

- STRESS / 25 / fixed / 100000 / X: -1.67 kbit/s (48.37 -> 48.78; seeds -14.0 .. +13.7)
- STRESS / 35 / fixed / 100000 / X: -0.27 kbit/s (58.50 -> 56.63; seeds -12.5 .. +4.5)
- STRESS / 25 / auto / 1000000 / X: -0.17 kbit/s (40.29 -> 40.61; seeds -1.5 .. +1.5)

Largest gains: STRESS / 25 / fixed / 10000 / X +4.48 (29.3 -> 33.3); ALPINE / 20 / fixed / 10000 / X +4.41 (30.0 -> 33.9); AWGN / 15 / auto / 10000 / X +3.07 (35.9 -> 40.0); ALPINE / 20 / auto / 100000 / X +2.57 (46.1 -> 46.4); AWGN / 15 / fixed / 1000 / X +2.54 (6.7 -> 9.3)

Rows whose median went down against the seed scatter (seed range of the reference column; 'all seeds lower' = max paired difference < 0):

- STRESS / 25 / auto / 1000000: -0.174 kbit/s, paired seeds -1.54 .. +1.52, reference seed range 4.41; all seeds lower: no; drop larger than the reference range: no
- STRESS / 25 / fixed / 100000: -1.666 kbit/s, paired seeds -13.96 .. +13.71, reference seed range 13.58; all seeds lower: no; drop larger than the reference range: no
- STRESS / 35 / fixed / 100000: -0.268 kbit/s, paired seeds -12.51 .. +4.53, reference seed range 21.85; all seeds lower: no; drop larger than the reference range: no

## B. DC removal effect: MODEM_DC=1 minus MODEM_DC=0 (both 10/1024)

| group | rows | changed | min | median | max |
|---|---|---|---|---|---|
| auto, scan/block X, long (100 kB, 1 MB) | 12 | 1 | -0.14 | +0.00 | +0.00 |
| auto, scan/block X, short (1 B .. 10 kB) | 18 | 1 | -0.13 | +0.00 | +0.00 |
| fixed, scan/block X, long (100 kB, 1 MB) | 12 | 0 | -0.00 | +0.00 | +0.00 |
| fixed, scan/block X, short (1 B .. 10 kB) | 18 | 0 | +0.00 | +0.00 | +0.00 |

Rows whose median went down: 2 of 60 (below -0.005 kbit/s)

- ALPINE / 20 / auto / 1000000 / X: -0.14 kbit/s (44.59 -> 44.99; seeds -2.7 .. +2.0)
- AWGN / 15 / auto / 1000 / X: -0.13 kbit/s (10.08 -> 9.83; seeds -0.3 .. +0.0)

Largest gains: AWGN / 15 / auto / 1 / X +0.00 (0.0 -> 0.0); AWGN / 15 / auto / 10000 / X +0.00 (40.0 -> 40.0); AWGN / 15 / fixed / 1 / X +0.00 (0.0 -> 0.0); AWGN / 15 / fixed / 1000 / X +0.00 (9.3 -> 9.3); AWGN / 15 / fixed / 10000 / X +0.00 (25.9 -> 25.9)

Rows whose median went down against the seed scatter (seed range of the reference column; 'all seeds lower' = max paired difference < 0):

- ALPINE / 20 / auto / 1000000: -0.140 kbit/s, paired seeds -2.65 .. +2.01, reference seed range 7.92; all seeds lower: no; drop larger than the reference range: no
- AWGN / 15 / auto / 1000: -0.128 kbit/s, paired seeds -0.25 .. +0.00, reference seed range 0.26; all seeds lower: no; drop larger than the reference range: no

## Published rows (policy auto): median of 8 seeds, delivered kbit/s [min .. max over seeds]

| scenario | Es/N0 | size B | 0091 10/4096 | a: 10/1024, DC on | a - 0091 | b: 10/1024, DC off | a - b |
|---|---|---|---|---|---|---|---|
| ALPINE | 30 | 1000 | 9.60 [7.4 .. 9.6] | 10.65 [8.2 .. 10.6] | +1.05 | 10.65 [8.2 .. 10.6] | +0.00 |
| ALPINE | 30 | 10000 | 50.07 [34.7 .. 50.1] | 52.30 [36.0 .. 52.3] | +2.23 | 52.30 [36.0 .. 52.3] | +0.00 |
| ALPINE | 30 | 100000 | 76.99 [65.2 .. 82.6] | 78.57 [69.8 .. 84.4] | +1.69 | 78.57 [69.8 .. 84.4] | +0.00 |
| ALPINE | 30 | 1000000 | 80.41 [75.7 .. 83.4] | 81.81 [75.3 .. 85.0] | +0.83 | 81.81 [75.3 .. 85.0] | +0.00 |
| AWGN | 30 | 1000 | 9.60 [9.6 .. 9.6] | 10.65 [10.6 .. 10.6] | +1.05 | 10.65 [10.6 .. 10.6] | +0.00 |
| AWGN | 30 | 10000 | 50.07 [50.1 .. 50.1] | 52.30 [52.3 .. 52.3] | +2.23 | 52.30 [52.3 .. 52.3] | +0.00 |
| AWGN | 30 | 100000 | 82.64 [82.6 .. 82.6] | 84.27 [84.1 .. 84.4] | +1.63 | 84.27 [84.1 .. 84.4] | +0.00 |
| AWGN | 30 | 1000000 | 87.78 [87.8 .. 87.8] | 89.01 [88.3 .. 89.2] | +1.22 | 89.01 [88.3 .. 89.2] | +0.00 |
| STRESS | 25 | 1000 | 8.05 [6.0 .. 9.6] | 8.77 [6.6 .. 10.6] | +0.70 | 8.77 [6.7 .. 10.6] | +0.00 |
| STRESS | 25 | 10000 | 33.54 [24.1 .. 46.3] | 34.86 [23.5 .. 52.3] | +1.18 | 34.86 [24.6 .. 52.3] | +0.00 |
| STRESS | 25 | 100000 | 39.25 [28.1 .. 58.5] | 39.01 [28.6 .. 56.3] | +0.36 | 39.08 [28.6 .. 57.4] | +0.00 |
| STRESS | 25 | 1000000 | 40.29 [38.1 .. 42.5] | 40.61 [37.6 .. 43.2] | -0.17 | 40.57 [39.0 .. 43.2] | +0.00 |
