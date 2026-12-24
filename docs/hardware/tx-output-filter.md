# TX output filter for on-air tests (specification and design proposal)

Needed because the Lime's mixer puts copies of the signal at 3 f_LO (-10.7 dBc, 434.8 MHz, 70 cm band) and 5 f_LO (-15.1 dBc, 724.7 MHz) (ADR 0011). No Lime transmission goes to an antenna without it.

## Requirement
- Passband: 144.9-145.0 MHz (design for the full 2 m band 144-146 MHz if easy); insertion loss and ripple not critical at the Lime's power, but the response over the 34 kHz channel must be flat (no problem for any filter of this kind).
- Rejection at 434.8 MHz (3 f_LO), 724.7 MHz (5 f_LO) and about 1010 MHz (7 f_LO), from ETSI EN 301 783 (`docs/regulation/etsi-en-301-783.md`): legal minimum for low-power on-air tests (Lime direct, at most +6 dBm) about 8.3 dB at 434.8 MHz and 3.9 dB at 724.7 MHz; **target at least 30 dB** for the test phase (shared 70 cm band); final 25 W system at least 60 dB total after the PA. Verified on the bench with the FSU and the Lime as stepped CW source (task 0005) before use.
- Impedance 50 ohm, SMA, low-power use (the Lime delivers at most about +10 dBm). A PA stage later needs its own high-power harmonic filter.

## First step
Measure the band-pass filters the owner already has (task 0005), starting with the one called "Homemade1" (the owner expects it to be insufficient, but the low-power requirement is only about 8 dB, so it may be enough for the first tests). Cavity or helical band-pass filters and commercial 2 m low-pass filters are alternatives to building.

## Design proposal if a low-pass filter is built (calculated, ideal lossless components, 0.1 dB Chebyshev, 50 ohm)
Order 7, ripple edge fc = 150 MHz (146 MHz is inside the passband); the ideal attenuation at 434.8 / 724.7 / 1010 MHz is 83 / 115 / 135 dB. Order 5 gives only 52.6 / 75.7 / 90.3 dB ideal, too close to the requirement for a real build.
Shunt capacitor first and last: C1 = 25.1 pF, L2 = 75.5 nH, C3 = 44.5 pF, L4 = 83.5 nH, C5 = 44.5 pF, L6 = 75.5 nH, C7 = 25.1 pF (E-series rounding and the real tolerance of the parts shift the cutoff by a few MHz; trim on the FSU).
Practical notes: C0G/NP0 capacitors with low parasitic inductance, air-core or high-Q inductors, no coupling between coils (spacing or shielded compartments), short ground connections, a shielded enclosure. Expect 50-70 dB at 434.8 MHz in practice. Measure and adjust with the FSU.

## Other prerequisites for the first on-air test
Antenna with known SWR, free channel check (listen first, task 0004 follow-up), callsign in every frame (already), minimum power, receiver (RTL-SDR or HackRF) prepared, offline analysis tested on the cabled loopback.
