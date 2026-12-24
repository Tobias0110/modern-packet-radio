<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0097 D.5: the loop table with the sender's exchange in C++, seed by seed against the published strict table

Transfers: 72 (reference 480); keys on one side only: 408.
**Identical in every compared field: 72; differing: 0.** Fields that differ (count of transfers): {}.
Mean goodput over all transfers: 34.332 (reference) -> 34.332 kbit/s (C++ exchange), mean paired difference +0.0000 kbit/s.
Rows (scenario, Es/N0, policy, size; 24): median changed 0 (down 0, up 0), worst +0.000, best +0.000 kbit/s.
Counters of the C++ run: {}; findings: {}.

## Why the transfers differ (explanations; each is measured above)

1. **The time-out path starts a repeat later.** In the layer a repeat after a time-out is placed when the sender's frontier has passed the bound of the ACK slot (the receiver's detection lag), and after a late ACK when that ACK has been decoded; `run_exchange` starts the repeat AT the bound (and, for a late ACK, while the ACK is still arriving). Measured: 34 repeats after a time-out, on average 0.4 ms after the bound (not the 93 ms of the bound on the lag). 0 transfers first differ in start time only; every later transmission of such a transfer follows the shifted time line, and a shifted burst meets other noise samples (the noise of a stream is drawn per feed segment, so any shift of the feed positions changes the noise realisation): bursts, retries and lost codewords then differ although the channel draws are the same sequence.
2. **The layer's late-ACK verdict differs from the Python rule on 0 of 0 ACKs (0.0 %)**, all within None ms of the bound (median None ms). The layer compares the END of the ACK as the receiver's chain decoded it with the end of the sender's burst on the I2S grid plus the bound; the decoded end lies about 165 device samples (1.1 ms) before the physical end, and `run_exchange` compares the physical end with the link-time end of the burst (up to one I2S period earlier). 0 transfers first differ here. The shadow cross-check against the Python rule (finding_cpp_late_acks_differ, _status_differs, _confirmed_differs) now fires on 49 rows (before the detection change: one transfer). Expected cause, not separately verified: the layer now declares the time-out at the burst-start frontier plus ACK air time, so an ACK that is decoded late but ends inside the bound is accepted by the layer (as intended), while the Python rule, which uses the physical end, may call the same ACK late or the reverse near the bound; these are the verdict flips of point 2, now counted per ACK.
3. 0 transfers first differ in the decode of a burst that is sent at the same time (a repeat that follows another timing earlier in the same exchange: the other noise segmentation of the stream, see 1).
4. Small terms: a repeat after an ACK starts at the sender's counter when the ACK was found, without the 4.6 ms decode model of the ACK header that run_exchange adds (103 repeats, -0.0328 kbit/s); a repeat is not on the 128-frame grid (the first transmission is), so diagnostics such as wait_ms differ by fractions of a millisecond in most transfers.

The default path (python exchange) reproduces the published table value for value, so nothing in the Python loop moved. The first transmission of every exchange and the receiver's side are bit-identical to the Python loop (the start sample, the burst, the link draws, the receiver's answer); of the transfers without a repeat after a time-out, the identical ones are those without any repeat (all but one of the 120), the others differ in the sub-millisecond diagnostics of a repeat after a partial ACK (point 4).

Differing transfers: 0 with the same bursts, retries, lost codewords, time-outs and modes (timing only; goodput difference None), 0 with another course (goodput difference None).

First diverging transmission of the differing transfers: (no attempt logs)

Time-out repeats in the C++ run: 34; they start on average 0.4 ms after the end of the ACK slot; per transfer 0.2 ms.

Cost of the exchange timing in the C++ run (counterfactual, same transfers): (a) time-out repeats after the frontier instead of at the bound: 0.0018 kbit/s mean over the transfers (rows: median 0.0, worst 0.0; a counterfactual frontier at the bound minus the ACK air time would recover 0.0018 kbit/s of it); (b) 103 repeats after an ACK start without the 4.6 ms decode model of the ACK header the old harness adds: -0.0328 kbit/s (a gain would be negative here: the number is what adding the model back would change).
ACK verdicts of the layer against the Python rule: 0 ACKs judged, 0 verdicts differ, margin of those to the bound at most None ms (median None ms).

| row | median reference | median C++ | delta | differing transfers of 8 | effect (a) | effect (b, model added back) |
|---|---|---|---|---|---|---|
| ALPINE|20|auto|100000|10/1024 | 48.16 | 48.16 | +0.00 | 0 | 0.0 | -0.04 |
| ALPINE|20|auto|10000|10/1024 | 32.81 | 32.81 | +0.00 | 0 | 0.009 | -0.062 |
| ALPINE|20|auto|1000|10/1024 | 8.13 | 8.13 | +0.00 | 0 | 0.005 | -0.038 |
| ALPINE|20|fixed|100000|10/1024 | 52.22 | 52.22 | +0.00 | 0 | 0.002 | -0.032 |
| ALPINE|20|fixed|10000|10/1024 | 34.45 | 34.45 | +0.00 | 0 | 0.01 | 0.0 |
| ALPINE|20|fixed|1000|10/1024 | 7.14 | 7.14 | +0.00 | 0 | 0.004 | 0.0 |
| ALPINE|30|auto|100000|10/1024 | 78.49 | 78.49 | +0.00 | 0 | 0.001 | -0.036 |
| ALPINE|30|auto|10000|10/1024 | 52.30 | 52.30 | +0.00 | 0 | 0.0 | 0.0 |
| ALPINE|30|auto|1000|10/1024 | 10.65 | 10.65 | +0.00 | 0 | 0.0 | 0.0 |
| ALPINE|30|fixed|100000|10/1024 | 74.07 | 74.07 | +0.00 | 0 | 0.0 | -0.032 |
| ALPINE|30|fixed|10000|10/1024 | 41.40 | 41.40 | +0.00 | 0 | 0.0 | 0.0 |
| ALPINE|30|fixed|1000|10/1024 | 7.41 | 7.41 | +0.00 | 0 | 0.0 | 0.0 |
| STRESS|25|auto|100000|10/1024 | 40.52 | 40.52 | +0.00 | 0 | 0.0 | -0.038 |
| STRESS|25|auto|10000|10/1024 | 47.24 | 47.24 | +0.00 | 0 | 0.014 | 0.0 |
| STRESS|25|auto|1000|10/1024 | 10.37 | 10.37 | +0.00 | 0 | 0.0 | 0.0 |
| STRESS|25|fixed|100000|10/1024 | 43.85 | 43.85 | +0.00 | 0 | 0.002 | -0.067 |
| STRESS|25|fixed|10000|10/1024 | 33.27 | 33.27 | +0.00 | 0 | 0.009 | 0.0 |
| STRESS|25|fixed|1000|10/1024 | 6.61 | 6.61 | +0.00 | 0 | 0.004 | 0.0 |
| STRESS|35|auto|100000|10/1024 | 49.87 | 49.87 | +0.00 | 0 | 0.0 | -0.058 |
| STRESS|35|auto|10000|10/1024 | 52.30 | 52.30 | +0.00 | 0 | 0.0 | 0.0 |
| STRESS|35|auto|1000|10/1024 | 10.65 | 10.65 | +0.00 | 0 | 0.0 | 0.0 |
| STRESS|35|fixed|100000|10/1024 | 55.09 | 55.09 | +0.00 | 0 | 0.0 | -0.105 |
| STRESS|35|fixed|10000|10/1024 | 29.81 | 29.81 | +0.00 | 0 | 0.0 | -0.051 |
| STRESS|35|fixed|1000|10/1024 | 6.17 | 6.17 | +0.00 | 0 | 0.0 | 0.0 |
