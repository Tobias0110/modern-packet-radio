# 0024 Kaiser-windowed transmit pulse filter
Status: accepted 2026-10-29 (owner); **default ON from planning update 39 (owner, 2026-11-01)** after the over-the-air check of 2026-11-01 (task 0046: pooled difference -0.4 dB, 95 % interval -1.6..+0.4 dB, no penalty above 1.5 dB; simulation 0.01-0.07 dB). Earlier text: default off until one over-the-air check (task 0033 item 3). TX-only change, compatible with every v1 receiver.

## Context
Task 0031 (`docs/test-plan.md`, section "Task 0031"; `docs/hardware/tx-spectrum.md`). The digital skirt of the v1 burst stream is -64 dBc in the
34 kHz channel 40 kHz away (mean; max-hold over 9 ms -54 dBc) and is set by the truncated RRC (span 16, rectangular window), not by the
burst ramp: longer and smoother ramps (8-32 symbols, raised cosine, Hann², Blackman) and a preamble amplitude ramp change nothing. On the Lime
the measured skirt is the synthesizer's phase noise (-54 dBc, -101.6 dBc/Hz at 40 kHz), 10 dB above the digital skirt, so nothing in the
waveform can improve the present hardware. For better hardware the digital skirt alone would cap the tolerance to a strong neighbour at
39-57 dB (28.3 k, 40 kHz).

## Decision (proposal)
1. The transmitter's RRC taps (alpha 0.2, span 16) get a Kaiser window, beta 6, renormalised to unit energy
   (`sounder.frame_v1.Shaping(span=16, beta=6)`, `sounder.tx --rrc-window 6`). Burst ramp unchanged (4 symbols over the filter tail; longer
   ramps make the Kaiser variant worse at the burst end).
2. The receiver keeps its matched filter (span 16 RRC) and is not changed; frame v1 bit definitions, burst length and timing are unchanged.
3. Default stays off until the over-the-air check of task 0033 item 3 shows the same PER per mode and rate with and without the window (alternating cycles, same site, same hour); then `Shaping` default becomes beta 6 and the owner is told. The final hardware (C++ TX) uses it from the start.

## Evidence
* Digital skirt in 34 kHz at 40 / 60 / 80 / 120 kHz: -100.8 / -106.6 / -108.9 / -110.0 dBc mean (today -64.0 / -69.7 / -71.9 / -73.0), max-hold
  -89.7 dBc at 40 kHz (today -54.1). No extra airtime.
* Own link (paired simulation, 1500 bursts per point, unchanged receiver): SNR at 10 % PER +0.01 to +0.07 dB (QPSK 1/2, 16-QAM 3/4, 64-QAM 3/4
  at 28.3 and 7.08 k; worst 64-QAM 3/4 +0.073 +- 0.019 dB), within the 0.1 dB criterion of the task.
* Tolerance to a v1 neighbour with an ideal LO: 75-95 dB at 40 kHz (today 39-57 dB); with the Lime's phase noise unchanged (31-49 dB), as
  expected.

## Alternatives
* Span 16, beta 4: -85 dBc at 40 kHz, at most +0.04 dB own loss; enough until the synthesizer is better than about -125 dBc/Hz.
* Span 24, beta 6: -113 dBc, no measurable own loss (-0.04 to +0.01 dB), +0.71 ms per burst at 28.3 k and +1.13 ms at 7.08 k (about 1-2 % airtime).
* Longer ramps or a preamble ramp: no effect on the spectrum (the RRC truncation dominates).

## Consequences
* Costs nothing in the C++ port (other tap values). Test: `tests/test_tx_shaping.py` (default bit-exact; Kaiser variants decode).
* A conducted FSU check with the Lime will show no difference (phase noise dominates); the benefit appears with a quieter synthesizer.

## Addendum 2026-11-01 (update 39)
Owner decision: the Kaiser pulse (beta 6) is the transmit default; the plain RRC stays selectable (`--tx-shaping default`, name of the flag to be chosen by Claude Code and documented; **implemented in task 0047 as `sounder.tx --plain-rrc`**, `--rrc-window BETA` another beta, `frame_v1.Shaping()` = Kaiser 6, `frame_v1.PLAIN` = plain RRC; log labels `plain` / `kaiser6`). Reason: it lowers the neighbour-channel skirt for the 40 kHz grid; the measured cost is within noise and below 0.1 dB in simulation. The on-air check of 2026-11-01 did not show the 0.1 dB criterion (that needs about 100 cycles per shaping at 8-14 dB SNR, about 2.7 h): this is accepted as a known gap, and the next long runs keep alternating cycles so that the number accumulates.
