# Task 0007 Loopback SNR sweep: measured error rates versus SINR

## Goal
The cabled loopback (switch path `loopback`, 30 dB attenuator) gives about 41 dB equalized SINR with no carrier or clock offset, and the SNR can be lowered by reducing the TX gain. Use this to measure the real receiver performance versus SINR for the uncoded frame format v0 and compare it with theory and with the assumptions of the simulations (`sim/`, design study section 6).

## Procedure
- For QPSK, 16-QAM and 64-QAM sounder frames: sweep the TX gain from the level that gives about 40 dB SINR down in 1 dB steps until frames are no longer found, with fixed low RX gain (check RX peak level at each point; the lowest TX gains may need a higher RX gain, keep it constant within one sweep and record it).
- At each point record at least 500 frames (more at the low-error-rate end if time allows). Report per point: equalized SINR and single-tap SINR from the analysis, symbol error rate and bit error rate of the payload (regenerated from the counter), header CRC pass rate, frame detection rate, frames lost.
- Also repeat a few points with a deliberate carrier offset (TX/RX LO difference of +-3 kHz) to confirm the receiver loses nothing, and with software-injected extra noise if a lower SINR is needed beyond the hardware floor.
- Compare: measured SER versus SINR against the theoretical uncoded curves for the three constellations, mark the SINR at which the uncoded SER is 1e-3 and 1e-2, and compare with the thresholds used in the simulations (4-QAM 3.5-8.8 dB, 16-QAM 11-13.3 dB, 64-QAM 21.2 dB for the coded modes of the CMX7364 data sheet).

## Output
CSV and a plot per constellation in `analysis/results/`, summary in `docs/test-plan.md`. Check that the pilot/equalizer settings of the analysis do not hide losses: report the implementation loss in dB against theory.

## Acceptance
A reproducible script (`python3 -m analysis.snr_sweep ...`) and the results with the implementation loss per constellation.
