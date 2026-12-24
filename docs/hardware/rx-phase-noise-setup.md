# RX phase-noise bench: RTL-SDR reciprocal mixing (task 0033 item 2)

**Measured 2026-10-29** (48 dB chain, no extra attenuator; result in `docs/test-plan.md`, "Task 0033 item 2"): receiver + Lime skirt below about -98 dBc/Hz at 40-80 kHz, a bound set by the dongle's dynamic range, as expected below.

Conducted only (no antenna, no radiation). Tool: `bench/rx_phase_noise.py`. Results: `bench/results/rx_pn_<UTC>/` and the "Task 0033 item 2"
section of `docs/test-plan.md`.

## What the owner connects (step A, Lime as source)
Starting point: the bench as in `docs/hardware/bench-switch-setup.md` (Lime TX -> switch COM; RF1 FSU, RF2 the ~48 dB attenuator chain,
RF3 antenna path, RF4 terminated).
1. **RTL-SDR: take its antenna off.** It must not be connected to any antenna during this test.
2. **Far end of the RF2 chain to the RTL-SDR input.** The chain end currently goes to the HackRF RF input (task 0020) or the Lime RX; move
   it to the RTL-SDR antenna connector (adapter if needed). **Add one extra fixed attenuator of 10 dB directly at the RTL-SDR input**
   for the first run (total about 60 dB with the switch). Do not remove any attenuator of the chain.
3. **RTL-SDR USB into the bench PC** (the PC with the Lime and the switch).
4. Nothing else changes: RF1, RF3 and RF4 stay as they are; the switch is used only in the states `loopback` (RF2) and `term` (RF4).
5. Tell Claude Code: the attenuator values now in the chain (labels), the extra attenuator's value, and where the chain end was before
   (to put it back afterwards).

## Levels and why this is safe
- The RTL-SDR input is damaged above about -10 dBm. The Lime's maximum is about +10 dBm (data sheet; +4 dBm measured at gain 64); through
  the switch (1.3 dB), the chain (48.5 dB, task 0014) and the extra 10 dB the RTL-SDR sees at most about **-50 dBm**, 40 dB below the
  limit; even without the extra attenuator at most -40 dBm.
- The tool starts at the Lime's lowest gain (set first after opening, as always), raises the gain in steps, predicts the input level from the
  operating-point table minus the chain loss, refuses any step predicted above -40 dBm, and stops the ascent at the first point with
  clipped samples (clip fraction above 1e-4).
- Planned input levels: about -110 to -50 dBm with the extra 10 dB in place. The task asked for -80 to -30 dBm; -30 dBm would need about 20 dB
  less attenuation than the chain has. Not needed for this result: reciprocal mixing is a ratio (dBc), and 30-40 dB of carrier range are
  enough to separate a skirt that scales with the carrier from a floor that does not. Removing the extra 10 dB (up to -40 dBm) only after
  the first run, and only if the skirt is still near the floor at the top.

## Frequency plan (144.925 MHz, nothing near the RTL-SDR's DC or the Lime's LO residual)
- Measured channel: 144.925 MHz +-17 kHz. RTL-SDR tuned 75 kHz above (as `analysis/record.py`), 250 kS/s: the channel sits at -75 kHz.
- Carrier from the Lime at 40 / 60 / 80 kHz above the channel centre (-35 / -15 / +5 kHz in the recording). The Lime is tuned 50 kHz above
  the carrier and sends a CW at -50 kHz (`sounder.tx --mode cw --cw-offset -50e3 --conducted --path loopback`), so its LO residual lies
  90-130 kHz from the channel and its I/Q image 140-180 kHz away, both outside the measured 34 kHz.
- Analysis: Welch PSD (Hann, about 30 Hz bins); carrier power within +-300 Hz of the peak; channel power in 34 kHz centred `offset` below the
  measured carrier (the RTL-SDR's ppm error cancels); the same channel with the TX off (switch at term) is the floor. Per point: skirt in
  dBc / 34 kHz and dBc/Hz (flat assumption), floor-corrected, and the slope of the channel power against the carrier power (1 = skirt, 0 =
  floor). RTL-SDR tuner gain: 19.7 and 28 (both below clipping at these levels, task 0016 table), 49.6 only for points below -66 dBm.

## How to read the result
The measured skirt is the sum of the Lime's own phase noise (FSU, task 0031: -101.6 / -100.9 / -105.1 dBc/Hz at 40 / 60 / 80 kHz) and the
RTL-SDR's reciprocal mixing. If the RTL-SDR reading equals the Lime's within about 1 dB, the Lime dominates and the result is an **upper
bound** on the RTL-SDR (its skirt is then at least about 6 dB lower than the Lime's). If it is clearly higher, the difference (power
subtraction) is the RTL-SDR's skirt.

**Expected outcome (stated before the run, from the task 0016 calibration):** the RTL-SDR spans only 45-48 dB from clipping to its own floor in
34 kHz (TUNER 28: floor -106 dBm, clip -54 dBm; TUNER 49.6: -116.5 / -66 dBm), while the Lime's skirt is -56 dBc in 34 kHz. So the skirt
will most likely stay below the dongle's floor at every unclipped level, and the run gives only a bound of about -93 to -95 dBc/Hz on
receiver + source together, set by the dongle's dynamic range. That is still a result: the RTL-SDR's neighbour tolerance is limited by its
8-bit ADC (task 0030) before its LO phase noise, unless the run shows a visible skirt (then the dongle is worse than about -93 dBc/Hz). It
does not measure the -118 to -128 dBc/Hz the final front end needs: that needs a low-phase-noise generator and a receiver with more
dynamic range (or the FSU itself as the receiver, which shows only the source).

## Step B (later, only if step A gives a bound; needs a cabling change, ask first)
A second source with a different skirt: the HackRF clone (TCXO). First its own skirt on the FSU (HackRF TX -> 20 dB attenuator -> FSU, CW,
as `bench/results/tx_spectrum_20261028T220035Z/cw_phase_noise.py`), then HackRF TX -> chain -> RTL-SDR as in step A. If both sources give
the same total, the RTL-SDR dominates; if the totals follow the sources, the RTL-SDR is below both. If both sources are worse than the
receiver, this bench cannot measure it: a low-phase-noise signal generator (better than about -130 dBc/Hz at 40 kHz) would be needed. Nothing
is bought for this task.

## What the bench cannot show
- A real v1 neighbour (burst stream) together with a wanted signal on one Lime: one source only; the neighbour tolerance of the whole receiver
  is then computed as in `sim/acs_sim.py` (digital addition of the measured receiver skirt), not measured.
- The final front end: only the RTL-SDR (R820T-type tuner) is measured; the C++ front end needs its own measurement.

## Afterwards
Owner puts the chain end back where it was (HackRF or Lime RX), removes the extra attenuator, and puts the RTL-SDR antenna back if it is
used in the field.
