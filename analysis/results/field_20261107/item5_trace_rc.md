# Task 0059 item 5: trace-driven rate control on the moving runs - NOT RUN (existing tools cannot represent the runs)

Existing: `analysis/trace.py` (frames.csv of sounder-v0), `sim/trace_rc.py` -> `sim/ratecontrol.py` (OLLA/genie/base on a gain trace). New: nothing built; `item5_trace_rc.py` only tests the adapter (bursts.csv -> per-burst SNR proxy -> `ratecontrol.per_cw`) against the measured success of the mode sent.

## Why the item stops

1. **The mechanical adapter is possible, the abstraction is not valid on these runs.** One SINR/power value per burst can be turned into the gain trace (linear |h|^2 fallback). But the model turns that trace into per-mode success through its AWGN/EESM PER curves. Checked against the measured `pay_ok` of the mode actually sent (bursts with decoded header, flat window; proxy (a) `sinr_hdr_db` as Es/N0 at 14.15 k, snr34 = sinr - 3.81 dB, snr_peak = snr34 + 5.41 dB, convention pep):

| run | mode (rate) | n | model success | measured |
|---|---|---|---|---|
| 20261107T134912Z | 64-QAM 28.3k | 155 | 0.99 | 0.43 |
| 20261107T134912Z | 64-QAM 14.15k | 180 | 1.00 | 0.64 |
| 20261107T134912Z | 64-QAM 7.08k | 180 | 1.00 | 0.87 |
| 20261107T134912Z | 16-QAM 28.3k | 198 | 0.98 | 0.85 |
| 20261107T134912Z | 16-QAM 14.15k | 240 | 1.00 | 0.96 |
| 20261107T134912Z | QPSK 14.15k | 240 | 0.98 | 0.98 |
| 20261107T140214Z | 64-QAM 28.3k | 308 | 0.89 | 0.33 |
| 20261107T140214Z | 64-QAM 14.15k | 369 | 0.93 | 0.31 |
| 20261107T140214Z | 64-QAM 7.08k | 351 | 0.99 | 0.39 |
| 20261107T140214Z | 16-QAM 28.3k | 449 | 0.81 | 0.50 |
| 20261107T140214Z | 16-QAM 14.15k | 437 | 0.92 | 0.61 |
| 20261107T140214Z | QPSK 14.15k | 413 | 0.86 | 0.81 |
| 20261101T143335Z | 64-QAM 28.3k | 90 | 0.99 | 0.68 |
| 20261101T143335Z | 64-QAM 14.15k | 114 | 0.99 | 0.69 |
| 20261101T143335Z | 64-QAM 7.08k | 112 | 1.00 | 0.84 |
| 20261101T143335Z | 16-QAM 28.3k | 120 | 0.97 | 0.85 |
| 20261101T143335Z | 16-QAM 14.15k | 158 | 0.99 | 0.89 |
| 20261101T143335Z | QPSK 14.15k | 150 | 0.99 | 0.97 |

The model says 0.99-1.00 for 64-QAM (134912Z, 11-01) where 0.43-0.87 is measured; on 140214Z it says 0.89-0.99 for 64-QAM and 0.81-1.00 for 16-QAM where 0.31-0.39 and 0.50-0.65 are measured. The modes that the controller would pick (16/64-QAM at the higher rates) are exactly the ones the model overrates by 30-60 points, so the genie, the best fixed mode and the OLLA goodput computed from it would be fiction. Proxy (b), `snr_db`, is `power_db` plus a constant per run (noise reference -51 / -49.74 dB), i.e. SNR 40-50 dB at the top: it predicts 0.99-1.00 as well (column `model_snr_power` in the json). The runs are not noise-limited.

2. **Reasons (what the abstraction does not contain).** (i) One value per burst, burst gap median 0.133 s (min 0.075 s, max 3.6 s on 134912Z, 5.2 s on 140214Z): fading faster than about 5 Hz and any change inside a burst is not resolved, yet the long 7.08 k bursts fail more than the model says (140214Z 16-QAM 7.08 k: model 1.00, measured 0.65). (ii) Overload: 134912Z has clipping above 2 % in 7.8 % of the bursts and a mean clip fraction around 0.5 in its first bursts; 64-QAM fails above about 2 % clipped (item 4c) independent of SINR, and `ratecontrol` has no clipping term. (iii) Bursts without a decoded header (10.2 % on 140214Z) have no power or SINR value; they are deep fades or dropouts, and bridging them by interpolation hides exactly the fades that fail the policies. (iv) SINR of the header (QPSK 1/2, start of the burst) is not the payload SINR of a 64-QAM burst under CFO drift and multipath.

3. **The ladder cannot give per-mode availability.** One mode per burst: for a given burst only the sent mode has a measured outcome; the other modes' availability could only come from the model, which is the part that fails the check above. The oracle (best mode per burst) is therefore not measurable.

4. **11-01 run (20261101T143335Z)** has neither `power_db` nor `snr_db` in bursts.csv (only the SINR columns), so no amplitude trace in the sense of `analysis/trace.py` exists; only the SINR proxy was tested (same result, 64-QAM model 0.99-1.00 vs measured 0.68-0.84).

5. **Margin ceiling.** `sim/trace_rc.py` and `sim/ratecontrol.run` have no `--margin-hi` (the clip is hard-coded `np.clip(margin, -2, 12)`); `modem.olla.Olla(hi=...)` and `analysis/two_station_loop.py --margin-hi` have it but run on the emulator/on air, not on a measured trace. Not added (instruction).

## What would be needed (not done)
A per-burst success model fitted on these ladder runs (success vs sinr_hdr, mode, rate, clip fraction, speed), or the closed-loop day itself. That is a new model, not an adapter, so this item stops here. No transmission, no code of sim/, analysis/trace.py or modem changed.

Files: `analysis/results/field_20261107/item5_trace_rc.py` (check, 1 process, seconds), `item5_trace_rc.json`.
