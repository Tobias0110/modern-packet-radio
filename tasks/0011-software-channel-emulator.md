# Task 0011 Software channel emulator on the loopback and controller test (after task 0010)

Read ADR 0016 and `sim/ratecontrol.py`.

## Part 1: emulator
In the transmit path (before the Lime) apply a time-varying channel to the baseband waveform: flat Rayleigh fading with Doppler (Jakes sum of sinusoids, fd 0.5, 5, 13.4 Hz selectable, fixed seed for repeatability), optionally followed by the multipath tap profiles ALPINE and STRESS of ADR 0005 (fractional delays by a short interpolation filter), and an attenuation to set the average SNR (TX gain or a digital scale). The same emulator is used in the receiver self-tests. Log the emulated gain time series with each run (needed to compare with the simulation).

## Part 2: validation on the loopback
Measure PER versus average Es/N0 for QPSK 1/2, 16-QAM 3/4 and 64-QAM 5/6 (250-byte codewords) at fd 0.5, 5 and 13.4 Hz and compare with `sim/fading_*.json` (10 % points within 1.5 dB expected, quasi-static: about +9-10 dB above the AWGN thresholds).

## Part 3: closed-loop controller
Implement the OLLA controller of ADR 0016 with the ACK reports of frame v1 and run it over the emulated fading at several average SNRs and burst sizes; compare goodput and codeword PER with `sim/README_fading.md` (tolerance about 20 %). Report the real overhead per exchange (header, ACK, turnarounds, switching) against the 45 ms assumed.

## Acceptance
Emulator with tests, PER comparison table, controller goodput comparison, results in `docs/test-plan.md`, ADR 0016 status updated.
