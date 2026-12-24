# Task 0004 LimeSDR loopback: TX and RX at the same time on one board

## Goal
The LimeSDR Mini v2 can transmit and receive simultaneously. TX and RX sit on the same board, so a transmitted signal leaks into the receiver without any cable.
Use this to get high-quality recordings of the sounder waveform (12-bit RX, same reference clock for TX and RX) to develop and validate the analysis and the receiver (task 0002) before any over-the-air test.

## Tool (`sounder/loopback.py` or `analysis/`)
- Stream TX (cyclic or continuous sounder/packets waveform from task 0001) and RX (SoapySDR, same device) concurrently in separate threads; write the RX samples as cf32 plus SigMF metadata (RX gain, antenna, frequency, sample rate, TX parameters, UTC start time, device versions).
- RX centre frequency default = TX frequency + offset (default +50 kHz) so the TX LO leakage does not sit at DC of the RX; the offset must be a parameter. Also support deliberately different TX/RX frequencies to inject a known carrier frequency offset (for example +-3 kHz) for receiver tests.
- Same sample rate for RX and TX (226.4 kS/s default) or an integer multiple; record the actual rates.
- Safety: TX gain starts at the lowest setting, RX gain at a low-to-medium setting. Raise TX gain in small steps while watching the RX peak level (dBFS); stop and report if the RX approaches full scale. Check the LimeSDR Mini data sheet for the RX maximum input level before any wired TX-to-RX connection; do not connect TX to RX with a cable without at least 30-40 dB of attenuation. The no-cable on-board coupling is the intended first setup.
- Conducted rules of task 0001 apply (`--conducted`, no antenna); with an antenna fitted it counts as on air (callsign, data segment, listen first).

## Measurements to record (results into `docs/test-plan.md`)
1. Receive only at 144.925 MHz for 60 s with no TX: noise floor, occupancy (also the listen-before-talk check for later on-air tests).
2. Coupling: RX level versus TX gain for CW and for the waveform (is the on-board coupling strong enough, stable, and linear?).
3. Recording quality: RX noise floor, DC spike, TX LO leakage and image position, the effect of RX gain on clipping.
4. Whether the loopback recordings reproduce the sounder frames exactly (counter, callsign CRC) with the task 0001 decoder.

## Use for task 0002
Loopback recordings are the first input of the analysis: expected channel = single tap with delay and constant phase; expected SINR limited by TX/RX hardware only.
Software-injected impairments (sample-clock offset by resampling, additional multipath from `sim/cmp.py`, noise) extend the test cases; hardware cannot create a sample-clock offset between TX and RX here because they share one clock.

## Acceptance
`python -m sounder.loopback ...` (name free to choose) records a run with metadata; README section with the measured coupling and recommended gains; recordings of at least QPSK, 16-QAM and 64-QAM sounder runs stored locally (not committed), metadata and plots committed.
