# Burst search v1 against fast (search v2): operation counts per second of input (task 0036 item 4)

Final field path, 10 s windows, 4 jobs on the PC. Old = analysis/results/rx_opcount_20261030_v1, new = ..._fast. FFT points for fast are rx_v1_search.OPS (rank + coarse + fine); MF MACs for fast are direct-form real MACs of the outputs actually needed (polyphase), for v1 the full direct-form matched filter.

| quantity | noise old / new (new/old) | idle1 old / new (new/old) | idle2 old / new (new/old) | idle3 old / new (new/old) | rpm2300 old / new (new/old) | idle_noise old / new (new/old) | ladder old / new (new/old) |
|---|---|---|---|---|---|---|---|
| power edges/s | 24.9 / 24.8 (1.00) | 15.5 / 13.8 (0.89) | 14.9 / 13.4 (0.90) | 16.6 / 14 (0.84) | 14.7 / 13.2 (0.90) | 26.6 / 26.6 (1.00) | 14.3 / 12.9 (0.90) |
| coherent searches/s | 224 / 61.1 (0.27) | 78.2 / 33.7 (0.43) | 73 / 32.5 (0.45) | 86.8 / 34.8 (0.40) | 71.6 / 32 (0.45) | 239 / 65.7 (0.27) | 76.6 / 31.1 (0.41) |
| FFT points/s [k] | 3.94e+04 / 4.09e+03 (0.10) | 1.37e+04 / 2.26e+03 (0.17) | 1.27e+04 / 2.18e+03 (0.17) | 1.52e+04 / 2.32e+03 (0.15) | 1.25e+04 / 2.14e+03 (0.17) | 4.19e+04 / 4.4e+03 (0.10) | 1.34e+04 / 2.08e+03 (0.16) |
| MF MACs/s [M] (direct form of needed outputs) | 1.47e+03 / 15.2 (0.01) | 750 / 8.41 (0.01) | 715 / 8.13 (0.01) | 809 / 8.65 (0.01) | 708 / 8 (0.01) | 1.57e+03 / 16.4 (0.01) | 738 / 7.79 (0.01) |
| total CPU ms per s of input (plain run) | 1,361 / 278 (0.20) | 1,122 / 751 (0.67) | 1,117 / 787 (0.70) | 1,172 / 751 (0.64) | 1,083 / 766 (0.71) | 1,507 / 292 (0.19) | 808 / 473 (0.59) |
| detect (search) inclusive ms per s | 1,367 / 229 (0.17) | 506 / 141 (0.28) | 464 / 142 (0.31) | 549 / 148 (0.27) | 459 / 135 (0.30) | 1,415 / 245 (0.17) | 446 / 126 (0.28) |

## Worst second (impulse inputs and all others; per 1 s bin of the recording)

| input | quantity | old p99 | old max | new p99 | new max |
|---|---|---|---|---|---|
| noise | power edges | 31.4 | 32 | 30.8 | 32 |
| noise | coherent searches | 283 | 288 | 75.9 | 80 |
| noise | FFT points | 4.96e+07 | 5.05e+07 | 5.09e+06 | 5.35e+06 |
| idle1 | power edges | 35 | 36 | 32 | 33 |
| idle1 | coherent searches | 253 | 268 | 86 | 94 |
| idle1 | FFT points | 4.44e+07 | 4.7e+07 | 5.71e+06 | 6.23e+06 |
| idle2 | power edges | 33.2 | 34 | 31.4 | 33 |
| idle2 | coherent searches | 243 | 258 | 85.6 | 89 |
| idle2 | FFT points | 4.27e+07 | 4.52e+07 | 5.69e+06 | 5.92e+06 |
| idle3 | power edges | 35.2 | 36 | 33 | 34 |
| idle3 | coherent searches | 268 | 283 | 90.8 | 97 |
| idle3 | FFT points | 4.7e+07 | 4.96e+07 | 6.04e+06 | 6.42e+06 |
| rpm2300 | power edges | 35.2 | 36 | 33.2 | 34 |
| rpm2300 | coherent searches | 261 | 268 | 89.6 | 93 |
| rpm2300 | FFT points | 4.59e+07 | 4.7e+07 | 5.96e+06 | 6.18e+06 |
| idle_noise | power edges | 30.8 | 31 | 30.8 | 31 |
| idle_noise | coherent searches | 277 | 279 | 74.6 | 75 |
| idle_noise | FFT points | 4.86e+07 | 4.89e+07 | 5e+06 | 5.03e+06 |
| ladder | power edges | 34 | 37 | 33 | 33 |
| ladder | coherent searches | 261 | 291 | 87.6 | 91 |
| ladder | FFT points | 4.57e+07 | 5.1e+07 | 5.83e+06 | 6.04e+06 |

## Share of CPU per stage (exclusive % of path; old | new)

| stage | noise old | noise new | idle1 old | idle1 new | idle2 old | idle2 new | idle3 old | idle3 new | rpm2300 old | rpm2300 new | idle_noise old | idle_noise new | ladder old | ladder new |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| resample_in | - | - | 1.6 | 2.4 | 1.6 | 2.2 | 1.5 | 2.3 | 1.6 | 2.3 | 1.3 | 5.9 | - | - |
| to_baseband | 0.6 | 3.3 | 1.4 | 2.1 | 1.4 | 2.0 | 1.4 | 2.0 | 1.5 | 2.0 | 1.0 | 5.3 | 1.0 | 1.5 |
| blanker_detect | 0.5 | 2.6 | 0.2 | 0.4 | 0.3 | 0.4 | 0.2 | 0.4 | 0.3 | 0.4 | 0.2 | 0.9 | 0.7 | 1.2 |
| blanker_bandpower | 1.9 | 10.1 | 1.1 | 1.7 | 1.2 | 1.6 | 1.1 | 1.6 | 1.3 | 1.6 | 1.0 | 4.3 | 2.8 | 4.5 |
| blanker_apply | 0.0 | 0.0 | 0.0 | 0.1 | 0.0 | 0.1 | 0.0 | 0.1 | 0.0 | 0.1 | 0.0 | 0.2 | 0.0 | 0.0 |
| channel_filter | 1.0 | 4.9 | 1.2 | 1.8 | 1.3 | 1.8 | 1.2 | 1.7 | 1.4 | 1.8 | 1.0 | 4.7 | 1.5 | 2.4 |
| decimate | - | 2.8 | - | 1.1 | - | 1.0 | - | 1.0 | - | 1.0 | - | 2.6 | - | 1.6 |
| power_edges | 0.9 | 10.1 | 1.1 | 3.8 | 1.1 | 3.6 | 1.0 | 3.7 | 1.1 | 3.7 | 0.8 | 9.6 | 1.4 | 5.7 |
| rank_hypotheses | - | 1.6 | - | 0.3 | - | 0.3 | - | 0.3 | - | 0.3 | - | 1.6 | - | 0.4 |
| coarse | - | 25.0 | - | 5.2 | - | 5.1 | - | 5.6 | - | 4.9 | - | 25.9 | - | 7.2 |
| fine | - | 4.2 | - | 0.9 | - | 0.8 | - | 0.9 | - | 0.8 | - | 4.3 | - | 1.2 |
| mf_grid | - | 8.1 | - | 1.7 | - | 1.6 | - | 1.7 | - | 1.6 | - | 8.1 | - | 2.3 |
| mf_at | - | 6.7 | - | 1.4 | - | 1.4 | - | 1.5 | - | 1.4 | - | 7.2 | - | 2.0 |
| detect_v2 | - | 3.8 | - | 0.8 | - | 0.7 | - | 0.8 | - | 0.7 | - | 3.7 | - | 1.0 |
| coherent_search | 49.5 | - | 22.4 | - | 20.7 | - | 23.2 | - | 21.0 | - | 49.1 | - | 26.9 | - |
| fft | 30.1 | 16.8 | 13.4 | 3.9 | 12.6 | 3.6 | 14.2 | 3.9 | 12.8 | 3.6 | 29.7 | 16.0 | 17.1 | 5.3 |
| matched_filter | 9.9 | - | 7.0 | 3.4 | 6.7 | 3.2 | 7.1 | 3.3 | 6.6 | 3.3 | 10.1 | - | 8.5 | 4.5 |
| derotate | 5.2 | - | 3.6 | 1.9 | 3.5 | 1.8 | 3.7 | 1.9 | 3.5 | 1.9 | 5.5 | - | 4.8 | 2.8 |
| refine | - | - | 0.4 | 0.5 | 0.4 | 0.5 | 0.3 | 0.5 | 0.4 | 0.5 | - | - | 0.5 | 0.7 |
| header_stage | - | - | 0.3 | 0.4 | 0.3 | 0.4 | 0.3 | 0.4 | 0.3 | 0.4 | - | - | 0.4 | 0.5 |
| regressors | - | - | 2.8 | 4.1 | 2.9 | 3.9 | 2.6 | 3.9 | 2.8 | 4.0 | - | - | 3.7 | 5.6 |
| train_select | - | - | 0.4 | 0.7 | 0.5 | 0.6 | 0.4 | 0.6 | 0.5 | 0.6 | - | - | 0.6 | 0.9 |
| train | - | - | 7.8 | 11.5 | 8.2 | 10.9 | 7.3 | 10.9 | 7.9 | 11.1 | - | - | 10.2 | 16.4 |
| press | - | - | 0.1 | 0.2 | 0.1 | 0.2 | 0.1 | 0.2 | 0.1 | 0.2 | - | - | 0.2 | 0.2 |
| track | - | - | 4.1 | 6.0 | 4.3 | 5.6 | 3.8 | 5.6 | 4.2 | 5.8 | - | - | 5.3 | 8.1 |
| track_adaptive | - | - | 1.7 | 2.6 | 1.8 | 2.5 | 1.6 | 2.4 | 1.8 | 2.5 | - | - | 2.3 | 3.7 |
| track_global | - | - | 1.7 | 2.5 | 1.8 | 2.4 | 1.6 | 2.3 | 1.7 | 2.4 | - | - | 2.2 | 3.6 |
| sample_clock | - | - | 0.9 | 1.4 | 1.0 | 1.3 | 0.9 | 1.3 | 0.9 | 1.3 | - | - | 1.2 | 1.8 |
| payload_stage | - | - | 0.6 | 0.8 | 0.6 | 0.8 | 0.5 | 0.8 | 0.6 | 0.8 | - | - | 0.7 | 1.1 |
| outlier_symbols | - | - | 0.2 | 0.3 | 0.2 | 0.3 | 0.2 | 0.3 | 0.2 | 0.3 | - | - | 0.2 | 0.3 |
| soft_demap | - | - | 0.1 | 0.1 | 0.1 | 0.1 | 0.1 | 0.1 | 0.1 | 0.1 | - | - | 0.1 | 0.2 |
| viterbi | - | - | 4.7 | 7.3 | 4.9 | 6.9 | 4.3 | 6.9 | 4.7 | 6.8 | - | - | 6.4 | 11.0 |
| decode_blocks | - | - | 0.1 | 0.1 | 0.1 | 0.1 | 0.0 | 0.1 | 0.1 | 0.1 | - | - | 0.1 | 0.1 |
| decode_jobs | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| cw_jobs | - | - | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | - | - | 0.0 | 0.0 |
| finish | - | - | 0.2 | 0.3 | 0.2 | 0.3 | 0.2 | 0.3 | 0.2 | 0.3 | - | - | 0.3 | 0.4 |
| encode_block | - | - | 0.3 | 0.4 | 0.3 | 0.4 | 0.3 | 0.4 | 0.3 | 0.4 | - | - | 0.4 | 0.7 |
| detect | 0.3 | 0.0 | 0.1 | 0.0 | 0.1 | 0.0 | 0.1 | 0.0 | 0.1 | 0.0 | 0.3 | 0.0 | 0.1 | 0.0 |
| receive | 0.0 | 0.0 | 20.4 | 28.2 | 22.0 | 31.6 | 20.5 | 30.1 | 22.0 | 31.1 | 0.0 | 0.0 | 0.4 | 0.7 |
| path_total | 0.0 | 0.1 | 0.0 | 0.1 | 0.0 | 0.1 | 0.0 | 0.1 | 0.0 | 0.1 | 0.0 | 0.1 | 0.0 | 0.1 |

## False candidates (candidates in the own range without a valid header)

| input | candidates/s old | new | header OK bursts/s old | new | false/s old | false/s new | post-detect ms per candidate (refine + header_stage) old | new |
|---|---|---|---|---|---|---|---|---|
| noise | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | - | - |
| idle1 | 6.91 | 6.91 | 6.91 | 6.91 | 0.00 | 0.00 | 10.7 | 10.3 |
| idle2 | 7.01 | 7.01 | 7.00 | 7.00 | 0.01 | 0.01 | 10.7 | 10.3 |
| idle3 | 6.66 | 6.65 | 6.64 | 6.64 | 0.01 | 0.01 | 10.5 | 10.1 |
| rpm2300 | 6.80 | 6.80 | 6.80 | 6.80 | 0.00 | 0.00 | 10.2 | 10.4 |
| idle_noise | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | - | - |
| ladder | 6.91 | 6.91 | 6.90 | 6.90 | 0.01 | 0.01 | 9.8 | 9.4 |

Cost per false candidate: the post-detect cost of a candidate (sync refine + header equalisation, header_stage) is the same for v1 and fast, since both hand the same kind of candidate to the receiver; a false candidate costs this much on top of the search. Bursts decoded (header OK / payload OK, own range):

| input | hdr OK old | new | payload OK old | new |
|---|---|---|---|---|
| noise | 0 | 0 | 0 | 0 |
| idle1 | 1244 | 1244 | 1115 | 1116 |
| idle2 | 1260 | 1260 | 1148 | 1149 |
| idle3 | 1196 | 1196 | 1083 | 1082 |
| rpm2300 | 1224 | 1224 | 1133 | 1133 |
| idle_noise | 0 | 0 | 0 | 0 |
| ladder | 1242 | 1242 | 1139 | 1138 |
