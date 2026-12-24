<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0097 D.5: the loop table with the sender's exchange in C++, seed by seed against the published strict table

Transfers: 24 (reference 24); keys on one side only: 0.
**Identical in every compared field: 3; differing: 21.** Fields that differ (count of transfers): {'goodput': 17, 'seconds': 17, 'delivered_kbps': 17, 'bursts': 15, 'cw_lost': 8, 'retries': 15, 'wait_ms': 20, 'dec_ms': 16, 'ack_end_ms': 20, 'post_ms': 17, 'modes': 15, 'gave_up': 10, 'timeouts': 12, 'ack_late': 12, 'findings': 3}.
Mean goodput over all transfers: 35.626 (reference) -> 34.846 kbit/s (C++ exchange), mean paired difference -0.7804 kbit/s.
Rows (scenario, Es/N0, policy, size; 8): median changed 5 (down 4, up 1), worst -1.800, best +1.470 kbit/s.
Counters of the C++ run: {'late_verdict_flips': 12}; findings: {'finding_cpp_late_acks_differ': 3, 'finding_cpp_confirmed_differs': 3}.

Default path (python exchange) re-run on this tree against the published table: 0 differing values.
## Why the transfers differ (explanations; each is measured above)

1. **The time-out path starts a repeat later.** In the layer a repeat after a time-out is placed when the sender's frontier has passed the bound of the ACK slot (the receiver's detection lag), and after a late ACK when that ACK has been decoded; `run_exchange` starts the repeat AT the bound (and, for a late ACK, while the ACK is still arriving). Measured: 42 repeats after a time-out, on average 52.0 ms after the bound (not the 93 ms of the bound on the lag). 12 transfers first differ in start time only; every later transmission of such a transfer follows the shifted time line, and a shifted burst meets other noise samples (the noise of a stream is drawn per feed segment, so any shift of the feed positions changes the noise realisation): bursts, retries and lost codewords then differ although the channel draws are the same sequence.
2. **The layer's late-ACK verdict differs from the Python rule on 12 of 307 ACKs (3.9 %)**, all within 1.318 ms of the bound (median 1.024 ms). The layer compares the END of the ACK as the receiver's chain decoded it with the end of the sender's burst on the I2S grid plus the bound; the decoded end lies about 165 device samples (1.1 ms) before the physical end, and `run_exchange` compares the physical end with the link-time end of the burst (up to one I2S period earlier). 7 transfers first differ here. The shadow cross-check against the Python rule (finding_cpp_late_acks_differ, _status_differs, _confirmed_differs) now fires on 49 rows (before the detection change: one transfer). Expected cause, not separately verified: the layer now declares the time-out at the burst-start frontier plus ACK air time, so an ACK that is decoded late but ends inside the bound is accepted by the layer (as intended), while the Python rule, which uses the physical end, may call the same ACK late or the reverse near the bound; these are the verdict flips of point 2, now counted per ACK.
3. 2 transfers first differ in the decode of a burst that is sent at the same time (a repeat that follows another timing earlier in the same exchange: the other noise segmentation of the stream, see 1).
4. Small terms: a repeat after an ACK starts at the sender's counter when the ACK was found, without the 4.6 ms decode model of the ACK header that run_exchange adds (26 repeats, -0.0206 kbit/s); a repeat is not on the 128-frame grid (the first transmission is), so diagnostics such as wait_ms differ by fractions of a millisecond in most transfers.

The default path (python exchange) reproduces the published table value for value, so nothing in the Python loop moved. The first transmission of every exchange and the receiver's side are bit-identical to the Python loop (the start sample, the burst, the link draws, the receiver's answer); of the transfers without a repeat after a time-out, the identical ones are those without any repeat (all but one of the 120), the others differ in the sub-millisecond diagnostics of a repeat after a partial ACK (point 4).

Differing transfers: 5 with the same bursts, retries, lost codewords, time-outs and modes (timing only; goodput difference {'mean': -0.006, 'min': -0.16, 'max': 0.13, 'max_abs_relative': 0.0273}), 16 with another course (goodput difference {'mean': -1.1687, 'min': -7.66, 'max': 2.6}).

First diverging transmission of the differing transfers: {"decode result differs (same burst, other noise / timing)": 2, "start time only (the later transmissions follow the shifted time)": 12, "ACK verdict (received / late / lost) differs": 7}

Time-out repeats in the C++ run: 42; they start on average 52.0 ms after the end of the ACK slot; per transfer 91.1 ms.

Cost of the exchange timing in the C++ run (counterfactual, same transfers): (a) time-out repeats after the frontier instead of at the bound: 0.5917 kbit/s mean over the transfers (rows: median 0.08, worst 0.0; a counterfactual frontier at the bound minus the ACK air time would recover 0.4265 kbit/s of it); (b) 26 repeats after an ACK start without the 4.6 ms decode model of the ACK header the old harness adds: -0.0206 kbit/s (a gain would be negative here: the number is what adding the model back would change).
ACK verdicts of the layer against the Python rule: 307 ACKs judged, 12 verdicts differ, margin of those to the bound at most 1.318 ms (median 1.024 ms).

| row | median reference | median C++ | delta | differing transfers of 8 | effect (a) | effect (b, model added back) |
|---|---|---|---|---|---|---|
| ALPINE|20|auto|100000|10/1024 | 48.48 | 48.48 | +0.00 | 3 | 0.0 | -0.027 |
| ALPINE|20|auto|1000|10/1024 | 6.77 | 8.24 | +1.47 | 3 | 0.0 | -0.039 |
| ALPINE|20|fixed|100000|10/1024 | 52.38 | 51.21 | -1.17 | 3 | 0.159 | -0.03 |
| ALPINE|20|fixed|1000|10/1024 | 9.21 | 7.41 | -1.80 | 3 | 0.601 | -0.032 |
| ALPINE|30|auto|100000|10/1024 | 78.49 | 78.49 | +0.00 | 2 | 0.0 | -0.036 |
| ALPINE|30|auto|1000|10/1024 | 10.65 | 10.65 | +0.00 | 1 | 0.0 | 0.0 |
| ALPINE|30|fixed|100000|10/1024 | 72.33 | 72.02 | -0.31 | 3 | 0.713 | -0.03 |
| ALPINE|30|fixed|1000|10/1024 | 6.85 | 5.58 | -1.27 | 3 | 1.573 | 0.0 |
