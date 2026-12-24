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
| power edges [1] | 24.9 | 15.5 | 14.9 | 16.6 | 14.7 | 26.6 | 14.3 |
| coherent_search calls (CFO hypotheses) [1] | 224 | 78.2 | 73 | 86.8 | 71.6 | 239 | 76.6 |
| coherent_search fine cells (1024 pt) [1] | 673 | 234 | 218 | 259 | 214 | 717 | 229 |
| coherent_search FFT calls [1] | 898 | 312 | 291 | 346 | 286 | 956 | 306 |
| coherent_search FFT points rows x nfft [k] | 39,360 | 13,665 | 12,748 | 15,167 | 12,524 | 41,908 | 13,396 |
| coherent_search FFT flops (est) [Mflop] | 1,692 | 587 | 548 | 652 | 538 | 1,801 | 576 |
| candidates (detect output) [1] | 0 | 6.9 | 7 | 6.65 | 6.81 | 0 | 6.9 |
| refine calls [1] | 0 | 6.91 | 7.06 | 6.68 | 6.86 | 0 | 6.95 |
| header attempts (header_stage) [1] | 0 | 6.9 | 7.02 | 6.65 | 6.8 | 0 | 6.89 |
| payload_stage calls [1] | 0 | 6.9 | 6.97 | 6.63 | 6.78 | 0 | 6.87 |
| sample_clock grids (13 retrains each) [1] | 0 | 6.83 | 6.91 | 6.59 | 6.75 | 0 | 6.82 |
| matched-filter calls [1] | 224 | 98.6 | 93.7 | 106 | 91.7 | 239 | 97 |
| matched-filter samples [kS] | 1,433 | 770 | 736 | 823 | 728 | 1,526 | 760 |
| matched-filter MACs real, direct form (est) [MMAC] | 1,470 | 750 | 715 | 809 | 708 | 1,565 | 738 |
| derotate samples [kS] | 1,433 | 770 | 736 | 823 | 728 | 1,526 | 760 |
| regressor rows (Lagrange rows) [k] | 0 | 17.5 | 17.5 | 16.7 | 17.1 | 0 | 17.8 |
| train() calls [1] | 0 | 338 | 342 | 327 | 332 | 0 | 338 |
| train() complex MACs (est) [MMAC] | 0 | 0.944 | 0.951 | 0.906 | 0.926 | 0 | 0.95 |
| FFT calls outside coherent_search (pilot ramp) [1] | 0 | 128 | 130 | 124 | 126 | 0 | 129 |
| header codewords decoded [1] | 0 | 6.9 | 7.02 | 6.65 | 6.78 | 0 | 6.89 |
| payload codewords decoded [1] | 0 | 6.83 | 6.91 | 6.59 | 6.75 | 0 | 6.82 |
| retry codewords decoded [1] | 0 | 0.0349 | 0.0449 | 0.0499 | 0.0299 | 0 | 0.015 |
| Viterbi trellis steps, header [k] | 0 | 1.26 | 1.28 | 1.21 | 1.23 | 0 | 1.25 |
| Viterbi trellis steps, payload [k] | 0 | 13.9 | 14.1 | 13.4 | 13.7 | 0 | 13.9 |
| Viterbi trellis steps, retry [k] | 0 | 0.0712 | 0.0915 | 0.102 | 0.061 | 0 | 0.0305 |
| soft-demap symbols, payload [k] | 0 | 6.57 | 6.52 | 6.23 | 6.42 | 0 | 6.69 |

## Share of Python CPU time

| stage: exclusive share of path CPU % (inclusive ms per s of input) | noise | idle1 | idle2 | idle3 | rpm2300 | idle_noise | ladder |
|---|---:|---:|---:|---:|---:|---:|---:|
| resample_in | - | 1.7 (18.2) | 1.8 (18.2) | 1.7 (18.2) | 1.8 (18.1) | 1.3 (18.0) | - |
| to_baseband | 0.7 (8.9) | 1.5 (15.2) | 1.4 (15.0) | 1.4 (15.0) | 1.5 (15.4) | 1.0 (14.3) | 0.9 (7.4) |
| blanker_detect | 0.5 (32.2) | 0.3 (14.5) | 0.3 (14.5) | 0.3 (14.4) | 0.3 (14.3) | 0.2 (13.0) | 0.7 (27.1) |
| blanker_bandpower | 1.9 (25.6) | 1.1 (11.8) | 1.1 (11.8) | 1.1 (11.7) | 1.1 (11.5) | 0.7 (10.4) | 2.7 (21.3) |
| blanker_apply | 0.0 (0.0) | 0.0 (0.5) | 0.1 (0.5) | 0.0 (0.5) | 0.0 (0.5) | 0.0 (0.5) | 0.0 (0.0) |
| channel_filter | 1.0 (13.5) | 1.2 (12.4) | 1.2 (12.0) | 1.1 (12.5) | 1.2 (12.7) | 0.9 (12.6) | 1.4 (11.3) |
| power_edges | 0.9 (12.5) | 1.2 (12.1) | 1.1 (11.8) | 1.1 (11.9) | 1.2 (12.0) | 0.9 (12.2) | 1.4 (11.1) |
| coherent_search | 49.2 (1276.0) | 21.4 (434.4) | 20.0 (404.4) | 22.8 (488.9) | 20.4 (405.9) | 48.4 (1328.0) | 26.6 (410.4) |
| fft | 30.2 (406.8) | 13.7 (143.4) | 13.0 (134.7) | 14.6 (160.1) | 13.2 (135.0) | 30.0 (420.7) | 17.3 (136.6) |
| matched_filter | 9.9 (133.8) | 6.9 (71.6) | 6.6 (68.6) | 7.2 (79.2) | 6.8 (69.0) | 10.6 (148.0) | 8.5 (67.2) |
| derotate | 5.4 (72.7) | 3.8 (39.2) | 3.6 (37.5) | 3.9 (42.6) | 3.7 (37.3) | 5.7 (80.1) | 4.8 (37.9) |
| refine | - | 0.4 (13.3) | 0.4 (13.5) | 0.4 (13.3) | 0.4 (13.0) | - | 0.4 (12.3) |
| header_stage | - | 0.3 (54.8) | 0.3 (55.6) | 0.3 (54.6) | 0.3 (53.6) | - | 0.3 (51.2) |
| regressors | - | 2.8 (29.0) | 2.8 (29.3) | 2.6 (28.3) | 2.8 (28.7) | - | 3.5 (27.2) |
| train_select | - | 0.4 (68.6) | 0.5 (69.8) | 0.4 (67.5) | 0.5 (67.8) | - | 0.6 (65.6) |
| train | - | 8.3 (86.7) | 8.5 (88.1) | 7.7 (85.0) | 8.4 (85.7) | - | 10.5 (83.0) |
| press | - | 0.1 (24.0) | 0.1 (24.3) | 0.1 (23.4) | 0.1 (23.7) | - | 0.2 (23.0) |
| track | - | 4.2 (48.1) | 4.2 (48.6) | 3.9 (47.0) | 4.2 (47.5) | - | 5.1 (44.8) |
| track_adaptive | - | 1.8 (20.1) | 1.9 (20.4) | 1.7 (19.2) | 1.9 (19.8) | - | 2.4 (19.3) |
| track_global | - | 1.8 (18.5) | 1.8 (18.7) | 1.6 (18.1) | 1.8 (18.0) | - | 2.2 (17.5) |
| sample_clock | - | 0.9 (127.6) | 0.9 (129.2) | 0.8 (124.7) | 0.9 (126.4) | - | 1.1 (121.1) |
| payload_stage | - | 0.6 (200.5) | 0.6 (202.9) | 0.5 (196.2) | 0.6 (199.0) | - | 0.7 (189.6) |
| outlier_symbols | - | 0.2 (1.9) | 0.2 (2.0) | 0.2 (2.0) | 0.2 (1.9) | - | 0.2 (1.5) |
| soft_demap | - | 0.1 (0.9) | 0.1 (0.9) | 0.1 (0.9) | 0.1 (0.8) | - | 0.1 (0.8) |
| viterbi | - | 5.3 (55.1) | 5.5 (56.6) | 4.8 (53.3) | 5.3 (53.8) | - | 6.8 (53.7) |
| decode_blocks | - | 0.1 (56.6) | 0.1 (58.1) | 0.0 (54.7) | 0.1 (55.2) | - | 0.1 (55.1) |
| decode_jobs | 0.0 (0.0) | 0.0 (55.3) | 0.0 (56.8) | 0.0 (53.4) | 0.0 (54.0) | 0.0 (0.0) | 0.0 (53.8) |
| cw_jobs | - | 0.0 (0.1) | 0.0 (0.1) | 0.0 (0.1) | 0.0 (0.1) | - | 0.0 (0.1) |
| finish | - | 0.2 (4.4) | 0.2 (4.5) | 0.2 (4.2) | 0.2 (4.5) | - | 0.3 (4.4) |
| encode_block | - | 0.3 (3.4) | 0.3 (3.4) | 0.3 (3.2) | 0.3 (3.4) | - | 0.4 (3.3) |
| detect | 0.3 (1291.8) | 0.1 (447.7) | 0.1 (417.3) | 0.1 (502.2) | 0.1 (419.1) | 0.3 (1343.7) | 0.1 (422.6) |
| receive | 0.0 (1291.8) | 19.5 (984.0) | 21.3 (976.3) | 19.1 (1038.6) | 20.8 (959.4) | 0.0 (1343.7) | 0.4 (741.1) |
| path_total | 0.0 (1346.8) | 0.0 (1045.1) | 0.0 (1036.9) | 0.0 (1099.6) | 0.0 (1020.7) | 0.0 (1402.4) | 0.0 (787.2) |
| total CPU, plain run [ms per s of input] | 1331 | 1016 | 1014 | 1061 | 994 | 1403 | 771 |
| instrumentation overhead [x] | 1.01 | 1.03 | 1.02 | 1.04 | 1.03 | 1.00 | 1.02 |
| result identical with / without wrappers | True | True | True | True | True | True | True |

## Per 1 s bin of the recording

| per 1 s bin | input | mean | p99 | max |
|---|---|---:|---:|---:|
| power edges | noise | 25.1 | 31.4 | 32 |
| coherent_search calls | noise | 226 | 283 | 288 |
| candidates | noise | 0 | 0 | 0 |
| coherent-search FFT calls | noise | 903 | 1.13e+03 | 1152 |
| coherent-search FFT points | noise | 3.96e+07 | 4.96e+07 | 50503680 |
| header attempts | noise | 0 | 0 | 0 |
| power edges | idle1 | 15.6 | 35 | 36 |
| coherent_search calls | idle1 | 78.7 | 253 | 268 |
| candidates | idle1 | 6.91 | 13 | 13 |
| coherent-search FFT calls | idle1 | 315 | 1.01e+03 | 1072 |
| coherent-search FFT points | idle1 | 1.38e+07 | 4.44e+07 | 46996480 |
| header attempts | idle1 | 6.91 | 13 | 13 |
| power edges | idle2 | 15 | 33.2 | 34 |
| coherent_search calls | idle2 | 73.1 | 243 | 258 |
| candidates | idle2 | 7.01 | 13 | 14 |
| coherent-search FFT calls | idle2 | 292 | 973 | 1032 |
| coherent-search FFT points | idle2 | 1.28e+07 | 4.27e+07 | 45242880 |
| header attempts | idle2 | 7.03 | 13 | 14 |
| power edges | idle3 | 16.6 | 35.2 | 36 |
| coherent_search calls | idle3 | 85.8 | 268 | 283 |
| candidates | idle3 | 6.66 | 13 | 14 |
| coherent-search FFT calls | idle3 | 343 | 1.07e+03 | 1132 |
| coherent-search FFT points | idle3 | 1.5e+07 | 4.7e+07 | 49626880 |
| header attempts | idle3 | 6.66 | 13 | 14 |
| power edges | rpm2300 | 14.7 | 35.2 | 36 |
| coherent_search calls | rpm2300 | 71.2 | 261 | 268 |
| candidates | rpm2300 | 6.8 | 13 | 14 |
| coherent-search FFT calls | rpm2300 | 285 | 1.05e+03 | 1072 |
| coherent-search FFT points | rpm2300 | 1.25e+07 | 4.59e+07 | 46996480 |
| header attempts | rpm2300 | 6.8 | 13 | 14 |
| power edges | idle_noise | 26.4 | 30.8 | 31 |
| coherent_search calls | idle_noise | 238 | 277 | 279 |
| candidates | idle_noise | 0 | 0 | 0 |
| coherent-search FFT calls | idle_noise | 950 | 1.11e+03 | 1116 |
| coherent-search FFT points | idle_noise | 4.17e+07 | 4.86e+07 | 48925440 |
| header attempts | idle_noise | 0 | 0 | 0 |
| power edges | ladder | 14.3 | 34 | 37 |
| coherent_search calls | ladder | 76.6 | 261 | 291 |
| candidates | ladder | 6.91 | 13 | 13 |
| coherent-search FFT calls | ladder | 307 | 1.04e+03 | 1164 |
| coherent-search FFT points | ladder | 1.34e+07 | 4.57e+07 | 51029760 |
| header attempts | ladder | 6.92 | 13 | 13 |

## cProfile top (noise, % of profiled tottime)

* rx_v1_sync.py:rho_of: 39.0 %
* _pocketfft.py:_raw_fft: 29.5 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 6.5 %
* rx_v1_sync.py:derotate: 5.2 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 3.5 %
* rx_v1_sync.py:coherent_search: 2.3 %
* _signaltools.py:_freq_domain_conv: 1.1 %
* helper.py:_fix_shape: 0.7 %
* ~:<method 'argmax' of 'numpy.ndarray' objects>: 0.7 %
* _helper.py:fftfreq: 0.7 %

## Decode time per payload burst by rate (idle1)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 497 | 27.9 | 7.6 | 0.3 | 35.7 | 1008 |
| 14.15k | 420 | 29.9 | 7.8 | 0.3 | 38.0 | 1089 |
| 7.08k | 466 | 29.6 | 8.1 | 0.0 | 37.7 | 961 |

Everything else (sync, header, blanker, filter, resample) per burst: 114.2 ms.

## cProfile top (idle1, % of profiled tottime)

* rx_v1_sync.py:rho_of: 16.8 %
* ~:<method 'cumsum' of 'numpy.ndarray' objects>: 13.4 %
* _pocketfft.py:_raw_fft: 12.9 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 5.0 %
* _index_tricks_impl.py:__getitem__: 4.7 %
* fec.py:viterbi: 4.5 %
* rx_v1_eq.py:train: 4.2 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 4.1 %
* rx_v1_sync.py:derotate: 3.5 %
* _upfirdn.py:apply_filter: 2.4 %

## Decode time per payload burst by rate (idle2)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 482 | 27.8 | 7.6 | 0.4 | 35.9 | 1001 |
| 14.15k | 487 | 29.9 | 7.7 | 0.4 | 38.0 | 1019 |
| 7.08k | 429 | 29.5 | 8.2 | 0.0 | 37.8 | 971 |

Everything else (sync, header, blanker, filter, resample) per burst: 110.9 ms.

## cProfile top (idle2, % of profiled tottime)

* rx_v1_sync.py:rho_of: 15.6 %
* ~:<method 'cumsum' of 'numpy.ndarray' objects>: 14.8 %
* _pocketfft.py:_raw_fft: 12.2 %
* _index_tricks_impl.py:__getitem__: 5.2 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 4.9 %
* fec.py:viterbi: 4.7 %
* rx_v1_eq.py:train: 4.3 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 4.0 %
* rx_v1_sync.py:derotate: 3.3 %
* _upfirdn.py:apply_filter: 2.4 %

## Decode time per payload burst by rate (idle3)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 370 | 27.9 | 7.6 | 0.6 | 36.1 | 1000 |
| 14.15k | 471 | 29.4 | 7.7 | 0.3 | 37.4 | 991 |
| 7.08k | 488 | 31.1 | 8.0 | 0.0 | 39.0 | 1016 |

Everything else (sync, header, blanker, filter, resample) per burst: 127.9 ms.

## cProfile top (idle3, % of profiled tottime)

* rx_v1_sync.py:rho_of: 17.8 %
* _pocketfft.py:_raw_fft: 13.7 %
* ~:<method 'cumsum' of 'numpy.ndarray' objects>: 13.2 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 5.1 %
* _index_tricks_impl.py:__getitem__: 4.6 %
* fec.py:viterbi: 4.2 %
* rx_v1_eq.py:train: 4.0 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 3.9 %
* rx_v1_sync.py:derotate: 3.6 %
* _upfirdn.py:apply_filter: 2.3 %

## Decode time per payload burst by rate (rpm2300)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 448 | 27.3 | 7.6 | 0.4 | 35.2 | 945 |
| 14.15k | 482 | 28.9 | 7.7 | 0.1 | 36.7 | 1021 |
| 7.08k | 430 | 31.9 | 8.1 | 0.0 | 40.1 | 1068 |

Everything else (sync, header, blanker, filter, resample) per burst: 112.9 ms.

## cProfile top (rpm2300, % of profiled tottime)

* rx_v1_sync.py:rho_of: 15.6 %
* ~:<method 'cumsum' of 'numpy.ndarray' objects>: 14.7 %
* _pocketfft.py:_raw_fft: 12.3 %
* _index_tricks_impl.py:__getitem__: 5.1 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 5.0 %
* fec.py:viterbi: 4.5 %
* rx_v1_eq.py:train: 4.3 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 4.0 %
* rx_v1_sync.py:derotate: 3.4 %
* _upfirdn.py:apply_filter: 2.4 %

## cProfile top (idle_noise, % of profiled tottime)

* rx_v1_sync.py:rho_of: 38.4 %
* _pocketfft.py:_raw_fft: 29.3 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 6.7 %
* rx_v1_sync.py:derotate: 5.5 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 3.1 %
* rx_v1_sync.py:coherent_search: 2.2 %
* _upfirdn.py:apply_filter: 1.9 %
* _signaltools.py:_freq_domain_conv: 0.9 %
* sync.py:to_baseband: 0.9 %
* _helper.py:fftfreq: 0.7 %

## Decode time per payload burst by rate (ladder)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 483 | 27.1 | 7.5 | 0.2 | 34.8 | 1031 |
| 14.15k | 498 | 26.8 | 7.8 | 0.0 | 34.6 | 1016 |
| 7.08k | 396 | 29.2 | 8.1 | 0.0 | 37.3 | 1081 |

Everything else (sync, header, blanker, filter, resample) per burst: 78.8 ms.

## cProfile top (ladder, % of profiled tottime)

* rx_v1_sync.py:rho_of: 20.3 %
* _pocketfft.py:_raw_fft: 16.0 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 6.6 %
* fec.py:viterbi: 5.7 %
* rx_v1_eq.py:train: 5.3 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 5.1 %
* rx_v1_sync.py:derotate: 4.4 %
* rx_v1_eq.py:track_global: 2.0 %
* rx_v1_eq.py:lagrange: 1.9 %
* rx_v1_eq.py:_local_fit: 1.7 %
