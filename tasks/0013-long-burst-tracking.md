# Task 0013 Long bursts under fast fading: find the error floor

## Problem (task 0011 part 3, `docs/test-plan.md`)
With the emulated channel at 13.4 Hz the closed-loop goodput of 2 kB bursts reaches only 25-40 % of the simulation (`sim/ratecontrol.py`): the codeword PER stays at 0.24-0.39 although the OLLA margin rises, and later codewords of a long burst are lost. 512-byte bursts and 2 kB bursts at 5 Hz agree with the simulation within 20 %. The simulation assumes a perfectly tracked receiver (pilot interpolation with a calibration offset of about 1 dB), so either the receiver's tracking over 100-200 ms bursts has an error floor, or the emulator does something the simulation does not.

## Method
1. Statistics: failure rate per codeword index and against the pilot-derived SINR of that codeword, at fd 13.4 and 5 Hz, for 2 kB bursts in a mode that is safe in AWGN (for example 16-QAM 1/2 at 28.3 k at 30 dB). A tracking problem shows as failures at good SINR that grow with the codeword index.
2. Oracle test: demodulate the same emulated bursts with the true gain series of the emulator (known, it is a fixed-seed generator) instead of the pilot estimate. If the PER then returns to the simulated value the culprit is the tracking; if not, look at the equalizer, timing or the emulator.
3. Compare the receiver's channel estimate with the true gain over time (mean square error versus time in the burst, fd 5 and 13.4 Hz), and the noise-variance estimate used for the LLR scaling per codeword.
4. Run the simulation receiver of `sim/fading_coded.py` (noisy pilots smoothed over W pilots, linear interpolation, CSI-weighted LLRs) on recordings of the same emulated channel for reference.
5. Candidate fixes to try in this order: pilot window adapted to the Doppler over the whole burst (not only at the start), re-estimation of the equalizer or of a common gain per codeword, decision-directed refinement per codeword, per-codeword noise estimate from the pilots.

## Acceptance
Either the closed-loop goodput of 2 kB bursts at 13.4 Hz is within 20 % of the simulation at 25 and 30 dB (codeword PER at the OLLA equilibrium of about 10 %), or the cause is documented together with a justified burst-length cap for fast fading, written into ADR 0016. Results in `docs/test-plan.md`.
