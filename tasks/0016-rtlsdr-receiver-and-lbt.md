# Task 0016 RTL-SDR as on-air receiver, listen-before-talk sensitivity

Read `docs/onair-rtlsdr-plan.md`. The HackRF clone has a noise figure of about 27 dB (task 0014 part 1), so the RTL-SDR becomes the receiver for the valley and mobile phases. The owner has not moved the cabling: Lime -> switch RF2 -> FSU cable -> Homemade1 -> 48.5 dB of attenuators -> receiver cable -> HackRF; the HackRF is exchanged for the RTL-SDR at the end of the receiver cable when you ask.

## Part 1: calibration of the RTL-SDR (cabling by the owner)
Warm-up 20 minutes. `analysis/rx_calibration.py --device rtlsdr` (already supports it): all tuner gains, TX gains from low to high with the clip guard, noise per setting; result in `analysis/rx_calibration.json` with the setting key per tuner gain. Report the noise floor and noise figure per gain (dBm in 34 kHz, thermal -128.7 dBm), clip level, linear range and the recommended gain for three situations: short range (strong signal, optionally with a 20 dB pad), valley (weak signal, highest usable gain) and the listen-before-talk. Measure the frequency error and its drift over 30 minutes (Lime CW as reference, one reading per minute) and the sample-clock error; decide the `--ppm` default for the recorder and what the analysis must tolerate.

## Part 2: phase-0 check with the RTL-SDR
Sounder v0 (30 s) and frame v1 bursts at QPSK 1/2 at 7.075 k, 16-QAM 3/4 and 64-QAM 5/6 at 28.3 k through the same chain: header decode rate, CFO (expect about -4.65 kHz with drift; check the carrier search of the 7.075 k preamble copes at the start and during the drift), SINR, PER, absolute level by the calibration. Run the campaign report on it (`analysis.onair_report`) as example.

## Part 3: listen-before-talk with a sensitivity check (`sounder.tx`, `analysis.listen`)
- Report the detection threshold of the listening device (noise floor from its calibration plus the margin in use) and refuse an on-air run when it is worse than a configurable limit (default -105 dBm in 34 kHz, which the RTL-SDR meets and the HackRF does not).
- Add `--lbt-device manual` with `--lbt-manual-confirmed` (typed confirmation of what the operator heard, logged with the time) for the case that no suitable receiver is at the transmitter; the tool still enforces the 60 s listening time between the confirmation and the start.
- Tests with fake devices; no radiation without the owner's go-ahead.

## Part 4: documents
Integrate the plan into `docs/onair-test-procedure.md` (roles of the receivers per phase, the swap, the checklist), `docs/onair-evaluation.md` (receiver table with the measured numbers), `docs/test-plan.md`, and the site card (receiver device and gain setting columns). Laptop readiness: record and analysis run on the laptop with the RTL-SDR (udev rules, kernel driver blacklist), document the steps in `analysis/README.md`.

## Acceptance
RTL-SDR calibration with noise figure, linear range, ppm and drift; phase-0 check passed; listen-before-talk refuses a too insensitive device; documents updated.
