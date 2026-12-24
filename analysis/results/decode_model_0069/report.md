# Decode-time model (task 0069 item 1)

`decode_ready_s` = time after the END of the burst until the ACK can be sent (decode + ACK build). Variants: neon (NEON matched filter + Viterbi), scalar (scalar Viterbi, NEON matched filter, as the spike's A3 figures), scalar_full (nothing NEON, extra). Details and assumptions: docstring of `analysis/decode_model_0069.py`. Spread and chip filter delays are not in the model (swept by the simulation).

## Calibration

| variant | Viterbi us/step (M steps/s) | fixed ms per decode | ACK build ms | burst 7936 B ms | tail 500 B ms |
|---|---:|---:|---:|---:|---:|
| neon | 0.362 (2.76) | 0.233 | 1.46 | 83.3 | 2.12 |
| scalar | 1.413 (0.71) | 0.815 | 1.14 | 151.1 | 6.91 |
| scalar_full | 1.815 (0.55) | -0.044 | 1.15 | 312.3 | 7.57 |

## Fit f = c0 + c1 x info_bits + c2 x symbols (ms; c0 includes the ACK build)

| variant / payload | c0 ms | c1 us/bit | c2 us/symbol | max abs resid ms | max rel resid |
|---|---:|---:|---:|---:|---:|
| neon/batch | 7.416 | 1.046 | 5.238 | 137.32 | 274.8 % |
| neon/batch/mfterm | 1.726 | 0.374 | 1.508 (+ c3 0.350 us/MF-sample) | 0.41 | 5.3 % |
| neon/batch/rate0 | 1.724 | 0.374 | 4.305 | 0.41 | 5.4 % |
| neon/batch/rate1 | 1.723 | 0.374 | 7.102 | 0.39 | 5.1 % |
| neon/batch/rate2 | 1.731 | 0.375 | 12.692 | 0.20 | 4.2 % |
| neon/streaming | 1.863 | 0.373 | 0.283 | 0.02 | 0.5 % |
| neon/streaming/mfterm | 1.863 | 0.373 | 0.283 (+ c3 0.000 us/MF-sample) | 0.02 | 0.5 % |
| neon/streaming/rate0 | 1.863 | 0.373 | 0.283 | 0.02 | 0.5 % |
| neon/streaming/rate1 | 1.863 | 0.373 | 0.283 | 0.02 | 0.5 % |
| neon/streaming/rate2 | 1.863 | 0.373 | 0.283 | 0.02 | 0.5 % |
| scalar/batch | 7.678 | 2.097 | 5.238 | 137.32 | 239.1 % |
| scalar/batch/mfterm | 1.988 | 1.426 | 1.508 (+ c3 0.350 us/MF-sample) | 0.41 | 4.7 % |
| scalar/batch/rate0 | 1.987 | 1.426 | 4.305 | 0.41 | 4.8 % |
| scalar/batch/rate1 | 1.986 | 1.426 | 7.102 | 0.39 | 4.6 % |
| scalar/batch/rate2 | 1.994 | 1.427 | 12.692 | 0.19 | 3.8 % |
| scalar/streaming | 2.127 | 1.423 | 0.283 | 0.02 | 0.2 % |
| scalar/streaming/mfterm | 2.127 | 1.423 | 0.283 (+ c3 0.000 us/MF-sample) | 0.02 | 0.2 % |
| scalar/streaming/rate0 | 2.127 | 1.423 | 0.283 | 0.02 | 0.2 % |
| scalar/streaming/rate1 | 2.127 | 1.423 | 0.283 | 0.02 | 0.2 % |
| scalar/streaming/rate2 | 2.127 | 1.423 | 0.283 | 0.02 | 0.2 % |
| scalar_full/batch | 27.767 | 4.969 | 18.597 | 642.43 | 1333.3 % |
| scalar_full/batch/mfterm | 1.145 | 1.829 | 1.150 (+ c3 1.635 us/MF-sample) | 0.41 | 5.6 % |
| scalar_full/batch/rate0 | 1.144 | 1.829 | 14.232 | 0.40 | 5.6 % |
| scalar_full/batch/rate1 | 1.143 | 1.829 | 27.316 | 0.39 | 4.3 % |
| scalar_full/batch/rate2 | 1.151 | 1.830 | 53.477 | 0.19 | 2.7 % |
| scalar_full/streaming | 1.284 | 1.825 | 0.172 | 0.02 | 0.2 % |
| scalar_full/streaming/mfterm | 1.284 | 1.825 | 0.172 (+ c3 0.000 us/MF-sample) | 0.02 | 0.2 % |
| scalar_full/streaming/rate0 | 1.284 | 1.825 | 0.172 | 0.02 | 0.2 % |
| scalar_full/streaming/rate1 | 1.284 | 1.825 | 0.172 | 0.02 | 0.2 % |
| scalar_full/streaming/rate2 | 1.284 | 1.825 | 0.172 | 0.02 | 0.2 % |

Residual per mode, neon/batch (max abs ms / max relative):

| mode | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| max abs ms | 137.32 | 132.89 | 130.66 | 128.44 | 124.39 | 115.50 | 111.03 | 104.54 | 79.20 | 65.13 | 61.52 |
| max rel % | 259.7 | 264.2 | 265.8 | 267.3 | 269.1 | 271.2 | 272.0 | 273.2 | 273.9 | 274.3 | 274.8 |

Residual per mode, neon/batch/rate0 (max abs ms / max relative):

| mode | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| max abs ms | 0.11 | 0.12 | 0.19 | 0.18 | 0.41 | 0.14 | 0.11 | 0.12 | 0.11 | 0.11 | 0.11 |
| max rel % | 3.9 | 4.3 | 4.5 | 4.6 | 4.8 | 5.0 | 5.1 | 5.2 | 5.3 | 5.4 | 5.4 |

Residual per mode, scalar/batch (max abs ms / max relative):

| mode | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| max abs ms | 137.32 | 132.89 | 130.66 | 128.45 | 124.39 | 115.51 | 111.03 | 104.54 | 79.20 | 65.13 | 61.52 |
| max rel % | 227.9 | 231.3 | 232.4 | 233.6 | 234.9 | 236.4 | 237.1 | 238.0 | 238.5 | 238.8 | 239.1 |

Residual per mode, scalar/batch/rate0 (max abs ms / max relative):

| mode | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| max abs ms | 0.11 | 0.11 | 0.19 | 0.18 | 0.41 | 0.14 | 0.11 | 0.12 | 0.11 | 0.11 | 0.11 |
| max rel % | 3.5 | 3.8 | 4.0 | 4.1 | 4.3 | 4.4 | 4.5 | 4.6 | 4.7 | 4.7 | 4.8 |

## decode_ready_s at 28.3 ksym/s (ms; batch / streaming)

| mode | variant | 250 B | 2048 B | 7936 B |
|---|---|---:|---:|---:|
| 0 QPSK 1/2 | neon | 12.0 / 3.2 | 84.3 / 4.0 | 320.3 / 4.5 |
| 1 QPSK 2/3 | neon | 9.6 / 3.1 | 65.0 / 3.8 | 246.5 / 4.2 |
| 2 QPSK 3/4 | neon | 8.8 / 3.0 | 58.7 / 3.7 | 221.9 / 4.1 |
| 3 QPSK 5/6 | neon | 8.2 / 3.0 | 53.7 / 3.6 | 202.3 / 4.0 |
| 4 16-QAM 1/2 | neon | 7.3 / 2.9 | 46.1 / 3.6 | 173.4 / 3.9 |
| 5 16-QAM 2/3 | neon | 6.1 / 2.8 | 36.6 / 3.4 | 136.4 / 3.8 |
| 6 16-QAM 3/4 | neon | 5.8 / 2.8 | 33.5 / 3.4 | 123.9 / 3.7 |
| 7 16-QAM 5/6 | neon | 5.5 / 2.8 | 30.8 / 3.4 | 114.1 / 3.7 |
| 8 64-QAM 2/3 | neon | 4.9 / 2.8 | 27.1 / 3.3 | 99.5 / 3.6 |
| 9 64-QAM 3/4 | neon | 4.7 / 2.7 | 24.9 / 3.3 | 91.4 / 3.6 |
| 10 64-QAM 5/6 | neon | 4.5 / 2.7 | 23.3 / 3.3 | 84.7 / 3.6 |
| 0 QPSK 1/2 | scalar | 14.4 / 5.6 | 101.9 / 7.8 | 387.8 / 9.0 |
| 1 QPSK 2/3 | scalar | 12.0 / 5.4 | 82.7 / 7.5 | 314.1 / 8.7 |
| 2 QPSK 3/4 | scalar | 11.2 / 5.4 | 76.4 / 7.4 | 289.5 / 8.6 |
| 3 QPSK 5/6 | scalar | 10.6 / 5.4 | 71.4 / 7.4 | 269.9 / 8.5 |
| 4 16-QAM 1/2 | scalar | 9.7 / 5.3 | 63.8 / 7.3 | 241.0 / 8.4 |
| 5 16-QAM 2/3 | scalar | 8.5 / 5.2 | 54.2 / 7.2 | 204.0 / 8.2 |
| 6 16-QAM 3/4 | scalar | 8.2 / 5.2 | 51.2 / 7.1 | 191.5 / 8.2 |
| 7 16-QAM 5/6 | scalar | 7.9 / 5.2 | 48.5 / 7.1 | 181.6 / 8.2 |
| 8 64-QAM 2/3 | scalar | 7.3 / 5.2 | 44.8 / 7.1 | 167.1 / 8.1 |
| 9 64-QAM 3/4 | scalar | 7.1 / 5.1 | 42.6 / 7.0 | 159.0 / 8.1 |
| 10 64-QAM 5/6 | scalar | 6.9 / 5.1 | 40.9 / 7.0 | 152.3 / 8.0 |

Cap sizes (user bytes at 3 s / 7936 B) per mode/rate: 0/0: 7936, 0/1: 4857, 0/2: 2426, 1/0: 7936, 1/1: 6472, 1/2: 3233, 2/0: 7936, 2/1: 7285, 2/2: 3637, 3/0: 7936, 3/1: 7936, 3/2: 4041, 4/0: 7936, 4/1: 7936, 4/2: 4853, 5/0: 7936, 5/1: 7936, 5/2: 6464, 6/0: 7936, 6/1: 7936, 6/2: 7279, 7/0: 7936, 7/1: 7936, 7/2: 7936, 8/0: 7936, 8/1: 7936, 8/2: 7936, 9/0: 7936, 9/1: 7936, 9/2: 7936, 10/0: 7936, 10/1: 7936, 10/2: 7936
