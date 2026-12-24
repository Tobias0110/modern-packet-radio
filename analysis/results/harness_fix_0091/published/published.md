<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Published goodput table with the fixed loop harness (task 0091 H.2)

Profile pi4_hat150 (the task's profile; the 0090 table used pi4_batch_neon), chip delay 0.031 ms measured, receiver: scan 100 ms, 4096-sample blocks (old server, hand-over margin), loop harness with the IqEnv._find fix of task 0091 H.1. Supersedes analysis/results/published_0090.

Source: `analysis/results/harness_fix_0091/table_hat150/table.json` (tools/loop_table.py, commit 2733cb6, 2026-12-11 09:32, seeds [1, 2, 3, 4, 5, 6, 7, 8]); made by `analysis/loop_published_0088.py`. **Measured end-to-end goodput** of a file transfer (apps/filexfer over the unchanged link layer, two C++ modems, the present receiver: scan 100 ms, 4096-sample blocks, no default changed). Assumptions of every number: hardware profile pi4_hat150 on both stations; device rate 150000 S/s, I2S period 128 frames; RX filter delay 0.031 ms (measured on the HAT in group 5 as the total TX stream -> RX stream delay, put on the RX side; the label in loop_table.py is stale); TX filter delay 0 ms, chip turn-around 0 ms (not known: parameters, 0 by default); per station carrier offset uniform +-2500 Hz, sample clock +-25 ppm, fixed per run; no third station, one exchange at a time; channel per attempt (sim/cmp.py; ALPINE / STRESS) or AWGN; static during a burst: optimistic for fading paths (task 0088 B.3: with a channel that evolves at 1-5 Hz the fading rows fall to 5.6-14.8 kbit/s at 1 MB); sender time-out in stream time; decode time: Pi NEON model.

Columns: median over the seeds (kbit/s), the 2.5-97.5 % range of the seeds, the mean with its 95 % confidence interval (t), the exchange model of the same case (link layer on PER tables, AWGN, no fading: an upper bound for an ideal receiver; with the one exchange definition of task 0088), arrived / transfers, mean time-outs and retries per transfer.

| scenario | Es/N0 dB | policy | size B | median | 2.5-97.5 % | mean [95 % CI] | model | transfer s (median) | arrived | time-outs | retries |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ALPINE | 20 | auto | 1 | **0.010** | 0.0 .. 0.010 | 0.007 [0.004, 0.011] | 0.010 | 1.30 | 8 / 8 | 3.1 | 3.0 |
| ALPINE | 20 | auto | 1000 | **5.8** | 5.0 .. 6.2 | 5.6 [5.2, 6.1] | 12.0 | 1.37 | 8 / 8 | 1.4 | 1.8 |
| ALPINE | 20 | auto | 10000 | **33.0** | 22.9 .. 35.9 | 30.8 [26.8, 34.7] | 52.2 | 2.43 | 8 / 8 | 2.0 | 2.1 |
| ALPINE | 20 | auto | 100000 | **45.9** | 27.5 .. 48.5 | 40.8 [33.2, 48.3] | 87.4 | 17.43 | 8 / 8 | 3.0 | 5.6 |
| ALPINE | 20 | auto | 1000000 | **41.8** | 35.7 .. 46.7 | 41.8 [38.4, 45.1] | 94.6 | 191.23 | 8 / 8 | 6.4 | 27.1 |
| ALPINE | 20 | fixed 6/0 | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.020 | 1.94 | 8 / 8 | 15.0 | 12.0 |
| ALPINE | 20 | fixed 6/0 | 1000 | **4.3** | 4.3 .. 4.3 | 4.3 [4.3, 4.3] | 14.1 | 1.86 | 8 / 8 | 10.8 | 9.0 |
| ALPINE | 20 | fixed 6/0 | 10000 | **26.7** | 22.0 .. 26.7 | 25.6 [23.8, 27.4] | 47.0 | 2.99 | 8 / 8 | 7.9 | 7.0 |
| ALPINE | 20 | fixed 6/0 | 100000 | **49.0** | 36.7 .. 52.0 | 47.1 [42.3, 51.8] | 60.7 | 16.32 | 8 / 8 | 9.9 | 9.6 |
| ALPINE | 20 | fixed 6/0 | 1000000 | **50.8** | 48.1 .. 51.8 | 50.4 [49.3, 51.6] | 62.3 | 157.55 | 8 / 8 | 10.2 | 26.5 |
| ALPINE | 30 | auto | 1 | **0.010** | 0.002 .. 0.010 | 0.009 [0.006, 0.012] | 0.010 | 1.30 | 8 / 8 | 1.8 | 1.8 |
| ALPINE | 30 | auto | 1000 | **6.2** | 5.2 .. 6.2 | 6.0 [5.7, 6.4] | 12.4 | 1.30 | 8 / 8 | 1.0 | 1.1 |
| ALPINE | 30 | auto | 10000 | **36.4** | 27.9 .. 36.4 | 35.1 [32.1, 38.1] | 57.9 | 2.20 | 8 / 8 | 1.5 | 1.5 |
| ALPINE | 30 | auto | 100000 | **65.8** | 58.6 .. 70.4 | 65.2 [61.5, 68.8] | 90.4 | 12.15 | 8 / 8 | 3.2 | 4.2 |
| ALPINE | 30 | auto | 1000000 | **71.4** | 65.8 .. 74.1 | 70.7 [67.8, 73.6] | 95.2 | 112.11 | 8 / 8 | 3.6 | 14.6 |
| ALPINE | 30 | fixed 9/0 | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.020 | 2.07 | 8 / 8 | 14.5 | 12.0 |
| ALPINE | 30 | fixed 9/0 | 1000 | **4.2** | 4.0 .. 4.9 | 4.3 [4.0, 4.6] | 15.3 | 1.90 | 8 / 8 | 8.8 | 7.5 |
| ALPINE | 30 | fixed 9/0 | 10000 | **23.9** | 23.5 .. 31.0 | 25.1 [22.7, 27.6] | 60.5 | 3.35 | 8 / 8 | 8.6 | 7.2 |
| ALPINE | 30 | fixed 9/0 | 100000 | **59.2** | 52.3 .. 63.7 | 58.6 [55.1, 62.2] | 84.8 | 13.50 | 8 / 8 | 12.4 | 12.1 |
| ALPINE | 30 | fixed 9/0 | 1000000 | **71.2** | 69.1 .. 73.3 | 71.3 [70.0, 72.6] | 88.0 | 112.34 | 8 / 8 | 10.1 | 22.0 |
| AWGN | 15 | auto | 1 | **0.010** | 0.010 .. 0.010 | 0.010 [0.010, 0.010] | 0.010 | 1.30 | 8 / 8 | 1.0 | 1.0 |
| AWGN | 15 | auto | 1000 | **5.1** | 5.1 .. 5.1 | 5.1 [5.1, 5.1] | 11.5 | 1.56 | 8 / 8 | 4.8 | 4.0 |
| AWGN | 15 | auto | 10000 | **26.7** | 25.8 .. 29.2 | 26.9 [25.8, 27.9] | 43.9 | 2.99 | 8 / 8 | 1.0 | 1.0 |
| AWGN | 15 | auto | 100000 | **53.2** | 39.5 .. 53.8 | 51.2 [46.3, 56.1] | 64.7 | 15.03 | 8 / 8 | 3.0 | 2.6 |
| AWGN | 15 | auto | 1000000 | **56.2** | 53.7 .. 59.6 | 56.3 [54.5, 58.1] | 67.8 | 142.45 | 8 / 8 | 7.9 | 8.8 |
| AWGN | 15 | fixed 2/0 | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.020 | 1.60 | 8 / 8 | 6.0 | 5.0 |
| AWGN | 15 | fixed 2/0 | 1000 | **4.3** | 4.3 .. 4.3 | 4.3 [4.3, 4.3] | 11.5 | 1.86 | 8 / 8 | 9.8 | 8.0 |
| AWGN | 15 | fixed 2/0 | 10000 | **20.0** | 20.0 .. 20.0 | 20.0 [20.0, 20.0] | 28.1 | 4.00 | 8 / 8 | 6.0 | 5.0 |
| AWGN | 15 | fixed 2/0 | 100000 | **30.0** | 30.0 .. 30.0 | 30.0 [30.0, 30.0] | 32.8 | 26.70 | 8 / 8 | 6.0 | 5.0 |
| AWGN | 15 | fixed 2/0 | 1000000 | **31.4** | 31.4 .. 31.4 | 31.4 [31.4, 31.4] | 33.2 | 254.97 | 8 / 8 | 10.0 | 8.0 |
| AWGN | 30 | auto | 1 | **0.010** | 0.010 .. 0.010 | 0.010 [0.010, 0.010] | 0.010 | 1.30 | 8 / 8 | 1.0 | 1.0 |
| AWGN | 30 | auto | 1000 | **6.2** | 6.2 .. 6.2 | 6.2 [6.2, 6.2] | 12.4 | 1.30 | 8 / 8 | 1.0 | 1.0 |
| AWGN | 30 | auto | 10000 | **36.4** | 36.4 .. 36.4 | 36.4 [36.4, 36.4] | 57.9 | 2.20 | 8 / 8 | 1.0 | 1.0 |
| AWGN | 30 | auto | 100000 | **70.4** | 70.4 .. 70.4 | 70.4 [70.4, 70.4] | 90.4 | 11.36 | 8 / 8 | 4.8 | 4.0 |
| AWGN | 30 | auto | 1000000 | **77.7** | 77.7 .. 77.7 | 77.7 [77.7, 77.7] | 95.2 | 102.99 | 8 / 8 | 1.0 | 1.0 |
| AWGN | 30 | fixed 9/0 | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.020 | 2.07 | 8 / 8 | 15.5 | 12.0 |
| AWGN | 30 | fixed 9/0 | 1000 | **4.2** | 4.2 .. 4.2 | 4.2 [4.2, 4.2] | 15.3 | 1.90 | 8 / 8 | 8.6 | 7.0 |
| AWGN | 30 | fixed 9/0 | 10000 | **23.5** | 23.5 .. 24.3 | 23.8 [23.5, 24.2] | 60.5 | 3.40 | 8 / 8 | 8.8 | 7.0 |
| AWGN | 30 | fixed 9/0 | 100000 | **63.7** | 63.7 .. 65.0 | 64.2 [63.6, 64.8] | 84.8 | 12.56 | 8 / 8 | 11.2 | 8.9 |
| AWGN | 30 | fixed 9/0 | 1000000 | **77.2** | 77.0 .. 77.2 | 77.1 [77.0, 77.2] | 88.0 | 103.59 | 8 / 8 | 9.6 | 7.8 |
| STRESS | 25 | auto | 1 | **0.0** | 0.0 .. 0.010 | 0.004 [-0.001, 0.008] | 0.010 | 1.75 | 8 / 8 | 5.6 | 5.1 |
| STRESS | 25 | auto | 1000 | **4.1** | 1.1 .. 6.0 | 3.8 [2.3, 5.3] | 12.4 | 1.97 | 8 / 8 | 3.6 | 4.8 |
| STRESS | 25 | auto | 10000 | **24.9** | 8.7 .. 28.6 | 20.7 [13.6, 27.8] | 57.9 | 3.22 | 8 / 8 | 3.4 | 5.2 |
| STRESS | 25 | auto | 100000 | **35.4** | 26.2 .. 44.0 | 35.0 [29.5, 40.6] | 90.4 | 22.61 | 8 / 8 | 4.5 | 7.4 |
| STRESS | 25 | auto | 1000000 | **38.0** | 35.5 .. 39.6 | 37.7 [36.5, 38.9] | 95.2 | 210.64 | 8 / 8 | 6.0 | 27.0 |
| STRESS | 25 | fixed 6/0 | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.020 | 1.94 | 8 / 8 | 14.1 | 11.8 |
| STRESS | 25 | fixed 6/0 | 1000 | **4.1** | 3.6 .. 4.3 | 4.0 [3.7, 4.3] | 14.1 | 1.98 | 8 / 8 | 10.1 | 9.0 |
| STRESS | 25 | fixed 6/0 | 10000 | **24.3** | 17.4 .. 26.7 | 22.6 [18.8, 26.5] | 47.0 | 3.33 | 8 / 8 | 7.9 | 7.5 |
| STRESS | 25 | fixed 6/0 | 100000 | **43.6** | 35.8 .. 48.6 | 43.3 [39.3, 47.3] | 60.7 | 18.35 | 8 / 8 | 8.5 | 10.5 |
| STRESS | 25 | fixed 6/0 | 1000000 | **45.5** | 41.8 .. 46.9 | 45.1 [43.5, 46.6] | 62.3 | 176.01 | 8 / 8 | 14.9 | 48.4 |
| STRESS | 35 | auto | 1 | **0.0** | 0.0 .. 0.010 | 0.004 [-0.001, 0.008] | 0.010 | 1.75 | 8 / 8 | 5.6 | 5.1 |
| STRESS | 35 | auto | 1000 | **5.0** | 2.6 .. 6.2 | 4.8 [3.7, 5.9] | 12.4 | 1.60 | 8 / 8 | 1.8 | 3.2 |
| STRESS | 35 | auto | 10000 | **26.1** | 12.5 .. 33.7 | 24.6 [18.3, 30.8] | 57.9 | 3.06 | 8 / 8 | 3.8 | 4.8 |
| STRESS | 35 | auto | 100000 | **43.2** | 32.5 .. 56.7 | 44.0 [35.8, 52.2] | 90.4 | 18.69 | 8 / 8 | 4.2 | 7.8 |
| STRESS | 35 | auto | 1000000 | **44.3** | 40.9 .. 47.8 | 44.2 [42.1, 46.4] | 95.2 | 180.57 | 8 / 8 | 5.9 | 34.8 |
| STRESS | 35 | fixed 9/0 | 1 | **0.0** | 0.0 .. 0.0 | 0.0 [0.0, 0.0] | 0.020 | 2.22 | 8 / 8 | 15.6 | 13.2 |
| STRESS | 35 | fixed 9/0 | 1000 | **3.9** | 0.6 .. 5.0 | 3.3 [1.8, 4.8] | 15.3 | 2.05 | 8 / 8 | 11.9 | 10.1 |
| STRESS | 35 | fixed 9/0 | 10000 | **25.2** | 8.8 .. 32.0 | 22.9 [15.8, 30.0] | 60.5 | 3.18 | 8 / 8 | 10.9 | 9.6 |
| STRESS | 35 | fixed 9/0 | 100000 | **50.0** | 37.3 .. 53.5 | 47.6 [42.5, 52.7] | 84.8 | 16.02 | 8 / 8 | 10.8 | 14.2 |
| STRESS | 35 | fixed 9/0 | 1000000 | **54.1** | 51.6 .. 57.3 | 54.2 [52.6, 55.8] | 88.0 | 147.91 | 8 / 8 | 13.2 | 70.9 |
