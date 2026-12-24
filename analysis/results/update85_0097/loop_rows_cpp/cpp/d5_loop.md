<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0097 D.5: the loop table with the sender's exchange in C++, seed by seed against the published strict table

Transfers: 480 (reference 480); keys on one side only: 0.
**Identical in every compared field: 120; differing: 360.** Fields that differ (count of transfers): {'goodput': 254, 'seconds': 313, 'delivered_kbps': 304, 'bursts': 260, 'cw_lost': 171, 'retries': 262, 'timeouts': 263, 'ack_late': 259, 'wait_ms': 345, 'dec_ms': 256, 'ack_end_ms': 351, 'post_ms': 287, 'modes': 268, 'gave_up': 186, 'findings': 49, 'rx_not_in_time': 39, 'conflicts': 5}.
Mean goodput over all transfers: 33.322 (reference) -> 32.95 kbit/s (C++ exchange), mean paired difference -0.3721 kbit/s.
Rows (scenario, Es/N0, policy, size; 60): median changed 33 (down 27, up 6), worst -6.270, best +4.630 kbit/s.
Counters of the C++ run: {'late_verdict_flips': 208}; findings: {'finding_cpp_late_acks_differ': 51, 'finding_cpp_status_differs': 12, 'finding_cpp_confirmed_differs': 37}.

Default path (python exchange) re-run on this tree against the published table: 0 differing values.
## Why the transfers differ (explanations; each is measured above)

1. **The time-out path starts a repeat later.** In the layer a repeat after a time-out is placed when the sender's frontier has passed the bound of the ACK slot (the receiver's detection lag), and after a late ACK when that ACK has been decoded; `run_exchange` starts the repeat AT the bound (and, for a late ACK, while the ACK is still arriving). Measured: 971 repeats after a time-out, on average 52.5 ms after the bound (not the 93 ms of the bound on the lag). 246 transfers first differ in start time only; every later transmission of such a transfer follows the shifted time line, and a shifted burst meets other noise samples (the noise of a stream is drawn per feed segment, so any shift of the feed positions changes the noise realisation): bursts, retries and lost codewords then differ although the channel draws are the same sequence.
2. **The layer's late-ACK verdict differs from the Python rule on 208 of 18012 ACKs (1.2 %)**, all within 274.72 ms of the bound (median 0.732 ms). The layer compares the END of the ACK as the receiver's chain decoded it with the end of the sender's burst on the I2S grid plus the bound; the decoded end lies about 165 device samples (1.1 ms) before the physical end, and `run_exchange` compares the physical end with the link-time end of the burst (up to one I2S period earlier). 101 transfers first differ here. The shadow cross-check against the Python rule (finding_cpp_late_acks_differ, _status_differs, _confirmed_differs) now fires on 49 rows (before the detection change: one transfer). Expected cause, not separately verified: the layer now declares the time-out at the burst-start frontier plus ACK air time, so an ACK that is decoded late but ends inside the bound is accepted by the layer (as intended), while the Python rule, which uses the physical end, may call the same ACK late or the reverse near the bound; these are the verdict flips of point 2, now counted per ACK.
3. 13 transfers first differ in the decode of a burst that is sent at the same time (a repeat that follows another timing earlier in the same exchange: the other noise segmentation of the stream, see 1).
4. Small terms: a repeat after an ACK starts at the sender's counter when the ACK was found, without the 4.6 ms decode model of the ACK header that run_exchange adds (1826 repeats, -0.0196 kbit/s); a repeat is not on the 128-frame grid (the first transmission is), so diagnostics such as wait_ms differ by fractions of a millisecond in most transfers.

The default path (python exchange) reproduces the published table value for value, so nothing in the Python loop moved. The first transmission of every exchange and the receiver's side are bit-identical to the Python loop (the start sample, the burst, the link draws, the receiver's answer); of the transfers without a repeat after a time-out, the identical ones are those without any repeat (all but one of the 120), the others differ in the sub-millisecond diagnostics of a repeat after a partial ACK (point 4).

Differing transfers: 58 with the same bursts, retries, lost codewords, time-outs and modes (timing only; goodput difference {'mean': -0.1533, 'min': -4.24, 'max': 2.19, 'max_abs_relative': 0.5202}), 302 with another course (goodput difference {'mean': -0.562, 'min': -25.6, 'max': 11.65}).

First diverging transmission of the differing transfers: {"start time only (the later transmissions follow the shifted time)": 246, "decode result differs (same burst, other noise / timing)": 13, "ACK verdict (received / late / lost) differs": 101}

Time-out repeats in the C++ run: 971; they start on average 52.5 ms after the end of the ACK slot; per transfer 106.1 ms.

Cost of the exchange timing in the C++ run (counterfactual, same transfers): (a) time-out repeats after the frontier instead of at the bound: 0.5163 kbit/s mean over the transfers (rows: median 0.029, worst 0.0; a counterfactual frontier at the bound minus the ACK air time would recover 0.3722 kbit/s of it); (b) 1826 repeats after an ACK start without the 4.6 ms decode model of the ACK header the old harness adds: -0.0196 kbit/s (a gain would be negative here: the number is what adding the model back would change).
ACK verdicts of the layer against the Python rule: 18012 ACKs judged, 208 verdicts differ, margin of those to the bound at most 274.72 ms (median 0.732 ms).

| row | median reference | median C++ | delta | differing transfers of 8 | effect (a) | effect (b, model added back) |
|---|---|---|---|---|---|---|
| ALPINE|20|auto|1000000|10/1024 | 44.70 | 44.27 | -0.44 | 8 | 0.007 | -0.025 |
| ALPINE|20|auto|100000|10/1024 | 48.60 | 48.45 | -0.15 | 8 | 0.223 | -0.034 |
| ALPINE|20|auto|10000|10/1024 | 42.28 | 42.28 | +0.00 | 5 | 0.0 | -0.052 |
| ALPINE|20|auto|1000|10/1024 | 9.70 | 9.70 | +0.00 | 4 | 0.436 | 0.0 |
| ALPINE|20|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 4 | 0.0 | 0.0 |
| ALPINE|20|fixed|1000000|10/1024 | 54.36 | 54.33 | -0.03 | 8 | 0.027 | -0.025 |
| ALPINE|20|fixed|100000|10/1024 | 55.02 | 55.58 | +0.56 | 8 | 0.202 | -0.018 |
| ALPINE|20|fixed|10000|10/1024 | 33.27 | 37.90 | +4.63 | 8 | 0.89 | 0.0 |
| ALPINE|20|fixed|1000|10/1024 | 6.79 | 8.80 | +2.01 | 8 | 2.128 | 0.0 |
| ALPINE|20|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.002 | 0.0 |
| ALPINE|30|auto|1000000|10/1024 | 81.81 | 81.87 | +0.06 | 8 | 0.0 | -0.044 |
| ALPINE|30|auto|100000|10/1024 | 78.57 | 78.57 | +0.00 | 7 | 0.433 | -0.036 |
| ALPINE|30|auto|10000|10/1024 | 52.30 | 52.30 | +0.00 | 2 | 0.0 | 0.0 |
| ALPINE|30|auto|1000|10/1024 | 10.65 | 10.65 | +0.00 | 2 | 0.0 | 0.0 |
| ALPINE|30|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 3 | 0.0 | 0.0 |
| ALPINE|30|fixed|1000000|10/1024 | 77.61 | 77.17 | -0.45 | 8 | 0.098 | -0.038 |
| ALPINE|30|fixed|100000|10/1024 | 71.58 | 71.61 | +0.03 | 8 | 1.221 | -0.03 |
| ALPINE|30|fixed|10000|10/1024 | 41.40 | 35.13 | -6.27 | 8 | 5.989 | -0.036 |
| ALPINE|30|fixed|1000|10/1024 | 7.56 | 5.58 | -1.98 | 8 | 1.862 | 0.0 |
| ALPINE|30|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.001 | 0.0 |
| AWGN|15|auto|1000000|10/1024 | 63.76 | 63.78 | +0.02 | 8 | 0.0 | -0.013 |
| AWGN|15|auto|100000|10/1024 | 60.06 | 60.06 | +0.00 | 5 | 0.0 | -0.01 |
| AWGN|15|auto|10000|10/1024 | 39.95 | 39.95 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|auto|1000|10/1024 | 9.83 | 9.83 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|fixed|1000000|10/1024 | 32.05 | 32.03 | -0.02 | 4 | 0.014 | 0.0 |
| AWGN|15|fixed|100000|10/1024 | 31.40 | 31.40 | +0.00 | 3 | 0.0 | 0.0 |
| AWGN|15|fixed|10000|10/1024 | 25.89 | 25.89 | +0.00 | 4 | 0.084 | 0.0 |
| AWGN|15|fixed|1000|10/1024 | 9.26 | 9.26 | +0.00 | 4 | 0.0 | 0.0 |
| AWGN|15|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 7 | 0.001 | 0.0 |
| AWGN|30|auto|1000000|10/1024 | 89.02 | 89.02 | +0.00 | 3 | 0.031 | 0.0 |
| AWGN|30|auto|100000|10/1024 | 84.27 | 84.27 | +0.00 | 3 | 0.089 | 0.0 |
| AWGN|30|auto|10000|10/1024 | 52.30 | 52.30 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|30|auto|1000|10/1024 | 10.65 | 10.65 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|30|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 1 | 0.0 | 0.0 |
| AWGN|30|fixed|1000000|10/1024 | 82.23 | 82.00 | -0.23 | 8 | 0.15 | 0.0 |
| AWGN|30|fixed|100000|10/1024 | 75.84 | 73.45 | -2.39 | 8 | 2.33 | 0.0 |
| AWGN|30|fixed|10000|10/1024 | 41.40 | 36.80 | -4.60 | 8 | 4.321 | 0.0 |
| AWGN|30|fixed|1000|10/1024 | 7.41 | 6.04 | -1.37 | 8 | 1.369 | 0.0 |
| AWGN|30|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.001 | 0.0 |
| STRESS|25|auto|1000000|10/1024 | 40.66 | 40.21 | -0.45 | 8 | 0.005 | -0.02 |
| STRESS|25|auto|100000|10/1024 | 39.01 | 38.03 | -0.98 | 8 | 0.044 | -0.042 |
| STRESS|25|auto|10000|10/1024 | 34.86 | 34.86 | +0.00 | 6 | 1.42 | -0.133 |
| STRESS|25|auto|1000|10/1024 | 8.77 | 8.35 | -0.42 | 5 | 0.907 | 0.0 |
| STRESS|25|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 6 | 0.001 | 0.0 |
| STRESS|25|fixed|1000000|10/1024 | 50.37 | 49.73 | -0.63 | 8 | 0.039 | -0.044 |
| STRESS|25|fixed|100000|10/1024 | 47.34 | 45.93 | -1.41 | 8 | 0.702 | -0.043 |
| STRESS|25|fixed|10000|10/1024 | 31.27 | 31.12 | -0.16 | 8 | 3.331 | -0.03 |
| STRESS|25|fixed|1000|10/1024 | 6.61 | 6.22 | -0.39 | 8 | 0.976 | 0.0 |
| STRESS|25|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.002 | 0.0 |
| STRESS|35|auto|1000000|10/1024 | 51.16 | 51.02 | -0.13 | 8 | 0.0 | -0.043 |
| STRESS|35|auto|100000|10/1024 | 49.72 | 49.55 | -0.17 | 8 | 0.001 | -0.057 |
| STRESS|35|auto|10000|10/1024 | 42.36 | 41.44 | -0.92 | 6 | 1.167 | -0.046 |
| STRESS|35|auto|1000|10/1024 | 9.08 | 8.53 | -0.55 | 6 | 1.658 | 0.0 |
| STRESS|35|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 6 | 0.001 | 0.0 |
| STRESS|35|fixed|1000000|10/1024 | 61.61 | 61.28 | -0.33 | 8 | 0.078 | -0.103 |
| STRESS|35|fixed|100000|10/1024 | 59.43 | 59.01 | -0.42 | 8 | 1.09 | -0.121 |
| STRESS|35|fixed|10000|10/1024 | 36.58 | 34.66 | -1.92 | 8 | 3.794 | -0.067 |
| STRESS|35|fixed|1000|10/1024 | 6.39 | 5.61 | -0.79 | 8 | 1.113 | 0.0 |
| STRESS|35|fixed|1|10/1024 | 0.01 | 0.00 | -0.01 | 8 | 0.001 | 0.0 |
