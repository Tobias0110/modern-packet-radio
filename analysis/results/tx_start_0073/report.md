Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# TX start latency: what the batch build before a data burst costs (task 0073 item 3a)
Script `analysis/tx_start_0073.py` (`results.json`, test `tests/test_tx_start_0073.py`). Analysis only: no `tnc/` change, no preset change. **Reused:** `tnc.radio_ack.run_exchange` with `h3_batch_neon` (k 1.0, m 10 ms), `analysis/ack_ready_check_0071.py` (`fake_burst`, `Adaptor`, `make_ready`, `Lossless`, `OVH_EXTRA`, `profile`), `analysis/ack_ready_sim_0069.py` (`cap_bytes`, `_dm().work`), the OLLA / ALPINE emulator chain of `ack_mismatch_0072`, `modem/parallel.py`, build times of `analysis/results/tx_board_0072/board_tx0072.log` (pass 1 medians).

## Model
* `run_exchange` has no `prep_s` (it enters in `RadioLink` / the emulator at the start of an exchange): the exchange start is delayed by a **start delay** d. Baseline **prep10**: d = 10 ms (so these numbers are about 1.3 kbit/s below the 90.36 of 0069 / 0071, which leave `prep_s` out). **batch**: d = 10 ms + build. **replace**: d = max(10 ms, build) (the planning chat's reading: the 10 ms already contain a little build). **block N**: d = 10 ms + bits / symbols part + shaping of the first N samples.
* Build of a burst: board figures of 7936 B at 28.3 ksym/s per mode, non-shaping part (8.6 ms at 64-QAM 5/6, 11.7 ms at QPSK 1/2) per symbol, RRC shaping part (22.4 / 116.4 ms) per sample; for 14.15 / 7.08 ksym/s the shaping part is scaled by the samples (16 / 32 per symbol against 8: 64-QAM 5/6 7936 B 53 / 98 ms, QPSK 1/2 245 / 477 ms), the other part stays. The header / preamble samples (about 1 %) ride on the symbols. Burst sizes other than 7936 B: linear in symbols (`decode_model_0069.work`).
* Charged to the first burst of an exchange only: the mode of the next burst is known after the ACK, so the build cannot start earlier. Retries are built during the sender's time-out wait. **The ACK burst is not charged**: `run_exchange` has no `prep_s` for it either, its build is the 4.04 ms chain inside `decode_c0_s`.
* Clean: 4000 exchanges per cell, spread 0.10, chip 7 ms (0071 setting). ALPINE 18 dB: OLLA closed loop, 600 s x 4 seeds per cell. Columns conservative / protocol (0069 convention).

## Goodput in kbit/s, conservative / protocol (loss against prep10 in brackets, conservative)
| case | prep10 | batch (10 + build) | replace | block 1024 | block 2048 |
|---|---|---|---|---|---|
| clean 64-QAM 5/6, 7936 B (build 30.9 ms) | 89.09 / 93.93 | 85.38 / 89.82 (-3.71) | 86.55 / 91.11 (-2.54) | 88.01 / 92.73 (-1.08) | 87.98 / 92.70 (-1.11) |
| clean 64-QAM 5/6, 2048 B (8.1 ms) | 56.00 / 64.04 | 54.50 / 62.09 (-1.50) | 56.00 / 64.04 (0) | 55.54 / 63.44 (-0.46) | 55.50 / 63.39 (-0.50) |
| clean QPSK 1/2, 7936 B (128.1 ms) | 22.04 / 22.33 | 21.10 / 21.36 (-0.94) | 21.17 / 21.44 (-0.87) | 21.95 / 22.23 (-0.09) | 21.95 / 22.23 (-0.09) |
| clean QPSK 1/2, 2048 B (33.2 ms) | 19.20 / 20.07 | 18.48 / 19.28 (-0.72) | 18.69 / 19.51 (-0.51) | 19.13 / 19.99 (-0.07) | 19.12 / 19.98 (-0.08) |
| ALPINE 18 dB OLLA, cap 7936 B (mean d 54.8 ms) | 52.54 / 55.57 | 50.55 / 53.35 (-1.99) | 50.97 / 53.81 (-1.57) | 52.04 / 55.01 (-0.50) | 52.14 / 55.13 (-0.40) |
| ALPINE 18 dB OLLA, cap 2048 B (mean d 21.5 ms) | 37.23 / 42.12 | 36.06 / 40.61 (-1.17) | 37.13 / 41.99 (-0.10) | 36.79 / 41.54 (-0.44) | 36.89 / 41.68 (-0.34) |
ALPINE cells: 4 seeds, the spread between block variants of 0.1-0.2 kbit/s is noise (the block 2048 cell is not worse than 1024 by construction).

## Check of the planning chat's estimate
64-QAM 5/6, 7936 B: build 30.9 ms charged in full costs **-3.7 kbit/s** (89.09 -> 85.38; the planning chat's -3.4 compared 103.6 -> 100.1 with 31 - 10 ms; "replace" gives -2.5 here). QPSK 1/2, 7936 B: **-0.9 kbit/s** (about 1 as estimated). ALPINE 18 dB OLLA: -2.0 (cap 7936 B), -1.2 (cap 2048 B): the link spends most of its time at 16-QAM / 64-QAM at 28.3 ksym/s.

## Goodput statement (owner rule)
The batch build lowers goodput by **3.7 kbit/s (64-QAM 5/6, 7936 B, clean), 0.9 (QPSK 1/2, 7936 B), 1.5 (64-QAM 5/6, 2048 B), 2.0 and 1.2 (ALPINE 18 dB, caps 7936 / 2048 B)** against `prep_s` 10 ms, conservative column (protocol column 0.3-4.1). The owner has accepted the batch build for now; the loss is real, it is not in any 0069-0072 number. **Above 1 kbit/s in four of six cells.**

## Proposal (not applied; owner's decision): `prep_s` of the `h3_*` presets
* While the build is batch: `prep_s` **0.045** for `h3_batch_neon`, `h3_batch_scalar`, `h3_streaming` (the TX build is the sender's, whatever the peer decodes): between the ALPINE means (54.8 / 21.5 ms) and the best point (40.9 ms); one number cannot follow QPSK 1/2 7936 B (138 ms) or 64-QAM 2048 B (18 ms). Better, if the model gets fields: start delay = 10 ms + c_sym x symbols + c_smp x samples (0.17-0.62 us per symbol depending on the mode, 0.21 us per sample, from the board log): the model then says honestly what the build costs in every mode and rate.
* With a first-block start: `prep_s` **0.020** (10 ms + 8.6-11.7 ms bits / symbols + 0.2 ms for 1024 samples): ALPINE 20.2 ms, 64-QAM 7936 B 18.8 ms, QPSK 1/2 21.9 ms.
## What the first-block start gives back
Start after bits / symbols (all at once) plus 1024 samples (4.5 ms of air; shaping 0.2 ms, 0.21 us per sample): +2.6 kbit/s (64-QAM 5/6 7936 B), +0.85 (QPSK 1/2 7936 B), +1.5 (ALPINE cap 7936 B), +0.7 (ALPINE cap 2048 B): **62-90 % of the batch loss**; residual -1.1 / -0.1 / -0.5 / -0.4 against prep10. 2048 samples give the same (0.2 ms more shaping before the start). The residual is the **non-shaping part: 8.6 ms (64-QAM) / 11.7 ms (QPSK) for 7936 B, not the 1-2 ms of the planning chat's note**: encoding, scrambling, mapping and pilots of the whole payload. Only if that part were also produced per codeword (start after about 1 codeword of 496 B, about 0.5-0.7 ms) would the loss go to about 0.1 kbit/s: **not designed, not part of 3b**; the block API of 3b keeps it open.
