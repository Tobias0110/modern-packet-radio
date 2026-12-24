# C++ TX burst build on the board (task 0072 item 5f iii)
Board `nanopineo` (H3, user klaus), idle (load 0.74 at the start: the ssh / sync just before), governor `performance`, 1296 MHz at start, after pass 1 and at the end, 37.4 / 41.2 / 41.5 degC: **no throttling, run valid**. Build `cpp/build.sh cross --simd neon` (armhf, -O3, static; the TX modules are scalar float32, no NEON kernel), tool `cpp/tools/tx_bench.cpp`, script `cpp/tools/run_board_tx.sh` (two passes, the second is the throttling check), log `board_tx0072.log`. **Reused:** the 0070 board procedure and script pattern (`run_board_viterbi.sh`), `tools/nano-board/nano-run`, criterion B of `docs/cpp-port/performance-budget.json` with the spike's TX figures (`performance-budget.md` line 129, `board-spike-20261108.md` C5).

## Time to build a 7936 B burst at 28.3 ksym/s (one core, median of 21, pass 1 / pass 2)
| mode | symbols | build ms | air ms | build / air (core at 100 % TX occupancy) | of which RRC shaping ms |
|---|---|---|---|---|---|
| 0 QPSK 1/2 | 68407 | 128.1 / 129.3 | 2455.4 | 0.052 | 116.4 |
| 3 | 41066 | 78.6 / 78.6 | 1489.3 | 0.053 | 66.9 |
| 6 | 22839 | 47.0 / 50.8 | 845.2 | 0.056 / 0.060 | 37.0 |
| 10 64-QAM 5/6 | 13725 | 30.9 / 30.9 | 523.1 | 0.059 | 22.4 |
All 11 modes in the log: 0.052 ... 0.060 of a core at 100 % TX occupancy; shaping is 72-91 % of the time.

## Against criterion B
The spike's TX instance (proxy, task 0063) was **0.055 core at 100 % occupancy without the rate adapter, 0.099 with it**; RX next to it x1.014 (limit 1.10), sum about 0.53 cores (limit 2.0). The ported build function costs the same as the proxy (0.052-0.060), so the TX instance with the 192 kS/s adapter stays at about 0.10 core and the sum at about 0.53 cores. **No NEON shaping kernel is needed** (none written). The RX growth ratio of B itself was not re-measured (needs the full concurrent RX/TX run; the TX load next to the receiver is unchanged against the spike's measurement).
Latency note: the burst is built before transmission (batch); 31 ms (64-QAM 5/6) to 128 ms (QPSK 1/2) for a full 7936 B burst. If that delay before a data burst matters for the exchange timing, the shaping can stream block by block behind the I2S writer (same function per block, rule 1); not needed for B.
