# Two-station bench with a resistive combiner (owner, 2026-10-30; for task 0038 items 2-3)

## Cabling
| Combiner port | Connected to |
|---|---|
| 1 | HackRF TRX (RF port) |
| 2 | LimeSDR TX -> 30 dB attenuator |
| 3 | LimeSDR RX <- 30 dB attenuator |

The combiner is a **true 3-port resistive splitter** (owner's correction: a calculator that counted outputs gave 9.5 dB). A matched 3-port resistive
splitter (3 x 16.7 ohm star) loses **6.0 dB between any two ports**; 9.5 dB would need a 4-port star with a terminated fourth port.

## Nominal losses (to be replaced by measured values)
| Path | Loss | Remark |
|---|---|---|
| HackRF -> Lime RX | 6 + 30 = 36 dB | HackRF at -10 dBm gives about -46 dBm at the Lime RX |
| Lime TX -> HackRF | 30 + 6 = 36 dB | Lime at 0 dBm gives -36 dBm at the HackRF input (limit -5 dBm) |
| Lime TX -> Lime RX (loopback) | 30 + 6 + 30 = 66 dB | the Lime always hears itself through this path |

The switch paths of `bench-switch-setup.md` (FSU, antenna) are not part of this cabling; the Lime TX must not be on the switch while the combiner is used
(state which cable goes where in the run log).

## Calibration (first step of item 2, FSU, ask the owner for every cable change)
1. Measure with the FSU (or Lime TX CW and Lime RX level, the FSU for the absolute value) the three paths at 144.88 MHz and store them in a small JSON
   file next to the bench setup (path loss in dB with the date). Every later level statement uses these numbers, not the nominal ones.
2. Unused-port rule: no port of the combiner is left open; a port that is moved for a measurement gets a 50 ohm load.
3. Stand-by output of the HackRF (not measurable behind 38 dB): ask the owner for "HackRF -> pad of 10 dB or less -> FSU", measure, and ask again to restore
   the combiner cabling. Never connect the HackRF to the FSU without the pad.

## What this setup cannot do, and how to cope
- **Low SNR:** with 36 dB (HackRF to Lime RX) the SNR at the receiver is above 60 dB, so the ladder thresholds are never reached by cabling alone. The
  owner has no step attenuator. Use the Lime TX gain and the digital level (note the DAC resolution and the Lime spurious floor at low gain), and add
  white noise digitally to the receive stream in the test software (known variance, stated in the log). Do not hunt for SNR by detuning.
- **Dropout emulation:** a software step on the received stream (gain step, as in task 0033) instead of an attenuator switch.
- **Collisions between stations** are a different topic: task 0042 (virtual multi-station channel).

## Proposal (Claude Code, 2026-10-30): calibration sequence, SNR range and dropouts without a step attenuator
Status: proposal, every cable change below is asked for separately. Pads: A = the 30 dB on the Lime TX side, B = the 30 dB on the Lime RX side.

| Step | Cabling (owner) | Measured | Safety |
|---|---|---|---|
| C1 | HackRF -> pad of 10 dB or less -> FSU (replaces the 38 dB pad) | HackRF stand-by output (limits -57 / -47 dBm), HackRF reference level at a few VGA settings (also calibrates the 38 dB pad against the item-1 readings) | HackRF max +8.4 dBm, FSU sees at most -1.6 dBm; VGA <= 20 / AMP off, 20 dB FSU attenuation first |
| C2 | combiner: 1 = HackRF, 3 -> pad B -> FSU, 2 -> pad A -> 50 ohm load | HackRF -> Lime RX path (6 + B) | -10 dBm out gives about -46 dBm at the FSU |
| C3 | as C2, but pad A end -> FSU and pad B end -> 50 ohm load | port 1 -> port 2 path (6 + A) = Lime TX -> HackRF (passive, reciprocal) | as C2 |
| C4 | final: pad A end -> Lime TX (taken off the switch), pad B end -> Lime RX | loopback with the Lime itself (TX CW, RX level) as a cross-check of A + 6 + B; Lime and HackRF RX noise floors in 34 kHz at the gains used (nothing transmitting) | the switch paths are physically unusable while the Lime TX is on the combiner |

The results go into `bench/combiner_paths.json` (path, loss in dB, date, method); later level statements use those numbers.

**SNR range.** The receiver noise is fixed, so the SNR is set at the transmitter and in software:
1. Analog, coarse: the transmit gain. HackRF VGA in 1 dB steps (about 0.9 dB per step, item 1): from -10 dBm down to about -60 dBm with the ladder (VGA 0, AMP off), i.e. -46 to -96 dBm at the Lime RX. The Lime gain covers the other direction. The SNR of each setting comes from the measured path loss and the measured RX floor (C4), not from nominal values.
2. Digital level, fine: only down to about 20 dB below the operating level. The HackRF DAC has 8 bits: about 50 dB of quantisation SNR over 2.94 MHz, about 69 dB below full scale in 34 kHz, so at -32 dBFS about 37 dB in channel. For the Lime, note the spurious floor at low gain.
3. Digital noise, exact: white noise of known variance added to the received stream at 226.4 kS/s before the receiver (logged per burst). This is the main tool for the threshold region (-5 to +25 dB). Keep the analog SNR at least 15 dB above the target, so the receiver's own noise adds at most 0.14 dB. The effective SNR is computed from both noise powers.

Limits: the highest SNR is set by the transmitter EVM (HackRF phase noise and 8-bit DAC, Lime at low gain), to be measured as the MER at the highest level. The digital noise does not test the receiver's gain distribution or AGC. The HackRF stand-by leakage (C1) sets the floor that an idle HackRF puts into the Lime RX. The Lime hears itself through 66 dB, which does not matter in half duplex but does matter for listen-before-talk tests.

**Dropouts.**
1. Software: a gain profile applied to the received stream before the digital noise is added, so the SNR falls as in a real fade (steps and ramps as in task 0033, 2-10 s, depth up to 30 dB or a full blank).
2. Real, between bursts: a transmit-gain step on the HackRF (VGA setGain, a few ms) or on the Lime, from a schedule in the test tool.

Limits: neither changes the channel within a burst unless the software profile is used, and neither exercises the receiver front end's recovery.

**Turn-around (item 2, API level, 2026-10-30):** HackRF RX -> TX 4.2 ms, TX -> RX 69.6 ms, of which 66 ms pass before the first receive samples. This is consistent with one 256 kB USB transfer filling at 2.0376 MS/s (not yet verified against the driver's buffer size). Next: smaller transfer buffers (SoapyHackRF stream arguments) or a higher device rate, then measure the RF-level timing in C4 with the Lime as the other station.

## Measured (2026-10-31): the resistive splitter is replaced by the owner's homemade Wilkinson splitter (2 m)
The resistive splitter has a damaged SMA centre pin (no contact). Its C2/C3 values are void (`retired` in `bench/combiner_paths.json`).
The owner's homemade Wilkinson splitter (2 m band; common port unmarked, outputs 1 and 2) is used in its place, with a different layout:

| Port | Connected to (final, C4) |
|---|---|
| common | HackRF TRX |
| output 1 | pad A (30 dB) -> Lime TX |
| output 2 | pad B (30 dB) -> Lime RX |

Measured with the HackRF CW (VGA 20, -34.45 dBm at the port) and the FSU (`bench/hackrf_c1.py --steps path`, results `bench/results/wilkinson_w*_20261031/`):

| Path | Loss at 144.935 MHz | 144.0-146.0 MHz | Method |
|---|---|---|---|
| splitter common -> output 1 alone | 2.5 dB | 2.4-2.6 | W1 without pads |
| HackRF <-> Lime TX (common -> output 1 -> pad A) | **32.7 dB** | 32.6-32.8 | W1 |
| HackRF <-> Lime RX (common -> output 2 -> pad B) | **32.8 dB** | 32.7-32.9 | W2 |
| isolation output 1 -> output 2 | 25.4 dB | 24.7-26.8 | W3 minus pad B |
| Lime TX -> Lime RX (loopback) | **85.9 dB** (computed) | 85.2-87.3 | W3 + pad A; cross-check in C4 |

Absolute uncertainty is about 0.5 dB (the C1 pad is nominal 10 dB). Relative values hold to 0.1 dB.
With the HackRF at -10 dBm, about -43 dBm reaches each Lime port. With the Lime TX at 0 dBm, -33 dBm reaches the HackRF (limit -5 dBm) and -86 dBm reaches its own RX.
Compared with the resistive plan (36 / 36 / 66 dB), the Lime hears itself 20 dB less. This helps listen-before-talk tests, but the C4 loopback is a weak cross-check.

## C4 on the final cabling (2026-10-31, `bench/combiner_c4.py`, `bench/results/combiner_c4_20261031/`)
Receiver calibration (dBm = dBFS + k), measured with a known CW through the measured paths (HackRF VGA 0: -54.85 dBm -> -87.7 dBm at the Lime RX;
Lime TX gain 20: -40.7 dBm from `bench/operating_point.json` -> -73.4 dBm at the HackRF). Noise in 34 kHz at the signal frequency, nothing transmitting:

| Receiver, gain | k | floor in 34 kHz | remark |
|---|---|---|---|
| Lime RX 30 (sounder.loopback default) | -31.9 dB | -108.9 dBm | |
| Lime RX 50 | -51.4 dB | -120.9 dBm | noise figure about 8 dB (kTB -128.7 dBm) |
| HackRF LNA/VGA 16/16, AMP off | -19.3 dB | -84.2 dBm | limited by the 8-bit converter |
| HackRF 32/20 | -35.5 dB | -99.7 dBm | |
| HackRF 40/30 | -53.2 dB | -105.8 dBm | best without AMP (noise figure about 23 dB) |
| HackRF 40/40 | -60.0 dB | -103.4 dBm | peak at full scale (DC spike): too much gain |

**SNR budget without digital noise** (34 kHz; ladder at -12 dBFS RMS):

| Direction | Transmitter | Level at receiver | SNR |
|---|---|---|---|
| HackRF -> Lime RX 50 | -10 dBm | -42.8 dBm | 78 dB |
| HackRF -> Lime RX 50 | lowest (VGA 0) | about -93 dBm | 28 dB (16 dB at RX gain 30) |
| Lime -> HackRF 40/30 | -10 dBm | -42.7 dBm | 63 dB |
| Lime -> HackRF 40/30 | lowest (gain 0) | -91.5 dBm | 14 dB |

The transmit gain therefore covers the SNR down to about 15-28 dB. Below that, digital noise is added on the receive stream, as proposed.
Above about 35-40 dB, the transmitters' own quality (EVM) is expected to set the limit; this is not measured yet.

**Lime loopback:** 66.2 / 66.3 dB at RX gains 30 / 50, against 85.9 dB computed for the Wilkinson path. The Lime hears itself mainly through coupling on its own board (its TX and RX are on one chip; `sounder.loopback` uses this coupling as its "on-board" mode), so the loopback cannot check the external path. For half duplex this does not matter. For listen-before-talk tests, the Lime's own residual transmission reaches its RX at about -66 dB, not -86 dB.
