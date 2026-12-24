# Transmit spectrum, neighbour channels and the TX chain (task 0031, 2026-10-29)
Measurements and simulations: `docs/test-plan.md`, section "Task 0031". Band plan and channel plan are a policy matter
(`docs/regulation/band-plan-note.md`); this note is only about what the hardware allows.

## Summary for the owner
**Can a 40 kHz grid work?** Yes, but only between stations whose signals at a receiver differ by less than about 30-50 dB. Today a
neighbour 40 kHz away may be **31 dB (64-QAM 5/6 at 28.3 k) to 49 dB (QPSK 1/2) stronger** than the wanted signal; at 7.08 k 40-54 dB. Moving
the neighbour to 60 or 80 kHz gains only 0-6 dB, because what limits it is flat out to about 60-75 kHz.

**What limits it:** the **phase noise of the Lime's synthesizer**, not the waveform. The FSU shows -54 dBc in the next 34 kHz channel, the
same at -10 and 0 dBm, and a pure carrier shows the same skirt (-101.6 dBc/Hz at 40 kHz). The waveform's own skirt is 10 dB lower (-64 dBc)
and can be lowered by another 37 dB at no cost (a Kaiser window on the pulse filter, ADR 0024 proposed). That changes nothing on the Lime
today, but it removes the waveform as a limit for the final hardware.

**What remains for the hardware:** with a synthesizer about 20-30 dB quieter than the Lime's at 20-80 kHz offset (about -120 to
-130 dBc/Hz), and a PA linear to the same level, the tolerance rises by the same 20-30 dB to about 55-80 dB. Beyond that the receiver
becomes the limit: its own LO phase noise (the same effect on the receive side) and its ADC range (task 0030: a -40 dBm neighbour needs
14 bits).

**In practice:** a 40 kHz grid works for stations that are not near each other (similar path loss to the receiver), and for any station
pair if the stronger one's power is limited (power control, risk register item 17) or co-sited channels are kept further apart. A station
next to the receiver at 40 or 80 kHz offset (60-90 dB stronger) will block it, with today's hardware and with any realistic one. No
filter after the mixer can change that (next section).

## What filtering can and cannot do (item 5)
- **A 2 m band-pass after the PA** removes harmonics and mixer products (Homemade1: 52.7 dB at 3 f_LO), but it is MHz wide: Homemade1 is
  flat to 0.01 dB over the channel and reaches 30 dB only 60 MHz away (205 MHz). At 40 kHz from the carrier it attenuates nothing.
- **A filter that would act at 40 kHz** must pass +-17 kHz and stop from +-23 kHz: a fractional bandwidth of 3e-4 at 145 MHz, i.e. loaded Q
  of several thousand and a steep skirt. At RF this needs crystal-grade resonators; it exists only at an IF (crystal filters at 10.7 or
  21.4 MHz with about 30 kHz width are common in FM radios). Then only the noise generated before that IF filter is removed; the phase
  noise of the last LO and the PA's distortion are added after it. **The skirt must be kept low where it is created:** the last LO
  (synthesizer phase noise), the DAC/upconverter (digital skirt, noise floor) and the PA (linearity).
- **PA linearity and back-off:** the Lime alone shows no spectral regrowth up to +4 dBm (task 0003). A PA adds third-order distortion that
  falls mainly into +-17 to +-51 kHz, i.e. exactly the neighbour channel. With 64-QAM (peak-to-mean 7.3 dB) the PA must be run backed off
  so that its adjacent-channel power stays below the target skirt below. Class-AB PAs at moderate back-off typically reach only -30 to
  -45 dBc for noise-like signals (general experience, not measured here); -60 dBc and better usually needs much more back-off or
  linearisation (predistortion). This is the PA's ACPR requirement; it is open until a PA is chosen (no PA work in this task).

## Requirements for the TX chain
Target: the transmitter's power in the next channel (34 kHz at 40 kHz offset) at least **S dB below its own channel power**; the tolerance at
the receiver is then about S - 5 dB (QPSK 1/2) to S - 23 dB (64-QAM 5/6 at 28.3 k), up to the receiver's own limits.
| part | today (Lime) | for 50 dB tolerance with 64-QAM (S = 73 dB) | for 60 dB (S = 83 dB) |
|---|---|---|---|
| Waveform (digital skirt at 40 kHz, 34 kHz) | -64 dBc (RRC span 16, rectangular) | -101 dBc with Kaiser beta 6 (ADR 0024) | same |
| Synthesizer phase noise, 20-80 kHz offset | -101 to -105 dBc/Hz (measured) | about -118 dBc/Hz or lower | about -128 dBc/Hz or lower |
| DAC / upconverter noise floor (signal-independent) | about -66 dBc at 40 kHz at full drive (measured without signal) | below -78 dBc in 34 kHz | below -88 dBc |
| PA adjacent-channel power (34 kHz at 40 kHz, 64-QAM at the operating power) | no PA | -75 dBc or better | -85 dBc or better |
| Burst edges | not visible (gated = ungated within 0.5 dB) | keep ramp 4 symbols with the Kaiser RRC | same |
| 2 m band-pass | Homemade1 | needed for harmonics (ADR 0011), no help at 40 kHz | same |
HackRF One clone (task 0038, `docs/test-plan.md` section "Task 0038 item 1"): skirt -40 / -38 / -37.5 dBc in 34 kHz at 40 / 60 / 80 kHz
(-85 to -83 dBc/Hz, proportional to the carrier, at every gain), i.e. S = 40 dB: about 18-20 dB worse than the Lime and far from the targets
above; usable as the second test station, not as a TX reference.
Each line must be about 3 dB better than S so that the sum stays at S. The receiver needs the same: its LO phase noise at the same offsets
and the ADC range of `docs/hardware/frontend-dynamic-range.md`.
