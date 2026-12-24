# Item 3: Site F (144947Z, header 24 %) against Site E (150357Z, header 100 %) (task 0059; analysis only)

Script `item3_site_e.py`, numbers `item3_site_e.json`, plot `item3_site_e.png`. A = 144947Z (Site F), B = 150357Z (Site E), both stationary, +22.8 dBm, tuner 49.6.

**Classification: low SNR (the header of A sits at its decoding threshold). Not delay spread, not interference, not clock.**
B has a header SINR of 16.5 dB, A of about 3.4 dB; the header success curve (pooled over the day) passes 50 % at 3.8 dB and A lies on it.
The 13 dB gap is about 10 dB less signal plus 3.4 dB more noise at site A. Delay-profile and tap evidence show no echoes at either site.

## 1. SNR and noise (item 1 cross-check)
| | A 144947Z | B 150357Z |
|---|---|---|
| header CRC ok | 258 of 1083 detections (21.6 % of the 1197 transmitted bursts, by seq) | 1200 of 1202 (1200 of 1203 transmitted) |
| SNR 34 kHz, decoded bursts, median (p10-p90) | -3.8 (-7.2 to -0.3), biased upwards: only survivors | 9.7 (9.2 to 10.8) |
| header training SINR, decoded, median | 3.8 dB | 16.8 dB |
| header training SINR, failed, median | 2.7 dB | (2 failures) |
| noise, off-channel reference bands (34 kHz, median over the run) | -110.5 / -109.8 dBm | -113.8 / -113.5 dBm |
| in-channel noise, 10th percentile of 2 ms blocks | -109.3 dBm | -111.9 dBm (the channel is busy more than 50 % of the time) |

* Header SINR = SNR(34 kHz) + 6.8 dB (34 kHz against 7.075 kHz): B 9.7 + 6.8 = 16.5 dB measured 16.5; A -3.8 + 6.8 = 3.0 against 3.8 measured. **No loss against the noise-only value in either case, so no equalizer/delay-spread loss.**
* The noise is higher at A in the reference bands too (3.3 dB at -22 k, 3.4 dB at +50 k), i.e. broadband site noise, not a co-channel signal. Both recordings show the same -3 dB drift over the first 60-100 s (receiver settling; CFO drifts -390 to -120 Hz in A and -220 to -56 Hz in B, the same warm-up pattern).
* Signal: B -102.8 dBm, A at most -113 dBm (P - N with the noise above; survivors-biased, true mean lower). Gap about 10 dB signal + 3.4 dB noise = 13.4 dB.
* Header success against header training SINR (all 11-07 recordings pooled, A alone in brackets): 1-2 dB: 2 % (1 %), 2-3: 14 % (11 %), 3-4: 39 % (33 %), 4-5: 60 % (57 %), 5-6: 88 % (80 %), 6-7: 92 % (100 %). A has 393 of 1083 bursts in the 3-4 dB bin: it lives on the steep part of the curve.

## 2. Over time (stationary: slow fading, not fast)
| t (s) | A ok / transmitted (by seq) | A header SINR, decoded, median | A rho median (all detections) | B ok / transmitted |
|---|---|---|---|---|
| 0-30 | 104 / 223 | 3.96 | 0.57 | 216 / 217 |
| 30-60 | 60 / 174 | 3.79 | 0.56 | 203 / 203 |
| 60-90 | 64 / 196 | 3.66 | 0.57 | 157 / 157 |
| 90-120 | 22 / 185 | 3.30 | 0.51 | 226 / 227 |
| 120-150 | 0 (124 detections, no decoded seq) | - | 0.43 | 150 / 150 |
| 150-180 | 8 / 92 | 3.21 | 0.42 | 248 / 249 |

* A declines from 47 % to 0-4 % while the survivors' SINR drops only 0.7 dB: the whole distribution sits at the threshold and moves a few tenths of a dB. The noise does not explain it: the reference-band noise falls by 3 dB over the first 100 s (A's SNR should improve), so the signal faded by more than that (slow trend over minutes, wind or traffic). B is constant: burst power -38.3 to -39.8 dBFS (the same 1.5 dB warm-up drift as its noise), 100 % in every 30 s.
* Burst-to-burst fluctuation of A: 5 s success rates scatter 1.5 binomial sigmas about the 30 s rate (30 bins): a slow component of seconds exists beside the independent per-burst scatter; fits fading on a marginal link, not a timing or interference problem.
* In-channel extra power in A at 130-170 s: +2.0 dB averaged over the channel against 60-120 s (reference bands -0.1 dB), a smooth bump over about 80 kHz with maximum +2.4 dB at -84 kHz: wide-band, weak, no spur (no narrow carrier above 4 dB over the floor at either site). It makes the end of the run (0-4 % at 120-180 s) a little worse, but the decay started at 90 s while the noise was at its lowest.

## 3. Preamble correlation peak and search
* A: rho 0.60 (0.50-0.70) when decoded, 0.50 (0.36-0.61) when failed; B: 0.98 (0.97-0.98) decoded. The failed bursts of A are real bursts at low SNR (1083 detections for 1197 transmitted: 90 % found), not a missed search: the detections' header training SINR of the failed ones (2.7 dB) is 1 dB below the decoded ones. Failed detections of A have a CFO spread (-415 to -87 Hz) like the decoded ones; B's two failures (4.131 s: rho 0.32, CFO -7.3 kHz; 93.109 s: rho 0.97, SINR 15.5 dB, CFO -117 Hz) are single events (see section 6).
* CFO of A -390 to -120 Hz, the same sign and scale as B: no clock/offset problem; `sfo_ppm` is only estimated for the payload (header-rate bursts have too few pilots, `SFO_MIN_PILOTS` = 30), and no payload of A decodes at all (all 33 mode/rate cells PER 100 %, header SINR too low), so there is no payload SFO to look at. The header is 36.7 ms long: 50 ppm gives 1.8 us, 0.03 T of drift at 7.075 ksym/s, negligible.

## 4. Delay spread and equalizer taps
Re-decode with `analysis.rx_v1` from the scratch script (receiver untouched: `NT_HDR` and `rx_v1_eq.TAP_COUNTS` overridden, payload skipped), final path (blanker + channel filter, search v2): V0 = defaults (9 T/2 taps = +-2 T), V1 = up to 33 T/2 taps (+-8 T).
| | V0 (9 taps) | V1 (33 taps allowed) |
|---|---|---|
| A header ok | 258 / 1083 | 258 / 1083 (identical) |
| B header ok | 1200 / 1202 | 1200 / 1202 (identical) |
| tap count chosen by the leave-one-out, A (1 / 3 / 5 / 9 / 13 / 17) | 839 / 74 / 127 / 43 / - / - | 839 / 73 / 124 / 37 / 9 / 1 |
| same, B (1 / 3 / 5 / 9 / 13 / 17 / 25 / 33) | 463 / 591 / 107 / 41 | 459 / 582 / 104 / 37 / 13 / 4 / 2 / 1 |

* The V0 numbers reproduce `bursts.csv` exactly. **Longer equalizers change nothing**: not one more header decodes, and with 33 taps allowed 99 % of the bursts at A and 98 % at B still choose 9 or fewer taps (77 % of A's choose 1 tap: pure flat channel; B mostly 1-3 taps).
* Delay profile from the preamble cross-correlation `|sum conj(b_n) R_nj|^2` (median over decoded headers, +-8 T at T/2 steps), dB relative to the centre: B 0 / -3.9 (+-0.5 T) / -13.8 (+-1.5 T) / below -20.6 beyond +-2 T (-24 to -36 dB at 3 T and more); A: 0 / -3.8 / -13.1 / noise floor of -20 dB beyond. The -3.9 and -13.8 dB values are the raised-cosine pulse itself sampled at half-symbol spacing (alpha 0.2); **no echo above -20 dB (A, noise-limited) or -25 dB (B) at any lag between 1.5 T and 8 T**. Delay spread is below about 1 T at the header rate (141 us) and not measurable otherwise. For 28.3 / 14.15 / 7.075 ksym/s this gives: no effect found at any of them (1 T = 35 / 71 / 141 us); the 1 T group-delay case of task 0057 does not occur here.

## 5. Interference and noise floor between bursts
* Noise over time per 10 s (2 ms blocks, 34 kHz bands, `json: per10`): reference bands of A -108 to -112 dBm, of B -111 to -116, both smoothly falling by 2.5-3 dB in the first 100 s, no jumps. Median PSD of the quiet blocks: no narrow spur above 4 dB over the floor within +-112 kHz at either site (`spur` empty); floor in the channel region -128.8 dBm per 500 Hz bin (A, 1.5 dB above the outside) and -133.0 (B, 0.5 dB above).
* Impulses (blanker detector): A 6 events in 180 s, B 35: not a factor for A. Item 4(d) already shows the blanker is neutral here.

## 6. The 2 overload events of 150357Z
| event | time | length | clipped samples (of 250 kS/s) | peak amplitude (full scale 1) | what | burst hit |
|---|---|---|---|---|---|---|
| 1 | 4.164 s | 1 ms | 24 | 1.32 | impulse, flat over the whole +-125 kHz recording (+28 dB in the channel, +32 dB elsewhere above background), total -72 dBm | burst at 4.131 s (33 ms after its start, inside the 36.7 ms header): header lost (rho 0.32, garbage CFO -7.3 kHz, clip fraction 0.26 %) |
| 2 | 178.385 s | 2 ms | 44 | 1.41 | impulse, flat (+27 dB in channel, +37 dB at the edges), total -70 dBm | none (the bursts at 178.265 and 178.449 s decode, clip fraction 0) |
Both are wide-band impulses (ignition or switching type, 5-13 dB peak-over-median in a 128-point spectrum), not a narrow-band station and not our signal (the bursts are 30 dB below the clip point). Event 1 is one of the two header failures of 150357Z (the other, 93.109 s, is a clean burst with rho 0.97 and SINR 15.5 dB that no clip event explains, probably a smaller impulse below the 1 % clip rule). Without these, B's header rate is 100 %.
The survey of 1 ms blocks (`items678_survey.survey`) finds no narrow carrier and no other event in A or B (A: none).

## Summary paragraph
The 24 % against 100 % is low SNR. At 144947Z the median SNR is -3.8 dB (survivors; header training SINR 3.4 dB median over all detections) against 9.7 dB (16.5 dB) at 150357Z, a 13.4 dB gap made of about 10 dB less signal (-113 dBm or less against -102.8 dBm) and 3.4 dB more broadband noise (-110.5 against -113.8 dBm in off-channel reference bands). The header of A lies on the steep part of the day's success curve (50 % at 3.8 dB; 393 of 1083 bursts in the 3-4 dB bin), the survivors' SINR falls only 3.96 to 3.21 dB over the run while the success rate falls 47 % to about 0 (a slow fade of a few tenths of a dB at the threshold, 1.5 binomial sigma scatter of seconds), plus a weak 2 dB wide-band noise increase at 130-170 s. Delay spread is not the cause: the preamble correlation profile of both sites is the bare raised-cosine pulse with no echo above -20 dB (-25 dB at B) from 1.5 T to 8 T, a 33-tap equalizer decodes exactly the same 258 and 1200 headers as the 9-tap one, and the SINR equals SNR + 6.8 dB (no equalizer loss). Interference is not the cause: no spur, noise 3 dB higher in all reference bands alike, impulse rate lower than at B. Clock is not the cause: CFO -390 to -120 Hz, 36.7 ms header. The 2 overload events at 150357Z are wide-band impulses of 1 and 2 ms (24 and 44 clipped samples); one destroys a header, one hits no burst.
Consequence for the field: at +22.8 dBm this NLOS direction is at the header limit (about 13 dB below Site E B); header-limited, not payload-limited: even the QPSK 1/2 payloads at 7.075 ksym/s fail with header SINR 1.7 dB. Goodput effect: none from receiver settings; only more link margin (antenna gain, power) helps.
