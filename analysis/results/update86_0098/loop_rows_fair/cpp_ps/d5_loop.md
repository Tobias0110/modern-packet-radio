<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0097 D.5: the loop table with the sender's exchange in C++, seed by seed against the published strict table

Transfers: 480 (reference 480); keys on one side only: 0.
**Identical in every compared field: 112; differing: 368.** Fields that differ (count of transfers): {'goodput': 258, 'seconds': 303, 'delivered_kbps': 292, 'bursts': 260, 'retries': 262, 'timeouts': 276, 'ack_late': 275, 'dec_ms': 301, 'ack_end_ms': 360, 'post_ms': 294, 'modes': 275, 'cw_lost': 176, 'gave_up': 149, 'rx_not_in_time': 94, 'wait_ms': 353, 'conflicts': 1, 'findings': 2}.
Mean goodput over all transfers: 33.174 (reference) -> 33.036 kbit/s (C++ exchange), mean paired difference -0.1381 kbit/s.
Rows (scenario, Es/N0, policy, size; 60): median changed 36 (down 20, up 16), worst -6.335, best +5.095 kbit/s.
Counters of the C++ run: {'late_verdict_flips': 175}; findings: {'finding_cpp_late_acks_differ': 2, 'finding_cpp_confirmed_differs': 1}.

Default path (python exchange) re-run on this tree against the published table: 0 differing values.
## Why the transfers differ (explanations; each is measured above)

1. **The time-out path starts a repeat later.** In the layer a repeat after a time-out is placed when the sender's frontier has passed the bound of the ACK slot (the receiver's detection lag), and after a late ACK when that ACK has been decoded; `run_exchange` starts the repeat AT the bound (and, for a late ACK, while the ACK is still arriving). Measured: 903 repeats after a time-out, on average 53.2 ms after the bound (not the 93 ms of the bound on the lag). 206 transfers first differ in start time only; every later transmission of such a transfer follows the shifted time line, and a shifted burst meets other noise samples (the noise of a stream is drawn per feed segment, so any shift of the feed positions changes the noise realisation): bursts, retries and lost codewords then differ although the channel draws are the same sequence.
2. **The layer's late-ACK verdict differs from the Python rule on 175 of 17888 ACKs (1.0 %)**, all within 274.798 ms of the bound (median 0.613 ms). The layer compares the END of the ACK as the receiver's chain decoded it with the end of the sender's burst on the I2S grid plus the bound; the decoded end lies about 165 device samples (1.1 ms) before the physical end, and `run_exchange` compares the physical end with the link-time end of the burst (up to one I2S period earlier). 136 transfers first differ here. The shadow cross-check against the Python rule (finding_cpp_late_acks_differ, _status_differs, _confirmed_differs) now fires on 49 rows (before the detection change: one transfer). Expected cause, not separately verified: the layer now declares the time-out at the burst-start frontier plus ACK air time, so an ACK that is decoded late but ends inside the bound is accepted by the layer (as intended), while the Python rule, which uses the physical end, may call the same ACK late or the reverse near the bound; these are the verdict flips of point 2, now counted per ACK.
3. 26 transfers first differ in the decode of a burst that is sent at the same time (a repeat that follows another timing earlier in the same exchange: the other noise segmentation of the stream, see 1).
4. Small terms: a repeat after an ACK starts at the sender's counter when the ACK was found, without the 4.6 ms decode model of the ACK header that run_exchange adds (1787 repeats, -0.0184 kbit/s); a repeat is not on the 128-frame grid (the first transmission is), so diagnostics such as wait_ms differ by fractions of a millisecond in most transfers.

The default path (python exchange) reproduces the published table value for value, so nothing in the Python loop moved. The first transmission of every exchange and the receiver's side are bit-identical to the Python loop (the start sample, the burst, the link draws, the receiver's answer); of the transfers without a repeat after a time-out, the identical ones are those without any repeat (all but one of the 120), the others differ in the sub-millisecond diagnostics of a repeat after a partial ACK (point 4).

Differing transfers: 41 with the same bursts, retries, lost codewords, time-outs and modes (timing only; goodput difference {'mean': -0.1673, 'min': -3.3, 'max': 0.32, 'max_abs_relative': 0.5246}), 327 with another course (goodput difference {'mean': -0.1817, 'min': -16.07, 'max': 10.96}).

First diverging transmission of the differing transfers: {"decode result differs (same burst, other noise / timing)": 26, "start time only (the later transmissions follow the shifted time)": 206, "ACK verdict (received / late / lost) differs": 136}

Time-out repeats in the C++ run: 903; they start on average 53.2 ms after the end of the ACK slot; per transfer 100.0 ms.

Cost of the exchange timing in the C++ run (counterfactual, same transfers): (a) time-out repeats after the frontier instead of at the bound: 0.6082 kbit/s mean over the transfers (rows: median 0.076, worst 0.0; a counterfactual frontier at the bound minus the ACK air time would recover 0.4302 kbit/s of it); (b) 1787 repeats after an ACK start without the 4.6 ms decode model of the ACK header the old harness adds: -0.0184 kbit/s (a gain would be negative here: the number is what adding the model back would change).
ACK verdicts of the layer against the Python rule: 17888 ACKs judged, 175 verdicts differ, margin of those to the bound at most 274.798 ms (median 0.613 ms).

| row | median reference | median C++ | delta | differing transfers of 8 | effect (a) | effect (b, model added back) |
|---|---|---|---|---|---|---|
| ALPINE|20|auto|1000000|10/1024 | 43.32 | 43.91 | +0.59 | 8 | 0.02 | -0.024 |
| ALPINE|20|auto|100000|10/1024 | 41.89 | 41.20 | -0.69 | 8 | 0.0 | -0.03 |
| ALPINE|20|auto|10000|10/1024 | 42.45 | 40.47 | -1.98 | 6 | 1.072 | -0.087 |
| ALPINE|20|auto|1000|10/1024 | 9.88 | 9.88 | +0.00 | 4 | 0.122 | 0.0 |
| ALPINE|20|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 3 | 0.0 | 0.0 |
| ALPINE|20|fixed|1000000|10/1024 | 54.44 | 54.73 | +0.29 | 8 | 0.0 | -0.022 |
| ALPINE|20|fixed|100000|10/1024 | 52.60 | 52.00 | -0.60 | 8 | 0.244 | -0.023 |
| ALPINE|20|fixed|10000|10/1024 | 35.70 | 40.80 | +5.09 | 8 | 0.0 | 0.0 |
| ALPINE|20|fixed|1000|10/1024 | 7.70 | 10.54 | +2.84 | 8 | 2.689 | 0.0 |
| ALPINE|20|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.0 | 0.0 |
| ALPINE|30|auto|1000000|10/1024 | 81.03 | 81.05 | +0.02 | 8 | 0.0 | -0.047 |
| ALPINE|30|auto|100000|10/1024 | 77.58 | 77.66 | +0.08 | 6 | 0.0 | -0.035 |
| ALPINE|30|auto|10000|10/1024 | 51.38 | 51.38 | +0.00 | 3 | 0.231 | 0.0 |
| ALPINE|30|auto|1000|10/1024 | 10.55 | 10.55 | +0.00 | 7 | 1.698 | 0.0 |
| ALPINE|30|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 4 | 0.0 | 0.0 |
| ALPINE|30|fixed|1000000|10/1024 | 76.50 | 76.71 | +0.21 | 8 | 0.145 | -0.032 |
| ALPINE|30|fixed|100000|10/1024 | 71.65 | 71.99 | +0.34 | 8 | 1.244 | -0.014 |
| ALPINE|30|fixed|10000|10/1024 | 40.33 | 39.53 | -0.80 | 8 | 3.075 | 0.0 |
| ALPINE|30|fixed|1000|10/1024 | 7.30 | 6.87 | -0.43 | 8 | 0.874 | 0.0 |
| ALPINE|30|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.001 | 0.0 |
| AWGN|15|auto|1000000|10/1024 | 63.41 | 63.48 | +0.07 | 8 | 0.056 | -0.009 |
| AWGN|15|auto|100000|10/1024 | 59.27 | 59.16 | -0.10 | 7 | 0.458 | 0.0 |
| AWGN|15|auto|10000|10/1024 | 37.65 | 37.65 | +0.00 | 2 | 1.104 | 0.0 |
| AWGN|15|auto|1000|10/1024 | 9.75 | 9.75 | +0.00 | 1 | 0.042 | 0.0 |
| AWGN|15|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 1 | 0.0 | 0.0 |
| AWGN|15|fixed|1000000|10/1024 | 31.96 | 31.96 | +0.00 | 4 | 0.004 | 0.0 |
| AWGN|15|fixed|100000|10/1024 | 31.33 | 31.33 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|fixed|10000|10/1024 | 25.78 | 25.78 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|fixed|1000|10/1024 | 9.04 | 9.04 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 1 | 0.0 | 0.0 |
| AWGN|30|auto|1000000|10/1024 | 88.03 | 88.03 | +0.00 | 2 | 0.064 | 0.0 |
| AWGN|30|auto|100000|10/1024 | 83.23 | 83.23 | +0.00 | 1 | 0.0 | 0.0 |
| AWGN|30|auto|10000|10/1024 | 51.38 | 51.38 | +0.00 | 1 | 0.231 | 0.0 |
| AWGN|30|auto|1000|10/1024 | 10.55 | 10.55 | +0.00 | 6 | 2.626 | 0.0 |
| AWGN|30|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 5 | 0.0 | 0.0 |
| AWGN|30|fixed|1000000|10/1024 | 81.59 | 81.54 | -0.05 | 8 | 0.203 | 0.0 |
| AWGN|30|fixed|100000|10/1024 | 75.88 | 75.80 | -0.08 | 8 | 0.578 | 0.0 |
| AWGN|30|fixed|10000|10/1024 | 43.61 | 43.41 | -0.20 | 8 | 1.922 | 0.0 |
| AWGN|30|fixed|1000|10/1024 | 8.28 | 8.11 | -0.17 | 8 | 0.722 | 0.0 |
| AWGN|30|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.001 | 0.0 |
| STRESS|25|auto|1000000|10/1024 | 39.88 | 39.83 | -0.06 | 8 | 0.011 | -0.019 |
| STRESS|25|auto|100000|10/1024 | 39.49 | 39.97 | +0.48 | 8 | 0.346 | -0.036 |
| STRESS|25|auto|10000|10/1024 | 34.39 | 34.50 | +0.11 | 7 | 0.0 | -0.13 |
| STRESS|25|auto|1000|10/1024 | 8.49 | 8.10 | -0.39 | 7 | 1.149 | 0.0 |
| STRESS|25|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 6 | 0.001 | 0.0 |
| STRESS|25|fixed|1000000|10/1024 | 49.85 | 49.50 | -0.35 | 8 | 0.026 | -0.042 |
| STRESS|25|fixed|100000|10/1024 | 48.95 | 46.96 | -1.98 | 8 | 0.215 | -0.044 |
| STRESS|25|fixed|10000|10/1024 | 31.71 | 32.85 | +1.14 | 8 | 1.931 | -0.029 |
| STRESS|25|fixed|1000|10/1024 | 7.10 | 8.44 | +1.34 | 8 | 1.003 | 0.0 |
| STRESS|25|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 8 | 0.001 | 0.0 |
| STRESS|35|auto|1000000|10/1024 | 51.12 | 51.05 | -0.06 | 8 | 0.0 | -0.048 |
| STRESS|35|auto|100000|10/1024 | 49.35 | 49.55 | +0.20 | 8 | 0.259 | -0.064 |
| STRESS|35|auto|10000|10/1024 | 41.45 | 40.84 | -0.61 | 6 | 2.418 | -0.045 |
| STRESS|35|auto|1000|10/1024 | 8.96 | 8.47 | -0.49 | 7 | 0.885 | 0.0 |
| STRESS|35|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 7 | 0.001 | 0.0 |
| STRESS|35|fixed|1000000|10/1024 | 60.96 | 61.11 | +0.15 | 8 | 0.089 | -0.105 |
| STRESS|35|fixed|100000|10/1024 | 60.41 | 61.23 | +0.82 | 8 | 0.746 | -0.065 |
| STRESS|35|fixed|10000|10/1024 | 40.83 | 34.50 | -6.33 | 8 | 3.826 | -0.069 |
| STRESS|35|fixed|1000|10/1024 | 7.66 | 6.17 | -1.49 | 8 | 0.547 | -0.044 |
| STRESS|35|fixed|1|10/1024 | 0.01 | 0.00 | -0.01 | 8 | 0.001 | -0.0 |
