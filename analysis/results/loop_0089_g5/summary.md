<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0089 C.1: the published loop table with the measured chip delay (0.031 ms instead of 7 ms)

Written for: the project owner and the planning chat.

**Run.** On the sim-box, 2026-12-09: 720 transfers, 322 s, `--jobs 54`. `modem_server` was built on the box from the tree of `f1ff29f` and selected with `MODEM_SERVER=cpp/build-box/native-release-vext/bin/modem_server`. The command:

`python3 tools/loop_table.py --rx-filter-delay-ms 0.031 --tx-filter-delay-ms 0 --seeds 8 --sizes 1,1000,10000,100000,1000000 --out analysis/results/loop_0089_g5 --prev analysis/results/loop_0088/table.json --jobs 54`

**What changed against the published table** (`analysis/results/loop_0088/`):
* Only the chip filter delay: from 7 ms (the H3-era assumption) to **0.031 ms, the total TX stream -> RX stream delay measured in group 5**. It is put on the RX side, because the TX / RX split was not measured.
* Everything else is the same: profile `pi4_batch_neon` for the link-layer time-outs, 150 kS/s, 128-frame periods, the same seeds and channel draws.
* The decoded results are bit-identical across the part A changes (review package 0089), so the difference is the delay alone.

**Notes on the files:**
* The header of `table.md` still calls the value "the H3-era assumption". That label in `loop_table.py` is stale; the number is the measured one.
* Table 2 (scan 10 / 1024) is new in this run and has no 0088 counterpart.
* `table.json` (1 MB) is not in git.

**Result: the measured delay takes 7 ms off every reception.** The scan wait falls, fewer RX decodes and ACKs come late, and the auto rows (the published policy) rise slightly. Paired medians over 8 seeds, new minus old, in kbit/s:
* **The published auto rows:**
  * AWGN 30 dB: 1 kB 3.83 -> 6.16 (+2.33); 10 kB 30.20 -> 36.38 (+4.25); 100 kB 68.61 -> 70.43 (+1.82); 1 MB 75.00 -> 75.61 (+0.26).
  * ALPINE 20 dB, 1 MB: +3.12 paired. The plain median of the seeds goes the other way (40.48 -> 38.80), which shows the seed scatter.
  * STRESS 25 dB, 1 MB: +2.39.
  * All auto rows: median +1.06 (range -2.30 .. +6.18).
* **Fixed-mode rows:** median +0.00 (range -5.10 .. +2.35).
  * The largest drop is AWGN 30 dB fixed at 10 kB: -5.10, with 7 of 8 seeds lower and the late ACKs rising from 48 to 56.
  * The fixed 64-QAM 3/4 rows run at the edge of the time-out, where a few ms move single exchanges across it in either direction.
* **Rule A:** this run keeps the `pi4_batch_neon` time-out.
  * The new preset `pi4_hat150` (c0 + 0.373 ms) would lengthen the sender's time-out by (1 + k) x 0.373 ms = 0.75 ms (k = 1.0): more margin.
  * Not run here: `loop_table.py` has no profile option.

**Goodput.** The published table (0088) used the 7 ms assumption. With the measured delay the auto rows change by -2.30 to +6.18 kbit/s (median +1.06): positive for 1-10 kB, and within the seed scatter for long transfers.
**The published figures are not replaced in this task.** The owner decides together with the scan-wait change, which moves the same rows by more.

| scenario | Es/N0 | policy | size B | 0088 median kbit/s | 0089 median kbit/s | paired median diff | seeds lower | RX late (sum) | ACK late (sum) | wait ms (mean) |
|---|---|---|---|---|---|---|---|---|---|---|
| ALPINE | 20 dB | auto | 1 | 0.00 | 0.01 | +0.01 | 0 / 8 | 37 -> 11 | 48 -> 24 | 75.5 -> 58.6 |
| ALPINE | 20 dB | auto | 1000 | 3.91 | 6.16 | +1.72 | 0 / 8 | 26 -> 4 | 38 -> 19 | 64.6 -> 48.2 |
| ALPINE | 20 dB | auto | 10000 | 27.11 | 32.73 | +5.62 | 2 / 8 | 22 -> 6 | 32 -> 22 | 55.1 -> 48.4 |
| ALPINE | 20 dB | auto | 100000 | 36.50 | 40.83 | +5.00 | 3 / 8 | 22 -> 8 | 35 -> 20 | 41.2 -> 35.2 |
| ALPINE | 20 dB | auto | 1000000 | 40.48 | 38.80 | +3.12 | 2 / 8 | 31 -> 22 | 44 -> 33 | 33.6 -> 28.8 |
| ALPINE | 20 dB | fixed | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 | 40 -> 64 | 64 -> 64 | 96.9 -> 73.3 |
| ALPINE | 20 dB | fixed | 1000 | 4.30 | 4.21 | -0.09 | 7 / 8 | 48 -> 39 | 48 -> 32 | 82.0 -> 65.0 |
| ALPINE | 20 dB | fixed | 10000 | 26.74 | 26.74 | +0.00 | 1 / 8 | 43 -> 35 | 53 -> 36 | 72.4 -> 63.2 |
| ALPINE | 20 dB | fixed | 100000 | 48.46 | 47.59 | -0.09 | 4 / 8 | 42 -> 38 | 54 -> 40 | 48.6 -> 48.4 |
| ALPINE | 20 dB | fixed | 1000000 | 48.48 | 48.73 | +0.05 | 4 / 8 | 51 -> 46 | 58 -> 46 | 34.4 -> 35.5 |
| ALPINE | 30 dB | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 | 32 -> 25 | 50 -> 39 | 77.2 -> 64.8 |
| ALPINE | 30 dB | auto | 1000 | 3.83 | 6.16 | +2.33 | 0 / 8 | 15 -> 8 | 53 -> 32 | 65.6 -> 57.9 |
| ALPINE | 30 dB | auto | 10000 | 30.20 | 36.38 | +6.18 | 2 / 8 | 23 -> 9 | 31 -> 31 | 59.9 -> 55.1 |
| ALPINE | 30 dB | auto | 100000 | 62.37 | 61.65 | +1.08 | 3 / 8 | 21 -> 13 | 33 -> 29 | 41.9 -> 42.2 |
| ALPINE | 30 dB | auto | 1000000 | 65.57 | 67.05 | -1.35 | 5 / 8 | 26 -> 14 | 38 -> 32 | 32.5 -> 36.6 |
| ALPINE | 30 dB | fixed | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 | 63 -> 51 | 64 -> 64 | 82.5 -> 89.5 |
| ALPINE | 30 dB | fixed | 1000 | 3.91 | 4.21 | +0.30 | 1 / 8 | 51 -> 37 | 53 -> 55 | 80.1 -> 83.3 |
| ALPINE | 30 dB | fixed | 10000 | 22.54 | 23.52 | +0.98 | 3 / 8 | 49 -> 41 | 49 -> 56 | 71.2 -> 76.3 |
| ALPINE | 30 dB | fixed | 100000 | 60.78 | 59.05 | -1.41 | 5 / 8 | 48 -> 45 | 49 -> 53 | 47.4 -> 53.8 |
| ALPINE | 30 dB | fixed | 1000000 | 67.06 | 68.46 | +2.35 | 1 / 8 | 48 -> 45 | 57 -> 55 | 33.9 -> 39.2 |
| AWGN | 15 dB | auto | 1 | 0.00 | 0.01 | +0.01 | 0 / 8 | 38 -> 0 | 48 -> 8 | 73.6 -> 45.9 |
| AWGN | 15 dB | auto | 1000 | 4.30 | 5.13 | +0.83 | 0 / 8 | 23 -> 14 | 31 -> 24 | 62.7 -> 54.2 |
| AWGN | 15 dB | auto | 10000 | 22.51 | 26.74 | +3.75 | 0 / 8 | 23 -> 0 | 31 -> 8 | 58.2 -> 36.9 |
| AWGN | 15 dB | auto | 100000 | 50.98 | 52.71 | +2.18 | 2 / 8 | 16 -> 10 | 37 -> 20 | 44.4 -> 41.1 |
| AWGN | 15 dB | auto | 1000000 | 52.11 | 55.50 | +2.83 | 2 / 8 | 53 -> 21 | 80 -> 30 | 36.6 -> 36.7 |
| AWGN | 15 dB | fixed | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 | 48 -> 32 | 48 -> 32 | 60.3 -> 70.2 |
| AWGN | 15 dB | fixed | 1000 | 3.89 | 4.46 | +0.57 | 0 / 8 | 47 -> 32 | 49 -> 32 | 69.1 -> 63.2 |
| AWGN | 15 dB | fixed | 10000 | 18.75 | 18.75 | +0.00 | 0 / 8 | 48 -> 45 | 48 -> 48 | 64.0 -> 67.8 |
| AWGN | 15 dB | fixed | 100000 | 29.67 | 29.84 | +0.16 | 1 / 8 | 47 -> 34 | 48 -> 34 | 48.5 -> 34.1 |
| AWGN | 15 dB | fixed | 1000000 | 31.24 | 30.75 | -0.37 | 6 / 8 | 44 -> 37 | 52 -> 38 | 35.7 -> 24.3 |
| AWGN | 30 dB | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 | 26 -> 24 | 48 -> 40 | 76.8 -> 64.6 |
| AWGN | 30 dB | auto | 1000 | 3.83 | 6.16 | +2.33 | 0 / 8 | 13 -> 8 | 51 -> 32 | 64.7 -> 58.4 |
| AWGN | 30 dB | auto | 10000 | 30.20 | 36.38 | +4.25 | 1 / 8 | 20 -> 9 | 29 -> 31 | 58.3 -> 56.9 |
| AWGN | 30 dB | auto | 100000 | 68.61 | 70.43 | +1.82 | 1 / 8 | 18 -> 13 | 32 -> 25 | 41.5 -> 44.1 |
| AWGN | 30 dB | auto | 1000000 | 75.00 | 75.61 | +0.26 | 2 / 8 | 19 -> 11 | 31 -> 28 | 31.9 -> 38.3 |
| AWGN | 30 dB | fixed | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 | 62 -> 47 | 64 -> 64 | 82.5 -> 89.5 |
| AWGN | 30 dB | fixed | 1000 | 4.31 | 4.21 | -0.10 | 5 / 8 | 46 -> 42 | 49 -> 56 | 80.2 -> 83.3 |
| AWGN | 30 dB | fixed | 10000 | 29.00 | 23.52 | -5.10 | 7 / 8 | 47 -> 46 | 48 -> 56 | 72.0 -> 76.3 |
| AWGN | 30 dB | fixed | 100000 | 63.73 | 62.39 | -3.44 | 5 / 8 | 46 -> 48 | 49 -> 51 | 47.9 -> 54.3 |
| AWGN | 30 dB | fixed | 1000000 | 71.53 | 73.98 | +1.70 | 0 / 8 | 43 -> 46 | 52 -> 52 | 33.6 -> 40.3 |
| STRESS | 25 dB | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 | 34 -> 28 | 49 -> 38 | 77.2 -> 63.8 |
| STRESS | 25 dB | auto | 1000 | 3.46 | 4.11 | +0.83 | 2 / 8 | 18 -> 15 | 48 -> 36 | 63.9 -> 55.8 |
| STRESS | 25 dB | auto | 10000 | 22.68 | 18.77 | -2.30 | 4 / 8 | 24 -> 15 | 34 -> 31 | 57.0 -> 49.1 |
| STRESS | 25 dB | auto | 100000 | 35.05 | 35.11 | -0.32 | 5 / 8 | 23 -> 13 | 36 -> 29 | 42.3 -> 36.9 |
| STRESS | 25 dB | auto | 1000000 | 34.91 | 35.12 | +2.39 | 3 / 8 | 31 -> 21 | 54 -> 34 | 33.8 -> 28.7 |
| STRESS | 25 dB | fixed | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 | 37 -> 64 | 64 -> 64 | 94.5 -> 73.3 |
| STRESS | 25 dB | fixed | 1000 | 4.06 | 4.05 | -0.01 | 4 / 8 | 43 -> 44 | 49 -> 40 | 77.4 -> 70.4 |
| STRESS | 25 dB | fixed | 10000 | 24.30 | 26.74 | +0.00 | 0 / 8 | 43 -> 35 | 52 -> 36 | 69.9 -> 62.2 |
| STRESS | 25 dB | fixed | 100000 | 42.14 | 41.89 | +1.95 | 2 / 8 | 46 -> 42 | 51 -> 42 | 46.4 -> 46.9 |
| STRESS | 25 dB | fixed | 1000000 | 45.00 | 44.30 | +0.01 | 4 / 8 | 49 -> 51 | 57 -> 52 | 33.5 -> 34.5 |
| STRESS | 35 dB | auto | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 | 32 -> 28 | 46 -> 35 | 76.9 -> 62.4 |
| STRESS | 35 dB | auto | 1000 | 3.70 | 5.00 | +1.04 | 2 / 8 | 15 -> 8 | 50 -> 30 | 63.8 -> 54.1 |
| STRESS | 35 dB | auto | 10000 | 24.54 | 25.23 | +0.16 | 3 / 8 | 18 -> 13 | 30 -> 25 | 52.7 -> 50.0 |
| STRESS | 35 dB | auto | 100000 | 40.45 | 42.86 | +2.18 | 2 / 8 | 18 -> 18 | 32 -> 29 | 41.8 -> 40.2 |
| STRESS | 35 dB | auto | 1000000 | 41.59 | 42.72 | +0.43 | 4 / 8 | 27 -> 15 | 45 -> 35 | 33.0 -> 30.8 |
| STRESS | 35 dB | fixed | 1 | 0.00 | 0.00 | +0.00 | 0 / 8 | 65 -> 54 | 72 -> 70 | 83.6 -> 88.7 |
| STRESS | 35 dB | fixed | 1000 | 3.40 | 3.41 | +0.02 | 1 / 8 | 54 -> 43 | 60 -> 59 | 77.1 -> 81.4 |
| STRESS | 35 dB | fixed | 10000 | 18.16 | 18.79 | +0.06 | 2 / 8 | 45 -> 44 | 58 -> 55 | 63.3 -> 70.0 |
| STRESS | 35 dB | fixed | 100000 | 42.92 | 40.33 | -3.79 | 6 / 8 | 48 -> 44 | 55 -> 58 | 45.3 -> 48.1 |
| STRESS | 35 dB | fixed | 1000000 | 49.39 | 50.30 | +1.57 | 2 / 8 | 62 -> 50 | 82 -> 70 | 34.7 -> 35.1 |
