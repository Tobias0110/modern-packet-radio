Written for: the project owner, Matthias and the planning chat (task 0079 item 2; tables of report.md).

## 7936 B QPSK 1/2 (rate 0): decode 250.9 ms (counted), sampled 270.2 ms per repetition

| class | share of cycles (samples) | share of instructions (samples) |
|---|---:|---:|
| fp_double | 19.0 % | 19.3 % |
| fp_single | 0.2 % | 0.3 % |
| neon | 2.6 % | 1.7 % |
| ld_st | 61.8 % | 61.0 % |
| other | 16.3 % | 17.7 % |

Counted per demodulate() (A72 events, speculative): LD_SPEC 64.1 M (13.2 % of instructions), ST_SPEC 26.1 M (5.4 % of instructions), DP_SPEC (integer) 122.8 M (25.3 % of instructions), ASE_SPEC (NEON) 43.2 M (8.9 % of instructions), VFP_SPEC (scalar FP) 193.3 M (39.8 % of instructions), BR_IMMED_SPEC 50.0 M (10.3 % of instructions); instructions 485.3 M, cycles 376.4 M (IPC 1.29).

| function | ms | share | double | single | NEON | ld/st | other (cycles) | double of instructions |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `modem::lagrange_at` | 48.76 | 19.4 % | 17 % | 0 % | 0 % | 80 % | 3 % | 26 % |
| `passf4_ps` | 35.20 | 14.0 % | 0 % | 0 % | 3 % | 97 % | 1 % | 0 % |
| `modem::eq_regressors` | 30.18 | 12.0 % | 68 % | 0 % | 0 % | 15 % | 16 % | 70 % |
| `modem::::train_core` | 20.63 | 8.2 % | 12 % | 0 % | 0 % | 36 % | 52 % | 12 % |
| `__divdc3` | 19.06 | 7.6 % | 19 % | 0 % | 0 % | 0 % | 81 % | 26 % |
| `__sincos` | 13.58 | 5.4 % | 27 % | 0 % | 0 % | 59 % | 14 % | 25 % |
| `modem::PilotTracker::local_fit` | 13.46 | 5.4 % | 27 % | 0 % | 0 % | 71 % | 2 % | 32 % |
| `modem::PilotTracker::estimate_ramp` | 11.62 | 4.6 % | 30 % | 0 % | 0 % | 49 % | 21 % | 40 % |
| `pffft_transform_internal` | 9.29 | 3.7 % | 0 % | 0 % | 0 % | 94 % | 6 % | 0 % |
| `modem::eq_apply` | 8.52 | 3.4 % | 15 % | 0 % | 0 % | 81 % | 3 % | 14 % |
| `pffft_cplx_finalize` | 7.15 | 2.8 % | 0 % | 0 % | 23 % | 77 % | 0 % | 0 % |
| `modem::Demodulator::matched_filter` | 5.25 | 2.1 % | 16 % | 0 % | 0 % | 75 % | 8 % | 16 % |
| `modem::viterbi_acs_neon` | 4.62 | 1.8 % | 0 % | 0 % | 27 % | 73 % | 0 % | 0 % |
| `modem::MatchedFilter::run` | 3.70 | 1.5 % | 0 % | 0 % | 1 % | 99 % | 0 % | 0 % |
| `__ieee754_atan2` | 3.02 | 1.2 % | 26 % | 0 % | 1 % | 33 % | 40 % | 20 % |
| `modem::PilotTracker::expand_all` | 2.88 | 1.1 % | 3 % | 0 % | 0 % | 87 % | 10 % | 0 % |
| `modem::Refiner::refine` | 2.68 | 1.1 % | 1 % | 0 % | 0 % | 99 % | 1 % | 1 % |
| `modem::track_normalise` | 2.55 | 1.0 % | 0 % | 0 % | 92 % | 8 % | 0 % | 0 % |
| `__atan2` | 2.29 | 0.9 % | 0 % | 0 % | 0 % | 97 % | 3 % | 0 % |
| `modem::interleaver_permutation` | 2.13 | 0.8 % | 0 % | 0 % | 3 % | 97 % | 0 % | 0 % |

| function (double work) | source | stages (0078 timers) | kind | grid only | ms | saving at 1.5x / 2.0x, ms | goodput cons / prot at 1.0x, 1.5x, 2.0x, kbit/s |
|---|---|---|---|---|---:|---:|---|
| `modem::lagrange_at` | rx/equalizer.cpp | grid regressors, payload equaliser rows, header equaliser | element-wise (one cubic interpolation per position; 4-term sum in fixed order) | no | 48.76 | 16.25 / 24.38 | 21.59, 21.87 / 21.71, 21.99 / 21.77, 22.05 |
| `modem::eq_regressors` | rx/equalizer.cpp | grid regressors, payload equaliser rows, header equaliser | element-wise (positions, range check per tap) | no | 30.18 | 10.06 / 15.09 | 21.59, 21.87 / 21.67, 21.94 / 21.70, 21.98 |
| `modem::::train_core` | rx/equalizer.cpp | grid PRESS+training, payload training, header equaliser | reduction over rows per matrix entry (lanes = two entries keep the order), Cholesky 9x9 sequential | no | 20.63 | 6.88 / 10.31 | 21.59, 21.87 / 21.64, 21.92 / 21.67, 21.94 |
| `__divdc3` | libgcc (complex<double> division) | grid rest (row / gain), payload tracking (v / g), header | libcall, element-wise (one division per tap and row) | no | 19.06 | 6.35 / 9.53 | 21.59, 21.87 / 21.64, 21.91 / 21.66, 21.94 |
| `__sincos` | libm | tracking (phase ramps), matched filter rotation, refine | libcall, element-wise | no | 13.58 | 4.53 / 6.79 | 21.59, 21.87 / 21.63, 21.90 / 21.64, 21.92 |
| `modem::PilotTracker::local_fit` | rx/tracking.cpp | grid tracking, payload tracking | reduction (local regression sums over a window) | no | 13.46 | 4.49 / 6.73 | 21.59, 21.87 / 21.63, 21.90 / 21.64, 21.92 |
| `modem::PilotTracker::estimate_ramp` | rx/tracking.cpp | grid tracking, payload tracking (ramp search) | mixed: element-wise ramp, peak search | no | 11.62 | 3.87 / 5.81 | 21.59, 21.87 / 21.62, 21.90 / 21.64, 21.91 |
| `modem::eq_apply` | rx/equalizer.cpp | grid rest, payload equaliser rows, header equaliser | reduction over 9 taps per output (lanes = two outputs keep the order) | no | 8.52 | 2.84 / 4.26 | 21.59, 21.87 / 21.61, 21.89 / 21.62, 21.90 |
| `modem::Demodulator::matched_filter` | rx/demodulator.cpp | payload matched filter | element-wise rotation (double phase), float filter | no | 5.25 | 1.75 / 2.63 | 21.59, 21.87 / 21.61, 21.88 / 21.61, 21.89 |
| `__ieee754_atan2` | libm | tracking, refine | libcall, element-wise | no | 3.02 | 1.01 / 1.51 | 21.59, 21.87 / 21.60, 21.87 / 21.60, 21.88 |
| `modem::PilotTracker::expand_all` | rx/tracking.cpp | payload tracking | element-wise | no | 2.88 | 0.96 / 1.44 | 21.59, 21.87 / 21.60, 21.87 / 21.60, 21.88 |
| `modem::::sinr_of` | rx/demodulator.cpp | SINR | reduction | no | 1.11 | 0.37 / 0.56 | 21.59, 21.87 / 21.60, 21.87 / 21.60, 21.87 |
| `modem::ClockGrid::cost` | rx/clock_grid.cpp | grid rest | mixed (cost sums) | yes | 0.91 | 0.30 / 0.46 | 21.59, 21.87 / 21.60, 21.87 / 21.60, 21.87 |
| `modem::PilotTracker::global_fit` | rx/tracking.cpp | header / grid / payload tracking | reduction | no | 0.69 | 0.23 / 0.34 | 21.59, 21.87 / 21.59, 21.87 / 21.60, 21.87 |
| **all hot** | | | | | | 59.89 / 89.84 | 21.59, 21.87 / 22.04, 22.33 / 22.27, 22.56 |
| **all fp_double instructions** | | | | | | 17.13 / 25.70 | 21.59, 21.87 / 21.72, 22.00 / 21.78, 22.06 |

## 7936 B 64-QAM 5/6 (rate 0): decode 56.6 ms (counted), sampled 60.6 ms per repetition

| class | share of cycles (samples) | share of instructions (samples) |
|---|---:|---:|
| fp_double | 18.2 % | 15.9 % |
| fp_single | 0.9 % | 0.9 % |
| neon | 4.0 % | 3.2 % |
| ld_st | 60.3 % | 63.1 % |
| other | 16.6 % | 16.9 % |

Counted per demodulate() (A72 events, speculative): LD_SPEC 17.4 M (14.3 % of instructions), ST_SPEC 6.0 M (4.9 % of instructions), DP_SPEC (integer) 31.6 M (25.9 % of instructions), ASE_SPEC (NEON) 15.1 M (12.4 % of instructions), VFP_SPEC (scalar FP) 41.6 M (34.2 % of instructions), BR_IMMED_SPEC 13.3 M (10.9 % of instructions); instructions 121.9 M, cycles 84.9 M (IPC 1.44).

| function | ms | share | double | single | NEON | ld/st | other (cycles) | double of instructions |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `modem::lagrange_at` | 9.32 | 16.5 % | 18 % | 0 % | 0 % | 80 % | 3 % | 26 % |
| `modem::eq_regressors` | 6.15 | 10.9 % | 69 % | 0 % | 0 % | 15 % | 16 % | 71 % |
| `modem::::train_core` | 4.64 | 8.2 % | 12 % | 0 % | 0 % | 36 % | 52 % | 12 % |
| `modem::viterbi_acs_neon` | 4.62 | 8.2 % | 0 % | 0 % | 28 % | 72 % | 0 % | 0 % |
| `__divdc3` | 3.79 | 6.7 % | 19 % | 0 % | 0 % | 0 % | 81 % | 25 % |
| `passf4_ps` | 3.52 | 6.2 % | 0 % | 0 % | 4 % | 95 % | 1 % | 0 % |
| `__sincos` | 2.80 | 4.9 % | 29 % | 0 % | 0 % | 56 % | 15 % | 17 % |
| `modem::Refiner::refine` | 2.67 | 4.7 % | 1 % | 0 % | 0 % | 99 % | 1 % | 1 % |
| `modem::PilotTracker::local_fit` | 2.67 | 4.7 % | 27 % | 0 % | 0 % | 71 % | 2 % | 32 % |
| `modem::eq_apply` | 1.71 | 3.0 % | 16 % | 0 % | 0 % | 81 % | 3 % | 15 % |
| `modem::PilotTracker::estimate_ramp` | 1.57 | 2.8 % | 27 % | 0 % | 0 % | 50 % | 23 % | 33 % |
| `modem::interleaver_permutation` | 1.31 | 2.3 % | 0 % | 0 % | 2 % | 98 % | 0 % | 0 % |
| `modem::soft_demap` | 1.21 | 2.1 % | 0 % | 26 % | 0 % | 68 % | 5 % | 0 % |
| `pffft_transform_internal` | 1.20 | 2.1 % | 0 % | 0 % | 0 % | 91 % | 9 % | 0 % |
| `modem::Demodulator::matched_filter` | 1.05 | 1.9 % | 16 % | 0 % | 0 % | 75 % | 9 % | 16 % |
| `modem::MatchedFilter::run` | 0.92 | 1.6 % | 0 % | 0 % | 1 % | 99 % | 0 % | 0 % |
| `modem::PilotTracker::global_fit` | 0.69 | 1.2 % | 70 % | 0 % | 0 % | 6 % | 24 % | 82 % |
| `modem::quantise_with_scale` | 0.65 | 1.1 % | 71 % | 0 % | 0 % | 27 % | 1 % | 68 % |
| `pffft_cplx_finalize` | 0.59 | 1.0 % | 0 % | 0 % | 42 % | 58 % | 1 % | 0 % |
| `modem::puncture_bits` | 0.54 | 0.9 % | 0 % | 0 % | 0 % | 70 % | 30 % | 0 % |

| function (double work) | source | stages (0078 timers) | kind | grid only | ms | saving at 1.5x / 2.0x, ms | goodput cons / prot at 1.0x, 1.5x, 2.0x, kbit/s |
|---|---|---|---|---|---:|---:|---|
| `modem::lagrange_at` | rx/equalizer.cpp | grid regressors, payload equaliser rows, header equaliser | element-wise (one cubic interpolation per position; 4-term sum in fixed order) | no | 9.32 | 3.11 / 4.66 | 88.66, 93.46 / 89.05, 93.89 / 89.25, 94.11 |
| `modem::eq_regressors` | rx/equalizer.cpp | grid regressors, payload equaliser rows, header equaliser | element-wise (positions, range check per tap) | no | 6.15 | 2.05 / 3.08 | 88.66, 93.46 / 88.92, 93.74 / 89.05, 93.89 |
| `modem::::train_core` | rx/equalizer.cpp | grid PRESS+training, payload training, header equaliser | reduction over rows per matrix entry (lanes = two entries keep the order), Cholesky 9x9 sequential | no | 4.64 | 1.55 / 2.32 | 88.66, 93.46 / 88.86, 93.67 / 88.95, 93.78 |
| `__divdc3` | libgcc (complex<double> division) | grid rest (row / gain), payload tracking (v / g), header | libcall, element-wise (one division per tap and row) | no | 3.79 | 1.26 / 1.90 | 88.66, 93.46 / 88.82, 93.64 / 88.90, 93.72 |
| `__sincos` | libm | tracking (phase ramps), matched filter rotation, refine | libcall, element-wise | no | 2.80 | 0.93 / 1.40 | 88.66, 93.46 / 88.78, 93.59 / 88.84, 93.65 |
| `modem::PilotTracker::local_fit` | rx/tracking.cpp | grid tracking, payload tracking | reduction (local regression sums over a window) | no | 2.67 | 0.89 / 1.33 | 88.66, 93.46 / 88.77, 93.58 / 88.83, 93.65 |
| `modem::eq_apply` | rx/equalizer.cpp | grid rest, payload equaliser rows, header equaliser | reduction over 9 taps per output (lanes = two outputs keep the order) | no | 1.71 | 0.57 / 0.85 | 88.66, 93.46 / 88.74, 93.54 / 88.77, 93.58 |
| `modem::PilotTracker::estimate_ramp` | rx/tracking.cpp | grid tracking, payload tracking (ramp search) | mixed: element-wise ramp, peak search | no | 1.57 | 0.52 / 0.79 | 88.66, 93.46 / 88.73, 93.53 / 88.76, 93.57 |
| `modem::Demodulator::matched_filter` | rx/demodulator.cpp | payload matched filter | element-wise rotation (double phase), float filter | no | 1.05 | 0.35 / 0.53 | 88.66, 93.46 / 88.71, 93.51 / 88.73, 93.53 |
| `modem::PilotTracker::global_fit` | rx/tracking.cpp | header / grid / payload tracking | reduction | no | 0.69 | 0.23 / 0.35 | 88.66, 93.46 / 88.69, 93.49 / 88.71, 93.51 |
| `__ieee754_atan2` | libm | tracking, refine | libcall, element-wise | no | 0.48 | 0.16 / 0.24 | 88.66, 93.46 / 88.68, 93.48 / 88.69, 93.49 |
| `modem::::sinr_of` | rx/demodulator.cpp | SINR | reduction | no | 0.22 | 0.07 / 0.11 | 88.66, 93.46 / 88.67, 93.47 / 88.68, 93.48 |
| `modem::ClockGrid::cost` | rx/clock_grid.cpp | grid rest | mixed (cost sums) | yes | 0.20 | 0.07 / 0.10 | 88.66, 93.46 / 88.67, 93.47 / 88.68, 93.48 |
| `modem::PilotTracker::expand_all` | rx/tracking.cpp | payload tracking | element-wise | no | 0.18 | 0.06 / 0.09 | 88.66, 93.46 / 88.67, 93.47 / 88.68, 93.47 |
| **all hot** | | | | | | 11.83 / 17.74 | 88.66, 93.46 / 90.15, 95.12 / 90.92, 95.97 |
| **all fp_double instructions** | | | | | | 3.68 / 5.52 | 88.66, 93.46 / 89.12, 93.97 / 89.35, 94.23 |

## 512 B QPSK 1/2 (rate 0): decode 19.1 ms (counted), sampled 20.5 ms per repetition

| class | share of cycles (samples) | share of instructions (samples) |
|---|---:|---:|
| fp_double | 20.0 % | 18.4 % |
| fp_single | 0.3 % | 0.3 % |
| neon | 2.4 % | 1.5 % |
| ld_st | 60.1 % | 62.9 % |
| other | 17.2 % | 16.9 % |

Counted per demodulate() (A72 events, speculative): LD_SPEC 6.9 M (16.4 % of instructions), ST_SPEC 2.0 M (4.7 % of instructions), DP_SPEC (integer) 10.4 M (24.8 % of instructions), ASE_SPEC (NEON) 4.0 M (9.5 % of instructions), VFP_SPEC (scalar FP) 14.9 M (35.3 % of instructions), BR_IMMED_SPEC 5.0 M (11.9 % of instructions); instructions 42.2 M, cycles 28.7 M (IPC 1.47).

| function | ms | share | double | single | NEON | ld/st | other (cycles) | double of instructions |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `modem::Refiner::refine` | 2.65 | 13.9 % | 1 % | 0 % | 0 % | 99 % | 1 % | 1 % |
| `modem::lagrange_at` | 2.60 | 13.6 % | 20 % | 0 % | 0 % | 76 % | 3 % | 27 % |
| `modem::eq_regressors` | 2.10 | 11.0 % | 69 % | 0 % | 0 % | 15 % | 16 % | 74 % |
| `modem::::train_core` | 1.92 | 10.0 % | 11 % | 0 % | 0 % | 37 % | 51 % | 12 % |
| `passf4_ps` | 1.59 | 8.3 % | 0 % | 0 % | 4 % | 95 % | 1 % | 0 % |
| `__divdc3` | 1.23 | 6.5 % | 19 % | 0 % | 0 % | 0 % | 81 % | 25 % |
| `modem::PilotTracker::local_fit` | 0.89 | 4.6 % | 28 % | 0 % | 0 % | 71 % | 2 % | 33 % |
| `__sincos` | 0.88 | 4.6 % | 34 % | 0 % | 0 % | 51 % | 15 % | 16 % |
| `modem::PilotTracker::global_fit` | 0.69 | 3.6 % | 70 % | 0 % | 0 % | 6 % | 24 % | 82 % |
| `modem::eq_apply` | 0.60 | 3.1 % | 14 % | 0 % | 0 % | 82 % | 4 % | 14 % |
| `modem::PilotTracker::estimate_ramp` | 0.59 | 3.1 % | 36 % | 0 % | 0 % | 42 % | 22 % | 44 % |
| `pffft_transform_internal` | 0.46 | 2.4 % | 0 % | 0 % | 0 % | 91 % | 9 % | 0 % |
| `modem::Demodulator::matched_filter` | 0.46 | 2.4 % | 15 % | 0 % | 0 % | 77 % | 8 % | 15 % |
| `modem::viterbi_acs_neon` | 0.31 | 1.6 % | 0 % | 0 % | 27 % | 73 % | 0 % | 0 % |
| `modem::MatchedFilter::run` | 0.30 | 1.6 % | 0 % | 0 % | 1 % | 99 % | 0 % | 0 % |
| `pffft_cplx_finalize` | 0.30 | 1.6 % | 0 % | 0 % | 41 % | 59 % | 0 % | 0 % |
| `modem::track_normalise` | 0.17 | 0.9 % | 0 % | 0 % | 91 % | 9 % | 0 % | 0 % |
| `__atan2` | 0.16 | 0.8 % | 0 % | 0 % | 0 % | 97 % | 3 % | 0 % |
| `pffft_cplx_preprocess` | 0.16 | 0.8 % | 0 % | 0 % | 36 % | 64 % | 0 % | 0 % |
| `modem::interleaver_permutation` | 0.16 | 0.8 % | 0 % | 0 % | 1 % | 99 % | 0 % | 0 % |

| function (double work) | source | stages (0078 timers) | kind | grid only | ms | saving at 1.5x / 2.0x, ms | goodput cons / prot at 1.0x, 1.5x, 2.0x, kbit/s |
|---|---|---|---|---|---:|---:|---|
| `modem::lagrange_at` | rx/equalizer.cpp | grid regressors, payload equaliser rows, header equaliser | element-wise (one cubic interpolation per position; 4-term sum in fixed order) | no | 2.60 | 0.87 / 1.30 | 12.39, 13.94 / 12.42, 13.98 / 12.44, 14.00 |
| `modem::eq_regressors` | rx/equalizer.cpp | grid regressors, payload equaliser rows, header equaliser | element-wise (positions, range check per tap) | no | 2.10 | 0.70 / 1.05 | 12.39, 13.94 / 12.42, 13.97 / 12.43, 13.99 |
| `modem::::train_core` | rx/equalizer.cpp | grid PRESS+training, payload training, header equaliser | reduction over rows per matrix entry (lanes = two entries keep the order), Cholesky 9x9 sequential | no | 1.92 | 0.64 / 0.96 | 12.39, 13.94 / 12.41, 13.97 / 12.43, 13.99 |
| `__divdc3` | libgcc (complex<double> division) | grid rest (row / gain), payload tracking (v / g), header | libcall, element-wise (one division per tap and row) | no | 1.23 | 0.41 / 0.62 | 12.39, 13.94 / 12.41, 13.96 / 12.41, 13.97 |
| `modem::PilotTracker::local_fit` | rx/tracking.cpp | grid tracking, payload tracking | reduction (local regression sums over a window) | no | 0.89 | 0.30 / 0.44 | 12.39, 13.94 / 12.40, 13.95 / 12.41, 13.96 |
| `__sincos` | libm | tracking (phase ramps), matched filter rotation, refine | libcall, element-wise | no | 0.88 | 0.29 / 0.44 | 12.39, 13.94 / 12.40, 13.95 / 12.41, 13.96 |
| `modem::PilotTracker::global_fit` | rx/tracking.cpp | header / grid / payload tracking | reduction | no | 0.69 | 0.23 / 0.35 | 12.39, 13.94 / 12.40, 13.95 / 12.40, 13.96 |
| `modem::eq_apply` | rx/equalizer.cpp | grid rest, payload equaliser rows, header equaliser | reduction over 9 taps per output (lanes = two outputs keep the order) | no | 0.60 | 0.20 / 0.30 | 12.39, 13.94 / 12.40, 13.95 / 12.40, 13.95 |
| `modem::PilotTracker::estimate_ramp` | rx/tracking.cpp | grid tracking, payload tracking (ramp search) | mixed: element-wise ramp, peak search | no | 0.59 | 0.20 / 0.29 | 12.39, 13.94 / 12.40, 13.95 / 12.40, 13.95 |
| `modem::Demodulator::matched_filter` | rx/demodulator.cpp | payload matched filter | element-wise rotation (double phase), float filter | no | 0.46 | 0.15 / 0.23 | 12.39, 13.94 / 12.40, 13.95 / 12.40, 13.95 |
| `modem::PilotTracker::expand_all` | rx/tracking.cpp | payload tracking | element-wise | no | 0.15 | 0.05 / 0.07 | 12.39, 13.94 / 12.39, 13.94 / 12.39, 13.94 |
| `__ieee754_atan2` | libm | tracking, refine | libcall, element-wise | no | 0.12 | 0.04 / 0.06 | 12.39, 13.94 / 12.39, 13.94 / 12.39, 13.94 |
| `modem::::sinr_of` | rx/demodulator.cpp | SINR | reduction | no | 0.07 | 0.02 / 0.04 | 12.39, 13.94 / 12.39, 13.94 / 12.39, 13.94 |
| `modem::ClockGrid::cost` | rx/clock_grid.cpp | grid rest | mixed (cost sums) | yes | 0.07 | 0.02 / 0.03 | 12.39, 13.94 / 12.39, 13.94 / 12.39, 13.94 |
| **all hot** | | | | | | 4.12 / 6.18 | 12.39, 13.94 / 12.55, 14.14 / 12.63, 14.24 |
| **all fp_double instructions** | | | | | | 1.37 / 2.05 | 12.39, 13.94 / 12.44, 14.01 / 12.47, 14.04 |

