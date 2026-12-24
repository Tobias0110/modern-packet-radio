# PFFFT against our scalar radix-2 FFT on the board (task 0074 item 3d)

Written for: task 0074 item 3d, review package 0074 (PFFFT wrapper), performance budget (module FFT, criterion A / idle search).
Reused: `cpp/tools/rx_bench.cpp` (fft mode, extended with `--ref` for the scalar reference kernel), the log layout of `cpp/tools/run_board_rx.sh`, helpers `tools/nano-board/`, the spike numbers (PFFFT 1024: 62.9 scalar / 59.0 NEON us).

Run: board `nanopineo` (idle: load 0.58 at start, no station / radio process), governor `performance`, 1296 MHz before, after pass 1 and after pass 2, temperature 39.0 degC before, 42.0 after pass 1, 43.1 after pass 2: no throttling, nothing discarded. One core, median of 31 repetitions x 200 calls, two passes (values below: pass 1 / pass 2). Builds: `cpp/build.sh cross --simd neon` (PFFFT NEON, `-DPFFFT_ENABLE_NEON`) and `cross --simd none` (PFFFT scalar, `-DPFFFT_SIMD_DISABLE`), both `-O3 -mcpu=cortex-a7 -mfpu=neon-vfpv4`. Log: `board_fft0074a.log`; script `cpp/tools/run_board_fft.sh`. The scalar radix-2 kernel is the same code in both builds (second column pair = the two builds' timings of it).

Microseconds per forward transform (complex float32, median):

| N | scalar radix-2 | PFFFT scalar | PFFFT NEON | speed-up PFFFT scalar | speed-up PFFFT NEON |
|---|---|---|---|---|---|
| 64 | 6.70 / 6.70 (none build 6.70 / 7.03) | 2.64 / 2.64 | 2.50 / 2.50 | 2.5x | 2.7x |
| 128 | 15.15 / 15.14 (15.13 / 15.67) | 6.28 / 6.28 | 5.54 / 5.54 | 2.4x | 2.7x |
| 256 | 33.78 / 33.78 (33.78 / 35.87) | 12.82 / 12.82 | 11.85 / 11.85 | 2.6x | 2.9x |
| 1024 | 164.5 / 166.0 (165.9 / 164.8) | 63.6 / 64.3 | 58.9 / 59.2 | 2.6x | 2.8x |
| 2048 | 362.8 / 369.3 (363.8 / 369.8) | 153.1 / 153.6 | 142.1 / 140.7 | 2.4x | 2.6x |
| coarse batch 481 x 128 (zero-padded from 64), ms | 7.47 / 7.47 (7.72 / 7.47) | 3.17 / 3.38 | 2.82 / 2.82 | 2.3x | 2.6x |

Speed-ups use the NEON build's scalar column and the better pass. Compared with the spike: PFFFT 1024 58.9 / 59.2 us NEON (spike 59.0) and 63.6 / 64.3 us scalar (spike 62.9): the wrapper adds nothing measurable (aligned arrays, no copy). Our scalar radix-2 FFT at 1024 is 164.5 us (task 0073: 164.6).

Reading: PFFFT is 2.4 to 2.9 times faster than our scalar kernel; NEON gains only 5 to 12 % over PFFFT's scalar code on the A7 (N = 64: 5 %, N = 128: 12 %). The coarse batch (the many-row case of the search) drops from 7.5 ms to 2.8 ms (NEON) or 3.2 - 3.4 ms (scalar PFFFT); the PFFFT scalar build is the one whose pass 2 value moved most (3.17 -> 3.38 ms, 7 %).
