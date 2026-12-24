# Task 0014 Tools for the evaluation of the on-air runs

Read `docs/onair-evaluation.md`, `docs/onair-test-procedure.md` and `sim/trace_rc.py`. No radiation in this task; the receiver calibration needs a cabling step by the owner.

## Part 1: HackRF level calibration (`analysis/rx_calibration.py`, cabling by the owner)
Lime TX -> switch RF3 -> Homemade1 -> a known attenuation of at least 50 dB (measure the attenuator and cables with the FSU first) -> HackRF input; CW or the sounder at the operating-point table level, so the power at the HackRF input is known. Sweep the HackRF gain settings used by the recorder (all gain elements as the recorder logs them) and record dBFS versus input power: result `analysis/rx_calibration.json` with dBm-per-dBFS for each gain setting, the usable range (clipping, noise floor, linearity). The recorder metadata gets the calibration reference so that analysis outputs can carry absolute power. Repeat for the RTL-SDR if it is to be used. The calibration is valid for the frequency and gain settings measured; state the uncertainty.

## Part 2: validate the trace-driven prediction on real recordings
`sim/trace_rc.py` was validated on synthetic Rayleigh traces. Validate it on the emulated-fading recordings of task 0011 (the emulator's true gain series is known): compare the trace extracted from the recording with the emulator gain, and the predicted goodput with the closed-loop results of `analysis/link_test.py`. Report the deviation; improve the interpolation (for example for missing frames) if needed. Move the reusable functions into the analysis package if that is cleaner, keeping `sim/trace_rc.py` working.

## Part 3: campaign report (`analysis/onair_report.py`)
Input: list of run directories (sounder v0 and frame v1), the site card CSV, the receiver calibration. Output (`analysis/results/onair_<date>/`): `report.md`, per-site table (SNR statistics, SINR, delay spread, K-factor, fading and Doppler statistics, absolute power and path loss against free space and the excess loss, trace-driven predictions, PER per mode with the prediction), campaign-wide distributions (median and 95th percentile of delay spread, Doppler spread, fade depth) with the proposed update of the ADR 0005 targets, plots, and a list of bridged/missing frames per run. Implement the Rician K-factor and the LCR/AFD comparison with theory. Tests with the synthetic recordings of `analysis/synth.py` / `synth_v1.py` and with the existing loopback and conducted recordings; the report must run without absolute calibration (then omit absolute power).

## Part 4: documents
Update `docs/test-plan.md` and `analysis/README.md`; fill `docs/onair-site-card.csv` in the procedure as a template for the owner (one row per run).

## Acceptance
Calibration file for the HackRF with uncertainty, validation result of the trace method on the emulator recordings, a report generated from existing recordings that follows `docs/onair-evaluation.md`, tests passing.
