Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Real peer decode model against the model the sender assumes (task 0072 item 1c)
Purpose: what the new unknown-peer default `h3_batch_neon` costs when the peer is really a scalar build (or streaming), and what removes it. Analysis only: no preset, `k`, `m` or `tnc/` change.
**Reused:** `analysis/ack_ready_check_0071.py` (`fake_burst`, `Adaptor`, `make_ready`, `Lossless`, `OVH_EXTRA`, `profile`), `tnc.radio_ack.run_exchange` with `ready_fn`, `tnc.hwprofile` presets, `analysis/ack_ready_sim_0069.py` (ready model, `cap_bytes`), `sounder.channel_emu`, `modem/parallel.py`. New: `analysis/ack_mismatch_0072.py`, `tests/test_ack_mismatch_0072.py`, `results.json`.

Setting: receiver ready time from the REAL model (spread 0.10, chip delay 7 ms, 0069 recommended setting), sender time-out from the ASSUMED preset (k 1.0, m 10 ms). Clean channel: 4000 exchanges per cell. ALPINE 18 dB: OLLA closed loop (mode chosen by OLLA), 600 s x 4 seeds per cell (0071 count). Goodput kbit/s, conservative (90 ms overhead) / protocol (TA + ACK); "spur" = exchanges with a late ACK (spurious time-out) per exchange, 4.0 = every ACK late, the exchange fails after 4 bursts. Rows = real peer, columns = assumed.

## Clean channel, goodput cons / prot (spur)
| 64-QAM 5/6, 7936 B | assumed NEON | assumed scalar | assumed streaming |
|---|---|---|---|
| real NEON | 90.36 / 95.34 (0) | 90.36 / 95.34 (0) | 25.11 / 26.66 (4.0) |
| real scalar | **80.19 / 84.21 (0.029)** | 82.43 / 86.56 (0) | 25.11 / 26.66 (4.0) |
| real streaming | 102.15 / 108.56 (0) | 102.15 / 108.56 (0) | 102.15 / 108.56 (0) |

| 64-QAM 5/6, 2048 B | assumed NEON | assumed scalar | assumed streaming |
|---|---|---|---|
| real NEON | 57.98 / 66.65 (0) | 57.98 / 66.65 (0) | 18.37 / 21.22 (2.8) |
| real scalar | 54.57 / 62.18 (0) | 54.57 / 62.18 (0) | 15.01 / 17.34 (4.0) |
| real streaming | 62.39 / 72.55 (0) | 62.39 / 72.55 (0) | 62.39 / 72.55 (0) |

| 16-QAM 3/4, 7936 B | assumed NEON | assumed scalar | assumed streaming |
|---|---|---|---|
| real NEON | 59.68 / 61.81 (0) | 59.68 / 61.81 (0) | 16.63 / 17.29 (4.0) |
| real scalar | 56.06 / 57.94 (0.001) | 56.11 / 58.00 (0) | 16.63 / 17.29 (4.0) |
| real streaming | 67.27 / 70.00 (0) | 67.27 / 70.00 (0) | 67.27 / 70.00 (0) |

| 16-QAM 3/4, 2048 B | assumed NEON | assumed scalar | assumed streaming |
|---|---|---|---|
| real NEON | 43.57 / 48.28 (0) | 43.57 / 48.28 (0) | 11.49 / 12.81 (4.0) |
| real scalar | 41.61 / 45.90 (0) | 41.61 / 45.90 (0) | 11.49 / 12.81 (4.0) |
| real streaming | 47.35 / 52.98 (0) | 47.35 / 52.98 (0) | 47.35 / 52.98 (0) |
(The rows with "assumed streaming" and a batch peer are the old deadlock of 0069: the sender's time-out is shorter than any batch decode. Streaming as an unknown-peer default is therefore out of the question; the other cells with a streaming peer are just as fast as the matched one because the peer answers as soon as it is ready.)

## ALPINE 18 dB, OLLA (cap 7936 B / cap 2048 B), cons / prot, spurious per exchange
| real \ assumed | NEON | scalar | streaming |
|---|---|---|---|
| NEON | 53.07 / 56.17; 38.11 / 43.24 (0) | same | 1.5 / 1.6 (4.0, deadlock) |
| scalar | 49.85 / 52.60; 36.11 / 40.71 (0) | same | 1.5 / 1.6 (4.0, deadlock) |
| streaming | 59.3 / 63.2; 41.0 / 47.0 (0) | same | same |
OLLA runs at the lower modes under ALPINE 18 dB, where the scalar decode is only slightly slower than NEON, so no ACK is late: 0 spurious time-outs and **no loss** for scalar-assumed-NEON (0.00 kbit/s at both caps).

## Sensitive case: scalar peer assumed NEON (the new unknown-peer default)
Clean channel, 64-QAM 5/6, 7936 B: **80.19 against 82.43 kbit/s matched = -2.24 kbit/s** (protocol column 84.21 against 86.56, -2.35), 0.029 late ACKs per exchange (about 3 %, each one costs a burst, a time-out and a duplicate). That is above the 2 kbit/s line, only at the best point. 64-QAM 5/6 at 2048 B, 16-QAM 3/4 (-0.05 kbit/s at 7936 B, 0 at 2048 B) and ALPINE 18 dB lose nothing measurable. The cause is the model being too small by 1.8 at the largest decode (151 / 83 ms) with k 1.0.

## What removes it: unknown-peer preset with a larger k (not applied; owner decides)
Scalar peer assumed NEON, 64-QAM 5/6, 7936 B, clean (matched 82.43):
| k | 1.0 | 1.1 | 1.2 | 1.25 | **1.5** | 2.0 |
|---|---|---|---|---|---|---|
| kbit/s (cons) | 80.19 | 81.77 | 82.25 | 82.33 | **82.43** | 82.43 |
| spur / exchange | 0.029 | 0.008 | 0.002 | 0.001 | 0 | 0 |
k 1.5 is enough: it reaches the matched value (loss 0.00) and removes every late ACK; the smallest k within 2 kbit/s of matched is about 1.05-1.1 (1.1: -0.66). **Cost against a real NEON peer: 0.00 kbit/s** (all cells, clean and ALPINE 18 dB, identical to k 1.0 for k up to 3): the receiver answers as soon as it is ready, k only lengthens the sender's wait when an ACK is really lost (0069 section 3: about -0.2 kbit/s at k 2.0 in ALPINE with spread 0.25; not visible here). 0071's other cells (matched peer, k 1.0) are reproduced exactly (NEON 90.36, scalar 82.43, 57.98 at 2048 B).

## Goodput statement
The unknown-peer default NEON costs 2.24 kbit/s (clean, 64-QAM 5/6, 7936 B, scalar peer) and 0 kbit/s elsewhere in this table; with k 1.5 for the unknown-peer preset the loss is 0 and the NEON-peer cost is 0 kbit/s. Matched presets and `protocol`/`sdr-dev`/`hackrf` are unchanged.

Ran on the PC (4 cores, `--jobs 2`), 97 s for the full table plus the k sweep; no sim-box needed. Reproduce: `python3 -m analysis.ack_mismatch_0072 --jobs 2`.

## Task 0073: unknown-peer preset k 1.5
The unknown-peer preset is now `h3_unknown_peer` (`tnc.hwprofile.UNKNOWN_PEER_PRESET`) = the `h3_batch_neon` coefficients with `ack_ready_k` 1.5, `m` 10 ms (owner 2026-11-17). `h3_batch_neon` (k 1.0) stays the matched preset and the image default. Reproduce: `python3 -m analysis.ack_mismatch_0072 --unknown --jobs 2` (`results_unknown_0073.json`; same exchange model, spread 0.10, chip delay 7 ms, 4 seeds of 600 s for ALPINE, 4000 exchanges clean; about 1 minute on the PC).

Clean channel, cons kbit/s (late ACKs per exchange), before = assumed `h3_batch_neon` (k 1.0), after = `h3_unknown_peer` (k 1.5):
| cell | real peer | before (k 1.0) | after (k 1.5) | change |
|---|---|---|---|---|
| 64-QAM 5/6, 7936 B | scalar | 80.19 (0.029) | **82.43 (0)** | **+2.24** |
| 64-QAM 5/6, 7936 B | NEON | 90.36 (0) | 90.36 (0) | 0.00 |
| 64-QAM 5/6, 7936 B | streaming | 102.15 (0) | 102.15 (0) | 0.00 |
| 64-QAM 5/6, 2048 B | scalar / NEON / streaming | 54.57 / 57.98 / 62.39 | same | 0.00 |
| 16-QAM 3/4, 7936 B | scalar | 56.06 (0.001) | 56.11 (0) | +0.05 |
| 16-QAM 3/4, 7936 B | NEON / streaming | 59.68 / 67.27 | same | 0.00 |
| 16-QAM 3/4, 2048 B | scalar / NEON / streaming | 41.61 / 43.57 / 47.35 | same | 0.00 |
(Protocol column, 64-QAM 5/6 7936 B scalar: 84.21 to 86.56, +2.35.) The scalar peer behind the unknown-peer preset equals the matched scalar value (82.43) with 0 late ACKs.

ALPINE 18 dB, OLLA (cap 7936 B / cap 2048 B), cons kbit/s, 0 late ACKs everywhere, before and after identical: NEON peer 53.07 / 38.11, scalar peer 49.85 / 36.11, streaming peer 59.25 / 40.99. **Change 0.00 kbit/s in every ALPINE cell** (k only matters when an ACK is really lost; at spread 0.25 about -0.2 kbit/s at k 2.0 according to 0069 section 3, not reproduced here at k 1.5).

Goodput statement: a scalar peer behind the unknown-peer preset gains +2.24 kbit/s (80.19 to 82.43, 64-QAM 5/6, 7936 B clean, the only cell above 0.05); NEON and streaming peers cost 0.00 kbit/s clean and in ALPINE 18 dB; matched presets and `protocol` / `sdr-dev` / `hackrf` are unchanged.
