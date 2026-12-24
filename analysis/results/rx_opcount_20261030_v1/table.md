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
| resample_in | - | 1.6 (18.4) | 1.6 (18.4) | 1.5 (18.5) | 1.6 (18.4) | 1.3 (18.5) | - |
| to_baseband | 0.6 (9.2) | 1.4 (16.0) | 1.4 (16.4) | 1.4 (16.5) | 1.5 (16.7) | 1.0 (15.3) | 1.0 (8.1) |
| blanker_detect | 0.5 (34.1) | 0.2 (15.8) | 0.3 (16.4) | 0.2 (16.4) | 0.3 (16.9) | 0.2 (17.0) | 0.7 (30.0) |
| blanker_bandpower | 1.9 (26.9) | 1.1 (12.9) | 1.2 (13.5) | 1.1 (13.4) | 1.3 (14.0) | 1.0 (14.3) | 2.8 (23.7) |
| blanker_apply | 0.0 (0.0) | 0.0 (0.5) | 0.0 (0.6) | 0.0 (0.6) | 0.0 (0.6) | 0.0 (0.5) | 0.0 (0.0) |
| channel_filter | 1.0 (14.4) | 1.2 (13.7) | 1.3 (14.4) | 1.2 (14.6) | 1.4 (15.3) | 1.0 (15.3) | 1.5 (12.8) |
| power_edges | 0.9 (12.9) | 1.1 (12.6) | 1.1 (12.5) | 1.0 (12.5) | 1.1 (12.4) | 0.8 (12.2) | 1.4 (11.6) |
| coherent_search | 49.5 (1350.3) | 22.4 (492.2) | 20.7 (450.2) | 23.2 (534.8) | 21.0 (445.5) | 49.1 (1398.7) | 26.9 (433.1) |
| fft | 30.1 (428.4) | 13.4 (156.0) | 12.6 (145.0) | 14.2 (171.6) | 12.8 (143.2) | 29.7 (439.6) | 17.1 (142.6) |
| matched_filter | 9.9 (141.4) | 7.0 (81.9) | 6.7 (77.0) | 7.1 (86.0) | 6.6 (74.4) | 10.1 (149.4) | 8.5 (70.9) |
| derotate | 5.2 (74.5) | 3.6 (42.2) | 3.5 (40.1) | 3.7 (45.0) | 3.5 (39.3) | 5.5 (82.0) | 4.8 (39.6) |
| refine | - | 0.4 (14.7) | 0.4 (15.1) | 0.3 (13.9) | 0.4 (13.7) | - | 0.5 (13.3) |
| header_stage | - | 0.3 (58.9) | 0.3 (60.4) | 0.3 (56.0) | 0.3 (55.5) | - | 0.4 (54.4) |
| regressors | - | 2.8 (32.2) | 2.9 (33.3) | 2.6 (32.0) | 2.8 (31.7) | - | 3.7 (30.6) |
| train_select | - | 0.4 (71.5) | 0.5 (74.0) | 0.4 (70.1) | 0.5 (69.5) | - | 0.6 (66.8) |
| train | - | 7.8 (90.5) | 8.2 (93.8) | 7.3 (88.8) | 7.9 (88.7) | - | 10.2 (85.0) |
| press | - | 0.1 (25.6) | 0.1 (26.7) | 0.1 (25.2) | 0.1 (25.7) | - | 0.2 (24.3) |
| track | - | 4.1 (52.5) | 4.3 (54.3) | 3.8 (51.5) | 4.2 (51.7) | - | 5.3 (49.2) |
| track_adaptive | - | 1.7 (21.1) | 1.8 (21.8) | 1.6 (20.6) | 1.8 (20.9) | - | 2.3 (20.3) |
| track_global | - | 1.7 (19.6) | 1.8 (20.1) | 1.6 (18.8) | 1.7 (18.9) | - | 2.2 (18.6) |
| sample_clock | - | 0.9 (137.5) | 1.0 (142.8) | 0.9 (135.9) | 0.9 (136.6) | - | 1.2 (129.9) |
| payload_stage | - | 0.6 (215.9) | 0.6 (224.0) | 0.5 (215.7) | 0.6 (214.5) | - | 0.7 (203.5) |
| outlier_symbols | - | 0.2 (2.1) | 0.2 (2.3) | 0.2 (2.3) | 0.2 (2.1) | - | 0.2 (1.6) |
| soft_demap | - | 0.1 (1.0) | 0.1 (1.0) | 0.1 (0.9) | 0.1 (0.9) | - | 0.1 (0.9) |
| viterbi | - | 4.7 (54.8) | 4.9 (56.3) | 4.3 (52.3) | 4.7 (53.2) | - | 6.4 (53.3) |
| decode_blocks | - | 0.1 (56.4) | 0.1 (57.9) | 0.0 (53.8) | 0.1 (54.7) | - | 0.1 (54.7) |
| decode_jobs | 0.0 (0.0) | 0.0 (55.1) | 0.0 (56.5) | 0.0 (52.5) | 0.0 (53.5) | 0.0 (0.0) | 0.0 (53.5) |
| cw_jobs | - | 0.0 (0.1) | 0.0 (0.1) | 0.0 (0.1) | 0.0 (0.1) | - | 0.0 (0.1) |
| finish | - | 0.2 (4.9) | 0.2 (4.8) | 0.2 (4.5) | 0.2 (4.9) | - | 0.3 (4.7) |
| encode_block | - | 0.3 (3.6) | 0.3 (3.6) | 0.3 (3.4) | 0.3 (3.5) | - | 0.4 (3.4) |
| detect | 0.3 (1366.9) | 0.1 (506.2) | 0.1 (464.0) | 0.1 (548.9) | 0.1 (459.2) | 0.3 (1414.6) | 0.1 (445.9) |
| receive | 0.0 (1366.9) | 20.4 (1097.8) | 22.0 (1082.2) | 20.5 (1144.4) | 22.0 (1052.1) | 0.0 (1414.6) | 0.4 (782.9) |
| path_total | 0.0 (1424.9) | 0.0 (1162.5) | 0.0 (1148.7) | 0.0 (1211.4) | 0.0 (1120.4) | 0.0 (1481.6) | 0.0 (834.2) |
| total CPU, plain run [ms per s of input] | 1361 | 1122 | 1117 | 1172 | 1083 | 1507 | 808 |
| instrumentation overhead [x] | 1.05 | 1.04 | 1.03 | 1.03 | 1.03 | 0.98 | 1.03 |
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

* rx_v1_sync.py:rho_of: 39.7 %
* _pocketfft.py:_raw_fft: 29.7 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 6.4 %
* rx_v1_sync.py:derotate: 5.2 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 3.1 %
* rx_v1_sync.py:coherent_search: 2.2 %
* _signaltools.py:_freq_domain_conv: 1.1 %
* helper.py:_fix_shape: 0.7 %
* ~:<method 'argmax' of 'numpy.ndarray' objects>: 0.7 %
* ~:<built-in method numpy.array>: 0.6 %

## Decode time per payload burst by rate (idle1)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 497 | 30.1 | 7.6 | 0.2 | 38.0 | 1008 |
| 14.15k | 420 | 32.6 | 7.7 | 0.3 | 40.6 | 1089 |
| 7.08k | 466 | 31.3 | 8.1 | 0.0 | 39.5 | 961 |

Everything else (sync, header, blanker, filter, resample) per burst: 129.0 ms.

## cProfile top (idle1, % of profiled tottime)

* rx_v1_sync.py:rho_of: 17.0 %
* ~:<method 'cumsum' of 'numpy.ndarray' objects>: 14.3 %
* _pocketfft.py:_raw_fft: 12.5 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 5.0 %
* _index_tricks_impl.py:__getitem__: 4.9 %
* rx_v1_eq.py:train: 4.1 %
* fec.py:viterbi: 3.9 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 3.9 %
* rx_v1_sync.py:derotate: 3.3 %
* _upfirdn.py:apply_filter: 2.2 %

## Decode time per payload burst by rate (idle2)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 482 | 30.8 | 7.7 | 0.4 | 38.9 | 1001 |
| 14.15k | 487 | 32.6 | 7.7 | 0.3 | 40.6 | 1019 |
| 7.08k | 429 | 33.0 | 8.2 | 0.0 | 41.2 | 971 |

Everything else (sync, header, blanker, filter, resample) per burst: 123.8 ms.

## cProfile top (idle2, % of profiled tottime)

* rx_v1_sync.py:rho_of: 16.0 %
* ~:<method 'cumsum' of 'numpy.ndarray' objects>: 15.4 %
* _pocketfft.py:_raw_fft: 11.9 %
* _index_tricks_impl.py:__getitem__: 5.3 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 4.9 %
* rx_v1_eq.py:train: 4.2 %
* fec.py:viterbi: 4.0 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 3.8 %
* rx_v1_sync.py:derotate: 3.2 %
* _upfirdn.py:apply_filter: 2.1 %

## Decode time per payload burst by rate (idle3)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 370 | 31.0 | 7.6 | 0.5 | 39.1 | 1000 |
| 14.15k | 471 | 31.9 | 7.6 | 0.3 | 39.8 | 991 |
| 7.08k | 488 | 34.4 | 7.8 | 0.0 | 42.1 | 1016 |

Everything else (sync, header, blanker, filter, resample) per burst: 142.0 ms.

## cProfile top (idle3, % of profiled tottime)

* rx_v1_sync.py:rho_of: 18.0 %
* ~:<method 'cumsum' of 'numpy.ndarray' objects>: 14.2 %
* _pocketfft.py:_raw_fft: 13.4 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 5.0 %
* _index_tricks_impl.py:__getitem__: 4.9 %
* rx_v1_eq.py:train: 3.8 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 3.8 %
* fec.py:viterbi: 3.7 %
* rx_v1_sync.py:derotate: 3.5 %
* _upfirdn.py:apply_filter: 2.1 %

## Decode time per payload burst by rate (rpm2300)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 448 | 29.7 | 7.6 | 0.3 | 37.6 | 945 |
| 14.15k | 482 | 31.6 | 7.7 | 0.1 | 39.4 | 1021 |
| 7.08k | 430 | 33.7 | 7.9 | 0.0 | 41.6 | 1068 |

Everything else (sync, header, blanker, filter, resample) per burst: 125.3 ms.

## cProfile top (rpm2300, % of profiled tottime)

* rx_v1_sync.py:rho_of: 15.7 %
* ~:<method 'cumsum' of 'numpy.ndarray' objects>: 15.6 %
* _pocketfft.py:_raw_fft: 11.9 %
* _index_tricks_impl.py:__getitem__: 5.4 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 5.0 %
* fec.py:viterbi: 4.2 %
* rx_v1_eq.py:train: 4.2 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 3.9 %
* rx_v1_sync.py:derotate: 3.2 %
* _upfirdn.py:apply_filter: 2.2 %

## cProfile top (idle_noise, % of profiled tottime)

* rx_v1_sync.py:rho_of: 39.2 %
* _pocketfft.py:_raw_fft: 29.7 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 6.5 %
* rx_v1_sync.py:derotate: 5.3 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 3.1 %
* rx_v1_sync.py:coherent_search: 2.0 %
* _upfirdn.py:apply_filter: 1.8 %
* _signaltools.py:_freq_domain_conv: 0.9 %
* sync.py:to_baseband: 0.9 %
* ~:<built-in method numpy.arange>: 0.7 %

## Decode time per payload burst by rate (ladder)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 483 | 27.9 | 7.4 | 0.2 | 35.5 | 1031 |
| 14.15k | 498 | 29.9 | 7.7 | 0.0 | 37.7 | 1016 |
| 7.08k | 396 | 31.3 | 8.0 | 0.0 | 39.4 | 1081 |

Everything else (sync, header, blanker, filter, resample) per burst: 83.6 ms.

## cProfile top (ladder, % of profiled tottime)

* rx_v1_sync.py:rho_of: 21.1 %
* _pocketfft.py:_raw_fft: 16.2 %
* ~:<built-in method scipy.fft._pocketfft.pypocketfft.c2c>: 6.7 %
* fec.py:viterbi: 5.2 %
* rx_v1_eq.py:train: 5.1 %
* ~:<method 'reduce' of 'numpy.ufunc' objects>: 5.1 %
* rx_v1_sync.py:derotate: 4.4 %
* rx_v1_eq.py:lagrange: 2.0 %
* rx_v1_eq.py:track_global: 2.0 %
* rx_v1_eq.py:_local_fit: 1.7 %
