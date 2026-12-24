<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Change per row against analysis/results/loop_0089_g5/table.json (kbit/s)

Median over the seeds before and now, the paired median of the per-seed differences (new minus old; same seeds and channel draws) and the number of seeds with a lower value.

| scenario | Es/N0 dB | policy | size B | before | now | paired diff | seeds lower |
|---|---|---|---|---|---|---|---|
| ALPINE | 20 | auto | 1 | 0.01 | 0.01 | +0.00 | 0 / 8 |
| ALPINE | 20 | auto | 1000 | 6.16 | 5.84 | +0.00 | 1 / 8 |
| ALPINE | 20 | auto | 10000 | 32.73 | 32.99 | +0.00 | 3 / 8 |
| ALPINE | 20 | auto | 100000 | 40.83 | 45.92 | +0.00 | 2 / 8 |
| ALPINE | 20 | auto | 1000000 | 38.80 | 41.84 | +1.38 | 2 / 8 |
| ALPINE | 20 | fixed 6/0 | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| ALPINE | 20 | fixed 6/0 | 1000 | 4.21 | 4.30 | +0.09 | 1 / 8 |
| ALPINE | 20 | fixed 6/0 | 10000 | 26.74 | 26.74 | +0.00 | 0 / 8 |
| ALPINE | 20 | fixed 6/0 | 100000 | 47.59 | 49.03 | +0.00 | 1 / 8 |
| ALPINE | 20 | fixed 6/0 | 1000000 | 48.73 | 50.77 | +1.63 | 0 / 8 |
| ALPINE | 30 | auto | 1 | 0.00 | 0.01 | +0.01 | 0 / 8 |
| ALPINE | 30 | auto | 1000 | 6.16 | 6.16 | +0.00 | 0 / 8 |
| ALPINE | 30 | auto | 10000 | 36.38 | 36.38 | +0.00 | 1 / 8 |
| ALPINE | 30 | auto | 100000 | 61.65 | 65.84 | +0.00 | 1 / 8 |
| ALPINE | 30 | auto | 1000000 | 67.05 | 71.39 | +3.64 | 0 / 8 |
| ALPINE | 30 | fixed 9/0 | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| ALPINE | 30 | fixed 9/0 | 1000 | 4.21 | 4.21 | +0.00 | 1 / 8 |
| ALPINE | 30 | fixed 9/0 | 10000 | 23.52 | 23.91 | +0.00 | 0 / 8 |
| ALPINE | 30 | fixed 9/0 | 100000 | 59.05 | 59.25 | +0.07 | 3 / 8 |
| ALPINE | 30 | fixed 9/0 | 1000000 | 68.46 | 71.22 | +3.05 | 0 / 8 |
| AWGN | 15 | auto | 1 | 0.01 | 0.01 | +0.00 | 0 / 8 |
| AWGN | 15 | auto | 1000 | 5.13 | 5.13 | +0.00 | 0 / 8 |
| AWGN | 15 | auto | 10000 | 26.74 | 26.73 | +0.00 | 2 / 8 |
| AWGN | 15 | auto | 100000 | 52.71 | 53.24 | +0.00 | 2 / 8 |
| AWGN | 15 | auto | 1000000 | 55.50 | 56.19 | +1.27 | 2 / 8 |
| AWGN | 15 | fixed 2/0 | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| AWGN | 15 | fixed 2/0 | 1000 | 4.46 | 4.29 | -0.17 | 8 / 8 |
| AWGN | 15 | fixed 2/0 | 10000 | 18.75 | 19.98 | +1.23 | 0 / 8 |
| AWGN | 15 | fixed 2/0 | 100000 | 29.84 | 29.97 | +0.13 | 0 / 8 |
| AWGN | 15 | fixed 2/0 | 1000000 | 30.75 | 31.38 | +0.62 | 1 / 8 |
| AWGN | 30 | auto | 1 | 0.00 | 0.01 | +0.01 | 0 / 8 |
| AWGN | 30 | auto | 1000 | 6.16 | 6.16 | +0.00 | 0 / 8 |
| AWGN | 30 | auto | 10000 | 36.38 | 36.38 | +0.00 | 0 / 8 |
| AWGN | 30 | auto | 100000 | 70.43 | 70.42 | -0.01 | 6 / 8 |
| AWGN | 30 | auto | 1000000 | 75.61 | 77.68 | +2.07 | 0 / 8 |
| AWGN | 30 | fixed 9/0 | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| AWGN | 30 | fixed 9/0 | 1000 | 4.21 | 4.21 | +0.00 | 0 / 8 |
| AWGN | 30 | fixed 9/0 | 10000 | 23.52 | 23.52 | +0.00 | 0 / 8 |
| AWGN | 30 | fixed 9/0 | 100000 | 62.39 | 63.69 | +1.97 | 3 / 8 |
| AWGN | 30 | fixed 9/0 | 1000000 | 73.98 | 77.23 | +3.25 | 0 / 8 |
| STRESS | 25 | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| STRESS | 25 | auto | 1000 | 4.11 | 4.11 | +0.00 | 1 / 8 |
| STRESS | 25 | auto | 10000 | 18.77 | 24.89 | +0.00 | 1 / 8 |
| STRESS | 25 | auto | 100000 | 35.11 | 35.39 | +0.00 | 2 / 8 |
| STRESS | 25 | auto | 1000000 | 35.12 | 37.98 | +1.89 | 2 / 8 |
| STRESS | 25 | fixed 6/0 | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| STRESS | 25 | fixed 6/0 | 1000 | 4.05 | 4.06 | +0.01 | 4 / 8 |
| STRESS | 25 | fixed 6/0 | 10000 | 26.74 | 24.30 | +0.00 | 1 / 8 |
| STRESS | 25 | fixed 6/0 | 100000 | 41.89 | 43.62 | +0.00 | 1 / 8 |
| STRESS | 25 | fixed 6/0 | 1000000 | 44.30 | 45.45 | +1.14 | 3 / 8 |
| STRESS | 35 | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| STRESS | 35 | auto | 1000 | 5.00 | 5.00 | +0.00 | 0 / 8 |
| STRESS | 35 | auto | 10000 | 25.23 | 26.15 | -0.00 | 4 / 8 |
| STRESS | 35 | auto | 100000 | 42.86 | 43.20 | +0.00 | 3 / 8 |
| STRESS | 35 | auto | 1000000 | 42.72 | 44.30 | +1.14 | 3 / 8 |
| STRESS | 35 | fixed 9/0 | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| STRESS | 35 | fixed 9/0 | 1000 | 3.41 | 3.91 | +0.01 | 1 / 8 |
| STRESS | 35 | fixed 9/0 | 10000 | 18.79 | 25.23 | +4.12 | 1 / 8 |
| STRESS | 35 | fixed 9/0 | 100000 | 40.33 | 49.95 | +7.25 | 1 / 8 |
| STRESS | 35 | fixed 9/0 | 1000000 | 50.30 | 54.09 | +3.05 | 0 / 8 |

auto rows: median of the paired differences +0.00 kbit/s, range -0.01 .. +3.64 (30 rows).

fixed rows: median of the paired differences +0.01 kbit/s, range -0.17 .. +7.25 (30 rows).
