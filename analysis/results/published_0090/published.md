<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Published goodput: the two-modem IQ loop, measured on the HAT (group 5), chip delay 0.031 ms (task 0090 P)
**Superseded by analysis/results/harness_fix_0091 (task 0091): the loop harness took a failed first candidate of a burst as its verdict; the re-made table is `analysis/results/harness_fix_0091/published/published.md` (profile pi4_hat150). Kept for the record.**


**Measured on the HAT (group 5): the chip delay (TX stream -> RX stream) is 0.031 ms, replacing the 7 ms H3-era assumption of the table of task 0088. Everything else is as before. Profile: the HAT chain at 150 kS/s with the link-layer time-outs of pi4_batch_neon (the preset pi4_hat150, c0 + 0.373 ms, differs only by a sender time-out 0.75 ms longer; it was not run, loop_table.py has no profile option and the loop is not re-run in task 0090). Supersedes accounting_fix_0088/published.md.**

Source: `analysis/results/loop_0089_g5/table.json` (tools/loop_table.py, commit f1ff29f, 2026-12-09 07:52, seeds [1, 2, 3, 4, 5, 6, 7, 8]); made by `analysis/loop_published_0088.py`. **Measured end-to-end goodput** of a file transfer (apps/filexfer over the unchanged link layer, two C++ modems, the present receiver: scan 100 ms, 4096-sample blocks, no default changed). Assumptions of every number: hardware profile pi4_batch_neon on both stations; device rate 150000 S/s, I2S period 128 frames; RX filter delay 0.031 ms (measured on the HAT in group 5 as the total TX stream -> RX stream delay, put on the RX side; the label in loop_table.py is stale); TX filter delay 0 ms, chip turn-around 0 ms (not known: parameters, 0 by default); per station carrier offset uniform +-2500 Hz, sample clock +-25 ppm, fixed per run; no third station, one exchange at a time; channel per attempt (sim/cmp.py; ALPINE / STRESS) or AWGN; static during a burst: optimistic for fading paths (task 0088 B.3: with a channel that evolves at 1-5 Hz the fading rows fall to 5.6-14.8 kbit/s at 1 MB); sender time-out in stream time; decode time: Pi NEON model.

Columns: median over the seeds (kbit/s), the 2.5-97.5 % range of the seeds, the mean with its 95 % confidence interval (t), the exchange model of the same case (link layer on PER tables, AWGN, no fading: an upper bound for an ideal receiver; with the one exchange definition of task 0088), arrived / transfers, mean time-outs and retries per transfer.

| scenario | Es/N0 dB | policy | size B | median | 2.5-97.5 % | mean [95 % CI] | model | transfer s (median) | arrived | time-outs | retries |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ALPINE | 20 | auto | 1 | **0.010** | 0.0 .. 0.010 | 0.006 [0.002, 0.011] | 0.010 | 1.37 | 8 / 8 | 4.4 | 4.1 |
| ALPINE | 20 | auto | 1000 | **6.2** | 5.0 .. 6.2 | 5.8 [5.3, 6.2] | 12.1 | 1.30 | 8 / 8 | 2.9 | 2.8 |
| ALPINE | 20 | auto | 10000 | **32.7** | 23.1 .. 35.9 | 30.8 [27.0, 34.7] | 52.3 | 2.45 | 8 / 8 | 3.5 | 3.2 |
| ALPINE | 20 | auto | 100000 | **40.8** | 28.5 .. 49.5 | 40.6 [34.0, 47.3] | 87.4 | 19.78 | 8 / 8 | 3.5 | 6.1 |
| ALPINE | 20 | auto | 1000000 | **38.8** | 34.7 .. 47.1 | 40.4 [36.5, 44.2] | 94.7 | 206.21 | 8 / 8 | 6.9 | 28.0 |
| ALPINE | 20 | fixed 6/0 | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.020 | 2.08 | 8 / 8 | 16.0 | 12.0 |
| ALPINE | 20 | fixed 6/0 | 1000 | **4.2** | 3.7 .. 4.9 | 4.2 [3.9, 4.5] | 14.2 | 1.90 | 8 / 8 | 8.9 | 7.0 |
| ALPINE | 20 | fixed 6/0 | 10000 | **26.7** | 22.0 .. 26.7 | 25.6 [23.8, 27.4] | 47.0 | 2.99 | 8 / 8 | 8.9 | 7.0 |
| ALPINE | 20 | fixed 6/0 | 100000 | **47.6** | 42.3 .. 52.0 | 47.7 [44.6, 50.7] | 60.7 | 16.81 | 8 / 8 | 9.8 | 9.0 |
| ALPINE | 20 | fixed 6/0 | 1000000 | **48.7** | 47.7 .. 50.7 | 48.9 [48.0, 49.7] | 62.3 | 164.20 | 8 / 8 | 11.5 | 31.5 |
| ALPINE | 30 | auto | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.010 | 1.89 | 8 / 8 | 8.0 | 7.0 |
| ALPINE | 30 | auto | 1000 | **6.2** | 5.2 .. 6.2 | 6.0 [5.7, 6.4] | 12.4 | 1.30 | 8 / 8 | 5.0 | 4.1 |
| ALPINE | 30 | auto | 10000 | **36.4** | 23.0 .. 36.4 | 33.3 [28.5, 38.1] | 57.9 | 2.20 | 8 / 8 | 5.0 | 4.4 |
| ALPINE | 30 | auto | 100000 | **61.7** | 58.4 .. 69.8 | 62.9 [59.4, 66.4] | 90.5 | 12.98 | 8 / 8 | 5.2 | 6.4 |
| ALPINE | 30 | auto | 1000000 | **67.1** | 61.9 .. 72.9 | 67.0 [63.9, 70.1] | 95.2 | 119.32 | 8 / 8 | 5.9 | 24.1 |
| ALPINE | 30 | fixed 9/0 | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.020 | 2.06 | 8 / 8 | 14.4 | 12.0 |
| ALPINE | 30 | fixed 9/0 | 1000 | **4.2** | 4.0 .. 4.2 | 4.2 [4.1, 4.3] | 15.3 | 1.90 | 8 / 8 | 11.5 | 10.0 |
| ALPINE | 30 | fixed 9/0 | 10000 | **23.5** | 23.5 .. 24.3 | 23.8 [23.5, 24.2] | 60.5 | 3.40 | 8 / 8 | 12.1 | 10.0 |
| ALPINE | 30 | fixed 9/0 | 100000 | **59.1** | 49.5 .. 63.7 | 57.4 [52.6, 62.3] | 84.9 | 13.56 | 8 / 8 | 12.2 | 12.4 |
| ALPINE | 30 | fixed 9/0 | 1000000 | **68.5** | 66.3 .. 70.3 | 68.4 [67.0, 69.8] | 88.0 | 116.86 | 8 / 8 | 12.5 | 28.2 |
| AWGN | 15 | auto | 1 | **0.010** | 0.010 .. 0.010 | 0.010 [0.010, 0.010] | 0.010 | 1.30 | 8 / 8 | 1.0 | 1.0 |
| AWGN | 15 | auto | 1000 | **5.1** | 5.1 .. 5.1 | 5.1 [5.1, 5.1] | 11.6 | 1.56 | 8 / 8 | 4.8 | 4.0 |
| AWGN | 15 | auto | 10000 | **26.7** | 25.8 .. 29.7 | 27.6 [26.1, 29.1] | 43.9 | 2.99 | 8 / 8 | 1.0 | 1.0 |
| AWGN | 15 | auto | 100000 | **52.7** | 38.2 .. 53.8 | 50.1 [45.0, 55.3] | 64.7 | 15.18 | 8 / 8 | 3.8 | 3.6 |
| AWGN | 15 | auto | 1000000 | **55.5** | 51.7 .. 56.5 | 55.1 [53.6, 56.6] | 67.8 | 144.17 | 8 / 8 | 6.4 | 12.6 |
| AWGN | 15 | fixed 2/0 | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.020 | 1.60 | 8 / 8 | 8.0 | 6.0 |
| AWGN | 15 | fixed 2/0 | 1000 | **4.5** | 4.5 .. 4.5 | 4.5 [4.5, 4.5] | 11.5 | 1.79 | 8 / 8 | 8.0 | 6.0 |
| AWGN | 15 | fixed 2/0 | 10000 | **18.8** | 18.8 .. 18.8 | 18.8 [18.8, 18.8] | 28.2 | 4.27 | 8 / 8 | 11.6 | 9.0 |
| AWGN | 15 | fixed 2/0 | 100000 | **29.8** | 27.9 .. 29.8 | 29.6 [28.9, 30.2] | 32.8 | 26.81 | 8 / 8 | 8.5 | 6.5 |
| AWGN | 15 | fixed 2/0 | 1000000 | **30.8** | 29.9 .. 31.4 | 30.7 [30.2, 31.2] | 33.2 | 260.15 | 8 / 8 | 9.4 | 9.9 |
| AWGN | 30 | auto | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.010 | 1.89 | 8 / 8 | 8.0 | 7.0 |
| AWGN | 30 | auto | 1000 | **6.2** | 6.2 .. 6.2 | 6.2 [6.2, 6.2] | 12.4 | 1.30 | 8 / 8 | 5.0 | 4.0 |
| AWGN | 30 | auto | 10000 | **36.4** | 27.9 .. 36.4 | 35.1 [32.1, 38.1] | 57.9 | 2.20 | 8 / 8 | 5.0 | 4.1 |
| AWGN | 30 | auto | 100000 | **70.4** | 67.8 .. 70.4 | 70.0 [69.1, 71.0] | 90.5 | 11.36 | 8 / 8 | 4.8 | 4.1 |
| AWGN | 30 | auto | 1000000 | **75.6** | 74.2 .. 76.4 | 75.4 [74.8, 76.1] | 95.2 | 105.80 | 8 / 8 | 4.9 | 8.2 |
| AWGN | 30 | fixed 9/0 | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.020 | 2.06 | 8 / 8 | 13.9 | 12.0 |
| AWGN | 30 | fixed 9/0 | 1000 | **4.2** | 4.2 .. 4.2 | 4.2 [4.2, 4.2] | 15.3 | 1.90 | 8 / 8 | 12.2 | 10.0 |
| AWGN | 30 | fixed 9/0 | 10000 | **23.5** | 23.5 .. 24.3 | 23.8 [23.5, 24.2] | 60.5 | 3.40 | 8 / 8 | 12.8 | 10.0 |
| AWGN | 30 | fixed 9/0 | 100000 | **62.4** | 54.1 .. 64.8 | 60.7 [57.2, 64.2] | 84.9 | 12.83 | 8 / 8 | 12.4 | 11.0 |
| AWGN | 30 | fixed 9/0 | 1000000 | **74.0** | 71.6 .. 75.6 | 73.6 [72.5, 74.8] | 88.0 | 108.13 | 8 / 8 | 12.2 | 16.0 |
| STRESS | 25 | auto | 1 | **0.0** | 0.0 .. 0.010 | 0.003 [-0.001, 0.006] | 0.010 | 1.89 | 8 / 8 | 8.2 | 7.2 |
| STRESS | 25 | auto | 1000 | **4.1** | 1.1 .. 6.0 | 3.8 [2.3, 5.3] | 12.4 | 1.97 | 8 / 8 | 6.4 | 7.0 |
| STRESS | 25 | auto | 10000 | **18.8** | 8.9 .. 28.6 | 19.0 [12.5, 25.4] | 57.9 | 4.28 | 8 / 8 | 5.8 | 6.9 |
| STRESS | 25 | auto | 100000 | **35.1** | 25.8 .. 45.0 | 34.7 [28.4, 41.1] | 90.5 | 23.00 | 8 / 8 | 5.2 | 8.8 |
| STRESS | 25 | auto | 1000000 | **35.1** | 32.3 .. 41.2 | 36.5 [33.6, 39.3] | 95.2 | 227.75 | 8 / 8 | 6.9 | 31.0 |
| STRESS | 25 | fixed 6/0 | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.020 | 2.08 | 8 / 8 | 16.0 | 12.0 |
| STRESS | 25 | fixed 6/0 | 1000 | **4.1** | 3.5 .. 4.2 | 4.0 [3.8, 4.2] | 14.2 | 1.97 | 8 / 8 | 10.5 | 8.6 |
| STRESS | 25 | fixed 6/0 | 10000 | **26.7** | 17.4 .. 26.7 | 23.8 [20.2, 27.4] | 47.0 | 2.99 | 8 / 8 | 8.9 | 7.2 |
| STRESS | 25 | fixed 6/0 | 100000 | **41.9** | 38.3 .. 48.6 | 42.9 [39.5, 46.2] | 60.7 | 19.10 | 8 / 8 | 10.5 | 11.0 |
| STRESS | 25 | fixed 6/0 | 1000000 | **44.3** | 42.0 .. 46.6 | 44.4 [42.9, 45.9] | 62.3 | 180.61 | 8 / 8 | 13.0 | 49.9 |
| STRESS | 35 | auto | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.010 | 1.89 | 8 / 8 | 8.0 | 7.1 |
| STRESS | 35 | auto | 1000 | **5.0** | 2.6 .. 6.2 | 4.8 [3.7, 5.9] | 12.4 | 1.60 | 8 / 8 | 4.8 | 5.5 |
| STRESS | 35 | auto | 10000 | **25.2** | 12.5 .. 32.7 | 23.3 [17.6, 29.1] | 57.9 | 3.17 | 8 / 8 | 4.8 | 5.8 |
| STRESS | 35 | auto | 100000 | **42.9** | 32.5 .. 60.6 | 44.6 [34.8, 54.4] | 90.5 | 18.70 | 8 / 8 | 5.9 | 9.4 |
| STRESS | 35 | auto | 1000000 | **42.7** | 38.9 .. 47.4 | 43.3 [40.8, 45.8] | 95.2 | 187.28 | 8 / 8 | 6.5 | 37.9 |
| STRESS | 35 | fixed 9/0 | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.020 | 2.21 | 8 / 8 | 15.5 | 13.1 |
| STRESS | 35 | fixed 9/0 | 1000 | **3.4** | 0.9 .. 4.2 | 3.0 [1.9, 4.1] | 15.3 | 2.35 | 8 / 8 | 12.8 | 11.9 |
| STRESS | 35 | fixed 9/0 | 10000 | **18.8** | 8.0 .. 23.6 | 17.7 [13.4, 22.0] | 60.5 | 4.26 | 8 / 8 | 12.4 | 12.4 |
| STRESS | 35 | fixed 9/0 | 100000 | **40.3** | 27.7 .. 56.3 | 40.7 [32.9, 48.6] | 84.9 | 19.85 | 8 / 8 | 12.9 | 20.4 |
| STRESS | 35 | fixed 9/0 | 1000000 | **50.3** | 46.2 .. 53.1 | 50.3 [48.1, 52.5] | 88.0 | 159.03 | 8 / 8 | 15.2 | 87.8 |
