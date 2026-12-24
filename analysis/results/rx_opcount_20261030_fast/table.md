# Receiver operation counts per second of input (task 0034 item 1)

Final field path (blanker + channel filter + in-channel retry), windows of 10 s with 1 s overlap; rates per second of processed input (226.4 kS/s baseband). Setup in results.json.

## Operations per second of input

| per second of input | noise | idle1 | idle2 | idle3 | rpm2300 | idle_noise | ladder |
|---|---:|---:|---:|---:|---:|---:|---:|
| input samples resampled 250k to 226.4k [kS] | 0 | 250 | 250 | 250 | 250 | 250 | 0 |
| blanker detector samples [kS] | 226 | 226 | 226 | 226 | 226 | 226 | 226 |
| blanker band-power samples [kS] | 453 | 226 | 226 | 226 | 226 | 226 | 453 |
| blanker events [1] | 0 | 0.718 | 2.82 | 5.06 | 2.73 | 4.01 | 0 |
| channel filter samples (125 taps) [kS] | 226 | 226 | 226 | 226 | 226 | 226 | 226 |
| power-edge samples (decimate 4) [kS] | 226 | 226 | 226 | 226 | 226 | 226 | 226 |
| power edges [1] | 24.8 | 13.8 | 13.4 | 14 | 13.2 | 26.6 | 12.9 |
| coherent_search calls (CFO hypotheses) [1] | 61.1 | 33.7 | 32.5 | 34.8 | 32 | 65.7 | 31.1 |
| coherent_search fine cells (1024 pt) [1] | 74.5 | 41.4 | 40.1 | 42 | 39.5 | 79.5 | 38.7 |
| coherent_search FFT calls [1] | 185 | 103 | 99.4 | 105 | 97.8 | 198 | 95.6 |
| coherent_search FFT points rows x nfft [k] | 4,092 | 2,255 | 2,177 | 2,324 | 2,145 | 4,395 | 2,085 |
| coherent_search FFT flops (est) [Mflop] | 149 | 82 | 79.1 | 84.4 | 78 | 160 | 75.8 |
| candidates (detect output) [1] | 0 | 6.9 | 7 | 6.64 | 6.81 | 0 | 6.9 |
| refine calls [1] | 0 | 6.91 | 7.05 | 6.66 | 6.86 | 0 | 6.95 |
| header attempts (header_stage) [1] | 0 | 6.9 | 7.02 | 6.63 | 6.8 | 0 | 6.89 |
| payload_stage calls [1] | 0 | 6.9 | 6.97 | 6.63 | 6.78 | 0 | 6.87 |
| sample_clock grids (13 retrains each) [1] | 0 | 6.83 | 6.91 | 6.59 | 6.75 | 0 | 6.82 |
| matched-filter calls [1] | 136 | 75.1 | 72.7 | 76.8 | 71.5 | 145 | 69.8 |
| matched-filter samples [kS] | 0 | 272 | 272 | 270 | 272 | 0 | 272 |
| matched-filter MACs real, direct form (est) [MMAC] | 15.2 | 8.41 | 8.13 | 8.65 | 8 | 16.4 | 7.79 |
| derotate samples [kS] | 97.3 | 53.6 | 51.7 | 55.3 | 51 | 105 | 49.5 |
| regressor rows (Lagrange rows) [k] | 0 | 17.5 | 17.5 | 16.7 | 17.1 | 0 | 17.8 |
| train() calls [1] | 0 | 338 | 342 | 327 | 332 | 0 | 338 |
| train() complex MACs (est) [MMAC] | 0 | 0.944 | 0.951 | 0.906 | 0.926 | 0 | 0.95 |
| FFT calls outside coherent_search (pilot ramp) [1] | 0 | 128 | 130 | 124 | 126 | 0 | 129 |
| header codewords decoded [1] | 0 | 6.9 | 7.02 | 6.63 | 6.78 | 0 | 6.89 |
| payload codewords decoded [1] | 0 | 6.83 | 6.91 | 6.59 | 6.75 | 0 | 6.82 |
| retry codewords decoded [1] | 0 | 0.0349 | 0.0449 | 0.0549 | 0.0299 | 0 | 0.015 |
| Viterbi trellis steps, header [k] | 0 | 1.26 | 1.28 | 1.21 | 1.23 | 0 | 1.25 |
| Viterbi trellis steps, payload [k] | 0 | 13.9 | 14.1 | 13.4 | 13.7 | 0 | 13.9 |
| Viterbi trellis steps, retry [k] | 0 | 0.0712 | 0.0915 | 0.112 | 0.061 | 0 | 0.0305 |
| soft-demap symbols, payload [k] | 0 | 6.57 | 6.52 | 6.23 | 6.42 | 0 | 6.69 |
| search v2: ranking FFT points (rank_hypotheses, part of the FFT points above) [k] | 102 | 56.7 | 54.9 | 57.4 | 53.9 | 109 | 52.9 |
| search v2: FFT points counted by the wrapper (cross-check = FFT points above) [k] | 4,092 | 2,255 | 2,177 | 2,324 | 2,145 | 4,395 | 2,085 |
| search v2: decimation MACs (81-tap FIR, 4:1, real MACs) [MMAC] | 9.17 | 9.17 | 9.17 | 9.17 | 9.17 | 9.17 | 9.17 |
| search v2: coarse searches counted by the module (rx_v1_search.OPS) [1] | 61.1 | 33.6 | 32.5 | 34.7 | 32 | 65.7 | 31.1 |
| search v2: rank_hypotheses calls [1] | 24.8 | 13.8 | 13.4 | 14 | 13.2 | 26.6 | 12.9 |

## Share of Python CPU time

| stage: exclusive share of path CPU % (inclusive ms per s of input) | noise | idle1 | idle2 | idle3 | rpm2300 | idle_noise | ladder |
|---|---:|---:|---:|---:|---:|---:|---:|
| resample_in | - | 2.4 (18.4) | 2.2 (18.3) | 2.3 (18.4) | 2.3 (18.4) | 5.9 (18.2) | - |
| to_baseband | 3.3 (9.4) | 2.1 (16.2) | 2.0 (16.6) | 2.0 (15.7) | 2.0 (15.5) | 5.3 (16.5) | 1.5 (7.5) |
| blanker_detect | 2.6 (36.8) | 0.4 (15.9) | 0.4 (15.8) | 0.4 (15.5) | 0.4 (15.1) | 0.9 (16.2) | 1.2 (28.0) |
| blanker_bandpower | 10.1 (29.4) | 1.7 (13.0) | 1.6 (12.9) | 1.6 (12.7) | 1.6 (12.3) | 4.3 (13.3) | 4.5 (22.0) |
| blanker_apply | 0.0 (0.0) | 0.1 (0.5) | 0.1 (0.5) | 0.1 (0.5) | 0.1 (0.5) | 0.2 (0.5) | 0.0 (0.0) |
| channel_filter | 4.9 (14.1) | 1.8 (13.7) | 1.8 (14.3) | 1.7 (13.6) | 1.8 (13.8) | 4.7 (14.6) | 2.4 (11.6) |
| decimate | 2.8 (8.0) | 1.1 (8.1) | 1.0 (8.1) | 1.0 (8.1) | 1.0 (8.0) | 2.6 (8.0) | 1.6 (7.9) |
| power_edges | 10.1 (29.2) | 3.8 (29.7) | 3.6 (29.1) | 3.7 (29.4) | 3.7 (29.2) | 9.6 (29.7) | 5.7 (28.1) |
| rank_hypotheses | 1.6 (7.7) | 0.3 (4.1) | 0.3 (4.0) | 0.3 (4.2) | 0.3 (3.8) | 1.6 (8.1) | 0.4 (3.6) |
| coarse | 25.0 (134.5) | 5.2 (71.4) | 5.1 (72.4) | 5.6 (77.1) | 4.9 (68.2) | 25.9 (144.4) | 7.2 (62.8) |
| fine | 4.2 (38.4) | 0.9 (21.8) | 0.8 (22.1) | 0.9 (23.3) | 0.8 (20.8) | 4.3 (43.4) | 1.2 (19.2) |
| mf_grid | 8.1 (23.4) | 1.7 (12.9) | 1.6 (12.7) | 1.7 (13.8) | 1.6 (12.4) | 8.1 (25.2) | 2.3 (11.3) |
| mf_at | 6.7 (19.5) | 1.4 (11.2) | 1.4 (11.3) | 1.5 (11.9) | 1.4 (10.6) | 7.2 (22.3) | 2.0 (9.8) |
| detect_v2 | 3.8 (228.8) | 0.8 (141.0) | 0.7 (141.5) | 0.8 (148.4) | 0.7 (135.5) | 3.7 (245.1) | 1.0 (126.3) |
| fft | 16.8 (48.6) | 3.9 (29.9) | 3.6 (29.7) | 3.9 (30.8) | 3.6 (28.2) | 16.0 (49.7) | 5.3 (26.1) |
| matched_filter | - | 3.4 (26.3) | 3.2 (26.2) | 3.3 (26.2) | 3.3 (26.2) | - | 4.5 (22.0) |
| derotate | - | 1.9 (14.7) | 1.8 (14.8) | 1.9 (14.8) | 1.9 (14.7) | - | 2.8 (13.8) |
| refine | - | 0.5 (14.0) | 0.5 (14.3) | 0.5 (13.2) | 0.5 (13.9) | - | 0.7 (12.5) |
| header_stage | - | 0.4 (56.9) | 0.4 (57.8) | 0.4 (53.9) | 0.4 (56.7) | - | 0.5 (51.9) |
| regressors | - | 4.1 (31.5) | 3.9 (31.6) | 3.9 (30.8) | 4.0 (31.3) | - | 5.6 (27.2) |
| train_select | - | 0.7 (70.8) | 0.6 (70.9) | 0.6 (67.6) | 0.6 (69.0) | - | 0.9 (63.4) |
| train | - | 11.5 (89.4) | 10.9 (89.4) | 10.9 (85.7) | 11.1 (87.4) | - | 16.4 (80.0) |
| press | - | 0.2 (25.2) | 0.2 (25.1) | 0.2 (24.5) | 0.2 (24.8) | - | 0.2 (22.2) |
| track | - | 6.0 (51.2) | 5.6 (51.1) | 5.6 (49.4) | 5.8 (50.5) | - | 8.1 (43.7) |
| track_adaptive | - | 2.6 (20.9) | 2.5 (21.2) | 2.4 (19.9) | 2.5 (20.6) | - | 3.7 (19.0) |
| track_global | - | 2.5 (19.0) | 2.4 (19.5) | 2.3 (18.3) | 2.4 (19.1) | - | 3.6 (17.8) |
| sample_clock | - | 1.4 (135.3) | 1.3 (134.8) | 1.3 (131.4) | 1.3 (132.9) | - | 1.8 (117.9) |
| payload_stage | - | 0.8 (212.8) | 0.8 (212.7) | 0.8 (207.8) | 0.8 (209.8) | - | 1.1 (185.1) |
| outlier_symbols | - | 0.3 (2.1) | 0.3 (2.2) | 0.3 (2.1) | 0.3 (2.1) | - | 0.3 (1.5) |
| soft_demap | - | 0.1 (1.0) | 0.1 (0.9) | 0.1 (0.9) | 0.1 (0.9) | - | 0.2 (0.8) |
| viterbi | - | 7.3 (56.3) | 6.9 (56.7) | 6.9 (54.2) | 6.8 (53.9) | - | 11.0 (53.9) |
| decode_blocks | - | 0.1 (57.9) | 0.1 (58.2) | 0.1 (55.7) | 0.1 (55.4) | - | 0.1 (55.2) |
| decode_jobs | 0.0 (0.0) | 0.0 (56.6) | 0.0 (56.7) | 0.0 (54.4) | 0.0 (54.1) | 0.0 (0.0) | 0.0 (54.0) |
| cw_jobs | - | 0.0 (0.1) | 0.0 (0.1) | 0.0 (0.1) | 0.0 (0.1) | - | 0.0 (0.1) |
| finish | - | 0.3 (4.8) | 0.3 (4.7) | 0.3 (4.5) | 0.3 (4.6) | - | 0.4 (4.4) |
| encode_block | - | 0.4 (3.5) | 0.4 (3.6) | 0.4 (3.4) | 0.4 (3.4) | - | 0.7 (3.3) |
| detect | 0.0 (228.8) | 0.0 (141.0) | 0.0 (141.5) | 0.0 (148.4) | 0.0 (135.5) | 0.0 (245.1) | 0.0 (126.3) |
| receive | 0.0 (228.8) | 28.2 (708.7) | 31.6 (750.5) | 30.1 (723.7) | 31.1 (724.0) | 0.0 (245.1) | 0.7 (441.5) |
| path_total | 0.1 (289.4) | 0.1 (773.8) | 0.1 (816.6) | 0.1 (787.7) | 0.1 (787.8) | 0.1 (311.3) | 0.1 (488.8) |
| total CPU, plain run [ms per s of input] | 278 | 751 | 787 | 751 | 766 | 292 | 473 |
| instrumentation overhead [x] | 1.04 | 1.03 | 1.04 | 1.05 | 1.03 | 1.07 | 1.03 |
| result identical with / without wrappers | True | True | True | True | True | True | True |

## Per 1 s bin of the recording

| per 1 s bin | input | mean | p99 | max |
|---|---|---:|---:|---:|
| power edges | noise | 25 | 30.8 | 32 |
| coherent_search calls | noise | 61.3 | 75.9 | 80 |
| candidates | noise | 0 | 0 | 0 |
| coherent-search FFT calls | noise | 186 | 232 | 240 |
| coherent-search FFT points | noise | 4.11e+06 | 5.09e+06 | 5351424 |
| header attempts | noise | 0 | 0 | 0 |
| power edges | idle1 | 13.9 | 32 | 33 |
| coherent_search calls | idle1 | 33.9 | 86 | 94 |
| candidates | idle1 | 6.91 | 13 | 13 |
| coherent-search FFT calls | idle1 | 103 | 244 | 259 |
| coherent-search FFT points | idle1 | 2.27e+06 | 5.71e+06 | 6226688 |
| header attempts | idle1 | 6.91 | 13 | 13 |
| power edges | idle2 | 13.4 | 31.4 | 33 |
| coherent_search calls | idle2 | 32.6 | 85.6 | 89 |
| candidates | idle2 | 7.01 | 13 | 14 |
| coherent-search FFT calls | idle2 | 99.8 | 243 | 254 |
| coherent-search FFT points | idle2 | 2.19e+06 | 5.69e+06 | 5918848 |
| header attempts | idle2 | 7.03 | 13 | 14 |
| power edges | idle3 | 14 | 33 | 34 |
| coherent_search calls | idle3 | 34.6 | 90.8 | 97 |
| candidates | idle3 | 6.65 | 13 | 14 |
| coherent-search FFT calls | idle3 | 104 | 258 | 267 |
| coherent-search FFT points | idle3 | 2.31e+06 | 6.04e+06 | 6424704 |
| header attempts | idle3 | 6.64 | 13 | 14 |
| power edges | rpm2300 | 13.1 | 33.2 | 34 |
| coherent_search calls | rpm2300 | 31.9 | 89.6 | 93 |
| candidates | rpm2300 | 6.8 | 13 | 14 |
| coherent-search FFT calls | rpm2300 | 97.5 | 256 | 263 |
| coherent-search FFT points | rpm2300 | 2.14e+06 | 5.96e+06 | 6178432 |
| header attempts | rpm2300 | 6.8 | 13 | 14 |
| power edges | idle_noise | 26.4 | 30.8 | 31 |
| coherent_search calls | idle_noise | 65.4 | 74.6 | 75 |
| candidates | idle_noise | 0 | 0 | 0 |
| coherent-search FFT calls | idle_noise | 197 | 228 | 230 |
| coherent-search FFT points | idle_noise | 4.37e+06 | 5e+06 | 5030272 |
| header attempts | idle_noise | 0 | 0 | 0 |
| power edges | ladder | 12.9 | 33 | 33 |
| coherent_search calls | ladder | 31.2 | 87.6 | 91 |
| candidates | ladder | 6.91 | 13 | 13 |
| coherent-search FFT calls | ladder | 95.8 | 253 | 256 |
| coherent-search FFT points | ladder | 2.09e+06 | 5.83e+06 | 6041984 |
| header attempts | ladder | 6.92 | 13 | 13 |

## cProfile top (noise, % of profiled tottime)

* rx_v1_search.py:_rho: 21.4 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 16.2 %
* ~:<built-in method numpy._core._multiarray_umath.correlate>: 8.7 %
* _upfirdn.py:apply_filter: 7.5 %
* rx_v1_search.py:mf_at: 4.6 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 3.9 %
* helper.py:_fix_shape: 3.8 %
* rx_v1_search.py:coarse: 3.4 %
* sync.py:to_baseband: 2.8 %
* _signaltools.py:_freq_domain_conv: 2.3 %

## Decode time per payload burst by rate (idle1)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 497 | 29.8 | 7.7 | 0.3 | 37.8 | 1008 |
| 14.15k | 420 | 31.4 | 7.9 | 0.3 | 39.6 | 1089 |
| 7.08k | 466 | 31.5 | 8.4 | 0.0 | 39.9 | 961 |

Everything else (sync, header, blanker, filter, resample) per burst: 73.0 ms.

## cProfile top (idle1, % of profiled tottime)

* ~:<method 'cumsum' of 'numpy.ndarray' objects>: 19.7 %
* _index_tricks_impl.py:__getitem__: 6.8 %
* fec.py:viterbi: 5.8 %
* rx_v1_eq.py:train: 5.8 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 5.4 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 4.4 %
* rx_v1_search.py:_rho: 4.2 %
* _upfirdn.py:apply_filter: 4.1 %
* ~:<built-in method numpy._core._multiarray_umath.correlate>: 3.2 %
* rx_v1_eq.py:lagrange: 2.4 %

## Decode time per payload burst by rate (idle2)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 482 | 30.1 | 7.7 | 0.5 | 38.3 | 1001 |
| 14.15k | 487 | 30.2 | 7.7 | 0.3 | 38.3 | 1019 |
| 7.08k | 429 | 31.3 | 8.2 | 0.0 | 39.5 | 971 |

Everything else (sync, header, blanker, filter, resample) per burst: 78.0 ms.

## cProfile top (idle2, % of profiled tottime)

* ~:<method 'cumsum' of 'numpy.ndarray' objects>: 21.9 %
* _index_tricks_impl.py:__getitem__: 7.4 %
* fec.py:viterbi: 6.1 %
* rx_v1_eq.py:train: 5.6 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 5.0 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 4.3 %
* rx_v1_search.py:_rho: 3.9 %
* _upfirdn.py:apply_filter: 3.9 %
* ~:<built-in method numpy._core._multiarray_umath.correlate>: 3.0 %
* rx_v1_eq.py:lagrange: 2.3 %

## Decode time per payload burst by rate (idle3)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 370 | 29.7 | 7.8 | 0.6 | 38.0 | 1000 |
| 14.15k | 471 | 30.2 | 7.8 | 0.3 | 38.4 | 991 |
| 7.08k | 488 | 33.7 | 8.1 | 0.0 | 41.8 | 1016 |

Everything else (sync, header, blanker, filter, resample) per burst: 79.1 ms.

## cProfile top (idle3, % of profiled tottime)

* ~:<method 'cumsum' of 'numpy.ndarray' objects>: 21.1 %
* _index_tricks_impl.py:__getitem__: 7.1 %
* fec.py:viterbi: 6.0 %
* rx_v1_eq.py:train: 5.5 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 5.3 %
* rx_v1_search.py:_rho: 4.5 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 4.4 %
* _upfirdn.py:apply_filter: 4.0 %
* ~:<built-in method numpy._core._multiarray_umath.correlate>: 3.1 %
* rx_v1_eq.py:lagrange: 2.3 %

## Decode time per payload burst by rate (rpm2300)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 448 | 29.5 | 7.7 | 0.4 | 37.5 | 945 |
| 14.15k | 482 | 30.6 | 7.8 | 0.1 | 38.4 | 1021 |
| 7.08k | 430 | 32.8 | 8.1 | 0.0 | 40.9 | 1068 |

Everything else (sync, header, blanker, filter, resample) per burst: 77.0 ms.

## cProfile top (rpm2300, % of profiled tottime)

* ~:<method 'cumsum' of 'numpy.ndarray' objects>: 20.9 %
* _index_tricks_impl.py:__getitem__: 7.2 %
* fec.py:viterbi: 6.0 %
* rx_v1_eq.py:train: 5.6 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 5.3 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 4.3 %
* rx_v1_search.py:_rho: 4.0 %
* _upfirdn.py:apply_filter: 3.9 %
* ~:<built-in method numpy._core._multiarray_umath.correlate>: 3.0 %
* rx_v1_eq.py:lagrange: 2.3 %

## cProfile top (idle_noise, % of profiled tottime)

* rx_v1_search.py:_rho: 21.0 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 13.8 %
* _upfirdn.py:apply_filter: 13.3 %
* ~:<built-in method numpy._core._multiarray_umath.correlate>: 7.7 %
* rx_v1_search.py:mf_at: 4.7 %
* sync.py:to_baseband: 4.5 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 3.7 %
* rx_v1_search.py:coarse: 3.5 %
* helper.py:_fix_shape: 3.4 %
* rx_v1_search.py:rotator: 2.2 %

## Decode time per payload burst by rate (ladder)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 483 | 25.6 | 7.5 | 0.2 | 33.3 | 1031 |
| 14.15k | 498 | 27.2 | 7.8 | 0.0 | 35.1 | 1016 |
| 7.08k | 396 | 28.2 | 8.1 | 0.0 | 36.3 | 1081 |

Everything else (sync, header, blanker, filter, resample) per burst: 36.2 ms.

## cProfile top (ladder, % of profiled tottime)

* fec.py:viterbi: 8.5 %
* rx_v1_eq.py:train: 8.1 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 8.0 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 6.5 %
* rx_v1_search.py:_rho: 5.7 %
* ~:<built-in method numpy._core._multiarray_umath.correlate>: 4.9 %
* rx_v1_eq.py:lagrange: 3.1 %
* rx_v1_eq.py:track_global: 3.0 %
* _upfirdn.py:apply_filter: 2.7 %
* rx_v1_eq.py:_local_fit: 2.7 %
