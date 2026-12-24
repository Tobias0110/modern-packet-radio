# Group-delay requirements of the modem (planning update 47, 2026-11-06)

Question (owner): what group-delay (GD) requirements does the modem have, and how much may the GD vary within a channel? Answer by measurement with the
Python reference receiver (`analysis/group_delay_0057.py`, draft by the planning assistant, to be re-run and tested by Claude Code: task 0057 item 5).
The C++ port must reproduce it (the equivalence criterion covers it, because the numbers come from `rx_v1`).

## Answer in short
* **The absolute group delay does not matter** for decoding (timing is recovered). It matters only for the turn-around: it adds to `rx_latency_s` /
  `tx_latency_s` of the hardware profile (`radio-interface-requirements.md`); tens of microseconds are irrelevant against the 53 ms protocol exchange.
* **The variation of the group delay inside the occupied band matters**, and only through the equalizer. The occupied band is +-0.6 x symbol rate
  (28.3 ksym/s: +-17 kHz, the 34 kHz channel; 14.15: +-8.5 kHz; 7.075: +-4.2 kHz), so **28.3 ksym/s is the worst case** and the limits below are
  for it. A symbol period T is 35.3 us at 28.3 ksym/s (70.7 us at 14.15, 141 us at 7.075).
* **Requirement (hardware, 28.3 ksym/s): peak-to-peak GD variation over +-17 kHz at most 0.5 T = 18 us (+-9 us around the mean).** Measured cost for the
  most sensitive mode (64-QAM 5/6): about 0.2 dB; none for QPSK. **Goal: at most 0.2 T = 7 us peak-to-peak** (no measurable loss; the Homemade1 filter is at
  an RMS delay spread of 1.6-2.1 us, `docs/onair-evaluation.md`, so ordinary filters at 145 MHz are an order of magnitude inside).
* **Hard limit:** a fast GD ripple of more than about 2 T peak-to-peak (one cycle over the band, +-1.5 T) costs about 1 dB and more, and the
  receiver breaks beyond it. Smooth shapes (rise to the band edge, linear slope) are more benign than ripple; the requirement holds for all shapes.
* **Why it is tolerated at all:** the receiver has a T/2-spaced linear equalizer, trained on the preamble (header: 1 / 3 / 5 / 9 taps chosen by leave-one-out,
  payload up to 9 taps, `rx_v1.NT_HDR / NT_PAY`). Nine taps at T/2 cover about 4.5 T of dispersion, the physical limit of what any GD variation can ask for.
  A pure GD variation with flat amplitude costs no noise enhancement, only the equalizer's estimation noise (the small constant loss below).
* **What this does not cover:** the amplitude response (ripple and slope cost noise enhancement; Homemade1 is flat to 0.01 dB over the channel), the
  channel's own delay spread (ADR 0005: ALPINE 5.7 us, STRESS 14 us RMS), which adds to the hardware's GD variation in the same equalizer, and fading.

## Method
Static all-pass applied to the transmitted burst stream before the noise (`GroupDelay`), 256 B bursts, 28.3 ksym/s unless stated. D is the peak GD
deviation: `par` GD = D u^2 (rises by D towards both band edges, p-p D), `tilt` GD = D u (p-p 2D), `rip` GD = D sin(pi u) (one cycle, p-p 2D),
u = f / (0.6 x rate), GD constant outside the band.
1. **ISI floor** (Es/N0 45 dB, payload SINR after the equalizer, median of 6 bursts, baseline 34.8 dB for 64-QAM 5/6 at 28.3 ksym/s): stays at 33-36 dB
   for D up to 1 T in `par` and `tilt` (64-QAM 5/6 at 28.3k; QPSK 1/2 36.5-39 dB there); at D = 2 T `tilt` 31 dB, `par` 33.7 dB; `rip` 33 dB at 1 T (QPSK 1/2 31.7 dB) and **19.8 dB
   (4 of 6 payloads) at 2 T**. At 7.075 ksym/s the same D/T gives about the same, except `rip` 1 T: **no header decoded (0 of 6)**, 0.5 T fine.
   Cause (task 0057 item 5c): the header always runs at 7.075 ksym/s (`frame_v1.BASE_RATE`), whatever the payload rate. At 28.3 ksym/s payload the
   header sees only the inner quarter of the GD profile (benign); at 7.075 ksym/s payload it sees the whole profile in its own symbol periods.
   There the coherent preamble search (`rx_v1_sync.coherent_search`, Frank preamble) loses correlation (rho of the true cell 0.87 at 0.5 T,
   0.55 at 1 T) and locks a spurious cell 16 symbols and 1.8 kHz away (rho about 0.7); the header equalizer then trains at 4 dB SINR for every
   shift of the start, so it is the sync metric, not the header equalizer. This is the 2 T peak-to-peak hard limit reached by the header, no
   additional weakness: it appears at the same D/T where the payload at 28.3 ksym/s is at its limit (the limit is relative to T of the symbol rate in use).
2. **Pass rate near the threshold** (64-QAM 5/6, Es/N0 19.0 dB, 300 bursts per seed, seeds 31 and 41; baseline D = 0: 251 and 255 of 300 = 84 %;
   local slope of the baseline curve 38 percentage points per dB, so 1 dB is about 114 bursts of 300 and the loss estimate is good to about +-0.1 dB):

| profile | D / T | payloads ok (seed 31 / 41) | loss (estimated) |
|---|---|---|---|
| par | 0.1 | 248 / 245 | 0 to 0.1 dB |
| par | 0.25 | 234 / 232 | 0.15-0.2 dB |
| par | 0.5 / 1 / 2 | 231 / 231 ; 231 / 232 ; 236 / 221 | about 0.2 dB, nearly flat up to 1 T (the equalizer needs more taps; its estimation noise is the cost); 2 T 0.1-0.3 dB |
| tilt | 0.1 / 0.25 / 0.5 | 252 / 259 ; 251 / 259 ; 250 / 255 | none |
| tilt | 1 / 2 | 238 / 236 ; 222 / 210 | 0.1-0.15 dB / 0.25-0.4 dB |
| rip | 0.1 / 0.25 | 244 / 258 ; 246 / 255 | none |
| rip | 0.5 | 235 / 229 | 0.15-0.25 dB |
| rip | 1 | 233 / 220 | 0.15-0.3 dB |
| rip | 1.5 | 123 / 114 | about 1 dB (rough, beyond the linear range of the estimate) |
| const delay | 0.25 / 0.5 / 1 sample | 251 / 253 ; 252 / 248 ; 250 / 245 | none (a pure delay is free) |

3. **Lower symbol rates and 16-QAM 3/4** (task 0057 item 5d; `analysis/group_delay_0057_extra.py`, results in `analysis/results/group_delay_0057/`;
   300 bursts per seed, seeds 31 and 41; loss = (baseline - case) / local slope of the baseline between +-0.5 dB, good to about +-0.1 dB).
   Modes: 16-QAM 3/4 at Es/N0 12.0 dB (baseline 229-251 of 300), 64-QAM 5/6 at 19.0 dB. Payloads ok (seed 31 / 41), loss in dB (seed 31 / 41):

| mode, rate | baseline | par 0.25 | par 0.5 | tilt 0.25 | tilt 0.5 | rip 0.25 | rip 0.5 |
|---|---|---|---|---|---|---|---|
| 16-QAM 3/4, 28.3k | 241 / 229 | 232 / 230 (0.08 / 0) | 230 / 229 (0.09 / 0) | 236 / 234 (0.04 / -0.04) | 238 / 237 (0.03 / -0.07) | 232 / 231 (0.08 / -0.02) | 219 / 236 (0.19 / -0.06) |
| 16-QAM 3/4, 14.15k | 248 / 251 | 240 / 249 (0.07 / 0.02) | 223 / 233 (0.22 / 0.17) | 244 / 244 (0.04 / 0.07) | 236 / 232 (0.11 / 0.18) | 233 / 243 (0.13 / 0.08) | 209 / 230 (0.34 / 0.20) |
| 16-QAM 3/4, 7.075k | 219 / 228 | 218 / 229 (0.01 / -0.01) | 206 / 217 (0.09 / 0.09) | 208 / 226 (0.08 / 0.02) | 215 / 223 (0.03 / 0.04) | 216 / 224 (0.02 / 0.03) | 212 / 204 (0.05 / 0.19) |
| 64-QAM 5/6, 14.15k | 246 / 252 | 239 / 244 (0.08 / 0.09) | 235 / 243 (0.12 / 0.10) | 249 / 249 (-0.03 / 0.03) | 239 / 257 (0.08 / -0.06) | 239 / 243 (0.08 / 0.10) | 248 / 249 (-0.02 / 0.03) |
| 64-QAM 5/6, 7.075k | 242 / 259 | 240 / 250 (0.02 / 0.10) | 232 / 240 (0.11 / 0.21) | 238 / 255 (0.05 / 0.04) | 237 / 249 (0.06 / 0.11) | 234 / 253 (0.09 / 0.07) | 237 / 241 (0.06 / 0.20) |

   No case costs more than about 0.35 dB at D <= 0.5 T; 16-QAM 3/4 is no more sensitive than 64-QAM 5/6, and the lower rates are not worse than 28.3 ksym/s.
   The requirement (0.5 T peak-to-peak, that is `par` D = 0.5 T, `tilt` or `rip` D = 0.25 T) is met with a margin in all of them.

QPSK 1/2 at Es/N0 5 dB (60 bursts): 60 of 60 in every case up to `rip` 1.5 T (the low modes do not care). The headers decoded in every case of the
pass-rate test (300 of 300). Numbers re-run by Claude Code (2026-11-06): all numbers of this section reproduced exactly (the run is deterministic); only the two missing seed-41 values were added.

## What goes into the hardware specification
1. Within +-17 kHz of the channel centre the group delay deviates from its mean by at most **+-9 us** (peak-to-peak 18 us = 0.5 T at 28.3 ksym/s); goal
   +-3.5 us. Applies to the whole receive and transmit chain after the point where the signal is still wideband (filters, IF stages, ADC / DAC anti-alias
   filters), summed, over temperature. A GD shape with fast ripple inside the band (period shorter than the band) is not allowed.
2. Narrow channel filters are the risk: a crystal or ceramic filter with a 34 kHz passband typically has GD variation of the order of tens of us towards its edges (general knowledge, not measured here: check the datasheet);
   it fails the requirement at 28.3 ksym/s unless it is wider than the channel by a factor 2 or more (GD variation falls steeply towards the centre of a
   filter's passband). Check the datasheet value of the GD variation over +-17 kHz or measure it (network analyzer, phase slope).
3. Absolute delay: any value that the hardware profile can carry (`rx_latency_s`, `tx_latency_s`); for the 53.25 ms protocol exchange keep the sum of
   filter delays below about 1 ms.
4. The requirement is for the modem as it is (T/2 equalizer, 9 taps, preamble training). A longer equalizer or a longer preamble would relax it; a
   shorter header equalizer would tighten it. A change of the equalizer needs this study repeated.

## Limits of the study
Static all-pass channel, AWGN, 256 B bursts, threshold modes 64-QAM 5/6 and 16-QAM 3/4 (item 3 of the method), mostly 28.3 ksym/s, no fading, no amplitude distortion, no sample-clock offset;
the loss is read from pass rates at one Es/N0 (+-0.1 dB). The ripple shape with a period shorter than the band was not measured. The Lime, the
HackRF and the RTL-SDR have their own (unmeasured) GD; the Homemade1 evidence (RMS delay spread 1.6-2.1 us) is the only hardware number in the repo.
