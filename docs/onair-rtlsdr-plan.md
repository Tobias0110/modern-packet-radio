# On-air tests with the RTL-SDR as receiver (plan, 2026-10-18)

## Why
Task 0014 part 1 measured the HackRF clone: its RF amplifier has no effect (AMP=14 equals AMP=0) and the noise floor is about -102 dBm in 34 kHz, a noise figure of about 27 dB instead of the 10 dB assumed. Every distance in the link budget shrinks by a factor of about 7. The RTL-SDR (R820T2 tuner; noise figure assumed about 5 dB at high tuner gain: **superseded, measured 12.2 dB in task 0016, see "Measured (task 0016)" below**) is about 20 dB more sensitive. Free-space link budget, -10 dBm at the antenna port, 0 dBi antennas, 34 kHz (estimates; the HackRF figure uses the measured 27 dB; the RTL-SDR columns below use the assumed 5 dB and are superseded by the measured section at the end):

| Distance | RX power | SNR HackRF (NF 27 dB) | SNR RTL-SDR (NF 5 dB assumed) |
|---|---|---|---|
| 100 m | -65.7 dBm | 36 dB | 58 dB |
| 1 km | -85.7 dBm | 16 dB | 38 dB |
| 3 km | -95.2 dBm | 6.5 dB | 28.5 dB |
| 10 km | -105.7 dBm | -4 dB | 18 dB |
| 30 km | -115.2 dBm | -13.5 dB | 8.5 dB |

Free-space range for a mode at the design SNR plus 10 dB fade margin (km; TX -10 / 0 dBm):
| Mode | HackRF | RTL-SDR |
|---|---|---|
| base QPSK 1/2 at 7.075 k | 2.6 / 8.2 | 32.5 / 103 |
| QPSK 1/2 at 28.3 k | 1.3 / 4.1 | 16.3 / 51 |
| 16-QAM 1/2 | 0.65 / 2.1 | 8.2 / 26 |
| 16-QAM 3/4 | 0.45 / 1.4 | 5.7 / 18 |
| 64-QAM 2/3 | 0.27 / 0.85 | 3.4 / 10.8 |
| 64-QAM 5/6 | 0.20 / 0.63 | 2.5 / 8.0 |
The HackRF is therefore only a short-range receiver (and a second transmitter). Real valley paths still add 20-40 dB of obstruction loss and external noise.

## Known facts about the RTL-SDR (from our own measurements)
Frequency error +30.9 ppm (about -4.65 kHz seen at 144.88 MHz, use `--ppm 31`), drifting by about 4 Hz/s in the first minutes after start (warm up before calibrations and runs); tuner gains 0, 8.7, 14.4, 19.7, 28, 33.8, 38.6, 49.6 dB; 8-bit ADC; the recorder decimates to 250 kS/s and tunes the signal 75 kHz away from the centre. Measured in task 0016 (see the end): noise figure, gain steps against level (calibration), clipping and overload behaviour, drift over 30 minutes. The tuner has no preselection: strong out-of-band stations overload it at high gain; no hardening is wanted, just reduce the gain and read the clipping figure of the recorder.

## Roles of the two receivers
- **Phase 1 (short range, a few metres to about 100 m):** HackRF as receiver on the laptop (SNR 36 dB or more at 100 m even at -10 dBm), RTL-SDR on the development PC for the listen-before-talk. In phase 1a use -20 dBm and low receiver gain; if the HackRF input is overdriven, add a 20 dB attenuator at its input.
- **Phase 2 (valley sites) and phase 3 (mobile):** RTL-SDR as receiver on the laptop. The listen-before-talk at the transmitter then needs another listening device (options below).
- **Listen-before-talk at the transmitter during phase 2:** (A, recommended) a second RTL-SDR dongle (any, ideally with a TCXO); (B) the owner's 2 m transceiver for a 60 s manual listen on the channel plus an explicit typed confirmation in the tool (`--lbt-manual-confirmed`, logged); (C) the HackRF only as an emergency solution: its detection threshold is about -97 dBm in 34 kHz, 25 dB above the RTL-SDR, so it hears only strong stations. The tool must state the sensitivity of the listening device and refuse when it is worse than the limit set in task 0016.

## Swap of the existing chain (owner; conducted, no radiation)
The chain is: Lime -> switch RF2 -> FSU cable -> Homemade1 -> 48.5 dB of attenuators -> receiver cable -> HackRF. Only the HackRF is replaced by the RTL-SDR at the end of the receiver cable; nothing else moves, so the RF3 flags and the chain loss stay valid. At the Lime maximum the RTL-SDR would see about -38 dBm; the calibration tool starts at low TX gain and low tuner gain and stops at clipping. Let the RTL-SDR warm up for 20 minutes first. Do not connect any antenna to the dongle during this.

## Checklist for the first outdoor day (after phase 0 with the RTL-SDR and the short-range phases)
Equipment: laptop (repository, dependencies, SoapySDR with the RTL-SDR and HackRF modules, udev rules, the DVB kernel driver blacklisted, `analysis.record` run once with each receiver), RTL-SDR and HackRF with their antenna cables, 2 m antenna with tripod or mast and known SWR, 20 dB attenuator, power bank or car supply for the laptop, GPS tracker (phase 3), notebook for the site card. At home before leaving: LO null measured at 144.880 MHz that day, RTL-SDR warmed up and its ppm measured against the Lime CW, laptop and development PC clocks NTP-synchronised, listen result at the transmitter, switch on `term`, antenna path flags set only by the owner, operating point -10 dBm (gain from the table). At each site: note position, height, weather, record sounder v0 2-3 minutes, then frame v1 modes while the SNR allows; for every run the site card row; stop immediately on any interference or odd behaviour. After each site run `analysis.analyze` on the laptop to see at once whether the SNR is usable.

## Measured (task 0016, 2026-10-18)
Conducted chain Lime -> RF2 -> FSU cable -> Homemade1 -> 48.5 dB -> RTL-SDR (R820T), 144.925 MHz, 250 kS/s. Files: `analysis/rx_calibration_rtlsdr.json`, `bench/results/rx_cal_receiver_20261018T210426Z`, `analysis/results/rtl_drift_20261018T203154Z/drift.json`, `analysis/results/onair_phase0_rtlsdr/report.md`. These numbers replace the assumptions above.

- **Noise figure about 12 dB, not 5 dB (superseded).** Noise in 34 kHz at tuner gain 49.6: -116.5 dBm (NF 12.2 dB); 38.6: -115.2 (13.5 dB); 28: -106.0 (22.7 dB); 19.7: -98.0; 14.4: -92.4; 8.7: -89.0. The floor is the dongle's own noise, set after the tuner. The RTL-SDR is about 7 dB worse than assumed (ranges times 0.45) and about 15 dB better than the HackRF.
- **Clipping and linear range:** no clipping up to -54 dBm at tuner 8.7-19.7 (range 34.8-43.8 dB); clip input -54.1 dBm at 28, -62.5 at 33.8, -66.3 at 38.6 and 49.6 (range 45-48 dB). Tuner 0: no usable range.
- **Recommended gains:** valley and weak signals 49.6 (38.6 if strong out-of-band stations overload it, 1.3 dB worse); listen-before-talk 49.6 (threshold noise + 10 dB = -106.5 dBm meets the limit -105 dBm; 38.6 gives -105.2 and does not); short range 8.7-19.7 (add the 20 dB pad if the input may exceed about -50 dBm).
- **Frequency:** +30.2 ppm against the Lime (the transmitter on air), about +29.2 against the FSU; after a cold start +30.6 ppm, minimum +29.0 at 3 min, +30.2 at 10 min, +30.4 at 30 min (span 1.7 ppm), at most 1.9 Hz/s in the first minutes and below 0.1 Hz/s after 10 minutes; warm up 20 minutes. Recorder default `--ppm 30` (residual CFO about -100 Hz); without correction -4.6 kHz, which the analysis tolerates. Sample-clock error 32.1 ppm (`--ppm 0`) or 17.9 ppm (`--ppm 30`), tolerated. A dongle can start dead (flat spectrum, "PLL not locked" with constant ADC values): replug it.
- **Free-space ranges with NF 12 dB** (design SNR plus 10 dB margin, km, TX -10 / 0 dBm): base QPSK 1/2 at 7.075 k 14.5 / 45.9; QPSK 1/2 at 28.3 k 7.3 / 23.0; 16-QAM 1/2 3.6 / 11.5; 16-QAM 3/4 2.6 / 8.1; 64-QAM 2/3 1.5 / 4.8; 64-QAM 5/6 1.1 / 3.6 (HackRF values unchanged). SNR at 100 m, 1 km, 3 km, 10 km, 30 km (-10 dBm): 51, 31, 21.5, 11, 1.5 dB. Computed with the same formula as the tables above.
- **Phase 0 passed** (tuner 38.6, input about -70 dBm): sounder 1501/1501 frames, frame v1 PER 0 in all three modes; absolute level 0.9-1.2 dB below the expectation (reference is the Lime level, not an FSU reading at that moment).
- **Listen-before-talk** (part 3, `sounder/lbt.py`): the tool refuses a listening device whose threshold exceeds `--lbt-max-threshold-dbm` (-105 dBm), so the RTL-SDR must run at tuner 49.6 (`--lbt-gain 49.6`).
