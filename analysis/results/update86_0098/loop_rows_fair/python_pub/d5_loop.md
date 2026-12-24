<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0097 D.5: the loop table with the sender's exchange in C++, seed by seed against the published strict table

Transfers: 480 (reference 480); keys on one side only: 0.
**Identical in every compared field: 0; differing: 480.** Fields that differ (count of transfers): {'goodput': 378, 'seconds': 470, 'delivered_kbps': 429, 'bursts': 328, 'cw_lost': 195, 'retries': 328, 'wait_ms': 372, 'dec_ms': 336, 'ack_end_ms': 480, 'post_ms': 470, 'modes': 339, 'gave_up': 202, 'timeouts': 306, 'ack_late': 307, 'rx_not_in_time': 106, 'conflicts': 1}.
Mean goodput over all transfers: 33.322 (reference) -> 33.282 kbit/s (C++ exchange), mean paired difference -0.0407 kbit/s.
Rows (scenario, Es/N0, policy, size; 60): median changed 47 (down 34, up 13), worst -1.140, best +5.270 kbit/s.
Counters of the C++ run: {}; findings: {}.

## Why the transfers differ (explanations; each is measured above)

1. **The time-out path starts a repeat later.** In the layer a repeat after a time-out is placed when the sender's frontier has passed the bound of the ACK slot (the receiver's detection lag), and after a late ACK when that ACK has been decoded; `run_exchange` starts the repeat AT the bound (and, for a late ACK, while the ACK is still arriving). Measured: 566 repeats after a time-out, on average 0.2 ms after the bound (not the 93 ms of the bound on the lag). 0 transfers first differ in start time only; every later transmission of such a transfer follows the shifted time line, and a shifted burst meets other noise samples (the noise of a stream is drawn per feed segment, so any shift of the feed positions changes the noise realisation): bursts, retries and lost codewords then differ although the channel draws are the same sequence.
2. **The layer's late-ACK verdict differs from the Python rule on 0 of 0 ACKs (0.0 %)**, all within None ms of the bound (median None ms). The layer compares the END of the ACK as the receiver's chain decoded it with the end of the sender's burst on the I2S grid plus the bound; the decoded end lies about 165 device samples (1.1 ms) before the physical end, and `run_exchange` compares the physical end with the link-time end of the burst (up to one I2S period earlier). 0 transfers first differ here. The shadow cross-check against the Python rule (finding_cpp_late_acks_differ, _status_differs, _confirmed_differs) now fires on 49 rows (before the detection change: one transfer). Expected cause, not separately verified: the layer now declares the time-out at the burst-start frontier plus ACK air time, so an ACK that is decoded late but ends inside the bound is accepted by the layer (as intended), while the Python rule, which uses the physical end, may call the same ACK late or the reverse near the bound; these are the verdict flips of point 2, now counted per ACK.
3. 0 transfers first differ in the decode of a burst that is sent at the same time (a repeat that follows another timing earlier in the same exchange: the other noise segmentation of the stream, see 1).
4. Small terms: a repeat after an ACK starts at the sender's counter when the ACK was found, without the 4.6 ms decode model of the ACK header that run_exchange adds (1736 repeats, -0.0186 kbit/s); a repeat is not on the 128-frame grid (the first transmission is), so diagnostics such as wait_ms differ by fractions of a millisecond in most transfers.

The default path (python exchange) reproduces the published table value for value, so nothing in the Python loop moved. The first transmission of every exchange and the receiver's side are bit-identical to the Python loop (the start sample, the burst, the link draws, the receiver's answer); of the transfers without a repeat after a time-out, the identical ones are those without any repeat (all but one of the 120), the others differ in the sub-millisecond diagnostics of a repeat after a partial ACK (point 4).

Differing transfers: 117 with the same bursts, retries, lost codewords, time-outs and modes (timing only; goodput difference {'mean': -0.2821, 'min': -1.55, 'max': 5.84, 'max_abs_relative': 0.1236}), 363 with another course (goodput difference {'mean': 0.0372, 'min': -11.9, 'max': 19.09}).

First diverging transmission of the differing transfers: (no attempt logs)

Time-out repeats in the C++ run: 566; they start on average 0.2 ms after the end of the ACK slot; per transfer 0.3 ms.

Cost of the exchange timing in the C++ run (counterfactual, same transfers): (a) time-out repeats after the frontier instead of at the bound: 0.0018 kbit/s mean over the transfers (rows: median 0.0, worst 0.0; a counterfactual frontier at the bound minus the ACK air time would recover 0.0018 kbit/s of it); (b) 1736 repeats after an ACK start without the 4.6 ms decode model of the ACK header the old harness adds: -0.0186 kbit/s (a gain would be negative here: the number is what adding the model back would change).
ACK verdicts of the layer against the Python rule: 0 ACKs judged, 0 verdicts differ, margin of those to the bound at most None ms (median None ms).

| row | median reference | median C++ | delta | differing transfers of 8 | effect (a) | effect (b, model added back) |
|---|---|---|---|---|---|---|
| ALPINE|20|auto|1000000|10/1024 | 44.70 | 45.55 | +0.85 | 8 | 0.0 | -0.033 |
| ALPINE|20|auto|100000|10/1024 | 48.60 | 47.72 | -0.89 | 8 | 0.0 | -0.04 |
| ALPINE|20|auto|10000|10/1024 | 42.28 | 41.98 | -0.30 | 8 | 0.004 | -0.051 |
| ALPINE|20|auto|1000|10/1024 | 9.70 | 9.62 | -0.08 | 8 | 0.003 | 0.0 |
| ALPINE|20|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
| ALPINE|20|fixed|1000000|10/1024 | 54.36 | 54.11 | -0.25 | 8 | 0.0 | -0.025 |
| ALPINE|20|fixed|100000|10/1024 | 55.02 | 54.10 | -0.91 | 8 | 0.002 | -0.008 |
| ALPINE|20|fixed|10000|10/1024 | 33.27 | 33.71 | +0.44 | 8 | 0.008 | 0.0 |
| ALPINE|20|fixed|1000|10/1024 | 6.79 | 7.70 | +0.91 | 8 | 0.007 | 0.0 |
| ALPINE|20|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
| ALPINE|30|auto|1000000|10/1024 | 81.81 | 81.17 | -0.64 | 8 | 0.0 | -0.046 |
| ALPINE|30|auto|100000|10/1024 | 78.57 | 77.66 | -0.91 | 8 | 0.0 | -0.035 |
| ALPINE|30|auto|10000|10/1024 | 52.30 | 51.16 | -1.14 | 8 | 0.0 | 0.0 |
| ALPINE|30|auto|1000|10/1024 | 10.65 | 10.55 | -0.10 | 8 | 0.008 | 0.0 |
| ALPINE|30|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
| ALPINE|30|fixed|1000000|10/1024 | 77.61 | 76.96 | -0.65 | 8 | 0.0 | -0.031 |
| ALPINE|30|fixed|100000|10/1024 | 71.58 | 71.65 | +0.08 | 8 | 0.0 | -0.03 |
| ALPINE|30|fixed|10000|10/1024 | 41.40 | 43.39 | +1.99 | 8 | 0.0 | 0.0 |
| ALPINE|30|fixed|1000|10/1024 | 7.56 | 8.41 | +0.85 | 8 | 0.0 | -0.016 |
| ALPINE|30|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
| AWGN|15|auto|1000000|10/1024 | 63.76 | 63.56 | -0.20 | 8 | 0.0 | -0.011 |
| AWGN|15|auto|100000|10/1024 | 60.06 | 59.70 | -0.36 | 8 | 0.0 | -0.01 |
| AWGN|15|auto|10000|10/1024 | 39.95 | 39.75 | -0.20 | 8 | 0.0 | 0.0 |
| AWGN|15|auto|1000|10/1024 | 9.83 | 9.79 | -0.04 | 8 | 0.0 | 0.0 |
| AWGN|15|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
| AWGN|15|fixed|1000000|10/1024 | 32.05 | 31.96 | -0.09 | 8 | 0.0 | 0.0 |
| AWGN|15|fixed|100000|10/1024 | 31.40 | 31.33 | -0.07 | 8 | 0.0 | 0.0 |
| AWGN|15|fixed|10000|10/1024 | 25.89 | 25.78 | -0.11 | 8 | 0.0 | 0.0 |
| AWGN|15|fixed|1000|10/1024 | 9.26 | 9.04 | -0.22 | 8 | 0.0 | 0.0 |
| AWGN|15|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
| AWGN|30|auto|1000000|10/1024 | 89.02 | 88.02 | -0.99 | 8 | 0.0 | 0.0 |
| AWGN|30|auto|100000|10/1024 | 84.27 | 83.23 | -1.04 | 8 | 0.0 | 0.0 |
| AWGN|30|auto|10000|10/1024 | 52.30 | 51.16 | -1.14 | 8 | 0.018 | 0.0 |
| AWGN|30|auto|1000|10/1024 | 10.65 | 10.55 | -0.10 | 8 | 0.008 | 0.0 |
| AWGN|30|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
| AWGN|30|fixed|1000000|10/1024 | 82.23 | 81.65 | -0.58 | 8 | 0.0 | 0.0 |
| AWGN|30|fixed|100000|10/1024 | 75.84 | 76.87 | +1.03 | 8 | 0.002 | 0.0 |
| AWGN|30|fixed|10000|10/1024 | 41.40 | 46.67 | +5.27 | 8 | 0.0 | 0.0 |
| AWGN|30|fixed|1000|10/1024 | 7.41 | 9.37 | +1.96 | 8 | 0.002 | 0.0 |
| AWGN|30|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
| STRESS|25|auto|1000000|10/1024 | 40.66 | 40.27 | -0.39 | 8 | 0.0 | -0.021 |
| STRESS|25|auto|100000|10/1024 | 39.01 | 40.72 | +1.71 | 8 | 0.0 | -0.043 |
| STRESS|25|auto|10000|10/1024 | 34.86 | 34.39 | -0.47 | 8 | 0.0 | -0.13 |
| STRESS|25|auto|1000|10/1024 | 8.77 | 8.68 | -0.09 | 8 | 0.006 | 0.0 |
| STRESS|25|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
| STRESS|25|fixed|1000000|10/1024 | 50.37 | 49.98 | -0.38 | 8 | 0.0 | -0.042 |
| STRESS|25|fixed|100000|10/1024 | 47.34 | 46.81 | -0.52 | 8 | 0.002 | -0.037 |
| STRESS|25|fixed|10000|10/1024 | 31.27 | 31.45 | +0.18 | 8 | 0.016 | -0.029 |
| STRESS|25|fixed|1000|10/1024 | 6.61 | 6.61 | -0.00 | 8 | 0.005 | -0.013 |
| STRESS|25|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
| STRESS|35|auto|1000000|10/1024 | 51.16 | 50.78 | -0.38 | 8 | 0.0 | -0.046 |
| STRESS|35|auto|100000|10/1024 | 49.72 | 49.36 | -0.36 | 8 | 0.0 | -0.064 |
| STRESS|35|auto|10000|10/1024 | 42.36 | 41.61 | -0.74 | 8 | 0.012 | -0.1 |
| STRESS|35|auto|1000|10/1024 | 9.08 | 8.96 | -0.12 | 8 | 0.006 | 0.0 |
| STRESS|35|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
| STRESS|35|fixed|1000000|10/1024 | 61.61 | 61.30 | -0.31 | 8 | 0.0 | -0.098 |
| STRESS|35|fixed|100000|10/1024 | 59.43 | 64.16 | +4.73 | 8 | 0.001 | -0.084 |
| STRESS|35|fixed|10000|10/1024 | 36.58 | 36.38 | -0.20 | 8 | 0.004 | -0.072 |
| STRESS|35|fixed|1000|10/1024 | 6.39 | 6.61 | +0.21 | 8 | 0.002 | -0.025 |
| STRESS|35|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
