Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Burst-size study, task 0044 item 1 (simulation only; nothing transmitted)

Script `analysis/burst_size_study.py` (test `tests/test_burst_size_study.py`), full tables in `tables.md`, numbers in `results.json`, size sweep in `summary.csv`, plots `goodput_vs_size.png`, `policies.png`.
Run: full grid (5112 cells x 3 seeds x 300 protocol seconds = 15336 runs: 4 modes x 6 SNRs x 4 channels x 2 overheads x sizes/policies/multi-burst/hops/AX.25) **on this PC, 4 jobs, 512 s** (under the 10-minute threshold, so not sent to sim-box). Smoke run and pytest local.

## Model
Reused from task 0040: `tnc.pack` (offsets), `tnc.radio_ack.TxExchange/RxAssembly` (ACK bitmap, 3 retries, partial delivery), `tnc.radiolink.ChannelEnv` (PER tables, Rayleigh emulator), `tnc.links.burst_airtime_s`. Time = burst air time + exchange overhead per round (the planner/`link_test` convention; reproduces the measured 64.4 kbit/s at 2048 B). Overheads 90 ms and 0.4 s. Frames: AX.25 I frames of 272 B, goodput counts frame bytes. Saturated sender (best case for long bursts). Fixed mode, SNR = dB above each mode's measured 10 % codeword-PER point. Channels: AWGN, Rayleigh 5 Hz, 13.4 Hz, AWGN + 1 s dropouts of 40 dB every 15 s. Statistics: 3 x 300 s per cell, i.e. thousands of codeword draws per point (PER resolution well below 0.01 except the smallest bursts at +0 dB in 7.08k, where about 10^3).

**Finding about `tnc/per_tables.py` (confirmed and fixed 2026-10-31: `per_tables` now converts the table axis, `ChannelEnv` is correct, this study's numbers are unchanged):** the measured table's x axis is the SNR in 34 kHz (peak-power convention; its `abstraction_db` column equals design threshold - 10 log10(34 kHz/Rs) + 0.35..1.07 dB), but `ChannelEnv.cw_ok` converts snr34 to Es/N0 (+0.8 / +3.8 / +6.8 dB at 28.3 / 14.15 / 7.08 ksym/s) before reading it. The payload is therefore too good by about 0.8 / 3.8 / 6.8 dB at the three rates in the emulator of task 0040 (the header and ACK curves are in Es/N0 and fine). This study reads the table in its own convention (`StudyEnv`); results in dB above threshold are what matters, absolute SNRs from the old emulator at 14.15k / 7.08k are optimistic.

## Key results (kbit/s, mean over the four channels and SNRs 0-24 dB above threshold, 90 ms; 0.4 s in brackets)
| policy | QPSK 1/2 7.08k | QPSK 1/2 28.3k | 16-QAM 3/4 | 64-QAM 5/6 |
|---|---|---|---|---|
| 2048 B + 0.5 s (today) | 3.4 (2.0) | 15.9 (9.8) | 38.2 (18.6) | 50.8 (21.7) |
| 7936 B only | 4.5 (4.3) | 18.7 (16.6) | 53.5 (37.5) | 82.0 (50.4) |
| 0.5 s + 7936 B | 3.4 (2.0) | 15.9 (9.8) | 48.5 (29.8) | 81.4 (49.6) |
| 1 s + 7936 B | 3.9 (2.8) | 17.9 (13.2) | 53.5 (37.5) | 82.0 (50.4) |
| 2 s + 7936 B | 4.3 (3.6) | **19.1** (16.0) | 53.5 (37.5) | 82.0 (50.4) |
| **3 s + 7936 B** | **4.5** (3.9) | 18.7 (16.6) | 53.5 (37.5) | 82.0 (50.4) |
| 5 s + 7936 B | 4.3 (4.1) | 18.7 (16.6) | 53.5 (37.5) | 82.0 (50.4) |
Good conditions only (8-24 dB above threshold), 90 ms: today 4.2 / 18.5 / 44.1 / 58.2 against 3 s + 7936 B 5.6 / 21.6 / 61.5 / 93.7. Static AWGN at 64-QAM 5/6: 64.4 kbit/s (2048 B) -> 102.9 (7936 B), 14.2 at 256 B. Burst size sweep: goodput rises monotonically with size when clean; under fading and dropouts the optimum moves to 6144-7936 B for 64/16-QAM and 4096-6144 B for QPSK 28.3k (dropout scenario: QPSK 28.3k best 6144 B, 7.08k best 1024 B).
Policy bytes: 3 s + 7936 B gives 7704 B (28 whole frames) in the three 28.3k modes (2.38 s / 0.82 s / 0.51 s air) and 2202 B (2.7 s) at QPSK 7.08k.

**Mode-dependent policy: not worth it.** Oracle (best of the eight sizes for every mode, SNR and channel) against the best fixed policy: 4.6 vs 4.5, 19.6 vs 19.1, 53.8 vs 53.5, 82.6 vs 82.0 kbit/s (90 ms): at most 0.6 kbit/s (3 %). One rule for all modes is enough; the two limits already act mode-dependently (air time binds at QPSK, byte limit at 64-QAM).

## Head-of-line delay (short frame behind a burst, other hop or station; mean wait / worst without retry, s, 90 ms)
| policy | QPSK 7.08k | QPSK 28.3k | 16-QAM 3/4 | 64-QAM 5/6 |
|---|---|---|---|---|
| today | 0.23 / 0.47 | 0.27 / 0.55 | 0.16 / 0.32 | 0.12 / 0.24 |
| 1 s | 0.40 / 0.81 | 0.53 / 1.05 | 0.45 / 0.91 | 0.30 / 0.60 |
| 2 s | 0.90 / 1.81 | 1.03 / 2.05 | 0.45 / 0.91 | 0.30 / 0.60 |
| **3 s + 7936 B** | 1.41 / 2.81 | 1.24 / 2.47 | 0.45 / 0.91 | 0.30 / 0.60 |
| 5 s | 2.41 / 4.82 | 1.24 / 2.47 | 0.45 / 0.91 | 0.30 / 0.60 |
| 7936 B, no air cap | 4.76 / 9.51 | 1.24 / 2.47 | 0.45 / 0.91 | 0.30 / 0.60 |
With radio retries in 5 Hz fading at +4 dB the 95th percentile of the exchange is 2-4 times the clean value (3 s at QPSK 7.08k: 11 s, at 64-QAM 5/6: 1.3 s; `tables.md` section 3). 0.4 s overhead adds 0.16-0.2 s to the mean wait. LBT is unchanged; the other stations wait for the whole exchange.

## Cost of every limit now in the design (kbit/s lost, 90 ms; 0.4 s in brackets; mean as above)
| limit | QPSK 7.08k | QPSK 28.3k | 16-QAM 3/4 | 64-QAM 5/6 |
|---|---|---|---|---|
| 2048-byte cap (with 0.5 s kept) | 0.0 | 0.0 | **10.3** (11.2) | **30.6** (27.9) |
| 0.5 s air-time cap (with 2048 B kept) | 0.9 (1.8) | 1.1 (1.6) | 0.0 | 0.0 |
| both together (today vs 7936 B only) | 1.1 (2.3) | 2.8 (6.8) | **15.3** (18.9) | **31.2** (28.7) |
| 16-codeword bitmap (2 bursts per access / 4 bursts) | 0.2 / 0.0 (0.2 / 0.2) | 0.7 / 0.4 (1.7 / 2.1) | 2.0 / 2.7 (7.5 / 12.1) | 4.0 / 5.8 (13.7 / 24.0) |
| one burst per next hop (7 queued frames over 2 hops instead of 1, AWGN +14 dB) | 0.3 (0.8) | 3.0 (4.2) | 12.6 (9.3) | 20.2 (11.4) |
The 0.5 s cap with 7936 B costs 5.0 kbit/s at 16-QAM 3/4 (4402 B bursts) and 0.6 at 64-QAM. The hop limit costs nothing for bulk traffic to one partner; with 3 hops of 3+2+2 frames at 64-QAM 5/6 goodput falls to 28.9 and with one frame per hop to 14.3 kbit/s.
**Goodput rule: the 2048 B cap alone costs 31 kbit/s at 64-QAM 5/6 and 15 kbit/s at 16-QAM 3/4 (mean over fading and SNR; 35-40 kbit/s in clean AWGN: 64.4 -> 102.9).**

## Question: several bursts per channel access beyond 16 codewords (ACKs in one return)
m x 7936 B back to back, one return with m ACK headers. Gain against one burst per access, 8-24 dB above threshold, 90 ms: 64-QAM 5/6 +3.8 % (m = 2), +4.7 % (3), +6.0 % (4) = +3.6 / +4.4 / +5.6 kbit/s; 16-QAM 3/4 +2.8 / +4.1 / +4.2 %; QPSK 28.3k about +2 %; QPSK 7.08k +5 % of 5.5 kbit/s. **The planner's "few percent" holds at 90 ms: frame v1 stays.** The gain is an overhead effect: at the 0.4 s Python turn-around it is +24 / +36 / +43 % at 64-QAM 5/6 (+10-13 % QPSK 28.3k, +17-29 % 16-QAM), so a prototype with the slow turn-around would profit, a final 90 ms modem would not (4 bursts also mean 2.1 s of air time at 64-QAM and exposure to fading; the partial retry model is simplified).

## AX.25 connected-mode clients (N1 256, window 7; info bytes, AWGN, T2 0.1 s, RR as its own one-frame burst, kbit/s, 90 ms (0.4 s))
7 frames of 272 B (paclen 256 + 16) + 2-byte prefixes + offsets = **1926 B: fits under 2048**; 7 x 256 info only: 1814 B; with 2 digipeaters in the address field 2026 B (fits), with 3 digipeaters 2075 B (does not fit: 6 + 1 frames, two exchanges), with 8 digipeaters 2320 B.
| mode | window 7, one frame per burst, no radio ACK | window 7 aggregated (cap 2048 or 7936: identical) | window 7, 3 digipeaters (6+1) | window 127 (mod 128 + SREJ), cap 7936 |
|---|---|---|---|---|
| QPSK 1/2 7.08k | 4.8 (3.3) | 5.2 (4.3) | 4.7 (3.6) | 5.9 (5.5) |
| QPSK 1/2 28.3k | 12.7 (5.7) | 15.1 (9.2) | 12.8 (7.0) | 21.2 (17.2) |
| 16-QAM 3/4 | 19.6 (6.8) | 26.0 (12.2) | 20.7 (8.8) | 50.4 (32.6) |
| 64-QAM 5/6 | 22.1 (7.0) | 30.4 (13.1) | 23.6 (9.3) | 69.6 (39.7) |
(Values are the same at +4, +14 and +24 dB; the loss at those SNRs is zero.) A v2.0 / default-v2.2 client is limited by its window, not by our cap: 30 kbit/s at 64-QAM 5/6 whatever the cap (the window of 1792 information bytes per RR round trip costs 0.1 s T2 + a second exchange), against 70 kbit/s for a modulo-128 + SREJ client, 22 kbit/s with unaggregated frames. Aggregation adds +8 kbit/s (+37 %) at 64-QAM 5/6.

## Recommendation
1. Defaults `max_burst_bytes` = 7936 (frame v1 maximum) and `max_burst_airtime_s` = **3 s** (the proposal): best or within 0.4 kbit/s of the best fixed policy in all four modes, +31 kbit/s at 64-QAM 5/6, +15 at 16-QAM 3/4, +2.8 at QPSK 28.3k, +1.1 at QPSK 7.08k against today (90 ms; 28.7 / 18.9 / 6.8 / 2.3 at 0.4 s). 2 s is 0.4 kbit/s better at QPSK 28.3k (fading and dropouts), 1 s costs 0.8 kbit/s against 3 s at QPSK 28.3k (1.2 against 2 s) and 0.6 at 7.08k; a 0.5 s default would cost 1.1 / 2.8 / 5.0 / 0.6 kbit/s against 3 s at QPSK 7.08k / QPSK 28.3k / 16-QAM 3/4 / 64-QAM 5/6. A mode-dependent rule gains at most 3 %: no.
2. Cost of the 3 s default: other stations and a short frame to another hop can wait 1.4 s (mean) / 2.8 s (worst) behind a 7.08k burst (0.45 / 0.9 s at 16-QAM, 0.3 / 0.6 s at 64-QAM 5/6 instead of 0.12 / 0.24 s). Owners wanting shorter waits at the slowest modes can set 1-2 s at a cost of 0.6-1.5 kbit/s there. In 5 Hz fading at +4 dB a 3 s burst at 7.08k has a 95th-percentile exchange of 11 s (a lost burst costs retries of only the failed codewords, partial delivery): the exposure is real, the goodput numbers above already include it.
3. Frame v1 (16 codewords) stays; revisit multi-burst access only if the production turn-around stays near 0.4 s.
4. Check `tnc/per_tables.py` convention (finding above) before using its emulator results at 14.15k / 7.08k.

## Limits of the study
Saturated sender (sparse traffic gets shorter bursts and none of these gains); fixed mode (no OLLA adaptation); frames 272 B; ACK always requested except in the AX.25 single-frame row; ACK loss costs a full round; one hop, no collisions or LBT waiting; the dropout and fading models are the simple ones of task 0040 (flat Rayleigh, 1 s dropouts); T2 0.1 s and T1 1.5 s assumed for AX.25; seeds 3.
