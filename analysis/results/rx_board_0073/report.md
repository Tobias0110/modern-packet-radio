# C++ RX front end on the board (task 0073 item 5e)
Board `nanopineo` (H3), idle (load 0.23), governor `performance`, 1296 MHz at start, after pass 1 and after pass 2, 37.5 / 39.6 / 40.4 degC: **no throttling, run valid**. Build `cpp/build.sh cross --simd neon` (armhf -O3 static; every RX module and the FFT are scalar float32: no NEON kernel exists yet), tool `cpp/tools/rx_bench.cpp`, script `cpp/tools/run_board_rx.sh` (two passes), log `board_rx0073.log`. **Reused:** the 0070 / 0072 board procedure, `tools/nano-board/nano-run`, the spike's figures (`docs/cpp-port/board-spike-20261108.md` A2 and item 1) and `performance-budget.json`.

## Per call (median of 21, pass 1 / pass 2)
| stage | time |
|---|---|
| FFT 64 / 128 / 256 / 1024 / 2048 points | 6.7 / 15.2 / 33.8 / 164.6 / 364-369 us (285-311 Mflop/s by 5 N log2 N) |
| coarse batch 481 x (64 -> 128) FFTs | 7.48 ms |
| decimate (81 taps, 4:1) | 35.4 / 34.7 ms per s of input |
| power edges | 7.7 / 7.0 ms per s of input |
| rank (2 x 2048 FFT) / coarse / fine / search_edge / refine | 1.41 / 1.17 ms, 10.1 / 9.6 ms, 0.81 ms, 37.9 / 34.8 ms, 8.2 / 8.0 ms |
| **detect, 1 s of noise (ungated: decimate + edges + every search; 12 power edges per s)** | **416 ms per s = 0.416 core** |

## Against the budget
* **Idle search (criterion `idle_search` <= 0.25 core, ungated): 0.416 core: FAIL, as in the spike** (spike ungated 0.480 with PFFFT, 0.459 with PFFFT NEON). The port is 13 % below the spike's measured idle second. The budget's answer is unchanged: **gate B** (stage 12, the next module; the spike's gated projection 0.11-0.15 core) and the fused filter; A1 (0.426 core, conforming traffic) was measured with the gated search, which is not ported yet, so A1 is not re-measured here.
* **FFT: the number asks for a faster FFT.** Our scalar radix-2 is 164.6 us at 1024 points against the spike's naive radix-2 108 us and PFFFT 62.9 us (scalar build) / 59.0 us (NEON); PFFFT's NEON path adds only 7 %. Per noise edge the FFTs are a large part of `search_edge` (coarse batch 7.5 ms of 35-38 ms). Options for the owner: (a) confirm the PFFFT licence (FFTPACKv5 BSD-style + MIT `sse2neon.h`, `cpp-spike/third_party/pffft/LICENSE.txt`) and use it behind the existing FFT interface (2.6x at 1024 points), or (b) a better FFT of our own (radix-4 / split-radix, precomputed per-stage twiddles), scalar first. **No NEON kernel was written.**
* Decimator 35 ms per s scalar: the fused 125-tap filter of the idle path replaces it (spike scalar 51.6 ms, NEON projection about 28 ms); measured when stage 1' is ported.
