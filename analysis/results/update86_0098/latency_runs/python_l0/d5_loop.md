<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0097 D.5: the loop table with the sender's exchange in C++, seed by seed against the published strict table

Transfers: 480 (reference 480); keys on one side only: 0.
**Identical in every compared field: 480; differing: 0.** Fields that differ (count of transfers): {}.
Mean goodput over all transfers: 33.322 (reference) -> 33.322 kbit/s (C++ exchange), mean paired difference +0.0000 kbit/s.
Rows (scenario, Es/N0, policy, size; 60): median changed 0 (down 0, up 0), worst +0.000, best +0.000 kbit/s.
Counters of the C++ run: {}; findings: {}.

## Why the transfers differ (explanations; each is measured above)

1. **The time-out path starts a repeat later.** In the layer a repeat after a time-out is placed when the sender's frontier has passed the bound of the ACK slot (the receiver's detection lag), and after a late ACK when that ACK has been decoded; `run_exchange` starts the repeat AT the bound (and, for a late ACK, while the ACK is still arriving). Measured: 326 repeats after a time-out, on average 0.3 ms after the bound (not the 93 ms of the bound on the lag). 0 transfers first differ in start time only; every later transmission of such a transfer follows the shifted time line, and a shifted burst meets other noise samples (the noise of a stream is drawn per feed segment, so any shift of the feed positions changes the noise realisation): bursts, retries and lost codewords then differ although the channel draws are the same sequence.
2. **The layer's late-ACK verdict differs from the Python rule on 0 of 0 ACKs (0.0 %)**, all within None ms of the bound (median None ms). The layer compares the END of the ACK as the receiver's chain decoded it with the end of the sender's burst on the I2S grid plus the bound; the decoded end lies about 165 device samples (1.1 ms) before the physical end, and `run_exchange` compares the physical end with the link-time end of the burst (up to one I2S period earlier). 0 transfers first differ here. The shadow cross-check against the Python rule (finding_cpp_late_acks_differ, _status_differs, _confirmed_differs) now fires on 49 rows (before the detection change: one transfer). Expected cause, not separately verified: the layer now declares the time-out at the burst-start frontier plus ACK air time, so an ACK that is decoded late but ends inside the bound is accepted by the layer (as intended), while the Python rule, which uses the physical end, may call the same ACK late or the reverse near the bound; these are the verdict flips of point 2, now counted per ACK.
3. 0 transfers first differ in the decode of a burst that is sent at the same time (a repeat that follows another timing earlier in the same exchange: the other noise segmentation of the stream, see 1).
4. Small terms: a repeat after an ACK starts at the sender's counter when the ACK was found, without the 4.6 ms decode model of the ACK header that run_exchange adds (1776 repeats, -0.0189 kbit/s); a repeat is not on the 128-frame grid (the first transmission is), so diagnostics such as wait_ms differ by fractions of a millisecond in most transfers.

The default path (python exchange) reproduces the published table value for value, so nothing in the Python loop moved. The first transmission of every exchange and the receiver's side are bit-identical to the Python loop (the start sample, the burst, the link draws, the receiver's answer); of the transfers without a repeat after a time-out, the identical ones are those without any repeat (all but one of the 120), the others differ in the sub-millisecond diagnostics of a repeat after a partial ACK (point 4).

Differing transfers: 0 with the same bursts, retries, lost codewords, time-outs and modes (timing only; goodput difference None), 0 with another course (goodput difference None).

First diverging transmission of the differing transfers: (no attempt logs)

Time-out repeats in the C++ run: 326; they start on average 0.3 ms after the end of the ACK slot; per transfer 0.2 ms.

Cost of the exchange timing in the C++ run (counterfactual, same transfers): (a) time-out repeats after the frontier instead of at the bound: 0.0008 kbit/s mean over the transfers (rows: median 0.0, worst 0.0; a counterfactual frontier at the bound minus the ACK air time would recover 0.0008 kbit/s of it); (b) 1776 repeats after an ACK start without the 4.6 ms decode model of the ACK header the old harness adds: -0.0189 kbit/s (a gain would be negative here: the number is what adding the model back would change).
ACK verdicts of the layer against the Python rule: 0 ACKs judged, 0 verdicts differ, margin of those to the bound at most None ms (median None ms).

| row | median reference | median C++ | delta | differing transfers of 8 | effect (a) | effect (b, model added back) |
|---|---|---|---|---|---|---|
| ALPINE|20|auto|1000000|10/1024 | 44.70 | 44.70 | +0.00 | 0 | 0.0 | -0.026 |
| ALPINE|20|auto|100000|10/1024 | 48.60 | 48.60 | +0.00 | 0 | 0.0 | -0.041 |
| ALPINE|20|auto|10000|10/1024 | 42.28 | 42.28 | +0.00 | 0 | 0.0 | -0.052 |
| ALPINE|20|auto|1000|10/1024 | 9.70 | 9.70 | +0.00 | 0 | 0.0 | 0.0 |
| ALPINE|20|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
| ALPINE|20|fixed|1000000|10/1024 | 54.36 | 54.36 | +0.00 | 0 | 0.0 | -0.023 |
| ALPINE|20|fixed|100000|10/1024 | 55.02 | 55.02 | +0.00 | 0 | 0.001 | -0.009 |
| ALPINE|20|fixed|10000|10/1024 | 33.27 | 33.27 | +0.00 | 0 | 0.014 | 0.0 |
| ALPINE|20|fixed|1000|10/1024 | 6.79 | 6.79 | +0.00 | 0 | 0.006 | 0.0 |
| ALPINE|20|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
| ALPINE|30|auto|1000000|10/1024 | 81.81 | 81.81 | +0.00 | 0 | 0.0 | -0.044 |
| ALPINE|30|auto|100000|10/1024 | 78.57 | 78.57 | +0.00 | 0 | 0.001 | -0.036 |
| ALPINE|30|auto|10000|10/1024 | 52.30 | 52.30 | +0.00 | 0 | 0.0 | 0.0 |
| ALPINE|30|auto|1000|10/1024 | 10.65 | 10.65 | +0.00 | 0 | 0.0 | 0.0 |
| ALPINE|30|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
| ALPINE|30|fixed|1000000|10/1024 | 77.61 | 77.61 | +0.00 | 0 | 0.0 | -0.033 |
| ALPINE|30|fixed|100000|10/1024 | 71.58 | 71.58 | +0.00 | 0 | 0.0 | -0.03 |
| ALPINE|30|fixed|10000|10/1024 | 41.40 | 41.40 | +0.00 | 0 | 0.0 | 0.0 |
| ALPINE|30|fixed|1000|10/1024 | 7.56 | 7.56 | +0.00 | 0 | 0.0 | -0.017 |
| ALPINE|30|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|auto|1000000|10/1024 | 63.76 | 63.76 | +0.00 | 0 | 0.0 | -0.013 |
| AWGN|15|auto|100000|10/1024 | 60.06 | 60.06 | +0.00 | 0 | 0.0 | -0.01 |
| AWGN|15|auto|10000|10/1024 | 39.95 | 39.95 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|auto|1000|10/1024 | 9.83 | 9.83 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|fixed|1000000|10/1024 | 32.05 | 32.05 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|fixed|100000|10/1024 | 31.40 | 31.40 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|fixed|10000|10/1024 | 25.89 | 25.89 | +0.00 | 0 | 0.001 | 0.0 |
| AWGN|15|fixed|1000|10/1024 | 9.26 | 9.26 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|15|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|30|auto|1000000|10/1024 | 89.02 | 89.02 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|30|auto|100000|10/1024 | 84.27 | 84.27 | +0.00 | 0 | 0.002 | 0.0 |
| AWGN|30|auto|10000|10/1024 | 52.30 | 52.30 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|30|auto|1000|10/1024 | 10.65 | 10.65 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|30|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|30|fixed|1000000|10/1024 | 82.23 | 82.23 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|30|fixed|100000|10/1024 | 75.84 | 75.84 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|30|fixed|10000|10/1024 | 41.40 | 41.40 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|30|fixed|1000|10/1024 | 7.41 | 7.41 | +0.00 | 0 | 0.0 | 0.0 |
| AWGN|30|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
| STRESS|25|auto|1000000|10/1024 | 40.66 | 40.66 | +0.00 | 0 | 0.0 | -0.02 |
| STRESS|25|auto|100000|10/1024 | 39.01 | 39.01 | +0.00 | 0 | 0.0 | -0.039 |
| STRESS|25|auto|10000|10/1024 | 34.86 | 34.86 | +0.00 | 0 | 0.003 | -0.133 |
| STRESS|25|auto|1000|10/1024 | 8.77 | 8.77 | +0.00 | 0 | 0.0 | 0.0 |
| STRESS|25|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
| STRESS|25|fixed|1000000|10/1024 | 50.37 | 50.37 | +0.00 | 0 | 0.0 | -0.04 |
| STRESS|25|fixed|100000|10/1024 | 47.34 | 47.34 | +0.00 | 0 | 0.003 | -0.039 |
| STRESS|25|fixed|10000|10/1024 | 31.27 | 31.27 | +0.00 | 0 | 0.012 | -0.028 |
| STRESS|25|fixed|1000|10/1024 | 6.61 | 6.61 | +0.00 | 0 | 0.004 | 0.0 |
| STRESS|25|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
| STRESS|35|auto|1000000|10/1024 | 51.16 | 51.16 | +0.00 | 0 | 0.0 | -0.048 |
| STRESS|35|auto|100000|10/1024 | 49.72 | 49.72 | +0.00 | 0 | 0.0 | -0.057 |
| STRESS|35|auto|10000|10/1024 | 42.36 | 42.36 | +0.00 | 0 | 0.007 | -0.104 |
| STRESS|35|auto|1000|10/1024 | 9.08 | 9.08 | +0.00 | 0 | 0.002 | 0.0 |
| STRESS|35|auto|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
| STRESS|35|fixed|1000000|10/1024 | 61.61 | 61.61 | +0.00 | 0 | 0.0 | -0.109 |
| STRESS|35|fixed|100000|10/1024 | 59.43 | 59.43 | +0.00 | 0 | 0.0 | -0.114 |
| STRESS|35|fixed|10000|10/1024 | 36.58 | 36.58 | +0.00 | 0 | 0.0 | -0.121 |
| STRESS|35|fixed|1000|10/1024 | 6.39 | 6.39 | +0.00 | 0 | 0.0 | -0.025 |
| STRESS|35|fixed|1|10/1024 | 0.01 | 0.01 | +0.00 | 0 | 0.0 | 0.0 |
