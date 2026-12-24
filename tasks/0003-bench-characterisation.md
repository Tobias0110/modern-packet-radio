# Task 0003 Bench characterisation with the R&S FSU26

Status: ready. Analyzer FSU26 (firmware 4.71), working reference script in a reference script (not published), manual-checked command notes in `bench/fsu-scpi-notes.md` (the manual itself is kept locally in `docs/manuals/`, not committed).
Prefer commands from the reference script and the notes; check any other SCPI command in the manual (chapter 6) before use.

## Goal
Automated measurements over LAN (PyVISA, `TCPIP::<ip>::INSTR`, analyzer IP configurable, default 192.168.10.10) of the TX chain at 144-146 MHz, and later the PA/filter chain.

## Method
Primary: read traces with `TRAC? TRACE1` (RMS detector, RBW 1 kHz, enough sweep points and averaging) and compute channel power, 99 % occupied bandwidth and adjacent-channel power
in Python (bin-power integration with the RBW noise-bandwidth correction). Cross-check with the FSU's built-in functions (`CALC:MARK:FUNC:POW:SEL/RES?` for CPOW, ACP and OBW, `SENS:POW:BWID 99PCT`; always in single-sweep mode with `INIT;*WAI`, see the notes).
Frequency error: marker frequency counter (`CALC:MARK:COUN ON`, `CALC:MARK:COUN:FREQ?`, resolution 1-10 Hz) or peak search with a narrow span. FSU reference aging is 1e-7 per year without the OCXO option (about 15-30 Hz at 145 MHz), enough to measure SDR frequency errors.
The FSU-B25 preamplifier can improve spur measurements (`INP:GAIN:STAT ON`, observe overload).

## Measurements
0. Setup only, no stream: with max hold on, configure the radio and observe whether the TX chain emits anything (LO leakage) before streaming starts.
1. Lime at 144.925 MHz: CW output power versus gain setting, harmonics (2nd to 5th) and spurs from 100 MHz to 1 GHz, LO leakage and image at the waveform edges.
2. Frequency error (ppm): Lime CW tone measured with the FSU; HackRF clone as TX tone measured with the FSU; RTL-SDR and HackRF as receivers by recording the Lime CW tone and comparing the apparent offset with the FSU value.
3. Waveform spectrum (from task 0001): channel power in 34 kHz, 99 % occupied bandwidth, adjacent-channel power just outside the 40 kHz allowance, spectral regrowth versus drive for QPSK / 16-QAM / 64-QAM.
4. Later, with the PA and filters: gain, ACPR versus back-off, harmonics. Use calibrated high-power attenuators and never connect a PA output to the analyzer without them.
Output: CSV and plots in `bench/results/`, procedure in `bench/README.md`.

## Setup facts (confirmed by the project owner, 2026-10-13)
- FSU RF input is rated up to 30 dBm (marked at the port) and the analyzer answers on 192.168.10.10 (ping works). The Lime Mini's maximum output is about 10 dBm, so the Lime may be connected directly to the FSU, without an external attenuator.
- Start with a manual RF attenuation of 20 dB (auto attenuation off) and a reference level of +10 dBm, then optimise. Watch the overload status.
- Any PA must never be connected to the FSU without calibrated high-power attenuators.
- Claude Code may run conducted hardware tests (Lime TX to FSU) on its own. It stops and asks before changing the physical connections, before any antenna is used, and before any radiating test.

## Calibration question
The project owner asked Claude Code to settle this by measurement: with the FSU compare LO leakage, image and carrier level with `--no-calibrate` and with the explicit `CALIBRATE_TX`, and also with whatever the driver does on its own. Record results and the conclusion in `docs/test-plan.md` and in the run metadata.

## Safety
Always external attenuators between a radio and the analyzer input; respect the analyzer's maximum input level (see the manual); no antenna connected during bench tests.

## Acceptance
`bench/rs_measure.py` runs the full Lime sweep unattended; results reproducible; README explains the connection setup and every SCPI command used.
