<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Change per row against analysis/results/loop_0088/table.json (kbit/s)

Median over the seeds before and now, the paired median of the per-seed differences (new minus old; same seeds and channel draws) and the number of seeds with a lower value.

| scenario | Es/N0 dB | policy | size B | before | now | paired diff | seeds lower |
|---|---|---|---|---|---|---|---|
| ALPINE | 20 | auto | 1 | 0.00 | 0.01 | +0.01 | 0 / 8 |
| ALPINE | 20 | auto | 1000 | 3.91 | 6.16 | +1.72 | 0 / 8 |
| ALPINE | 20 | auto | 10000 | 27.11 | 32.73 | +5.62 | 2 / 8 |
| ALPINE | 20 | auto | 100000 | 36.50 | 40.83 | +5.00 | 3 / 8 |
| ALPINE | 20 | auto | 1000000 | 40.48 | 38.80 | +3.12 | 2 / 8 |
| ALPINE | 20 | fixed 6/0 | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| ALPINE | 20 | fixed 6/0 | 1000 | 4.30 | 4.21 | -0.09 | 7 / 8 |
| ALPINE | 20 | fixed 6/0 | 10000 | 26.74 | 26.74 | +0.00 | 1 / 8 |
| ALPINE | 20 | fixed 6/0 | 100000 | 48.46 | 47.59 | -0.09 | 4 / 8 |
| ALPINE | 20 | fixed 6/0 | 1000000 | 48.48 | 48.73 | +0.05 | 4 / 8 |
| ALPINE | 30 | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| ALPINE | 30 | auto | 1000 | 3.83 | 6.16 | +2.33 | 0 / 8 |
| ALPINE | 30 | auto | 10000 | 30.20 | 36.38 | +6.18 | 2 / 8 |
| ALPINE | 30 | auto | 100000 | 62.37 | 61.65 | +1.08 | 3 / 8 |
| ALPINE | 30 | auto | 1000000 | 65.57 | 67.05 | -1.35 | 5 / 8 |
| ALPINE | 30 | fixed 9/0 | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| ALPINE | 30 | fixed 9/0 | 1000 | 3.91 | 4.21 | +0.30 | 1 / 8 |
| ALPINE | 30 | fixed 9/0 | 10000 | 22.54 | 23.52 | +0.98 | 3 / 8 |
| ALPINE | 30 | fixed 9/0 | 100000 | 60.78 | 59.05 | -1.41 | 5 / 8 |
| ALPINE | 30 | fixed 9/0 | 1000000 | 67.06 | 68.46 | +2.35 | 1 / 8 |
| AWGN | 15 | auto | 1 | 0.00 | 0.01 | +0.01 | 0 / 8 |
| AWGN | 15 | auto | 1000 | 4.30 | 5.13 | +0.83 | 0 / 8 |
| AWGN | 15 | auto | 10000 | 22.51 | 26.74 | +3.75 | 0 / 8 |
| AWGN | 15 | auto | 100000 | 50.98 | 52.71 | +2.18 | 2 / 8 |
| AWGN | 15 | auto | 1000000 | 52.11 | 55.50 | +2.83 | 2 / 8 |
| AWGN | 15 | fixed 2/0 | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| AWGN | 15 | fixed 2/0 | 1000 | 3.89 | 4.46 | +0.57 | 0 / 8 |
| AWGN | 15 | fixed 2/0 | 10000 | 18.75 | 18.75 | +0.00 | 0 / 8 |
| AWGN | 15 | fixed 2/0 | 100000 | 29.67 | 29.84 | +0.16 | 1 / 8 |
| AWGN | 15 | fixed 2/0 | 1000000 | 31.24 | 30.75 | -0.37 | 6 / 8 |
| AWGN | 30 | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| AWGN | 30 | auto | 1000 | 3.83 | 6.16 | +2.33 | 0 / 8 |
| AWGN | 30 | auto | 10000 | 30.20 | 36.38 | +4.25 | 1 / 8 |
| AWGN | 30 | auto | 100000 | 68.61 | 70.43 | +1.82 | 1 / 8 |
| AWGN | 30 | auto | 1000000 | 75.00 | 75.61 | +0.26 | 2 / 8 |
| AWGN | 30 | fixed 9/0 | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| AWGN | 30 | fixed 9/0 | 1000 | 4.31 | 4.21 | -0.10 | 5 / 8 |
| AWGN | 30 | fixed 9/0 | 10000 | 29.00 | 23.52 | -5.10 | 7 / 8 |
| AWGN | 30 | fixed 9/0 | 100000 | 63.73 | 62.39 | -3.44 | 5 / 8 |
| AWGN | 30 | fixed 9/0 | 1000000 | 71.53 | 73.98 | +1.70 | 0 / 8 |
| STRESS | 25 | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| STRESS | 25 | auto | 1000 | 3.46 | 4.11 | +0.83 | 2 / 8 |
| STRESS | 25 | auto | 10000 | 22.68 | 18.77 | -2.30 | 4 / 8 |
| STRESS | 25 | auto | 100000 | 35.05 | 35.11 | -0.32 | 5 / 8 |
| STRESS | 25 | auto | 1000000 | 34.91 | 35.12 | +2.39 | 3 / 8 |
| STRESS | 25 | fixed 6/0 | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| STRESS | 25 | fixed 6/0 | 1000 | 4.06 | 4.05 | -0.01 | 4 / 8 |
| STRESS | 25 | fixed 6/0 | 10000 | 24.30 | 26.74 | +0.00 | 0 / 8 |
| STRESS | 25 | fixed 6/0 | 100000 | 42.14 | 41.89 | +1.95 | 2 / 8 |
| STRESS | 25 | fixed 6/0 | 1000000 | 45.00 | 44.30 | +0.01 | 4 / 8 |
| STRESS | 35 | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| STRESS | 35 | auto | 1000 | 3.70 | 5.00 | +1.04 | 2 / 8 |
| STRESS | 35 | auto | 10000 | 24.54 | 25.23 | +0.16 | 3 / 8 |
| STRESS | 35 | auto | 100000 | 40.45 | 42.86 | +2.18 | 2 / 8 |
| STRESS | 35 | auto | 1000000 | 41.59 | 42.72 | +0.43 | 4 / 8 |
| STRESS | 35 | fixed 9/0 | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 |
| STRESS | 35 | fixed 9/0 | 1000 | 3.40 | 3.41 | +0.02 | 1 / 8 |
| STRESS | 35 | fixed 9/0 | 10000 | 18.16 | 18.79 | +0.06 | 2 / 8 |
| STRESS | 35 | fixed 9/0 | 100000 | 42.92 | 40.33 | -3.79 | 6 / 8 |
| STRESS | 35 | fixed 9/0 | 1000000 | 49.39 | 50.30 | +1.57 | 2 / 8 |

auto rows: median of the paired differences +1.06 kbit/s, range -2.30 .. +6.18 (30 rows).

fixed rows: median of the paired differences +0.00 kbit/s, range -5.10 .. +2.35 (30 rows).
