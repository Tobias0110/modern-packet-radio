# Coverage of cpp/src (after), task 0086 C

Build: `cpp/build.py coverage` (vext, -O0, gcov); tests: `bin/modem_tests` default sets (no slow). Total: lines 5319/5563 (95.6 %), branches 3127/3775 (82.8 %), exception edges excluded. Uncovered columns are line numbers (error = rule of thumb on the text).

| file | lines hit/total | % | branches hit/total | % | uncovered: error paths | other | propagation of a callee error (allocation failure) | unreachable by construction | kernel variant |
|---|---|---|---|---|---|---|---|---|---|
| base/buffer.h | 40/41 | 97.6 | 29/40 | 72.5 |  |  | 34 |  |  |
| base/check.cpp | 8/8 | 100.0 | 0/0 | - |  |  |  |  |  |
| base/error.cpp | 8/8 | 100.0 | 4/4 | 100.0 |  |  |  |  |  |
| base/error_or.h | 93/94 | 98.9 | 43/57 | 75.4 |  |  |  | 116 |  |
| base/matrix.h | 57/58 | 98.3 | 64/87 | 73.6 |  |  | 85 |  |  |
| base/span.h | 12/12 | 100.0 | 10/13 | 76.9 |  |  |  |  |  |
| base/stage_timing.h | 56/56 | 100.0 | 19/20 | 95.0 |  |  |  |  |  |
| base/string.cpp | 58/61 | 95.1 | 26/34 | 76.5 |  |  |  | 18,53-54 |  |
| base/string.h | 7/7 | 100.0 | 0/0 | - |  |  |  |  |  |
| dsp/fft.cpp | 88/93 | 94.6 | 63/68 | 92.6 |  |  | 44,47,75,78 | 84 |  |
| dsp/fft.h | 2/2 | 100.0 | 0/0 | - |  |  |  |  |  |
| dsp/fft_bank.cpp | 92/96 | 95.8 | 60/68 | 88.2 |  |  | 78,81,84 | 99 |  |
| dsp/fft_bank.h | 2/2 | 100.0 | 0/0 | - |  |  |  |  |  |
| dsp/fft_kernel_pffft.cpp | 21/24 | 87.5 | 17/24 | 70.8 |  |  |  | 20 | 28-29 |
| dsp/fft_kernel_scalar.cpp | 29/29 | 100.0 | 21/22 | 95.5 |  |  |  |  |  |
| dsp/fft_select_vext.cpp | 6/6 | 100.0 | 2/2 | 100.0 |  |  |  |  |  |
| dsp/rate_adapter.cpp | 89/91 | 97.8 | 26/32 | 81.2 |  |  | 79,82 |  |  |
| dsp/rate_adapter.h | 6/6 | 100.0 | 0/0 | - |  |  |  |  |  |
| dsp/rate_adapter_kernel_scalar.cpp | 13/13 | 100.0 | 4/4 | 100.0 |  |  |  |  |  |
| dsp/rate_adapter_select_vext.cpp | 4/4 | 100.0 | 0/0 | - |  |  |  |  |  |
| dsp/small_linalg.cpp | 41/41 | 100.0 | 42/56 | 75.0 |  |  |  |  |  |
| fec/bit_packing.cpp | 16/16 | 100.0 | 12/12 | 100.0 |  |  |  |  |  |
| fec/codeword_encoder.cpp | 35/39 | 89.7 | 16/20 | 80.0 |  |  | 20,23,26 | 56 |  |
| fec/conv_encoder.cpp | 24/24 | 100.0 | 10/10 | 100.0 |  |  |  |  |  |
| fec/interleaver.cpp | 58/62 | 93.5 | 29/34 | 85.3 |  |  | 51,70,89 | 31 |  |
| fec/puncture.cpp | 55/56 | 98.2 | 39/46 | 84.8 |  |  |  | 40 |  |
| fec/quantise.cpp | 43/45 | 95.6 | 30/32 | 93.8 |  |  |  | 28,68 |  |
| fec/soft_status.cpp | 14/14 | 100.0 | 6/6 | 100.0 |  |  |  |  |  |
| fec/soft_status.h | 1/1 | 100.0 | 0/0 | - |  |  |  |  |  |
| fec/viterbi.cpp | 47/50 | 94.0 | 29/32 | 90.6 |  |  | 20,23,26 |  |  |
| fec/viterbi.h | 1/1 | 100.0 | 0/0 | - |  |  |  |  |  |
| fec/viterbi_kernel_scalar.cpp | 54/54 | 100.0 | 36/40 | 90.0 |  |  |  |  |  |
| fec/viterbi_kernel_vext.cpp | 55/55 | 100.0 | 23/26 | 88.5 |  |  |  |  |  |
| fec/viterbi_select_vext.cpp | 4/4 | 100.0 | 0/0 | - |  |  |  |  |  |
| frame/crc.cpp | 27/27 | 100.0 | 12/12 | 100.0 |  |  |  |  |  |
| frame/header.cpp | 120/120 | 100.0 | 87/90 | 96.7 |  |  |  |  |  |
| frame/header_block.cpp | 44/52 | 84.6 | 15/24 | 62.5 |  |  | 27,34,37,40,43 | 65,68,77 |  |
| frame/header_block.h | 1/1 | 100.0 | 0/0 | - |  |  |  |  |  |
| frame/payload.cpp | 109/111 | 98.2 | 66/72 | 91.7 |  |  | 77,91 |  |  |
| frame/scrambler.cpp | 61/62 | 98.4 | 28/30 | 93.3 |  |  | 14 |  |  |
| frame/tx_frame.cpp | 97/107 | 90.7 | 49/62 | 79.0 |  |  | 41,44,47,50,68,71,133,137 | 80,90 |  |
| rx/blanker.cpp | 265/273 | 97.1 | 142/170 | 83.5 |  | 231-232,371 |  | 225,256,276,285,305 |  |
| rx/blanker.h | 2/2 | 100.0 | 0/0 | - |  |  |  |  |  |
| rx/blanker_kernel_scalar.cpp | 24/24 | 100.0 | 13/18 | 72.2 |  |  |  |  |  |
| rx/blanker_select_vext.cpp | 8/8 | 100.0 | 0/0 | - |  |  |  |  |  |
| rx/burst_queue.cpp | 56/58 | 96.6 | 44/50 | 88.0 |  |  |  | 34,47 |  |
| rx/burst_queue.h | 6/6 | 100.0 | 0/0 | - |  |  |  |  |  |
| rx/clock_grid.cpp | 178/188 | 94.7 | 147/179 | 82.1 |  | 199,220 | 102,175,200,205,218 | 100,130,133 |  |
| rx/clock_grid.h | 9/9 | 100.0 | 1/2 | 50.0 |  |  |  |  |  |
| rx/decimator.cpp | 97/99 | 98.0 | 47/50 | 94.0 |  |  | 63,66 |  |  |
| rx/decimator.h | 2/2 | 100.0 | 0/0 | - |  |  |  |  |  |
| rx/demap.cpp | 39/39 | 100.0 | 46/46 | 100.0 |  |  |  |  |  |
| rx/demodulator.cpp | 645/691 | 93.3 | 372/524 | 71.0 | 143,160,230,276,283,426,539,544 | 382,385,393,421-423,475-477,612-613,647-648 | 92,98,112,116,238-248,253-257,262,439,473,492,565,610,629,645,662,704,778,867,875 |  |  |
| rx/demodulator.h | 12/12 | 100.0 | 9/9 | 100.0 |  |  |  |  |  |
| rx/equalizer.cpp | 203/208 | 97.6 | 147/170 | 86.5 | 147,157,179,242 | 77 |  |  |  |
| rx/equalizer.h | 3/3 | 100.0 | 0/0 | - |  |  |  |  |  |
| rx/floor_tracker.cpp | 60/62 | 96.8 | 24/26 | 92.3 |  |  | 26,29 |  |  |
| rx/floor_tracker.h | 2/2 | 100.0 | 0/0 | - |  |  |  |  |  |
| rx/fused_filter.cpp | 64/67 | 95.5 | 36/40 | 90.0 |  |  | 35,39,105 |  |  |
| rx/fused_filter.h | 3/3 | 100.0 | 0/0 | - |  |  |  |  |  |
| rx/header_decode.cpp | 54/61 | 88.5 | 49/58 | 84.5 |  |  | 23,26,29,32,35,70,91 |  |  |
| rx/header_decode.h | 1/1 | 100.0 | 0/0 | - |  |  |  |  |  |
| rx/idle_gate.cpp | 52/54 | 96.3 | 28/40 | 70.0 |  |  | 62,65 |  |  |
| rx/idle_kernel_scalar.cpp | 37/38 | 97.4 | 15/16 | 93.8 |  | 54 |  |  |  |
| rx/idle_search.cpp | 77/82 | 93.9 | 36/43 | 83.7 |  |  | 23,26,29,89,100 |  |  |
| rx/idle_search.h | 4/4 | 100.0 | 0/0 | - |  |  |  |  |  |
| rx/idle_select_vext.cpp | 7/8 | 87.5 | 0/0 | - |  | 20 |  |  |  |
| rx/matched_filter.cpp | 38/38 | 100.0 | 19/26 | 73.1 |  |  |  |  |  |
| rx/matched_filter.h | 4/4 | 100.0 | 0/0 | - |  |  |  |  |  |
| rx/payload_decode.cpp | 129/145 | 89.0 | 91/114 | 79.8 |  |  | 35,38,41,44,47,50,53,56,59,89,103,127,130,175,183,195 |  |  |
| rx/payload_decode.h | 2/2 | 100.0 | 2/2 | 100.0 |  |  |  |  |  |
| rx/power_edges.cpp | 91/93 | 97.8 | 79/88 | 89.8 |  | 79 |  | 44 |  |
| rx/refine.cpp | 146/153 | 95.4 | 68/88 | 77.3 |  |  | 70,73,76,80,96 | 88,93 |  |
| rx/running_median.cpp | 78/80 | 97.5 | 29/34 | 85.3 |  |  | 29,32 |  |  |
| rx/running_median.h | 2/2 | 100.0 | 0/0 | - |  |  |  |  |  |
| rx/search.cpp | 292/303 | 96.4 | 188/229 | 82.1 |  | 283-284,298,413-414 | 74,79,402,410 | 199,208 |  |
| rx/search.h | 4/4 | 100.0 | 3/4 | 75.0 |  |  |  |  |  |
| rx/tracking.cpp | 490/519 | 94.4 | 260/302 | 86.1 |  | 48,56,65,330,358-360,391-392,668 | 153,156,159,162,165,168,171,174,178,181,184,187,190,193,196,478,518,595,625 |  |  |
| rx/tracking.h | 13/13 | 100.0 | 0/0 | - |  |  |  |  |  |
| tx/burst.cpp | 168/187 | 89.8 | 79/104 | 76.0 |  |  | 34,38,55,58,61,64,67,70,73,76,81,85,153,175,182,192,212,220 | 126 |  |
| tx/burst_stages.cpp | 165/174 | 94.8 | 103/118 | 87.3 |  |  | 172,181,236 | 43,46,49,89,95,98 |  |
| tx/mapper.cpp | 33/33 | 100.0 | 23/24 | 95.8 |  |  |  |  |  |
| tx/pilots.cpp | 56/56 | 100.0 | 42/48 | 87.5 |  |  |  |  |  |
| tx/pulse.cpp | 87/87 | 100.0 | 61/66 | 92.4 |  |  |  |  |  |
| tx/sequences.cpp | 13/13 | 100.0 | 7/8 | 87.5 |  |  |  |  |  |

## Not compiled in the vext build (reported separately)

- dsp/fft_select_neon.cpp: NEON kernel or NEON selector (needs an ARM build: cpp/build.py cross / cross-a64, qemu)
- dsp/fft_select_scalar.cpp: scalar selector (the --simd scalar build)
- dsp/rate_adapter_kernel_neon.cpp: NEON kernel or NEON selector (needs an ARM build: cpp/build.py cross / cross-a64, qemu)
- dsp/rate_adapter_select_neon.cpp: NEON kernel or NEON selector (needs an ARM build: cpp/build.py cross / cross-a64, qemu)
- dsp/rate_adapter_select_scalar.cpp: scalar selector (the --simd scalar build)
- fec/viterbi_kernel_neon.cpp: NEON kernel or NEON selector (needs an ARM build: cpp/build.py cross / cross-a64, qemu)
- fec/viterbi_select_neon.cpp: NEON kernel or NEON selector (needs an ARM build: cpp/build.py cross / cross-a64, qemu)
- fec/viterbi_select_scalar.cpp: scalar selector (the --simd scalar build)
- rx/blanker_kernel_neon.cpp: NEON kernel or NEON selector (needs an ARM build: cpp/build.py cross / cross-a64, qemu)
- rx/blanker_select_neon.cpp: NEON kernel or NEON selector (needs an ARM build: cpp/build.py cross / cross-a64, qemu)
- rx/blanker_select_scalar.cpp: scalar selector (the --simd scalar build)
- rx/idle_kernel_neon.cpp: NEON kernel or NEON selector (needs an ARM build: cpp/build.py cross / cross-a64, qemu)
- rx/idle_select_neon.cpp: NEON kernel or NEON selector (needs an ARM build: cpp/build.py cross / cross-a64, qemu)
- rx/idle_select_scalar.cpp: scalar selector (the --simd scalar build)

Headers without executable lines (declarations, constants only): 29 files: base/check.h, base/func_pointer.h, dsp/fft_kernel.h, dsp/rate_adapter_kernel.h, dsp/small_linalg.h, fec/bit_packing.h, fec/codeword_encoder.h, fec/conv_encoder.h, fec/interleaver.h, fec/puncture.h, fec/quantise.h, fec/viterbi_kernel.h, frame/crc.h, frame/header.h, frame/payload.h, frame/scrambler.h, frame/tx_frame.h, rx/blanker_kernel.h, rx/demap.h, rx/idle_gate.h, rx/idle_kernel.h, rx/power_edges.h, rx/refine.h, tx/burst.h, tx/burst_stages.h, tx/mapper.h, tx/pilots.h, tx/pulse.h, tx/sequences.h
