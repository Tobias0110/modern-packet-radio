# 0001 Single-carrier QAM only (FSK and OFDM deferred)
Status: accepted, 2026-10-12

## Context
Candidates were 2GFSK (chip modems), OFDM (CC1407P, software) and single-carrier QAM. Bandwidth limits: 40 kHz (2 m), 1 MHz (70 cm).
No chip runs OFDM in 40 kHz (narrowest mode about 146 kHz occupied). Simulation (design study, section 6) shows QAM about 2.4x faster
than a 2GFSK chip modem from about 20 dB peak SNR; QAM with a short trained equalizer matches OFDM below about 25 dB peak SNR once
real peak-to-mean ratios (5.2-7.3 dB) are used.

## Decision
Implement single-carrier QAM (RRC roll-off 0.2, 4/16/64-QAM, 32-QAM dropped) with automatic modulation and coding selection.
FSK and OFDM are out of scope for now. OFDM remains a candidate for a later 70 cm high-speed mode.

## Consequences
Linear PA with linearisation or back-off needed (average about 5 W from 25 W PEP). Receiver needs synchronisation, pilots and a short equalizer.
