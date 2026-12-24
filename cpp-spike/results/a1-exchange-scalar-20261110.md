# A1 computed fully scalar (task 0063 item 1a), board NanoPi NEO Core H3 at 1296 MHz, 2026-11-10

Build `./build.sh cross-scalar` (`-mcpu=cortex-a7 -mfpu=vfpv4`: no hand NEON, no PFFFT NEON, no auto-vectorisation to NEON; the only q-register code in the binaries is glibc's runtime-dispatched `memchr_neon`). Run `scalar063` on core 1 (core 3 isolated), governor performance, 1296 MHz, 37-41 °C. Raw: `results-20261110-scalar063.txt`. Model and limits as addendum 2 B1 (target 0.70, hard 0.90); ACK decode estimated with the same model (all its components are measured scalar here).

| mode | ksym/s | user B | burst air ms | burst CPU ms | exchange ms | A1 load | sensitivity (data share x2) |
|---|---:|---:|---:|---:|---:|---:|---:|
| QPSK 1/2 | 7.08 | 1 | 51.3 | 26.7 | 104.6 | 0.758 | 1.014 |
| QPSK 1/2 | 7.08 | 64 | 127.2 | 54.3 | 180.5 | 0.714 | 0.840 |
| QPSK 1/2 | 7.08 | 250 | 351.6 | 135.8 | 404.8 | 0.680 | 0.731 |
| QPSK 1/2 | 7.08 | 2048 | 2543.1 | 932.3 | 2596.3 | 0.657 | 0.664 |
| QPSK 1/2 | 7.08 | 7936 | 9707.9 | 3536.2 | 9761.1 | 0.654 | 0.656 |
| 16-QAM 3/4 | 14.15 | 1 | 42.9 | 23.8 | 96.2 | 0.769 | 1.016 |
| 16-QAM 3/4 | 14.15 | 64 | 55.6 | 29.4 | 108.8 | 0.764 | 1.023 |
| 16-QAM 3/4 | 14.15 | 250 | 93.0 | 45.7 | 146.2 | 0.755 | 0.934 |
| 16-QAM 3/4 | 14.15 | 2048 | 458.3 | 205.9 | 511.5 | 0.735 | 0.782 |
| 16-QAM 3/4 | 14.15 | 7936 | 1653.1 | 729.5 | 1706.4 | 0.730 | 0.743 |
| 64-QAM 5/6 | 28.30 | 1 | 40.7 | 23.0 | 94.0 | 0.772 | 1.017 |
| 64-QAM 5/6 | 28.30 | 64 | 44.5 | 25.5 | 97.8 | 0.778 | 1.039 |
| 64-QAM 5/6 | 28.30 | 250 | 55.8 | 32.7 | 109.0 | 0.794 | 1.081 |
| 64-QAM 5/6 | 28.30 | 2048 | 165.4 | 103.4 | 218.6 | 0.864 | 1.017 |
| 64-QAM 5/6 | 28.30 | 7936 | 524.0 | 334.6 | 577.3 | 0.907 | 0.966 |

Base (all the time): gated idle search 0.247 + resampler 0.042 core; ACK decode 22.35 ms per exchange (estimated).
Maximum over all 165 mode x rate x size cases: A1 **0.907** (64-QAM 5/6, 28.30 ksym/s, 7936 B); sensitivity **1.081** (64-QAM 5/6, 28.30 ksym/s, 250 B).

## One NEON kernel at a time (the rest scalar), `--swap KERNEL=cpp-spike/results/results-20261108-simd062.txt`

| configuration | A1 max | case | sensitivity max |
|---|---:|---|---:|
| fully scalar | 0.907 | 64-QAM 5/6, 28.30 ksym/s, 7936 B | 1.081 |
| + NEON Viterbi only | 0.765 | 64-QAM 5/6, 28.30 ksym/s, 1 B | 1.012 |
| + NEON fused channel filter only | 0.882 | 64-QAM 5/6, 28.30 ksym/s, 7936 B | 1.056 |
| + NEON burst matched filter (81 taps at 226.4 kS/s) only | 0.643 | 64-QAM 5/6, 28.30 ksym/s, 7936 B | 0.712 |
| + NEON Viterbi and NEON matched filter | 0.535 | 64-QAM 5/6, 28.30 ksym/s, 1 B | 0.658 |
| reference: everything NEON (task 0062) | 0.424-0.426 | 64-QAM 5/6, 28.30 ksym/s, 1 B | 0.547-0.550 |

Scalar against NEON per kernel on the board: idle second gate B 0.247 vs 0.146 core (fused filter 51.5 vs 26.0 ms, PFFFT scalar); burst matched filter 0.66 vs 3.07 M samples/s; Viterbi 0.47 vs 2.15 M steps/s; resampler 41.6 vs 32.6 ms per s.

**Result:** fully scalar, A1 = 0.907 (64-QAM 5/6, 28.3 ksym/s, 7936 B; sensitivity 1.08) exceeds the hard limit 0.90, so the first port cannot be scalar-only on the H3 for the 64-QAM 5/6 top rung at 28.3 ksym/s. Neither of the two kernels the task names brings it under 0.70 alone (NEON Viterbi 0.765, NEON fused filter 0.882); the single kernel that does is the **burst matched filter** (81-tap real FIR over all burst samples at 226.4 kS/s): 0.643, sensitivity 0.712. Stopped here as the task says: no design.
