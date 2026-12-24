Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Streaming loss in goodput terms (task 0056 item 4)

Best-mode goodput of the streaming receiver (thresholds = batch + measured loss) against the batch receiver, 28.3 ksym/s, +50 ppm cells. Mean / max over the Es/N0 span from 1 dB above the lowest batch threshold of the ladder to 1 dB above the highest (where the top mode is reached the loss is 0; the 'edge' column is the loss of the lowest mode in dB = how much earlier the link closes: no goodput at all in that window, a range effect, left out of the percentages). Column: **conservative** = burst + 90 ms (headline), protocol = burst + 53.25 ms in brackets.

| channel | bytes | modes in the ladder | grow mean % | grow max % | 256-only mean % | 256-only max % | edge loss dB grow / 256-only | loss assumed for |
|---|---|---|---|---|---|---|---|---|
| awgn | 1024 | 11 | 0.1 (0.1) | 6.1 (6.9) | 0.1 (0.1) | 6.1 (6.9) | 0.0 / 0.0 | - |
| awgn | 4096 | 11 | 0.5 (0.6) | 9.8 (10.1) | 16.9 (17.1) | 100.0 (100.0) | 0.07 / 2.56 | QPSK 1/2, QPSK 2/3 |
| awgn | 7936 | 11 | 0.9 (0.9) | 15.3 (15.7) | 22.1 (22.4) | 100.0 (100.0) | 0.06 / 2.45 | 16-QAM 1/2, QPSK 1/2, QPSK 2/3, QPSK 3/4, QPSK 5/6 |
| ray13 | 1024 | 1 | 0.0 (0.0) | 0.0 (0.0) | 83.3 (83.3) | 100.0 (100.0) | 1.11 / 6.15 | QPSK 1/2 |
| ray13 | 4096 | 1 | 0.0 (0.0) | 0.0 (0.0) | 84.0 (84.0) | 100.0 (100.0) | 1.11 / 6.15 | QPSK 1/2 |
| ray5 | 1024 | 1 | 0.0 (0.0) | 0.0 (0.0) | 0.0 (0.0) | 0.0 (0.0) | 0.72 / 0.65 | - |
| ray5 | 4096 | 1 | 0.0 (0.0) | 0.0 (0.0) | 0.0 (0.0) | 0.0 (0.0) | 0.72 / 0.65 | QPSK 1/2 |
| rice13 | 1024 | 3 | 0.0 (0.0) | 0.0 (0.0) | 0.0 (0.0) | 0.0 (0.0) | 0.24 / 0.33 | - |
| rice13 | 4096 | 3 | 0.0 (0.0) | 0.0 (0.0) | 22.7 (22.7) | 100.0 (100.0) | 1.11 / 6.15 | - |
| rice5 | 1024 | 3 | 0.0 (0.0) | 0.0 (0.0) | 0.0 (0.0) | 0.0 (0.0) | 0.38 / 0.38 | - |
| rice5 | 4096 | 3 | 0.9 (0.9) | 60.4 (62.0) | 15.1 (15.2) | 100.0 (100.0) | 0.17 / 3.27 | - |

## kbit/s at chosen Es/N0 (conservative column)

| channel | bytes | Es/N0 dB | batch | grow | 256-only |
|---|---|---|---|---|---|
| awgn | 4096 | 5.0 | 23.8 (QPSK 1/2) | 23.8 (QPSK 1/2) | 0.0 (None) |
| awgn | 4096 | 6.0 | 30.7 (QPSK 2/3) | 30.7 (QPSK 2/3) | 0.0 (None) |
| awgn | 4096 | 7.0 | 34.0 (QPSK 3/4) | 34.0 (QPSK 3/4) | 23.8 (QPSK 1/2) |
| awgn | 4096 | 8.0 | 37.3 (QPSK 5/6) | 37.3 (QPSK 5/6) | 23.8 (QPSK 1/2) |
| awgn | 4096 | 9.0 | 37.3 (QPSK 5/6) | 37.3 (QPSK 5/6) | 30.7 (QPSK 2/3) |
| awgn | 4096 | 11.0 | 43.4 (16-QAM 1/2) | 43.4 (16-QAM 1/2) | 37.3 (QPSK 5/6) |
| awgn | 4096 | 19.0 | 80.3 (64-QAM 3/4) | 74.0 (64-QAM 2/3) | 74.0 (64-QAM 2/3) |
| ray5 | 1024 | 14.0 | 18.5 (QPSK 1/2) | 0.0 (None) | 0.0 (None) |
| rice13 | 4096 | 8.0 | 23.8 (QPSK 1/2) | 0.0 (None) | 0.0 (None) |
| rice13 | 4096 | 9.0 | 23.8 (QPSK 1/2) | 23.8 (QPSK 1/2) | 0.0 (None) |
| rice13 | 4096 | 10.0 | 23.8 (QPSK 1/2) | 23.8 (QPSK 1/2) | 0.0 (None) |
| rice13 | 4096 | 11.0 | 23.8 (QPSK 1/2) | 23.8 (QPSK 1/2) | 0.0 (None) |
| rice13 | 4096 | 12.0 | 23.8 (QPSK 1/2) | 23.8 (QPSK 1/2) | 0.0 (None) |
| rice13 | 4096 | 13.0 | 23.8 (QPSK 1/2) | 23.8 (QPSK 1/2) | 0.0 (None) |
| rice5 | 4096 | 12.0 | 23.8 (QPSK 1/2) | 23.8 (QPSK 1/2) | 0.0 (None) |
| rice5 | 4096 | 13.0 | 23.8 (QPSK 1/2) | 23.8 (QPSK 1/2) | 0.0 (None) |
| rice5 | 4096 | 14.0 | 23.8 (QPSK 1/2) | 23.8 (QPSK 1/2) | 0.0 (None) |
