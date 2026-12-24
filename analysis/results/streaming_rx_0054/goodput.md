Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
Burst 524.0 ms (7936 B, 64-QAM 5/6, 28.3 ksym/s); exchange = burst + overhead + max(0, D - ta/2), ta = 14.2 ms.

| scenario (D = time from end of burst to ACK start) | D ms | conservative kbit/s | protocol kbit/s |
|---|---|---|---|
| no decode wait (ideal, today's tables) | 0.0 | 103.4 | 110.0 |
| streaming: tail latency 0.4 ms air time + 6 ms Viterbi of the last codeword (C++ estimate) | 6.4 | 103.4 | 110.0 |
| batch, C++ NEON (performance-budget: 60-100 ms, use 80) | 80.0 | 92.4 | 97.6 |
| batch, C++ scalar (240-280 ms, use 260) | 260.0 | 73.2 | 76.5 |
| batch, Python (measured 0.3 s after the burst) | 340.0 | 67.0 | 69.8 |
