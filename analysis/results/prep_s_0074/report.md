Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# prep_s 0.045 for the h3 presets: goodput before and after (task 0074 item 1)
Written for: the project owner. Script `analysis/prep_s_0074.py` (`results.json`, test `tests/test_prep_s_0074.py`). Clean: 4000 exchanges per cell, spread 0.10, chip 7 ms; ALPINE 18 dB OLLA: 600 s x 4 seeds per cell (whole run 12 s on this PC, no reduction).

**Reused:** `analysis/tx_start_0073.py` (`clean_job`, `fade_job`; one variant `prep45` added: the start delay of the h3 profile), `analysis/ack_ready_check_0071.py`, `analysis/ack_ready_sim_0069.py`, `modem/parallel.py`, `tnc.radiolink.radio_pair` (real path), `tnc/hwprofile.py`.
**Redundancy check:** `prep_s` is an existing profile setting, not a protocol field: no new key, no new byte, 0 kbit/s on air. The profile is the one source of the start delay: `RadioMedium.prep_s` (and with it `RadioLink`, the emulator and the tools that read `medium.prep_s`) takes it from `hw.prep_s` (`set_hw_profile` copies it); `run_exchange` has no start delay of its own (the caller adds it, in `analysis/tx_start_0073.py` as d).

## Settings
`prep_s` = 0.045 s in `h3_batch_neon`, `h3_batch_scalar`, `h3_streaming`, `h3_unknown_peer` (one value `_H3_PREP` in `tnc/hwprofile.py`; "0.020 when TX starts on the first block (task 0073 item 3b: render_block)"). `protocol`, `sdr-dev` (and its three columns) and `hackrf` stay at 0.010; the 144-exchange hash of `tests/test_ack_ready_0071.py` is unchanged (it uses `run_exchange`, which has no start delay; the other tests that pin the old presets pass unchanged).

## Goodput in kbit/s, conservative / protocol (change of prep 45 against prep 10 in the fourth column)
| case | prep 10 ms (before) | prep 45 ms (after) | change | 0073 batch (10 ms + per-mode build) |
|---|---|---|---|---|
| clean 64-QAM 5/6, 7936 B | 89.09 / 93.93 | 84.92 / 89.31 | -4.17 / -4.62 | 85.38 / 89.82 (-3.71 / -4.11) |
| clean 64-QAM 5/6, 2048 B | 56.00 / 64.04 | 50.02 / 56.34 | -5.98 / -7.71 | 54.50 / 62.09 (-1.50 / -1.96) |
| clean QPSK 1/2, 7936 B | 22.04 / 22.33 | 21.78 / 22.06 | -0.26 / -0.27 | 21.10 / 21.36 (-0.94 / -0.96) |
| clean QPSK 1/2, 2048 B | 19.20 / 20.07 | 18.45 / 19.24 | -0.76 / -0.82 | 18.48 / 19.28 (-0.72 / -0.78) |
| ALPINE 18 dB OLLA, cap 7936 B | 52.54 / 55.57 | 50.88 / 53.72 | -1.65 / -1.85 | 50.55 / 53.35 (-1.98 / -2.22) |
| ALPINE 18 dB OLLA, cap 2048 B | 37.23 / 42.12 | 34.46 / 38.60 | -2.78 / -3.52 | 36.06 / 40.61 (-1.18 / -1.51) |

The "batch" column reproduces `tx_start_0073/report.md` exactly (same code, same seeds). **The fixed 45 ms is not the per-mode build time**, so the numbers differ from 0073 by the mismatch of one value to many modes: 64-QAM 5/6 7936 B (build 30.9 ms) loses -4.17 instead of -3.71; the 2048 B cells (build 8.1 ms / 33.2 ms) and ALPINE cap 2048 B (mean build 11.5 ms) are charged **more** than the batch build (45 ms against 8-33 ms): -5.98 against -1.50, -0.75 against -0.72, -2.77 against -1.17; QPSK 1/2 7936 B (build 128 ms) is charged **less**: -0.26 against -0.94. ALPINE cap 7936 B: -1.66 against -1.99. One number cannot follow all modes (as 0073 said); 45 ms is right where the ALPINE mean is (54.8 ms at cap 7936 B), too high for small bursts, too low for slow modes. A per-mode start delay (c_sym x symbols + c_smp x samples) would need new profile fields: not done, owner's decision.

## Through the real path (RadioLink / RadioMedium, profile `h3_batch_neon`, clean, forced 64-QAM 5/6 28.3 ksym/s, native messages back to back, SNR 40 dB)
The medium takes `prep_s` from the profile, so the model now includes it. No chip spread and no OVH_EXTRA here (deterministic decode model; closest to the protocol column, 7900 B is the largest native message that fits one burst: the 7936 B of the table is the burst size including headers).
| case | prep_s 0.010 | prep_s 0.045 (profile) | change |
|---|---|---|---|
| 64-QAM 5/6, 7900 B | 94.49 | 89.80 | -4.70 |
| 64-QAM 5/6, 2048 B | 65.61 | 57.55 | -8.07 |
The real path loses 4.70 kbit/s at 7900 B against -4.14 in the protocol column of the exchange model (the real path has no random chip delay and sends 7900 B, so the share of 35 ms per exchange is a little larger): the same size as the model, the 35 ms are charged once per exchange.

## Goodput statement (owner rule)
Raising `prep_s` from 10 to 45 ms in the h3 presets lowers the modelled goodput by **4.2 kbit/s (64-QAM 5/6, 7936 B, clean, conservative; 4.6 protocol), 0.3 (QPSK 1/2, 7936 B), 6.0 (64-QAM 5/6, 2048 B), 0.8 (QPSK 1/2, 2048 B), 1.7 and 2.8 (ALPINE 18 dB, caps 7936 / 2048 B)**; the batch build of the TX burst costs this for real (task 0073 item 3: -3.7 / -0.9 / -2.0 / -1.2), the owner accepted the loss, the model now says it. With a first-block start (`prep_s` 0.020) the model gets back about 62-90 % of the batch loss (a later task). The h3 numbers of 0069 / 0071 / 0072 (90.36 kbit/s and so on) leave the start delay out and stay as history; with prep_s 0.045 the headline 64-QAM 5/6 7936 B number of `h3_batch_neon` is about 85-86 kbit/s (conservative column 84.92 on the 0073 base 89.09). For the 0069 / 0071 values (a different convention, run_exchange only) the change 10 -> 45 ms in the protocol column is -4.62 (`h3_batch_neon`), -3.84 (`h3_batch_scalar`), -5.93 (`h3_streaming`): 90.36 -> about 85.7, 82.43 -> about 78.6, 103.31 -> about 97.4 (the docs carry these "about" values next to the old ones; they are the old value plus the change, not a rerun of 0069).
