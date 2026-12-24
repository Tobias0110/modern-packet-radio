# Spike results

| record | value |
|---|---|
| date | 2026-11-08T17:43:25Z |
| host | nanopineo |
| uname | Linux nanopineo 6.18.60-current-sunxi #1 SMP Fri Oct 30 12:06:41 UTC 2026 armv7l GNU/Linux |
| image | Armbian 26.11.0-trunk.122 nanopineo Armbian 26.11.0-trunk.122 trixie |
| cpu_model | model name	: ARMv7 Processor rev 5 (v7l) |
| cpu_part | CPU part	: 0xc07 |
| cores | 4 |
| gcc | gcc (Debian 14.2.0-19) 14.2.0 |
| mem | total_MB=484 free_MB=170 available_MB=398 |
| governor | performance |
| freq_start_kHz | 1296000 |
| freq_max_kHz | 1296000 |
| temp_start_mC | 43827 |
| temp_after_single_mC | 65383 |
| temp_after_busy4_mC | 53637 |
| temp_end_mC | 54121 |
| quick | 0 |

## Pass / fail against the performance budget (single core, other cores idle)

| criterion | measured | limit | unit | status |
|---|---:|---:|---|---|
| idle search (noise only), share of one A7 core at 226.4 kS/s | 0.4633 | <= 0.25 | core | info (superseded): FAIL |
| 7936 B 64-QAM 5/6 burst, decode time after the burst | 151.1 | <= 150 | ms | info (superseded): FAIL |
| end of burst to decoded frame at the KISS port (streaming: tail codeword) | 6.907 | <= 50 | ms | info (superseded): PASS |
| whole receiver, idle search plus decoding at 100 % channel occupancy | 0.7539 | <= 2.0 | cores | info (superseded): PASS |
| Viterbi K=7 int16 scalar, steps per second (ADR 0017 needs about 133 k at the top rate) | 6.125e+05 | >= 133000 | steps/s | PASS |
| channel-select FIR 125 taps, samples per second (stream is 226.4 k, must leave room) | 2.039e+06 | >= 1131000 | samples/s | PASS |
| A sustained load of the receiver instance on one core (max over the load-table cases: gated idle search plus back-to-back bursts, NEON Viterbi) | 0.7556 | <= 0.9 | core | info (superseded): PASS (above the target 0.7) |
| B receiver instance load concurrent (TX instance on a second core, two cores busy) over alone | 1.018 | <= 1.1 | ratio | PASS (tight) |
| B sum of receiver and transmitter instances | 0.381 | <= 2.0 | cores | PASS |
| C last 500 B codeword decoded plus mdm_tx_build_ack (8832 samples) after the end of a burst | 3.548 | <= 8 | ms | PASS |
| D scheduling jitter, 99.99 % of 1 ms wake-ups late by at most (SCHED_FIFO, three cores busy, 10 min) | 1912 | <= 1000 | us | info (superseded): FAIL |
| D scheduling jitter, maximum lateness | 4354 | <= 3000 | us | info (superseded): FAIL |
| A1 receiver load, conforming traffic: gated idle search + resampler + (data burst + ACK decode) per exchange (burst + 53.25 ms), max over modes, rates and sizes down to the smallest burst (cpp-spike/a1_exchange.py) | 0.4258 | <= 0.9 | core | PASS |
| A1 sensitivity line: share of airtime carrying the data burst doubled (collisions, retries) | 0.5505 | <= 0.9 | core | PASS |
| A2 recovery after a flood of worst-cost bursts at 1.3 x real time: backlog back to zero (bench_overload; the proxy is not the receiver) | 326.8 | <= 1000 | ms | PASS |
| D1 ACK chain, end of burst to ACK start: I2S RX period + maximum wake-up jitter + tail codeword and ACK build (C) + I2S TX period; chip filter delays UNKNOWN and not included | 9.242 | <= 14 | ms | PASS |
| D2 no I2S xruns in a 1 h run with the chosen period and rings >= 20 ms (needs the I2S loopback or the SX1255; not measurable yet) | - | <= 0 | xruns/h | n/a |

Verdict: **incomplete (a criterion could not be evaluated)**. A changed number needs the owner (budget file).

With the other three cores busy (memory and thermal effect):

* idle search (noise only), share of one A7 core at 226.4 kS/s: 0.4625 (info (superseded): FAIL)
* 7936 B 64-QAM 5/6 burst, decode time after the burst: 151.4 (info (superseded): FAIL)
* end of burst to decoded frame at the KISS port (streaming: tail codeword): 6.907 (info (superseded): PASS)
* whole receiver, idle search plus decoding at 100 % channel occupancy: 0.7536 (info (superseded): PASS)
* Viterbi K=7 int16 scalar, steps per second (ADR 0017 needs about 133 k at the top rate): 5.806e+05 (PASS)
* channel-select FIR 125 taps, samples per second (stream is 226.4 k, must leave room): 1.872e+06 (PASS)
* A sustained load of the receiver instance on one core (max over the load-table cases: gated idle search plus back-to-back bursts, NEON Viterbi): 0.756 (info (superseded): PASS (above the target 0.7))
* D scheduling jitter, 99.99 % of 1 ms wake-ups late by at most (SCHED_FIFO, three cores busy, 10 min): 1912 (info (superseded): FAIL)
* D scheduling jitter, maximum lateness: 4354 (info (superseded): FAIL)
* A2 recovery after a flood of worst-cost bursts at 1.3 x real time: backlog back to zero (bench_overload; the proxy is not the receiver): 326.8 (PASS)

## Load of one core per second of input: ungated idle search, scalar Viterbi (task 0035 item 3)

| case | CPU ms | air / input ms | load of one core | load incl. idle search | real-time margin |
|---|---:|---:|---:|---:|---:|
| idle detector (noise) | 463.3 | 1000 | 0.463 | - | x2.2 |
| impulse case (idle + 7 % more FFT work, task 0034 idle_noise) | 482.3 | 1000 | 0.482 | - | x2.1 |
| decode 250 B, 64-QAM 5/6 28.30 ksym/s | 14.3 | 19 | 0.767 | 1.230 | x0.8 |
| decode 2048 B, 64-QAM 5/6 28.30 ksym/s | 54.4 | 127 | 0.429 | 0.892 | x1.1 |
| decode 250 B, 16-QAM 3/4 14.15 ksym/s | 17.4 | 58 | 0.303 | 0.766 | x1.3 |
| decode 2048 B, 16-QAM 3/4 14.15 ksym/s | 77.9 | 418 | 0.187 | 0.650 | x1.5 |
| decode 250 B, QPSK 1/2 7.08 ksym/s | 37.8 | 317 | 0.119 | 0.583 | x1.7 |
| decode 2048 B, QPSK 1/2 7.08 ksym/s | 240.2 | 2477 | 0.097 | 0.560 | x1.8 |

## Load of one core per second of input: fused filter + gate B, NEON Viterbi (task 0061, criterion A)

| case | CPU ms | air / input ms | load of one core | load incl. idle search | real-time margin |
|---|---:|---:|---:|---:|---:|
| idle detector (noise), fused filter + gate B | 163.8 | 1000 | 0.164 | - | x6.1 |
| impulse case (idle + 7 % more FFT work, task 0034 idle_noise) | 167.4 | 1000 | 0.167 | - | x6.0 |
| decode 250 B, 64-QAM 5/6 28.30 ksym/s | 11.0 | 19 | 0.592 | 0.756 | x1.3 |
| decode 2048 B, 64-QAM 5/6 28.30 ksym/s | 27.8 | 127 | 0.220 | 0.383 | x2.6 |
| decode 250 B, 16-QAM 3/4 14.15 ksym/s | 14.2 | 58 | 0.246 | 0.410 | x2.4 |
| decode 2048 B, 16-QAM 3/4 14.15 ksym/s | 51.3 | 418 | 0.123 | 0.287 | x3.5 |
| decode 250 B, QPSK 1/2 7.08 ksym/s | 34.6 | 317 | 0.109 | 0.273 | x3.7 |
| decode 2048 B, QPSK 1/2 7.08 ksym/s | 213.7 | 2477 | 0.086 | 0.250 | x4.0 |

* maximum load, ungated idle + scalar Viterbi: 1.23 core
* jitter scheduling class: sched_fifo_80 
* tail + ACK variant: neon 

Not counted: USB / SDR front end, resampling from the device rate, the Python wrapper, KISS framing, header decode, tracking loops, the blanker's event handling; see performance-budget.md.

### Kernels (mode single)

| kernel | value | unit |
|---|---:|---|
| FFT 256 points, naive_radix2 | 22.53 | us / transform |
| FFT 256 points, pffft | 11.8 | us / transform |
| FFT 1024 points, naive_radix2 | 108.5 | us / transform |
| FFT 1024 points, pffft | 58.23 | us / transform |
| FIR real125_scalar | 1.127 | MS/s (stream needs 0.2264) |
| FIR real125_blocked | 0.7275 | MS/s (stream needs 0.2264) |
| FIR real125_neon | 2.039 | MS/s (stream needs 0.2264) |
| FIR cplx65_scalar | 1.03 | MS/s (stream needs 0.2264) |
| FIR cplx65_planar | 1.205 | MS/s (stream needs 0.2264) |
| Viterbi K=7 f32_scalar | 455.2 | k steps/s (ADR 0017: 133) |
| Viterbi K=7 i16_scalar | 612.5 | k steps/s (ADR 0017: 133) |
| Cholesky + solve 9x9 complex, chol9_f64 | 6.108 | us |
| Cholesky + solve 9x9 complex, chol9_f32 | 4.118 | us |
| complex MAC cmac_f64 | 44.08 | M cmac/s |
| complex MAC cmac_f32 | 67.58 | M cmac/s |
| double / float MAC time ratio | 1.53 | x (1 = no penalty) |

### Compiler flag experiments

| experiment | value | unit |
|---|---:|---|
| complex multiply std_complex_float, -fcx-limited-range off | 50.5 | M mul/s |
| complex multiply std_complex_double, -fcx-limited-range off | 32.6 | M mul/s |
| complex multiply manual_float, -fcx-limited-range off | 69.3 | M mul/s |
| complex multiply std_complex_float, -fcx-limited-range on | 74.5 | M mul/s |
| complex multiply std_complex_double, -fcx-limited-range on | 39.6 | M mul/s |
| dot4096_f32, no fast-math | 256.6 | M/s |
| cfir65_f32, no fast-math | 1.2 | M/s |
| dot4096_f32, -ffast-math | 393.7 | M/s |
| cfir65_f32, -ffast-math | 2.5 | M/s |
| disassembly strict dot_f32 | arch=arm, vmla_vfma_q=0, vmla_vfma_d=0, vmla_vfma_s=1 | |
| disassembly strict cfir_f32 | arch=arm, vmla_vfma_q=0, vmla_vfma_d=0, vmla_vfma_s=2 | |
| disassembly fast dot_f32 | arch=arm, vmla_vfma_q=1, vmla_vfma_d=0, vmla_vfma_s=3 | |
| disassembly fast cfir_f32 | arch=arm, vmla_vfma_q=3, vmla_vfma_d=3, vmla_vfma_s=3 | |
| equalizer training 64x15, plain kernel | 167.0 | us |
| equalizer training 64x15, eigen kernel | 242.6 | us |

### Compile time and peak memory

| program | native s | native MB | cross s | cross MB |
|---|---:|---:|---:|---:|
| pffft_c | - | - | 1.74 | 79 |
| pffft_common_c | - | - | 0.05 | 32 |
| fft | - | - | 0.94 | 96 |
| fir | - | - | 0.94 | 96 |
| viterbi | - | - | 1.45 | 113 |
| linalg | - | - | 1.39 | 116 |
| pipeline | - | - | 3.12 | 143 |
| tx | - | - | 3.02 | 154 |
| concurrent | - | - | 2.35 | 127 |
| spin | - | - | 0.09 | 34 |
| jitter | - | - | 0.37 | 59 |
| vec_strict | - | - | 0.76 | 91 |
| vec_fast | - | - | 0.78 | 92 |
| cmul_strict | - | - | 0.82 | 99 |
| cmul_limited | - | - | 0.81 | 99 |
| eigen_plain | - | - | 0.81 | 93 |
| eigen_eigen | - | - | 6.75 | 412 |

Eigen against plain (cross): compile time x8.3, peak memory x4.4 (412 MB against 93 MB).

