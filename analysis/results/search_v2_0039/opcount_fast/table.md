# Receiver operation counts per second of input (task 0034 item 1)

Final field path (blanker + channel filter + in-channel retry), windows of 10 s with 1 s overlap; rates per second of processed input (226.4 kS/s baseband). Setup in results.json.

## Operations per second of input

| per second of input | noise | ladder |
|---|---:|---:|
| input samples resampled 250k to 226.4k [kS] | 0 | 0 |
| blanker detector samples [kS] | 226 | 226 |
| blanker band-power samples [kS] | 453 | 453 |
| blanker events [1] | 0 | 0 |
| channel filter samples (125 taps) [kS] | 226 | 226 |
| power-edge samples (decimate 4) [kS] | 226 | 226 |
| power edges [1] | 24.9 | 14.3 |
| coherent_search calls (CFO hypotheses) [1] | 61.3 | 34.3 |
| coherent_search fine cells (1024 pt) [1] | 141 | 60 |
| coherent_search FFT calls [1] | 252 | 123 |
| coherent_search FFT points rows x nfft [k] | 4,311 | 2,350 |
| coherent_search FFT flops (est) [Mflop] | 159 | 86.2 |
| candidates (detect output) [1] | 0 | 6.9 |
| refine calls [1] | 0 | 6.95 |
| header attempts (header_stage) [1] | 0 | 6.89 |
| payload_stage calls [1] | 0 | 6.87 |
| sample_clock grids (13 retrains each) [1] | 0 | 6.82 |
| matched-filter calls [1] | 202 | 94.3 |
| matched-filter samples [kS] | 0 | 272 |
| matched-filter MACs real, direct form (est) [MMAC] | 18.6 | 9.44 |
| derotate samples [kS] | 97.7 | 54.5 |
| regressor rows (Lagrange rows) [k] | 0 | 17.8 |
| train() calls [1] | 0 | 338 |
| train() complex MACs (est) [MMAC] | 0 | 0.95 |
| FFT calls outside coherent_search (pilot ramp) [1] | 0 | 129 |
| header codewords decoded [1] | 0 | 6.89 |
| payload codewords decoded [1] | 0 | 6.82 |
| retry codewords decoded [1] | 0 | 0.015 |
| Viterbi trellis steps, header [k] | 0 | 1.25 |
| Viterbi trellis steps, payload [k] | 0 | 13.9 |
| Viterbi trellis steps, retry [k] | 0 | 0.0305 |
| soft-demap symbols, payload [k] | 0 | 6.69 |
| search v2: ranking FFT points (rank_hypotheses, part of the FFT points above) [k] | 102 | 58.6 |
| search v2: FFT points counted by the wrapper (cross-check = FFT points above) [k] | 4,311 | 2,350 |
| search v2: decimation MACs (81-tap FIR, 4:1, real MACs) [MMAC] | 9.17 | 9.17 |
| search v2: coarse searches counted by the module (rx_v1_search.OPS) [1] | 61.3 | 34.2 |
| search v2: rank_hypotheses calls [1] | 24.9 | 14.3 |

## Share of Python CPU time

| stage: exclusive share of path CPU % (inclusive ms per s of input) | noise | ladder |
|---|---:|---:|
| to_baseband | 3.2 (9.8) | 1.5 (7.8) |
| blanker_detect | 2.5 (36.4) | 1.2 (29.0) |
| blanker_bandpower | 9.4 (28.9) | 4.5 (22.9) |
| blanker_apply | 0.0 (0.0) | 0.0 (0.0) |
| channel_filter | 4.5 (13.8) | 2.3 (11.9) |
| decimate | 2.6 (7.9) | 1.6 (7.9) |
| power_edges | 8.8 (27.0) | 5.4 (27.4) |
| rank_hypotheses | 1.3 (6.8) | 0.5 (3.9) |
| coarse | 21.9 (121.6) | 7.3 (66.8) |
| fine | 6.6 (64.1) | 1.7 (27.6) |
| mf_grid | 7.2 (22.1) | 2.4 (12.2) |
| mf_at | 10.6 (32.6) | 2.8 (14.2) |
| detect_v2 | 6.1 (246.3) | 1.8 (142.7) |
| fft | 15.2 (46.6) | 5.7 (28.9) |
| matched_filter | - | 4.5 (23.1) |
| derotate | - | 2.8 (14.0) |
| refine | - | 0.7 (12.7) |
| header_stage | - | 0.5 (52.1) |
| regressors | - | 5.5 (28.0) |
| train_select | - | 0.9 (63.8) |
| train | - | 15.9 (81.0) |
| press | - | 0.2 (22.8) |
| track | - | 7.9 (44.7) |
| track_adaptive | - | 3.6 (18.9) |
| track_global | - | 3.5 (18.0) |
| sample_clock | - | 1.8 (120.4) |
| payload_stage | - | 1.1 (189.1) |
| outlier_symbols | - | 0.3 (1.5) |
| soft_demap | - | 0.2 (0.8) |
| viterbi | - | 10.2 (51.9) |
| decode_blocks | - | 0.1 (53.2) |
| decode_jobs | 0.0 (0.0) | 0.0 (51.9) |
| cw_jobs | - | 0.0 (0.1) |
| finish | - | 0.4 (4.3) |
| encode_block | - | 0.6 (3.3) |
| detect | 0.0 (246.3) | 0.0 (142.8) |
| receive | 0.0 (246.3) | 0.7 (460.2) |
| path_total | 0.1 (306.6) | 0.1 (509.2) |
| total CPU, plain run [ms per s of input] | 309 | 491 |
| instrumentation overhead [x] | 0.99 | 1.04 |
| result identical with / without wrappers | True | True |

## Per 1 s bin of the recording

| per 1 s bin | input | mean | p99 | max |
|---|---|---:|---:|---:|
| power edges | noise | 25.1 | 31.4 | 32 |
| coherent_search calls | noise | 61.5 | 77.6 | 80 |
| candidates | noise | 0 | 0 | 0 |
| coherent-search FFT calls | noise | 253 | 323 | 327 |
| coherent-search FFT points | noise | 4.33e+06 | 5.47e+06 | 5618688 |
| header attempts | noise | 0 | 0 | 0 |
| power edges | ladder | 14.3 | 34 | 37 |
| coherent_search calls | ladder | 34.3 | 92.2 | 101 |
| candidates | ladder | 6.91 | 13 | 13 |
| coherent-search FFT calls | ladder | 123 | 327 | 367 |
| coherent-search FFT points | ladder | 2.36e+06 | 6.29e+06 | 6959744 |
| header attempts | ladder | 6.92 | 13 | 13 |

## cProfile top (noise, % of profiled tottime)


## Decode time per payload burst by rate (ladder)

| rate | payload bursts | payload_stage ms | decode ms | retry decode ms | total ms | payload symbols |
|---|---:|---:|---:|---:|---:|---:|
| 28.3k | 483 | 26.1 | 7.2 | 0.2 | 33.5 | 1031 |
| 14.15k | 498 | 26.6 | 7.6 | 0.0 | 34.2 | 1016 |
| 7.08k | 396 | 30.4 | 7.7 | 0.0 | 38.1 | 1081 |

Everything else (sync, header, blanker, filter, resample) per burst: 38.9 ms.

## cProfile top (ladder, % of profiled tottime)

