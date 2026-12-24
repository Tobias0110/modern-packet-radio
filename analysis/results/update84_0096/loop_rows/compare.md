<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0096: published loop rows on the layer against the 0094 margin-12.5 table, seed by seed

Transfers: 480 new, 480 reference; keys only on one side: 0.
Fields compared per transfer: ok, goodput, seconds, confirmed_bytes, delivered_kbps, bursts, probes, cw_lost, retries, gave_up, timeouts, ack_late, probe_late, rx_not_in_time, wait_ms, dec_ms, ack_end_ms, post_ms, conflicts, findings, modes (not wall_s, the host's wall clock).
**Differing values: 22.**

- ALPINE|20|fixed|100000|10/1024|4: findings {} -> {'finding_layer_no_ack': 1}
- ALPINE|20|fixed|1000|10/1024|4: findings {} -> {'finding_layer_no_ack': 1}
- ALPINE|20|fixed|1|10/1024|4: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|25|auto|100000|10/1024|1: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|25|auto|100000|10/1024|7: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|25|auto|1000|10/1024|7: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|25|auto|1000|10/1024|8: findings {} -> {'finding_layer_no_ack': 2}
- STRESS|25|auto|1|10/1024|6: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|25|auto|1|10/1024|7: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|25|auto|1|10/1024|8: findings {} -> {'finding_layer_no_ack': 2}
- STRESS|25|fixed|1000000|10/1024|7: findings {} -> {'finding_layer_no_ack': 2}
- STRESS|25|fixed|100000|10/1024|7: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|25|fixed|1|10/1024|8: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|35|auto|100000|10/1024|7: findings {} -> {'finding_layer_no_ack': 3}
- STRESS|35|auto|1000|10/1024|7: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|35|auto|1|10/1024|3: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|35|auto|1|10/1024|7: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|35|fixed|1000000|10/1024|2: findings {} -> {'finding_layer_no_ack': 2}
- STRESS|35|fixed|10000|10/1024|3: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|35|fixed|1|10/1024|4: findings {} -> {'finding_layer_no_ack': 1}
- STRESS|35|fixed|1|10/1024|5: findings {} -> {'finding_layer_no_ack': 3}
- STRESS|35|fixed|1|10/1024|7: findings {} -> {'finding_layer_no_ack': 1}
