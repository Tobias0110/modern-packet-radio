# Task 0005 Characterise the 2 m filters with the Lime as stepped source and the FSU, then a conducted spurious sweep

## Goal
Measure insertion loss and rejection of the band-pass / low-pass filters available to the project owner (no datasheets, the FSU has no tracking generator). Required result: rejection at 3 f_LO (434.8 MHz), 5 f_LO (724.7 MHz) and 7 f_LO (1.01 GHz), insertion loss and ripple over 144.9-145.0 MHz, group-delay-relevant flatness over the 34 kHz channel.

## Method
- Lime TX as CW source stepping over the frequency range (tune the TX LO to each test frequency; do not rely on the harmonic copies). FSU as receiver (narrow RBW, marker or trace peak). First a reference sweep with the cable directly (through-connection, same attenuation), then the same sweep through the filter; the difference is the filter response.
- Use the stored TX correction (ADR 0011). Keep the Lime at a gain that keeps the FSU well below overload; use the FSU preamplifier (FSU-B25) for deep rejection measurements and check the FSU's own dynamic range.
- Frequencies: 100 MHz to 1.2 GHz in steps (fine steps around 145 MHz and around each harmonic). Output CSV, plot, a one-page summary per filter in `bench/results/filters/`.

## Rules
Conducted only, owner does the cabling (state clearly which connection is needed before each step). Low power. Never connect a PA.

## Acceptance
Per filter: insertion loss at 144.925 MHz, passband ripple over 144.9-144.95 MHz, rejection at 3/5/7 f_LO with measurement floor stated; conclusion whether the filter meets the 50 dB requirement of ADR 0011.

## Update 2026-10-14
- Start with the owner's filter "Homemade1" (expected to be insufficient; measure it anyway), then any other filter on request.
- Judge each filter against `docs/hardware/tx-output-filter.md`: legal minimum for low-power tests (about 8.3 dB at 434.8 MHz, 3.9 dB at 724.7 MHz), target at least 30 dB, final system at least 60 dB.
- Part 2, conducted spurious sweep in the style of ETSI EN 301 783 clause 5.2.2.1 (see `docs/regulation/etsi-en-301-783.md`): Lime (stored correction) -> chosen filter -> FSU; 150 kHz to 4 GHz, RBW 100 kHz below 1 GHz and 1 MHz above, mean (RMS) power; exclusion band 85 kHz around 144.925 MHz; waveform at the highest rate (64-QAM), at the gain used for on-air tests; plus a sweep in stand-by (TX configured but not transmitting, then TX port disconnected). Report each spur against -13 dBm (transmit) and -57 dBm (stand-by) with the FSU measurement floor and the 4 dB uncertainty of Table 5, and the margin in dB. Note that the Lime's copies are at 3 f_LO and 5 f_LO; also look for DAC images and the carrier.
