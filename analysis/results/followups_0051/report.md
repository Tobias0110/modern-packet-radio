# Task 0051 item 5: header bias per rate, attack and decay of the rate controller

This was simulation only. No default changed: the golden digests are unchanged.

- Scripts: `analysis/followups_0051.py`, run on the sim-box with `--jobs 54` and 100 paired seeds, and `analysis/followups_0051_report.py`.
- Tables: `tables.md`. Plots: `timeseries.png`, `sweep.png`.
- Goodput is end-to-end kbit/s as in the task 0048 study. Half widths are 95 %.

## (a) `hdr_bias_db` per payload rate (option, default 0)

**What was implemented.**
- `RateStart(hdr_bias_db=...)` takes a float (old behaviour, bit-identical) or a tuple of 3, one value per payload rate index (28.3 / 14.15 / 7.075 ksym/s).
- The sign is the existing one: snr34 = header snr34 − bias.
- The field result (payload minus header = +0.7 dB at the fast rates, 17 500 bursts) is stored as `FIELD_HDR_BIAS_DB = (-0.7, -0.7, 0.0)`. It is a constant, not a default.

**How it is applied.** The probe's header sample is the same whatever rate follows.
1. `header_estimate()` tests each option (mode, rate r) with the estimate corrected by bias[r] and takes the fastest usable one.
2. It stores the estimate with the bias of the rate that starts.
3. One consistency round follows: if the stored value would let the controller pick a faster option at a rate with a larger bias, the value is stored with that rate's bias instead.

It is used for the probe answer and for heard bursts (first contact c/d). Unit tests sweep the whole header range.

**Results.** Change against the same policy without bias (mean over channels and SNR 10 / 16 / 22 dB):

| emulator | study mix (about 30.8 kbit/s) | first contact, 10 messages 256 B / 2 kB / 7.9 kB | first mode above the oracle |
|---|---|---|---|
| header read 0.7 dB low (as in the field) | +0.06 (±0.10) | +0.06 / +0.43 / +0.19 | 24 % → 31 % |
| unchanged (bias wrong by 0.7 dB) | +0.07 (±0.10) | −0.01 / +0.31 / +0.09 | 31 % → 38 % |

The uncorrected bias costs only 0.08 kbit/s in the mix, because ACK reports replace the first estimate after one burst.

**Recommendation:** keep the default at 0 and keep the option. It does no harm when it is wrong.

## (b) Attack and decay (analysis only, nothing adopted)

**The `modem/olla.py` constants as they are in the code:**
- The margin starts at 1 dB.
- It rises 0.3 dB per failed codeword and falls 0.033 dB per good codeword, an equilibrium of 10 % codeword errors.
- It is clipped to −2 .. +12 dB per ACK.
- A lost ACK adds 1 dB.

What that means in practice:
- One lost codeword needs 9 good ones to undo it, about 2 bursts of 2 kB.
- After a 6 dB drop the margin can stay 3-4 dB high for 100+ codewords.
- Lost ACKs are rare in the emulator, so `lost_to_base` and the dropout rules change nothing (0 .. +0.16 kbit/s).

**Method:** counterfactual runs with the base controller, the margin frozen at 1 dB, an oracle estimate, and both together.

**Oracle gap and its parts** (study mix, mean over SNR 10 / 16 / 22 dB, kbit/s):

| channel | base | oracle | gap | margin loop under a lagging estimate | estimate lag at fixed margin | perfect estimate × adaptive margin |
|---|---|---|---|---|---|---|
| awgn | 56.1 | 56.4 | +0.3 | −3.1 | 0.0 | +3.4 |
| fade5 | 27.4 | 29.5 | +2.1 | +4.6 | +1.5 | −4.0 |
| drift | 43.4 | 55.1 | +11.7 | +4.1 | +1.2 | +6.4 |
| steps | 34.4 | 49.0 | +14.6 | +5.1 | +2.5 | +7.0 |
| walk | 22.9 | 39.3 | +16.4 | +6.1 | +6.3 | +3.9 |

With dense traffic (1-4 kB every 5-30 s) the gaps are +0.2 / +1.8 / +2.5 / +8.1 / +19.7 kbit/s, in the channel order of the table.

**Findings:**
1. **The 14-18 kbit/s gap is not mostly controller lag.** A large part (+3.4 to +7.0) comes from the oracle combining a perfect estimate with the margin loop's harvest (margin down to about −1.5 dB, with retries covering the errors). A real estimator cannot reach that.
2. **The largest controller-owned loss is a margin that is left high** on fading and shadowed channels.
   - The mean margin is +4.5 dB on fade5 and +6.9 dB on walk, and above 4 dB for 75-81 % of the exchange time.
   - Freezing the margin recovers +4.1 to +6.1 kbit/s, but costs about 3 kbit/s on a static channel.
3. **The estimator lag** (alpha 0.15) is 1.2-2.5 kbit/s on drift and steps, and 6.3 (mix) / 8.8 (dense) on walk. About 55 % of it is lag after a drop and 45 % is the slow climb after recovery. After a +10 dB step the chosen mode stays 1-3 steps below the oracle for 5-10 minutes.
4. **A drop mostly costs retries** (7-15 % of exchanges on steps, drift and walk). The larger cost is the slow decay of the margin that follows.

**Sweep, one constant at a time (analysis only, not adopted; mix / dense, kbit/s):**

| variant | drift | steps | walk | fade5 | awgn |
|---|---|---|---|---|---|
| margin ceiling 4 dB (default 12) | +3.3 / +0.1 | +5.3 / +3.0 | +5.2 / +5.7 | +2.2 / +2.1 | +0.1 / 0 |
| ceiling 3 dB | +3.8 / +0.2 | +6.1 / +3.7 | +5.6 / +6.3 | +3.2 / +2.9 | +0.1 / 0 |
| `up` 0.15 (default 0.3) | +2.5 / −0.3 | +3.4 / +3.4 | +2.6 / +3.6 | +2.6 / +2.4 | +0.2 / +0.1 |
| `down` 0.2 (default 0.033) | +0.8 / −1.2 | +4.2 / +3.9 | +2.2 / +3.1 | +5.0 / +4.7 | +0.6 / +0.4 |
| ceiling 4, `up` 0.15, `down` 0.2, alpha 0.25 | +3.5 / +0.3 | +7.7 / +5.2 | +4.6 / +6.1 | +5.1 / +4.7 | +0.5 / +0.3 |

Neither a faster filter alone nor `lost_margin`, `lost_to_base` or the dropout rules help.

**Caveats:**
- These are optima on this emulator, with measured PER tables and Rayleigh fading.
- A low margin ceiling gives less protection against a real step down.
- The 10 % codeword-error equilibrium of ADR 0016 must be kept in mind.

## Recommendations for the owner
1. Keep `hdr_bias_db` at 0. The option is there.
2. Do not read the oracle gap as controller lag. The real controller-owned losses on moving links are a margin left high (about 4-7 kbit/s) and estimator lag (1-9 kbit/s).
3. Optional follow-up: try a margin ceiling of about 4 dB, possibly with `up` 0.15, on the closed-loop field day. In the emulator it gives +3 to +5 kbit/s on drifting, shadowed and fading links and nothing on a static one. It raises goodput; the risk is a harder step down, so check it on real fading data first.
