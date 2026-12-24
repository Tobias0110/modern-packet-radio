# Item 0: link budget of 2026-11-01 against 2026-10-25/26 (task 0046; analysis only)

**SETTLED 2026-11-01 by a conducted re-check (owner cabling: Lime TX -> Homemade1 -> 30 dB attenuator -> FSU; `bench/results/direct_recheck_20261101T164757Z/results.json`):** at 144.850 MHz, 64-QAM sounder at -12 dBFS, gains 34-52, the FSU reads 28.7-29.4 dB below the direct-path table of 2026-10-31 (flat over gain, no overload); with the 30 dB attenuator the direct chain gives the table **+0.6 to +1.3 dB**. The exact TX-log points (gain 50 / -13.58 dBFS, 44 / -12.86, 40 / -13.24, 34 / -12.41, 60 / -13.86) follow the same table. **So the powers of 2026-11-01 are real** (about nominal + 1 dB at the Homemade1 output; the antenna cable loss is unknown, the same cable as on all days). **The earlier days were weak:** through switch RF3 and the short cable pieces of that setup (the owner confirms these changed; antenna, antenna cable, antenna position and the mobile RX set-up are the same) the transmitter put out about 11-13 dB less than labelled: "-10 dBm" of 10-25/26 was about -21 dBm, "0 dBm" about -12 dBm at the Homemade1 output. Their per-burst SNRs, PER curves and thresholds stay valid; their power labels and the "100 uW" range numbers do not. No conducted correction of the transmitter is needed; ADR 0013 limits hold with today's table.

**Second check, the switch (owner cabling 2026-11-01: Lime TX -> switch common -> RF3 -> Homemade1 -> 30 dB -> FSU; `bench/results/rf3_recheck_20261101T165527Z/results.json`, switch path `rf3_cal`, flags set for the run and restored, switch back to `term`):** the switch RF3 path with today's cables adds **1.7-2.9 dB (median 2.5 dB)** against the direct chain, at all gains and at the TX-log points, no overload. That is only about 1.2 dB more than the 1.32 dB assumed in the old table. **So the switch itself is not the source of the 11-13 dB.** What remains for 10-25/26 is the set of short cable pieces and adapters of that day (the owner says they changed since; they are not in today's RF3 measurement) or a bad connection at that time. It cannot be measured unless the old pieces still exist. It does not affect today's powers or safety: the direct chain is verified against the table.

---
Original analysis (before the re-check):

**Result first: an excess of about +12 dB over the earlier days at the same nominal power is NOT explained by the recordings or the TX log.** Received signal power at the RTL-SDR is 11-13 dB higher at all three repeated sites, including right in front of the house, where weather and propagation cannot do this. The TX log shows the transmitter at exactly the settings of the direct-path table; the receiver calibration, gain and noise are unchanged. The recordings cannot tell whether the earlier days were about 13 dB weaker than labelled (the switch RF3 path, never measured, assumed 1.32 dB) or whether today's direct chain radiates about 13 dB more than the conducted table of 2026-10-31 says. **Recommendation: a conducted re-check of the direct chain at the exact settings of the TX log (Lime TX -> Homemade1 -> >= 30 dB -> FSU, 144.850 MHz, gain 50 / -13.58 dBFS, 64-QAM ladder; also gain 34 / -12.41 dBFS for -25 dBm), owner cabling; until then the transmitter stays at -10 dBm nominal or below (ADR 0013). Range conclusions (item 8) wait for it.**

## Same receiver, same calibration (raw values from each run's field_check.json; RTL-SDR, tuner 49.6, k = dBm - dBFS = -63.31 dB in every run)
| Site | Day, TX nominal (log: gain / dBFS) | burst power dBFS | noise dBFS | SNR 34 kHz | clipped bursts |
|---|---|---|---|---|---|
| in front of home | 10-25, -10 dBm (52 / -12.04, switch `antenna`) | -20.3 | -49.4 | 29.1 | - |
| | 11-01, -10 dBm (50 / -13.58, `direct`) | -9.0 | -47.5 | 38.4 | 0 |
| Site A, engine off | 10-26, -10 dBm (52 / -12.04, `antenna`), 3 runs | -37.5 to -37.7 | -52.2 to -52.5 | 14.3-14.8 | - |
| | 11-01, -10 dBm (50 / -13.58, `direct`), 6 runs | -25.6 to -26.4 | -50.2 to -50.6 | 23.1-25.0 | 0 |
| Site B | 10-25, **0 dBm** (64 / -14.12, `antenna`) | -38.3 | -48.1 | 9.4 | - |
| | 11-01, **-10 dBm** (50 / -13.58, `direct`) | -35.0 | -48.6 | 13.4 | 0 |
Received power change at the same nominal TX power: +11.3 dB (home), +11.8 dB (Site A, mean of runs), +13.3 dB (Site B, 0 -> -10 dBm corrected). Noise in raw dBFS within 2 dB (Site A 2 dB higher today), so the receiver gain did not change; the SNR gain (+10 dB at Site A) is the signal.

## Causes tested
| Cause | Test | Verdict |
|---|---|---|
| TX settings | TX log start records: -10 dBm = gain 50 / -13.58 dBFS today (direct table), gain 52 / -12.04 dBFS on 10-25/26 (old table) | the Lime port power by the tables was **1.3 dB lower** today (-9.8 against -8.5 dBm); explains nothing, the gap is about +13 dB |
| Direct-path table vs old table | two conducted measurements (old through switch RF2 to the FSU, 10-15; direct to the FSU, 10-31) agree on the Lime output within 1.6 dB | consistent; the only element never measured is switch RF3 with its cables, assumed 1.32 dB |
| Weather (rain 10-25, sun now), propagation | the +11 dB is the same at home as at Site A and Site B | cannot be propagation |
| Receiver gain / calibration | k = -63.31 dB in every run, tuner 49.6 in every run, noise dBFS within 2 dB | unchanged |
| Clipping / ADC overload | 0 clipped bursts in the compared 11-01 runs | not the cause (clipping would lower today's power) |
| SNR estimator, search v2, blanker, filter | burst power is the raw mean power of the decoded bursts, independent of the SNR estimator; the noise fix of 2026-10-31 does not apply (ladder bursts, 13-15 % quiet) | not the cause |
| Frequency | 144.880 MHz on 10-25/26 and the first runs today, 144.850 MHz from 13:37Z; Site A runs before and after the change agree | not the cause |
| Antenna height / position | owner's notes: same antennas and sites | owner to confirm (TX antenna indoors at 10 m unchanged?) |

## Two explanations left (the recordings cannot decide)
1. **The earlier days were weak**: switch RF3 plus its cables (or something left in that path, e.g. an attenuator from the RF3 receiver-calibration setup of 2026-10-15/18, which used at least 50 dB on RF3) lost about 13 dB instead of the assumed 1.32 dB. Then today's powers are right and the earlier field results were made with about -23 dBm instead of -10 dBm (their SNR per burst is measured, so the thresholds and PER curves hold; only the power labels and the "100 uW" range numbers of 10-25/26 were wrong).
2. **Today is hot**: the direct chain radiates about 13 dB more than the table (-10 dBm nominal would be about +3 dBm, above the 0 dBm limit of ADR 0013). Nothing in the TX log or the conducted measurement of 2026-10-31 points to this, but the recordings cannot exclude it.
Absolute check from the recordings (RTL-SDR calibration of task 0016): today's Site A signal -89.2 dBm at -10 dBm nominal is a few dB above the free-space loss with 0 dBi antennas; with the antennas' nominal gains (X510 and NR-770HSP, about 11 dB together) it is about 15 dB above it, which is plausible for an indoor TX antenna behind a brick wall; the 10-25/26 figure (about 27 dB above free space with the same antenna gains) is less plausible. This favours explanation 1, but antenna gains and the wall loss are not known well enough to prove it.

## Questions to the owner
- Was anything between the switch RF3 and Homemade1 on 10-25/26 (attenuator, adapter, a second cable) that is not there now? Is the antenna cable the same?
- Same TX antenna position and height (indoors, about 10 m) on all three days?
