# Pinned reruns: the baseline in the product configuration (task 0076 item 4, before the speed-ups)

Written for: the project owner and Matthias.

**Batch decode, test configuration: not an accepted goodput; the product needs streaming (owner 2026-11-21).** (task 0077 item 1; the h3 batch numbers below describe the batch decoder as a test configuration.)
Reused: `cpp/tools/run_board_{demod,idle,tx,fft}.sh` (now pinned through `cpp/tools/board_placement.sh`, item 1), the binaries of the committed state 8a4f579 (`cpp/build.sh cross --simd neon` and `--simd none`, build dir `cpp/build-base0076`: FFT matched filter, the 0075 demodulator, before the large-FFT change of item 2), the unpinned logs of tasks 0074 / 0075 for the comparison.

**Placement** (read from the board into every log header, `board_base0076.log`): demodulator, idle chain and FFT bench on **core 3**, TX build on **core 2**, each **SCHED_FIFO 70** (RX / TX in step 8a of `image/nanopi/jitter-matrix.md`; rtprio limit 80, no sudo needed); kernel arguments `isolcpus=2-3 irqaffinity=0-1` (`/sys/devices/system/cpu/isolated` 2-3); RT runtime 950 000 us per 1 000 000; governor `performance`, 1296 MHz at start, after each pass and at the end of every run; 29-43 degC; load at start 0.18 / 0.04 / 0.01 / 0.27 (the board waited by itself for < 0.25). Neighbours: none (each benchmark alone; the whole-receiver case with neighbours follows in item 4b). **Product configuration: yes.**

## Result in four lines
1. **Long calls are about 5 % slower pinned**, short calls are unchanged or 2-10 % faster. The long-call factor is 1.04-1.08 (7936 B QPSK 1/2: 1818 -> 1911 ms; recorded noise in the idle chain 0.231 -> 0.245 core), which is 1 / 0.95: a SCHED_FIFO thread at full load gets 950 ms per second (RT throttling), and only calls that last more than a few hundred ms are reliably hit. In the product the RX thread decoding a long burst at full load is throttled the same way, so **the pinned numbers are the ones that count** (the unpinned SCHED_OTHER runs were not throttled). Short calls gain from the isolated core (header-only candidate 19.2 -> 17.3 ms).
2. **Decode model:** the demodulator stays 2-5.6 x the decode model of the h3 presets; the pinned fit replaces the 0075 proposal (item 7, `analysis/results/decode_model_0076/`).
3. **Idle chain with the adapter (gate B):** 0.194 / 0.252 / 0.272 core at 12 / 27 / 31 edges/s (unchanged within 0.6 %), **recorded noise 0.265** (0.251 unpinned: the long 3.5 s input is throttled). Without the adapter: 0.173 / 0.231 / 0.251 / 0.245.
4. **TX build** (core 2) and **FFT bench** (core 3): unchanged within 2 % (short calls). TX fit pinned: t0 1.506 ms, t1 83.3 ns/bit, t2 1.780 / 3.384 / 6.625 us/symbol (unpinned 1.524 / 84.6 / 1.788 / 3.406 / 6.655); no change of the presets needed (< 1.6 %).

## Demodulator core (median of 5, pass 1; pass 2 within 10.6 %)
| size, rate | mode | unpinned 0075 ms | pinned ms | pinned / unpinned | pinned / air |
|---|---:|---:|---:|---:|---:|
| 7936 B, rate 0 | 0 | 1817.5 | 1910.9 | 1.051 | 0.778 |
| 7936 B, rate 0 | 10 | 314.8 | 313.8 | 0.997 | 0.600 |
| 7936 B, rate 1 | 0 | 1997.0 | 2078.9 | 1.041 | 0.427 |
| 7936 B, rate 1 | 10 | 352.7 | 350.0 | 0.992 | 0.347 |
| 7936 B, rate 2 | 0 | 2353.2 | 2459.4 | 1.045 | 0.253 |
| 7936 B, rate 2 | 10 | 422.3 | 418.6 | 0.991 | 0.212 |
| 2048 B, rate 0 | 0 | 410.6 | 408.3 | 0.994 | 0.615 |
| 2048 B, rate 0 | 10 | 90.7 | 88.8 | 0.980 | 0.540 |
| 2048 B, rate 1 | 0 | 462.0 | 456.6 | 0.988 | 0.354 |
| 2048 B, rate 1 | 10 | 100.6 | 98.2 | 0.976 | 0.337 |
| 2048 B, rate 2 | 0 | 548.4 | 591.6 | 1.079 | 0.233 |
| 2048 B, rate 2 | 10 | 120.2 | 117.7 | 0.979 | 0.216 |
| 512 B, rate 0 | 0 | 104.3 | 102.2 | 0.980 | 0.519 |
| 512 B, rate 0 | 10 | 39.8 | 37.9 | 0.952 | 0.534 |
| 512 B, rate 1 | 0 | 117.6 | 115.6 | 0.983 | 0.325 |
| 512 B, rate 1 | 10 | 42.6 | 40.6 | 0.953 | 0.390 |
| 512 B, rate 2 | 0 | 141.4 | 139.1 | 0.983 | 0.207 |
| 512 B, rate 2 | 10 | 47.3 | 45.2 | 0.955 | 0.265 |
| header-only | - | 19.2 | 17.3 | 0.900 | |

## Idle chain, gate B, core fraction (both passes)
| input | adapter | unpinned 0075 (after 2d) | pinned |
|---|---|---:|---:|
| 12 edges/s | none / 192 / 150 kS/s | 0.174 / 0.195 / 0.199 | 0.173 / 0.194 / 0.194 |
| 27 edges/s | none / 192 / 150 | 0.233 / 0.254 / 0.258 | 0.231 / 0.252 / 0.253 |
| 31 edges/s | none / 192 / 150 | 0.252 / 0.274 / 0.278 | 0.251 / 0.272 / 0.272 |
| recorded noise (3.5 s) | none / 192 / 150 | 0.231 / 0.251 / 0.257 | **0.245 / 0.265 / 0.265** |

## FFT (us per transform, core 3 against 0074 unpinned)
PFFFT NEON 1024: 58.9 -> 57.8, 2048: 142.1 -> 138.8; scalar radix-2 1024: 164.5 -> 164.3; all sizes within 2.3 %. The large sizes of the ramp search (8192..131072) are measured with the item-2 build (`analysis/results/fft_board_0076/report.md`).

## After item 2 (run B)

**Placement** (`board_runB0076.log`, sections `demod_neon`, `demod_none`, `idle`, `fft`, `stages_after`, `a1`; 2026-11-21 13:04 - 14:06): every section on **core 3, SCHED_FIFO 70** (the a1 section: core 2 neighbours, see `analysis/results/a1_board_0076/report.md`), kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1`, RT runtime 950 000 / 1 000 000 us, governor `performance`, **1296 MHz at every one of the 18 readings (no throttling)**; temperature at start 27.6 (demod NEON), 29.7 (demod scalar), 28.4 (idle), 27.7 (fft), 28.3 (stages), 28.0 degC (a1), highest reading 42.3 degC (end of the a1 pass 2); load average (1 min) at start 0.04 - 0.09. **Product configuration: yes.** Binary: the build after item 2 (`FftBank`: PFFFT for the 8192 .. 131 072-point ramp FFT of the tracker, |X|^2 argmax); "before" is `board_base0076.log` (NEON build) and `board_runA0076.log` section `demod_none` (scalar build), the binaries of the state before item 2. The **TX build was not rerun**: no TX code changed in item 2, the TX fit above (t0 1.506 ms, t1 83.3 ns/bit, t2 1.780 / 3.384 / 6.625 us/symbol) stays the pinned value.

### Demodulator core, NEON build (median of 5, pass 1; every cell decoded)

| size, rate | mode | unpinned 0075 ms | pinned before ms | pinned after ms | after / before | after / unpinned | after / air |
|---|---:|---:|---:|---:|---:|---:|---:|
| 7936 B, rate 0 | 0 | 1817.5 | 1910.9 | 1627.6 | 0.852 | 0.896 | 0.663 |
| 7936 B, rate 0 | 10 | 314.8 | 313.8 | 282.7 | 0.901 | 0.898 | 0.540 |
| 7936 B, rate 1 | 0 | 1997.0 | 2078.9 | 1806.3 | 0.869 | 0.905 | 0.371 |
| 7936 B, rate 1 | 10 | 352.7 | 350.0 | 320.3 | 0.915 | 0.908 | 0.318 |
| 7936 B, rate 2 | 0 | 2353.2 | 2459.4 | 2157.5 | 0.877 | 0.917 | 0.222 |
| 7936 B, rate 2 | 10 | 422.3 | 418.6 | 389.7 | 0.931 | 0.923 | 0.197 |
| 2048 B, rate 0 | 0 | 410.6 | 408.3 | 343.9 | 0.842 | 0.837 | 0.518 |
| 2048 B, rate 0 | 10 | 90.7 | 88.8 | 86.6 | 0.975 | 0.955 | 0.526 |
| 2048 B, rate 1 | 0 | 462.0 | 456.6 | 390.3 | 0.855 | 0.845 | 0.302 |
| 2048 B, rate 1 | 10 | 100.6 | 98.2 | 96.2 | 0.979 | 0.956 | 0.330 |
| 2048 B, rate 2 | 0 | 548.4 | 591.6 | 528.2 | 0.893 | 0.963 | 0.208 |
| 2048 B, rate 2 | 10 | 120.2 | 117.7 | 115.4 | 0.980 | 0.960 | 0.212 |
| 512 B, rate 0 | 0 | 104.3 | 102.2 | 95.8 | 0.938 | 0.918 | 0.487 |
| 512 B, rate 0 | 10 | 39.8 | 37.9 | 38.6 | 1.017 | 0.970 | 0.544 |
| 512 B, rate 1 | 0 | 117.6 | 115.6 | 109.0 | 0.943 | 0.927 | 0.307 |
| 512 B, rate 1 | 10 | 42.6 | 40.6 | 41.3 | 1.018 | 0.969 | 0.397 |
| 512 B, rate 2 | 0 | 141.4 | 139.1 | 132.8 | 0.955 | 0.939 | 0.197 |
| 512 B, rate 2 | 10 | 47.3 | 45.2 | 46.2 | 1.021 | 0.976 | 0.271 |
| **header-only** | - | 19.2 | 17.3 | **19.1** | **1.106** | 0.995 | 0.490 |

Over all 100 cells of the table the ratio after / before is 0.842 - 1.107 (median 0.948). The m0 bursts of 2048 B and 7936 B gain 11 - 16 % (7936 B QPSK 1/2: **1910.9 -> 1627.6 ms, -283 ms, board / air 0.778 -> 0.663**; 2048 B QPSK 1/2: 408.3 -> 343.9 ms); the m10 cells gain 2 - 10 %, the 512 B m10 cells **lose 1.7 - 2.1 % (+0.7 to +0.9 ms)**.

**Header-only gets slower: 17.26 -> 19.10 ms (pass 2: 17.30 -> 19.08 ms; scalar build 17.62 -> 19.40 ms, pass 2 17.55 -> 19.31 ms), +1.8 ms or +10.6 % in all four comparisons, with the same 5 repetitions and spread below 0.5 %.** This is the ACK path (header-only burst). The log does not show the reason; the run before and after differ only by item 2 (the FftBank is created in `create()`), and the 512 B m10 cells (+0.7 ms) point the same way, so a fixed cost per call that item 2 added is a candidate, not a finding. It is reported for the owner / Matthias decision; nothing was changed.

### Demodulator core, scalar build (`--simd none`; before = `board_runA0076.log` `demod_none`, after = `board_runB0076.log` `demod_none`; pass 1)

| size, rate | mode | pinned before ms | pinned after ms | after / before | scalar after / NEON after |
|---|---:|---:|---:|---:|---:|
| 7936 B, rate 0 | 0 | 1977.5 | 1664.3 | 0.842 | 1.023 |
| 7936 B, rate 0 | 10 | 373.2 | 345.7 | 0.926 | 1.223 |
| 7936 B, rate 2 | 0 | 2567.1 | 2207.1 | 0.860 | 1.023 |
| 2048 B, rate 0 | 0 | 425.1 | 372.5 | 0.876 | 1.083 |
| 2048 B, rate 0 | 10 | 104.3 | 102.1 | 0.979 | 1.180 |
| 512 B, rate 0 | 0 | 107.4 | 100.2 | 0.933 | 1.046 |
| 512 B, rate 0 | 10 | 42.2 | 43.0 | 1.018 | 1.114 |
| header-only | - | 17.6 | 19.4 | 1.101 | 1.016 |

The scalar build gains like the NEON build (the ramp FFT is PFFFT scalar there: 62.3 ms against radix-2 131 ms at 131 072 points, `fft_board_0076/report.md`); the scalar build is 2 - 22 % slower than the NEON build, as before (QPSK 1/2 7936 B: 1.023).

### Idle chain with the adapter, gate B, core fraction (both passes; unchanged)

| input | adapter none / 192 / 150 kS/s, pinned before | pinned after (run B) | largest difference |
|---|---:|---:|---:|
| 12 edges/s | 0.173 / 0.194 / 0.194 | 0.173 / 0.194 / 0.195 | 0.0008 |
| 27 edges/s | 0.231 / 0.252 / 0.253 | 0.232 / 0.253 / 0.253 | 0.0010 |
| 31 edges/s | 0.251 / 0.272 / 0.272 | 0.252 / 0.272 / 0.273 | 0.0011 |
| recorded noise (3.5 s) | 0.245 / 0.265 / 0.265 | 0.245 / 0.265 / 0.265 | 0.0009 |

(pass 1 / pass 2 pairs: for example 27 edges/s, 192 kS/s: 0.2524 / 0.2529 before, 0.2528 / 0.2526 after.) The idle chain does not use the ramp FFT (it runs before any decode), so it is unchanged as expected: all 24 values (4 inputs x 3 adapters x 2 passes) within 0.0011 core of the baseline. The criterion of row 1 (idle <= 0.25) is still missed at 27 and 31 edges/s with the adapter (0.253 / 0.272) and with the recorded noise (0.265), as in the baseline.

### FFT bench

The large sizes of the ramp search (8192 .. 131 072) and the PFFFT / radix-2 decision are in `analysis/results/fft_board_0076/report.md` section 5; the sizes up to 4096 are within 5 % of the first pinned run (PFFFT NEON 1024: 59.7 / 60.4 us against 57.8 before, 2048: 140.9 / 141.4 against 138.8; radix-2 1024 164.3 against 164.3).

### Checks of run B

* No `#warning` / `#error` line; 1296 MHz at every reading; no cell failed to decode (100 + 100 cells, NEON and scalar).
* **Pass-to-pass differences above 10 %** (pass 1 median of 5 against pass 2): NEON build 4 cells: 7936 B r1 m7 (516.5 / 465.2 ms, 11.0 %), 7936 B r1 m8 (462.2 / 411.0 ms, 12.5 %), 2048 B r0 m9 (92.6 / 104.9 ms, 11.7 %), 2048 B r0 m10 (86.6 / 96.4 ms, 10.2 %); scalar build 2 cells: 7936 B r0 m7 (530.8 / 482.2 ms, 10.1 %), 7936 B r1 m9 (459.8 / 411.3 ms, 11.8 %). The baseline run had at most 9.6 % (NEON) and 10.5 % (scalar build, run A). Only 2048 B r0 m10 is a key cell of the tables above: pass 1 gives 86.6 ms (ratio 0.975 to the before run), pass 2 gives 96.4 ms (before: 88.8 ms), so no gain can be claimed there; **the small gains at m10 (2 - 10 %) are inside this noise**, the gains at m0 are not (each of the five key stage-split cells agrees within 1.1 % between the passes).

Goodput: 0 kbit/s (measurements only); the call times above feed the decode model refit already committed (a727f99).
