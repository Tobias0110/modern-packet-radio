Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Minimum ACK delay: goodput cost (task 0047)

Setting `min_ack_delay_s` (tnc.limits): minimum time from the END of a received data burst to the START of the ACK burst; the receiver holds its ACK until then,
the sender extends its ACK time-out by the same extra wait (set it on both stations). Default 0 (behaviour and goodput unchanged).
`HACKRF_MIN_ACK_DELAY_S` = 45 ms = measured HackRF RX restart after its own burst (35 ms median, task 0038 item 3; no spread or maximum is documented there) + 10 ms.
Range 0..500 ms. Fake pair: tail 50 + restart 5.6 + 5 = 60.6 ms (sensitivity).

Model: extra exchange time = max(0, delay - TA_S/2), TA_S = 14.2 ms, so the part of the delay already inside the 90 ms (half of the turn-arounds, assumed to be the
data-to-ACK one) is free: 35 ms -> +27.9 ms, 45 ms -> +37.9 ms, 60.6 ms -> +53.5 ms per exchange. A lost ACK costs the same extra (time-out extended).
Goodput = user bytes x 8 / (burst air time + 90 ms + extra), PER 0, one burst per exchange (convention of the burst-size study; `tnc.airtime.burst_s`; the
burst-size study's 64.4 kbit/s at 2048 B counts frame bytes and links.burst_airtime_s, here 64.2). Numbers in `results.json`, script `analysis/ack_delay_cost_0047.py`.

## Goodput, kbit/s, without delay -> with 45 ms (difference, percent)

| mode | 250 B | 1024 B | 2048 B | 4096 B | 7936 B |
|---|---|---|---|---|---|
| 64-QAM 5/6 @28.3k | 13.72 -> 10.89 (-2.83, -20.6 %) | 42.44 -> 35.47 (-6.96, -16.4 %) | 64.16 -> 55.87 (-8.29, -12.9 %) | 86.21 -> 78.39 (-7.82, -9.1 %) | 103.40 -> 97.38 (-6.01, -5.8 %) |
| 16-QAM 3/4 @28.3k | 12.82 -> 10.31 (-2.51, -19.5 %) | 34.90 -> 30.05 (-4.85, -13.9 %) | 48.38 -> 43.51 (-4.87, -10.1 %) | 59.97 -> 56.08 (-3.89, -6.5 %) | 67.82 -> 65.18 (-2.64, -3.9 %) |
| QPSK 1/2 @28.3k | 9.65 -> 8.16 (-1.49, -15.5 %) | 18.47 -> 17.02 (-1.45, -7.9 %) | 21.70 -> 20.66 (-1.04, -4.8 %) | 23.77 -> 23.14 (-0.64, -2.7 %) | 24.93 -> 24.57 (-0.37, -1.5 %) |
| QPSK 1/2 @7.08k | 4.53 -> 4.17 (-0.36, -7.9 %) | 5.91 -> 5.75 (-0.16, -2.7 %) | 6.22 -> 6.13 (-0.09, -1.4 %) | 6.39 -> 6.35 (-0.05, -0.7 %) | 6.48 -> 6.45 (-0.02, -0.4 %) |

Correction 2026-11-03 (task 0048 review): the 16-QAM 3/4 row was computed with mode id 8 (64-QAM 2/3); now id 6. The other rows are unchanged.

Sensitivity at 64-QAM 5/6 (difference in kbit/s): 35 ms: 250 B -2.20, 2048 B -6.32, 7936 B -4.49; 60.6 ms: -3.68, -11.11, -8.29. Other modes, 35 ms and 60.6 ms: see `results.json`.

## Emulator check (tnc.radiolink, lossless, fixed 64-QAM 5/6, 280 AX.25 frames of 272 B, 10 exchanges)
No delay 5.631 s; 45 ms 6.010 s: +37.9 ms per exchange = formula (37.9 ms), same exchange count, all 280 frames delivered.

## Reading
The cost is a fixed 38 ms per exchange, so it hurts short bursts and fast modes most: -6.0 kbit/s (-5.8 %) at 7936 B / 64-QAM 5/6 (the 3 s default burst; stays about 97 kbit/s,
clearly above VARA FM wide), -8.3 at 2048 B, -2.8 at 250 B; at QPSK 7.08k below 0.4 kbit/s. Only needed with a half-duplex HackRF as data sender (or any partner with a blind period
after its burst) and a receiver that decodes faster than that period; the Lime as data sender needs 0. Aggregating several bursts per access (one ACK round) would pay the extra only once.
