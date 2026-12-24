# Spike results

| record | value |
|---|---|
| date | 2026-11-08T12:05:13Z |
| host | nanopineo |
| uname | Linux nanopineo 6.18.60-current-sunxi #1 SMP Fri Oct 30 12:06:41 UTC 2026 armv7l GNU/Linux |
| image | Armbian 26.11.0-trunk.122 nanopineo Armbian 26.11.0-trunk.122 trixie |
| cpu_model | model name	: ARMv7 Processor rev 5 (v7l) |
| cpu_part | CPU part	: 0xc07 |
| cores | 4 |
| gcc | gcc (Debian 14.2.0-19) 14.2.0 |
| mem | total_MB=484 free_MB=186 available_MB=408 |
| governor | performance |
| freq_start_kHz | 1296000 |
| freq_max_kHz | 1296000 |
| temp_start_mC | 38499 |
| temp_after_single_mC | 40800 |
| temp_after_busy4_mC | 50851 |
| temp_end_mC | 49035 |
| quick | 0 |

## Pass / fail against the performance budget (single core, other cores idle)

| criterion | measured | limit | unit | status |
|---|---:|---:|---|---|
| idle search (noise only), share of one A7 core at 226.4 kS/s | 0.4804 | <= 0.25 | core | FAIL |
| 7936 B 64-QAM 5/6 burst, decode time after the burst | 150.4 | <= 150 | ms | FAIL |
| end of burst to decoded frame at the KISS port (streaming: tail codeword) | 6.107 | <= 50 | ms | PASS |
| whole receiver, idle search plus decoding at 100 % channel occupancy | 0.7695 | <= 2.0 | cores | PASS |
| Viterbi K=7 int16 scalar, steps per second (ADR 0017 needs about 133 k at the top rate) | 6.146e+05 | >= 133000 | steps/s | PASS |
| channel-select FIR 125 taps, samples per second (stream is 226.4 k, must leave room) | 2.046e+06 | >= 1131000 | samples/s | PASS |

Verdict: **not feasible as budgeted (at least one criterion fails): the number needs the owner**. A changed number needs the owner (budget file).

With the other three cores busy (memory and thermal effect):

* idle search (noise only), share of one A7 core at 226.4 kS/s: 0.4899 (FAIL)
* 7936 B 64-QAM 5/6 burst, decode time after the burst: 150.4 (FAIL)
* end of burst to decoded frame at the KISS port (streaming: tail codeword): 6.107 (PASS)
* whole receiver, idle search plus decoding at 100 % channel occupancy: 0.779 (PASS)
* Viterbi K=7 int16 scalar, steps per second (ADR 0017 needs about 133 k at the top rate): 5.877e+05 (PASS)
* channel-select FIR 125 taps, samples per second (stream is 226.4 k, must leave room): 1.872e+06 (PASS)

## Load of one core per second of input (task 0035 item 3)

| case | CPU ms | air / input ms | load of one core | load incl. idle search | real-time margin |
|---|---:|---:|---:|---:|---:|
| idle detector (noise) | 480.4 | 1000 | 0.480 | - | x2.1 |
| impulse case (idle + 7 % more FFT work, task 0034 idle_noise) | 500.8 | 1000 | 0.501 | - | x2.0 |
| decode 250 B, 64-QAM 5/6 28.30 ksym/s | 12.9 | 19 | 0.692 | 1.173 | x0.9 |
| decode 2048 B, 64-QAM 5/6 28.30 ksym/s | 43.3 | 127 | 0.342 | 0.822 | x1.2 |
| decode 250 B, 16-QAM 3/4 14.15 ksym/s | 16.0 | 58 | 0.277 | 0.758 | x1.3 |
| decode 2048 B, 16-QAM 3/4 14.15 ksym/s | 66.1 | 418 | 0.158 | 0.639 | x1.6 |
| decode 250 B, QPSK 1/2 7.08 ksym/s | 36.0 | 317 | 0.113 | 0.594 | x1.7 |
| decode 2048 B, QPSK 1/2 7.08 ksym/s | 225.0 | 2477 | 0.091 | 0.571 | x1.8 |

Not counted: USB / SDR front end, resampling from the device rate, the Python wrapper, KISS framing, header decode, tracking loops, the blanker's event handling; see performance-budget.md.

### Kernels (mode single)

| kernel | value | unit |
|---|---:|---|
| FFT 256 points, naive_radix2 | 22.52 | us / transform |
| FFT 256 points, pffft | 12.75 | us / transform |
| FFT 1024 points, naive_radix2 | 108 | us / transform |
| FFT 1024 points, pffft | 62.93 | us / transform |
| FIR real125_scalar | 1.129 | MS/s (stream needs 0.2264) |
| FIR real125_blocked | 0.7269 | MS/s (stream needs 0.2264) |
| FIR real125_neon | 2.046 | MS/s (stream needs 0.2264) |
| FIR cplx65_scalar | 1.031 | MS/s (stream needs 0.2264) |
| FIR cplx65_planar | 1.267 | MS/s (stream needs 0.2264) |
| Viterbi K=7 f32_scalar | 456.3 | k steps/s (ADR 0017: 133) |
| Viterbi K=7 i16_scalar | 614.6 | k steps/s (ADR 0017: 133) |
| Cholesky + solve 9x9 complex, chol9_f64 | 6.105 | us |
| Cholesky + solve 9x9 complex, chol9_f32 | 4.121 | us |
| complex MAC cmac_f64 | 43.95 | M cmac/s |
| complex MAC cmac_f32 | 68.61 | M cmac/s |
| double / float MAC time ratio | 1.56 | x (1 = no penalty) |

### Compiler flag experiments

| experiment | value | unit |
|---|---:|---|
| complex multiply std_complex_float, -fcx-limited-range off | 50.4 | M mul/s |
| complex multiply std_complex_double, -fcx-limited-range off | 32.6 | M mul/s |
| complex multiply manual_float, -fcx-limited-range off | 77.2 | M mul/s |
| complex multiply std_complex_float, -fcx-limited-range on | 74.3 | M mul/s |
| complex multiply std_complex_double, -fcx-limited-range on | 39.6 | M mul/s |
| dot4096_f32, no fast-math | 244.3 | M/s |
| cfir65_f32, no fast-math | 1.2 | M/s |
| dot4096_f32, -ffast-math | 320.0 | M/s |
| cfir65_f32, -ffast-math | 2.5 | M/s |
| disassembly strict dot_f32 | arch=arm, vmla_vfma_q=0, vmla_vfma_d=0, vmla_vfma_s=1 | |
| disassembly strict cfir_f32 | arch=arm, vmla_vfma_q=0, vmla_vfma_d=0, vmla_vfma_s=2 | |
| disassembly fast dot_f32 | arch=arm, vmla_vfma_q=1, vmla_vfma_d=0, vmla_vfma_s=3 | |
| disassembly fast cfir_f32 | arch=arm, vmla_vfma_q=3, vmla_vfma_d=3, vmla_vfma_s=3 | |
| equalizer training 64x15, plain kernel | 167.0 | us |
| equalizer training 64x15, eigen kernel | 243.1 | us |

### Compile time and peak memory

| program | native s | native MB | cross s | cross MB |
|---|---:|---:|---:|---:|
| pffft_c | - | - | 1.20 | 59 |
| pffft_common_c | - | - | 0.05 | 33 |
| fft | - | - | 0.95 | 97 |
| fir | - | - | 0.94 | 97 |
| viterbi | - | - | 0.91 | 97 |
| linalg | - | - | 1.40 | 116 |
| pipeline | - | - | 2.16 | 129 |
| spin | - | - | 0.10 | 35 |
| vec_strict | - | - | 0.77 | 92 |
| vec_fast | - | - | 0.80 | 92 |
| cmul_strict | - | - | 0.83 | 100 |
| cmul_limited | - | - | 0.84 | 100 |
| eigen_plain | - | - | 0.83 | 94 |
| eigen_eigen | - | - | 6.76 | 413 |

Eigen against plain (cross): compile time x8.1, peak memory x4.4 (413 MB against 94 MB).

