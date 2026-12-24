# Test plan (2 m first)

Equipment: LimeSDR Mini v2 (TX), generic RTL-SDR (RX, about 20 ppm) and HackRF clone with TCXO (RX / second station), R&S FSU26 analyzer on LAN, broadband PA, band-pass filters, laptop(s); GPS logger not yet available.
All on-air transmissions: callsign OE3TEC in every frame (ADR 0008), test frequency 144.925 MHz, listen before transmitting, occupied bandwidth within 40 kHz, lowest power that works.

## Stage 0 Bench (no antenna, attenuators)
0.1 LimeSDR Mini v2 at 144-146 MHz: output power vs gain setting, 2nd/3rd harmonic, LO leakage, image, frequency error (ppm), with and without external 10 MHz reference.
0.2 Waveform spectrum: 99 % occupied bandwidth, adjacent-channel power at +-(20 to 40 kHz), spectral mask against the 40 kHz limit; spectral regrowth vs drive level.
0.3 PA + band-pass filter: gain, ACPR vs back-off with 4-QAM/16-QAM/64-QAM waveform (peak-to-mean 5.2-7.3 dB), harmonic filtering.
0.4 Receivers (RTL-SDR, HackRF): frequency offset (ppm) against the Lime/FSU, sample-clock accuracy, noise floor, gain settings vs clipping, linearity (8-bit ADCs). Decide which receiver is used for sounding; the TCXO HackRF probably simplifies the analysis.
0.5 Loopback on one board (task 0004): Lime TX and RX at the same time, on-board coupling, no cable; check that the analysis chain recovers a known waveform, CFO estimate (inject by TX/RX frequency offset), channel estimate = single tap.
0.6 Short-range on-air check with RTL-SDR and HackRF as receivers (callsign, listen first, minimum power).

## Stage 1 Valley channel sounding (one-way)
Continuous known waveform (same pulse shaping and symbol rate as the modem, PRBS payload with preamble and pilots, periodic ID frame).
Record RX I/Q (SigMF) with timestamps and GPS/speed log.
Runs: stationary positions first (line of sight and non-line-of-sight, at least 3 valley sites, several minutes each). Moving runs at known speeds (30-100 km/h where safe and legal) follow once a GPS logger is available.
Metrics (per frame and per run): channel taps at T/2, RMS delay spread at 34 kHz resolution, SINR with/without 15-tap equalizer, fade depth distribution (CDF), level-crossing rate and fade duration, Doppler spectrum, frequency offset drift.
Optional: wide probe (500 kHz - 1 MHz) on 70 cm at the same sites for about 1-2 us delay resolution (check band plan, allowed bandwidth 1 MHz).

## Stage 2 Offline receiver and PER per mode
Transmit packets of the candidate modes (4/16/64-QAM, code rates, symbol rates) with known payloads and CRC; build the receiver offline on the recordings.
Output: PER vs RSSI/SNR per mode, measured thresholds, pilot density choice, CFO acquisition range.

## Stage 3 Two-way link
Second TX-capable radio (second LimeSDR, or Pluto after verification). Announce/data/ACK protocol, rate controller, CSMA with energy detection.

## Software stack notes (to verify during task 0001)
- SoapySDR finds the Lime (driver `lime`) on Ubuntu 24.04; use the SoapySDR Python API first.
- Checked 2026-10-13 (read-only, no stream started): python3-soapysdr 0.8.1 (API 0.8.0), LimeSuite 23.11.0, Python 3.12.3, NumPy 1.26.4,
  SciPy 1.11.4, pytest 7.4.4. Lime: LMS7002M, firmware 10, gateware 2.6, hardware v7, 40 MHz reference clock. TX channel 0 reports
  sample rates 100 kHz - 4.5 MHz (so 8 x 28.3 ksym/s = 226.4 kS/s runs without upsampling), antennas NONE / BAND1 / BAND2 / Auto,
  gain elements PAD 0-52 dB and IAMP -12..+12 dB, clock sources internal / external, sensor `lo_locked`, IQ balance yes, DC offset mode no.

- RTL-SDR through pyrtlsdr or SoapySDR; HackRF through SoapySDR (record at 2 MS/s or more and decimate). Record raw cu8 and convert to cf32; store metadata as SigMF.
- Analyzer through PyVISA (SCPI over LAN, pyvisa 1.11.3 with pyvisa-py); automation in `bench/` (task 0003), see `bench/README.md`.

## Bench results, LimeSDR Mini v2 TX at 144.925 MHz (task 0003, 2026-10-13)
Conducted: Lime TX directly into the FSU26 (20 dB RF attenuation, +10 dBm reference level), both on internal references, 226.4 kS/s,
CW at fc + 10 kHz and -12 dBFS unless stated. Reference run: `bench/results/20261013T210636Z/` (results.json, CSV, plots; one unattended
`python3 -m bench.rs_measure`); the first calibration comparison is in `bench/results/20261013T202140Z/`, repeatability of CALIBRATE_TX in
`bench/results/calibration_repeat_hold.json`. Commands in `bench/README.md`.

- **TX path:** the driver selects `BAND2` at 145 MHz (`Auto`). Analog TX LPF set by the driver to 5 MHz. BAND1 / BAND2 comparison not done yet.
- **Gain:** overall gain -12..64 dB is split into PAD 0-52 dB and then IAMP 0..+12 dB; settings below 0 read back as -6 dB (IAMP) and give
  the same output. Output versus gain is linear (1 dB/dB) from 0 to 64: about -57 dBm at gain 0, -18 dBm at 40, -6 dBm at 52, +6 dBm at 64
  (CW at -12 dBFS, so about +18 dBm would be full-scale equivalent; compression not reached at 64).
- **Configured but not streaming, the TX chain emits the LO** (-50 to -64 dBm at the lowest gain, -16.5 dBm at gain 30, -18 dBm at gain 40),
  and it keeps doing so while the device object lives. Opening the device without tuning TX emits nothing. Antenna `NONE` silences it;
  `sounder.lime.LimeTx.close()` now sets lowest gain + `NONE`. Process exit also stops it.
- **Calibration question, settled by measurement:**
  - Off (stream argument `skipCal=true`, nothing else): LO leakage -12.6 dBc, image -42 dBc, constant over gain. Stable but a strong carrier in the channel.
  - Driver alone (default SoapyLMS7 behaviour): the driver runs a TX DC/IQ calibration at **every stream activation**
    (`skipCal` is a stream argument, not a device argument). It fails below gain 32 (`MCU error 5, loopback signal weak`) and leaves
    -12.6 dBc; above 32 the result scatters from -6 to -48 dBc between activations.
  - Explicit `CALIBRATE_TX` (2.5 MHz) at the operating gain: same failure below 32 and same scatter.
  - Explicit `CALIBRATE_TX` once at gain 40, then the operating gain, `skipCal` on streams: LO -35 to -44 dBc and image -46 to -57 dBc for
    gains 0-52, kept across later streams. Repeating it at gain 40 gives LO -38 to -54 dBc (8 runs). It works only on BAND2, not with
    antenna `NONE` (`MCU error 7`), and **emits for about 0.4 s** (about -18 dBm at the carrier at gain 40).
  - Stored DC correction (new default `--calibration stored`): the TX DC offset register (`setDCOffset`) nulled against the FSU
    (`bench/rs_measure.py --steps dcnull`) at gain 40 is valid for all PAD-only gains (0-52) and needs separate values at 56/60/64 (IAMP).
    LO -39 to -60 dBc at gains 0-64, repeatable across device sessions and retuning, no calibration emission. The image is not corrected
    in this mode (-41 dBc); an IQ-balance null in the same way is possible if needed (`setIQBalance` is supported).
  - Conclusion: use `stored` (default in `sounder.tx`/`sounder.loopback`); re-run `dcnull` after board, frequency or software changes.
    Calibration mode and result string are written into every run's metadata (`calibration_mode`, `calibration`, `dc_offset`).
- **Frequency error:** -169.5 / -174.9 Hz at 144.935 MHz in two runs = **-1.17 / -1.21 ppm** (5 counts each, spread below 1 Hz) against the
  FSU (aging 1e-7/year, calibrated 2023-10).
  The PLL's own rounding is -0.52 Hz (reported by the driver).
- **Waveform (stored correction, -12 dBFS RMS):** 99 % OBW 30.2-30.5 kHz (FSU OBW function 30.2-30.4 kHz) for QPSK/16/64-QAM at every
  gain, inside 34 kHz and the 40 kHz allowance. Channel power -19.9 / -7.9 / +0.4 / +4.1 dBm at gain 40 / 52 / 60 / 64.
  ACP (20 kHz windows): 20-40 kHz -51 to -54 dBc, 40-60 kHz -55 to -57 dBc, the same at all four gains and all constellations; the analyzer
  floor in the same width is -58 to -62 dBc. No spectral regrowth with drive up to +4 dBm: the adjacent level is a flat pedestal about 53 dB
  below the in-band density out to about +-75 kHz that scales with the signal (digital / DAC noise of the TX path, not compression).
- **Spurious / LO harmonics (gain 40, CW):** true harmonics of the tone are below -70 dBc, but the mixer's odd LO harmonics carry
  replicas of the signal: **3 f_LO - f_bb at -10.7 dBc (434.765 MHz, 70 cm band) and 5 f_LO + f_bb at -15.1 dBc (724.68 MHz)**;
  even orders -54.5 (2nd), -59.6 (4th), -68.5 dBc (6th). Same in two runs. **The Lime output must not go to an antenna without a 2 m low-pass/band-pass filter** (at least about
  50 dB at 435 MHz); the band-pass filters still need datasheets or a measurement with the FSU.
- Overview 100 MHz - 1 GHz (RBW 100 kHz) shows nothing else above the -53 dBc overview floor; DAC images at the low sample rate were not seen.

Still open: BAND1 versus BAND2, external reference input (`--clock-source external`), IQ-balance correction, PA + filter chain (needs datasheets).

## Loopback results, LimeSDR Mini v2 TX + RX on one board (task 0004, 2026-10-13)
Setup: TX port into the FSU (as for task 0003), RX port as found (nothing connected by Claude Code), no cable between TX and RX.
Tools: `python3 -m sounder.loopback`, `python3 -m sounder.rxcheck` (`sounder/README.md`). Recordings in `recordings/` (not committed),
metadata of the reference runs and the coupling sweep in `bench/results/loopback_*`.

1. **Receive only, 60 s at 144.925 MHz** (RX at +50 kHz, LNAW, gain 30): channel power in 34 kHz median -77.0, maximum -76.8 dBFS, equal to the
   noise in 34 kHz (-77.0 dBFS); no activity, no overflows, DC spike -69.6 dBFS. With no antenna on the RX port this is a noise reference,
   not yet a listen-before-talk check; that needs an antenna (owner's decision).
2. **Coupling** (RX gain 50): linear, 1 dB/dB from TX gain 28 to 64; stable within 0.55 dB; weak: +6 dBm TX (gain 64) gives -47.9 dBFS,
   i.e. about 23.5 dB SNR in 34 kHz at most. RX gain 61 adds about 1 dB of SNR (RX noise rises with gain).
3. **Recording quality:** RX noise -77 / -71.4 / -61.6 dBFS in 34 kHz at RX gain 30 / 50 / 61, DC spike about -69 dBFS (kept out of the channel
   by the +50 kHz offset), start-up transient in the first 0.25 s (discarded). The TX LO leakage reaches the RX on the board at the channel
   centre with a level that changes per session (-2 to -40 dB relative to the signal) although it is nulled at the TX port; receivers must
   estimate a constant offset per frame (done in `rxcheck`).
4. **Frames reproduced:** QPSK, 16-QAM and 64-QAM sounder runs of 10 s: 499-500 frames each, every header CRC OK, callsign OE3TEC,
   consecutive counters, symbol SNR 19.6-23 dB, residual carrier offset below 0.5 Hz; injected offsets of +100 / -150 Hz recovered within 0.6 Hz.

Software findings on the way (fixed): the driver's default TX buffer held 18.7 s of samples, so runs ended early and cut frames
(now 0.25 s and drained before close); RX and TX streams have to be set up before either is activated.
For recordings with more than about 23 dB SNR a TX-to-RX cable with 30-40 dB or more attenuation is needed (cabling change, owner).

## Bench RF switch and cabled loopback (task 0006, 2026-10-14)
Setup per `docs/hardware/bench-switch-setup.md` (ZSWA4-63DR+ SP4T, USB-RLY08B; RF1 loopback via 30 dB to the Lime RX, RF2 FSU, RF4
terminated). Control: `bench/switch.py` (`python3 -m bench.switch --state`), integrated into `bench.rs_measure` (selects `fsu`, readings
corrected for the switch loss with the FSU reference-level offset), `sounder.loopback` (selects `loopback`; `term` for RX-only) and
`sounder.tx --path`. Every run returns the switch to `term`; path, attenuator and loss are in the metadata.

1. Relay board: module 8, software 3; read-back works; relay 1 = bit 0 = V1, relay 2 = bit 1 = V2 confirmed at RF level (CW appears at the FSU
   only with `fsu`, at the Lime RX only with `loopback`); 80 of 80 `term`/`fsu` -> `loopback` transitions settled within 70 ms.
2. Insertion loss of the `fsu` path against the direct cable of the 2026-10-13 reference run: **1.32 dB at 145 MHz, 1.51 dB at 434.8 MHz,
   2.59 dB at 724.7 MHz** (includes any cable difference; `bench/results/switch_insertion_loss_20261014.json`, stored in `bench/switch.py`).
3. Isolation at 144.925 MHz (`bench/results/switch_isolation_20261014.json`): with `loopback` selected the FSU sees -96 dBm against -19.2 dBm
   through `fsu` (at least 77 dB, FSU floor); with `fsu` selected the Lime RX sees -79 dBFS against -25.4 dBFS through `loopback` (at least
   54 dB, limited by the Lime's on-board coupling, which gives the same -79 dBFS with `term`).
4. Loopback level budget (`bench/results/loopback_cabled_20261014/level_budget.csv`; Lime Mini v2 RX absolute maximum +10 dBm per the vendor
   documentation; the worst case here is about -25 dBm): RX level rises 1 dB/dB with TX and RX gain. Examples (RX peak / channel power /
   noise in 34 kHz, dBFS): TX 40 + RX 20: -18.5 / -25.9 / -76.1 (about 50 dB SNR); TX 64 + RX 0: -13.6 / -20.8 / -75.0; TX 56 + RX 20 and
   TX 64 + RX 10 reach -3 to -4 dBFS peak (stop rule -6 dBFS). Above about -30 dBFS channel power the noise estimate next to the channel
   rises with the signal (the transmitter's own pedestal). **Recommended: TX gain 40, RX gain 20.**
5. Decode at TX 40 / RX 20 (10 s each): QPSK, 16-QAM, 64-QAM 500/500 frames, all header CRCs OK, consecutive counters; `sounder.rxcheck`
   SNR about 30 dB (its single-tap limit), task 0002 analysis: SNR 46 dB, SINR single-tap 29.7-30.4 dB, 15-tap equalizer 40.8-41.6 dB
   (on-board coupling: 19.5-23.6 dB).
6. Task 0003 numbers through the switch, corrected for its loss (`bench/results/20261014T205521Z`): output power within 0.1-0.25 dB of the
   direct connection at gains 0-64, LO/image uncorrected (`off`) unchanged (-12.6 / -42 dBc), LO harmonics unchanged (3 f_LO -10.7 dBc,
   5 f_LO -15.1 dBc), frequency error -1.14 ppm. The stored DC correction had drifted (LO -43 to -49 dBc instead of -53 to -59); after
   `dcnull` through the switch (`bench/results/20261014T205827Z`) LO is -43 to -60 dBc again at gains 8-64. **Re-run `dcnull` once per bench day.**

Software findings (fixed): `LimeTx.configure()` did not select the TX port, so a second radio session in the same process could inherit
`NONE` from the previous `close()` and stay silent (this looked like a switch fault at first). The configure step now always selects the port.

## Analysis on the loopback recordings (task 0002, 2026-10-14)
`python3 -m analysis.analyze <recording>.cf32` (`analysis/README.md`). Self-test on synthetic ALPINE / STRESS recordings with +-5 kHz CFO
and +-50 ppm SFO at 250 kS/s: run-level RMS delay spread 5.4-5.7 us (true 5.72) and 13.9-16.1 us (true 14.24), CFO error below 1 Hz,
SFO within a few ppm. Results per recording in `analysis/results/<recording>/` (summary.json, frames.csv, plots):

| Recording | Frames / CRC OK | SNR (dB) | SINR 1-tap / 15-tap (dB) | RMS delay (us) | CFO (Hz) | SFO (ppm) |
|---|---|---|---|---|---|---|
| on-board QPSK / 16 / 64-QAM (2026-10-13) | 499-500 / all | 21.1-22.3 | 19.5-23.0 / 19.5-23.6 | 0-0.2 | -0.38 to 0.04 | below 0.004 |
| cabled QPSK / 16 / 64-QAM (2026-10-14) | 500 / 500 | 46.0-46.3 | 29.7-30.4 / 40.8-41.6 | 0-0.2 | 0.06-0.08 | below 0.001 |

As expected for a loopback: single path, no carrier or clock offset beyond the PLL rounding, SINR set by the hardware. The single-tap SINR
saturates near 30 dB (likely the 1/8-symbol sampling grid, the truncated RRC and the analog filters; not yet separated); the
equalizer removes that.

## Loopback SNR sweep: error rates versus SINR (task 0007, 2026-10-15)
`python3 -m analysis.snr_sweep` (cabled loopback, switch path `loopback`, RX gain 20, 11 s = 550 frames per point; results in
`analysis/results/snr_sweep_20261015T175125Z/`: points.csv with 290 points, summary.json, `ser_<modulation>.png`). The Lime PAD moves in 2 dB
steps below gain 42 (odd gains read back one higher; gains 0 and 2 give the same level), so 1 dB steps come from the digital TX level:
-12 / -13 dBFS at every even gain from 40 to 0, then the level down to -30 dBFS at gain 0. Reference Es/N0 per point: the same 15-tap T/2
equalizer trained on every whole frame (no training loss, sampling-phase ISI removed; checked on synthetic flat-channel recordings to
within 0.1 dB of the true Es/N0 from 7.8 to 22.8 dB). The in-band SNR of the channel estimate is not used because the Lime RX noise is
not white over the sample band (it reads 3-4 dB low). Hardware range: Es/N0 43 dB down to -3 dB. Below 0 dB Es/N0 the sweep stops; the
preamble detector still finds every frame there.

| | QPSK | 16-QAM | 64-QAM |
|---|---|---|---|
| Theory, uncoded, Es/N0 for SER 1e-2 / 1e-3 (dB) | 8.22 / 10.35 | 15.66 / 17.63 | 22.05 / 23.97 |
| Implementation loss, 15-tap equalizer (64-symbol training), SER 1e-2 / 1e-3 (dB) | 0.65 / 0.55 | 0.83 / 0.70 | 1.04 / 1.11 |
| Implementation loss, single tap (dB) | 0.08 / 0.00 | 0.15 / 0.14 | 0.57 / 0.83 |
| Same with software noise on the strongest recording, 15-tap (dB) | 0.65 / 0.71 | 0.89 / 0.92 | 1.03 / 0.97 |
| SER versus the equalizer's own SINR, deviation from theory (dB) | 0.01 / -0.06 | -0.02 / -0.17 | 0.02 / 0.06 |
| +-3 kHz TX offset, 15-tap loss at SER 1e-3 (dB) | 0.58 / 0.56 | 0.82 / 0.84 | 1.07 / 1.04 |
| Header CRC: 50 % / 99 % of frames at Es/N0 (dB) | about 9 / 12.5 | about 9 / 12.5 | about 9.2 / 13 |

- The receiver loses nothing beyond the expected training loss: the 15-tap equalizer trained on 64 symbols costs 0.55-1.1 dB (15 taps
  estimated from 64 symbols), and its SER follows the AWGN curve at its own measured SINR within 0.2 dB, so the reported SINR does not hide
  losses. The hardware noise behaves like AWGN (hardware and software-noise sweeps agree within 0.2 dB, except single tap at 64-QAM, where
  the sampling-phase ISI of the stronger recording dominates). A +-3 kHz carrier offset changes nothing (within 0.1 dB).
- The 64-QAM single tap is limited at about 30 dB SINR (sampling phase), so it loses 0.6-0.8 dB; the equalizer removes that.
- Compared with the simulation thresholds (coded CMX7364 modes: 4-QAM 3.5-8.8, 16-QAM 11-13.3, 64-QAM 21.2 dB) the uncoded frames need
  10.9 / 18.3 / 25.1 dB for SER 1e-3 with the 15-tap equalizer; the difference is the coding gain the real modes must supply.
- Header CRC (QPSK header, 17 bytes) passes in 99 % of the frames from about 12.5-13 dB Es/N0 for every payload constellation; below 6 dB fewer
  than 1 % pass (header CRC rates in points.csv can read slightly above 1: the expected count was 2 frames short). Frames whose header fails are still analysed: the counter then comes from the payload position in the PRBS-15.

## Listen-only occupancy at 144.925 MHz (task 0008, 2026-10-15)
`python3 -m analysis.listen --duration 900 --gain 36.4` (generic RTL-SDR, R820T, 2 m antenna connected by the owner, 1.024 MS/s centred on
144.925 MHz, CS8 stream; results in `analysis/results/listen_20261015T190715Z/`: summary.json, occupancy CSVs, waterfall, noise floor,
occupancy plots, PSD time series). First real-device run of the receive tools: no overflows in 900 s.
- **Run:** 2026-10-15 19:07-19:22 UTC (21:07-21:22 local), receive only, the Lime idle (TX port NONE).
- **Gain and clipping:** a 15 s check at 30 / 38 dB raised the floor only 4 dB, and at 38 dB one sample clipped; at 36.4 dB clipping was
  2e-8 of the samples (4 seconds with any clipped sample, at most 1.7e-5).
- **Frequency error of the dongle:** about -29 ppm (-4.2 kHz at 144.8 MHz), rough, from the spectral centroid of 166 s of APRS bursts on
  144.800 MHz (APRS transmitters are not a reference; uncertainty about +-7 ppm). A proper measurement against the FSU-checked Lime needs a
  cabling change (ROADMAP item); until then use `--ppm -29` or correct in the analysis (it searches +-14 kHz).
- **Planned channel 144.908-144.942 MHz: free.** Channel power never more than 10 dB above the floor (maximum 4.4 dB); the peak rule
  (max-hold of any 1 kHz bin over 32 ms) fired in 5 of 900 s (0.6 %), at the same rate as every other channel of the span, so these are
  short broadband impulses, not users.
- **Neighbours:** bursts about 10 kHz wide centred at about 144.962 MHz after the ppm correction (seen at 144.958) in 7 % of the seconds
  (peak rule), up to 30 dB above the floor, mostly in the second half of the run: some 20 kHz above our upper channel edge, inside the
  data segment (ends 144.975). APRS 144.800 active in 19 % (power rule) / 29 % (peak rule) of the seconds, up to 33 dB above the floor.
  Nothing in the beacon segment above the threshold.
- **Persistent narrow lines** about 10 dB above the floor at 144.701 (81 % of the time) and 145.251 MHz (61 %), plus weaker ones at about
  144.58, 145.19, 145.31 and 145.37 MHz: constant level, no modulation seen; probably local interference or receiver spurs (not identified).
- Raw I/Q snippets (10 s at start and end, cs8) are in `recordings/` (not committed).

## Filter Homemade1 and conducted spurious emissions (task 0005, 2026-10-15)
Daily LO re-null first (`bench/results/20261015T192412Z`: -46 to -58 dBc). **Part 1, filter response** (`python3 -m bench.filter_sweep`,
Lime as CW source retuned over 100 MHz-1.2 GHz, FSU RBW 1 kHz; summary `bench/results/filters/Homemade1.md`): insertion loss 0.17 dB,
ripple 0.02 dB (144.90-144.95 MHz), 0.01 dB over the 34 kHz channel; attenuation 52.7 dB at 3 f_LO, **15.7 dB at 5 f_LO** (spurious
passband 690-730 MHz), 60.6 dB at 7 f_LO; measurement limit 84-92 dB. Meets the legal low-power minimum (8.3 / 3.9 dB) and the 30 dB target
at 3 and 7 f_LO, misses the target at 5 f_LO and the 60 dB final requirement at 3 and 5 f_LO.

**Part 2, conducted spurious emissions in the style of EN 301 783 clause 5.2.2.1** (`python3 -m bench.spurious --filter Homemade1 --gain 64`;
`bench/results/spurious/Homemade1_20261015T193501Z/`): Lime (stored correction) -> switch RF2 -> Homemade1 -> FSU; 64-QAM sounder at
-12 dBFS, TX gain 64 (the maximum, +6 dBm class: no on-air gain is defined yet, so the worst case); mean power (RMS, 3 averages), RBW 10 kHz
/ 100 kHz / 1 MHz for 0.15-30 MHz / 30 MHz-1 GHz / 1-4 GHz; readings raised by the switch loss (1.3-2.6 dB; above 725 MHz the 2.59 dB of
725 MHz is used, so a lower bound). FSU floor: -85 dBm (10 kHz), -77 dBm (100 kHz), -68.5 dBm (1 MHz), 8-20 dB below the stand-by limits.
Limits: transmit -13 dBm, stand-by -57 dBm (-47 dBm above 1 GHz); uncertainty 4 dB (Table 5).

| Mode | Worst emission | Margin | Verdict |
|---|---|---|---|
| Transmit, gain 64 | 5 f_LO 724.6 MHz: -26.0 dBm (sweep), -26.1 dBm (targeted) | 13.0 dB | pass (also with 4 dB uncertainty) |
| | 9 f_LO 1304.3 MHz -39.8 dBm; 11, 19, 21 f_LO -52 to -58 dBm; 3 f_LO -56 to -61 dBm; 2/4/6 f_LO -64 to -74 dBm; below 30 MHz -68 to -74 dBm | 27-61 dB | pass |
| | TX noise pedestal 143-146.5 MHz (outside the 85 kHz exclusion band): -53 to -58 dBm in 100 kHz | 40 dB | pass |
| | DAC images at fc +- 226 / 453 kHz (RBW 3 kHz, integrated over 40 kHz): not visible above the pedestal, at most -62 dBm | 49 dB | pass |
| Stand-by: TX configured at gain 64, no stream | **LO at 144.925 MHz: -40.4 dBm** (first run -37.2 dBm) | **-16.6 dB** | **fail** |
| | TX noise hump 142.5-147 MHz: -61 to -63 dBm in 100 kHz; 5 f_LO -64 dBm | 4.4-7 dB | pass, but within about the uncertainty |
| Stand-by: TX muted (lowest gain, port NONE) | nothing above the floor; highest reading -63.7 dBm in 1 MHz above 1 GHz (floor) | 15.7 dB or more | pass |

- With Homemade1 the Lime meets the transmit limit even at maximum gain; 5 f_LO is the weak point (13 dB margin, set by the filter's
  spurious passband). The 9th LO harmonic at 1304 MHz (-40 dBm) is the next one; the filter is not specified up there.
- A configured but idle TX fails the stand-by limit by 17-20 dB (its LO); muting it (port NONE + lowest gain, as `LimeTx.mute()` does)
  passes. This confirms the gating requirement in ADR 0011 for the final modem; between bench bursts the tools already mute.
- Repeatability: a first run of the same sweep (deleted after the image-measurement fix) gave the carrier 3.5 dB higher in 100 kHz (4.8 vs
  1.3 dBm) and 5 f_LO at -22.3 dBm (margin 9.3 dB); cause not yet known (both sessions opened fresh at gain 64 with the same stored DC).
  Until it is understood, count on about 9 dB margin at 5 f_LO.
- Not covered: the radiated (enclosure) part of clause 5.2.2.1, and a PA.

## On-air preparation (task 0009, 2026-10-15)
**Part 1, reproducibility of the spurious result** (Homemade1 in the path, `python3 -m bench.spurious --modes transmit`, runs
`bench/results/spurious/Homemade1_20261015T205957Z` ... `T211626Z`). FSU state was identical in every run (20 dB attenuation, preamplifier
off, RMS detector, 3 averages, same RBW per band); stored correction the same per gain. New in the tool: narrow-band levels (RBW 1 kHz, 10
averages, power integrated over +-25 kHz) of the carrier and of the copies at 3 and 5 f_LO.

| Gain | Carrier (dBm, two runs) | 5 f_LO (dBc) | 3 f_LO (dBc) | 5 f_LO, 100 kHz RBW sweep reading (dBm) |
|---|---|---|---|---|
| 48 | -12.41 / -12.51 | -30.7 / -30.4 | -62.5 / -62.7 | -39.2 / -40.5 |
| 56 | -4.41 / -4.76 | -30.1 / -30.4 | -63.0 / -63.2 | -32.3 / -31.6 |
| 64 | 3.22 / 3.33 (3.69, 3.92, 4.24 with the longer dwell) | -30.2 / -30.7 (-30.8 to -31.5) | -63.1 (-63.4 to -64.0) | -26.5 / -26.4; with 1 ms dwell -24.3 / -24.3 / -24.5 |

- **Cause of the earlier discrepancy:** the FSU chose an automatic sweep time of 50 ms for the 9001-point segments, i.e. about 5 us per RMS
  trace point, far too short to average the modulated signal. The maxima of such traces scatter by 2-4 dB between identical runs
  (carrier 4.8 vs 1.3 dBm, 5 f_LO -22.3 vs -26.1 dBm). `bench/spurious.py` now dwells 1 ms per point (sweeps and targeted readings);
  three runs at gain 64 then agree within 0.2 dB.
- **Scaling:** the copies keep their level relative to the carrier within 0.6 dB from gain 48 to 64 (5 f_LO -30.1 to -31.5 dBc, 3 f_LO
  -62.5 to -64.0 dBc), so they scale dB for dB with the output level, as ADR 0013 assumes. Run-to-run spread of the carrier: 0.35 dB.
- **Figure to trust:** 5 f_LO = -24.4 dBm (mean power in 100 kHz RBW with 1 ms dwell) at gain 64, margin 11.4 dB to -13 dBm (7.4 dB with
  the 4 dB uncertainty). It reads 3 dB above the 50 kHz-integrated copy (-27.4 dBm); the 100 kHz reading is the clause 4.12 quantity, so
  it is used. The earlier 13 dB margin was optimistic, the 9.3 dB one pessimistic.
- At the ADR 0013 default (-10 dBm at the antenna port, 12.3 dB below the +2.3 dBm measured there at gain 64; the ADR's "16 dB" assumed
  +6 dBm at the antenna port): 5 f_LO about -36.7 dBm, **margin about 24 dB (20 dB with the uncertainty)**; 3 f_LO about -70 dBm.
- The 30-515 MHz segment (with the +5 dBm carrier in a 100 kHz RBW) reports the FSU IF-overload bit with the long dwell, also at 30 dB
  attenuation, with unchanged readings; the harmonic readings come from separate settings without overload.

**Part 2, operating-point table** (`python3 -m bench.operating_point`, `bench/operating_point.json`, raw data
`bench/results/operating_point_20261015T210319Z/`): sounder at -12 dBFS, channel power (RBW 1 kHz, 10 averages, +-20 kHz) after
switch RF2 + Homemade1; Lime connector = reading + 1.32 dB (switch) + 0.17 dB (filter); antenna port = Lime connector - 1.49 dB (switch
RF3 assumed equal to RF2 until measured after the re-cabling; antenna cable not included). QPSK and 64-QAM agree within 0.5 dB.

| TX gain | 0 | 8 | 16 | 24 | 32 | 40 | 48 | 50 | 52 | 56 | 58 | 60 | 62 | 64 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Lime connector (dBm) | -58.8 | -51.9 | -44.4 | -36.6 | -28.4 | -20.0 | -12.5 | -10.1 | -8.4 | -4.2 | -2.0 | 0.3 | 1.3 | 3.8 |
| Antenna port (dBm) | -60.3 | -53.4 | -45.9 | -38.1 | -29.9 | -21.5 | -14.0 | -11.6 | -9.9 | -5.6 | -3.5 | -1.2 | -0.2 | 2.3 |

| Antenna port | TX gain | Digital level | Lime connector |
|---|---|---|---|
| -20 dBm | 42 | -12.2 dBFS | -18.5 dBm |
| -10 dBm (default) | 52 (54 reads back as 52) | -12.1 dBFS | -8.5 dBm |
| 0 dBm (maximum without `--allow-high-power`) | 64 | -14.3 dBFS | +1.5 dBm |

Gain 54 gives the same PAD/IAMP state as 52; between 52 and 64 the IAMP steps are uneven (1.5-4 dB). `sounder.tx` uses the table
(`settings_for`) and refuses more than 0 dBm without `--allow-high-power`.

**Part 3, switch and tool changes** (fakes only, nothing radiated): `bench/switch.py` has the path `antenna` = RF3 = 0x03, refused unless the
caller passes `on_air=True` (CLI `--on-air`) and `bench/switch_config.json` has `"rf3_antenna_path_confirmed": true` (committed as false; the
owner sets it after re-cabling); 0x05-0x07 are never written. `sounder.tx --transmit --path antenna --callsign OE3TEC [--power-dbm -10]`:
settings from the table only (raw `--gain`/`--rms-dbfs` refused on air), listen-before-talk with the RTL-SDR for 30-60 s (default 45; tuned
200 kHz above the channel; refuses if the 34 kHz channel is above 10 dB over the floor in more than 1 % of the seconds by either rule, or
ever more than 10 dB in channel power), maximum duration per run 600 s (`--max-duration`), sequence LBT -> Lime opened and muted -> switch
antenna -> configure -> transmit -> mute -> close -> switch term (also on errors and Ctrl-C), one JSON line per run in `logs/onair.jsonl`.
`sounder.loopback` no longer has an on-air mode (TX only with `--conducted`).

**Part 5, test channel** (`python3 -m analysis.channel_choice analysis/results/listen_20261015T190715Z`, results in
`analysis/results/channel_choice_listen_20261015T190715Z/`; frequencies corrected by +4.2 kHz for the dongle's -29 ppm, +-1 kHz). 40 kHz
windows in the data segment, activity = bins more than 10 dB over the floor in more than 1 % of the seconds, after removing 5 broadband
impulse seconds (37-95 % of all bins at once). Activity: 144.705 (narrow line, 100 %, probably a receiver spur), APRS 144.789-144.811 (28 %),
burst source 144.957-144.970 (6 %), weak line 144.583 (1.3 %).

| Centre (MHz) | Occupancy power / peak (%) | Guard window edge to activity (kHz) | Note |
|---|---|---|---|
| 144.884 | 0 / 0.22 | 52.7 | best: APRS edge below, burst source above |
| 144.880 | 0 / 0.22 | 49.3 | the task's suggestion |
| 144.875-144.895 | 0 / 0.22 | 42-53 | |
| 144.511 | 0 / 0 | 51.7 | at the segment edge next to the beacon segment: not recommended |
| 144.925 (current) | 0 / 0 | 11.7 | free, but only 12 kHz from the burst source |

**Recommendation for the owner's decision: 144.880 or 144.884 MHz** (one 15-minute evening run; repeat the listen at the time of the
tests). LO null at 144.880 MHz: the 144.925 values still gave -46 to -58 dBc there (gain >= 8); a new null at 144.880 MHz
(`bench/results/20261015T210606Z`, -54.5 to -62.6 dBc at the null gains, check run `20261015T210802Z`: -46 to -57 dBc at gains 8-64) is
in `bench/lime_tx_correction.json` (`python3 -m bench.rs_measure --freq <Hz> --steps dcnull`).

**Part 4, receiver frequency and sample-clock error** (2026-10-15; owner's cabling: Lime TX -> switch RF3 -> at least 50 dB -> receiver,
switch path `rf3_cal` with its own flag in `bench/switch_config.json`, reset to false afterwards). Source: QPSK sounder at 144.880 MHz,
conducted (`sounder.tx --transmit --conducted --path rf3_cal`), TX gain 30 (RTL-SDR) / 40 (HackRF; at gain 0 nothing was visible above
the receivers' noise, so the attenuation is well above 50 dB); receivers tuned +75 kHz, 30 s, `analysis.analyze` (results in
`analysis/results/cal_*_144880/`). The Lime's own error (-1.14 ppm against the FSU, task 0003) is removed below.

| Receiver | Frames / CRC OK | SINR 15-tap median | CFO against the Lime | SFO against the Lime | Receiver error (crystal) |
|---|---|---|---|---|---|
| RTL-SDR (R820T), gain 30 | 1501 / 1382 | 14.7 dB | -4650 Hz (std 38 Hz, drift +4 Hz/s) | +31.9 ppm | **+30.8 to +30.9 ppm fast** (frequency and clock agree) |
| RTL-SDR with `--ppm 31` | 1501 / 1308 | 16.0 dB | +31 Hz | +17.6 ppm | carrier corrected to 0.2 ppm; the driver corrects the sample rate only partly |
| HackRF clone (TCXO), gain 60 (driver set LNA 32, AMP 14, VGA 14) | 1502 / 1502 | 22.2 dB | -131 Hz (std 0.6 Hz) | +0.82 ppm | **-0.2 to -0.3 ppm** |

- Sign: a receiver crystal that runs fast shows signals too low; the RTL-SDR shows 144.880 MHz about 4.5 kHz low (the "-29 ppm" from APRS
  in task 0008 is the same error seen as a frequency reading). Use `--ppm 31` for the RTL-SDR (sign verified); the HackRF needs none.
- The RTL-SDR drifts (+4 Hz/s over 30 s after start-up, CFO std 38 Hz); the HackRF is steady (0.05 Hz/s). For channel sounding the HackRF
  is the better receiver; the RTL-SDR needs the analysis' CFO tracking (it follows the drift).
- The analysis tolerates the offset: coarse search +-14.15 kHz; new synthetic test at +-10 kHz CFO with 31 ppm SFO
  (`tests/test_analysis.py::test_cfo_10khz`).
- Fixed on the way: the HackRF's DC offset (-26 dBFS) spoiled the channel estimator's noise figure (in-band SNR read -5 dB, delay figures
  NaN, plotting crashed); `analysis.sync.to_baseband` now removes the recorder's DC (0.1 s block mean) when the signal is off DC.

**Test channel:** the owner chose **144.880 MHz** for the first on-air test (2026-10-15). The default `CENTER_FREQ` (144.925 MHz) of the
bench tools is unchanged; on-air runs pass `--freq 144.88e6`. LO null and operating-point table are valid there (null measured at
144.880 MHz; the table, measured at 144.925 MHz, is accepted within 1 MHz).

## Coded frame v1 on the cabled loopback (task 0010, 2026-10-16)
Library `modem/fec.py` (K=7 BCC, puncturing, interleaver, soft Viterbi; bit-exact with `sim/fec_bcc.py`, AWGN PER at the simulated
PER-10 % points within +-0.3 dB; decode 24 frames/s single, about 350 frames/s batched, 250-byte frames, one core). Frame v1 and the
dual-rate receiver: `docs/frame-v1.md`, `sounder/frame_v1.py`, `analysis/rx_v1.py` (simulated receiver loss 0.3-0.5 dB for 250-byte frames,
`analysis/results/v1_sim/`). Hardware sweep: `python3 -m analysis.v1_sweep` (switch path `loopback`, RX gain 20, about 500 bursts per
point, 1 dB steps; results `analysis/results/v1_sweep_20261016T123717Z` (QPSK, 16-QAM), `...T141442Z` (64-QAM, rerun after a fix of the
level model that had left several 64-QAM points on the same 2 dB gain step), `...T143448Z` (ACK), `...T143942Z` (base mode 14.15 ksym/s),
`...T144606Z` (+-3 kHz)). x axis: the receiver's pilot-based payload SINR (median per point). Ideal: AWGN ideal-receiver thresholds of
`sim/fec_K2000_thresholds.json` (250 B) and `sim/fec_K160_thresholds.json` (20 B).

| Mode, payload rate 28.3 ksym/s | 250 B: SINR for PER 10 % / 1 % (dB) | loss vs ideal | 20 B: SINR for PER 10 % / 1 % | loss vs ideal |
|---|---|---|---|---|
| QPSK 1/2 | 3.24 / 3.89 | 0.20 / -0.14 | 2.42 / 3.76 | 0.44 / 0.73 |
| QPSK 3/4 | 5.81 / 6.64 | 0.21 / 0.14 | 5.30 / 6.36 | 0.77 / 0.73 |
| 16-QAM 1/2 | 9.08 / 9.96 | 0.25 / -0.04 | 8.28 / 9.24 | 0.84 / 0.71 |
| 16-QAM 3/4 | 12.30 / 13.05 | 0.41 / 0.11 | 11.59 / 13.01 | 0.87 / 1.18 |
| 64-QAM 2/3 | 16.66 / 17.77 | 0.50 / 0.59 | 15.95 / 17.55 | 1.47 / 1.66 |
| 64-QAM 5/6 | 19.21 / 20.41 | 0.46 / 0.88 | 18.88 / 19.91 | 1.65 / 1.41 |
| 16-QAM 3/4, TX offset +3 / -3 kHz | 12.23 / 12.94 and 12.36 / 13.35 | 0.33 / 0.00 and 0.46 / 0.41 | | |
| Base mode QPSK 1/2 at 14.15 ksym/s, 20 B | | | 2.51 / 3.78 | 0.53 / 0.75 |

- **250-byte frames:** the whole chain (sync, dual-rate parsing, equalizer retrained on 36 training symbols, pilot tracking, soft
  Viterbi) loses 0.2-0.5 dB at PER 10 % against the ideal receiver, inside the equalizer allowance of ADR 0014 (0.6 / 0.75 / 1.05 dB);
  every ADR design threshold is met with 1.3-1.6 dB to spare at PER 10 %. The -0.1 dB values at 1 % are within the statistics (500 bursts).
- **20-byte frames** lose 0.4-0.9 dB (QPSK, 16-QAM) and about 1.5 dB (64-QAM): part of it is the block size (20 B + CRC-32 = 192 bits
  against the simulation's 160), the rest is the short payload segment (20 B of 64-QAM are about 40 symbols with 3 pilots, so phase and
  noise estimates are poor). Short high-order frames are not a useful combination anyway; All 20-byte results are still below the ADR 0014
  design thresholds (closest: 64-QAM 5/6 at 18.9 dB against a design value of 20.8 dB).
- **Base mode (QPSK 1/2 at 14.15 ksym/s):** 20-byte frames reach PER 10 % at 2.5 dB and 1 % at 3.8 dB SINR (ideal 2.0 / 3.0).
  **Header-only ACK:** header loss 51 % at 1.4 dB, 16 % at 2.3 dB, 2.6 % at 3.2 dB, 0.2 % at 4.3 dB, none above 5 dB (header SINR):
  10 % at about 2.6 dB, 1 % at about 3.9 dB (ideal 2.0 / 3.0 for a 20-byte block). Header and payload of the base mode are equally
  robust, so the header is never the weak link at 14.15 ksym/s.
- **Carrier offset:** +-3 kHz changes the 16-QAM 3/4 thresholds by at most 0.3 dB (within the statistics).
- Headers decode in 100 % of the bursts in every 28.3 ksym/s payload sweep (header SINR about 3 dB above the payload's, ADR 0015 layout).
- Timing (symbol time): ACK 18.4 ms; 20 B base mode 36.0 ms; 250 B at QPSK 1/2 / 16-QAM 3/4 / 64-QAM 5/6, 28.3 ksym/s: 96.5 / 45.3 /
  35.1 ms (`analysis/results/v1_sim/timing.csv`). The Lime driver prints "Tx Calibration: MCU error 5" when the RX stream starts (as
  in every loopback run); it has no effect on the stored correction or the results.

## Frame v1 freeze on the loopback (task 0012, 2026-10-17/18)
Software: interleaver of ADR 0018 in `modem.fec` (AWGN PER check through `modem.fec`, `python3 -m modem.interleaver_check`,
`analysis/results/interleaver_check_modem/results.json`: PER-10 % points within 0.05 dB of the simulation), SINR byte and ACK bitmap
semantics, CRC-32 per codeword (needed for the ACK bitmap; single-codeword bursts unchanged), base rate 7.075 ksym/s (ADR 0019);
simulated receiver `analysis/results/v1_sim_7k/`, definitions in `docs/frame-v1.md`. Recordings and sweeps of task 0010 (old
interleaver, 14.15 k base) cannot be decoded with the new receiver.

Hardware loopback sweeps (`analysis.v1_sweep`, about 500 bursts per point; `analysis/results/v1_sweep_20261017T223233Z` (250 B),
`...T230124Z` (ACK), `...T230853Z` (base mode)). A first run of these sweeps was invalid and deleted: an edit of `analysis/v1_sweep.py`
had turned the `--tx-gain` argument into part of a comment, so every point ran at the Lime's minimum gain (-6 dB) and up to 16 dB below
its target; fixed and re-run.

| Burst | SINR for PER 10 % / 1 % (dB) | loss vs ideal | task 0010 (old interleaver, 14.15 k header) |
|---|---|---|---|
| 250 B QPSK 1/2, 28.3 k | 3.19 / 3.95 | 0.15 / -0.08 | 0.20 / -0.14 |
| 250 B 16-QAM 3/4, 28.3 k | 12.13 / 13.20 | 0.23 / 0.26 | 0.41 / 0.11 |
| 250 B 64-QAM 5/6, 28.3 k | 19.19 / 20.32 | 0.44 / 0.79 | 0.46 / 0.88 |
| 20 B base mode QPSK 1/2, 7.075 k | 2.56 / 3.69 | 0.57 / 0.65 | 2.51 / 3.78 at 14.15 k |
| Header-only ACK, 7.075 k (header loss vs header SINR) | about 3.0 / 4.0 | about 1.0 / 1.0 | 2.6 / 3.9 at 14.15 k |

- No change from the new interleaver (as ADR 0018 predicted); the 250-byte modes keep 0.15-0.45 dB loss at PER 10 %.
- The base mode and the ACK need the same Es/N0 as at 14.15 k, i.e. 3 dB less signal power for the same result: about -3.7 dB SNR in
  34 kHz for PER 10 % of a 20-byte base frame. ACK header loss: 89 / 53 / 27 / 2.1 / 0.6 / 0.4 / 0 % at 0.9 / 1.5 / 2.3 / 3.4 / 4.2 / 5.3 /
  6.3 dB header SINR.
- Headers of the 28.3 k payloads now have 6 dB more Es than the payload (header SINR 6.3 dB above the payload SINR at every point) and
  decoded in 100 % of the bursts.

## Software channel emulator on the loopback (task 0011, 2026-10-18)
Emulator `sounder/channel_emu.py` (flat Rayleigh, sum of sinusoids with a fixed seed, optional ALPINE/STRESS taps; `docs/channel-emulator.md`)
in the TX path of the cabled loopback (`sounder/emu_radio.py`). Receiver changes before the runs: header gain tracking under Doppler and a
Doppler-adaptive payload pilot window (`analysis/results/rx_doppler_check/`: at fd 13.4 Hz PER given header 0.09-0.13 against the simulated
0.10, header loss 12 -> 5.5 % (QPSK) and 9 -> 1.5-2.8 % (16/64-QAM); static AWGN thresholds unchanged within the statistics).

**Part 2, PER versus average Es/N0** (`python3 -m analysis.fading_sweep --offsets=-3:3 --step 1 --bursts 400`, 250-byte codewords at
28.3 ksym/s, 7 points per curve; `fading_sweep_20261018T004734Z`, 16-QAM 3/4 at 0.5 Hz repeated with 1500 bursts per point in
`fading_sweep_20261018T022757Z`; x axis = Es/N0 of a reference recording without fading plus the realised mean fade of the run). Average
Es/N0 for PER 10 % from a straight-line fit of log10 PER over the 7 points, measured against `sim/fading_*.json` at the same x:

| Mode | fd 0.5 Hz: sim / PER given header / PER all (dB) | fd 5 Hz | fd 13.4 Hz |
|---|---|---|---|
| QPSK 1/2 | 12.37 / 11.33 / 12.55 | 11.10 / 11.15 / 12.28 | 9.94 / 9.70 / 11.06 |
| 16-QAM 3/4 | 21.12 / 21.26 / 21.42 (1500 bursts) | 21.65 / 21.61 / 21.95 | 21.47 / 22.06 / 22.39 |
| 64-QAM 5/6 | 28.07 / 27.94 / 28.15 | 28.52 / 27.95 / 28.07 | 28.37 / 29.58 / 30.03 |

- PER given header is within 1.2 dB of the simulation in every case (expected: 1.5 dB), mostly within 0.6 dB. "PER all" counts bursts whose
  header was lost (the simulation has no header loss): QPSK loses 2-14 % of the headers in deep fades at these low Es/N0, so its curve
  sits about 1.1 dB higher; 16-QAM / 64-QAM lose below 2 %.
- At 0.5 Hz a 400-burst point holds only about 10 independent fades: the first 16-QAM run gave a meaningless +4 dB; with 1500 bursts per
  point the difference is 0.15 dB. Slow-fading points need minutes per point.
- 64-QAM 5/6 at 13.4 Hz (+1.2 / +1.7 dB) is limited by the loopback's SINR ceiling: the reference SINR saturates at about 28-29 dB
  (targets of 29-31 dB were not reached), and fading peaks need headroom above that.

**Part 3, closed-loop OLLA controller** (`python3 -m analysis.link_test --snr 15,20,25,30 --fd 5,13.4 --burst 512,2048 --protocol-s 60
--compare-sim`, `analysis/results/link_test_20261018T025054Z`): one Lime plays both stations, data bursts and header-only ACKs (7.075 k)
both go through the emulated channel and must be decoded; goodput in protocol time (symbol times plus 5 ms turnarounds and gap).

| SNR in 34 kHz | fd 5 Hz, 512 B | fd 5 Hz, 2048 B | fd 13.4 Hz, 512 B | fd 13.4 Hz, 2048 B |
|---|---|---|---|---|
| 15 dB | 8.3 (sim 15.3) | 10.5 (23.2) | 5.7 (16.9) | 6.8 (25.0) |
| 20 dB | 22.9 (22.1) | 25.0 (35.9) | 16.4 (22.7) | 9.8 (40.2) |
| 25 dB | 28.1 (26.0) | 50.6 (51.4) | 26.7 (25.9) | 15.4 (50.8) |
| 30 dB | 30.7 (29.6) | 65.1 (65.8) | 28.4 (28.7) | 20.6 (63.2) |

(goodput kbps, simulation of `sim/ratecontrol.py` with the same SNR convention in brackets; codeword PER, lost-feedback rates and mode
histograms per run in the summary files.)
- **Agreement within 20 %** at 20-30 dB for 512-byte bursts at both Doppler values and for 2 kB bursts at 5 Hz from 25 dB (codeword PER
  0.08-0.12, the OLLA equilibrium of 10 %).
- **2 kB bursts at 13.4 Hz fall far short** (25-40 % of the simulation): the codeword PER stays at 0.24-0.39 although the controller
  raises its margin. Bursts of 2 kB last 100-200 ms, several coherence times at 13.4 Hz (31 ms); the simulation assumes the per-codeword
  PER of a perfectly tracked receiver. The receiver loses later codewords of long bursts under fast fading (an error floor, also seen in
  simulation by the emulator work); to be investigated (tracking of gain and timing over long bursts, per-codeword noise estimate). Until
  then the controller should cap the burst length at fast fading (about 512 bytes at fd above 10 Hz).
- **At 15 dB** goodput is 35-55 % of the simulation: the base-mode and low-mode region, where header and ACK losses in fades (2-5 % lost
  feedback) cost a repeat each and push the margin up (+1 dB per lost ACK against -0.033 dB per good codeword).
- **Overhead per exchange: 90-92 ms of protocol time** (preamble 9.0 + header 27.7 + training + ACK 36.7 + 3 x 5 ms), against 45 ms in
  ADR 0016 and about 85 ms in ADR 0019. Wall time per exchange on the PC was 1.1-3.6 s, almost all Python decoding (not representative
  of a real modem; see ADR 0017).

## Long bursts under fast fading (task 0013, 2026-10-18)
Cause of the 2 kB floor at 13.4 Hz (task 0011): a receiver bug. `rx_v1_eq._expand` interpolated the wrapped pilot phase, so when the
phase sat near +-pi at two neighbouring pilots the 15 symbols between them got the opposite sign; the chance grows with the burst length.
Found in simulation (failures flat in the codeword index and in the pilot SINR; an oracle with the true emulator gain gave 0.9 % instead of
13.8 %); fixed with `np.unwrap` (`analysis/results/long_burst_0013/`, `docs/channel-emulator.md`). Simulation: 2 kB codeword failures at
13.4 Hz / 30 dB 13.8 % -> 0.7 % (oracle 1.0 %); 250-byte results unchanged.

Hardware repeat of the closed loop with the fixed receiver (`analysis/results/link_test_20261018T103119Z` for 15-25 dB and
`...T115228Z` for 30 dB; the first run stopped before the 30 dB cases with a bookkeeping error in `analysis.link_test` (the RX window's
lead-in reached into samples the previous exchange had released), fixed). Goodput kbps, measured / simulated (ratio), codeword PER:

| SNR | fd 5 Hz, 512 B | fd 5 Hz, 2048 B | fd 13.4 Hz, 512 B | fd 13.4 Hz, 2048 B |
|---|---|---|---|---|
| 15 dB | 12.0 / 15.3 (0.78), 0.10 | 17.1 / 23.2 (0.74), 0.11 | 14.3 / 16.9 (0.85), 0.10 | 20.7 / 25.0 (0.83), 0.08 |
| 20 dB | 22.9 / 22.1 (1.04), 0.11 | 33.7 / 35.9 (0.94), 0.10 | 22.1 / 22.7 (0.97), 0.11 | 33.1 / 40.2 (0.82), 0.09 |
| 25 dB | 28.7 / 26.0 (1.10), 0.10 | 53.6 / 51.4 (1.04), 0.11 | 25.4 / 25.9 (0.98), 0.10 | 44.9 / 50.8 (0.88), 0.10 |
| 30 dB | 30.9 / 29.6 (1.04), 0.07 | 61.5 / 65.8 (0.93), 0.11 | 29.7 / 28.7 (1.03), 0.09 | 55.3 / 63.2 (0.88), 0.10 |

- **Acceptance met:** 2 kB bursts at 13.4 Hz reach 0.88 of the simulation at 25 and 30 dB with the codeword PER at the OLLA equilibrium
  (before the fix: 15.4 and 20.6 kbps, 0.30-0.33). Every case from 20 dB up is within 20 %; no burst-length cap for fast fading is needed.
- At 15 dB the loop reaches 0.74-0.85 (before: 0.27-0.54); the remaining gap is the feedback loss in fades (lost headers or ACKs, up to
  8 % of the exchanges), which costs a repeat and 1 dB of margin each.
- Overhead per exchange unchanged: 90-91 ms of protocol time.

## GPS logging and Doppler check (task 0015, 2026-10-18)
Parts 1-3 done (no radio used; the recorder was tested against a fake SoapySDR module). `tools/gps/gps_log.py` (UDP JSON-lines logger with host
receive times, gap count from `itow_ms`, GPS-UTC minus host-clock offset, warning when no tracker or no fix), `analysis.record --gps-udp PORT`
(writes `<out>.gps.jsonl`, summary in the metadata as `sounder:gps`), `analysis/gps.py`, GPS columns and a `gps` summary section in
`analysis.analyze` (`--gps`, `--tx-lat/--tx-lon`), `analysis/doppler_check.py`; format and clock matching with `logs/onair.jsonl` in `tools/gps/README.md`.

Bench check with the real tracker (indoors, stationary, 60 s, tracker and logger on the same PC): 1500 datagrams at 25.0 Hz, 3D fix (type 3) in
all of them, 6-8 satellites, horizontal accuracy estimate median 0.67 m, ground speed median 0.13 m/s (95 %: 0.30 m/s, speed accuracy estimate
0.18 m/s, so the stationary bin holds), 1 missing datagram (one gap of 0.08 s, UDP loopback or the serial side; the logger counted it), GPS UTC minus
host clock -21 ms (5-95 % scatter 4 ms; this contains serial and processing latency of the module, the host clock is NTP-synchronised). The tracker
was stopped afterwards. Walking test not done yet.

Synthetic chain (`tests/test_doppler_check.py`): 16 s recording (800 frames at 226.4 kS/s, 25 dB Es/N0) through `sounder.channel_emu.Emulator`
(flat Jakes/Rayleigh), a 25 Hz GPS log of constant speed v = fd lambda, `analysis.analyze` (GPS columns, speed bins, distance), then
`doppler_check` (8 s windows, 2 s step, fd_max = sqrt(2) fd_rms for the Jakes spectrum):

| True fd | GPS speed | GPS fd | measured fd (median of 4 windows) | ratio median | RMS deviation | emulator pick |
|---|---|---|---|---|---|---|
| 5 Hz | 37 km/h | 5.0 Hz | 4.8 Hz | 0.96 | 0.29 Hz | 5 Hz |
| 13.4 Hz | 100 km/h | 13.4 Hz | 13.6 Hz | 1.02 | 0.40 Hz | 13.4 Hz |

**Finding:** the existing `summary.json` Doppler (`metrics.doppler` of `main_tap_re/im`) is not valid at small Doppler: `analyze` derotates each
frame with its own fitted CFO (absolute sample time as phase reference), so the main-tap phase jumps by 2 pi x (CFO scatter of a few Hz) x t from
frame to frame; the spectrum comes out flat and the RMS spread near 10 Hz whatever the true Doppler (at fd = 5 Hz it gave 14.9 Hz, at 13.4 Hz it
looked right by accident). `doppler_check.coherent_tap` undoes the derotation exactly from the `start` and `cfo_hz` columns; with it the
synthetic runs agree within 5 %. Fixed in `analysis.analyze` itself afterwards (commit 39c470f, `metrics.coherent_main_tap`, phase referenced at the frame centre as found in task 0014 part 2): `summary.json` Doppler is now valid; summaries written before 2026-10-18 carry the flat spectrum (`analysis.onair_report` recomputes it from `frames.csv`). Limits: frame rate about 50/s
(Doppler above about 17 Hz, 0.7 of Nyquist, is flagged and not scored); real runs also need constant speed over the 8 s window, a
direct-path-dominated tap (Rician) shows a lower spread than v / lambda, and the direction (cos of the angle to the transmitter) is reported
only as a second column.

## Trace-driven prediction on emulator recordings (task 0014 part 2, 2026-10-18)
Purpose: check `sim/trace_rc.py` (now `analysis/trace.py`) on the four 60 s sounder-v0 recordings through the flat Rayleigh emulator (`recordings/emu_v0_0014`, SNR 20 / 30 dB in 34 kHz, fd 5 and 13.4 Hz) where the true gain is known. Script `python3 -m analysis.trace_validation`, results in `analysis/results/trace_validation_0014/` (validation.json, goodput_comparison.csv, goodput_all_setpoints.csv, trace_vs_true.png, cdf.png, goodput.png).

**Alignment.** Cross-correlation of the frame power with the emulator |g|^2 averaged over the frame: emulator (TX stream) time = recording time + 2.427 / 2.432 / 2.428 / 2.428 s (snr20_fd13 / snr20_fd5 / snr30_fd13 / snr30_fd5), stable within the 1 ms resolution of the gain log over the 60 s (halves differ by at most 0.5 ms); expected 1.5 s (TX 1 s ahead, 0.5 s RX settle), the extra 0.93 s is TX start-up / pipeline latency of the Lime stream. Correlation of per-frame power_db with the true frame-mean power 0.998 to 0.9998 (frame level, RMS error above -15 dB 0.2 to 0.5 dB).

**Findings in the original method.** (1) `snr_db` is a poor amplitude: the LS estimate assumes a static channel over the 20 ms frame, the residual contains the intra-frame variation, so `snr_db` saturates (correlation with the true frame power 0.60 / 0.87 at fd 13 / 5 for snr30, median 20.8 dB instead of 29); `power_db` (total received power) is not affected. (2) The main-tap phase in frames.csv is random from frame to frame (lag-1 coherence 0.02): `analysis.analyze` derotates each frame with its own CFO estimate against the absolute sample index. The complex-plane interpolation of `sim/trace_rc.py` therefore produced noise (RMS error 3.8 to 5.1 dB). Fix: add back 2 pi cfo_i t_c at the frame centre and remove the median CFO (`analysis.trace.coherent_gain`; per-frame phase error against the true gain 0.04 rad at fd 5, 0.25 rad at fd 13.4; coherence 0.90 / 0.43, theory 0.905 / 0.43). (3) The mean SNR from the mean of `snr_db` is 2.1 / 0.2 / 6.7 / 3.2 dB too low (same cause). (4) `trace_rc` subtracted 0.8 dB from a quantity that is already the SNR in 34 kHz (the sounder analysis defines `snr_db` as signal over noise in the 34 kHz signal band), so the average SNR was 0.8 dB too low as well.

**Trace against the true gain** (1 kHz series, mean 1; RMS error in dB above -15 dB relative; new = |main tap| amplitude (when it holds at least 90 % of the power) with coherent phase, frame-average deconvolution, band-limited interpolation):

| Recording | corr (new / old) | RMS dB (new / old with raw phase / old linear) | p1 / p5 / p10 est vs true (dB) | LCR -10 / -20 dB est vs true (1/s) |
|---|---|---|---|---|
| snr20_fd13 | 0.994 / 0.69 | 1.19 / 4.31 / 2.47 | -14.7/-10.2/-8.0 vs -20.4/-13.0/-9.8 | 5.3 / 0.52 vs 9.6 / 3.6 |
| snr30_fd13 | 0.992 / 0.49 | 1.24 / 5.06 / 3.58 | -14.8/-10.3/-8.1 vs -20.4/-13.0/-10.0 | 5.4 / 0.37 vs 9.8 / 3.3 |
| snr20_fd5 | 0.999 / 0.79 | 0.40 / 3.75 / 0.84 | -16.8/-11.2/-8.7 vs -18.6/-12.1/-9.3 | 3.2 / 0.62 vs 3.6 / 1.0 |
| snr30_fd5 | 0.999 / 0.75 | 0.34 / 4.15 / 1.66 | -18.1/-11.8/-8.8 vs -19.6/-12.4/-9.3 | 3.2 / 0.78 vs 3.5 / 1.2 |

Theory (Rayleigh, fd 13.4 / 5): LCR 9.6 / 3.6 per s at -10 dB, 3.3 / 1.2 per s at -20 dB. At fd 5 the extraction is accurate; at fd 13.4 (fd * T_frame = 0.27) the deep fades are under-represented (the very narrow notches deeper than about -15 dB are filled by the estimate error of the static LS fit; fade-depth percentile 1 % is 5.5 dB too shallow, LCR at -20 dB about 7 times too low). Not a sampling limit (the interpolation of the exact frame means would give 0.6 dB RMS), but the frame estimate itself.

**Frames lost / bridged.** No frame was missing (counter gaps 0 of 3004 in every recording); the CRC of the header failed in 2 to 14 % (59 to 410 frames) and these frames still carry an estimate. Share of CRC failures by fade depth (snr20_fd13): 100 % below -15 dB, 70 % at -15 to -10, 34 % at -10 to -5, 11 % at -5 to 0, 1 % above; the amplitude error of those frames is larger (median 2.7 dB at -20 to -15 dB, 0.7 dB at -15 to -10 dB) but the estimate stays usable. A synthetic frame loss with the crc-failure probability by depth (373 to 446 frames dropped) gives, on the bridged samples, RMS errors of 5.1 / 3.3 dB (linear / Wiener) at fd 13.4 and 1.8 to 2.1 / 0.9 to 1.0 dB at fd 5: Wiener interpolation of the complex gain (Jakes covariance, fd fitted from the frame correlation, 12.2 and 4.3 Hz found for 13.4 and 5) is the default for gaps; the filled frames are flagged in `Trace.bridged`.

**Mean SNR** (average power in 34 kHz). Setpoint 20 / 20 / 30 / 30 dB; realised by the recorder's own off-signal noise (rx_summary noise_in_34k_dbfs and the median 100 ms block power, corrected by the true median/mean ratio of the fading): 19.9 / 20.3 / 29.0 / 28.9 dB (the 30 dB runs came out 1 to 1.1 dB low, a level-model matter of the loopback, not of the trace). Trace methods: old mean of snr_db 17.9 / 19.8 / 23.3 / 26.8 dB; new noise-floor fit (noise-equivalent residual P_i / snr_i = N + exponentially distributed intra-frame term; fit of the lower quantiles) 19.96 / 20.28 / 29.61 / 28.70 dB, within +0.6 / -0.2 dB of the recorder-based value. The 1 % quantile alone is 1 dB low at 30 dB. The new method needs no calibration and no off-signal recording.

**SNR convention.** `ratecontrol.run(snr_peak, ...)` uses the average SNR of a constellation = snr_peak - PAPR[mod] (QPSK 5.41, 16-QAM 7.12, 64-QAM 7.22 dB): a transmitter limited in peak power. `analysis/link_test` (cabled loopback, equal mean power in every mode) sets all PAPR to zero and passes snr34 directly, so both are consistent with the model; they describe different transmitters. For hardware comparisons the model is run with `convention="avg"`; for the PA on air (PEP limited) `convention="pep"` stays the default of `sim/trace_rc.py` (`--convention`). The effect on the OLLA goodput is -4 to -12 % (higher-order modes lose 1.7 dB), see the csv column extracted_olla_pep_convention. The real error was the 0.8 dB above.

**Goodput, OLLA, kbps** (base 7.075 k, average-power convention; extracted = new trace, true = emulator gain of the same recording at the setpoint SNR and at the realised SNR, hw = closed loop of `analysis/link_test` of the same SNR / fd / burst but other fading realisations, sim = Jakes simulation of link_test; old = old trace_rc method):

| SNR / fd / burst | extracted | true (setpoint / realised SNR) | hw | link_test sim | old method | extracted vs hw |
|---|---|---|---|---|---|---|
| 20 / 13.4 / 512 | 24.3 | 22.6 / 22.7 | 22.1 | 22.7 | 19.2 | +10 % |
| 20 / 13.4 / 2048 | 46.1 | 38.2 / 33.4 | 33.1 | 40.2 | 29.3 | +39 % |
| 20 / 5 / 512 | 23.7 | 22.5 / 22.8 | 22.9 | 22.1 | 19.4 | +3 % |
| 20 / 5 / 2048 | 42.3 | 39.0 / 39.3 | 33.7 | 35.9 | 29.5 | +26 % |
| 30 / 13.4 / 512 | 30.5 | 28.0 / 27.6 | 29.7 | 28.7 | 23.4 | +3 % |
| 30 / 13.4 / 2048 | 67.2 | 59.6 / 57.2 | 55.3 | 63.2 | 42.1 | +22 % |
| 30 / 5 / 512 | 29.3 | 29.8 / 28.8 | 30.9 | 29.6 | 24.4 | -5 % |
| 30 / 5 / 2048 | 63.2 | 64.6 / 61.7 | 61.5 | 65.8 | 45.6 | +3 % |

Median absolute deviation extracted vs hardware 7.6 % (maximum 39 %); true gain vs hardware 5.3 % median (maximum 16 %); old method 18 % median, always 11 to 26 % low. Extracted against the true gain at the realised SNR: median 7.5 %, maximum 38 % (snr20_fd13, 2048 B). Base and genie are in the csv (genie 28 to 74 kbps, base 5.8 to 6.4 kbps). With 512 B bursts all cases are within 10 %; for 2048 B bursts at fd 13.4 the trace is optimistic (fades too shallow) and the true gain itself is 8 to 15 % above the hardware (the known OLLA gap of task 0013), so the 20 % acceptance of docs/onair-evaluation.md is met for 512 B and for fd of 5 Hz and below, but not for long bursts at fd 13.4: there treat the prediction as an upper bound (about +20 %). Further statistics (gain realisations of the link-test logs and all setpoints 15 to 30 dB) are in goodput_all_setpoints.csv. The fade-depth limit is the frame rate / static LS fit: valid up to fd * T_frame of about 0.15 (fd about 8 Hz = 60 km/h at 145 MHz; 13.4 Hz = 100 km/h, so fast mobile runs give an optimistic estimate).

## Campaign report and site card (task 0014 parts 3 and 4, 2026-10-18)
`python3 -m analysis.onair_report RUN_DIR ... --site-card docs/onair-site-card.csv [--calibration analysis/rx_calibration.json]` writes `report.md`,
`results.json` and plots to `analysis/results/onair_<date>/`, following `docs/onair-evaluation.md` (per-site table, Rician K-factor and LCR / AFD
against Rayleigh theory in `analysis/fading_stats.py`, absolute power and path loss only with a calibration, trace-driven prediction with
`analysis/trace.py`, PER per mode of frame v1 runs with the prediction, campaign distributions with the proposed ADR 0005 targets, bridged / missing
frames). Example from bench recordings: `analysis/results/onair_example_loopback/` (three static loopback runs and the four emulator runs of part 2,
all marked bench in the site card there):

| Run | SNR median (dB) | K (dB) | Fade 1 % (dB) | RMS Doppler (Hz) | fd = sqrt(2) x RMS (Hz) | LCR -10 dB meas. / theory (1/s) |
|---|---|---|---|---|---|---|
| static loopback QPSK / 16-QAM / 64-QAM | 46.0-46.3 | > 40 (cap) | 0.0 | 0.06-0.07 (static, flagged) | n/a | n/a |
| emulator 20 dB, fd 5 | 18.2 | -2.6 | 15.0 | 3.58 | 5.06 | 3.08 / 3.63 |
| emulator 20 dB, fd 13.4 | 16.3 | -2.1 | 13.5 | 9.28 | 13.13 | 4.85 / 9.42 |
| emulator 30 dB, fd 5 | 24.8 | -3.7 | 15.8 | 3.56 | 5.04 | 2.84 / 3.61 |
| emulator 30 dB, fd 13.4 | 20.8 | -1.5 | 12.9 | 9.33 | 13.19 | 4.49 / 9.46 |

The Doppler of the emulator runs is within 2 % of the true 5 / 13.4 Hz after the phase-coherence fix (before: about 10-15 Hz on every run). K close
to 0 (moment estimate -1.5 to -3.7 dB) as expected for Rayleigh. LCR at 13.4 Hz is about half the theory at -10 dB and several times lower at -20 dB:
the 20 ms frame estimate fills the narrow deep notches (part 2), so at fd above about 8 Hz the measured fade statistics are optimistic; the report
says so. Site card: `docs/onair-site-card.csv` holds example rows (template, `TEMPLATE` in run_id) for the owner, one row per run; the procedure
says when to fill it. Tests: `tests/test_fading_stats.py`, `tests/test_onair_report.py`. The absolute power section waits for the receiver
calibration (part 1).

## Receiver level calibration and phase-0 check (task 0014 part 1, 2026-10-18)
Setup (owner, conducted, no radiation): Lime -> switch RF2 -> FSU cable -> Homemade1 -> 48 dB of attenuators (taken from the loopback path, which
is out of use meanwhile) -> receiver cable -> FSU (step A), then the last connector moved from the FSU to the HackRF (step B). RF2 was used instead
of RF3 so that only the far end moves between the two steps and the RF3 flags stay untouched; the attenuation is 48.5 dB instead of the "at least
50 dB" of the task (owner's decision; at the Lime maximum of about +10 dBm the HackRF would see about -38 dBm). Tool: `analysis/rx_calibration.py`.

Step A (`bench/results/rx_cal_chain_20261018T191311Z`, repeated at TX gain 40-56 in `..._191431Z`): sounder at -12 dBFS, FSU channel power
+-20 kHz (RMS, 20 dB attenuation, noise -90.9 dBm). Chain loss (operating-point table without the attenuators minus the reading) 48.5 dB; scatter
0.3-0.4 dB from point to point even 30 dB above the FSU noise, i.e. the Lime's level reproducibility between gain steps, not the FSU. The
receiver input for a TX gain is the table value minus the mean loss of the readings at least 20 dB above the FSU noise: -80.1 dBm (gain 30) to
-58.3 dBm (gain 54).

Step B (`bench/results/rx_cal_receiver_20261018T191751Z`, HackRF at 145.000 MHz, signal at -75 kHz, 250 kS/s, 2 s per point): 20 gain settings x 7
TX gains, noise per setting with the TX muted. Calibrated settings (dBm = power_db of `analysis.analyze` + offset_db; dBm in 34 kHz = band dBFS +
dbm_per_dbfs; noise in 34 kHz; clip = lowest input with clip fraction above 1e-4; range = highest linear input minus noise):

| Setting | offset_db | dbm_per_dbfs | noise (dBm / 34 kHz) | clip input (dBm) | linear range (dB) | residual (dB) | points |
|---|---|---|---|---|---|---|---|
| AMP=0,LNA=8,VGA=40 | -39.80 | -32.85 | -85.5 | > -58 | 27.2 | 0.14 | 3 |
| AMP=0,LNA=16,VGA=20 | -28.03 | -21.37 | -83.3 | > -58 | 25.0 | 0.13 | 2 |
| AMP=0,LNA=16,VGA=40 | -48.06 | -41.03 | -92.9 | > -58 | 34.6 | 0.12 | 5 |
| AMP=0,LNA=24,VGA=20 | -35.83 | -28.95 | -90.5 | > -58 | 32.1 | 0.13 | 4 |
| AMP=0,LNA=24,VGA=40 | -55.75 | -48.78 | -98.8 | > -58 | 40.4 | 0.16 | 6 |
| AMP=0,LNA=32,VGA=20 | -43.98 | -37.00 | -97.5 | > -58 | 39.1 | 0.16 | 6 |
| AMP=0,LNA=32,VGA=40 | -63.90 | -56.96 | -102.0 | -60.04938113721683 | 37.6 | 0.15 | 5 |
| AMP=0,LNA=40,VGA=0 | -31.63 | -25.48 | -87.8 | > -58 | 29.4 | 0.18 | 3 |
| AMP=0,LNA=40,VGA=20 | -51.66 | -44.73 | -101.8 | > -58 | 43.5 | 0.16 | 7 |
| AMP=0,LNA=40,VGA=40 | -71.54 | -64.59 | -102.9 | -68.29195501050722 | 30.5 | 0.16 | 3 |
| AMP=14,LNA=16,VGA=20 | -28.02 | -21.34 | -83.2 | > -58 | 24.8 | 0.13 | 2 |

Settings with LNA 0-8 and VGA 0-20 have no usable range (the signal does not reach 10 dB above the 8-bit floor at -58 dBm input). Uncertainty of
the reference setting (AMP=0, LNA=40, VGA=20) 0.33 dB (root sum of squares of the Lime level reproducibility 0.29 dB and the fit
residual 0.16 dB); the FSU absolute level is not included: the manual's channel-power section states "< 0.3 dB (95 %)" for the RMS detector, a
general statement, not a data-sheet value (with it: 0.45 dB). Valid for 144.925 MHz (+-1 MHz), 250 kS/s and the settings listed.

Findings: (1) the HackRF RF amplifier has no effect: AMP=14 gives the same levels and noise as AMP=0 (offsets -28.02 / -28.03 dB), checked
again receive-only with SoapySDR (set before and during streaming) and with `hackrf_transfer -a 1` (wideband noise -40.2 dBFS either way): not
fitted or defective on this clone. (2) Noise floor about -102 dBm in 34 kHz at LNA 40 (VGA 20 -> 40 lowers it by only 1 dB, so the analog front
end dominates): noise figure about 27 dB (-128.7 dBm thermal), 17 dB worse than the 10 dB assumed in `docs/onair-evaluation.md` section 5
(noted there). The recorder writes the matching entry into the metadata (`sounder:calibration`); the report gives absolute power only when the
run's receiver and gain setting are calibrated.

Phase-0 check (procedure phase 0, via RF2): sounder v0 at TX gain 52 (input -58.05 dBm by the FSU), HackRF LNA 40 / VGA 20, 30 s
(`analysis/results/phase0_hackrf_0014`): 1501/1501 frames, header CRC 100 %, SNR median 38.4 dB (Es/N0), SINR eq15 34.9 dB, CFO -115 Hz (-0.8 ppm,
SFO +0.78 ppm), absolute level -58.1 dBm by the calibration. The SNR is about 6 dB below input minus noise (44 dB): transmitter EVM / 8-bit
receiver, the chain cap of about 40 dB noted in the evaluation plan. Example report with this run: `analysis/results/onair_example_loopback/`.


## RTL-SDR receiver: calibration, drift, phase 0, listen-before-talk (task 0016, 2026-10-18)
Chain: Lime -> RF2 -> FSU cable -> Homemade1 -> 48.5 dB -> RTL-SDR (R820T, 8-bit), 144.925 MHz, 250 kS/s, signal at -75 kHz. Results: `analysis/rx_calibration_rtlsdr.json`, `bench/results/rx_cal_receiver_20261018T210426Z`, `analysis/results/rtl_drift_20261018T203154Z/drift.json`, `analysis/results/phase0_rtlsdr_0016/` (logs `phase0_rtlsdr_0016.*.log`), `analysis/results/onair_phase0_rtlsdr/report.md`.

Calibration per tuner gain (noise in dBm in 34 kHz; noise figure = noise + 128.7; clip = lowest input with clipping; linear range above the noise):

| Tuner gain (dB) | Noise (dBm) | NF (dB) | Clip input (dBm) | Linear range (dB) |
|---|---|---|---|---|
| 8.7 | -89.0 | 39.7 | none up to -54 | 34.8 |
| 14.4 | -92.4 | 36.3 | none | 38.3 |
| 19.7 | -98.0 | 30.7 | none | 43.8 |
| 28 | -106.0 | 22.7 | -54.1 | 48.1 |
| 33.8 | -111.3 | 17.4 | -62.5 | 45.0 |
| 38.6 | -115.2 | 13.5 | -66.3 | 45.2 |
| 49.6 | -116.5 | 12.2 | -66.3 | 46.5 |

Tuner 0: no usable range. Fit residual 0.20-0.27 dB; uncertainty of the reference setting 0.40 dB (Lime level reproducibility 0.29 dB and residual); the FSU absolute level is not included (manual: "< 0.3 dB" as a general statement). The noise floor with the Lime isolated (switch on term) is the same (-52 to -54 dBFS): the dongle's own noise, set after the tuner (hardly any change in dBFS from tuner 19.7 to 49.6). The noise figure is about 12 dB, not the 5 dB assumed in `docs/onair-rtlsdr-plan.md` (superseded); ranges there become 0.45 times (table in `docs/onair-evaluation.md` section 5). Recommended gains: valley / weak signals 49.6 (38.6 if strong out-of-band stations overload it, 1.3 dB worse); listen-before-talk 49.6; short range 8.7-19.7 (20 dB pad if the input may exceed about -50 dBm).

Frequency and drift (Lime CW at 144.935 MHz, one reading per minute, 30 min, after a cold start by USB replug): +30.63 ppm at the start, minimum +28.96 at 3 min, +30.17 at 10 min, +30.36 at 30 min against the Lime (Lime -1.14 ppm against the FSU, so about +29.2 ppm against the FSU); span 1.67 ppm; at most 1.9 Hz/s in the first minutes, below 0.1 Hz/s after 10 minutes. Warm-up of 20 minutes confirmed. Earlier value +30.8 / +30.9 ppm (task 0009) is consistent. The dongle was dead at first (R820T "PLL not locked" and constant ADC values) and worked after a USB replug; the "PLL not locked" line also appears on a working dongle at start-up and is harmless: if a recording is flat or its RMS is near the DC value, replug (in the procedure).

Recorder default decided: `analysis.record` and `analysis.rx_v1 --device` use `--ppm 30` for the RTL-SDR (relative to the Lime, the transmitter on air; residual CFO about -100 Hz) and 0 for the HackRF; `--ppm` stays overridable (`--ppm 0` switches the correction off); the applied value is stored as `sounder:ppm` in the metadata (test `tests/test_record.py`). Sample-clock error found by the analysis: 32.1 ppm with `--ppm 0`, 17.9 ppm with `--ppm 30` (the driver's correction acts partly on the sample rate); the analysis tolerates both (all frames decoded) and tolerates CFO up to +-5 kHz (worst case without correction -4.6 kHz with up to 4 Hz/s drift in the first minutes).

Phase 0 (tuner 38.6, input about -70 dBm, TX gain 40):

| Run | Result |
|---|---|
| sounder v0, `--ppm 0` | 1501/1501 frames, SNR 42.1 dB, SINR eq15 33.8 dB, 1-tap 25.8 dB, CFO -4612 Hz (std 36 Hz, drift 3.8 Hz/s in 30 s), SFO 32.1 ppm |
| sounder v0, `--ppm 30` | 1501/1501, SNR 42.8 dB, eq15 35.7 dB, CFO -103 Hz |
| frame v1 QPSK 1/2 at 7.075 k | 80/80 headers, 79/79 payload, PER 0, CFO -4.47 kHz (the narrow preamble copes with the offset) |
| frame v1 16-QAM 3/4 at 28.3 k | 352/352, PER 0 |
| frame v1 64-QAM 5/6 at 28.3 k | 400/400, PER 0, 0 bit errors (header SINR 35 dB) |

Absolute level -68.8 / -69.1 dBm against -70.0 dBm expected (operating-point table minus chain loss): 0.9-1.2 dB, more than the stated 0.4 dB uncertainty but within the Lime's level scatter in the chain measurement (1.1 dB span). Limit: the reference is the Lime level, not an FSU reading at that moment; an FSU reading at the time of the calibration would remove it. Finding: the 1-tap SINR (25.8 dB) is far below the equalized one and the run-level delay spread is 1.6-2.1 us on a cable; the HackRF phase 0 gives the same (25.7 / 34.9 dB, 1.6 us), the loopback without the filter does not (30.4 / 40.8 dB, 0.0 us): the dispersion of the Homemade1 filter, which is in the antenna path as well, so on-air delay spreads have a floor of about 1.6 us from the transmitter side (`docs/onair-evaluation.md`).

Listen-before-talk (part 3, commit 808cc72, `sounder/lbt.py`): the detection threshold of the listening device is its calibrated noise floor at the gain setting plus a 10 dB margin; an on-air run is refused above `--lbt-max-threshold-dbm` (default -105 dBm in 34 kHz) and for an uncalibrated device or setting (`--lbt-allow-uncalibrated`, logged). RTL-SDR at tuner 49.6: -106.5 dBm, passes; at 38.6: -105.2 dBm, refused; HackRF (-101.8 + 10 = -91.8 dBm): refused. `--lbt-device manual --lbt-manual-confirmed "text"` with a 60 s wait for the case of no suitable receiver at the transmitter. `--lbt-gain` defaults to 49.6 (it was 25, which selected the 28 dB step and was refused). Tests with fake devices (`tests/`). The laptop run with the RTL-SDR is for the owner.

## New bench PC, re-cabling and dress rehearsal (task 0017, 2026-10-21)
New PC (Ubuntu, Python 3.14.4, SoapySDR 0.8.1, LimeSuite 23.11.0). All devices found and the test suite passes; the HackRF is not
connected; `soapysdr-tools` (SoapySDRUtil) and `hackrf` (hackrf_info) are not installed (not needed by the code). Found and fixed: the
SoapySDR Python bindings on this PC match no device when `SoapySDR.Device()` gets a plain dict (`make() no match`); all device opens now
go through `sounder/soapy.py` (SoapySDRKwargs). Without that fix no recorder and no Lime TX could open on the new PC.

Re-cabling by the owner (docs/hardware/bench-switch-setup.md): RF1 = new cable to the FSU, RF2 = about 48 dB chain to the Lime RX,
RF3 = Homemade1 + antenna, RTL-SDR on its own antenna. Verified with a conducted CW (TX gain 40): the port with byte 0x01 (RF1) reaches
the FSU, byte 0x02 does not; `bench/switch.py` paths swapped accordingly (`fsu` = 0x01, `loopback` = 0x02).
- New fsu path (RF1 + new cable): table Lime power minus FSU channel power 0.58 / 0.85 / 1.31 / 1.03 dB at gains 20 / 30 / 40 / 50,
  mean 0.94 dB (`bench/results/fsu_path_rf1_20261021T194934Z`), now `INSERTION_LOSS_DB["fsu"]`; the FSU reads 0.2-0.9 dB more than the
  old RF2 + Homemade1 path did. The old fsu-path tools (operating point, spurious, filter sweep, rx_calibration) assume Homemade1 in
  that path: do not rerun them on this cabling.
- TX DC null re-measured (`bench.rs_measure --steps dcnull`, 144.88 and 144.925 MHz, `bench/results/20261021T200136Z`,
  `...T200355Z`): -55 to -66 dBc, offsets within 0.01 of the stored ones (board unchanged). `sounder.tx --mode cw --conducted` at gain 50,
  144.88 MHz: LO -51 to -58 dBc, image -41 dBc, i.e. the on-air transmit path is clean.
- Loopback artefact (bench only): with the RX configured on the same chip (`sounder.loopback`), the stored DC offset leaves the TX LO at
  about -4 dBc in the gaps (uncorrected: -17 dBc; switch at term: nothing at that level, so it comes out of the TX port). With
  `--calibration driver` the gaps are 36 dB below the bursts. Old PC: loopback SINR ceiling 28-29 dB with the stored offset. Not pursued
  (not on the on-air path); loopback runs on this PC use `--calibration driver`.

Dress rehearsal: `sounder.loopback --conducted --frame v1 --payload-mode ladder --ladder-rates 28300,14150,7080 --payload-bytes 250
--tx-gain 50 --calibration driver --duration 120`, then `analysis.field_check` on the recording (`analysis/results/field_rehearsal_0017`):
862 bursts, header CRC 100 % in all 33 mode/rate cells, SNR 16.4 dB (loopback ceiling with driver calibration), PER 0 up to 16-QAM 5/6
at every rate, 64-QAM 2/3 PER 7-20 %, 64-QAM 3/4 and 5/6 fail: as expected at 16.4 dB SINR (64-QAM 2/3 needs 16.7 dB for PER 10 %).
Best sustainable mode 16-QAM 5/6 at 28.3 k, 32.7 kbps (correct choice over 64-QAM 2/3 at PER 7 %, 32.6 kbps). Decode time 87.5 s for
120 s (preliminary table after 28 s); a 120 s synthetic ladder at 28.3 k (1243 bursts) takes 74 s, preliminary at 29 s. With the LO-impaired
recording the burst detection produced many false candidates and the decode took 284 s.

## SoapySDR access path, RX DC state, 64-QAM in the loopback (task 0018 parts 0, 2, 3, 2026-10-22)
Part 0 (access path). Every value written through SoapySDR in the loopback configuration was read back (TX/RX sample rate,
frequency and components, antenna, overall and per-element gains, TX DC offset at four values, TX IQ balance at two values, stream MTUs):
all agree to the PLL resolution (rate 2 mHz, frequency 0.6 Hz) or the register step (1/127); the TX gain minimum reads -6 dB where the range
says -12 (as on the old PC). Compared with the old-PC loopback runs (`bench/results/loopback_runs_20261013`): same sample rate, frequencies,
antennas, firmware 10 / gateware 2.6, LimeSuite 23.11.0, `OVERSAMPLING` 0, analogue bandwidth reported -1; different only the operating
point (old TX gain 64 = PAD 52 + IAMP 12, RX gain 50 = TIA 12 / LNA 30 / PGA 8, 30 dB; now TX 50 = PAD 50 + IAMP 0, RX 30 = TIA 0 / LNA 30 /
PGA 0, 48 dB). The read-back TX IQ balance differs from the written 1+0j after every stream start, on the old PC as well (driver
calibration at activation). Routes: `SoapySDRUtil --find` and `--probe="driver=lime"` (CF32/CS12/CS16, native CS16, full duplex),
`LimeUtil --find` / `--info` (library v23.11.0+dfsg-4), `SoapySDR.Device.enumerate()` and `sounder.soapy.open_device` all reach the board;
`SoapySDRUtil --args="driver=lime" --rate=226400 --direction=RX` streams (running average 0.22 Msps including start-up). Old way:
`SoapySDR.Device({"driver": "lime"})` and `Device.make(dict)` fail with `make() no match` because these SWIG bindings dispatch a dict to
the `make(vector<Kwargs>)` overload (`Device({})` returns a tuple); the string `"driver=lime"` and `SoapySDRKwargs` work. Nothing else is
mis-marshalled; no fix beyond `sounder/soapy.py` was needed (test with fakes: `tests/test_soapy.py`).
CW through the loopback (TX gain 50, RX gain 30, driver calibration, 20 s, tone at +10 kHz): SNR 67.5 dB in 1 kHz and 52.1 dB in 34 kHz,
phase residual 0.6 mrad rms with no jump, amplitude steady to 0.02 dB, no overflow or underflow, samples against wall clock 1.000006;
`timeNs` makes one 428 ms step after the first three chunks (stale FIFO contents before activation, inside the 0.5 s that
`sounder.loopback` discards) and is regular afterwards. The access path is therefore fine.

Part 2: Lime RX DC corrector after opening: mode True (automatic correction on), offset 0j; RTL-SDR: mode False, no offset value. Now
written into the SigMF metadata (`sounder:rx.dc_offset_mode` / `dc_offset` in the loopback, `sounder:rx_dc` in the recorder).

Part 3 (64-QAM in the loopback, 20 s ladder runs, 5 bursts per mode, driver calibration):
| Run | burst level | payload SINR (QPSK / 16-QAM / 64-QAM) | LO line at the signal centre (re in-band power) |
|---|---|---|---|
| TX 50, RX 30 | -25 dBFS | 16.7 / 16.7 / 16.9 dB | -15.7 dB |
| TX 60, RX 30 | -15 dBFS | 12.0 / 12.2 / 13.6 dB | -11.0 dB |
| TX 50, RX 20 | -33 dBFS | 7.4 / 8.8 / 9.1 dB | -4.1 dB |
| TX 50, RX 40 | -14 dBFS | 7.5 / 8.5 / 8.8 dB | -4.0 dB |
| TX 50, RX 30, gap 0 | -23 dBFS | 8.0 / 8.9 / 9.1 dB | -5.4 dB |
| TX 50, RX 30, gap 100 ms | -26 dBFS | 8.9 / 9.7 / 10.1 dB | -4.9 dB |
| sounder v0 continuous QPSK / 64-QAM | -25 dBFS | eq. SINR 32.8 / 24.9 dB (the v0 analysis fits a constant offset) | -22 dB |
Neither the TX gain nor the RX gain nor the gap explains the SINR: it follows the level of the TX LO line at the signal centre, which the
driver calibration leaves at a different value at every stream start (-4 to -16 dB here). Proof: subtracting the constant line from the
recordings (amplitude estimated per 0.5 s at the signal centre) gives payload SINR 27.1 / 26.7 / 30.0 dB and 64-QAM 5/6 at PER 0 (10/10,
10/10, 15/15 bursts) for the runs RX 40, RX 30 and gap 0. The 64-QAM loopback limit is therefore effect 3 of `docs/hardware/lime-dc-offset.md`
(TX LO in the band in the TX+RX configuration) combined with a v1 receiver that does not estimate a constant offset; it is not the access
path, the gain, the gaps or the new PC's USB chain. The on-air path (TX only, stored null) has -51 to -58 dBc and is not affected. Stopped
here (time box); open decision for the planning assistant: per-burst constant-offset estimate in `rx_v1` (would make loopback 64-QAM
tests independent of the driver calibration), or loopback 64-QAM tests only after removing the line offline.

## All cores (task 0018 part 1, 2026-10-22)
`modem.parallel` in every script with `--jobs` (default all usable cores, `MODEM_JOBS` overrides; hard-coded 4 and `ProcessPoolExecutor(1)`
removed), `analysis.field_check` decodes its 10 s windows in parallel (memmap per worker, 1 s overlap, de-duplication by start sample),
`analysis.v1_sweep_sim` sends the chunks of all Es/N0 points of a configuration to the pool at once, and the Monte-Carlo loops in `sim/`
(fading_run/fading_coded, fading_abstraction, rc_sweep, rc_base_compare, rc_tune2, interleaver_check, trace_rc, run3, uhf) run as cells with
one seed each; new results go to `_par` / `part_par` files, committed results untouched. Timings on this PC (4 cores, Lime idle), CPU use
sampled every second (mean over all cores / least busy core):
| Script (size) | --jobs 1 | all cores (4) | CPU at 4 jobs | result jobs 1 vs 4 |
|---|---|---|---|---|
| `analysis.field_check` (120 s rehearsal recording, 862 bursts) | 90 s | 33 s | 96 % / 88 % | `bursts.csv` identical |
| `analysis.v1_sweep_sim --frames 100 --configs ack` | 93 s | 36 s | 95 % / 90 % | `points.csv` identical |
| `sim/rc_sweep.py 13.4` | 108 s | 31 s | 99 % / 98 % | identical |
| `sim/fading_abstraction.py` | 114 s | 40 s | 100 % / 100 % | identical, and identical to the committed `abstraction_params.json` |
| `sim/interleaver_check.py` | 52 s | 17 s | 97 % / 94 % | identical |
| `sim/run3.py ALPINE 100 15` | 20 s | 8 s | 100 % / 100 % | identical |
At `--jobs 1` one core is busy (31 % of the machine). The field_check target of a quarter of 87.5 s (22 s) is not reachable with 4 cores
(a perfect 4x from 90 s is 22.5 s); the windows' overlap costs about 12 % redundant decoding, and smaller windows (5 / 7.5 s) were slower
(37 / 35 s). Comparison with committed results (reduced or full runs at --jobs 1, new seeds): fading_run QPSK 1/2 PER10 within 0.4-0.5 dB
(about 1 sigma at 450 packets), rc_sweep 13.4 goodput within 1-2 %, rc_base_compare mean 0.05 kbps, interleaver_check within noise, run3 QAM
SINR within 0.1 dB and OFDM identical. `analysis.snr_sweep` drives hardware and keeps recording serial (its analysis pool uses jobs - 1).

## TX LO null in the loopback (task 0019 part 1, 2026-10-23)
Cause found in the second hypothesis (15 minutes each, CW at +10 kHz, TX gain 50, RX gain 30, stored null, LO line measured against the
tone in the loopback recording): (A) as before: line +1.1 dBc, TX DC register unchanged after setup and activation (stored value), TX IQ
balance read back 0.92-0.02j instead of 1+0j; (C) the stored offset written again after both streams were active: -9.1 dBc, then -4.6 dBc,
so the order is not the cause; (B) RX stream set up with `skipCal=true`: -40.1 dBc, IQ balance stays 1+0j. LimeSuite calibrates the RX at
stream activation with the TX as test source and leaves the TX in a different state (not visible in the DC register read-back). The
policy never calibrates the RX, so the loopback now always sets up the Lime RX stream with `RX_STREAM_ARGS = {"skipCal": "true"}`
(`sounder/lime.py`; used by `sounder.loopback` and `sounder.emu_radio`); no self-null mode was needed. Acceptance, three 20 s ladder runs
(5 bursts per mode, 250 B, TX gain 50, RX gain 30, default `--calibration stored`, each a new stream start), decoded with the receiver of
task 0018 (no offset term): payload SINR 35.7-36.3 dB in every modulation, header SINR 34.9-35.2 dB, PER 0 in all modes, 64-QAM 5/6 10/10
in each run. This is above the old PC (41 dB SNR, 41 dB equalised SINR there with the v0 analysis that removes an offset; 28-29 dB v1
ceiling in the hardware sweeps). With the old code path (RX calibration on, driver calibration) three new runs gave 17.7-22.5 dB, and 26.5-
28.9 dB after the line was removed offline.

## Constant-offset term in the v1 receiver (task 0019 part 2, 2026-10-23, no hardware)
The TX LO line is a constant complex offset in the symbol domain after equalisation and gain division (also with a residual CFO ramp or
fading), not in the equalizer output. Candidate (a), the post-hoc mean of (equalised - reference) over the known symbols, fails alone: the
line corrupts the LS training (noise estimate, ridge, taps); synthetic payload SINR at 32 dB Es/N0 with a line of -15 / -12 / -8 dB re
burst power was 22 / 19 / 14 dB (64-QAM 5/6 mostly lost) against 31 dB clean. Candidate (b) is used: a constant regressor in the LS
training (column 1 for training and pilot rows, since the pilot rows are divided by the tracked gain; every tap count tried with and
without it and accepted by the leave-one-out error with a 10 % margin, `rx_v1_eq.CONST_TOL`), gain re-tracking after the first pass and a
fixed-window pilot refinement of the payload offset (switches `rx_v1.OFFSET_LS`, `OFFSET_POST`). Synthetic (250 B, Es/N0 32 dB, static
3-tap ALPINE-like paths): SINR 30.5-31.2 dB for QPSK and 64-QAM with the line at -25 / -15 / -12 / -8 dB, before the channel (fading with
the signal) and after it, clean 31 dB; old receiver 23.8 / 15.0 / 12.7 / 10.0 dB QPSK and 64-QAM lost from -15 dB. Header SINR at -8 dB
28-29 dB (clean 35). Clean case: PER at the thresholds (AWGN, 300 bursts, paired seeds, +-0.02) QPSK 1/2 at 3.2 dB 0.157 off / 0.160 on,
64-QAM 5/6 at 19.2 dB 0.100 / 0.100, mean SINR identical to 0.01 dB; ALPINE fd 13.4 Hz QPSK 1/2 250 B at 14 dB 0.100 / 0.100 (150
bursts); 2 kB bursts unchanged (not run at their own 10 % point). Without the 10 % margin the clean case lost 0.2-0.3 dB. Limitation: a leak
that does not fade combined with emulated fading (loopback with `--emulate`) is only partly recovered (QPSK at 14 dB: PER 0.27 against 0.10
clean; a line faded with the signal, as on the air, gives 0.12); a second, gain-shaped regressor would be needed. 64-QAM 5/6 in ALPINE at
13.4 Hz has a PER floor of about 0.65 with this receiver (unchanged).
Real loopback recordings (payload SINR QPSK / 64-QAM, old receiver to new): line_tx50_rx30_gap20 22.5 / 22.8 to 29.2 / 29.2,
line_tx50_rx40_gap20 21.1 / 21.3 to 27.2 / 27.2, line_tx50_rx30_gap0 17.7 / 18.0 (64-QAM 5/6 6/15) to 27.1 / 27.2 (15/15); the offline
line-removed versions 28.9 / 27.0 / 26.9 to 29.2 / 27.2 / 27.1 dB; clean TX-nulled runs (part 1) 35.9 to 36.3-37.2 dB. The task 0017
rehearsal recording (driver calibration, line present) now gives payload SINR 26.6 dB and 64-QAM 5/6 at 28.3 k as the best sustainable
mode (PER 0, 37.4 kbps) instead of 16-QAM 5/6 at 16.4 dB; `field_check` time on 4 cores unchanged (33.8 s). Tests:
`tests/test_rx_v1_offset.py`; suite 337 passed, 1 skipped.

## Rehearsal repeated with the loopback default (2026-10-23)
`sounder.loopback --conducted --frame v1 --payload-mode ladder --ladder-rates 28300,14150,7080 --payload-bytes 250 --tx-gain 50
--rx-gain 30 --duration 120` (default `--calibration stored`, Lime RX with skipCal) and `analysis.field_check` with the receiver
offset term off (ADR 0021), results refreshed in `analysis/results/field_rehearsal_0017`: 864 bursts, header CRC 100 %, SNR 45.2 dB in
34 kHz, PER 0 in all 33 mode/rate cells, payload SINR 33.7-36.8 dB, best sustainable mode 64-QAM 5/6 at 28.3 k (37.4 kbps); decode 29 s
on 4 cores. The ladder, the per-mode table and the best-mode line are verified over the whole ladder.

## D1 first light, 2026-10-23 (owner's field test, RTL-SDR on the laptop, tuner 19.7, ppm 30, 250 kS/s; data in `analysis/results/field_d1_20261023`)
Setup (owner, 2026-10-23): TX -20 dBm at the antenna port (`--power-dbm -20`), TX antenna Retevis RHD-771 about 10 m high indoors; 3 m test indoors among PCs and network equipment; 30 m test with one brick wall between TX and RX, RX antenna Diamond SRH-519 at 0.7 m (table in the garden). Ladder scan, 250-byte bursts, 28.3 ksym/s, callsign OE3TEC in every header, `analysis.field_check` (laptop, 8 jobs, decode 44 s / 38 s for 120 s).
| Site | Bursts / header CRC | SNR 34 kHz (median) | Burst level | Payload SINR | PER 0 in modes | Best sustainable mode |
|---|---|---|---|---|---|---|
| 3 m | 1245 / 100 % | 39.0 dB | -52.4 dBm | 28-29 dB (5th percentile 25 dB) | all 11 (QPSK 1/2 ... 64-QAM 5/6; 110-120 bursts per mode) | 64-QAM 5/6 at 28.3 k, 37.4 kbps |
| 30 m | 1260 / 100 % | 18.4 dB | -76.6 dBm | 19.0 dB (5th/95th percentile 18.0 / 20.1), std 0.6 dB over 120 s | 9 of 11; 64-QAM 2/3 PER 0.8 % (1 of 120), 64-QAM 5/6 PER 23 % (27 of 117) | 64-QAM 3/4 at 28.3 k, 36.3 kbps |
Observations
- **D1 is met:** all 11 modes decode over the air at 3 m, header CRC 100 % at both sites, the best mode at 3 m equals the bench result (64-QAM 5/6, 37.4 kbps).
- The 30 m result agrees with the lab thresholds: 64-QAM 5/6 fails at 19.3 dB SINR (PER 23 %), 64-QAM 3/4 and 2/3 pass. The link is static (SINR std 0.6 dB); the receiver follows a carrier-frequency drift from -328 to -90 Hz in 120 s (RTL-SDR warm-up, about 2 Hz/s, as measured before).
- **Path loss against free space** (-20 dBm at the port, antenna gains taken as about 0 dBi, filter and cable 0.2-0.5 dB): 3 m: 32.4 dB against 25.2 dB free space, i.e. 7 dB extra (indoors); 30 m: 56.6 dB against 45.2 dB, i.e. 11 dB extra, with one brick wall in the path. That is close to free space plus the wall: **D1 does not show a distance slope** (wall and indoor/outdoor differ between the two sites), and it does not contradict the free-space table of the runbook. The slope has to come from D2 (several distances on one line-of-sight path).
- The receiver noise floor in 34 kHz (same tuner 19.7) was 3.6 dB higher at the 3 m site (-91.4 dBm against -95.0 dBm): interference from the PCs and network equipment in the room (owner's experience from other tests). Together with the in-burst impulsive interference this explains why the equalised SINR (28 dB) is 11 dB below the SNR (39 dB) at 3 m; it is not a modem limit. Not proven; an outdoor 3 m repeat would show it.
- At 3 m the equalised SINR (28 dB) is 11 dB below the SNR (39 dB), irrelevant for the ladder (64-QAM 5/6 needs 21 dB). The sounder v0 recordings (`rec_rtlsdr_*`) give an RMS delay spread median of 0.65 us (3 m) and 9.6 us (30 m, 95th percentile 39 us); at the 34 kHz resolution values below about 10 us are rough.
- Not recorded yet: positions (no GPS), site name/note in the files (the setup above comes from the owner's message).

D1 transmit log check (`logs/onair.jsonl`, planning update 18): 12 sounder runs of 60 s (3006 frames each, -20 dBm at gain 42, 13:20-13:27 and 19:25-19:50 UTC) and three ladder runs of 180 s (19:54, 19:57 and 20:10 UTC; 1877 bursts each, 620 bursts per 60 s). The ladder runs at 3 m and 30 m sent 1245 bursts in the first 120 s; `field_check` found 1245 (3 m) and 1260 (30 m, recording started a few bursts earlier): every transmitted burst was detected and its header decoded. LBT was off, no errors, no early stops.
Switch confirmation: `rf3_antenna_path_confirmed` had been committed as true; a test guards that the committed default is false. It now lives in the untracked `bench/switch_config.local.json` (overrides the committed file, `tests/test_switch.py`).

## HackRF re-test (task 0020, 2026-10-24)
Setup: switch RF2 -> about 48 dB -> HackRF RF input (in place of the Lime RX), conducted; Lime TX CW at +10 kHz, stored null; HackRF via
SoapySDR at 2 MS/s, tuned 75 kHz above; input = Lime operating-point table - 49.3 dB (48 dB chain nominal + 1.32 dB switch RF2); noise with
the TX muted and the switch on `term`. libhackrf 2026.01.3 (0.9.2), SoapyHackRF 0.3.4, firmware git-6738085 (API 1.06), clock source
reported external (TCXO). Script and data: `bench/results/hackrf_retest_20261024/`.
Part 1 (AMP off then on, same LNA/VGA, two repetitions in alternating order, read-back logged): tone at TX gain 30 (-79 dBm input), AMP on
minus off: LNA 16 / VGA 20 +9.2 dB, 16 / 30 +13.7, 30 / 20 +11.6, 30 / 30 +13.9, 40 / 20 +13.9, 40 / 30 +13.9 dB (repetitions within 0.2 dB);
input-referred noise in 34 kHz AMP off -> on: -98.6 -> -110.9 dBm (LNA 30 / VGA 30), -103.4 -> -113.6 (40 / 20), -104.7 -> -113.9 (40 / 30).
`hackrf_transfer -l 30 -g 30 -a 0 / -a 1` (raw 8-bit, same analysis): tone -41.2 / -27.3 dBFS, +13.9 dB. **The AMP works.** AMP written
before setupStream, after activateStream, or first in the dict order of `analysis.rx_calibration.set_gains` (AMP, LNA, VGA): the same
+13.9 dB. Cause of the task 0014 result: not found in the code (its read-back logged AMP=14 and the levels equalled AMP=0, with the input
10-25 dB above the noise and unclipped); the difference is the old PC's software stack (libhackrf version not recorded then). The AMP=14
entries of 2026-10-18 in `analysis/rx_calibration.json` are replaced. Two findings on the way: (1) the HackRF LNA moves in 8 dB steps
(LNA 30 behaves exactly like 24, while the read-back says 30); (2) at 1 MS/s device rate, which `analysis.record` chose for 250 kS/s,
the noise is 3-5 dB higher than at 2 MS/s (LNA 40 / VGA 20: -98.5 / -110.5 dBm AMP off / on at 1 MS/s against -103.5 / -113.6 dBm at 2 MS/s,
same tone level within 1 dB): aliasing outside the baseband filter. The recorder, the listener and `rx_calibration` now use at least 2 MS/s
for the HackRF (`analysis.record.MIN_DEVICE_RATE`), and `analysis.record` honours `AMP=14` in `--gain-elements` (it used to write AMP=0
unless `--amp` was given). One noise reading in about 15 came out 40-50 dB too high (a transient; repeated).
Part 2 (AMP on, 2 MS/s, TX gain 0-64 in 4 dB steps, first clipped point = clip level): noise in 34 kHz / NF / clip input / linear range:
LNA 40 / VGA 20 -114.3 dBm / 14.3 dB / -57.2 dBm / 57 dB; 40 / 30 -114.8 / 13.8 / -69.3 / 46; 32 / 30 -114.2 / 14.5 / -61.8 / 52; 32 / 20
-111.1 / 17.6 / -49.0 / 62; 24 / 30 -111.7 / 17.0 / -53.5 / 58; 24 / 20 -104.8 / 23.9 / -45.6 / 59; 16 / 30 -106.2 / 22.5 / -45.6 / 61; 16 / 20
-97.9 / 30.8 / above -45.6 / 52. VGA 40 is unusable: the DC offset alone peaks at -8 to -13 dBFS and the ADC clips at -90 to -97 dBm input.
Absolute uncertainty about +-1.5 dB: with the same nominal chain the AMP-off reading at LNA 40 / VGA 20 (1 MS/s) gives 3 dB less negative
dBm per dBFS than the FSU-anchored entry of 2026-10-18; the chain end was not measured with the FSU (cabling change). With that anchor
every HackRF NF would be about 3 dB lower.
Part 3 (decision): RTL-SDR (tuner 49.6): -116.5 dBm, NF 12.2 dB, clips at -66.3 dBm, linear range 46.5 dB, +30 ppm corrected, drift 1.7 ppm
in 30 min. HackRF (AMP on, LNA 40 / VGA 20): -114.3 dBm, NF 14.3 dB (11.3-15.8 dB within the level uncertainty), clips at -57 dBm, linear
range 57 dB, TCXO -0.2 to -0.3 ppm, USB power and behaviour on the laptop not tested. The HackRF's NF is within 3 dB of the RTL-SDR's
(2.1 dB with the nominal chain, -0.9 to 3.6 dB within the uncertainty), and it has 9 dB more headroom with one setting for everything
beyond about 100 m. By the rule of the task (within 3 dB) the HackRF qualifies as the field receiver; because the margin depends on the
absolute level the A/B at one field site (`docs/field-runbook.md`, "A/B of the receivers") decides. Gain table by distance in the runbook.

## A/B of the receivers, 2026-10-24 (owner's field test; analysis by the planning assistant from `analysis/results/field_rec_*_20261024*/field_check.json` and `logs/onair.jsonl`)

**Invalid (task 0056):** the HackRF decode results of this section (header CRC 1.9 % / 54 %, no payload, the RTL-SDR / HackRF comparison of decode rates and best sustainable mode) rest on the HackRF recordings of 2026-10-24 with replayed buffers; see docs/hackrf-recording-gaps-0054.md. The power-based SNR and noise figures of that day (RTL-SDR -90.4 dBm, HackRF -93 dBm, site noise dominates) are not changed by replayed data and stay valid.
Site and setup as in D1 (30 m, same antennas; site name/note not recorded). Transmitter log: -35 dBm runs 20:02-20:09 UTC (aborted after 141 s and 18 s), then **-25 dBm** (gain 38) 20:09:24-20:18:00 and 20:18:05-20:21:55 UTC. Recordings: RTL-SDR 20:09:30 (tuner 49.6, ppm 30), HackRF 20:12:28 and 20:18:23 (AMP 14, LNA 40, VGA 20, as recorded).
| Receiver | Burst power | Noise power (34 kHz) | SNR | Header CRC | Best sustainable mode |
|---|---|---|---|---|---|
| RTL-SDR, -25 dBm | -80.8 dBm | -90.4 dBm | 9.0 dB | 100 % (1256) | 16-QAM 1/2, 26.2 kbps (QPSK all, 16-QAM 2/3 PER 16 %, 16-QAM 3/4 57 %, 64-QAM lost; SINR 12.5-13.4 dB) |
| HackRF run 1 (20:12), -25 dBm | -90.2 dBm | -93.0 dBm | -0.5 dB | 1.9 % | none (no payload decoded) |
| HackRF run 2 (20:18), -25 dBm | -107.6 dBm | -109.9 dBm | -1.7 dB | 54 % | none |
Observations
- **The noise at the antenna is far above both receivers' own floors:** RTL-SDR -90.4 dBm against its bench floor of -116.5 dBm (+26 dB), HackRF -93.0 against -114.3 dBm (+21 dB, run 1). Two independent receivers agree within 3 dB: site or near-field noise (laptop, USB, other electronics) sets the SNR. At D1 (tuner 19.7, floor about -95 dBm) the 30 m noise was -95.0 dBm, i.e. receiver-limited then; the site noise on 2026-10-24 is at least 5 dB higher than it could have been at D1 or the position differs. **Consequence: with this floor the free-space range table of the runbook (receiver-limited, -116.5 dBm) is about 25 dB too optimistic; at -10 dBm and 1 km the SNR would be near 0 dB.** Task 0021 (noise check) and a runbook section follow.
- The RTL-SDR signal level (-80.8 dBm) matches D1 (30 m path loss 55.8 dB against 56.6 dB at -20 dBm), so the transmitter and the path were as before.
- **The HackRF numbers are not a sensitivity comparison:** its signal is 9.4 dB (run 1) and 26.8 dB (run 2) below the RTL-SDR's for the same transmission, while the noise agrees within 3 dB in run 1. The bench noise figures differ by only 2 dB (14.3 against 12.2 dB). In run 2 signal and noise both fell 17 dB against run 1 with identical recorded gain elements: the effective gain or the antenna connection was not what the record says (compression by a strong signal, the amplifier not active, or a different cable/antenna are possible; not proven). The `.sigmf-meta` files of the three recordings (level figures, clipping) and the exact commands would show it. Owner's conclusion then: the HackRF stays a bench instrument; the RTL-SDR is the field receiver. **Superseded 2026-11-06 (owner, task 0057 item 6):** this conclusion rested on invalid data (replayed-buffer recordings of 2026-10-24, `docs/hackrf-recording-gaps-0054.md`). The HackRF is planned for over-the-air tests as the second station that can both receive and transmit; the A/B repeat with the fixed recorder comes before any on-air test that relies on its receiver (`docs/todo-later-tests.md` item 1); slow-test station (blind 49.5 ms, TX start 194 ms).
- RTL-SDR carrier-frequency offset after the ppm-30 correction: median -751 Hz (about -5 ppm) in the cold, against -175 Hz (3 m) and -332 Hz (30 m) on 2026-10-23: the crystal is lower in frequency when cold. The receiver estimates the offset in every burst (header CRC 100 %), so this needs no calibration and no change of `--ppm`; let the dongle run a few minutes before the first measurement.

## Site noise check (task 0021, 2026-10-25, no hardware)
`python3 -m analysis.field_check --noise-only [FILE | --device ...] [--duration 20]` (`analysis/noise_check.py`): noise in 34 kHz at the
signal offset in 50 ms windows (median, 90th and 10th percentile), in dBm through the recording's `dbm_per_dbfs` (or the calibration file),
the receiver's own floor for the gain setting (`noise_dbm_34k` of the calibration file), the excess and a verdict (below 3 dB
receiver-limited, above 6 dB site noise dominates), a "bursty" note when the 90th percentile is more than 6 dB above the median, the floor
slope in dB per 100 kHz and the narrow spurs (more than 10 dB above the local floor) with RF frequency within the recording's bandwidth
(DC spike reported separately). Output `noise_check.json` and, with `--site`, a site-card row. Tests with synthetic recordings
(`tests/test_noise_check.py`, 12 tests): receiver-limited, +20 dB site noise, marginal, spur frequency, DC spike, slope, bursts in 5 / 15 %
of the time (median within 1 dB), calibration fallbacks, site card, `--device` path; suite 352 passed. No real RTL-SDR recording was on the
bench PC (the A/B recordings are on the laptop); the Lime loopback rehearsal (continuous bursts) runs through but gives no verdict (no
receiver floor for the Lime, median = signal). Runbook: section "Noise check at each site" (antenna, then 50 ohm load, cures) and the range
table with SNR = received power - max(site noise, receiver floor), columns for the receiver floor and the -90 dBm site floor.
Real recordings (copied from the laptop on 2026-10-25), all made while the transmitter was on air. First run: the 50 ms median reads the
bursts (D1 3 m: "-53 dBm noise"), because the windows are longer than the 20 ms gaps. Added: the verdict uses the noise between the bursts
(10th percentile of 2 ms windows, bias-corrected for white noise: Gamma(k, 1/k) with k bins in 34 kHz); a signal without gaps (more than 6 dB
above a 20 kHz band 25-45 kHz beside the channel) uses that band; a signal more than 35 dB above the estimate gives no verdict (8-bit dynamic
range, signal skirts). Tests for both cases added (suite 355 passed). Results (`analysis/results/noise_rec_*`), noise in 34 kHz in dBm:
| Recording (UTC, TX power, receiver setting) | 50 ms median | between bursts | beside the channel | receiver floor | verdict |
|---|---|---|---|---|---|
| 2026-10-23 19:50, 3 m, -20 dBm sounder, RTL 19.7 | -53.5 (signal) | -53.3 (no gaps) | -89.9 | -98.0 | no verdict (signal 36 dB above) |
| 2026-10-23 19:57, 3 m, -20 dBm ladder, RTL 19.7 | -52.6 (signal) | -90.5 | -90.7 | -98.0 | no verdict (signal 38 dB above) |
| 2026-10-23 20:10, 30 m, -20 dBm ladder, RTL 19.7 | -76.8 | -94.2 | -95.6 | -98.0 | marginal (+3.8 dB) |
| 2026-10-23 20:14, 30 m, -20 dBm sounder, RTL 19.7 | -76.3 | -76.1 (no gaps) | -95.5 | -98.0 | receiver-limited (+2.4 dB) |
| 2026-10-24 20:09, 30 m, -25 dBm ladder, RTL 49.6 | -81.2 | -89.4 | -89.2 | -116.5 | site noise dominates (+27.1 dB) |
| 2026-10-24 20:12, 30 m, -25 dBm ladder, HackRF AMP 14 / 40 / 20 | -90.2 | -92.2 | -86.6 (spur 144.9186 MHz in the band) | -114.3 | site noise dominates (+22.1 dB) |
| 2026-10-24 20:18, 30 m, -25 dBm ladder, HackRF AMP 14 / 40 / 20 | -107.7 | -109.0 | -104.8 | -114.3 | marginal (+5.3 dB) |
Between-burst values agree with `field_check`'s noise (laptop) within 1 dB (-89.4 / -90.4, -92.2 / -93.0, -109.0 / -109.9 dBm). On 2026-10-23
the 30 m noise was at or below -94 dBm, close to the floor of tuner 19.7; on 2026-10-24 at the same site -89.4 dBm, i.e. at least 5 dB more
external noise that day. The HackRF's second run fell 17 dB in signal and noise together at the same transmit power and gains, so the
coupling of the receiving antenna changed between the runs (signal and external noise enter together); the transmitter's own noise is far
too small to explain a -90 dBm floor at 30 m (its LO leak in the gaps arrives at about -130 dBm). Spurs: the HackRF shows 18-21 narrow
spurs (strongest 145.0007 MHz, +20 dB; one in the channel at 144.8874 MHz), the RTL-SDR on 2026-10-24 one in the channel at 144.8945 MHz
(+14 dB, 8 bins wide) and two at 145.0035 / 145.0044 MHz on both days.

Owner's remarks on the A/B day (2026-10-25): (1) the LED lights near the test site were on on 2026-10-24 and off on 2026-10-23: cheap LED drivers are a typical source of broadband and comb noise in the 2 m band and fit the 5 dB or more higher noise on the 24th (the 23rd was close to the floor of tuner 19.7, so the real difference can be larger); not tested, a switch-on/off test with the receiver running decides (runbook, step 0 of the noise check). (2) The gain of the HackRF was changed between its two runs; both recordings carry the same read-back (AMP 14, LNA 40, VGA 20), so the change is not in the record: the exact command lines of the two runs (shell history) are needed to explain the 17 dB step; the noise check reads it as a change of the antenna coupling. Either way the HackRF runs are not a sensitivity comparison. (3) The owner will look at the waterfall in gqrx at every site before recording (step 0 added to the runbook). [**Invalid (task 0056):** rests on the HackRF recordings of 2026-10-24 with replayed buffers; see docs/hackrf-recording-gaps-0054.md. The 17 dB step between the two HackRF runs is not explained by either reading.]

Planning update 23 (2026-10-25): `docs/field-day-plan.md` written (D2-D5 commands, payload-rate choice: the three-rate ladder scan from about 1 km on, 180 s recordings; cycle times measured with the frame builder: 48 s for three rates, 10.5 s for 28300 alone). Task 0022: automatic position of stationary runs. HackRF runs 1 and 2 of 2026-10-24 used identical settings (owner checked the terminal), so the 17 dB step between them is not a gain change: antenna or cable coupling, or the position of the antenna.

## Owner's remarks on the A/B day (recorded 2026-10-25)
- The two HackRF runs of 2026-10-24 (20:12 and 20:18 UTC) used identical settings: the owner checked the terminal (AMP 14, LNA 40, VGA 20,
  same command), and the transmitter ran at -25 dBm in both. The 17 dB step in signal and noise between them is therefore not a gain
  change; it remains a change of the antenna coupling at the receiver (position, cable or connection).
- LED lights near the site were on on 2026-10-24 and off on 2026-10-23. This fits the higher noise on the 24th (30 m: -89.4 dBm against
  -94 dBm or less on the 23rd) but is untested. Runbook step 0 (gqrx look, switching the suspects on and off while watching the
  waterfall) settles it.

## Automatic site position (task 0022, 2026-10-25, no radio work)
`analysis.record` and `analysis.field_check` (also `--noise-only`) log the GPS tracker on UDP 5005 by default (`--gps-udp N` another port,
`--no-gps` off). At the start they wait up to 5 s for tracker datagrams and print `GPS: fix, N satellites, h_acc X m` or a warning; with
datagrams but no fix they wait up to 30 s with progress lines; a missing tracker, a busy port or junk datagrams never stop the run. Position
of a run = median of the usable fixes inside the recording interval (+-1 s): h_acc (median), spread (5-95 % of the north/east offsets),
fixes, satellites, median speed; `stationary` when the median speed is below 1 m/s and the spread below 15 m, else `moving` with start and
end. Distance and bearing (initial great-circle bearing from the receiver to the transmitter, clockwise from north) from
`bench/station.local.json` (untracked; `bench/station.example.json` shows the format with dummy values); the transmitter coordinates are
never written into results. Output: a report line, a `position` section in `field_check.json` / `noise_check.json`, and the site card
columns `latitude`, `longitude`, `distance_to_tx_m`, `bearing_to_tx_deg` plus `gps: stationary` / `gps: moving` in the notes; without
`--site` a live run is named `auto <UTC> <lat>,<lon>` (re-analysing an existing file without `--site` writes no card row). The site card is
written with CRLF line endings (the file was mixed, header and template rows LF; now CRLF throughout). Tests: `tests/test_site_position.py`
(31 tests with synthetic UDP datagrams on a free port: stationary, moving, no tracker, tracker without fix, missing station file,
`--no-gps`, distance/bearing north/south/east against dummy points, CRLF handling) and `tests/conftest.py` (free port, short waits,
no real station file or site card in tests); suite 386 passed, 1 skipped.

## First drive test 2026-10-25 (planning update 24)
Analysis from the committed JSON files and the TX log: `docs/field-results-20261025.md` (stationary Site A at -10 dBm: 16-QAM 2/3 at 28.3 k, 26.9 kbps; Site B at 0 dBm: 16-QAM 1/2 at 28.3 k, 24.4 kbps; outdoors the noise is receiver-limited, -115 / -110 dBm, at home indoors -84 dBm; port-to-port loss free space + 13-16 dB; mobile runs much worse). Recording-level analysis: task 0023.

## Task 0023: recording-level analysis of the drive test 2026-10-25
Tool: `python3 -m analysis.drive_test` (all cores through `modem.parallel`; tests `tests/test_drive_test.py`). It reads the seven range recordings and the four noise checks and writes `analysis/results/field_20261025/`: `results.json`, timeline / route plots for the five long-distance runs, failed-burst constellations and spectrograms for the two stationary runs, and one CSV per run with one row per sent burst (gitignored). Per sent burst it gives the TX counter, mode and rate from the ladder (10 bursts per mode, three rates, counter 0 at TX start), the status (found / header failed / lost), power, noise and SNR in 34 kHz from 2 ms blocks, GPS speed, height and distance. Noise is the median of the blocks inside the scheduled 20 ms gaps within +-5 s; the 10th percentile used by `field_check` falls into the signal during the long 7.08 k bursts. Burst power matches the `field_check` values within 0.05 dB. (Public repository: position, distance and height data and the timeline / route plots have been removed.)

**1. Speed and height.** The GPS speed agrees with the displacement per second (highway: median |difference| 0.05 m/s, p90 0.16 m/s). `analysis.gps.site_position` now also reports `speed_max_mps`, `speed_p90_mps`, `moving_fraction` (speed > 1 m/s), `duration_s`, `hmsl_median/min/max_m`, and `height_above_tx_m` when the station file has the new optional `tx_hmsl_m`. The heights and distances are not published.

| Run | Recording | Max / p90 speed | Moving |
|---|---|---|---|
| 124458 indoor home | 180 s | 2.8 / 1.2 m/s (indoor GPS noise) | 17 % |
| 133127 front of home | 180 s | 0.1 m/s | 0 |
| 134800 Site A | 180 s | 0.2 m/s | 0 |
| 140231 hill | 180 s | 21.0 / 15.9 m/s (76 km/h) | 96 % |
| 144135 Site B | 180 s | 0.1 m/s | 0 |
| 145252 Site B moving | 180 s | 5.5 / 4.7 m/s | 87 % |
| 150221 highway | 600 s | 27.6 / 25.6 m/s (99 km/h) | 57 % |

**2. Burst time line and losses.** Stationary runs: every burst was found and its header decoded (Site A 1244 of 1244, Site B 1196 of 1196, also both runs at home). Moving runs:

| Run | Sent | Found | Header failed | Lost |
|---|---|---|---|---|
| Hill | 1239 | 886 | 191 | 162 |
| Site B moving | 1198 | 1160 | 32 | 6 |
| Highway | 4137 | 537 | 156 | 3444 |

Every loss stretch of three or more bursts (hill 39 stretches with 245 bursts, Site B moving 4 with 18, highway 22 with 3531) has the signal below the noise inside the stretch (SNR -5 to -17 dB). That is path loss or shadowing, not interference. Only one highway stretch (3 bursts) has the signal present. The places:
* **Hill:** decoding stops on the last, shadowed part of the descent.
* **Highway:** bursts decode only on a short stretch at about 90 km/h. Before and after it the signal is below the noise; at the parked spot at the end the SNR was -17 dB, about 27 dB worse than at Site B.
* **Highway noise:** in the first 30 s the noise was about 9 dB higher (-103 dBm in the gaps, the same in the bursts).

Plots: the timeline and route plots are not published (they show the position of the transmitter).

**3. Fading.**
* **Stationary runs:** practically static. Burst power sigma is 0.9 dB (Site B) and 1.1 dB (Site A). The small-scale K factor (2 ms blocks relative to their 1 s mean) is 23-25 dB, and there are no crossings 3 dB below the median.
* **Moving runs:** large-scale variation (1 s means) has sigma 4.2 dB (Site B moving), 3.9 dB (highway) and 7.5 dB (hill, mostly the shadow on the descent). Small-scale sigma is 1.2 / 1.9 / 1.4 dB, with K 12.5 / 4.3 / 5.8 dB. The 1 % fade depth relative to the median is 3.3 / 4.6 / 3.5 dB, against 18.4 dB for Rayleigh.
* **Bias:** the small-scale numbers only include decoded bursts and blocks above 3 dB SNR, so deep fades are under-represented. With that caveat, the decoded parts look Rician with K about 4-12 dB, and the losses come from the large-scale (shadowing) part.
* **Doppler:** `analysis.doppler_check` needs the sounder v0 main taps and does not apply to v1 bursts. Instead, the CFO of each header was fitted against the expected radial Doppler from GPS speed, heading and the bearing to the TX (up to +-10 Hz on the highway). On the highway the fit lowers the CFO residual from 10.4 to 6.5 Hz rms, but the slope is 4.0, not 1. On the hill the slope is 1.5 and the residual barely changes. The header CFO estimate (about 10 Hz rms) is too coarse to confirm the Doppler; it is far inside what the receiver tolerates.

**4. AWGN does not explain the PER of the stationary runs; broadband impulses do.**
* **Method:** the predicted PER per burst comes from `onair_report.predicted_per` (sim/ratecontrol abstraction) at the burst's power SNR, flat channel. Bursts were then split into those with and without an impulse inside, counting only modes whose AWGN-predicted PER is below 1 %.
* **Site A:** 50 of 634 bursts with an impulse failed, 0 of 279 without. By rate, the PER with an impulse is 16 % at 28.3 k, 7.7 % at 14.15 k and 3.1 % at 7.08 k.
* **Site B:** 8 of 257 with an impulse, 0 of 400 without.
* **Moving runs:** the same split, 27 / 229 against 3 / 117 (hill) and 8 / 48 against 0 / 19 (highway).
* **What the failures look like:** at Site A the failed bursts have the same pilot SINR as the good ones (15-18 dB, close to SNR34 + 0.8 dB at 28.3 k, as AWGN expects). Each has 1-16 bit errors in one codeword, and the constellations show one to three isolated outlier symbols. The spectrograms show thin vertical lines across the whole +-40 kHz.
* **The impulses** are detected as 70 us blocks 12 dB above the median in both side bands at once (-100..-30 kHz and +30..+60 kHz). They are periodic at **10.85 Hz (92.2 ms)**: phase coherence 0.92 in the Site A noise check with the TX off, 0.53 in the Site A range run, 0.61 / 0.45 at Site B. Rates: 7.0-7.2 per second at Site A with the TX on and off, 2.4-3.2 at Site B, 8.1 (hill) and 9.2 (highway). Fewer are detected at front of home (1.6-1.8 per second, no clear period) and none indoors at home: there the noise is 30 dB higher and hides them.
* **Conclusion:** the same period at two sites far apart, with the TX on and off, means the source travels with the receiver.
* **Source: the car's ignition** (engine running during all runs, owner 2026-10-25; follow-up analysis in 10 s windows, owner's suggestion that the rate should follow the engine speed).
  * Standing with the engine idling (Site A, Site B, the parked end of the highway run): the period is stable for minutes, with the fundamental at 10.84 Hz and harmonics at 21.68 and 32.5 Hz. The shortest common interval is 46-47 ms, so the impulses come at 21.7 Hz with alternating strength.
  * Highway at constant speed: the frequency follows the road speed in proportion, 18.20 Hz at 88.7 km/h, 18.98 Hz at 92.3 km/h and 19.49 Hz at 94.7 km/h (0.205 Hz per km/h, a fixed gear). At 91.5 km/h the harmonics are 18.9, 37.7, 75.5 and 113 Hz.
  * While accelerating (highway entry, 45-83 km/h, and 20-35 s) the detector counts up to about 200 impulses per second.
  * Reading: spark ignition of a 4-cylinder four-stroke engine (two sparks per revolution), about 650 rpm at idle (21.7 Hz) and about 2265 rpm at 91 km/h (75.5 Hz). The smartphone hotspot (WLAN beacons every 102.4 ms = 9.77 Hz, not 10.84 Hz) does not fit.
  * The impulses are not visible in gqrx: a 70 us pulse 20 dB above the noise raises a waterfall line that averages tens of ms by much less than 0.1 dB.
* **Remedy:** engine off for stationary runs and noise checks (`docs/field-runbook.md`). For mobile runs, mount the antenna as far from the engine as possible (rear of the roof); an impulse blanker in `rx_v1` is an option for the mobile case.
* **What it costs:** at 28.3 k a 70 us impulse wipes out about two symbols. That costs up to 16 % PER in modes that AWGN says are error-free, and it is why the best stationary mode at 28.3 k stays at 16-QAM 2/3 (Site A) and 16-QAM 1/2 (Site B).
* **Higher-order modes:** at both sites the AWGN prediction is pessimistic near the threshold. At Site B 16-QAM 2/3 at 28.3 k measured 30 % against 89 % predicted, and 64-QAM 2/3 at 7.08 k measured 30 % against 90 %. So the abstraction is about 1 dB conservative there.
* **Not done here:** an impulse blanker in `rx_v1` is not implemented. It would be a receiver decision (zero the outlier samples before the equaliser; flag them as erasures to the decoder).

**5. Header detection limit.** The SNR here is taken over the 37 ms preamble + header. The header is sent at the base rate whatever the payload rate, so there is no rate dependence (the per-rate tables in `results.json` agree).
* **Stationary runs:** never near the limit; the lowest decoded header SNR was 8 dB (Site B).
* **Moving runs:** the header decodes in at least 90 % of bursts from +1 dB (hill, Site B moving) and from +2 to +3 dB on the highway. It decodes in about 50-60 % at -2 to -3 dB, and the lowest decoded headers are at -6 dB (1st percentile).
* **Header SNR 0 to 6 dB:** hill 207 of 211 headers OK (1 lost completely); Site B moving 368 of 369; highway 315 of 362 (39 lost completely, at 90 km/h).

**6. Spurs.** No narrow line 8 dB or more above the floor within +-25 kHz of the channel, in any of the seven range recordings or in the outdoor noise checks. The indoor noise check at home (123941) has two lines inside the channel: 144.8958 MHz (+10.6 dB) and 144.8728 MHz (+9.1 dB). That room is unusable anyway (-84 dBm). The 144.9993 MHz line of the front-of-home noise check is 119 kHz from the channel and outside this scan. No line coincides with lost bursts.

**7. Link budget from the recordings** (burst power from the 2 ms blocks with the recording's calibration; the same as the JSON values within 0.05 dB):

| Run | TX port | Burst power | Loss |
|---|---|---|---|
| Indoor home | 0 dBm | -68.8 dBm | 68.8 dB |
| Front of home | -10 dBm | -83.6 dBm | 73.6 dB |
| Site A | -10 dBm | -101.2 dBm | 91.2 dB |
| Site B | 0 dBm | -101.6 dBm | 101.6 dB |
| Site B moving | 0 dBm | -105.6 dBm (median) | 105.6 dB |
| Hill (decoded bursts) | -10 dBm | -107.2 dBm | 97.2 dB |
| Highway (decoded bursts) | 0 dBm | -108.5 dBm | 108.5 dB |

* **Along the moving runs the loss depends on position, not on speed.** On the hill it jumps by 20 dB where the road becomes shadowed; on the highway it is 10-13 dB worse than at the line-of-sight sites. Speed and position cannot be separated with these runs: the highway was decoded only at speeds over 60 km/h.
* **The working figure for line of sight stays free space + 13 to 16 dB.** Non-line-of-sight positions on the route are 25-30 dB above free space.
* **Ferrite and cables** (owner's decisions, item 8): the ferrite stays on and is not documented per run; the cables are not measured.

## Task 0024: impulse blanker with erasure weighting, offline prototype (2026-10-26)
Tools: `analysis/impulse_blanker.py` (detector, actions, real-data evaluation), `rx_v1.receive(..., erase=mask)` (new optional argument; `None` is bit-exact today's receiver, test), `sim/impulse_sim.py` (items 5 / 5b), `sim/interferers.py` (v1 neighbour, FM voice, AFSK 1200, CW). Tests: `tests/test_impulse_blanker.py` (8), `tests/test_interferers.py` (10). Results: `analysis/results/blanker_20261026/results.json` (real data, sweep) and `sim.json` (synthetic). The per-burst CSVs and the cached baseline decodes are gitignored.

**Detector.** It runs on the samples at the recording rate (250 kS/s RTL-SDR), before decimation and matched filtering. Two side bands are band-pass filtered (65-tap complex FIR) and their power taken in 40 us blocks. Conditions (task items i-v):
* (i) Both bands are at least 12 dB above their own 5 ms running median in the same block.
* (ii) Pulse shape: in each band the block is also at least 12 dB above the medians of the 300 us before and the 300 us after.
* (iii) Broadband: the two excesses agree within 10 dB.
* (iv) A band whose median is more than 6 dB above its floor (10th percentile over the 10 s window) is occupied. The other band is then used alone with 18 dB plus the shape condition; with both bands occupied the detector is off.
* (v) A 100 ms window in which more than 10 % would be blanked is not blanked.

Events closer than 100 us are merged, and each window is widened by a 40 us guard.

With the recording layout (channel 75 kHz below the dongle centre) the usable side bands are 25-37.5 kHz below the channel and 25-71 kHz above it. The lower band ends at the 0.45 fs edge, and the upper one stops 4 kHz short of the dongle's DC. The planned range of +-40 to +-100 kHz is therefore not available on these recordings; the synthetic tests use +-25 to +-100 kHz. Actions: none; blank (zero the samples in the windows); erase (blank, plus give the header and payload symbols within 2 symbols of a blanked sample the noise variance 1e6, so the Viterbi decoder treats them as erasures).

**Real recordings, threshold 12 dB, guard 40 us** (bursts matched by TX counter; "payload OK" out of the bursts with a valid header):

| Run (engine) | Header OK none / erase | Payload OK none / blank / erase | Erase: recovered / newly failed | Blanked (max per 10 s) | Events/s |
|---|---|---|---|---|---|
| Site A (idling) | 1244 / 1244 | 1036 / 1080 / 1113 | 78 / 1 | 0.09 % (0.11 %) | 6.4 |
| Site B (idling) | 1196 / 1196 | 806 / 825 / 827 | 21 / 0 | 0.03 % (0.04 %) | 2.5 |
| Hill (moving) | 886 / 897 | 411 / 454 / 459 | 49 / 1 | 0.10 % (0.25 %) | 7.6 |
| Site B moving | 1160 / 1162 | 532 / 555 / 556 | 24 / 0 | 0.04 % (0.07 %) | 3.0 |
| Highway (600 s) | 537 / 541 | 80 / 96 / 96 | 16 / 0 | 0.09 % (0.63 %) | 7.0 |
| Front of home, SNR 29 dB (car present) | 1225 / 1225 | 1225 / 1218 / 1225 | 0 / 0 | 0.02 % | 1.3 |
| Indoor home (noise -85 dBm) | 1216 / 1216 | 1092 / 1092 / 1092 | 0 / 0 | 0 | 0 |
| D1 3 m 2026-10-23 (SNR 39 dB, no car) | 1245 / 1245 | 1245 / 1245 / 1245 | 0 / 0 | 0 | 0 |
| D1 30 m 2026-10-23 (no car) | 1260 / 1260 | 1232 / 1232 / 1232 | 0 / 0 | 0 | 0 |
| Garden 2026-10-24 (noise -90 dBm, no car) | 1256 / 1256 | 706 / 706 / 706 | 0 / 0 | 0 | 0 |
| Two 40 s noise checks 2026-10-23 | - | - | - | 0 | 0 |

Best sustainable mode (PER 10 % or less), none to erase:
* Site A: 16-QAM 2/3 at 28.3 k, 26.9 kbps, to 16-QAM 3/4 at 28.3 k, 31.4 kbps (PER 0). With erasure every QPSK and 16-QAM mode up to 3/4 at 28.3 k and 14.15 k has PER 0, and 64-QAM 2/3-5/6 at 7.08 k goes from 10-24 % to 0.
* Site B: 16-QAM 1/2 at 28.3 k, 24.4 kbps (PER 6.7 %) to 26.2 kbps (PER 0).
* Hill: the best mode keeps its rate with half the PER.
* Site B moving and highway: limited by the signal level, not by the impulses. On the highway the blanker gains 16 payloads and 4-5 headers.

**Blank alone is not safe.** At high SNR, zeroed samples become confident wrong symbols: in the front-of-home run (29 dB) blank alone loses 7 bursts of 64-QAM 5/6, and in the synthetic 64-QAM cases it is worse than none (below). Blank + erase never lost a burst there.

No false alarms without the car: the detector found no event in the recordings of 2026-10-23/24 (D1 with the own signal at 39 dB, the noisy garden) or indoors. Engine-off recordings with the car at the site do not exist yet (they wait for the owner's new Site A data).

**Sweep** (threshold 9 / 12 / 15 dB, guard 20 / 40 / 80 us; Site A, hill, front of home; erase): Site A recovered 74-81, newly failed 0-2; hill recovered 43-49, newly failed 0-1; front of home 0 changes at every setting. Blanked 0.07-0.16 % of the samples. The result hardly depends on the parameters. Chosen: 12 dB / 40 us, the setting used for all runs and the synthetic tests; 12 dB / 20 us is as good (78 / 0 at Site A with 0.07 % blanked).

**Item 5, synthetic, cruise case.** Wanted v1 burst at SNR34 = threshold + 3 dB (threshold = 10 % PER of the flat-channel abstraction: QPSK 1/2 4.75 / -1.25 dB, 16-QAM 3/4 13.25 / 7.25 dB, 64-QAM 3/4 19.75 / 13.75 dB at 28.3 / 7.08 k). Impulses: 136 real waveforms from the Site A noise check (engine idling, TX off) at their recorded impulse-to-noise ratio, periodic at the given rate. 30 bursts per cell. PER none / blank / erase:

| Mode | 10 /s | 22 /s | 50 /s | 75 /s | 150 /s |
|---|---|---|---|---|---|
| QPSK 1/2 28.3 k | 0.17 / 0 / 0 | 0.10 / 0 / 0 | 0.47 / 0 / 0 | 0.50 / 0 / 0 | 0.87 / 0 / 0 |
| 16-QAM 3/4 28.3 k | 0.17 / 0 / 0 | 0.17 / 0.03 / 0 | 0.63 / 0.13 / 0 | 0.53 / 0.13 / 0 | 0.90 / 0.57 / 0.17 |
| 64-QAM 3/4 28.3 k | 0.07 / 0.20 / 0 | 0.10 / 0.27 / 0 | 0.33 / 0.67 / 0 | 0.27 / 0.83 / 0 | 0.43 / 1.00 / 0.03 |
| QPSK 1/2 7.08 k | 0 / 0 / 0 | 0.07 / 0 / 0 | 0.07 / 0 / 0 | 0.33 / 0 / 0 | 0.57 / 0 / 0 |
| 16-QAM 3/4 7.08 k | 0.07 / 0 / 0 | 0.17 / 0 / 0 | 0.43 / 0.03 / 0 | 0.47 / 0 / 0 | 0.47 / 0.07 / 0.07 |
| 64-QAM 3/4 7.08 k | 0.03 / 0.07 / 0 | 0.03 / 0.17 / 0 | 0.13 / 0.23 / 0 | 0.17 / 0.57 / 0 | 0.43 / 1.00 / 0.10 |

Without impulses all three actions give PER 0 and nothing is blanked. The share of inserted impulses that are detected is 0.76-0.83; the weakest library pulses stay below 12 dB and evidently do no harm. Blanked: 0.1 % at 10 /s to 1.5 % at 150 /s.
* **The blanker with erasure removes the impulse losses up to 75 /s, the highway rate.** At 150 /s a few percent remain.
* Individually, 1-3 of 30 bursts per cell were worse with erase than without, only at 150 /s, and the cell PER was always much better.

**Item 5b, other stations and the own signal** (no impulses; 6 modes x 30 bursts per scenario). In every scenario below the blanker blanked **0 samples and changed no burst**:
* (a) a v1 neighbour (random ladder bursts, 80 % on time) at -60/-50/-40/+40/+50/+60 kHz, at -20, -10, 0, +10, +20 and +30 dB against the wanted signal (36 scenarios);
* (b) neighbours at -50 and +50 kHz at the same time, at 0, 20 and 30 dB;
* (c) FM voice at 12.5 and 25 kHz and AFSK 1200 at 25 kHz, at 0, 20 and 30 dB;
* (d) a CW carrier at 12.5 and 30 kHz, at 0 and 30 dB;
* (e) the wanted signal alone at 29 and 39 dB SNR.

The FM / CW signals at 12.5 kHz and the stronger 25 kHz FM / AFSK signals destroy the wanted signal by themselves. That is co-channel or adjacent overlap, not a blanker effect: the PER is identical for all three actions. **Acceptance met: PER change 0 (criterion below 0.5 % absolute), blanked 0 % (below 1 %).**
* (f) impulses at 22 and 75 /s together with a neighbour at +50 kHz (one side), PER none / blank / erase:
  * 22 /s: 0.09 / 0.11 / 0.03 at 0 dB, 0.07 / 0.07 / 0.01 at +20 dB;
  * 75 /s: 0.42 / 0.27 / 0.08 at 0 dB, 0.43 / 0.31 / 0.11 at +20 dB.
  * Detection probability: 0.54-0.59. In the occupied band's blocks the detector needs 18 dB on the other band alone.
* (f) with neighbours on both sides (detector mostly off): 22 /s 0.14 / 0.11 / 0.09 and 0.13 / 0.14 / 0.11; 75 /s 0.37 / 0.28 / 0.23 and 0.38 / 0.36 / 0.30. Detection probability 0.16-0.29.
* In aggregate, erase is never worse than none: of 180 bursts per scenario 0-3 were individually worse, and the PER was always better.

**What waits for the owner's new Site A recordings** (engine off / idling / 2300 rpm, noise-only engine off and idling): the engine-off false-alarm check with the car at the site (item 3), the detected impulse rate against the engine state, and the real-data check of the cruise impulse rate while standing (item 5 on real data). The decision below does not depend on them, but the ADR stays "proposed" until the engine-off runs show no false alarms.

**Recommendation: go**, blank + erase only (never blank alone), threshold 12 dB, guard 40 us, conditions i-v as built; draft ADR 0022.

Note (owner, 2026-10-26): the noise check in front of the house on 2026-10-25 (-112.3 dBm) was taken with the engine running, like all runs of that day with the car present. The engine-off noise checks at Site A (task 0024 data list) separate the ignition from the site noise.

## Field data 2026-10-26 (owner): engine off / idle / 2300 rpm at Site A, Site C
**Runs.** Each is 180 s at 250 kS/s with TUNER 49.6, sunny.
* Site A, TX -10 dBm: idle x3 (085433, 085842, 090352), 2300 rpm (090921), engine off x3 (091702, 092111, 092516); noise-only with the engine off (093020) and idling (093104).
* Site C, line of sight, TX 0 dBm: engine off x3 (100025, 100524, 101104) and a noise-only check (095829).
* 092950Z (17.75 s, no metadata, no card row) is an aborted recording and was not analysed.
* Site card: the 13 rows edited by hand had an extra empty 23rd field. It was removed and the data is unchanged.
* `analysis.drive_test` results: `analysis/results/field_20261026/`.

**Findings.**
* **Engine off means no impulses.** The detector of task 0023 counts 0.00 / 0.00 / 0.02 per second on the three Site A engine-off runs and 0.00 in the engine-off noise check, against 4.7 per second idling (93 ms period, coherence 0.95). Without impulses there is **no** payload failure that AWGN does not predict: 0 of 2876 AWGN-clean bursts at Site A. With the engine idling, every unexplained failure has an impulse inside the burst (3/124, 33/369, 32/562 with an impulse; 0 without). At 2300 rpm: 3.6 detections per second, 10 of 359 with an impulse failed, 0 of 587 without.
* **Site A in sunshine** (1 day after the rain): burst power -100.6 to -101.1 dBm (the same loss as in the rain), SNR 14.3-15.4 dB, burst power sigma 0.4-1.2 dB. Best mode 16-QAM 5/6 at 28.3 k, 32.7 kbps, PER 0 on all three engine-off runs; idling 31.1-32.7 kbps.
* **Site C at 0 dBm (1 mW):** burst power -111.9 to -112.7 dBm, SNR 0.6-1.5 dB in 34 kHz. The header decoded in 99-100 % of bursts, including every burst with a header SNR of 0-6 dB (1144 / 1144 and 1212 / 1212); the 1st percentile of the decoded header SNR is -0.2, -3.0 and +0.4 dB on the three runs. Best mode QPSK 1/2 at 14.15 k, 10.4 kbps, PER 0 (100025); the other runs QPSK 2/3 at 7.08 k (6.8 kbps) and at 14.15 k (11.6 kbps, PER 10 %).
* **Strong signal 80 kHz above the channel (about 144.96 MHz), 0.7 s long, seen twice:** Site A idle2 at 9.6-10.3 s and Site C off3 at 168.7-169.5 s (`band_activity_101104_085842.png`). Its spread products reach across the whole receiver band, including our channel (overload / intermodulation of the 8-bit dongle). Six and seven bursts were lost although our signal was present. The simple impulse counter of task 0023 counts it as many impulses (9.5 per second in 101104); the blanker's detector does not react to it (0.01 events per second, nothing blanked).
* **Spurs:** no narrow lines within +-25 kHz.

## Task 0025: impulse blanker at the device rate, side-band layouts, in-channel detector (2026-10-26)
Owner's rule: no feature may need more than 226.4 kS/s.

**Tools.**
* `analysis.impulse_blanker --layout NAME`: the recording is shifted to the layout's channel offset and resampled to 226.4 kS/s with an anti-alias filter; then detect, erase and decode. The baseline "none" is decoded through the same path.
* `LAYOUTS`: full250 (task 0024), full250_n12 / n25, r226_o0, r226_o-50, r226_o-75, r226_o-50_n12, r226_o-75_n12, r226_o-75_n12_b80 (80 us blocks).
* `rx_v1.receive(inchannel="retry"|"always")`: in-channel outlier detector `rx_v1.outlier_symbols`. Every symbol's error against its hard decision (pilots: against the known value) is divided by the tracked noise variance; above 10 the symbol is flagged and widened by 1 symbol, runs longer than 6 symbols are dropped, and with more than 5 % flagged nothing is flagged. "retry" decodes a failed burst a second time with the flagged symbols erased and replaces a codeword only when its CRC passes.
* `sim/impulse_sim_layouts.py`: 20 bursts per cell.
* `rx_v1` default is unchanged: checked bit-exact against the previous version on a 12 s Site A window (84 bursts, identical symbols and decisions) and by `tests/test_impulse_blanker.py` (12 tests).

**Real data, recovered / newly failed (erase), threshold 12 dB, guard 40 us.**

| Layout | Site A 10-25 | Hill | Idle2 | Idle3 | 2300 rpm | Sum (full = 252) | Engine off, D1 39 dB, Site C off3 |
|---|---|---|---|---|---|---|---|
| full250 (task 0024; bands 12.5 + 46 kHz) | 78 / 1 | 49 / 1 | 46 / 0 | 58 / 1 | 21 / 0 | 252 | no events |
| r226_o-75 (one band 25-71 kHz) | 78 / 0 | 49 / 0 | 44 / 1 | 59 / 1 | 21 / 0 | 251 | no events |
| r226_o-50 (both bands, 27 + 21 kHz) | 77 / 1 | 49 / 0 | 47 / 1 | 58 / 1 | 20 / 0 | 251 | no events |
| r226_o-50_n12 (two bands of 12.5 kHz) | 77 / 1 | 48 / 0 | 47 / 0 | 58 / 1 | 20 / 0 | 250 | no events |
| **r226_o-75_n12 (one band of 12.5 kHz)** | 75 / 1 | 46 / 0 | 46 / 1 | 58 / 2 | 21 / 0 | **246 (98 %)** | no events |
| r226_o-75_n12_b80 (same, 80 us blocks) | 69 / 1 | 43 / 0 | 44 / 1 | 56 / 2 | 18 / 0 | 230 (91 %) | no events |
| In-channel retry only (no side band) | 61 / 0 | 41 / 0 | 35 / 0 | 41 / 0 | 21 / 0 | 199 (79 %) | no change |
| In-channel "always" | 61 / 0 | 41 / 1 | 35 / 0 | 41 / 0 | 21 / 0 | 199 | no change |
| **r226_o-75_n12 + in-channel retry** | 77 / 1 | 50 / 0 (+10 headers) | 46 / 1 | 58 / 2 | 23 / 0 | **254** | no events |

Notes on the table:
* r226_o0 (reference, LO spike in the channel), full250_n12 and full250_n25 on Site A 10-25: 81 / 1, 75 / 1 and 76 / 1; no events on engine-off or D1.
* Blanked: 0.04-0.12 % of the samples in every layout.
* Detected events per second on Site A 10-25: full 6.4, one 12.5 kHz band 5.6.
* The in-channel detector flags 778-4680 symbols per run on clean runs as well (mostly decision-limited 64-QAM and low-SNR symbols). It changes nothing there, because the retry only acts on failed bursts and checks the CRC.

**Narrow bands and the threshold.** A 12.5 kHz band over a 40 us block holds about 0.5 independent samples, so the block power in noise is close to exponential:
* P(block > 12 dB over the median) = exp(-15.8 ln 2) = 1.7e-5.
* The two-band rule needs that in both bands at once, plus the pulse shape.
* The one-band rule asks for 18 dB: exp(-63 ln 2) = 1e-19 per block, i.e. none in practice.

So a narrow band does not raise false alarms. It loses the weaker impulses: detection probability in the simulation is 0.66 for one 12.5 kHz band against 0.79 for the full band. A longer block (80 us) averages more noise into the pulse and detects fewer (0.42 in the simulation, 230 recovered on real data), so it does not compensate. A lower threshold was covered in task 0024 (9 dB: +3 recoveries, +1 newly failed). The in-channel retry is the better complement.

**Synthetic check** (`analysis/results/blanker_20261026/sim_layouts.json`; scenarios of task 0024 items 5 / 5b; per scenario 6 modes x 20 bursts). PER none / in-channel retry / full_sym / r226_o-75 / r226_o-50 / r226_o-50_n12 / r226_o-75_n12 / r226_o-75_n12_b80:

| Scenario | PER (in the order above) |
|---|---|
| 22 /s | 0.075 / 0.017 / 0.008 / 0 / 0.008 / 0.008 / 0 / 0.008 |
| 75 /s | 0.43 / 0.12 / 0.008 / 0.008 / 0.033 / 0.033 / 0.033 / 0.083 |
| 150 /s | 0.62 / 0.26 / 0.04 / 0.05 / 0.10 / 0.10 / 0.12 / 0.23 |

* **Without impulses** (v1 neighbours at -50/+50 kHz at 0 and 30 dB, -40/+40 kHz at 30 dB, both sides at 30 dB, FM and AFSK at 25 kHz at 20 dB, CW at 30 kHz at 30 dB, own signal at 39 dB): **no layout blanks anything and no burst changes. Acceptance met for all layouts.**
* **Impulses at 75 /s with a neighbour at +50 kHz (one side):** 0.46 / 0.16 / 0.08 / **0.39** / 0.05 / 0.03 / 0.07 / 0.13. The neighbour sits in r226_o-75's single wide band, so that detector switches itself off. The narrow band at 25-37.5 kHz is only touched by the neighbour's edge and keeps working.
* **The same with neighbours on both sides:** 0.38 / 0.17 / 0.28 / 0.29 / 0.23 / 0.02 / 0.08 / 0.12.
* **Single bursts worse than none:** at most 1 of 120 per scenario, except 2-5 at 150 /s.
* **Side finding, not a blanker matter:** a CW carrier 30 kHz from the channel at +30 dB, and FM / AFSK 25 kHz away at +20 dB, make the wanted signal undecodable (wanted at threshold + 3 dB), with or without the blanker. The receiver's selectivity against strong narrow-band signals just outside the channel should be looked at separately. In task 0024 the same happened; I had described it there as overlap, which for CW at 30 kHz it is not.

**Recommendation (item 4):** the smallest layout that meets "at least 90 % of the full-band recoveries, no new false alarms":
* **226.4 kS/s, channel offset +-75 kHz (or +-50 kHz), one side band of 12.5 kHz at 25-37.5 kHz from the channel on the side towards the receiver centre:** 98 % on real data.
* **Together with the in-channel retry**, which adds 8 recoveries (254) and covers the case of a neighbour in the side band.
* The wide single band (25-71 kHz) recovers 1 more burst but is switched off by a neighbour 50 kHz away.

ADR 0022 section "Sample rate" is updated accordingly. Its status stays "proposed"; the engine-off check is now passed.

Planning update 27 (2026-10-26): interpretation of the field data and task 0025 in `docs/field-results-20261026.md`; tasks 0026 (field tools + C++ specification, after the owner accepts ADR 0022) and 0027 (adjacent-channel selectivity).

Planning update 27 addendum (2026-10-27): ADR 0022 accepted by the owner; simulation box (`docs/sim-box-procedure.md`, `CLAUDE.md`); task 0028 tests the box first; field session list in `docs/field-day-plan.md`.

## Task 0028: acceptance of the simulation box (2026-10-27)
Details: appendix of `docs/sim-box-procedure.md`.
* Test suite on the box: 416 passed, 1 skipped, 9 `slow` deselected, 3 min 37 s (PC 5 min 3 s).
* Seeded results are byte-identical between the PC (4 jobs) and the box (3, 7 and 54 jobs) for `fec_sweep.py 160`, `impulse_sim.py` part 5 and `impulse_sim_layouts.py`. The 20-burst set matches the committed PC file, although NumPy is 1.26.4 on the box and 2.3.5 on the PC.
* Speed-up for the task 0025 simulation: about 6x (143 s against about 905 s). A box core is half as fast as a PC core.
* `--jobs` defaults to 56 on the box: always pass `--jobs 54` or `MODEM_JOBS=54`.
* `sim-start` syncs the whole folder including ignored files and never deletes on the box.
* Verdict: usable for long, splittable simulations. Results from it are trusted after the usual one-point comparison.

## Task 0027: selectivity against strong signals just outside the channel (2026-10-27/28, simulation on the sim box)
Tools: `sim/acs_sim.py` (parts 1, 2, 3, clip, loss, loss2), `analysis/channel_filter.py` (proposed filter), `sim/channel_filter_vectors.py`; results in `analysis/results/acs_20261027/`. Run time on the box with `--jobs 54`: 38 + 28 + 58 + 60 + 2 + 4 min, about 190 CPU hours.

**Setup.**
* Wanted v1 burst at the abstraction threshold + 3 dB, for QPSK 1/2, 16-QAM 3/4 and 64-QAM 3/4 at 28.3 k and 7.08 k.
* Interferers: CW; FM voice with 3 kHz deviation (one signal for both channel types); AFSK 1200 on FM; a v1 neighbour with random ladder bursts.
* Offsets +-20, 22.5, 25, 30, 40, 50, 60 and 80 kHz; levels -20 to +80 dB against the wanted signal in 10 dB steps; 24 bursts per point.
* Selectivity = the interferer level at which the PER passes 10 % (log-linear between grid points). A value of 6.7 or 26.7 dB means "between 0 and 10" or "between 20 and 30 dB".
* Tables give the worse side per offset.

**1. `rx_v1` as it is (float input, no ADC limit), CW:**

| Mode | 20-25 kHz | 30 kHz | 40 kHz | 50-60 kHz | 80 kHz |
|---|---|---|---|---|---|
| QPSK 1/2 28.3 k | 0-10 dB | 20-30 dB | 77 dB | 73 dB | 79 dB |
| 16-QAM 3/4 28.3 k | 0-10 dB | 20-30 dB | 77 dB | 47-57 dB | 78 dB |
| 64-QAM 3/4 28.3 k | 0-10 dB | 20-30 dB | 77 dB | 47 dB | 77 dB |
| QPSK 1/2 7.08 k | 0-10 dB | 21 dB | 77 dB | 77 dB | > 80 dB |
| 16-QAM 3/4 7.08 k | 0-10 dB | 20-30 dB | 67 dB | 77 dB | 78 dB |
| 64-QAM 3/4 7.08 k | 0-10 dB | 20-30 dB | 57 dB | 77 dB | 77 dB |

* FM and AFSK are similar: 0-10 dB at 20-25 kHz, 17-28 dB at 30 kHz, 51-77 dB from 40 kHz on.
* The v1 neighbour at 20-25 kHz overlaps our channel, which is co-channel and no filter can help (-11 to +10 dB). From 40 kHz on: 41-70 dB.
* **The task 0025 finding is confirmed:** a strong signal 20-30 kHz from the centre, i.e. only 3-13 kHz outside our 34 kHz channel, breaks reception at 10-30 dB above the wanted signal. A typical 2 m FM receiver has about 60-70 dB at 25 kHz (reference only, not a requirement).

**2. Where the limit comes from** (CW and v1, +20 to +60 kHz). Each variant feeds one stage of the receiver from an ideal brick-wall-filtered signal (+-18 kHz):
* **The power-edge burst detector** (`rx_v1_sync.energy_steps`: power after decimation by 4, i.e. over +-28 kHz) **is the main limit.** A strong signal inside +-28 kHz hides the 0.6 dB power step of a burst, so the burst is never searched for.
  * Filtering only this stage raises the CW selectivity at 20 / 25 / 30 kHz from 0-10 / 0-10 / 20-30 dB to 67 / 77 / > 80 dB (28.3 k modes) and 57-77 dB (7.08 k).
  * Filtering also the preamble search ("sync") gives > 80 dB.
  * Filtering only the demodulator (matched filter, equaliser) changes nothing there.
* **At 50-60 kHz the 16/64-QAM 28.3 k modes are limited by the demodulator:** the stopband of the truncated RRC matched filter (16 symbols) gives 47-57 dB, and filtering the demodulator input gives 77 dB.
* **For the v1 neighbour at 40-80 kHz every variant ends at 41-70 dB.** That is the neighbour's own spectral skirt in our channel (burst ramps, truncated RRC at the transmitter), so a receiver filter cannot remove it. Two v1 stations 40 kHz apart therefore coexist only up to about 40-57 dB level difference (64-QAM / 16-QAM at 28.3 k). The transmit spectrum mask of the burst would be the place to improve this, but that is not part of this task.
* **8-bit ADC:** the first model (256 levels, noise at -44 dBFS RMS as in the noise-only recordings at TUNER 49.6) loses 16/64-QAM at 7.08 k even without an interferer. At that level the noise is 0.57 LSB per axis and the mid-rise quantiser acts almost like one bit, while the real dongle decodes these modes; its small-signal behaviour is part of the measured noise figure. Discarded (marked in `sim/acs_sim.py`). Replaced by a headroom model ("clip": noise at -44 dBFS, I and Q clipped at full scale).

**3. Channel-select filter at 226.4 kS/s (`analysis/channel_filter.py`).**
* Design: real linear-phase FIR (Kaiser), 125 taps, flat to +-17 kHz (ripple 0.0055 dB), 69.5 dB from +-25 kHz; -2.6 dB at 20 kHz, -16 dB at 22.5 kHz.
* Cost: 125 taps x 2 (I, Q) = 250 MAC per complex input sample, 126 multiplications with the symmetry; 57 M MAC/s or 29 M mult/s at 226.4 kS/s.
* Placement: in front of the whole receiver (sync and demodulator), after the blanker's side-band detector, which needs the unfiltered side band (ADR 0022).

Selectivity with the filter (float input; worse side):

| Interferer | 20 kHz | 22.5 kHz | 25 kHz | 30 kHz | 40 kHz | 50-80 kHz |
|---|---|---|---|---|---|---|
| CW, all 6 modes | 8-17 dB | 27 dB | **> 80 dB** | > 80 dB | > 80 dB | > 80 dB |
| FM voice | 8-17 dB | 24-28 dB | 34-52 dB | 48-73 dB | 58-79 dB | 64-80 dB |
| AFSK 1200 | 13-17 dB | 17 dB | 28-29 dB | 57-71 dB | 67-80 dB | 70-80 dB |
| v1 neighbour | -11..+14 dB | -11..+28 dB | -5..+41 dB | 18-59 dB | 44-67 dB | 47-71 dB (its own skirt) |

* At 20-22.5 kHz the filter's own transition band (17-25 kHz) sets the limit.
* FM / AFSK at 25 kHz put part of their own sidebands into the channel.
* **Cost on the wanted signal** (`loss2`: AWGN, 400 bursts per point, 1-4 dB below the abstraction threshold): the SNR at 10 % PER moves by -0.12 to +0.03 dB over the six modes, i.e. 0 within the statistical resolution of about 0.1 dB. **Criterion (at most 0.2 dB) met.**
  * Side finding: the real receiver reaches 10 % PER 1.5-2.6 dB below the abstraction threshold (QPSK 1/2 28.3 k 2.5 dB against 4.75; 64-QAM 3/4 28.3 k 17.2 against 19.75). The "threshold + 3 dB" test points of tasks 0024-0027 are therefore about 5 dB above the receiver's limit.
* **With the ADC headroom ("clip", noise at -44 dBFS):** from 40 kHz on the selectivity is capped at 47 / 37 / 27 dB (28.3 k QPSK / 16-QAM / 64-QAM) and 57 / 47 / 37 dB (7.08 k), with or without the filter.
  * That is the headroom of about 44 dB from the noise to full scale, minus the wanted signal's level above the noise.
  * Once the filter is in, **the binding limit is the front end's gain, not the software.** At TUNER 49.6 the dongle clips at about -66 dBm (runbook gain table). A strong neighbour needs a lower gain or a narrow front-end filter; the filter cannot help with clipping.

**4. The overload event of 2026-10-26** (`analysis/results/field_20261026/overload_event.json` / `.png`).
* **ADC clipping.** During the 0.64-0.70 s event, 50.7 % and 52.7 % of the samples have I or Q at the limit: code 255, one-sided, 26-28 % of the values. RMS +1.4 dBFS, against 0 % clipped in the second before (Site C).
* **The signal:** at 144.9619 / 144.9622 MHz, 82 kHz above our channel, modulated, 37-40 kHz occupied (inflated by the clipping). Power about -62 dBm by the linear calibration. That is a lower bound, since the signal is clipped; the gain table puts the clip point at -66 dBm.
* **Products in our channel:** at Site C the in-channel power rises by 15.4 dB, from -112.6 to -97.2 dBm, flat with no dominant lines. That is the clipping / intermodulation signature, not filter leakage. The image (144.948 MHz) is outside our channel. At Site A the "before" window contains our own bursts, so the rise there is not measurable.
* **What a software filter can and cannot do:** it cannot remove products already inside the channel. What software can do is detect the event (input at full scale over a large fraction of the samples) and treat those bursts as lost or erased.
* **The cure is hardware:** a lower tuner gain (runbook table: 28 clips at -54 dBm), or a narrow 2 m filter in front of the dongle. A broad 2 m band-pass does not help against a signal 82 kHz away in the same band.

**Recommendation:**
* Adopt the 125-tap channel-select filter in front of `rx_v1` (after the blanker's detector); ADR 0023 proposed. Default `rx_v1` is unchanged until the owner decides.
* Coefficients and test vectors for the C++ chat: `sim/vectors/channel_filter/` (`tests/test_channel_filter.py`).
* Cheaper alternative: give only the power-edge detector and the preamble search a better band limit (most of the CW gain), but then the 50-60 kHz demodulator limit for 16/64-QAM stays.

## Task 0026: impulse blanker and in-channel retry in the field tools; C++ specification (2026-10-27)
**`analysis.field_check`, blanker on by default** (`--no-blanker` switches it off).
* Every 10 s window is decoded twice in the same worker: the baseline (as before), and the blanker path. The blanker path resamples to 226.4 kS/s, runs the one 12.5 kHz side-band detector (layout `r226_o-75_n12`, 12 dB / 40 us), blank + erase, and `rx_v1` `inchannel="retry"`.
* The table and the best mode are the blanker's. A new line gives impulses per second, the blanked fraction, payload OK with / without, and the best mode with / without.
* `field_check.json` has `"blanker"`, including the mode table without it; `bursts_noblanker.csv` (gitignored) has the baseline bursts. The site-card note gets "blanker N imp/s, X % blanked, best without ...".
* The PRELIMINARY table stays the baseline. The final result takes about twice as long: 127 s for a 180 s three-rate recording on the 4-core PC (runbook updated).
* Check on Site A idle2 (085842): payload OK 1147 with the blanker against 1103 without. Best mode 16-QAM 5/6 at 28.3 k, 32.7 kbps with and 31.1 kbps without.
* The baseline's decisions are identical to the laptop's `field_check` of 2026-10-26 for all 1261 bursts: start, seq, header, payload, bit errors. Float values differ in the last digits (NumPy 2.3 against 1.26).
* `rx_v1` default stays bit-exact.

**Reports:** `analysis.drive_test` (results.json `"blanker"`, printed line) and `analysis.onair_report` (one line per frame-v1 run in section 3) read the new fields when present.

**C++ specification:** `docs/cpp-handoff.md`, section "Impulse blanker and in-channel retry (ADR 0022)". It covers the stream and layout, filter and block power, the medians with their exact index convention, the occupied rule, merge / guard / limiter, the erase mask, the in-channel rule and retry, the cost, and the test vectors in `sim/vectors/blanker/` (`sim/blanker_vectors.py`, `tests/test_blanker_vectors.py`; about 0.9 MB). The agent that wrote it listed ambiguities of the Python reference, none of which changes a result:
* `int` against `round` in the block and window lengths;
* the floor and medians depend on the 10 s processing window, so they are not stream-continuous;
* the duty-cycle limiter needs the whole 100 ms window, so it is not causal;
* the erase window is one sample longer on the upper side;
* the outlier fraction counts the pilots too;
* the header erase is applied per candidate cell.

These are specified as they are, with permitted deviations named.

## Task 0029: sim-box scripts, ADR 0023 regression and field-tool switch, selectivity at the real threshold (2026-10-28)
**1. Sim-box scripts** (`tools/remote-sim/client/`, gitignored; details in `docs/sim-box-procedure.md`, appendix "changes of task 0029"):
* `sim-start` exports `MODEM_JOBS=54` to every job unless the caller sets `MODEM_JOBS`. Checked: `default_jobs()` gives 54 on the box, and 7 with `MODEM_JOBS=7 sim-start ...`.
* `sim-start` refuses to start while another job has more than 8 processes, and prints that job; `--force` overrides. Tested with a 12-process dummy job.
* `sim-sync-down` takes the first argument as the repo only when it contains `CLAUDE.md` and `modem/`. Outside the repo it stops with an error.
* `/usr/bin/time` is now on the box.
* All box runs of this task ran one at a time.

**2. ADR 0023 regression on real recordings** (`analysis/filter_regression.py`, `analysis/results/filter_regression_20261028/results.json`; sim box, 26 min for 434 windows).
* **What was compared:** all 26 recordings of 2026-10-23 to 26 longer than 30 s, each window decoded as `field_check` does, with the blanker and retry on, once without and once with the filter (the filter after the blanker's detector).
* **Accepted.** No run lost more than 1 payload burst, and no best mode changed.
  * 20 frame-v1 runs with payloads: payload OK unchanged in 15, +1 in 4 (Site A idle2 / 2300 rpm / engine off, 144135Z), -1 in one (145252Z, 552 -> 551).
  * Header OK: unchanged in 16 runs, +1 in two, +4 in 140231Z, -1 in 150221Z.
  * Strong-signal runs: D1 3 m (195747Z, 64-QAM 5/6, 1245 / 1245) and 30 m (201035Z, 1232 / 1232), Site A front of home.
  * HackRF run 201823Z: header OK 572 -> 655 (no payloads either way). The HackRF has its DC offset and strong out-of-band signals that the filter removes. [**Invalid (task 0056):** rests on the HackRF recordings of 2026-10-24 with replayed buffers; see docs/hackrf-recording-gaps-0054.md.]
  * v0 sounder runs and runs without bursts: no change.
* **`analysis.field_check`:** the filter is on by default, `--no-channel-filter` switches it off.
  * The new line `channel filter:` gives payload / header OK and the best mode without the filter.
  * `field_check.json` has `"channel_filter"`, and `bursts_nofilter.csv` (gitignored) has the bursts without the filter. The site-card note gets "channel filter on, payload OK N (without M), best without ...".
  * With the blanker and the filter on, every window is decoded three times: baseline, blanker, blanker + filter. That is about 1.5x the time of task 0026: 183 s for the 180 s Site A idle2 recording on the 4-core PC (127 s before). The end-to-end run gives payload OK 1148 (1147 without the filter, 1103 without the blanker) and the overload line "1 event, 0.7 s; 3 bursts overloaded".
  * `--no-compare` decodes only the final path. It is about three times faster but gives no "without" numbers.
  * The PRELIMINARY table now shows the final path.
  * `drive_test` and `onair_report` read the new fields.
* **Unchanged:** the `rx_v1` library default, and the C++ section and vectors of ADR 0023 (the filter itself is the same).

**3. Real AWGN thresholds and selectivity at the real threshold.**
* **Real thresholds** (`sim/real_threshold.py`, `analysis/results/real_threshold_20261028/results.json`):
  * Method: the full receiver, 100 bursts per point, 250 user bytes, AWGN at 226.4 kS/s, SNR in 34 kHz. The grid runs from the abstraction's 10 % point - 4.5 dB to + 0.5 dB in 0.5 dB steps, and the real 10 % point is interpolated log-linearly.
  * Result: **the real receiver needs 1.5 to 2.7 dB less SNR than the abstraction** (`analysis.onair_report.predicted_per` / `sim/ratecontrol`). The mean is -2.1 dB: -1.9 dB for 16-QAM, -2.2 dB for QPSK and -2.5 dB for 64-QAM. Per mode and rate (SNR34 in dB at 10 % PER):
| Mode | 28.3k abstraction / real (diff) | 14.15k | 7.08k |
|---|---|---|---|
| QPSK 1/2 | 4.75 / 2.55 (-2.2) | 1.75 / -0.53 (-2.3) | -1.25 / -3.39 (-2.1) |
| QPSK 2/3 | 6.50 / 4.04 (-2.5) | 3.50 / 1.31 (-2.2) | 0.50 / -1.59 (-2.1) |
| QPSK 3/4 | 7.25 / 5.08 (-2.2) | 4.25 / 2.08 (-2.2) | 1.25 / -0.75 (-2.0) |
| QPSK 5/6 | 8.25 / 6.05 (-2.2) | 5.25 / 3.00 (-2.2) | 2.25 / 0.32 (-1.9) |
| 16-QAM 1/2 | 10.25 / 8.04 (-2.2) | 7.25 / 5.39 (-1.9) | 4.25 / 2.79 (-1.5) |
| 16-QAM 2/3 | 12.25 / 10.38 (-1.9) | 9.25 / 7.32 (-1.9) | 6.25 / 4.38 (-1.9) |
| 16-QAM 3/4 | 13.25 / 11.29 (-2.0) | 10.25 / 8.45 (-1.8) | 7.25 / 5.70 (-1.5) |
| 16-QAM 5/6 | 14.50 / 12.37 (-2.1) | 11.50 / 9.62 (-1.9) | 8.50 / 6.76 (-1.7) |
| 64-QAM 2/3 | 18.25 / 15.88 (-2.4) | 15.25 / 12.75 (-2.5) | 12.25 / 10.05 (-2.2) |
| 64-QAM 3/4 | 19.75 / 17.02 (-2.7) | 16.75 / 14.33 (-2.4) | 13.75 / 11.30 (-2.5) |
| 64-QAM 5/6 | 21.00 / 18.41 (-2.6) | 18.00 / 15.52 (-2.5) | 15.00 / 12.63 (-2.4) |
* **Selectivity again at the real threshold + 3 dB** (`sim/acs_sim.py --part real`; `analysis/results/acs_20261028/acs_real_summary.json`).
  * What was re-run: CW, FM, AFSK and a v1 neighbour at 25, 30, 40 and 60 kHz (both sides), today's receiver and with the filter, 24 bursts per cell, 27 min on the box.
  * **The selectivity hardly changes.** Over all 315 comparable curves the median change is -0.1 dB and the mean -1.1 dB. The scatter of single curves (up to +-15 dB, mostly within +-5 dB) is the statistics of 24 bursts on a 10 dB level grid.
  * Why: the selectivity is the interferer level relative to the wanted signal. At these levels the limit is the interferer's leakage and the burst detector, not the 3 dB noise margin, so a weaker wanted signal moves the limit by the same amount in absolute terms and leaves the ratio unchanged.
  * The task-0027 numbers therefore stand. With the filter: CW > 80 dB (above the grid) from 25 kHz; FM 30-58 dB at 25 kHz, 44-73 dB at 30 kHz, 59-77 dB at 40 kHz; AFSK 28-29 dB at 25 kHz, 57-73 dB at 30 kHz; v1 neighbour about 0 dB (16/64-QAM at 28.3 k) to 49 dB at 25 kHz, 18-60 dB at 30 kHz and 41-67 dB at 40 kHz. Without the filter: 7 dB at 25 kHz for CW, FM and AFSK, -6 to 11 dB for the v1 neighbour.
  * "Lower by up to the same amount" (the task's expectation) holds for the absolute interferer level at a given wanted level, not for the ratio.
* **What depends on the abstraction** (survey by a cheaper agent, checked against the files):
  * Code:
    * `analysis/onair_report.py` (`predicted_per`, the "PER predicted" and "Within 20 %" columns);
    * `analysis/drive_test.py` (the AWGN prediction and the excess-PER attribution);
    * `sim/impulse_sim.py::threshold_db` and its users `sim/impulse_sim.py`, `sim/impulse_sim_layouts.py` and `sim/acs_sim.py` (threshold + 3 dB);
    * `sim/ratecontrol.py` (`LAD`, from `sim/fec_K2000_thresholds.json` of `sim/fec_sweep.py`, ideal receiver), `sim/rc_*`, `sim/trace_rc.py`;
    * `modem/olla.py` (`DESIGN_DB`, `SIM_LOSS`, `SIM_PAPR`) and `analysis/link_test.py --thresholds`.
  * Docs:
    * the range tables in `docs/field-results-20261025.md`, `docs/field-results-20261026.md` and `docs/onair-evaluation.md`;
    * ADR 0014 (design thresholds = PER10 + loss + 1 dB), 0016 (rate-controller switching points, "17 dB stay in base mode"), 0019 (base-mode range);
    * `docs/hardware/frontend-dynamic-range.md`.
  * Tests pin some values: `tests/test_olla.py`, `test_trace.py`, `test_link_test.py`, `test_onair_report.py`.
* **Proposal (not applied; the owner decides):**
  1. Keep the abstraction as the ideal-receiver reference. Add a measured per-mode-and-rate offset table (`sim/real_thresholds.json`, from this run) that `predicted_per` can apply with an option (`real=True`), default off at first. `threshold_db` then follows.
  2. Rate controller: the ADR 0014 design thresholds carry, besides the 1 dB margin, a "receiver loss" of 0.6-1.05 dB that the real receiver does not have. In AWGN the ladder switches about 2 dB too late, so it stays a rung low for about 2 dB of SNR. OLLA absorbs part of this in closed loop.
     * Option: lower `DESIGN_DB` by the measured offset minus a fading allowance, e.g. 1 dB at first.
     * Check it with `sim/rc_sweep.py` and on the next field day before it becomes the default. It needs the owner's go-ahead (task rule).
  3. Range tables: with 2.1 dB less SNR needed, the free-space ranges grow by about 1.25x (1.2-1.35x per mode). Update them when the field results are next revised, marked "real receiver, AWGN".
  4. Simulations at "threshold + 3 dB" from now on take the real threshold (`sim/acs_sim.py --part real`, `sim/frontend_sim.py`).

## Task 0030: overload flag, front-end dynamic range (2026-10-28, simulation and recordings)
**1. Overload flag** (`analysis/overload.py`; the implementation was done by a cheaper agent and reviewed).
* **Clip limits:** a sample counts as clipped when I or Q is at the ADC limit.
  * RTL-SDR `.cf32` recordings are scaled as (u8 - 127.4) / 128, so codes 0 / 255 are -0.9953 / +0.9969. `.cu8` read by `field_check` gives +-1.
  * HackRF `.cf32` files are not on an integer grid, so clipping cannot be detected there. Unknown devices use +-(1 - 1e-6).
* **Overloaded burst:** more than 1 % of its samples clipped. For a header-failed burst, the nominal header part is used as its length.
* **Events:** 1 ms blocks with more than 1 % clipped samples, merged across gaps of less than 50 ms and across window boundaries.
* **`field_check`:**
  * The line `overload: N events, X s; M bursts overloaded (K failed), excluded from the PER table`.
  * `field_check.json` gets `"overload"` (bursts, failed, times, events, total duration), `modes_incl_overloaded` and the payload-OK counts with and without the overloaded bursts.
  * `bursts.csv` gets a `clip_frac` column, and the site-card note gets "ADC overload ...".
  * The mode table, the best mode and the with / without comparisons use the bursts without overload.
* **`drive_test`:** overloaded bursts per row (from `clip_frac`, or its own scan for lost bursts), excluded from the mode PER with both numbers shown, `res["overload"]` and a printed line. `onair_report` prints the line when present.
* **Check with the known events of 2026-10-26:**
  * Site A idle2 (085842Z): one event, 9.56-10.30 s (0.74 s). drive_test gives 7 overloaded bursts, all failed (2 header failures, 5 not found), and the 7 QPSK 3/4 bursts are excluded from that mode's PER.
  * Site C off3 (101104Z): one event, 168.73-169.47 s (0.74 s). drive_test gives 6 overloaded bursts, all lost (5 of the 35 64-QAM 2/3 bursts and 1 of the 39 64-QAM 3/4).
  * `field_check` sees only the bursts it decodes, so it reports the event and 1-2 header-failed bursts there. The bursts it does not find at all are counted only by `drive_test`, which knows the schedule.
  * Clean recordings (134800Z, 092111Z): no event. Tests: `tests/test_overload.py`.
* **Not changed:** the PER of `onair_report`'s v1 paragraph, and drive_test's header-limit, fading and loss stretches, still include overloaded bursts.

**2. Front-end dynamic range** (`sim/frontend_sim.py`; `analysis/results/frontend_20261028/static.json`, `check.json`, `agc.json`).
* **Model:**
  * Levels are in dBm at the antenna, complex baseband at 226.4 kS/s.
  * Thermal noise of NF 12.2 dB: -116.5 dBm in 34 kHz, -108.3 dBm in 226.4 kHz.
  * The wanted v1 burst is at its real threshold + 3 dB: base mode QPSK 1/2 @7.08k -116.9 dBm, 16-QAM 3/4 @28.3k -102.2 dBm, 64-QAM 3/4 @28.3k -96.5 dBm. This covers the task's -115 to -95 dBm.
  * One blocker: CW, FM voice, AFSK 1200 on FM, or a v1 neighbour, at 25 / 40 / 80 kHz and -80 to -20 dBm.
  * ADC: clip at full scale, then an N-bit mid-rise quantiser per axis, N = 8 / 10 / 12 / 14. The "e" variants add noise to 1.5 bits less.
  * The digital gain is compensated, then the channel-select filter and `rx_v1`.
* **ADC rate:** the ADC runs at 226.4 kS/s in the model. A faster ADC with ideal decimation gains 0.5 log2(fs_adc / 226.4 k) bits in the channel: +1.6 bits at 2 MS/s, +3.5 bits at 28.8 MS/s. This is a hardware matter; the receiver's processing rate stays 226.4 kS/s.
* **Variant "dongle":** the RTL-SDR as measured, with full scale at -64.3 dBm (TUNER 49.6) and 8.9 effective bits. The 8.9 bits are fitted to the measured noise against tuner gain: it reproduces NF 22.7 dB at tuner 28. It is not the theoretical 11.5 bits of 8 bits at 28.8 MS/s.
* **Gain strategies:**
  * (a) fixed gain: the thermal noise 10 dB above the quantisation noise, which costs 0.4 dB of NF. Full scale then sits at -68 / -56 / -44 / -32 dBm for 8 / 10 / 12 / 14 bits.
  * (b) the best case of a fast AGC: the gain of (a), lowered just as far as the received peak fits (0.95 of full scale).
  * (c) a fast AGC in time:
    * 1 ms control blocks on the ADC output, a threshold of -6 dBFS (and a -1 dBFS variant);
    * attack within 1 ms: a cut of the excess + 3 dB, or 12 dB when clipped;
    * release after 100 ms in 6 dB steps;
    * 0.5 dB / 3 deg unknown error per gain step;
    * a 0.7 s blocker with 2 ms ramps on a 2.4 s timeline of back-to-back bursts.
* **Static part (no decoding):** the noise + interference after the ADC and the filter, relative to the thermal noise, mapped to PER with a logistic fit of the measured PER curve.
  * Check: 240 decoded cells (60 bursts each) agree with the prediction on pass / fail in 237. The 3 others are a CW at 25 kHz and -30 dBm, where the measure counts a filter residue outside the matched filter; there the prediction is pessimistic.
  * Results (16-QAM 3/4 @28.3k; the other modes give the same levels, because each is at its own threshold + 3 dB). "ADC penalty" is the noise rise beyond an ideal front end; the selectivity of the filter and the blockers' own skirts are taken out.

| ADC (bits at 226.4 kS/s) | Full scale (a), dBm | Max blocker with ADC penalty <= 1 dB: (a) fixed / (b) best AGC | Gain cut needed by (b) at -40 / -30 / -20 dBm |
|---|---|---|---|
| 8 | -68 | -80 / -80 | 36 / 46 / 57 dB |
| 10 | -56 | -70 / -60 | 24 / 33 / 45 dB |
| 12 | -44 | -55 / -45 | 12 / 21 / 33 dB |
| 14 | -32 | -40 / -30 | 0 / 9 / 21 dB |
| 10.5 effective (12 - 1.5) | -53 | -60 / -60 | 21 / 30 / 42 dB |
| 12.5 effective (14 - 1.5) | -41 | -50 / -40 | 9 / 18 / 30 dB |
| dongle (8.9 eff., FS -64) | -64 | -70 / -70 | 32 / 41 / 53 dB |

* **AGC in time (c), decoded:** PER over all bursts of the timeline; without a blocker 0 for every ADC. AFSK at 80 kHz is the 2026-10-26 case; the -1 dBFS threshold values are in brackets.
  * **14 bits:** no loss up to -40 dBm. The AGC does not act (0 dB cut).
  * **12 bits:** no loss up to -50 dBm. At -40 dBm PER 0.19 (0.07) for 16-QAM 3/4 and 0.33 (0.17) for the base mode, with a 12 dB cut. The AGC's coarse 12 dB step after clipping, plus its margin, lands 6-9 dB below the best case (b), and the quantisation noise then buries the weak signal during the blocker.
  * **10.5 effective bits:** no loss at -62 dBm, losses from -50 dBm.
  * **10 bits:** no loss at -62 dBm, 0.25-0.5 from -50 dBm.
  * **The dongle model at -62 dBm** (AFSK at 80 kHz): PER 0.04 (0.04) for the base mode and 0.09 (0.04) for 16-QAM 3/4, with a 12 dB cut. That is close to what happened on 2026-10-26, where 6-7 bursts of a run were lost.
  * **8 bits:** losses from -62 dBm.
  * **The v1 neighbour at 80 kHz and -40 dBm costs 25-44 % even with 14 bits.** That is its own transmit skirt (41-70 dB, task 0027), a TX-mask matter, not the front end.
  * **The first edge model was wrong:** without the 2 ms ramp, the blocker's hard switch-on / off cost the burst at each edge even with 14 bits. I added the ramp, since real transmitters ramp up.
* **Against the planning note** (`docs/hardware/frontend-dynamic-range.md`, corrected there):
  * The note's "12 bits survive -40 dBm without gain reduction" is about 15 dB optimistic. With full scale where the weak base mode keeps its NF, 12 bits hold -55 dBm, and with an ideal AGC -45 dBm.
  * "14 bits survive -30 dBm" is 10 dB optimistic: 14 bits hold -40 dBm fixed, -30 dBm with an ideal AGC.
  * The cause: the note sets the gain for a -110 dBm wanted signal, while the base mode works down to -117 dBm.
  * "8 bits survive nothing above about -62 dBm" holds for the dongle (8 bits at 28.8 MS/s, 8.9 bits effective): losses at -62 dBm.

## Task 0032: real thresholds in the tools, rate-controller candidate (2026-10-28, simulation on the sim box)
**1. Option.** `sim/real_thresholds.json` (from `analysis/results/real_threshold_20261028`, `python3 sim/real_threshold.py --make-json`).
`sim/impulse_sim.threshold_db(..., real=True)` returns the measured value; `analysis.onair_report.predicted_per(..., real=True)` shifts the
abstraction's PER curve along the SNR axis so that its flat 10 % point sits at the measured one (shape kept). `--real-thresholds` on
`onair_report` and `drive_test` (default off); both state the set used in the report and in results.json (`threshold_set`). Tests:
`tests/test_real_thresholds.py` (default values pinned, 10 % point within 0.05 dB of the json). Simulations of tasks 0024-0031 keep their numbers.

**2. Candidate.** `modem/olla.py`: `design_options(lower_db=...)`, `Olla(lower_db=...)`; `sim/ratecontrol.run(lower_db=..., rung_metric=...)`;
`--lower-db` on `sim/rc_sweep.py` and `sim/trace_rc.py`. Default 0 is bit-identical (tests/test_olla.py). New metrics: mode changes per
minute (ping-pong) and "one rung too low" = share of bursts where an option with a higher information rate would have had an expected
codeword PER below 10 % on that burst's actual channel (hindsight, same abstraction; an upper bound, the genie's knowledge).
Runs (box, 54 jobs, one at a time):
* `sim/rc_sweep.py` (flat Rayleigh 0.5 / 5 / 13.4 Hz, 10-35 dB, 512-4096 B, lowering 0 / 0.5 / 1 / 2 dB):
  `analysis/results/rc_candidate_20261028/rayleigh/`.
* `sim/rc_field.py` (new): field-derived channels from the statistics of 2026-10-25/26 (static Rice K 24 dB; moving K 12.5 dB with 4.2 dB
  shadowing; hill K 5.8 dB with 7.5 dB shadowing; highway K 4.3 dB at 13.4 Hz with 3.9 dB shadowing and 30 dB dropouts of 2-10 s about
  every 30 s; Rayleigh 0.5 / 5 / 13.4 Hz; static with a 5 % SNR-independent codeword loss = impulses the blanker misses), 3 channel
  realisations per cell, once with the channel following the abstraction (`field_abstraction.json`) and once with the measured receiver
  (`--real-rx`: every codeword and header PER curve shifted by real - abstraction of its mode and rate, `field_real_rx.json`).
  ALPINE / STRESS are delay-spread profiles for the equalizer; the controller's abstraction is flat, so they are not separate channels.
  Field traces as `frames.csv` exist only for the sounder runs (D1, phase 0); the v1 field runs have burst lists, hence the statistical model.

Goodput of the candidate against today's controller (mean / worst / best over SNR 10-35 dB and 512 / 2048 B, relative):
| channel | lower 0.5 dB | lower 1 dB | lower 2 dB |
|---|---|---|---|
| static, real receiver | -1.1 % (-4.7 / +0.5) | -2.1 % (-7.2 / +0.7) | -3.0 % (-12.3 / +0.6) |
| moving, real receiver | -0.7 % | -0.9 % (-6.2 / +0.4) | -1.7 % (-10.2 / 0) |
| hill, real receiver | -1.1 % | -1.0 % (-4.4 / +2.0) | -1.9 % |
| highway (dropouts), real receiver | +4.2 % | +7.2 % (-6.0 / +26.3) | +13.3 % (-12.2 / +47.2) |
| Rayleigh 0.5 / 5 / 13.4 Hz, real receiver | +0.6 / -1.2 / -0.2 % | -0.6 / +0.7 / +1.9 % | -1.1 / -1.0 / +0.7 % |
| static + 5 % impulse loss, real receiver | -0.3 % | -0.7 % (-3.9 / +0.9) | -1.0 % |
| all channels, abstraction receiver | within +-1.7 % except highway +3 / +8 / +14 % | | |
Codeword PER stays at the 10 % equilibrium in every case; the mode changes per minute change by at most +7 / min at 1 dB (+12 at 2 dB,
highway). Flat Rayleigh (rc_sweep, single realisation): differences within +-2 kbps, i.e. the seed noise.
* **Why so little:** the OLLA margin is adaptive (+0.3 dB per failed codeword, -0.033 per good one); a constant offset of the thresholds is
  taken back by the margin within a few dozen codewords. With the real receiver (2 dB better than the abstraction) today's controller
  already gains: static 10 dB 20.5 -> 28.1 kbps, moving 20 dB 32.8 -> 40.2 kbps (2 kB) without any change, because its margin settles 2 dB lower.
* **Where lowering hurts:** static channels near a rung boundary with the real receiver (20 dB, 2 kB: 67.6 -> 64.6 kbps at 1 dB, 62.3 at
  2 dB; codeword PER 0.01 -> 0.06 / 0.10, mode changes 6 -> 31 / 50 per min): the controller is pushed onto the higher rung and pays with
  ping-pong. With impulses the controller's margin already rises for the losses the SNR does not explain; lowering changes this by < 1 %
  (the abstraction cannot model impulses before the blanker in detail). Fast fading: no systematic effect (Rayleigh 13.4 Hz within +-2 %).
* **Where it helps:** dropouts (highway). Each lost ACK raises the margin by 1 dB (up to +12 dB), and after the dropout the margin creeps
  down at 0.033 dB per good codeword; a lower threshold shortens that recovery. The same gain is better obtained directly (faster margin
  recovery after a run of lost ACKs, or resetting the margin when the first ACK after a dropout reports a good SNR) without the static cost.
* **Result:** the 1 dB lowering is not worth making the default (mean -2 % to +2 % except dropouts, worst -7 % on static channels). It stays
  behind the switch. Proposed instead (owner's decision): a dropout-recovery rule for the margin, simulated the same way.

**3. Field check** (`analysis/threshold_check.py`, `analysis/results/threshold_check_20261028/`): see that report. 10 stationary runs, per-burst
SNR, maximum-likelihood shift of the PER curve per mode and rate with a 95 % interval. The real thresholds hold to within about 1 dB with a
+0.5 dB bias (field needs slightly more), the abstraction is 1.5 dB pessimistic; largest well determined deviation +1.5 dB (16-QAM 2/3, 3/4 and
64-QAM 2/3 at 14.15 k); 64-QAM at 28.3 k within +-0.4 dB. Blanker and filter were off in these burst lists (engine-off runs: at most 2
payloads difference per run, task 0029; impulse bursts excluded for the engine-on runs). Not covered: moving runs, sites at 3-8 dB, QPSK above
1/2 at 28.3 k. **4. Field-day note:** `docs/field-day-plan.md`, section "Threshold confirmation (task 0032)".

## Task 0031: transmit spectrum, neighbour-channel tolerance, what limits a 40 kHz grid (2026-10-28/29)
**1. Digital spectrum** (`sim/tx_spectrum.py`, `analysis/results/tx_spectrum_20261028/tables.json`, `spectra.png`): the v1 ladder stream as
`sounder.tx` builds it (all 11 modes at 28.3 / 14.15 / 7.08 k, ramp 4, gaps 20 ms), Welch with a Kaiser-14 window (analysis floor below
-140 dBc). Power in 34 kHz at 40 / 60 / 80 / 120 kHz: mean **-64.0 / -69.7 / -71.9 / -73.0 dBc**, max-hold over 9 ms segments -54.1 / -62.5 /
-64.8 / -66.3 dBc (20-40 kHz in 20 kHz: mean -62.3, max-hold -50.8 dBc). Burst edges are only a few dB worse than mid-burst (start -67, end
-59, mid -63 dBc at 40 kHz). **The digital skirt is set by the truncated RRC (span 16, rectangular window), not by the burst ramp**: ramps of
8 / 16 / 32 symbols (raised cosine, Hann², Blackman) and a preamble amplitude ramp change nothing (within 0.3 dB). A Kaiser window on the
RRC taps removes it: span 16 beta 6 -100.8 / -106.6 / -108.9 / -110.0 dBc mean, no extra airtime; span 24 beta 6 -113 dBc at 40 kHz
(+0.71 / 1.13 ms per burst at 28.3 / 7.08 k). Above 113.2 kHz (Nyquist of 226.4 kS/s) the table gives the zero-stuffed "images" view
(what the DAC sees before the Lime's interpolation filters); the ideal-interpolation view is in `summary.json` (not committed).
Shaping options (TX only, default bit-exact, tests/test_tx_shaping.py): `sounder.frame_v1.Shaping` (`ramp`, `shape`, `mode` extend|taper,
`span`, `beta`, `pre`), `sounder.tx --ramp-shape --ramp-mode --rrc-span --rrc-window BETA --preamble-ramp N`.

**2. FSU, real Lime output** (`python3 -m bench.tx_spectrum_fsu`, conducted, switch path fsu, `bench/results/tx_spectrum_20261028T220035Z/`):
the same ladder at the on-air operating points (gain 52 / -12.04 dBFS = -10 dBm at the antenna port, Lime port -6.1 dBm; gain 64 /
-14.12 dBFS = 0 dBm, Lime port +3.8 dBm); span 300 kHz, RBW 1 kHz, VBW 3 kHz, RMS detector, 50 power-averaged sweeps (AVER:TYPE LIN), RF
attenuation 20 and 10 dB, reference level raised until no overload, gated sweep (IF-power trigger, 2 ms after the burst start for 8 ms),
the FSU's ACP function (34 kHz channels at 40 / 80 / 120 kHz) with and without noise correction; the analyzer floor with the switch at term.
Commands checked in the manual (chapter 6) and against the error queue (`bench/fsu-scpi-notes.md`).
| window (dBc of the channel) | -10 dBm point | 0 dBm point | digital (item 1, mean) | FSU floor | TX without signal (gain 64) |
|---|---|---|---|---|---|
| 34 kHz at 40 kHz | -54.3 / -55.4 | -53.9 / -54.0 | -64.0 | -82 to -98 | -66.0 |
| 34 kHz at 60 kHz | -54.8 / -55.0 | -54.3 / -53.9 | -69.7 | -82 to -98 | -67.3 |
| 34 kHz at 80 kHz | -57.8 / -57.9 | -56.9 / -56.7 | -71.9 | -82 to -98 | -65.7 |
| 34 kHz at 120 kHz | -61.0 / -61.5 | -59.5 / -59.6 | -73.0 | -82 to -98 | -59.8 |
| 20 kHz, 20-40 kHz | -56.7 / -57.0 | -55.9 / -55.7 | -62.3 | -84 to -100 | -66.8 |
(worse side; attenuation 20 / 10 dB.) Gated (mid-burst) and ungated agree within 0.5 dB, the ACP function within 0.5 dB, noise correction
changes it by at most 0.6 dB, and the result does not depend on the level (-10 / 0 dBm) or the attenuation: **the skirt is the transmitter's,
25-45 dB above the measurement floor, and burst edges do not add to it.** Without signal it falls by about 12 dB (it scales with the signal;
the 120 kHz window contains a signal-independent component near 100-120 kHz). **CW check** (`cw_phase_noise.py`, carrier at fc + 10 kHz,
gain 52): -56.3 / -55.6 / -59.8 / -64.8 dBc in 34 kHz at 40 / 60 / 80 / 120 kHz from the carrier = **-101.6 / -100.9 / -105.1 / -110.1 dBc/Hz**.
The skirt of the modulated signal is this LO phase noise convolved with the 34 kHz spectrum (about 2 dB higher, flat to about 60 kHz with
the PLL's peaking, then falling): **the "pedestal" of task 0003 is the Lime's LO phase noise**, not DAC noise; it is 10-15 dB above the
digital skirt, so no baseband shaping can lower the measured spectrum.

**3. Tolerance** (`python3 sim/acs_sim.py --part tol --bursts 24 --modes all --shaping span=16,beta=6 --ped-dbc 54`, box, 24 bursts per
cell, `analysis/results/tx_neighbour_20261028/tol_curves.json`): level of a v1 neighbour (random ladder bursts, generated at 4 x 226.4 kS/s
and decimated, no aliasing) above the wanted burst at which the wanted PER passes 10 %; wanted at its real threshold + 3 dB, rx_v1 with the
channel filter; worse side; range = 64-QAM 5/6 ... QPSK 1/2. "+ Lime" adds the measured skirt as a flat noise pedestal 54 dB below the
neighbour's in-band density, +-75 kHz around it, scaled with the neighbour (-99.3 dBc/Hz).
| neighbour TX | 28.3 k at 40 / 60 / 80 kHz | 7.08 k at 40 / 60 / 80 kHz |
|---|---|---|
| today, ideal LO (digital skirt only) | 39-57 / 45-62 / 47-65 dB | 50-64 / 53-67 / 55-70 dB |
| **today + Lime (the present hardware)** | **31-49 / 32-49 / 38-55 dB** | **40-54 / 40-54 / (55-66) dB** |
| Kaiser span 16 beta 6, ideal LO | 75-95 / 82-100 / 85-102 dB | 84-100 / 90-105 / 92-108 dB |
| Kaiser span 16 beta 6 + Lime | 34-49 / 33-49 / 38-57 dB | 40-55 / 40-55 / (65-67) dB |
The 7.08 k values at 80 kHz with the Lime are optimistic: the pedestal model ends at +-75 kHz, the real phase noise continues (-105 dBc/Hz at
80 kHz, -110 at 120 kHz), so they are closer to the 60 kHz values + 4 dB. Rule of thumb from the table: with the pedestal the tolerance is the
skirt's level below the neighbour (54 dB at 40-60 kHz) minus 5 dB (QPSK 1/2) to 23 dB (64-QAM 5/6 at 28.3 k); every dB less skirt is a dB more
tolerance up to the digital limit. Not modelled: the receiver's own LO phase noise (reciprocal mixing of the strong neighbour, the same
mechanism on the receive side; RTL-SDR and the final front end not measured) and the ADC dynamic range of task 0030.

**4. Shaping variants:** see item 1 (skirt, airtime) and item 3 (tolerance). Own-link loss (`--part ownloss`, 1500 bursts per point, paired,
SNR at 10 % PER against today, logistic fit over
5 points, paired bootstrap error; `analysis/results/tx_neighbour_20261028/ownloss_fits.json`): Kaiser span 16 beta 6 +0.01 to +0.07 dB (worst
64-QAM 3/4 at 28.3 k, +0.073 +- 0.019 dB), span 16 beta 4 at most +0.04 dB, span 24 beta 6 -0.04 to +0.01 dB, preamble ramp 8 -0.04 to 0 dB
(QPSK 1/2, 16-QAM 3/4, 64-QAM 3/4 at 28.3 and 7.08 k): all within the 0.1 dB criterion. Proposal: ADR 0024 (Kaiser beta 6 on the span-16 RRC). Old recordings: the receiver is unchanged and the default TX is bit-exact, so nothing changes for
them; new bursts with a Kaiser RRC are decoded by the unchanged receiver (tests/test_tx_shaping.py).

**5. Filtering in the TX chain and requirements:** `docs/hardware/tx-spectrum.md`. **6. Summary for the owner:** same file, first section.

## Task 0033 item 1: dropout-recovery rule for the OLLA margin (2026-10-29, simulation on the sim box)
**Rule (modem/olla.py, `Olla(dropout_rule=...)`, default "none" = bit-identical, tests/test_olla.py unchanged and passing; new tests added there).**
A "dropout" is a run of >= N lost ACKs (N = `drop_n`; one lost ACK is normal, 2 already triggers the fall-back to the base mode). The run
records the margin and the filtered SNR just before it. On the first ACK after the run: **b** sets the margin back to its pre-run value when the
reported SNR is within 3 dB of the SNR before the run; **a** lets the margin fall by `fast_step` (0.5 or 1 dB) per good codeword until it is
back at the pre-run value, then 0.033 as before; **c** = b where its condition holds, else a. Failed codewords always add 0.3 dB.
`sim/ratecontrol.run(dropout_rule, drop_n, fast_step, reset_snr_db, lost_to_base, trace)` has the same arithmetic (test: same decisions as
modem.olla on a 6 s dropout; `none` identical to HEAD's run() on 6 seeds). The rule is a controller option, not an option-table property, so
it is not in build_options / design_options / sim_options (those carry only the thresholds); `sim/rc_field.py --dropout-rule none,a:0.5,c:0.5:3`
(spec `rule[:fast_step[:N]]`, crossed with `--lower`). **Note:** `sim/ratecontrol.run` has no base-mode fall-back after 2 lost ACKs unless
`lost_to_base=2` is passed (modem/olla.py has it); the field matrix keeps the task 0032 behaviour (off) for comparability, the dropout test runs both.

**Method.** Field matrix as task 0032 (`sim/rc_field.py`, 8 channels, SNR 10-35 dB step 5, 512 / 2048 B, 300 s, olla lower 0, rules
none, a:0.5, a:1, b, c:0.5, c:1, c:0.5:3, plus genie / base), **6 channel realisations per cell** (0032: 3), paired (same channel and random draws for every rule);
once with the abstraction receiver, once with `--real-rx`. Dropout test (`sim/rc_dropout.py`, new): one 30 dB dropout of 2 / 5 / 10 s at
t = 60 s on static (Rice 24 dB, 0.5 Hz) and moving (Rice 12.5 dB, 6.7 Hz, 4.2 dB shadowing), SNR 10-35 dB, 2048 B, 20 seeds per case, same rules, with
and without the base-mode fall-back (ltb0 / ltb2). Recovery time = from the end of the dropout to the start of the first 5 s window with >= 90 %
of the pre-dropout goodput (mean of 30..60 s); windows look forward (a trailing window would contain the dropout); cap 130 s (censored share in the json).
Box commands (one job, 54 jobs, about 40 min): `sim-start dropout bash -c "python3 sim/rc_field.py --lower 0 --dropout-rule none,a:0.5,a:1,b,c:0.5,c:1,c:0.5:3 --seeds 6 --jobs 54 --out analysis/results/rc_dropout_20261029/field_abstraction.json && ...--real-rx... field_real_rx.json && python3 sim/rc_dropout.py --snrs 10,15,20,25,30,35 --seeds 20 --rules <same> --jobs 54 --out .../dropout_abstraction.json && ... --real-rx ... dropout_real_rx.json"`,
`sim-sync-down . analysis/results/rc_dropout_20261029`, then `python3 sim/rc_dropout_report.py` (summary.json; raw per-seed files are git-ignored).

**Goodput change against today's controller** (mean over the cells of a channel / worst cell / best cell; +- = 95 % half-width of the paired
per-seed mean, rough). Real receiver (`--real-rx`), the case that matters:
| channel | b | a (0.5 dB) | c (0.5 dB, N=2) | **c (0.5 dB, N=3)** |
|---|---|---|---|---|
| static, impulses | 0.0 (no run of lost ACKs ever occurs: identical) | 0.0 | 0.0 | 0.0 |
| moving | +0.3 (-1.3 / +2.7) | -0.2 (-6.5 / +2.1) | 0.0 (-5.7 / +3.4) | +0.2 (0 / +1.3) +-0.4 |
| hill | +1.9 (-2.2 / +11) | +5.7 (-2.7 / +21) | +7.5 (-4.6 / +42) | +2.3 (-4.2 / +11) +-2.3 |
| highway (dropouts) | +18.5 (-1.0 / +54) | +44 (-5.6 / +131) | +49.5 (-10 / +133) | **+50 (-2.6 / +133) +-14** |
| Rayleigh 0.5 / 5 / 13.4 Hz | +3.9 / +1.0 / -0.1 | +9.6 / +0.3 / -0.1 | +9.2 / +0.4 / -0.1 | +0.3 / -0.2 / -0.1 (worst -0.8 / -2.5 / -1.1) |
Abstraction receiver: the same picture (c N=3: moving +0.8, hill +2.6, highway +41, Rayleigh +0.8 / +0.3 / -0.2 %; worst cells -4.5 / -11 (highway) / -3 / -0.6 / -2.4 %).
**Codeword PER** (mean over cells, today -> rule): Rayleigh 13.4 Hz 0.114 -> 0.113 (c N=3; N=2 0.113; a 0.113-0.115), abstraction 0.150 -> 0.150-0.153; static / impulses 0.037 / 0.072
(real) unchanged (the rule never fires). Rayleigh 0.5 Hz is where N=2 and a cost something: PER 0.120 -> 0.128-0.130 (single cells +0.04), with c N=3 0.120 (+0.008 in the worst cell).
Highway 0.218 -> 0.215, hill 0.246 -> 0.247. **Mode changes per minute** rise by 3-5 % for a / c N=2 (moving 89.5 -> 93-97, hill 78 -> 90-95, highway 60 -> 88-94,
Rayleigh 0.5 98.6 -> 114-118) and with c N=3 by 2-9 % on moving / hill / Rayleigh (moving 91, hill 85, Rayleigh 0.5 100.5) but also +50 % on highway (60 -> 90: the controller stays on the high rungs after the dropouts instead of sitting low, and ping-pongs there like the fading channels do); rule b alone: highway 72. **Time one rung too low** (hindsight upper bound): static 0.089, moving 0.375, hill 0.512, highway 0.569 -> 0.474 (c N=3), Rayleigh unchanged +-0.02.

**Dropout test** (recovery time, mean over SNR 10-35 dB and 20 seeds, real receiver; seconds; ltb0 = sim as 0032, ltb2 = with the base-mode fall-back of modem/olla.py):
| case | today ltb0 / ltb2 | b | a 0.5 | c 0.5 (N=2) | c 0.5 N=3 |
|---|---|---|---|---|---|
| static 2 s | 6.5 / 3.4 | 0.9 / 2.0 | 0.8 / 2.0 | 0.7 / 1.9 | 0.7 / 1.9 |
| static 5 s | 20.1 / 8.2 | 1.8 / 2.1 | 2.0 / 2.1 | 1.4 / 2.1 | 1.4 / 2.1 |
| static 10 s | 31.8 / 21.7 | 2.0 / 2.5 | 3.0 / 2.8 | 1.8 / 2.1 | 1.8 / 2.1 |
| moving 2 s | 7.6 / 5.0 | 4.6 / 3.7 | 3.0 / 3.9 | 2.5 / 2.8 | 3.1 / 3.5 |
| moving 5 s | 20.2 / 12.0 | 11.3 / 6.2 | 3.9 / 3.1 | 3.8 / 2.6 | 3.8 / 2.6 |
| moving 10 s | 28.1 / 25.7 | 17.0 / 15.5 | 4.5 / 3.3 | 4.1 / 2.5 | 3.4 / 2.5 |
(abstraction receiver: within +-1 s of these; today's 5 s / 10 s static 19 / 29 s, c 1.5 / 1.5 s.) Fast decay (a) is what helps; b alone helps on static
channels (the SNR after the dropout is the same) but not on moving ones (the report differs by more than 3 dB from the pre-run value: b 11-17 s against a 3-4 s).
Step 1 dB against 0.5 dB: the same within the statistics (+-0.5 s).

**Verdict.** Against the ADR 0016 criteria (codeword PER near the 10 % equilibrium, goodput not below today's, no ping-pong, no mode-change
excess), the rule **c with N = 3, fast_step 0.5 dB, reset window 3 dB** is neutral or better on every channel in the mean (all means within
+-0.4 points of today or higher; the CI half-widths are 0.3-2.3 points; the worst single cells, -4 % on moving / hill and -2.6 % highway in the real
receiver, are 6-seed noise: no channel mean is negative beyond its CI), the codeword PER does not rise on Rayleigh 13.4 Hz (0.114 -> 0.113) or with 5 % impulse loss
(no change at all, the rule does not fire: single lost codewords are not lost ACKs), mode changes rise by at most 9 % except highway (+50 %, 60 -> 90 per min, the same level as hill / Rayleigh), and it is clearly better on dropouts
(highway +50 % goodput, recovery after a 5-10 s dropout 20-30 s -> 2-4 s). N = 2 gains a little more on hill and Rayleigh 0.5 Hz but raises the PER
there (0.120 -> 0.129) and the mode changes (+19 %): lost ACKs in deep fades are not dropouts. Without the reset (a alone) the PER side effect is similar to N = 2.
**Recommended: c, N = 3, fast_step 0.5 dB, reset 3 dB** (`Olla(dropout_rule="c", drop_n=3)`, default fast_step 0.5, reset_snr_db 3). Not made the default (owner decides).
**Uncertainty:** 6 channel realisations per cell (paired, 300 s each; highway has about 10 dropouts per run, the +-14 points CI on it is rough), the dropout model (30 dB, 2-10 s, abstraction
SNR reports, +-1 dB report error) is the field-derived assumption of task 0032, not a measurement; the field has 22 loss stretches in one run. The abstraction's burst durations
(~0.1-0.4 s) make N = 3 about 0.5-1 s of lost bursts; with other burst lengths N should be checked. Not simulated: interaction with the lost-ACK fall-back at 28.3 -> base after
N = 2 on real hardware beyond the ltb2 case above, and an ACK lost for reasons other than a dropout (it needs N = 3 in a row to fire).

**Proposed ADR 0016 update text (not applied):** "Update 2026-10-29 (task 0033): after a run of N = 3 or more lost ACKs the first ACK either takes the margin back to the value it had
before the run (reported SNR within 3 dB of the filtered SNR before the run) or starts a fast decay of 0.5 dB per good codeword down to that value (then 0.033 dB as before). Simulated
on the field-derived channels (6 realisations per cell, abstraction and measured receiver): goodput +50 % on highway with 2-10 s dropouts, recovery after 5-10 s dropouts 2-4 s instead of 20-30 s,
no change on static and impulse channels (the rule does not fire), -0.2 to +2.3 % on moving, hill and Rayleigh channels, codeword PER unchanged (Rayleigh 13.4 Hz 0.114 -> 0.113), mode changes at most +9 %.
Option `dropout_rule="c", drop_n=3` in modem/olla.py; off by default until the owner decides."
Files: `modem/olla.py`, `sim/ratecontrol.py`, `sim/rc_field.py`, `sim/rc_dropout.py`, `sim/rc_dropout_report.py`, `tests/test_olla.py`, `analysis/results/rc_dropout_20261029/` (field_*.json, summary.json).

## Task 0033 item 2: reciprocal mixing of the RTL-SDR (2026-10-29, conducted bench)
Setup (owner, `docs/hardware/rx-phase-noise-setup.md`): Lime TX -> switch RF2 -> 48 dB chain -> RTL-SDR (R820T, antenna off); no extra
attenuator available, so the input reached -44 dBm at most (34 dB below the damage level; the run started at -107 dBm). Tool
`bench/rx_phase_noise.py --chain-loss-db 48 --offsets 40e3,60e3,80e3 --tx-gains 0:64:8 --tuner-gains 19.7,28,38.6`; CW from the Lime 40 / 60 /
80 kHz above the measured 34 kHz channel (144.925 MHz), RTL-SDR at 250 kS/s, floor with the TX off; 76 TX runs, 0 underflows, switch at term
afterwards. Results `bench/results/rx_pn_20261029T183251Z/` (points.csv, results.json). Input levels are the operating-point table minus 48 dB
(the switch adds about 1.3 dB, so the real inputs are about 1 dB lower).

Result: **the skirt stays at or below the dongle's own floor at every unclipped level.** The channel power stays within -2.4 to +0.7 dB of
the floor from -107 dBm up to about 2 dB below clipping. Only the last unclipped point shows anything: TUNER 38.6 (reads back as 38.0),
carrier -0.4 dBFS (-60.5 dBm), 40 kHz: 2.5 dB over the floor = -99.8 dBc/Hz (receiver + Lime together), against the Lime's own
-101.6 dBc/Hz on the FSU (task 0031); 60 kHz similar but already clipping (11 %). The clean bound from the highest unclipped point per setting:
receiver + source skirt below **-97.4 to -98.6 dBc/Hz at 40-80 kHz** (TUNER 19.7 / 28 / 38.6; at 38.6 for 60 / 80 kHz only -91 dBc/Hz,
because the next step clipped). No slope could be fitted (fewer than 2 points more than 3 dB over the floor).

Reading: the dongle spans about 50-53 dB from a CW at clipping to its floor in 34 kHz (more than the 45-48 dB of the task 0016 burst
calibration: a CW clips later than a burst). The Lime's skirt (-56 dBc in 34 kHz) lies just at that limit, so the bench sees the source, not the
receiver. **The RTL-SDR's reciprocal mixing is not worse than about -98 dBc/Hz at 40-80 kHz, and the one point above the floor is
consistent with the Lime alone (+1.8 dB, within the error of a 2.5 dB excess).** Its neighbour tolerance is set by its 8-bit dynamic range
(task 0030) before its LO phase noise. This is a bound set by the dynamic range, not a phase-noise number. What the final front end needs
(-118 to -128 dBc/Hz, `docs/hardware/tx-spectrum.md`) cannot be measured with this equipment: it needs a low-phase-noise signal generator
(better than about -130 dBc/Hz at 40 kHz) and a receiver with more dynamic range than 8 bits; step B (the HackRF as a second source) would not
change that, because the dongle's range, not the source, is the limit. Not done; nothing bought.

## Task 0036: burst search v2 (Python, proposed before the C++ freeze, 2026-10-30)
Module `analysis/rx_v1_search.py`, switch `rx_v1_sync.detect(method="fast")` / `METHOD`, `field_check --search fast`, `rx_opcount --search fast`;
default unchanged (v1, bit-exact). Design and decision: ADR 0025. Results: `analysis/results/search_v2_20261030/` (sim box for 3a-e,
`sim/search_study.py`; PC for 3f and 4, `analysis/search_regression.py`, `analysis/rx_opcount.py`).

| Acceptance item | Result | Met |
|---|---|---|
| 2 FFT points on noise 10x fewer | 39.4 -> 4.09 M/s (9.6x) | just missed |
| 2 MF MACs 10x fewer | 1470 -> 15 M/s (97x) | yes |
| 2 total Python CPU 5x lower (noise / ladder) | noise 1361 -> 278 ms/s (4.9x); ladder 808 -> 473 (1.7x); Site A 0.64-0.71x | noise just missed; ladder no (decoding dominates; the search alone is 4-7x cheaper) |
| 3a SNR at 10 % PER within 0.1 dB, all 33 pairs, CFO -13..+13 kHz incl. cell borders | mean -0.005 dB, worst +0.032 +- 0.017 dB, none > 2 se | yes |
| 3b estimate errors | refine start std 0.61 / 0.61 samples, CFO std 0.93 / 0.99 Hz; detect n0 p01/p99 -4/+4 (v1 -2/+3) samples (1/8-symbol grid; refine corrects it) | yes |
| 3c detection near and below the base threshold (QPSK 1/2 7.08k, 400 bursts per point) | at threshold 99.75 / 99.75 %; -1..-3 dB headers within 1-5 bursts either way; -4..-8 dB (no header decodes) 0.5-2.5 points lower | at and near threshold yes; far below no (shortfall) |
| 3d false candidates | noise and 24 interference cases: 0 (v1 up to 0.025/s); Site A about 0.00-0.01/s both; about 10 ms of post-detect work per false candidate in both | yes |
| 3e back-to-back ladder (20 ms gaps) and overlapping bursts | 810 / 810 headers, payloads 708 / 709 and 402 / 403; overlap identical | yes |
| 3f field days (25 recordings) | payloads 17191 / 17185 (+6), at most -1 per run; headers 24183 / 24206 (-23, -14 on the HackRF run 201823Z, 0 payloads either way) | in total yes, not every run | [**Invalid (task 0056):** rests on the HackRF recordings of 2026-10-24 with replayed buffers; see docs/hackrf-recording-gaps-0054.md. The -14 HackRF headers of this row are not meaningful; the other 24 recordings stand.] |

Findings on the way: (1) a 9 ms ranking window after the edge is biased by the Frank preamble's stepped tones (18 % wrong first band near
threshold); 36 ms fixes it. (2) A burst at the same CFO 21 ms after another one (HackRF recordings) defeats an after/before ratio; the band
with the most absolute power after the edge is always searched as well. (3) 256 instead of 128 bins and more fine cells change nothing; top-3
ranking halves the far-below-threshold shortfall for 25 % more FFT points. Open: the remaining HackRF header difference; the owner's
decision on the default and on top-2/top-3; test vectors and `docs/cpp-handoff.md` after acceptance.

## Task 0038 item 1: TX characterisation of the HackRF One clone (FSU, conducted, 2026-10-30)
Setup (owner, `docs/hardware/bench-switch-setup.md`): HackRF RF port -> 38 dB attenuator -> FSU RF input, no switch, no antenna. Readings
carry a 38 dB level offset (nominal pad, cable not measured), so all levels are at the HackRF connector. First contact at VGA 0 / AMP off
with 20 dB FSU attenuation, then upwards; the FSU input never exceeded -29 dBm, so 10 dB FSU attenuation was used after the first run.
Backend `sounder/hackrf.py` (SoapySDR driver `hackrf`, SoapyHackRF 0.3.4, firmware API 1.06): waveforms at 226.4 kS/s, stateful FIR
interpolation by 13 (device rate 2.9432 MS/s, see the spurs below), baseband filter 1.75 MHz, VGA 0 / AMP 0 right after opening and on
mute/close. Script `bench/hackrf_tx_fsu.py`, results `bench/results/hackrf_tx_20261030/` (results.json, spectra, spurious plots; the
first run at x10 in `..._x10/`), power table `bench/hackrf_operating_point.json`.

**Output power and maximum** (CW at fc + 10 kHz, -6 dBFS): VGA 0-47 dB in 1 dB steps gives about 0.9 dB per step, AMP adds 12 dB; VGA 0 /
AMP off -54.5 dBm, VGA 47 / AMP on +2.8 dBm at -6 dBFS. Against the digital level the output is linear within 0.2 dB up to 0 dBFS:
**maximum +8.4 dBm CW at full scale** (VGA 47, AMP on, 144.925 MHz); with the 64-QAM ladder (peak-to-mean 7.3 dB, RMS at most -7.5 dBFS to
stay below full scale) the maximum is **+0.9 dBm** mean. Operating points: -10 dBm = VGA 40, AMP on, -12.1 dBFS; 0 dBm = VGA 47, AMP on,
-8.8 dBFS (measured -10.8 / -0.4 dBm channel power: the pad and cable losses are not calibrated, 0.4-0.8 dB). The ADR 0013 limit (0 dBm
at the antenna port) is just reachable; there is no headroom above it without a PA.
**Frequency:** -44.6 Hz at 144.935 MHz = **-0.31 ppm** against the FSU's internal reference (task 0009: -0.2 to -0.3 ppm); Soapy reports
"clock source: external" for this clone.
**LO leakage and image** (CW 10 kHz off centre): LO at fc about -40 dBm absolute at the high gains (-40 dBc at 0 dBm, in the middle of the
channel, comparable with the Lime's stored null), -16 dBc at VGA 0; image -42 to -48 dBc at the operating points. No correction was applied.
**Spurs near the carrier depend on the device rate** (CW, 600 kHz span, 1 kHz RBW): at 2.264 MS/s (x10) -40 dBc lines at +-40 kHz (inside
the next channel), at x9 +-25 kHz, at x12 +-48 kHz, at x20 -38 dBc at +-48 kHz; at **x13 (2.9432 MS/s) every line within +-100 kHz is
-49 dBc or lower**, hence the default. They do not scale with the digital level (clock-related, not part of the waveform).
**Skirt / adjacent-channel power (the main result):** the v1 ladder (11 modes x 3 rates, 250 B, -12 dBFS ... -7.5 dBFS) at -10 / 0 / +0.9 dBm:
| window | -10 dBm | 0 dBm | +0.9 dBm | Lime (task 0031) |
|---|---|---|---|---|
| 34 kHz at 40 kHz | -39.1 | -40.1 | -40.2 | -56 |
| 34 kHz at 60 kHz | -37.4 | -38.0 | -38.1 | -57 |
| 34 kHz at 80 kHz | -37.1 | -37.6 | -37.7 | -58 |
| 34 kHz at 120 kHz | -36.5 | -37.2 | -37.2 | -61 |
| 20 kHz, 20-40 kHz | -42.8 | -44.3 | -44.3 | -57 |
(dBc, worse side, FSU ACP function within 0.5 dB; no overload.) The CW alone shows the same skirt: -40.0 / -38.2 / -37.8 / -37.3 dBc in
34 kHz at 40 / 60 / 80 / 120 kHz = **-85 to -83 dBc/Hz, flat to beyond 120 kHz**. It does not depend on the FSU attenuation (0 / 10 dB), it
is the same for every split of VGA, AMP and digital level, and it disappears without a signal (zero samples at the same gain: the FSU
floor, -71 dBm in 34 kHz): **the skirt is proportional to the carrier, i.e. LO phase noise (or multiplicative noise) of the HackRF, about
18-20 dB worse than the Lime** at 40-80 kHz. No baseband shaping and no filter can lower it. Consequences: as a neighbour at 40 kHz the
HackRF's own skirt is 40 dB below its channel power, so by the rule of thumb of task 0031 it tolerates only about 17 dB (64-QAM 5/6) to
35 dB (QPSK 1/2) of level difference; integrated over its own channel (+-17 kHz) the same density gives a transmitter SINR ceiling of about
38 dB minus the close-in part, enough for 64-QAM (21-24 dB). The HackRF is fine as the second station of a point-to-point closed loop, not as
a model of the product's TX spectrum.
**Harmonics and spurious** (`bench.spurious` segments and targeted readings, 64-QAM ladder, no filter, offset 38 dB):
| product | 0 dBm | +0.9 dBm | limit (transmit) |
|---|---|---|---|
| 2 f_LO (289.85 MHz) | -42.1 dBm (-43 dBc) | -40.2 dBm | -13 dBm: margin 29 / 27 dB |
| 3 f_LO | -52.1 dBm (-52 dBc) | -47.9 dBm (-50 dBc) | margin 39 / 35 dB |
| 4-7 f_LO | at the floor (-54 to -55 dBm) | same | > 41 dB |
| fc +- 226.4 kHz (interpolation images) | -47 dBm | -46 to -47 dBm | > 33 dB |
| fc +- 2.94 MHz (DAC images) | -60 dBm (floor) | same | > 46 dB |
Unlike the Lime (3 f_LO -10.7 dBc, 5 f_LO -15 dBc, ADR 0011) the HackRF's dominant product is the 2nd harmonic at -43 dBc; odd harmonics are
much lower. Lines at 0.16-0.6 MHz (-51 to -56 dBm port-referred) appear the same in stand-by (stream stopped) and are not from the
transmitter (analyzer near 0 Hz). **Stand-by** cannot be assessed on this path: behind the 38 dB pad the FSU floor is -55 dBm (100 kHz RBW)
and -43.5 dBm (1 MHz RBW) at the port, above the limits -57 / -47 dBm; with the stream stopped the channel power at fc reads -61 dBm in
34 kHz (= floor). A stand-by check needs a path with at most 10 dB.
**Filtering before radiating:** at the ADR 0013 levels (-10 dBm default, 0 dBm maximum) every product is at least 27 dB below the -13 dBm
transmit limit without a filter; the Homemade1 band-pass (`docs/hardware/tx-output-filter.md`) adds its rejection at 2 f_LO and is still to
be used on air (and is mandatory with any PA: the 2nd harmonic at -43 dBc needs about 17 dB more for the 60 dB of a 25 W system). The
adjacent-channel skirt is not reduced by any filter. Open: the stand-by measurement, the pad and cable calibration (0.4-0.8 dB), and a
decision whether the HackRF's -40 dBc at 40 kHz is acceptable for on-air tests next to other users of the 2 m data segment.

## Task 0039 items 1-3: search v2 conditions of ADR 0025 (2026-10-30, PC and sim box)
Code `analysis/rx_v1_search.py` (method "fast"; the default `METHOD = "v1"` is unchanged), `analysis/search_misses.py`, `sim/search_latency.py`,
`sim/search_study.py` (variants `fast:after18`, `fast:prog`). Results `analysis/results/search_v2_misses_20261030/` (per-miss traces `misses.json.gz`,
regression after the edge fix `field_regression_fix1.*`), `analysis/results/search_v2_latency_20261030/`, `analysis/results/search_v2_0039/`
(final field regression, acceptance parts, `opcount_fast/`).

**Item 1, the missing field headers.** Every header that only one method decodes was decoded again with a log of each search call.
* Main cause: the edge rule. Search v2 accepted an edge only if it was the largest window-sum ratio within +-(W-1); v1 takes the peaks of
  `scipy.signal.find_peaks(r, height=1.15, distance=W)`, which keeps a lower peak next to a higher one if it is the earlier peak at a burst
  start. On the HackRF run 201823Z, bursts 21 ms after another one lost their edge. Fix: v2 uses the same `find_peaks` rule. Headers -23 -> -7 [**Invalid (task 0056):** rests on the HackRF recordings of 2026-10-24 with replayed buffers; see docs/hackrf-recording-gaps-0054.md.]
  (24 199 against 24 206), payloads +7, 201823Z -14 -> -3.
* The remaining 14 v1-only headers: 2 ranking misses (201228Z, the true band not in the top 2), 4 wrong winning hypotheses (100524Z, burst at
  -30 Hz between two hypotheses: the +3 kHz map had the higher coarse peak on the Frank ambiguity ridge, its cell won and the true cell was never
  refined), 7 with the same first cell but different alternative cells (symmetric with 7 fast-only headers of the same kind), 1 at the
  threshold (rho 0.2997). Fix for the second class: every hypothesis whose coarse peak is at least `FINE_RATIO` = 0.85 of the best gets the fine
  stage and the best fine rho wins, as in v1.
* Final regression (25 recordings, 434 windows, final field path, sim box): headers 24 202 against 24 206 (-4; 11 v1-only, 7 fast-only),
  payloads 17 193 against 17 185 (+8), CPU 8587 against 18 467 s (2.2x). Per run at most -3 headers (201823Z, no payloads either way) and -1 payload.
* Cost of the fixes on noise (`rx_opcount --search fast`): FFT points 4.09 -> 4.31 M/s (v1 39.4), Python CPU 309 ms per s of input (ladder 491).

**Item 2, ranking window and latency.** Input cut at burst start + L, L bisected (0.1 ms) for the shortest cut at which the burst is found
(search) and its header decodes; the ranking window may not be shortened at the cut (strict). 100 bursts per cell, CFO +-13 kHz: ACK bursts at
Es/N0 3 / 6 / 15 dB, QPSK 1/2 7.08k and 64-QAM 5/6 28.3k at threshold + 1 and + 10 dB.

| variant | search found (median, ms after burst start) | header decoded (median = p90, ms) |
|---|---|---|
| v1 | 20.5-20.9 | 41.0 |
| fast (36 ms ranking) | 37.0-37.3 | 41.0 |
| fast:after18 (18 ms) | 20.5-20.8 | 41.0 |
| fast:prog (9 ms, accept rho >= 0.5) | 20.5-20.8 | 41.0 |

The header is complete 36.75 ms after the burst start; it decodes 4.2 ms later for every variant, because refine's own window needs those
samples. The 36 ms ranking costs no header (ACK) latency, only processing headroom (processing time not included).

**Acceptance of the variants (task 0036 criteria, sim box, 400 bursts per point, paired with v1).**
* PER (33 mode/rate pairs, CFO +-13 kHz): SNR at 10 % PER worst +0.034 +- 0.016 dB (16-QAM 1/2 at 14.15k), mean -0.003 dB, no pair above
  0.1 dB, identical for all three variants. Detection 65 983 of 66 000 for all, headers 65 889 against 65 892, payloads 52 346 against 52 259.
* Base mode QPSK 1/2 7.08k from threshold -8 to 0 dB: at and above -4 dB fast equals v1 within 1-4 bursts of 400. 5-8 dB below threshold
  (no header decodes) detection is 0.5-2.3 points below v1 with 36 ms, 1.5-4.0 points with 18 ms, 0.5-1.5 points with progressive.
* False candidates: none for all variants on noise and on the 24 interference cases (v1: 7 in 24 min). FFT points on noise 4.18 M/s (36 ms),
  4.06 (18 ms), 5.76 (progressive, +38 %).
* Back-to-back ladder bursts (20 ms gaps, SNR 15 and 8 dB) and overlapping bursts (10 dB): identical to v1 for all variants.

Conclusion: keep 36 ms. The shorter and progressive windows gain no header latency; 18 ms loses detection below threshold, progressive costs
38 % more FFT work. With items 1 and 2 done, both conditions of ADR 0025 are met; the default switch is the owner's decision. Specification for
the C++ port with test vectors: `docs/cpp-handoff.md`, section "Burst search v2" (item 5; `sim/search_vectors.py`, `tests/test_search_vectors.py`).

## Task 0039 item 4: does the sample-clock search change the decoded result? (2026-10-30)
Script `sim/sclock_study.py`, results `analysis/results/sclock_20261030/` (`summary.md` with all pooled tables and per-cell rows, `results.json.gz`). Sim box,
`MODEM_JOBS=27 sim-start --force sclock python3 sim/sclock_study.py --bursts 120 --jobs 27 --out analysis/results/sclock_20261030` (about 2.5 h).
No default and no analysis code changed; the variants are monkeypatches of `rx_v1.SFO_TRACK/SFO_RANGE/SFO_STEP` inside the study.
**Set-up.** Payload 250 B / 1 kB / 2 kB (frame v1 allows 7936 user bytes in 16 codewords), 28.3k / 14.15k / 7.08k, QPSK 1/2, 16-QAM 3/4, 64-QAM 5/6,
receiver clock offset 0, +-10, +-25, +-50 ppm applied to the noise-free burst by cubic-spline resampling (s[k] evaluated at k / (1 + ppm 1e-6); noise and CFO
added afterwards), CFO uniform in +-5 kHz, SNR = real 10 % threshold + 1 dB and + 3 dB (pooled), 120 bursts per cell, every variant on the identical input
and the same noise for all offsets (paired). 12 960 bursts per variant and nonzero offset magnitude (6480 at 0 ppm). Variants: `full` = today (13 points, +-90 ppm step 15,
skipped below 30 pilots), `none` (single point 0 ppm), `coarse5` (+-60 ppm step 30, same refinement), skip rules `skip8` / `skip4` (skip when burst
duration x 50 ppm < 1/8 or 1/4 symbol, i.e. N_symbols < 2500 / 5000; N = training + payload symbols); the rule depends on the burst only, so a skip variant
equals `none` or `full` bit for bit and is derived from them (checked directly with `--direct-skip` on a small set). Added after seeing the data: `skip20`
(1/20 symbol, N < 1000, else full) and `skip20+coarse5` (else coarse5). The drift over a burst is N x ppm symbols, i.e. a burst of 17 307 symbols
(2 kB QPSK 1/2) drifts 0.87 symbol at 50 ppm; the hardware limit is +-50 ppm.

Per payload class at 50 ppm (both signs, both SNRs; PER in %; diff = PER(none) - PER(full) in percentage points, 95 % paired CI; differs = fraction of bursts with a different
decoded result `none` against `full`):
| size | mode | N sym | drift at 50 ppm [sym] | full | none | coarse5 | skip 1/8 | skip 1/4 | diff none | diff coarse5 | differs none % |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 250 | QPSK 1/2 | 2211 | 0.11 | 0.8 | 0.7 | 0.7 | 0.7 | 0.7 | -0.1 +- 0.3 | -0.07 +- 0.24 | 0.3 |
| 250 | 16-QAM 3/4 | 763 | 0.04 | 0.7 | 0.8 | 0.7 | 0.8 | 0.8 | +0.1 +- 0.4 | +0.00 +- 0.19 | 0.6 |
| 250 | 64-QAM 5/6 | 473 | 0.02 | 0.8 | 0.8 | 0.8 | 0.8 | 0.8 | +0.0 +- 0.0 | +0.00 +- 0.00 | 0.0 |
| 1000 | QPSK 1/2 | 8692 | 0.43 | 1.5 | 16.2 | 1.7 | 1.5 | 1.5 | +14.7 +- 1.9 | +0.14 +- 0.33 | 15.6 |
| 1000 | 16-QAM 3/4 | 2924 | 0.15 | 2.0 | 10.0 | 2.2 | 2.0 | 10.0 | +8.0 +- 1.4 | +0.14 +- 0.33 | 8.8 |
| 1000 | 64-QAM 5/6 | 1770 | 0.09 | 1.5 | 24.8 | 1.5 | 24.8 | 24.8 | +23.3 +- 2.2 | +0.07 +- 0.30 | 24.7 |
| 2000 | QPSK 1/2 | 17307 | 0.87 | 2.6 | 100 | 4.0 | 2.6 | 2.6 | +97.4 +- 0.8 | +1.39 +- 0.77 | 100 |
| 2000 | 16-QAM 3/4 | 5797 | 0.29 | 3.8 | 93.5 | 4.5 | 3.8 | 3.8 | +89.7 +- 1.6 | +0.69 +- 0.69 | 93.5 |
| 2000 | 64-QAM 5/6 | 3493 | 0.17 | 3.0 | 100 | 4.0 | 3.0 | 100 | +97.0 +- 0.9 | +0.97 +- 0.79 | 100 |
The rates give the same picture (the drift in symbols is what counts; table pooled over the three rates, per-rate rows in `summary.md`). At 0 ppm no variant differs
from `full` beyond noise (`none` -0.06 +- 0.15 pp, 0.4 % of the bursts have a different decoded result, i.e. noise-level flips of marginal bursts); at 10 ppm `none`
costs +0.5 pp, at 25 ppm +8 pp, at 50 ppm +36.7 pp (pooled over all sizes and modes).

Cost and loss pooled over all cells and offsets (CPU = payload stage `time.process_time` per burst on a sim-box core, mean over cells, so dominated by what the matrix
contains; trainings = `EQ.train` calls per burst; PER difference against `full`, offsets 0-50 ppm pooled):
| variant | CPU s | CPU % | trainings | diff pooled (pp) | diff at 50 ppm (pp) |
|---|---|---|---|---|---|
| full (today) | 0.125 | 100 | 48.7 | 0 | 0 |
| none | 0.068 | 55 | 14.0 | +12.9 +- 0.3 | +36.7 +- 0.8 |
| coarse5 | 0.090 | 72 | 27.4 | +0.12 +- 0.05 | +0.37 +- 0.16 |
| skip 1/8 symbol | 0.113 | 90 | 35.7 | +0.80 +- 0.09 | +2.60 +- 0.28 |
| skip 1/4 symbol | 0.102 | 81 | 27.0 | +5.21 +- 0.21 | +14.3 +- 0.6 |
| skip 1/20 symbol (N < 1000) | 0.122 | 97 | 44.4 | -0.01 +- 0.02 | +0.02 +- 0.04 |
| skip 1/20 + coarse5 | 0.089 | 71 | 25.7 | +0.12 +- 0.05 | +0.39 +- 0.17 |
The grid is 39 of the 53 trainings of a long burst and 46 % of its payload-stage CPU; for a 2 kB burst full 0.22 s, none 0.13 s, coarse5 0.16 s.

**Findings.** (1) The search matters from about 0.05-0.1 symbol of drift: at 0.09 symbol (1 kB 64-QAM at 50 ppm) `none` already loses 23 pp, at 0.04 (250 B 16-QAM) nothing.
Sensitivity grows with the constellation order, so a fixed "fraction of a symbol" rule must be small: 1/8 and 1/4 symbol are too large (skip 1/8 costs +23 pp for 1 kB 64-QAM at 50 ppm,
skip 1/4 +97 pp for 2 kB 64-QAM and +8 pp for 1 kB 16-QAM). (2) 1/20 symbol (N < 1000 symbols, i.e. 250 B in 16- and 64-QAM, which is almost all of the 250 B traffic in the high modes) is loss-free
but saves only 3 % of the mean CPU of this matrix (about a quarter of the payload CPU of the 250 B bursts). 250 B QPSK 1/2 (2211 symbols, 0.11 symbol) also showed no loss at 120 bursts per cell
(-0.1 +- 0.3 pp) but the margin to the 64-QAM cliff (0.09 symbol) says not to skip it. (3) `coarse5` (5 points, +-60 step 30) costs 28 % of the CPU less at +0.12 +- 0.05 pp PER overall,
+0.37 +- 0.16 pp at 50 ppm and +1.4 +- 0.8 pp for the longest burst (2 kB QPSK 1/2, 0.87 symbol): a measurable but small loss, concentrated where the drift exceeds 0.5 symbol.
**Proposal (not applied):** skip the grid below 1000 symbols (drift under 1/20 symbol at 50 ppm) and use a 5-point grid (+-60 ppm step 30) above; CPU 71 % of today, PER cost
+0.1 pp (0.4 pp at 50 ppm). If the loss of long bursts matters, test a coarse-to-fine search (5 points, then two refinement points around the minimum, 7 trainings groups instead of 13)
as a follow-up; it was not simulated here. Keep the full grid as the default until the owner decides.

## Task 0039 item 4, real recordings (2026-10-31)
Option `rx_v1.SFO_GRID = "proposal"` (default `"full"`, bit-exact as before; constants `SFO_PROP_RANGE/STEP/SKIP` = 60 / 30 / 1000): no search when training + payload < 1000 symbols,
otherwise the 5-point grid +-60 ppm with the same parabolic refinement (the study's `skip20+coarse5`). Script `analysis/sclock_field.py`, results `analysis/results/sclock_field_20261031/`
(`summary.md` with all per-recording rows, `results.json`, `bursts.json.gz` with one row per burst: recording, mode, rate, symbols, pilots, sfo of both grids, payload OK of both). Sim box,
`sim-start sclockfield python3 -m analysis.sclock_field --jobs 54 --out analysis/results/sclock_field_20261031` (471 s wall). Test: `tests/test_rx_v1_sfo_grid.py`.
**Method.** All 32 `rec_*.cf32` (30 RTL-SDR, 2 HackRF; 448 windows of 10 s; the 25 of the field regression plus 7 recordings of 20 s), final field path (blanker + channel filter + in-channel retry),
search v2, each window decoded twice in the same worker (full grid, proposal). Not used: `rehearsal_0017_ladder*` (Lime loopback, one clock for TX and RX). Bursts are paired by start;
`sfo_ppm` is the payload-stage estimate of the full grid (positive: receiver clock fast); long = >= 1000 symbols, short < 1000; bursts with fewer than 30 pilots are not estimated by either grid.
Failed bursts give edge values (no minimum in the grid), so the distribution uses payload-OK bursts.
| | full (today) | proposal |
|---|---|---|
| payload bursts (all paired) | 24 193 | 24 193 |
| payload OK | 17 193 | 17 226 (+33) |
| only OK in this grid, all / short / long | 23 / 22 / 1 | 56 / 53 / 3 |
| payload-stage CPU (box core s) | 2159 | 1094 (0.51) |
| equalizer trainings | 1 375 731 | 611 331 (0.44) |
| whole window decode CPU (box core s) | 13 118 | 11 548 (0.88) |
Measured sfo (full grid, payload-OK bursts, RTL-SDR; no HackRF burst decodes in either grid, so no HackRF value):
| group | n | median | p1 | p99 | min | max | > 45 ppm | > 60 ppm |
|---|---|---|---|---|---|---|---|---|
| long, all 20 recordings with long OK bursts | 9 347 | +18.1 | -32.6 | +67.7 | -90 | +90 | 4.9 % | 2.0 % |
| short | 6 997 | +17.2 | -63.8 | +90.0 | -90 | +90 | 17.8 % | 8.4 % |
Per recording the median of the long bursts is +14.4 ... +22.1 ppm (24 and 25 Oct and 26 Oct alike; tuner correction setting +30 ppm in all files, TX = Lime); the MAD scatter of single estimates is 4-10 ppm in clean runs
and 15-34 ppm in the Doppler / weak-burst runs (24T200930Z, 25T140231Z-150221Z, 26T100025Z-101104Z), which hold nearly all the bursts beyond +-60 ppm (their medians are the same). The estimate of
short bursts scatters over the whole +-90 grid (30-60 pilots). The longest real burst has 2211 symbols (drift 0.11 symbol at 50 ppm).
**Conclusion.** The clock offset of the real chain is a constant +17 to +20 ppm, 40 ppm inside the +-60 grid of the proposal; the tails beyond +-45 / +-60 ppm are estimate noise on weak or Doppler-affected
bursts, not a different clock (criterion of the ADR 0025 addendum met for the offset, not literally for the single-burst tails). The proposal decodes 33 bursts more than today (all but four on short bursts, where the search only adds
noise; sign test p = 4.5e-4) and halves the payload-stage CPU (whole decode 12 % less). Limit: the recorded bursts are at most 2211 symbols, where the search does not matter in simulation either, so the field data neither confirm nor
contradict the simulated loss for 1-2 kB bursts, and there is no HackRF measurement. Note that the RTL-SDR value includes the tuner correction of +30 ppm that was set in the recordings.
**On-air check (priorities update 34, "real sfo_ppm distribution (clock grid decision)").** Send 1-2 kB bursts (8700-17 300 symbols, QPSK 1/2 and 16-QAM 3/4) via the antenna path at the usual on-air conditions, record with the RTL-SDR
and the HackRF (clock source external) in parallel, decode with `sclock_field` and read the sfo of the long bursts per receiver: the offset should lie near +18 ppm (RTL) and within a few ppm (HackRF), well inside +-60 ppm, and the proposal must decode
at least as many long bursts as the full grid. Only then change the default.

## Task 0038 item 2: HackRF backend and API timing (2026-10-30, conducted, HackRF -> 38 dB -> FSU)
* `sounder.tx --device hackrf` (default stays the Lime) with the same safety rules as the Lime. On air, the power in dBm sets VGA, AMP and the digital level from `bench/hackrf_operating_point.json`: -10 dBm gives VGA 40 + AMP at -12.1 dBFS, 0 dBm gives VGA 47 + AMP at -8.8 dBFS. Requests above 0 dBm or the measured maximum are refused. The recorder already had a HackRF path (`analysis.record --device hackrf --rate 226.4e3`: x9 = 2.0376 MS/s, then decimated). Tests: `tests/test_hackrf_backend.py`.
* API timing (`bench/hackrf_timing.py`, 10 repetitions, median / p90; `bench/results/hackrf_timing_txrx_20261030/`, RX only: `hackrf_timing_rx_20261030/`):

| step | median | p90 |
|---|---|---|
| open -> first RX samples | 92 ms | 96 ms |
| RX activate -> first samples | 66 ms | 66 ms |
| RX -> TX (stop RX, configure, first write) | 4.2 ms | 5.0 ms |
| TX -> RX (stop TX, configure, first samples) | 69.6 ms | 71.6 ms |

  The TX -> RX time is the critical one: 66 ms pass before the first receive samples. This is consistent with one 256 kB USB transfer at 2.0376 MS/s (4.08 MB/s), not checked against the driver. With it the HackRF misses the start of an answer that arrives within about 70 ms; the exchange time of ADR 0016 is 90 ms. Next: smaller transfers (SoapyHackRF stream arguments) or a higher device rate, then the RF-level timing with the Lime in the combiner set-up (`docs/hardware/bench-combiner-setup.md`, steps C1-C4, proposal for the SNR range and dropouts).
* **On-air check:** the closed loop with radio ACK on air (priorities update 34, tasks 0038 item 3 / 0040). Measure the ACK turn-around time at the HackRF field station, and count the ACKs it misses after its own transmission.

## Task 0038, combiner step C1: HackRF stand-by output and pad check (2026-10-31, HackRF -> 10 dB -> FSU)
Script `bench/hackrf_c1.py`, results `bench/results/hackrf_c1_20261031/` (reference) and `.../standby/`. VGA at most 20 with AMP off.
* **Pad check:** CW at -6 dBFS, VGA 0 / 10 / 20 (AMP off), read through the 10 dB pad: -54.85 / -45.43 / -34.45 dBm. Through the 38 dB pad (item 1) the same settings read 0.38 / 0.19 / 0.13 dB higher. The two nominal pad values agree within 0.4 dB, so the item-1 power table stays valid.
* **Stand-by** (150 kHz - 4 GHz scan, the targeted harmonics and DAC images, in-channel level at fc; FSU attenuation 10 dB, floors -86 / -76 / -76 / -71 dBm in 10 kHz / 100 kHz / 100 kHz / 1 MHz):

| state | worst margin to the stand-by limit | at fc (4 kHz / 34 kHz) | lines above the floor |
|---|---|---|---|
| open (configured, no stream, lowest gain) | 18.8 dB (FSU floor) | < -98 / -89 dBm (floor) | none |
| rx (receive stream at fc, AMP off) | 18.9 dB (FSU floor) | < -98 / -89 dBm (floor) | none |
| tx_idle (TX stream, zero samples, VGA 0; not a stand-by state) | 3.2 dB | -90 / -87 dBm | 40.0 MHz -65 dBm, 731 MHz -61.5 dBm, 2.773 GHz -50.2 dBm |

  Result: the HackRF meets the stand-by limits (-57 / -47 dBm) with at least 18.8 dB margin while it is open or receiving. All its stand-by readings are at the FSU floor. An idle HackRF therefore puts less than -134 dBm (4 kHz) into the Lime RX through the 36 dB combiner path, which is negligible. An open TX stream without signal is not a stand-by state: the station has to stop the TX stream between bursts (as `HackRfTx.transmit` does), not keep it open muted.
* **On-air check:** none needed for the stand-by limit; it is conducted and floor-limited. The field station should leave the TX stream closed between bursts; verify that in the log of the closed-loop run.

## Task 0038, combiner bench calibration W1-W3 and C4 (2026-10-31)
The resistive splitter was replaced by the owner's homemade Wilkinson splitter, because one SMA centre pin of the resistive splitter is damaged; the C2/C3 values are void. Paths: HackRF <-> Lime TX 32.7 dB, HackRF <-> Lime RX 32.8 dB, both flat within 0.2 dB over 144-146 MHz. Output isolation is 25.4 dB, so the Lime TX -> Lime RX path through the splitter is 85.9 dB (computed). The Lime actually hears itself at 66 dB through on-board coupling. Receiver floors in 34 kHz: Lime -121 dBm (gain 50); HackRF -106 dBm (LNA/VGA 40/30, AMP off), which is limited by its converter at lower gains. Details, k factors and the SNR budget: `docs/hardware/bench-combiner-setup.md`, `bench/combiner_paths.json`, `bench/results/combiner_c4_20261031/`.
**On-air check:** the HackRF as a field receiver is about 15 dB less sensitive than the Lime without AMP (noise figure about 23 dB at 40/30). In the closed-loop field run, compare the HackRF's header SNR with that of the RTL-SDR recording the same bursts.

## Task 0038 item 3: conducted two-station loop (2026-10-31, Wilkinson combiner bench, no antenna, nothing radiates)
Code: `sounder/two_station.py` (LimeStation, HackRfStation, FakeStation/FakeBus, StationPair, measure_noise), `sounder/rx_impair.py` (digital noise + dropout profile), `analysis/two_station_loop.py` (`--smoke`, `--turnaround`, `--loop`; hardware runs need `--conducted`, `--fake` for the software pair), tests `tests/test_two_station.py` (software pair). `analysis.link_test.Link` is reused unchanged in behaviour (three optional hooks: `t_proto` in the tag, per-receiver release floor, `found()`). Results `analysis/results/two_station_20261031/` (summary.json, small CSVs), smoke run `two_station_smoke_20261031/`.
Set-up: Lime TX gain 40 (-20 dBm at the port), RX gain 50, HackRF TX VGA 26 / AMP off (-35 dBm), RX LNA/VGA 32/20, AMP off; Lime sees -68 dBm, HackRF -53 dBm. Noise floors (in-band, dBFS per sample): Lime -61.5, HackRF -52 to -54 (HackRF in-band is 2-4 dB above its wide-band floor: Lime idle LO leakage). Native SNR 48-50 dB.

**Findings about the HackRF as transmitter (all measured on the Lime RX stream):**
* The first RF sample leaves **184 ms after activateStream** at 2.94 MS/s (x13): the driver queues 4 zero-filled USB transfers of 131072 samples first (carrier leakage at -47 dBFS is visible for 180 ms before the burst). At x26 (5.9 MS/s) 98 ms, x44 (10 MS/s) about 62 ms.
* The driver sends only complete 131072-sample buffers: the last partial buffer (up to 44 ms of the burst) never left the host until the burst was padded with zeros to a multiple of 131072. `HackRfStation` pads and keeps the stream up for 208 ms after the last write.
* The first TX after opening is lost: one zero-sample warm-up cycle at start.
* After a TX the SoapyHackRF RX/TX rate and frequency must be set again (done at every switch).
* The RX stream restarts 35 ms (median) after the end of the HackRF burst, a margin of 260-340 ms to the Lime's ACK: the earlier 66 ms "TX -> RX" is not a limit here because the first USB transfer is delivered late (64 ms) but covers the samples from the start of the stream.

**Turn-around** (30 exchanges each way, 60-byte data burst, responder polls its stream in 1 ms blocks, 3 ms quiet = end of burst, then decode and ACK at once; gap measured on the Lime RX stream from the end of the first burst to the start of the ACK proper):

| | a2b: Lime data, HackRF answers (x13 / RX 9) | a2b with HackRF TX x26, RX x18 | b2a: HackRF data, Lime answers |
|---|---|---|---|
| gap median / p90 | **405 / 436 ms** | 282 / 297 ms | **354 / 366 ms** |
| decode (Python rx_v1) | 141 ms | 132 ms | 145 ms |
| host: API call to first write | 12 ms | 21 ms | 49 ms (Lime TX queue) |
| HackRF RX -> TX switch | 3.6 ms (stop RX 0.6) | 3.6 ms | - |
| HackRF TX start until ACK on air | 180 ms (carrier on 225 ms after the burst end) | 92 ms | - |
| HackRF RX delivery lag (burst end vs the Lime stream) | 33 ms median, up to 62 | 15 ms | - |
| rest (Lime TX FIFO, Lime RX delivery, hold 3 ms) | - | - | 157 ms |
| ACK still caught by the sender | 30/30 | 30/30 | 30/30 (HackRF RX back 35 ms after its burst) |

What limits it: (1) the Python decode (about 145 ms for a 60-byte burst; hardware or the C receiver is not comparable), (2) the HackRF TX start (180 ms, set by the driver queue and the sample rate), (3) the 64 ms RX transfer (up to 62 ms late), (4) the Lime TX stream FIFO (about 100 ms). ADR 0016 assumes 90 ms for the whole exchange; with this host and driver the physical turn-around is 280-405 ms, so on air the ACK timeout and the repeat timing must be set by the measured turn-around, not by the 5 ms protocol constant (goodput below is therefore protocol-time as in `link_test`).

**Closed loop** (OLLA, ACK bitmap + SINR report, 2048-byte bursts, 55-60 exchanges per cell, SNR in 34 kHz set by digital noise on the received window, effective SNR logged = target; goodput in protocol time; exchange wall time 1.5 s = 7 x protocol time):

| target SNR | a2b goodput / cw PER | b2a goodput / cw PER | modes used |
|---|---|---|---|
| native (50 dB) | 64.4 kbps / 0 | 64.4 / 0 | 64-QAM 5/6 |
| 30 dB | 64.4 / 0 | 64.4 / 0 | 64-QAM 5/6 |
| 20 dB | 63.1 / 0.010 | 63.1 / 0.007 | 64-QAM 5/6, 3/4 |
| 12 dB | 42.8 / 0.067 | 44.3 / 0.050 | 16-QAM 3/4, 2/3 |
| 6 dB | 27.3 / 0.065 | 27.3 / 0.073 | QPSK 3/4, 5/6 |

No ACK was lost in the static cells (no-feedback fraction 0). Dropouts (3 s every 20 s, first at 8 s protocol time, SNR 30 dB): at -30 dB depth no ACK is lost (header at 7 kbaud survives 0 dB SNR in 34 kHz), goodput 53.9 kbps for both rules; at -40 dB, 2048-byte bursts: 4.6 % of exchanges without feedback, 51.2 kbps, both directions, **rule none and rule c identical**; 512-byte bursts (a2b): 26.0 kbps, 5.1 %, identical. Reason: a lost exchange in the base mode lasts 2.5 s (2048 bytes), so a 3 s dropout costs only 1-2 exchanges and never a run of 2 lost ACKs (rule c needs `drop_n` = 2). The comparison needs shorter dropouts relative to the exchange or a longer schedule (not run: wall time 7 x protocol).
Limits of this first matrix: one seed, 55-60 exchanges per cell (PER resolution about 0.01), static cable channel (no fading), the TX EVM / LO leakage of both transmitters is in the SINR report but the SNR target counts only the noise added; HackRF run at -35 dBm VGA 26 (AMP off), x13 and 2.04 MS/s RX; the x26 / RX x18 variant is a bench stand-in and not spur-checked.

**On-air variant (task 0044 item 5, prepared, not run):** `python3 -m analysis.two_station_loop --transmit ...` (gates in `analysis/two_station_onair.py`, tests `tests/test_two_station_onair.py`, 43, fakes only; `--transmit` is exclusive with `--conducted` and `--fake`). Station A = Lime on the direct path (Lime TX -> Homemade1 -> antenna, no switch, `bench.switch` never imported, table `bench/operating_point_direct.json`), station B = HackRF. **`StationPair` is one-PC** (both stations are objects in one process; the receiver's stream, clock and indices are read directly, the gap is timed on the Lime stream), so the on-air variant is both radios on one PC at one site with two antennas. The real field geometry (Lime at home, HackRF + laptop in the field) needs a split that is not built: a station server per PC (send, rx, now, release, noise floor) behind a socket, a shared time base (GPS / NTP) for latency and ACK timeout, and the Link controller on one side with the network round trip inside the 0.3-0.4 s turn-around.
Gates, all before a radio opens: callsign in every header (pack / unpack round trip; every data and ACK burst uses `--callsign`); Lime at most 0 dBm, HackRF at most -10 dBm since the owner decision of 2026-10-31 (no filter; default -10 for both, no override), HackRF AMP off unless `--hackrf-amp` (with AMP off the table reaches only -12.3 dBm, so -10 dBm needs `--hackrf-amp` or `--hackrf-dbm -13` or lower); every symbol rate inside the 2 m data segment around `--freq`; owner flags `direct_antenna_path_confirmed` and the new `hackrf_onair_confirmed` (committed `false` in `bench/switch_config.json`, the owner sets `true` in `bench/switch_config.local.json`); typed confirmation naming both stations (`OE3TEC OE3TEC`, no `--yes`); `--session-max` at most 600 s, enforced inside turn-around series and loop cells; listen-before-talk always on, once at the start (`sounder.tx.run_lbt`: RTL-SDR, HackRF or manual, 30-60 s, sensitivity check): the station classes have no calibrated channel check of their own and the half-duplex HackRF cannot listen while it answers, so there is no per-burst LBT. One JSON line per run in `logs/onair.jsonl` (`"tool": "analysis.two_station_loop"`, both stations, powers, frequency, LBT, bursts, duration, status) plus a heartbeat every 60 s; both radios muted and closed on errors, Ctrl-C and SIGTERM (`StationPair.close` stops, mutes and closes every station; new `mute()` on the station classes).
**Owner decisions 2026-10-31 (planning update 37):** the HackRF may transmit **without a band-pass filter** for short tests (this variant): at most -10 dBm (now a separate gate, `HACKRF_MAX_DBM`; the Lime keeps 0 dBm at most) and at most 600 s; `hackrf_onair_confirmed` now means that the owner accepts the missing filter (harmonics 27-29 dB below the limit at the measured points, skirt -40 dBc at 40 kHz, task 0038 item 1), and the refusal and confirmation texts say so. The closed on-air loop is **not** on the long-burst field day; it follows after the open RTL-SDR field tests.
Command the owner would run (home PC, both radios attached, two antennas, HackRF without filter at -10 dBm):
`python3 -m analysis.two_station_loop --transmit --loop --snr native --directions a2b,b2a --protocol-s 30 --max-wall 150 --session-max 600 --freq 144.925e6 --lime-dbm -10 --hackrf-dbm -10 --hackrf-amp --callsign OE3TEC --lbt-device rtlsdr`
(first a `--smoke --transmit` run: three turn-arounds and one 4 s loop cell per direction). The owner must confirm: (1) ADR 0013 go-ahead for this run; (2) `"hackrf_onair_confirmed": true` in `bench/switch_config.local.json` only when the 2 m band-pass filter is between the HackRF TX port and its antenna (task 0038 item 1: skirt -40 dBc at 40 kHz, harmonics 27-29 dB below the limit without filter; the HackRF power is at its connector, the filter loss is not included); (3) `direct_antenna_path_confirmed` (Lime TX -> Homemade1 -> antenna); (4) the Lime RX port has its own antenna or receive path and both RX gains suit real levels (the defaults, Lime RX 50 dB and HackRF 32/20, are the bench settings behind 66 dB of coupling or 33 dB of attenuation: lower `--lime-rx-gain` and `--hackrf-rx` for antennas 10-100 m apart); (5) the HackRF AMP at -10 dBm (VGA 40 AMP on is the measured -10 dBm point of task 0038 item 1) or a lower power without AMP; (6) the antenna spacing and path give 10-30 dB SNR; (7) the sample rate x13 / x9 settings are the spur-checked ones, nothing else changed.
Not done: any real start, the two-PC split, a per-burst channel check, a spur / spectrum check of the HackRF with the real band-pass filter and antenna.

**On-air check (priorities update 34: closed loop with radio ACK, rate controller, dropout rule c, HackRF as second station):** needs (1) the owner's go-ahead for that run (ADR 0013); (2) the HackRF behind the Homemade1 band-pass (task 0038 item 1 gives the filtering need), at -10 dBm at the antenna port at most, TX stream closed between bursts, callsign OE3TEC (already in every header), LBT on; (3) two sites with a path loss that puts the SNR in 10-30 dB (the Lime at home on RF3 with the switch, the HackRF + laptop in the field), frequencies 144.925 MHz (data segment) with a channel-quiet check; (4) procedure: run `analysis.two_station_loop`-style exchanges with the real radios on both ends (the Lime end with the switch path `antenna`), 10-minute runs, log per burst the API call time, the first/last write and where the burst is found; measure the turn-around on the Lime stream as here (end of the data burst to the ACK) and count ACKs the HackRF misses; compare the HackRF header SNR with the RTL-SDR recording of the same bursts; (5) a dropout-rule comparison needs real shadowing or the software schedule with shorter bursts. Expected from the bench: ACK turn-around 0.3-0.4 s, so the ACK timeout of the field software must be at least 0.6 s.

## Task 0043: field TX without the bench switch, and the field-command check (2026-10-31)
- **`sounder.tx --path direct`** (Lime TX -> Homemade1 -> antenna): on air only, never imports `bench.switch` or opens the relay board; needs `--transmit`, the typed callsign and the owner flag `direct_antenna_path_confirmed` in `bench/switch_config.local.json` (refused before the Lime opens); refused with `--conducted`; `--path antenna` refused while the switch is uncabled, with a pointer to `direct`. Lime muted and closed on errors, Ctrl-C and SIGTERM as before. Tests `tests/test_tx_direct_path.py` (21, no hardware).
- **Per-path antenna loss:** `bench/operating_point.json` has `path_loss_db` (antenna 1.49 = assumed RF3 1.32 + Homemade1 0.17; direct 0.17); `settings_for(..., path=)` picks gain and level from the Lime power target + path loss; no fallback between paths. `--path direct` prefers `bench/operating_point_direct.json`.
- **Direct-chain table, measured 2026-10-31** (`python3 -m bench.operating_point --chain direct --ext-att-db 0 --fsu-att-db 20 --freq 144.880e6`; owner cabling Lime TX -> Homemade1 -> FSU, no pads; results `bench/results/operating_point_direct_20261031T080406Z/`): power at the Homemade1 output, field antenna cable not included (not measurable; the antenna sees less by its loss). Lookup: -20 dBm = gain 40 / -13.2 dBFS, -10 dBm = gain 50 / -13.3 dBFS, 0 dBm = gain 58 / -12.0 dBFS. Against the old table's antenna column the direct chain gives 2.7-3.7 dB more at the same gain (median about 2.9 dB); 1.32 dB of it is the assumed switch loss, the rest is not separable from day-to-day and frequency (144.880 vs 144.925 MHz) differences of the Lime. A note was added to `docs/field-results-20261025.md` and `-20261026.md`.
- **LO null at 144.880 MHz, 2026-10-31** (`python3 -m bench.rs_measure --steps dcnull --no-switch --freq 144.88e6`): -56.8 / -54.8 / -48.4 / -61.8 dBc at null gains 40 / 56 / 60 / 64, stored in `bench/lime_tx_correction.json` beside the 144.925 MHz entry (results `bench/results/20261031T080143Z/`).
- **`tools/check_field_commands.py`** (+ `tests/test_check_field_commands.py`, fast part; `--run` part marked slow): every `python -m` command of `docs/field-day-plan.md`, `docs/field-runbook.md`, `docs/onair-test-procedure.md`, `analysis/README.md`, `sounder/README.md` against the live argparse parsers (module, flags, choices); `--run` runs the TX commands as dry runs (ladder with `--alternate-rrc-window 6` and `--power-schedule`), `field_check` (also `--noise-only`) on the dry-run I/Q and `threshold_check --split-by-shaping` on a log in the format `sounder.tx` writes. Result: 64 commands, 0 problems; all `--run` steps ok; one three-rate cycle 48.3 s (28300 alone 10.5 s), 334 of 334 dry-run bursts assigned to their cycle and shaping. In the sync report since 2026-10-31.
- **Semantic check of `field_check` with search v2** (real recording `rec_rtlsdr_20261026T085433Z`, 180 s, three rates, 1244 bursts, 4-core i5-4570S): decode 119-140 s with the compare paths (127 s all cores; 184 s at `--jobs 2`), 50-57 s with `--no-compare` (75 s at 2 jobs), identical bursts and table. PRELIMINARY table after 33 s (13 s with `--no-compare`), holding only the first 3-4 windows (223 of 1244 bursts; PER of single rows off by up to 12 points). Documents changed: `--no-compare` in the site range run, new decode times, the runbook's blanker paragraph, D1 power note, readiness table at the top of `docs/field-day-plan.md`; the HISTORICAL sections (blanker test data, session 2026-10-27) removed as done / replaced.
- **Not tested:** a real `--transmit --path direct` start (radiates; on the field day), the field antenna cable loss, the field laptop's CPU (times above are from the 4-core PC).
- **On-air check:** the first start on the field day: `logs/onair.jsonl` start line with `"path": "direct"` and heartbeats showing the power steps; at the first close site all modes decode (as D1); the SNR at Site A (-10 dBm) compared with the runs of 2026-10-26 (14.3-15.4 dB) gives the real change of the antenna power (expected +1 to +3 dB minus the cable loss).

## Task 0044: goodput first, burst size and user-set burst limits (2026-10-31)
- **Item 1, burst-size study** (`analysis/burst_size_study.py`, results `analysis/results/burst_size_0044/`, this PC, 4 jobs, 8.5 min): see ADR 0026 for the table. Recommendation 7936 B + 3 s: +31.2 / +15.3 / +2.8 / +1.1 kbit/s at 64-QAM 5/6 / 16-QAM 3/4 / QPSK 28.3k / QPSK 7.08k against 2048 B + 0.5 s; cost of every former limit in the report. **Finding fixed:** `tnc/per_tables.py` read the measured PER table (SNR in 34 kHz) as Es/N0, so the emulator's payload was 0.8 / 3.8 / 6.8 dB too good at 28.3 / 14.15 / 7.08 ksym/s; results of task 0040 at 14.15k and 7.08k in absolute SNR were optimistic (task 0045 corrected this: only the Tinybox runs used the table; the aggregation study and oracle used their own logistic curve).
- **Item 2, limits as user settings** (`tnc/limits.py`, `tnc.server --max-burst-bytes / --max-burst-airtime`, SETHARDWARE v2 0x06-0x0A, `docs/tnc-design.md` sections 2, 3, 13; tests `tests/test_tnc_limits.py`, `test_tnc_server.py`, `test_tnc_aggregator.py`): defaults 7936 B / 3 s proposed (ADR 0026). Largest single frame 7902 B in a fixed 28.3k mode, 2414 B in automatic mode (base mode, 3 s); KISS maximum 8192. Bug fixed: the aggregator raised beyond 16 codewords (hidden by the 2048 B cap).
- **Item 3, filexfer max-rate profile** (`apps/filexfer`, grid `apps/filexfer/max_rate_grid.py`, results `apps/filexfer/results/max_rate_0044/table.md`, emulated radio link with aggregation and measured PER tables): end-to-end kbit/s at 64-QAM 5/6 AWGN +14 dB: 18.1 (256-byte frames, one per burst), 85.7 (256-byte frames, aggregating TNC), 107.1 (7875-byte blocks); 16-QAM 3/4: 16.4 / 57.6 / 68.8; QPSK 28.3k: 11.1 / 21.8 / 24.8; VARA FM wide realistic 5-10, peak 17-25. In deep fading (+4 dB) at 64-QAM 5/6 max-rate is 1.3 kbit/s below the 256-byte profile (within noise). Default profile of the demo is now max-rate (block = TNC max frame - 27, asked by QUERY_LIMITS; 256 if the TNC does not answer). In automatic mode the block is 2387 B (base-mode frame limit); its goodput effect against 7875 B is not measured.
- **Item 4, long-burst field test:** procedure and commands in `docs/field-day-plan.md` ("Long-burst test"), checked by `tools/check_field_commands.py --run`, which now decodes the 7936-byte dry run at 25 dB (PER 0, SNR 25.1 dB). Dry-run burst-only goodput at 64-QAM 5/6: 100.5 / 113.9 / 121.7 kbit/s at 2048 / 4096 / 7936 B. **Finding fixed:** `field_check`'s noise estimate (10th percentile of 2 ms blocks) lay inside the bursts when the transmitter is on air more than 90 % of the time (4096 / 7936 B: SNR -8 dB instead of 25 dB); it now takes the median of the quiet blocks in that case; field ladder recordings (13-15 % quiet blocks) are unchanged.
- **Item 5:** on-air variant of the two-station loop prepared, not run (section "Task 0038 item 3", paragraph "On-air variant").
- **On-air checks:** item 4 on the field day (PER per burst size at the same SNR); items 2-3 need a TNC on the air (task 0042 / the two-station loop on air); item 5 needs the owner's go-ahead for that run (HackRF without filter, at most -10 dBm and 600 s, owner 2026-10-31). ADR 0026 defaults accepted by the owner 2026-10-31.

## Task 0045: re-run of the TNC emulator results after the PER-axis fix (2026-10-31)
Report `analysis/results/tnc_perfix_0045/report.md` (old and new side by side). **No decision changes:** ACK policy `urgent`, aggregation window / T2, retry count 3, OLLA thresholds in the TNC and ADR 0026 stay. The aggregation study (`sim.tnc_aggregate`), the oracle check (`sim.tnc_aggregator_check`) and with them the ACK-policy, window/T2 and retry results never read the PER table (own logistic curve): re-runs byte-identical (`analysis/results/tnc_aggregate_perfix_20261031/`, `tnc_aggregator_perfix_20261031/results.json`). Burst-size study and filexfer max-rate grid were made after the fix: re-runs byte-identical (`analysis/results/burst_size_perfix_20261031/`, `apps/filexfer/results/max_rate_perfix_20261031/`). Only the Tinybox runs (`tools/tnc_tinybox_run.py`, now with `--max-burst-bytes` / `--max-burst-airtime-s` to reproduce the old limits) used the old reading; re-run at 2048 B / 0.5 s (81 runs, real time, no `gave_up`): 16-QAM 3/4, 20 dB, 5 Hz: single 22.9 -> 24.5 s (median 15.1 s, n = 9; 2.79 -> 2.61 kbit/s), aggregated 5.4 -> 6.5 s (median 5.1 s; 11.85 -> 9.85 kbit/s); QPSK 1/2 28.3k, 12 dB, 5 Hz: aggregated 12.3 -> 9.0 s (5.20 -> 7.12 kbit/s); automatic rate, 22 dB: aggregated 10.9 -> 13.9 s (median 9.6 s; 5.87 -> 4.59 kbit/s). All changes are within the harness scatter (a T1 time-out costs 10-50 s; the old single 20 dB row ranged 9.6-34.3 s); aggregation stays 3-4x faster; `urgent` and `aggregated` are equal within the scatter (the logistic-loss study shows the difference). All on the PC (longest run 8 min; the Tinybox harness is wall-clock bound). Documents marked "before the PER-axis fix": `docs/tnc-design.md`, `docs/tnc-tinybox-profile.md`, `docs/product-kiss-tnc.md`, `apps/filexfer/README.md`.

## Field day 2026-11-01 (task 0046)
Results: `analysis/results/field_20261101/summary.md` and the item reports; owner page `docs/field-results-20261101.md`. **Item 0:** +11-13 dB received power at the same nominal power against 10-25/26; two conducted checks on 2026-11-01 (owner cabling, 30 dB attenuator to the FSU, 144.850 MHz, FSU 20 dB attenuation): direct chain = table of 2026-10-31 +0.6..+1.3 dB (`bench/results/direct_recheck_20261101T164757Z`), switch RF3 path +2.5 dB over the direct chain (`bench/results/rf3_recheck_20261101T165527Z`, path `rf3_cal`, flags restored, switch back to `term`). Today's powers are real; 10-25/26 were about 11-13 dB below their labels, not because of the switch. Items 1-8 as in the summary (long bursts: 0 failures up to 7936 B at about 25 dB, end-to-end 104.1 kbit/s; Kaiser: no penalty above 1.5 dB; 5-point SFO grid: same decodes, 26 % less CPU; thresholds: pooled +0.09 dB, 4-12 dB slots empty). Re-decoding ran on sim-box (18 recordings, `--jobs 54`, 3 min; SFO grid comparison 90 s), the rest on the PC. **On-air checks still open:** Kaiser at 8-14 dB with about 100 cycles per shaping; threshold runs at 4-12 dB; long bursts near the threshold and in fading; the HackRF recording for the SFO grid.

## Task 0047: TX pulse default, clock grid, per-burst SNR, power trace, receive loss, minimum ACK delay (2026-11-01; nothing transmitted)
**Defaults (owner, option A after the regression).** TX: `frame_v1.Shaping()` = Kaiser beta 6 (ADR 0024 addendum), `frame_v1.PLAIN` = plain RRC; `sounder.tx --plain-rrc`,
`--rrc-window BETA`; `--alternate-rrc-window 6` alternates plain (even cycles) and Kaiser, log labels `plain` / `kaiser6` (before: `default`), run log `"shaping"`; study tools
(`sim/tx_spectrum.py`, `sim/acs_sim.py`) name variants relative to the plain RRC (`Shaping.parse_variant`) so their earlier results stay reproducible. RX: **`SFO_GRID = "full"` stays
the default**; `field_check --sfo-grid`, `rx_opcount --sfo-grid` (passed to the pool workers). Tests: `tests/test_tx_shaping.py` (plain hash unchanged, second fixed hash for Kaiser),
`tests/test_rx_v1_sfo_grid.py`, `tests/test_tx_fieldday.py`, `tests/test_split_shaping.py`.
**Regression** (`analysis/defaults_regression_0047.py`, `analysis/results/defaults_regression_0047/summary.md`; sim box, 54 jobs, about 35 min; paired seeds, 200 bursts per cell and variant,
AWGN, 4 modes x 250 / 1024 / 4096 B x sfo 0 / +18 / +-50 ppm x 6 Es/N0 points): old = plain + full grid, new = Kaiser + 5-point grid. 250 and 1024 B: within about +-0.15 dB
(one cell 0.24 dB). **4096 B at +-50 ppm: +0.6 ... +1.2 dB, burst-only goodput near the threshold up to -34 kbit/s (64-QAM 5/6), -15 (16-QAM 3/4), -12 (QPSK 1/2 @28.3k),
-3 (QPSK 1/2 @7.08k)**; at +18 ppm 0.00-0.12 dB at 28.3k (at most -1.1 kbit/s), +0.28 dB at 7.08k 4096 B. A local split (64-QAM 5/6 4096 B, +50 ppm, 21 dB, 50 bursts each)
attributes it to the grid (Kaiser + full = old; plain + 5-point = new). Owner decision: Kaiser default, full grid default (no goodput change from the defaults); the 5-point grid
is an option (ADR 0025 addendum, corrected). The field recordings are not affected by the TX pulse and decode with the unchanged default grid (task 0046: both grids
8784 of 8786 on 2026-11-01). On-air check: the next field day keeps `--alternate-rrc-window 6` (Kaiser criterion 0.1 dB needs about 100 cycles per shaping at 8-14 dB SNR).
**C++ vectors:** `sim/search_vectors.py`, `sim/blanker_vectors.py`, `sim/channel_filter_vectors.py` write the plain set (unchanged inputs and outputs) and a `kaiser/` set
(`--set plain|kaiser|both`, about 2 MB more); `docs/cpp-handoff.md` (both sets, search spec section 11 "Sample-clock grid").
**Fake two-station pair:** the 5-point grid decodes a 512 B burst about 20 ms faster, which puts the Lime's ACK at the HackRF's RX restart (margin -0.6 ... +5.5 ms, 2 of 4 ACKs
missed): the reason for the minimum ACK delay below. `test_turnaround_on_the_fake_pair` pins the full grid.
**Minimum ACK delay** (`tnc.limits.min_ack_delay_s`, default 0 = unchanged; range 0-0.5 s; `HACKRF_MIN_ACK_DELAY_S = 0.045` = measured median HackRF RX restart 35 ms
(task 0038 item 3) + 10 ms, no spread measured; set it on both stations: the responder holds its ACK until that long after the end of the data burst, the sender extends its
ACK timeout by the same extra). SETHARDWARE 0x0B SET_MIN_ACK_DELAY ms (uint16, 0-500, else status 1), 0x0C GET_MIN_ACK_DELAY; HELLO stays version 2 (older servers answer
status 2); KISS server `--min-ack-delay-ms`; bench responder `two_station_loop --min-ack-delay-ms` (row `ack_hold_s`). Model: extra exchange time = delay - TA_S / 2
(7.1 ms of the turn-around is inside the 90 ms of ADR 0016), 45 ms adds 37.9 ms per exchange (emulator check: 37.899 ms). Test `test_min_ack_delay_protects_the_hackrf_sender`
(fake pair, HackRF sends, 5-point grid): delay 0: margins 5.2 / -0.6 / 5.5 / -0.6 ms, 2 of 4 ACKs missed; delay 60.6 ms (fake tail 50 + restart 5.6 + 5): margin 18.2 ms, 4 of 4.
**Goodput cost with the HackRF value 45 ms** (end-to-end, PER 0, one burst per exchange; `analysis/ack_delay_cost_0047.py`, `analysis/results/ack_delay_0047/report.md`):
64-QAM 5/6 @28.3k 250 B 13.72 -> 10.89 kbit/s (-2.83, -20.6 %), 2048 B 64.16 -> 55.87 (-8.29, -12.9 %), 7936 B 103.40 -> 97.38 (-6.01, -5.8 %); 16-QAM 3/4 7936 B -4.24;
QPSK 1/2 @28.3k 7936 B -0.37; @7.08k -0.02. Only needed when the data sender is a half-duplex station with a blind period after its burst (HackRF); not with the Lime;
default 0, so no goodput change unless set. On-air check: the closed on-air loop day (HackRF as data sender, `--min-ack-delay-ms 45`, `ack_margin_s` > 0 on every exchange).
**Per-burst SNR:** `field_check` writes `power_db` and `snr_db` per burst to `bursts.csv` (the SNR rule of the run summary); `threshold_check` uses them (older lists: run median).
**Power trace** (`analysis/power_trace.py`, `tests/test_power_trace.py`): per second burst power and noise in 34 kHz, warnings STEP (> 3 dB, 3 s against the 8 s before, both
windows settled), NOISE (> 2 dB), FLUTTER (> 4 dB within 10 s). Synthetic: steady silent, 10 dB step flagged at the right second, 2 dB silent / 5 dB flagged, +-1 dB jitter silent,
+-3 dB alternation FLUTTER without STEP storm, +3.5 dB noise one NOISE. Real: 2026-11-01 Site A 11 runs, 0 steps (one FLUTTER at t = 16 s in 141431Z, one second 5 dB low);
10-25/26 Site A 8 runs, 0 steps, -100.7 ... -101.4 dBm, 11-12 dB below 11-01. 1 s per minute of recording. Live path not tested on hardware (no dongle on this PC).
**Receive loss** (`analysis/receive_loss_0047.py`, `analysis/results/receive_loss_0047/report.md`): a receive-side loss of 11-13 dB on 10-25 is excluded at Site B
(at most about 2 dB); 2-5 dB at Site A not excluded; no step > 3 dB in any of 24 runs; at least 8-11 dB of the deficit must be on the TX side. Site B -20 dBm of 11-01:
extra noise or interference during the bursts, no contact signature.
**Housekeeping:** `tests/test_power_trace.py` removes its 120 MB recordings; `apps/filexfer/measure.py` removes its own temporary folder (473 left in /tmp).
**Open, low priority (sim box, before the C++ spec freeze): the B study** of the clock grid (below in the ROADMAP).


## Task 0048: native message interface, pack kind marker, rate start (2026-11-03; simulation only, nothing transmitted)
* Pack kind marker: `tests/test_tnc_pack.py` (kind 0 byte-identical to the format before the marker, mixed kinds, straddling header, C++ vectors `sim/vectors/pack/vectors.json`).
* Native server and client: `tests/test_tnc_native*.py` (wire round trips, malformed frames, HELLO / token / one-client rules, back-pressure, result codes incl. `unreachable`, broadcast, mixed AX.25 and native bursts, partial delivery, retry budget, cancel, deadline, profile setting).
* Rate start, estimate age, profiles: `tests/test_ratestart.py` (options off = golden digest of the behaviour before the task, each first-contact variant, probe ACK rule, unreachable, cost rule, detector, SETHARDWARE 0x0D-0x10).
* Studies: `analysis/native_goodput_0048.py` (PC, 4 s), `analysis/rate_start_0048.py` (sim-box, `--jobs 54`, about 13 min), `analysis/field_gaps_0048.py` (field SNR sequences).
* On air later: a header-only ping series against data bursts (header bias +0.7 dB at the fast rates), two more fixed links over 10-30 min (T_valid beyond 100 s), ACK report series of a moving link.

## Task 0051: defaults, SSIDs, exchange convention, field-day additions (2026-11-03; simulation only, nothing transmitted)
* Defaults: `tests/test_ratestart.py` (legacy golden `94ac5a09f6bdbb65` bit-identical, new default golden `b319dedd4d903d77` recorded deliberately; b2 no-op in a forced mode; server flags), `tests/test_native_limits_0051.py` (2414 B limit, QUERY_LIMITS after a mode change, `max_message_length()`). Goodput: `analysis/defaults_0051.py` (sim-box, under 1 min with `--jobs 54`) → `analysis/results/defaults_0051/`.
* SSIDs: `tests/test_ssid_0051.py` (syntax, kind-3 codec, round trips numeric / letter / none, letter vs number, mismatch and invalid counters, aux call with another base callsign as burst source, KISS + native mixed, wire layouts), pack vectors `sim/vectors/pack/` (old 12 cases byte-identical, 5 kind-3 cases). Goodput: `analysis/ssid_0051.py` (PC, seconds).
* Exchange convention: `python3 -m analysis.exchange_convention_0051` → `analysis/results/exchange_convention_0051/` (report.md).
* Field gaps: `analysis/field_gaps_0048.py --extra NAME[:fixed|:mobile]=DIR,...` for the new one-way runs (default output unchanged, `tests/test_field_gaps_extra.py`).
* `tests/test_two_station.py::test_min_ack_delay_protects_the_hackrf_sender` uses a fixed decode time (`two_station_loop.DECODE_S`); before, it depended on the PC's decode speed and failed on main.

## Task 0049: ARDOP-style host interface (2026-11-03; simulation only, nothing transmitted)
* Tests: `tests/test_session_0049.py` (session layer on two stations, virtual clock, deterministic: handshake, ordering, duplicates, wrap, heavy loss, link lost, idle time-out, purge / restore, SSIDs, aux call with another base, ping numbers, FEC), `tests/test_ardop_0049.py` + `tests/test_ardop_host_0049.py` (a mock host program written from the spec, `tests/ardop_mock.py`, against two `TncServer`s with `ArdopService`: connect, 100 kB, disconnect, echo rules, error replies, every command of the spec, one client, framing resync, SSIDs, link lost, FEC, PING, BUFFER / PURGE / RESTORE, CLOSE, KISS beside the stream, goodput through TCP), `tests/test_session_vectors_0049.py` (kind-2 vectors; old pack vectors byte-identical).
* Study: `analysis/ardop_goodput_0049.py` (PC, 10 s): stream against native messages, `analysis/results/ardop_0049/`.
* **Not done, for the owner:** a real client program (Pat, Winlink Express, ...) against `--ardop-port`; what to capture is in `docs/ardop-profile.md` section 8. No compatibility is claimed before that.

## Task 0052: review fixes, receive filter, fill helper, ping fallback, Pat, two columns (2026-11-04; simulation and emulator only)
Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md (the two-column / conservative decision of this task is invalid, owner 2026-12-07 21:51)
* Item 1: `tests/test_tnc_native.py::test_no_spontaneous_buffer_event_after_hello`. The server no longer sends BUFFER 0 after HELLO; that frame raced with the reply to the client's first request.
* Receive filter: `tests/test_rx_filter_0052.py`.
  * Default off: foreign AX.25 goes to KISS; foreign native items carry the foreign flag and the dest hash.
  * On: foreign bursts are dropped.
  * Aliases are accepted.
  * ARDOP ignores foreign session items.
  * SETHARDWARE 0x11 / 0x12 and SET key 8 round-trip.
* On the air, with a second station or a third party: a burst for another station is monitored with the filter off and filtered with it on. C++ colleague: re-measure the header-only / payload CPU ratio on the NanoPi.
* Two columns: `python3 -m analysis.two_column_0052` reproduces every conservative / protocol number in the documents.
* Closed-loop day acceptance: the fixed part of the wall-clock exchange in ms, at 60 and 250 B payload, with and without `--min-ack-delay-ms 45`. It fills the measured column.
* Burst-filling plan (`tests/test_fillplan.py`).
  * Coverage: every mode and rate; byte and air-time caps; fill ≥ 99 % against the real aggregator; `max_frame` never exceeded; session fill; socket client.
  * Bench check (not done yet): bursts of 4 × 1974 B at 64-QAM 5/6 go out as one 7936 B burst.
* Session ping fallback: `tests/test_session_ping_fallback_0052.py` (9 tests: fallback after N, probe interval, repeat on an answered probe, `link_lost_s`, 16-exchange cap, outages of 1 / 5 / 15 s, `--probe-after 0`, flags); study `analysis/ping_fallback_0052.py` → `analysis/results/ping_fallback_0052/`.
* `tests/test_native_guide_examples.py`: the guide's Python blocks run against two emulated stations; guards the guide against drift from `tnc/native_client.py`.
* ARDOP host and Pat: `tests/test_ardop_pat_replay_0052.py` replays recorded Pat v1.0.1 sessions (8 kB both ways, unanswered connect). It also covers the plain dialect, the 4000-byte cut, DISCONNECT in DISC, and BUFFER 0 before DISCONNECTED. Tools: `tools/ardop_pair.py` (two emulated stations, one ARDOP port each) and `tools/tcp_trace.py` (recording proxy). Results: `analysis/results/pat_0052/`.

## Task 0053 item 8: B study of the clock grid (2026-11-04)
Script `analysis/clock_grid_0053.py`, results `analysis/results/clock_grid_0053/` (`table.md`, `table.csv`, `results.json`, `points.csv`, `est_error.csv`, `diag.json`, `clock_grid.png`), test `tests/test_clock_grid_0053.py`. Sim box, `sim-start clockgrid0053c python3 -m analysis.clock_grid_0053 --frames 150 --jobs 54 --out analysis/results/clock_grid_0053` (62 min wall; smoke and the short-burst check on the PC with `--jobs 2`). Nothing in the receiver changed (defaults and golden digests unchanged).
**Inputs.** RTL-SDR real offset +16..+19 ppm (task 0047 field day, `sclock_field`), simulated +-50 ppm, HackRF with TCXO +0.78 / +0.82 ppm (`phase0_hackrf_0014`, `cal_hackrf_144880`; the field-day HackRF had no decodable long burst). Set-up: 3 modes (QPSK 1/2, 16-QAM 3/4, 64-QAM 5/6, 28.3k), 6 sizes 256 ... 7936 B, offsets 0, +18, +50, -50 ppm (plus 5, 10, 25, 30, 35, 40, 45 for 16-QAM at 1024 / 4096 / 7936 B), 9 Es/N0 points in 0.5 dB steps around the 10 % point, 150 bursts per point, AWGN, CFO 0, Kaiser TX pulse, every variant decodes the same noisy samples. Loss = Es/N0 at 10 % PER minus that of `oracle` (the true offset). Noise of a single loss value about 0.1 dB.
Variants: `full` (today, 13 points +-90 step 15), `proposal` (task 0039: nothing below 1000 symbols, else 5 points +-60 step 30), `refine7` (the same 5 points plus 2 refinement points at best +-15, parabola on those three; evaluations 7), `bylen` and `rec` (derived: bit-identical to the variant they take the burst from; `rec` = refine7 below 20 000 symbols, full above).
Loss in dB against oracle, mean over the three modes and the offsets 0, +18, +-50 (max over cells), grid evaluations and grid CPU per burst on a sim-box core (full / proposal / refine7):
| user bytes | symbols (mean) | full | proposal | refine7 | rec | evals f / p / r | grid ms f / p / r |
|---|---|---|---|---|---|---|---|
| 256 | 1175 | +0.03 (0.15) | +0.02 (0.09) | +0.02 (0.09) | +0.02 | 8.7 / 1.7 / 2.3 | 21 / 5 / 7 |
| 512 | 2313 | +0.01 (0.18) | +0.09 (0.65) | +0.10 (0.65) | +0.10 | 13 / 3.3 / 4.7 | 36 / 10 / 15 |
| 1024 | 4566 | +0.01 (0.05) | +0.01 (0.07) | +0.02 (0.05) | +0.02 | 13 / 5 / 7 | 47 / 18 / 26 |
| 2048 | 9074 | +0.01 (0.23) | +0.08 (0.50) | +0.01 (0.23) | +0.01 | 13 / 5 / 7 | 72 / 28 / 39 |
| 4096 | 18 090 | 0.00 (0.05) | +0.30 (0.88) | +0.01 (0.06) | +0.00 | 13 / 5 / 7 | 128 / 49 / 70 |
| 7936 | 34 990 | +0.02 (0.12) | +0.91 (3.14) | +0.12 (0.48) | +0.03 | 13 / 5 / 7 | 277 / 108 / 150 |
(512 B: the 0.65 dB is 64-QAM 5/6 at 929 symbols, which `proposal` and the study's `refine7` skip; `full` loses 0.0-0.06 there. Per-mode and per-cell tables in `table.md`.) The grid is 21-33 % of the whole-receive CPU of a burst with the full grid.
Check of the no-skip rule (`--variants full,refine7ns,oracle`, 16-QAM 3/4 and 64-QAM 5/6, 256 and 512 B, 150 bursts, `analysis/results/clock_grid_0053/short_noskip/`): `refine7ns` (refine7 without the 1000-symbol skip) equals `full` within 0.0-0.03 dB in all 16 cells (64-QAM 512 B at +-50 ppm: +0.00 / +0.06 dB against +0.38 / +0.65 dB for the skipping variants).
**(b) Why +50 ppm is worse than +18 ppm with the 5-point grid (task 0047: 4096 B 0.8-0.9 dB at +-50, 0.1 dB at +18).** Measured in `est_error.csv` (16-QAM, 4096 B, estimate minus true ppm) and `diag.json` (leave-one-out cost over +-100 ppm): not grid spacing and not drift over the burst by itself, but the edge of the grid. At +18 the minimum lies between the grid points 0 and +30, the parabola through three points applies and the estimate is within 1 ppm (bias -0.9, rms 1.2). At +50 the best of the five points is +60, which is the end of the grid: the code takes `grid[i]` without interpolation, so the estimate is exactly +60 (bias +10.0, rms 10.0, max 10.0 at +50 and -10.0 at -50; at 45 ppm half of the bursts fall on 60: bias +9.2, rms 11.9). Residual 10 ppm over 11 810-35 355 symbols is 0.1-0.35 symbol of drift that the equalizer cannot absorb: +0.4-1.0 dB (4096 B), +3.0 dB (7936 B 16-QAM) against oracle. The loss starts when the true offset exceeds about +42 ppm (between 40 and 45 ppm in the sweep: +40 -0.05 dB, +45 +1.0 dB), so it depends on the burst length (residual x symbols) and on the constellation, not on +50 as such. The full grid reaches +-90, so +-50 is interior (bias +-0.4, rms 1.0) and the effect does not exist; `refine7` evaluates +-75 at the edge (bias +0.6, rms 1.0 at +50). The estimate of the full grid is also not exact: 1-3 ppm rms at 4096 / 7936 B because the cost is steep and not parabolic (cost ratio 3-40 per 30 ppm on long bursts), which is why a grid with 30 ppm spacing and no refinement is not enough for 7936 B even at 5-25 ppm (`proposal` +0.13-0.37 dB; the parabola error is 2-4 ppm).
**(c) Recommendation for the C++ spec** (full text: `docs/cpp-handoff.md`, "Clock grid"): `rec`: nothing below 30 pilots (existing rule), the 5 + 2 point refinement (7 evaluations, the edge refined to +-75) for bursts below 20 000 symbols, the 13-point full grid from 20 000 symbols (long QPSK bursts: refine7 +0.33-0.48 dB at 7936 B QPSK against 0.07-0.12 for full; those are only 4096 B QPSK and above and 7936 B 16-QAM). Loss against today's grid 0.0-0.1 dB (noise level); CPU of the grid -46 % below 20 000 symbols and unchanged above. Not recommended: `proposal` (5 points, skip below 1000 symbols; the implemented `SFO_GRID = "proposal"` option) because of the edge at +-50 ppm (above) and the skip (64-QAM 512 B +0.4-0.65 dB). **Changing the Python default is the owner's decision.** Goodput: `rec` changes none; adopting `proposal` as the default would cost, burst-only, up to 34 kbit/s at the worst cell of the 0047 table (64-QAM 5/6, 4096 B, +50 ppm, PER 10 % point) and the HackRF (TCXO, below 1 ppm) and the RTL-SDR (+17..+19 ppm) would not notice it, only a receiver with more than +42 ppm would.

## Task 0053 items 1-7, 9-10 (2026-11-04; PC, emulator and synthetic data only, no radio opened)
* Connect wait (item 1a): `tests/test_session_ping_fallback_0052.py` (default 1.5 s, flag plumbing, unanswered connect = count x wait, a request without radio ACK still fails fast). Pat v1.0.1 unanswered connect (emulator, `unshare -rn`): 40.12 s -> 15.12 s (`analysis/results/pat_0053_connect/`, one run each).
* Prior-art tools (item 1d): `tests/test_find_existing.py` (the five check searches), `tests/test_make_index.py` (INDEX.md current, under 150 lines).
* Bench latency tools (item 2): `tests/test_bench_latency_0053.py` (26 tests on synthetic I/Q and fake stations); the commands of `docs/bench-latency-plan.md` pass `tools/check_field_commands.py`. **Bench run by the owner pending**; results go to `bench/results/latency_*_<date>/`.
* Hardware profile (item 3): `tests/test_hwprofile_0053.py` (presets, JSON, custom file, server / native / SETHARDWARE selection, LIMITS old / new client); golden digests unchanged.
* Spec audit vectors (item 4): `tests/test_stage_vectors.py` (regenerates `sim/vectors/stages/` and compares; Kaiser window against a power series).
* Constants header (item 5): `tests/test_cpp_constants.py` (drift test, `g++ -fsyntax-only`).
* Block independence (item 6): `analysis/block_independence_0053.py`, `analysis/results/block_independence_0053/`, `tests/test_block_independence_0053.py`.
* Excerpts (item 7): `tests/test_excerpts.py` (receiver on every excerpt: counts, payload hashes, SNR within 0.05 dB; skips without the sample files); format test `tests/data/excerpts/format_test.json` (cs16 identical, ci8 fails on 2 of 81).
* Spike parser (item 10): `tests/test_spike_parser.py` on an x86 sample; the board run is task 0035.
* **On-air check:** none in this task (interface work frozen, closed on-air loop parked until a real-time receiver exists).

## Task 0053 item 2: bench run (2026-11-04, combiner bench C4, conducted, no antenna)
Owner: cabling done; all steps of `docs/bench-latency-plan.md` run by Claude Code. Results: `bench/results/latency_{lime_tx,echo,blind,ladder,summary}_20261104/`.
* **(a) Lime TX to RF:** hardware time stamps are honoured (LimeSuite 23.11, `method: hw_time`): first RF sample 0.49 ms after the stamp (50/50, spread 4 us). Submit "now" with the TX stream started per burst: 10.1 ms median (p90 10.2, max 10.5).
* **(b) Echo, energy detector:** b1 (Lime burst, HackRF answers) turn-around 247 ms median (p90 269, max 271); b2 (HackRF burst, Lime answers) 198 ms (p90 204, max 208). Reaction of the Python responder 0.2-0.3 ms. API call to RF: HackRF 194 ms (its known TX start), **Lime 189 ms** in the echo station (`sounder.two_station.LimeStation`): that station streams silence continuously and queues each burst behind the samples already in the host / USB / FPGA buffers, so a burst waits about 180 ms longer than with a per-burst stream start (10 ms) or a time stamp (0.5 ms). RX delivery lag of the Lime station about 5 ms.
* **(c) HackRF blind time:** 49.5 ms median (p90 51.0, max 52.3, bounds 47.5-51.0) from the end of its burst on air; the HackRF carrier (LO leakage) stays on 47 ms after the burst and the RX is back 1.2 ms after it. The `hackrf` profile preset has 35 ms (task 0038: RX restart on the API level).
* **(d) Known-level ladder:** 6 Lime gains x 127 bursts, HackRF recording at 226.4 kS/s. Levels 1.4-2.7 dB above the C4 table (gain 50: 1.2 dB below), SNR in 34 kHz 16-48 dB, no clipping. Decode (`analysis.rx_v1`, `decode_summary.json`): 127/127 headers at every step, payload 127/127 from gain 10 up, 115/127 at gain 0 (17.8 dB pilot SINR, the high modes near their thresholds); SINR levels off at about 35-36 dB.
* **Bugs found and fixed in the run:** (1) `bench.latency_echo` b2 crashed (the Lime as responder released the observer window; test `test_echo_b2_responder_is_observer_keeps_window`). (2) `bench.latency_ladder` checker measured raw wideband power (the HackRF DC spike at -27 dBFS was the floor, median floor at 90 % duty): now shifted to 0 Hz, DC removed, 40 kHz low-pass, 10th-percentile floor. (3) **`analysis.record --device hackrf` lost samples without an overflow report** when it decimated 2.0376 MS/s in its read loop (scipy lfilter, 85 % of one core) while the Lime ran in a second process: first ladder run at gain 50 decoded 69/106 headers and 26/69 payloads (Lime RX of the same bursts: 110/110). The recorder now decimates polyphase (identical output, 8 % of a core; `tests/test_record_decimator.py`), but a few bursts were still lost under that load, so the ladder records at the device rate and decimates afterwards (127/127). **Earlier HackRF recordings made with `analysis.record` and decimation while other radio work ran on the PC may contain such gaps** (e.g. the HackRF runs of tasks 0038/0039); the RTL-SDR path decimates less (about 1/5 of the cost) and was not checked here.
* **Not changed (owner's choice, goodput rule):** the `hackrf` preset minimum ACK delay (45 ms = 35 + 10) would become 59.5 ms with the measured blind time (2 kB at 64-QAM 5/6 28.3k: 55.1 -> 52.5 kbit/s, -2.6 kbit/s; QPSK 1/2: 20.6 -> 20.2). The `sdr-dev` profile keeps its placeholders: with the continuous-stream Lime station on both ends the exchange overhead grows by about 2 x 180 ms (2 kB at 64-QAM 5/6: 63.4 -> 25.3 kbit/s); with a per-burst stream start 58.7 kbit/s, with time-stamped TX about 63 kbit/s. Recommendation: the radio interface of the modem uses time-stamped TX bursts (or a per-burst stream start), not a silence-filled stream.

## Task 0054 (planning update 45; 2026-11-04/05; PC, sim-box, Docker; no radio, no board)
* **Item 1, "rec" clock grid as default: stopped, `full` stays the default.** Implemented in the receiver (`rx_v1.clock_grid_search`: rec = 5 points +-60 ppm + 2-point refinement, the edge refined to +-75, full grid from 20000 symbols, no length skip; `MODEM_CLOCK_GRID`, `--clock-grid` on `rx_v1` / `field_check` / `rx_opcount`, `--sfo-grid` kept as alias; no tool has a configuration file, so there is no config key). Tests `tests/test_rx_v1_sfo_grid.py` (rec = study reference on 14 offsets x 4 lengths, edge refinement, environment, flag), `tests/test_clock_grid_0054.py`.
  - (c) failed: `analysis/clock_grid_field_0054.py`, `analysis/results/clock_grid_0054/field.md`. 81 excerpts identical (counts and payload hashes). 57 field recordings (all `recordings/rec_*` with metadata; the 41 of the porting notes are among them): detected bursts and header CRC passes identical everywhere (44 730 bursts); payload CRC passes differ on 8 recordings by 1-2 bursts in either direction (3 up, 5 down; 32 797 rec against 32 800 full). Deterministic (full twice 711, rec 710 on `rec_rtlsdr_20261024T200930Z`; the differing burst is a 254 B mode-6 burst). Per the task: full stays the default, numbers reported, item stopped.
  - (a)/(b) were running on the sim-box (`analysis/clock_grid_0054.py`, 2.0 M bursts) and were stopped with the item; the smoke run (6 cells AWGN, 6 fading, 10-20 frames) showed 0.00 dB loss, no edge estimate at +-50 ppm. CPU per burst on the PC (smoke): grid 20.6 -> 11.3 ms (64-QAM 5/6 1024 B), 43.9 -> 24.3 ms (QPSK 1/2 1024 B); whole receive 76.8 -> 67.3 and 172.9 -> 153.8 ms.
  - On real excerpts both grids put the estimate on their edge (full +-90, rec +-75) for some short bursts whose cost curve is flat (drift negligible); those bursts decode either way.
  - (e) with rec as default only the blanker vectors changed (grid label, one start_pos by 4e-9 samples); restored to full. Stage vectors unchanged. `tests/test_clock_grid_0053.py` now restores the grid (it leaked "full" into later tests). `tools/make_excerpts.py`: `excerpt:clock_grid` in the metadata, `refresh-expected` command (not run: the default did not change).
* **Item 2, idle load** (`analysis/idle_load_0054.py`, `docs/cpp-port/idle-load-0054.md`, `analysis/results/idle_load_0054/`): today 327 Mflop/s per s of input (33 % of an A7 core with NEON, 131 % scalar). Exact variants: folded taps (5e-15), composite polyphase filter 242 Mflop/s. Proposed (owner decision, changes the search definition, ADR 0025 addendum): decimating channel filter "fused" (stream differs by -61 dB rms) plus a gate before the coherent search (61 -> 0.85 full searches per s, 0.05 dB detection loss): 83 Mflop/s = 8 % NEON / 33 % scalar. Gate on the best hypothesis only (0.33 dB) and edge ratio 1.20 (1.32 dB) fail the 0.1 dB limit. Ladder 660/660 detected. Noise: 1 false candidate in 600 s (baseline), gated variants cannot exceed it. int16 kernels: about 1 % NEON saved, not worth it. Sim-box (2026-11-05): detection loss with 4000 bursts per point gateB 0.064 +- 0.004 dB, fused+gateB 0.065, gateD 0.006, fused 0.002; gateC 0.32 and edge1.20 1.21 dB fail; ladder 6600/6600 at threshold and 6598/6600 at -2 dB for every variant, as the baseline; 1e5 s of noise: baseline 119 false candidates (0.0012 per s), gated 105-116, fused 120. Open before adoption: interference set and field regression with the gate.
* **Item 3, LDPC wording:** the remaining mentions are correct (frame v1 has no LDPC; LDPC only as a possible v2 code); nothing changed beyond the patch.
* **Item 4, streaming receiver model** (`analysis/streaming_rx_0054.py`, `analysis/streaming_study_0054.py`, `docs/cpp-port/streaming-rx-0054.md`, `tests/test_streaming_rx_0054.py`): push/pull stages, search with 8192-sample look-ahead, header stage, payload tracker with codeword delivery. Reference mode equals `rx_v1.receive` bit for bit on 100 inputs (stage and search vectors, 11-mode ladder, 81 excerpts; 208 codewords) for push blocks of 1, 997, 4096 and 65536 samples. Causal mode: first checkpoint at 256 pilots, exact up to 256 pilots; the cost sits in the sample-clock estimate from the prefix (+0.30 dB at 16-QAM 3/4 4096 B +50 ppm, PC scale, 30 frames); growing checkpoints recover most of it. Latency of the last codeword 0.5-2.6 ms of air time, inner codewords 7-13 ms; ring 0.25-1.1 MB per instance. Goodput of 7936 B 64-QAM 5/6 without streaming: conservative 103.4 -> 92.4 (C++ NEON batch) / 73.2 (scalar) kbit/s, protocol 110.0 -> 97.6 / 76.5. The "about 12 kbit/s" of the task text was not reproduced (Python batch decode 0.34 s gives 67.0 kbit/s). 10 % PER thresholds on the sim-box (200 frames per point, `analysis/results/streaming_rx_0054/long/`): single 256-pilot checkpoint up to 2.8 dB on AWGN (fails); growing checkpoints 0.07 dB mean / 0.21 dB max on AWGN (66 cells), but +1.05/+1.11 dB at Rician K = 6 dB 13.4 Hz QPSK 1/2 4096 B and +0.72 dB at Rayleigh 5 Hz QPSK 1/2 1024 B +50 ppm. Q1 (0.1 dB) is not met for long bursts; decision open (`docs/cpp-port/streaming-rx-0054.md` section 7).
* **Item 5, spike additions** (`cpp-spike/pyext/`, `tests/test_spike_pyext.py`): CPython extension builds and passes natively (g++ 15.2.0, Python 3.14.4; GIL released in the loop); the cross build stops with "sysroot missing: copy the board's python3-dev files to cpp-spike/sysroot, see cpp-spike/README.md" (test skipped with that message). Eigen tests and benchmarks build with `-DEIGEN_RUNTIME_NO_MALLOC` and `set_is_malloc_allowed(false)` around the processing section (Docker, Eigen variant passes). Compilers: g++ 15.2.0 (PC), g++ / arm-linux-gnueabihf-g++ 14.2.0 (Debian, Docker). Observation: the cross build of PFFFT reports "simd disabled" (scalar), check the NEON macro before reading FFT numbers.
* **Item 6, board access:** not started; `ssh nano` does not resolve yet (owner).
* **Item 8, profiles:** `hackrf` blind 49.5 ms, minimum ACK delay 59.5 ms (dev radio only: 2 kB 64-QAM 5/6 55.1 -> 52.5 kbit/s, QPSK 1/2 20.6 -> 20.2; wire unit 1 ms reads back 60); `sdr-dev-stamped` / `-burststart` / `-stream` (TX latency 0.5 / 10.1 / 189.5 ms; overhead 90 ms + 2 x TX latency; goodput 2 kB 64-QAM 5/6 63.1 / 58.7 / 25.3 kbit/s; `sdr-dev` = stream); protocol unchanged. `docs/hardware/radio-interface-requirements.md`. Tests `tests/test_hwprofile_0054.py`.
* **Item 9, HackRF recordings** (`docs/hackrf-recording-gaps-0054.md`, `analysis/recording_gaps_0054.py`): the HackRF recordings of 2026-10-24 contain about 22 % stale driver buffers (verbatim replays 15 buffers = 0.983 s earlier; 87/400 and 86/400 blocks; checked independently: 37/200 at the 15-buffer lag, 0/200 at a control lag), no overflow reported. Their header / payload counts are not valid HackRF figures (power-based SNR unaffected); repeat of the HackRF field A/B needs the owner. Not affected: 0014 TCXO result, 0020 levels, C4 levels, two-station loop, latency bench, clean ladder (0/400). RTL-SDR recordings do not decimate in the read loop: 0/400 and 1/400 (weak single hit).
* **Item 10, HackRF ladder excerpts:** 22 excerpts (`ladder_hackrf_*`, cs16 5.4 MB; ci8 rejected: 12 of 23 differ, up to 0.44 dB) with `excerpt:known_level`; gain 0 has 64-QAM payloads near threshold (3 failing, 3 decoded). All 103 excerpts 29.90 MB (budget 30 MB; one redundant gain-50 excerpt dropped). Content check: 0 findings. Sample files wait for the owner's content check. The 10 older `*hackrf_261024*` excerpts come from the replayed-buffer recordings (owner decision whether to keep them).

## Task 0055: ENI 406L power amplifier (2026-11-05, conducted, no antenna)

Details, operating table and verdict: `docs/hardware/pa-eni406l.md`; script `bench/pa_eni406l.py` (steps idle, cw, wave, spur, decode); results `bench/results/pa_eni406l_20261105/`.
* **Gain / compression:** small-signal gain 39.3 dB, output 1 dB compression +33.2 dBm (2.1 W) CW at -5.1 dBm input (the amplifier, same curve at Lime gain 50 and 56). Idle: no oscillation, -124.5 dBm/Hz output noise. Stop-rule incident in the first CW run (falsified small-signal reference): reached 1.6 dB compression at +34.0 dBm, inside the ratings; fixed.
* **Waveform:** +-40 kHz stays at the Lime's -50..-52 dBc up to +23 dBm mean; 64-QAM -48.6 dBc at +25.6, -43.1 dBc at +27.3 dBm; QPSK -49.1 at +26.6, -40.6 at +29.0 dBm; +-80 kHz -58 dBc. A high Lime gain with a low digital level puts the Lime's noise floor 40 dB up (-21 dBm in 34 kHz): drive near -12 dBFS.
* **Spurious (EN 301 783, -13 dBm):** 2nd harmonic -40.8 / -29.6 / -18.2 dBm at +15.3 / +21.2 / +26.6 dBm mean (margin 27.8 / 16.6 / 5.2 dB); 3 f-7 f below the FSU floor (margin >= 33 dB); pedestal -34 dBm/100 kHz, constant with drive (margin 21 dB).
* **Decoding (Lime RX via 88 dB, all 11 modes):** every payload decoded up to +27.5 dBm mean (34.8 dBm peak, the stop). SINR loss <= 0.5 dB: 64-QAM up to about +24 dBm, 16-QAM about +24.5 dBm, QPSK about +26.5 dBm; at +27.5 dBm 64-QAM -3.3 dB, QPSK -0.9 dB.
* **Decoding limit (owner 2026-11-06, harmonics ignored):** 64-QAM 5/6 fails at about +31.5 dBm mean (19/34 at +31.7, 0/34 from +32.4), 16-QAM 3/4 from about +34 dBm, QPSK 1/2 decodes up to saturation (+35.4 dBm mean, about 3.5 W); input up to +2.5 dBm.
* **Verdict:** recommended maximum +24.5 dBm mean (0.28 W; Lime gain 44 at -12 dBFS) for all modes, +26.5 dBm for QPSK only; the 2 m low-pass is sufficient up to +24.5 dBm (2 f margin about 9.5 dB); for more power a better 2nd-harmonic filter is needed. On-air use needs the owner's decision on the 0 dBm limit of ADR 0013.

## Task 0056: paired comparison, clock grid, idle gate, streaming in goodput terms, HackRF clean-up (2026-11-06; simulation and recordings only)

* **Item 1, paired comparison tool** (`analysis/paired_compare_0056.py`, `tests/test_paired_compare_0056.py`): variants on the same samples, per-burst records (matched by start sample within 200 samples), discordant table, exact sign test; reproduces the 0054 counts (32 797 / 32 800).
* **Item 2, clock grid** (`docs/cpp-port/clock-grid-paired-0056.md`): 57 recordings, 44 730 bursts. rec against full 9 discordant payload results (3 / 6, p = 0.51); control (full + 7.5 ppm) against full 5 (1 / 4, p = 0.38); rec against control 4 / 4. Noise floor of an equally good estimator 0.015 % of the payload passes (rec 0.027 %; port criterion 0.1 %). 7 of 9 discordant bursts are degenerate estimates at the search edge. Sweeps (100 frames): AWGN within +-50 ppm <= 0.06 dB; +-90 ppm up to 2.5 dB (rec searches +-75 ppm); fading inconclusive (+-0.5 dB). Verdict by the rule: `full` stays; CPU saving of rec about 10 % at 1024 B.
* **Item 3, idle gate regression** (`docs/cpp-port/idle-load-0054.md`, last section): fused, fused + gate B, fused + gate D: 0 discordant payload passes of 32 800; interference set (31 cases) identical for every variant. ADR 0025 addendum proposed.
* **Item 4, streaming in goodput terms** (`docs/cpp-port/streaming-rx-0054.md` sections 7a, 8a): grow costs 0.1-0.9 % goodput on AWGN (mean); the single 256-pilot checkpoint is not acceptable. **Carried sample-clock offset** (sim-box, 200 frames): Rician K = 6 dB 13.4 Hz QPSK 1/2 4096 B 1.05 / 1.11 dB (grow) -> -0.16 / +0.23 dB; Rayleigh 5 Hz QPSK 1/2 1024 B +50 ppm 0.72 -> -0.02 dB.
* **Item 5, HackRF clean-up:** the 10 excerpts from the replayed-buffer recordings removed (excerpts 27.23 MB); results resting on the 2026-10-24 HackRF recordings marked invalid; `docs/todo-later-tests.md`.

## Task 0057: amplifier checks, specification decisions, group delay (2026-11-06)

* **Items 2-3, specification (clock grid and idle stage):** the C++ idle receiver (fused decimating filter plus gate B, and separately gate D, plus gate off) is compared with the Python v2 on the same recordings and excerpts: payload passes within 0.05 %, interference set identical (31 cases of `sim/search_study.py`: 6 false candidates, 414 bursts), burst counts within 0.1 %; the stage vectors `sim/vectors/stages/idle_stages.json` must match (fused stream 1e-4 of the rms, gate statistic 1e-3, edges and decisions exact). Clock grid: `full` is the specification ("rec" Python only); payload passes within 0.05 % of the Python `full` grid (noise floor 0.015 %). The board spike measures the idle CPU share with the gate off / B / D (`docs/cpp-port/performance-budget.md` section 3a). Spec: `docs/cpp-handoff.md` "Burst search v2" section 12 and "Clock grid".
* **Item 1, ENI 406L checks** (`bench/pa_eni406l.py` steps mutecheck, thermal, chaincal; `bench/results/pa_eni406l_20261106/`): around the stream of `sounder.tx --path amplifier` nothing above -13 dBm outside the bursts (configure -31 dBm, muted at the FSU floor, gaps -16 dBm in-channel = Lime LO residual, after SIGINT -14.6 dBm for 0.5 s); 10 minutes at the cap: gain drift within 0.25 dB, 2nd harmonic not rising, case 33-34 degC; chain loss 26.34 dB instead of the nominal 28 dB, so every amplifier-output level of task 0055 is 1.7 dB high (recommended maximum +22.8 dBm true, P1dB +31.5 dBm, gain 37.6 dB); operating points unchanged (`docs/hardware/pa-eni406l.md`).
* **Item 5, group delay** (`docs/hardware/group-delay-0057.md`, `analysis/group_delay_0057.py`, `analysis/group_delay_0057_extra.py`, `tests/test_group_delay_0057.py`): a pure delay (0.5 and 1 sample) decodes bit-identically to zero delay; a 0.5 T parabolic group delay costs less than 0.8 dB payload SINR (about 0.4 dB; 64-QAM 5/6, 28.3 ksym/s). Pass-rate study near threshold (16-QAM 3/4 and 64-QAM 5/6, par / tilt / rip at 0.25 and 0.5 T, 28.3 / 14.15 / 7.075 ksym/s): at most about 0.35 dB. The header (always at 7.075 ksym/s) fails at ripple D = 1 T because the preamble correlation drops (0.87 -> 0.55) and the search takes a spurious cell; within the specified 0.5 T it has margin (no receiver change).
* **Item 4, carried clock offset** (sim-box carry57b, 150 frames; `analysis/results/streaming_carried_0057/summary.md`, `tests/test_carry_0057.py`): 66 AWGN and 48 fading cells with batch, grow and carried, plus first-burst and drift subsets. AWGN passes (carried at most +0.15 dB against batch, never more than 0.04 dB worse than grow). Fading misses the 0.25 dB criterion in one cell, Rayleigh 13.4 Hz QPSK 1/2 4096 B +50 ppm (+0.56 dB; grow does not reach 10 % PER there at all); a second cell (Rician 13.4 Hz 16-QAM 3/4 4096 B) is a threshold artifact of a flat PER curve. The first burst of a link equals grow; a drift of 0.5 ppm per burst spacing costs nothing, 2 ppm per spacing 0.47 dB at 64-QAM 5/6 7936 B. **The default stays `grow`; `carried` stays opt-in** (owner: accept with the one exception or re-run that cell with 400 frames).

## Task 0058: amplifier field readiness (2026-11-07; software and documents only, nothing transmitted)

* **Item 1, rescale** (`bench/amplifier_path.json`, `tests/test_tx_amplifier_path.py`): true scale (chain 26.34 dB): gain 37.2 dB, caps +22.8 dBm mean / +24.8 dBm QPSK only, +-0.5 dB; the old nominal values are kept in the file. Tested: `--power-dbm 22.8 / 24.8 / 10` select exactly the Lime gain and digital level of the old 24.5 / 26.5 / 11.7 (gain 44 / 48 / 32). Harmonic and pedestal margins stay as measured on the nominal scale.
* **Item 2, CW beacon** (`sounder/morse.py`, `sounder/tx.py --beacon ...`, `analysis/morse_check.py`, `tests/test_beacon.py`, 37 tests): Morse timing (dit 60 ms at 100 cpm, OE3TEC 55 dits = 3.3 s), decode round trip at 30-200 cpm with noise and offset, refusals, byte-identical blocks and log without `--beacon`, burst counter continuous across beacons, amplifier-path event order unchanged, `field_check` / `power_trace` on a recording with a beacon (no false burst, PER 0). Open: bench check `--conducted --beacon` into the FSU (3.3 s plateau at the burst mean power, clean edges) and the first on-air decode.
* **Item 3, receiver gain** (`docs/field-runbook.md` "RTL-SDR gain for the amplifier power"): derived from the task 0016 clip points (QPSK-sounder waveform: 64-QAM clips about 2 dB earlier, not 7 dB) and the 2026-11-01 burst powers (LOS: free space + 0 to 4 dB; the earlier "free space + 13-16 dB" included the 11-13 dB power-label error of 10-25/26). At +22.8 dBm no tuner setting is verified within about 2 km (calibration ends at -54 dBm): use a pad or less power there.
* **Item 4, field plan** (`docs/field-day-plan.md` "AMPLIFIER FIELD DAYS"): every transmitter command checked with the parser and the safety check (owner flag replaced in memory, nothing sent), the beacon dry run, the receiver tools' `--help`; `onair_report` has no per-speed table for v1 runs (known gap).

## Task 0059: analysis of the first amplifier field day, 2026-11-07 (analysis only)

Results: `docs/field-results-20261107.md`, `analysis/results/field_20261107/`. New tool: per-speed (and route-segment) table for v1 runs in `analysis.onair_report` (`v1_speed_table`, `tests/test_onair_speed_table.py`). Item 1 link budget: NLOS excess 25-36 dB (0 dBi); our own signal clipped tuner 49.6 near the TX on the moving runs; Site A LOS check prepared, open. Item 2: 64-QAM 5/6 at Site D (NLOS) with +3.4 / +1.3 dB margin. Item 3: Site F failure = low SNR (13 dB below the good site), not delay spread / interference / clock. Item 4: overloaded QPSK / 16-QAM bursts decode, 64-QAM fails above about 2 % clipped (best mode unchanged); blanker stays on (+1.8 kbit/s best mode on the impulse-rich drive); fading Rician K about 6 dB up to 60 km/h, Rayleigh-like above 90 km/h. Item 5: trace-driven rate control not possible with the existing PER abstraction (30-60 points too optimistic for 16/64-QAM on the moving runs); stopped as the task says.

## Task 0060: NanoPi board run, spike against the performance budget (2026-11-08; measurement only)

Report: `docs/cpp-port/board-spike-20261108.md`; results `cpp-spike/results/` (main run, NEON-PFFFT variant, parser tables). Board: spike SD card, user `klaus`, 1296 MHz, governor `performance`, no throttling (1-s logger), peak 63.9 degC.
* **Helpers** (`tools/nano-board/nano-run`, `nano-sync-up`, `nano-sync-down`; `tests/test_nano_helpers.py`: dry-run tests, board round trip with `NANO_BOARD_TEST=1`).
* **Budget:** idle search 0.480 core (FAIL, limit 0.25; NEON PFFFT 0.459; gate B not in the proxy, projection from measured rates 0.11-0.14); burst decode 150.4 ms (FAIL, limit 150; scalar Viterbi 92 ms); tail codeword 6.1 ms (PASS); whole receiver 0.77 core (PASS); Viterbi 614.6 k steps/s (PASS); FIR 125 NEON 2.05 MS/s (PASS). Three cores busy: same verdicts.
* **Flags / library:** `-fcx-limited-range` +47 % on `std::complex<float>`; q-register `vmla` only with `-ffast-math`; PFFFT cross build is scalar (needs `-DPFFFT_ENABLE_NEON`, +7 %). CPython extension on the board: PASS. Native build: not run (Eigen missing on the board).

## Task 0061: I2S facts, jitter, spike additions, criteria A-E (2026-11-08 evening; measurement only)

Report: `docs/cpp-port/board-spike-20261108.md` (addendum), `docs/hardware/sx1255-interface.md` sections 4a and 7; results `cpp-spike/results/results-20261108-184305.txt`, `jitter-20261108-A-sched_other.txt`, `board-tables-20261108b.md`.
* **I2S (read):** three H3 I2S controllers, all disabled; I2S0 on J2 pins 15/17/19/21; v6.18 `sun4i-i2s`: slave mode (BC_FC), 8-192 kHz, slot widths 8-32, duplex with separate DMA, `mclk-fs` needed even as slave.
* **Spike:** NEON Viterbi bit-exact against scalar (0 of 1000 random blocks), 2.42 M steps/s; gated idle 0.164 core (B), 0.185 (D); burst 83 ms with NEON Viterbi; resampler 33-39 ms per s; tail + ACK 3.5 ms; concurrency 1.018. Criterion A 0.756 (PASS above target), B, C, E PASS, D FAIL: SCHED_FIFO 80 (after `rt_group_sched=0`) 99.99 % 1.91 ms, max 4.35 ms; normal priority max 50.8 ms.
* **Tests:** `tests/test_spike_parser.py` (criteria A-E, superseded rows, merged files), `tests/test_nano_helpers.py`.

## Task 0062: image tree, criteria A1 / A2 / D1 / D2, SIMD kernels (2026-11-08 late evening; measurement only)

Report: `docs/cpp-port/board-spike-20261108.md` addendum 2; results `cpp-spike/results/results-20261108-simd062.txt`, `jitter-20261108-B3-sched_fifo_80-core3.txt`, `a1-exchange-20261108.md`, `board-tables-20261108c.md`, `vext-pc-20261108.txt`, `vext-disasm-20261108.txt`.
* **Image tree** `image/nanopi/`: `apply.sh --check` and `verify.sh` run on the board as `klaus` (read-only); `tests/test_image_nanopi.py` (static checks, apply refuses off the board).
* **A1** `cpp-spike/a1_exchange.py` (burst + ACK per exchange, 165 mode x rate x size cases): max 0.426 core. **A2** `bench_overload` (flood 1.3 x and 1.0 x, hardening inputs): recovery 327 / 155 ms, no stall. **D1** 9.24 ms known parts.
* **SIMD:** NEON fused filter 26.0 ms per s (scalar 51.6); vext Viterbi bit-exact, 2.29 M (wrap) / 1.31 M (saturating) steps/s on the A7; vext complex FIR slower than scalar on the A7.
* **qemu-user:** `tests/test_neon_qemu.py` runs the NEON bit-exact checks of the cross build on the PC (skips without Docker / image / binaries). `tests/test_spike_parser.py` covers A1 / A2 / D1 / D2.
* **Jitter:** RT thread on core 3 without isolation: max 5.35 ms; matrix step 2 (`isolcpus=3 irqaffinity=0-2`, 2026-11-10): max 263 µs, 99.99 % 237 µs (`jitter-20261110-S2-isolcpus3.txt`); governor permanent after reboot (`verify.sh`).

## Task 0063: A1 scalar, jitter step 3, I2S loopback, rate adapters, blanker order (2026-11-10; measurement and simulation only)
Board after the owner's `apply.sh --with-i2s-loopback` (`isolcpus=2-3 irqaffinity=0-1`, wired J2-19 to J2-21). A1 fully scalar 0.907 (`cpp-spike/results/a1-exchange-scalar-20261110.md`); jitter step 3 receive max 339 µs (`jitter-20261110-S3-isolcpus23.txt`); I2S loopback with `i2s_duplex` (`cpp-spike/board-scripts/i2s_tests.sh`, `i2s_verify.sh`; results `cpp-spike/results/i2s-20261110-*.txt`): 0 xruns for periods 64 / 128 / 256 and rings 20 / 40 ms, D2 0 xruns in 1 h under load (twice; second hour 0 bit errors in 691 M frames), slot phase not fixed at start, wake-up lateness max 5.65 ms; TX adapter 3.6 % of a core (`results-20261110-txadapt063.txt`); adapter requirements `analysis/results/rate_adapter_0063/`; blanker order `analysis/results/blanker_order_0063/` (option A stays). Summary: `docs/cpp-port/board-spike-20261108.md` addendum 3.

## Task 0064: H3 manual, I2S slot phase, DMA interrupt on core 3 (2026-11-12; measurement and reading only)
Board after the owner's applies (step 4 service, `i2s0-regs.sh`; `threadirqs` tried and removed; `ksoftirqd/3` FIFO 75). Slot phase: `cpp-spike/board-scripts/i2s_e4_boot.sh` (first start after reboot vs later), `i2s_e123.sh` (RX-only and TX-only restarts, order, prefill, format; `i2s_duplex --pattern marker`), owner's register dumps (`i2s0-regs.sh`); results `cpp-spike/results/i2s-20261112-e4e5.txt`, `i2s-20261112-e123-pass2-steady.txt`. Step 4/5b: `i2s_step4.sh`, `i2s_step4_probe.sh`, `cpp-spike/src/proxy_load.cpp`; results `i2s-20261112-step4-rxother.txt` (1 h, 0 xruns, max 9.36 ms), `i2s-20261112-step5-probes.md`. Driver start path: `cpp-spike/results/i2s-start-path-20261112.md`. Summary: `docs/cpp-port/board-spike-20261108.md` addendum 4.

## Task 0065: I/O thread on core 2, flood, load curve, D1 by percentile, E6, slot correction (2026-11-13; measurement only)
Board after the owner's apply (`i2s-dma-irq.service` installed, not enabled; `i2s0-rebind.sh`). All from `work/cpp-spike/build/cross/bin` as `klaus`:
- Steps 8a / 8b: `D=60 RXT=0.43 ./i2s_step8.sh` (and `RXT=0.55`); the hour `D=3600 REPORT=300 ./i2s_step8.sh`; 8b with `sudo systemctl enable --now i2s-dma-irq.service` (owner), off again with `disable --now`. Pass: 0 xruns, 0 bit errors on checked frames, no core above 0.95 RT in any second (`rt_sampler.py`).
- Flood (A2): `D=120 FLOOD_AT=20 FLOOD_S=60 REPORT=20 ./i2s_step8.sh`. Pass: no I/O xrun, receive proxy recovery <= 1 s.
- Load curve: `./i2s_loadcurve.sh` (5 points x 5 min; `POINTS`, `D` to change).
- E6: first stream after reboot, `sudo i2s0-rebind.sh` (owner), then five starts (`cpp-spike/results/i2s-20261113-e6-rebind.md`).
- Correction: `./i2s_corr20.sh` (20 starts with `--correct-phase rx`, then 5 provoked xruns). Pass: phase 0 after every correction, 0 bit errors.
- Link-layer CPU (PC): `taskset -c 2 python3 analysis/linklayer_cpu_0065.py --reps 500`.
Results: `board-spike-20261108.md` addendum 5.


## Task 0066: warm-up E7, slot-phase detectors, A2 cap, memlock, closing the board spike (2026-11-15; measurement, simulation and reading only)
Board after one reboot, all from `work/cpp-spike/build/cross/bin`:
- E7(a) (owner, sudo, right after the reboot): `sudo bash i2s_e7_root.sh` (W1 on the reboot state, then rebind + none / W2 / W3 / W5 / W4, 20 linked starts each; `i2s_duplex --warmup Wx`). Pass for a variant: all 20 starts at the same **steady** phase.
- E7(b)-(d) (klaus): `W=W2 ./i2s_e7_user.sh` (idle 10 min and 1 h, 20+20 program restarts, 100 starts in one process; `IDLE1`, `IDLE2`, `PARTS` to change).
- A2 caps: `D=120 RXT=0.43 FLOOD_AT=20 FLOOD_S=60 CAP=<1.0|0.5|0.3> REPORT=30 ./i2s_step8.sh`. Pass: no I/O xrun, recovery close to cap x A/(1-A).
- PC: `python3 sim/slotphase_check.py` (detector tables, `--jobs`), `python3 analysis/rx_backlog_conforming_0066.py`; tests `pytest tests/test_slotphase_check.py tests/test_image_nanopi.py`.
- Bench (SX1255, later): repeat E1/E2/E4/E6/E7 in slave mode; 24-bit slots at 192 kS/s first; the start-up self-test of `sx1255-interface.md` 4d.
Results: `board-spike-20261108.md` addendum 6, `cpp-spike/results/i2s-20261115-e7-warmup.md`, `i2s-20261115-a2-caps.md`.

## Task 0067: rate and slot options, adapters for 144 / 250 kS/s, first bench plan (2026-11-15; simulation and documents only)
- PC: `python3 -m analysis.rate_adapter_0063 --io-rate 144000 --fc-hz 52000 --taps 16 --jobs N` (and `--io-rate 250000 --fc-hz 58000`; without `--io-rate` it reproduces task 0063), then `python3 -m analysis.rate_adapter_0067` (grid, minimum designs, scaled cost, `analysis/results/rate_adapter_0067/summary.json`, `report.md`). Pass: every requirement of task 0063 with >= 10 dB margin, all test bursts decode. Test `tests/test_rate_adapter_0067.py`.
- Bench (SX1255, later): `docs/hardware/sx1255-first-bench-plan.md` (12 steps; rates from `sx1255-rate-slot-options.md`).
Results: `analysis/results/rate_adapter_0067/report.md`, `docs/hardware/sx1255-rate-slot-options.md`, `docs/cpp-port/for-matthias-20261115.md`.

## Task 0068: HAT with PA, two-board link plan, batch-first port answers, Viterbi wrapping test (2026-11-15; nothing transmitted, no board run needed)
- PC: `python3 -m analysis.viterbi_wrap_0068` (extreme inputs, all modes; sim-box for the large run), `python3 -m analysis.rate_adapter_0063 --io-rate 150000 ...` (and 200000; cut-off from the grid of task 0067), `python3 -m analysis.ack_delay_batch_0068` (table of `answers-to-open-questions-20261115.md` section 4).
- Bench (later): `docs/hardware/two-board-link-test-plan.md`, stages A to C5; board review `docs/hardware/hat-with-pa-review.md`.

## Task 0069: ACK as soon as ready, sender time-out from a decode-time model (2026-11-15; simulation only)
- PC: `python3 -m analysis.decode_model_0069` (decode-ready time per mode, rate and size from the proxy burst model), `python3 -m analysis.ack_ready_sim_0069 --jobs N` (five policies in the closed-loop emulator, margin and spread sweeps; results in `analysis/results/ack_ready_0069/`).
- Measurements needed on the board (later): r - end of burst per burst for every mode and rate at 250 / 2048 / 7936 B (c0, c1, c2 and spread s), the 99.9 / 99.99 % tail, the chip delay, scheduler tail events (`analysis/results/ack_ready_0069/report.md` section 8; stage C4 of `docs/hardware/two-board-link-test-plan.md`). Test: `pytest tests/test_ack_ready_sim_0069.py` (policies S and F reproduce `tnc.radio_ack.run_exchange`).

## Task 0070: C++ port, first modules (2026-11-17)
- PC: the single C++ test command of `cpp/README.md` (ASan / UBSan, all vectors, fuzz), `pytest tests/test_cpp_*.py`; sim-box: scalar and vector-extension Viterbi against the int32 reference, 2 x 10^7 codewords; board (`nano-run`, procedure rules): production kernels against the scalar kernel, 2 x 10^6 codewords, speed in M steps/s. Review package `docs/cpp-port/review-package-0070.md`.
- Results 2026-11-17: 15 C++ test programs pass in ASan/UBSan vext, `none` and armhf NEON (qemu); 5a sim-box 2.002 x 10^7 codewords 0 mismatches (`analysis/results/viterbi_port_0070/`); 5c board 2 x 10^6 codewords 0 mismatches, NEON 3.10 / vext 2.46 / scalar 0.72 M steps/s (`analysis/results/viterbi_board_0070/`); 5b see the review package. Tests: `tests/test_cpp_module.py`, `tests/test_viterbi_port_0070.py`, generator checks `tools/gen_cpp_viterbi_vectors.py --check`, `tools/gen_cpp_fec_vectors.py --check`.

## Task 0071: rule A in the TNC (2026-11-17; no board, no C++)
- PC: `pytest tests/test_hwprofile_0053.py tests/test_ack_ready_sim_0069.py` and the new tests of the task (policy A against the 0069 numbers, native keys and version 2-dev, 1-dev client against a 2-dev server (both retired by task 0073), duplicate handling after a late ACK); `python3 tools/check_field_commands.py`.
- Tests: `pytest tests/test_ack_ready_0071.py tests/test_tnc_native_0071.py` (presets and fits, `ack_timeout_for`, ACK slot at the ready time, late ACK = lost ACK and duplicate delivered once, `K_DECODE_MODEL` / `K_HW_PROFILE` round trip, version 1 client against a version 2 server and back); the PROTOCOL bit-identity test `test_run_exchange_is_bit_identical_to_before_for_the_old_presets` (hash of 144 exchanges) and `test_clean_channel_reproduces_the_simulation` (0069 numbers).
- Bench (later): stage C4 of `docs/hardware/two-board-link-test-plan.md`: preset `h3_batch_neon` on both boards, r - end of burst per burst to fit c0, c1, c2 and the spread, spurious time-outs and goodput in the measured column.
Results: `analysis/results/ack_ready_check_0071/`, `docs/tnc-design.md` section 17.

## Task 0072: unknown peer NEON, one ACK floor, redundancy rule, C++ TX chain (2026-11-17; board only for the timing run)
- PC: `pytest tests/test_ack_ready_0071.py tests/test_tnc_native_0071.py tests/test_protocol_inventory.py` (28-byte key 10, floor removed, three defaults, `MODEM_HW_PROFILE` precedence, inventory: every key and header field listed, no quantity with two sources); `analysis/ack_mismatch_0072.py` (real peer against assumed model, kbit/s); C++ tests of the TX chain modules (`bash cpp/build.sh`, ASan + UBSan, `cross-test`).
- Long runs: sim-box, random frames of all modes and rates against the Python builder (>= 10^5 bursts, integer stages identical, samples within 1e-5 of the RMS); sanitizer run; board timing of the 7936 B burst build (idle, `performance`).
- Image: `image/nanopi/files/etc/default/modem` and its `verify.sh` check; the owner applies it.
Results: `analysis/results/ack_mismatch_0072/`, `docs/protocol-audit-0072.md`, `docs/cpp-port/review-package-0072.md`.
- Results 2026-11-17: 0072 tests (`tests/test_ack_ready_0071.py`, `test_tnc_native_0071.py`, `test_image_modem_default_0072.py`, `test_ack_mismatch_0072.py`, `test_protocol_inventory.py`, `test_tx_port_0072.py`, `test_cpp_module.py`) pass; mismatch table: scalar peer assumed NEON -2.24 kbit/s (64-QAM 5/6 7936 B clean, 2.9 % late ACKs), 0 elsewhere, k 1.5 removes it at 0 cost (owner); C++ 27 programs pass (asan/vext, none, armhf neon qemu); differential runs 3e6 bursts on the sim-box and 1e5 under ASan + UBSan: 0 mismatches, samples within 6.8e-7 of RMS; board build_burst 0.052-0.060 core at 100 % TX occupancy (`analysis/results/tx_board_0072/`, `tx_port_0072/`, `tx_port_0072_sanitizer/`).

## Task 0073: unknown-peer k 1.5, host-link cleanup, TX start latency, C++ RX front end (2026-11-17; board only for the timing run)
- PC: `pytest tests/test_ack_mismatch_0072.py tests/test_ack_ready_0071.py tests/test_tnc_native_*.py tests/test_protocol_inventory.py` (new preset, three defaults, cleaned native layouts and hex examples, inventory); `apps/filexfer` transfer on the emulated link and the native goodput tools (numbers as before); `analysis/results/tx_start_0073/` (kbit/s of the batch build against `prep_s`); C++ tests of the RX front-end modules (`bash cpp/build.sh`, ASan + UBSan, `cross-test`).
- Long runs: sim-box, burst search / timing / CFO decisions against Python over channel cases (>= 10^5), sanitizer run; board timing per call against `performance-budget.json`.
Results: `analysis/results/tx_start_0073/`, `docs/frame-v2-candidates.md`, `docs/cpp-port/review-package-0073.md`.
- Results 2026-11-17: targeted tests pass (native, inventory, mismatch, tx_start, cpp module); C++ 30 programs pass in asan/vext, none, armhf neon (qemu); TX block rendering 3e6 bursts 0 mismatches (`analysis/results/tx_port_0073_block/`); RX front end 5e5 sim-box cases, 1 decision flip (float32 tie), sanitizer 1e4 PASS (`analysis/results/rx_port_0073/`); board `analysis/results/rx_board_0073/`.

## Task 0074: prep_s, licence files, PFFFT, idle chain (2026-11-19; board only for timing runs)
- PC: `pytest tests/test_ack_ready_0071.py tests/test_ack_mismatch_0072.py tests/test_tx_start_0073.py` (hash of the 144 exchanges unchanged, `prep_s` pinned per preset); `tools/spdx_headers.py --check` on a copy; C++ tests (`bash cpp/build.sh`, ASan + UBSan, `cross-test`) with the PFFFT build against `tests/vectors/fft.json` (1e-5 of the RMS) and the new gate / fused-filter vectors.
- Long runs: sim-box, gate B / D statistics and decisions, fused stream, candidates against `analysis/idle_load_0054.py` (>= 10^5 cases, ties counted by the 2026-11-19 criterion); sanitizer run.
- Board: PFFFT against the scalar FFT, idle chain in core fractions against 0.25 and the 0.426 of A1 (idle, `performance`, temperature and frequency before and after).
Results: `analysis/results/prep_s_0074/`, `analysis/results/idle_board_0074/`, `docs/cpp-port/review-package-0074.md`.
- Done 2026-11-19: 144-exchange hash unchanged, `prep_s` pinned; SPDX script tested on a copy; C++ 36 programs pass (vext ASan + PFFFT, none, armhf NEON qemu); PFFFT 1.0e-6 of the RMS against `fft.json`; idle sanitizer 12 000 cases PASS; NEON under qemu 5000 cases PASS; sim-box 6e6 cases PASS (0 flips in 9.3e7 decisions after the two new tie kinds; the box pass flagged 12 ties as flips, re-checked); board FFT and idle chain (`fft_board_0074`, `idle_board_0074`): gate B NEON 0.178-0.237 core against 0.25.

## Task 0075: TX build model, idle with the rate adapter, demodulator core, stage-B file tools, headers (2026-11-20; board only for timing runs)
- PC: `pytest` hash of the 144 exchanges unchanged; the new table of the TX build model reproduces the 0073 batch column within 0.05 kbit/s; `tools/spdx_headers.py --check` passes and the whole test suite gives the same results before and after the headers; `git ls-files docs/regulation` lists no PDF; the files named in `docs/before-going-public.md` still exist.
- Long runs: sim-box, rate adapters and demodulator stages against Python (>= 10^5 cases per stage, tie kinds counted, quantiser-boundary ties included), sanitizer run; PC loopback TX -> channel -> RX against the Python modem.
- Board: idle chain with adapter against 0.25 (12 / 27 / 31 edges per s and recorded noise), full batch decode per mode and size fitted against c0, c1, c2 (`performance` governor, temperature and frequency before and after). **No I2S or audio device access.**
Results: `analysis/results/tx_build_model_0075/`, `docs/cpp-port/review-package-0075.md`.
- Done 2026-11-20: 144-exchange hash unchanged; build model refitted on the board (tx_board_0075, rms 2.7 %), batch column of 0073 reproduced in the clean cells (64-QAM 5/6 2048 B -1.73 against the estimated -1.50: measured build, stated); `spdx_headers.py --check` in the suite, suite before / after the headers 2052 + 1 flaky / 2055 passed (one new test); no PDF under docs/regulation tracked; files of before-going-public present; C++: 45+ programs pass in vext ASan, none, armhf NEON qemu; demodulator differential PC 0 failures, sim-box 10^6 cases PASS (0 failures, 54 classified float ties) and ASan 20 000 PASS; PC loopback 4500 frames identical decisions; board: idle chain with adapter 0.195-0.274 core (gate B), demodulator 2.0-5.6 x the decode model (owner decides). No I2S or audio device touched.

## Task 0076: product configuration, FFT survey, stage timers, clock-grid summary, decode model (2026-11-21; board for timing runs, pinned)
- PC: pytest unchanged (hash of the 144 exchanges); the run scripts refuse an unpinned or non-product run without `--not-product`; FFT and tracker tests with the large-size PFFFT path (ramp `rho`, clock-grid costs within the bounds of review package 0075 sections 6-7, ties per kind counted); the decode-model table: rule A time-out against the measured decode in every cell.
- Long runs: sim-box, demodulator core again after the FFT change (>= 10^5 cases per stage, baseline 0 failures and 54 classified ties), ASan + UBSan 20 000.
- Board (pinned, `Placement:` line in every report): FFT bench for every size used and 8192 .. 131072, stage split of `demodulate`, pinned reruns of TX build fit (core 2), idle chain with the adapter, demodulator table, whole receiver with idle chain and decode on core 3.
Results: `analysis/results/demod_stages_0076/`, `fft_board_0076/`, `decode_model_0076/`, `docs/cpp-port/clock-grid-summary-0076.md`, `docs/cpp-port/review-package-0076.md`.
- Done 2026-11-21: every board run pinned (placement header in each log, product configuration yes); 144-exchange hash unchanged; rule A 0 of 198 cells short with the adopted model (both builds, unknown peer); C++ builds (vext ASan, none, armhf NEON qemu, timing variant) pass; sim-box 10^6 demodulator cases PASS (54 classified ties, as the baseline), ASan + UBSan 20 000 PASS; board: FFT, stages, pinned before / after, A1 written up. No radio, I2S or audio device touched.

## Task 0077: decode worker on core 2, load definition (2026-11-21; board pinned, `Placement:` line)
- PC: queue unit tests (full queue drops the oldest waiting burst, never the burst in decode, ordering, idle worker), ASan and TSan builds, differential results unchanged (the worker calls the same demodulator).
- Board: A1 bench with the worker in three scheduling variants (SCHED_OTHER nice 0, nice -10, FIFO 60), per-core load (CPU over wall), highest RT second of cores 2 and 3 against 0.95, I/O lateness against 5 ms (D1), decode time per cell, ring backlog against the cap 0.5 s, `burst_dropped_busy`; one comparison run with the worker on core 1.
Results: `analysis/results/a1_worker_0077/`, `docs/cpp-port/review-package-0077.md`.
- Done 2026-11-22: queue unit test (full queue, drop of the oldest waiting, the burst in decode never dropped, ordering, idle push, 20 000-step random run); ASan / none / armhf NEON qemu builds pass (48 programs), TSan run of the bench clean, demodulator differential 300 cases unchanged; board A / C / S / K pinned in the product configuration, all bursts decoded, 0 drops (B waits for the owner's nice limit). No radio, I2S or audio device touched.

## Task 0078: Raspberry Pi 4 board and host-hardware measurements (2026-11-26; board pinned, `Placement:` line, owner applies `image/raspi`)
- PC: AArch64 cross build (`cross-a64`) and `cross-a64-test` under qemu-aarch64, scalar against NEON differential tests, 144-exchange hash unchanged, the `-ffp-contract` setting stated.
- Board (Pi 4, after the owner has applied the kernel arguments): `demod_bench` pinned (18 cases, both passes, NEON and scalar, stage timers), `a1_bench` worker variant A (both passes, per-core load, RT second against 0.95, I/O lateness, backlog, `burst_dropped_busy` and queue wait), idle chain and rate adapters, jitter of the I/O proxy; thermal log (`get_throttled`).
- Reading: BCM2711 PCM driver (clock consumer, slot widths, rates above 192 kS/s), the HAT's lines against the Pi 4 header, CM4S datasheet (I2S pins, interfaces, host link).
Results: `analysis/results/raspi_0078/`, `docs/hardware/pi-i2s-notes.md`, `docs/hardware/host-candidates.md`, `docs/cpp-port/review-package-0078.md`.
- Done 2026-11-26: `cross-a64-test` 48 programs pass (neon, none, contract off), demodulator differential 300 cases through qemu-aarch64 PASS; Pi `verify.sh` PASS except the root file system; all Pi runs pinned in the product configuration (core 3 / 2, FIFO 70, isolcpus 2-3), never throttled (`get_throttled` 0x0), 1.5 GHz throughout; A1 variant A 0 dropped. No radio, I2S, audio device or GPIO touched.

## Task 0079: flaky test, double-precision profile on the Pi, Pi I2S loopback (2026-11-27; board pinned, `Placement:` line)
- PC: `test_jobs_equal` repeated alone (30 times, with load) and in the full order; the two `bursts.csv` diffed when it fails; the fix keeps the property "windows, not jobs, define the result".
- Pi: instruction-class profile of the decoder (double, float, NEON, memory, other) per stage and function, compiler vectorisation report, arithmetic bound in kbit/s; I2S master loopback (jumper pin 40 to pin 38): integrity, shift at 500 starts with and without warm-up, rate change, 1 h xruns and lateness in the product configuration, DMA interrupt core; Pi decode-model fit as a proposal (rule A 0 of 198 cells too short, no preset).
Results: `analysis/results/raspi_double_0079/`, `analysis/results/pi_i2s_loopback_0079/`, `docs/cpp-port/review-package-0079.md`.
- Done 2026-11-27: `test_jobs_equal` 3/3 failed in suite order before the fix, suite passes after (332 passed); Pi perf profile without owner action (paranoid 2; call graphs need 1); Pi loopback 2 x 32 bit: integrity, 1000 starts, 300 rate-change starts, DMA interrupt, 1 h with the per-burst decode process (10.1 ms) and with a resident decode (5.023 ms, 0 xruns), three 5-min diagnosis runs; all pinned (I/O core 2 FIFO 80, isolcpus 2-3), never throttled. 24-bit slots (owner applied the overlay, reboot): starts first after boot, integrity, rate change, DMA interrupt, 1 h resident decode (5.041 ms, 0 xruns). Open: D1 (owner), the hash-pattern lock on the Pi.

## Task 0080: Raspberry Pi 4 profile and defaults (2026-11-27; board pinned, `Placement:` line)
- Pi: TX build time per mode, size and rate and the fit; the terms of the ACK chain (I/O path with the loopback, rate adapters, ACK build after a decode, hand-over); no HAT, nothing transmitted.
- PC: presets `pi4_batch_neon`, `pi4_batch_scalar`, `pi4_unknown_peer`; rule A on the 198 cells (0 too short); the three-defaults test for both image trees; goodput per cell and the mismatch table.
Results: `analysis/results/pi_profile_0080/`, `docs/cpp-port/review-package-0080.md`.
- Done 2026-11-27: TX build 264 rows (core 2 FIFO 70, never throttled); `a1_bench` sweep (scan 100 ms) and the short bursts with scan 20 ms, both after an idle wait (a first sweep started at load 1.31 was discarded); loopback numbers of task 0079 for the I/O terms; presets rule A 0 of 198 short; goodput 99 cells and the mismatch table (4000 exchanges per cell); `tests/test_pi_profile_0080.py` recomputes the presets from the committed logs.

## Task 0081: scan wait analysis, guides v3, Python build script, ErrorCode, test framework (2026-12-02; Pi numbers pinned, `Placement:` line)
- Pi: `a1_bench` with `--scan-ms` 100/50/20/10 and `--block` 4096/2048/1024 on the short-burst cases (burst end to decoded, the part beyond the decode time, loads, RT second, backlog); rule A with the scan and hand-over terms (0 too short as the criterion), goodput per cell in kbit/s; the look-ahead read from the code and checked with the stored vectors.
- PC: `cpp/build.py` against the old script (same binaries, same hashes), the `scalar` rename, the generated `ErrorCode` and its drift test, the framework with Matthias's example and failing tests, the pilot migration of `base/` (error paths, unchecked-access abort under `--isolate`), sanitizers, armhf and AArch64 cross builds; Pi: one pinned `demod_bench` pass and an `a1_bench` run, no change in decode time beyond the noise.
Results: `analysis/results/scan_wait_0081/`, `docs/cpp-port/review-package-0081.md`.
- Done 2026-12-02: Pi sweep 12 variants x 7 cases x 2 passes (product configuration, idle waits, never throttled); `p99` not reported by `a1_bench` (mean and max only); rule A and goodput `analysis/scan_wait_0081.py` (3000 exchanges per cell); look-ahead by code reading and a Python truncation test (30 bursts per rate, bit-identical from 710 samples); build.sh vs build.py byte-identical (release, ASan, TSan, scalar, armhf, AArch64); ASan vext/scalar, armhf neon/scalar, AArch64 neon under qemu: 45 programs 0 failed; TSan clean on `modem_tests`; TX burst hashes before / after identical; Pi `demod_bench` 198 cells x 2 and `a1_bench` 2 cells against 0078 / 0080: within the noise (`analysis/results/refactor_pi_0081/`).

## Task 0082: migration of the remaining C++ test programs to the test framework (2026-12-03)
Tests only; no library code changed; no board measurement needed. Planning chat (native debug ASan + UBSan): 43 programs' check counts equal the sums of their suites; 217 tests / 2 152 672 checks pass (211 in release; `scalar` pass); mutation spot check (CRC-32 final xor, convolutional encoder mask) caught by 6 tests; port differentials 11 passed, 1 skipped. To do (Claude Code): armhf and AArch64 under qemu, TSan, full pytest. Results: `docs/cpp-port/review-package-0082.md`.
- Done 2026-12-03 (Claude Code): ASan `vext` 217 / `scalar` 217, release 211, TSan 217 (no report), armhf `neon` 213 / `scalar` 211 and AArch64 `neon` 213 under qemu, 0 failed; check counts of all 42 suites equal the old programs (`scalar`), vector files +2 checks each; `Vectors` fails on a missing or empty vector directory (fixed); full pytest in the sync report.

## Task 0083: test side of the refactor (2026-12-05)
Framework 3.1 and tags; the hand pass over every test file; `reword`; `TEST_` codes; the JSON reader with its own suite. Acceptance: every check count equals the update 70 figure (2 152 672 native vext, 2 152 666 scalar); test counts per build family; all builds of update 70; one forced failure per file group to read the messages; a mutation spot check. Results: `docs/cpp-port/review-package-0083.md`.
- Done 2026-12-05: check counts per suite equal the update-70 build with `must()` counted as a check (2 384 788 vext / 2 384 782 scalar; the update-70 figures without `must()` were 2 152 672 / 2 152 666), apart from the suites changed on purpose (Error, ErrorCode, JsonReader, VectorReader); tests per family 234 / 236 (NEON) / 239 (stage timing), release 228 + 6 skipped; ASan vext/scalar, release, TSan (no report), armhf neon/scalar and AArch64 under qemu, 0 failed; forced failures in 7 file groups name expected and actual correctly; mutation check (CRC-32 final xor, quantiser rounding): 13 tests fail; full pytest in the sync report.

## Task 0084: HAT bring-up on the Raspberry Pi 4 (2026-12-05; planned)
Six gated groups (bench plan steps 1-4, 7-12 adapted to 38.4 MHz / 150 kS/s); acceptance per group in `tasks/0084-update72-hat-bringup-on-the-pi.md`; every timing number with a "Placement:" line. Results: `analysis/results/hat_bringup_0084/report.md`. **2026-12-05:** groups 0 and 1 passed; group 2 passed for 10 s and 101 s under the product load (0 overruns, 149 976 frames/s), the 1 h run waits for a fan (76 degC). **2026-12-06:** the 1 h run with the fan passed (0 overruns, 540 000 000 frames, maximum 49.7 degC, no throttle). Groups 3-6 wait for the owner's go (group 3: re-cabling).

## Task 0085: library side of the refactor and the 1 h HAT run (2026-12-05; done 2026-12-06)
1 h group 2 run with the fan (0 overruns, no throttle, temperature curve). Library: bit-identical vectors, 597 TX burst hashes and the 144-exchange hash; the check counts of unchanged suites equal the update 71 figures; a test per new abort (`fatal` in every build, `MODULE_ASSERT` tagged `debug`); status function tests; `--list` identical within a build family; per-test outcome of the ten `#ifdef` tests; Pi acceptance (`demod_bench`, `a1_bench`) after the 1 h run. Results: `docs/cpp-port/review-package-0085.md`. **Result 2026-12-06: PASS.** 8 builds (ASan + UBSan vext / scalar, release, TSan, armhf scalar / neon and AArch64 neon under qemu, stage timing) 0 failed; registered tests per family vext 276, scalar 276, neon 278, timing 281, equal across the builds of a family; base `ae4d744` rebuilt and equal to the update 71 figures; all 15 unchanged suites keep their check counts, every change in the other suites explained (calls that lost `ErrorOr` lose their result check; new status and abort tests). 597 TX burst hashes identical to the base; full pytest 2125 tests PASS after two follow-up fixes (a `to_const()` in the Viterbi port shim, `docs/INDEX.md`), 144-exchange hash tests PASS; differential checker 3000 cases PASS (`analysis/results/demod_port_0085/`); the F1/F2 test fails on the code without the fix (error, then an abort once section B is in). Pi acceptance (`analysis/results/refactor_pi_0085/report.md`): `demod_bench` mean -0.75 % against 0081 (noise 1.07 %), `a1_bench` PASS, decode CPU within +-0.6 %.

## Task 0086: sweeps, thin areas, the two-modem IQ loop test, HAT group 3 (2026-12-06; done 2026-12-07)
Exhaustive layout identity sweep (11 modes x lengths 1..8000, `slow`) and a hostile-header sweep through `demodulate` (ASan + UBSan, seeded): no abort, no error, a status; coverage per file before and after with tests that check results; loop test harness checks (pass-through of 100 kB at every mode, known-answer headers for 11 modes x 3 rates, timing invariants, ideal-receiver goodput against the model within a stated tolerance, repeatable seeded tables); reduced goodput table and the scan-knob table on real IQ. HAT group 3: tone at +10 kHz not -10 kHz, image >= 24 dB down, X1 loss at 437.700 MHz against its passband, slot phase over 500+ starts. Results: `docs/cpp-port/review-package-0086.md`, `analysis/results/loop_0086/`, `analysis/results/hat_bringup_0084/report.md`. **Result 2026-12-07: PASS.** Sweeps: exhaustive layout 87 956 cases and hostile headers 928 + 3000 cases in release and ASan + UBSan: no abort, no error, a status (no finding; F1 / F2 put back are caught). Coverage `cpp/src` lines 94.9 -> 95.6 %, branches 81.3 -> 82.8 % (`analysis/results/coverage_0086/`). Builds: 7 builds 0 failed, vext 314 / scalar 314 / neon 316 tests, unchanged suites equal to 0085, 597 burst hashes identical, differential checker 3000 + 300 PASS (`analysis/results/demod_port_0086/`), full pytest PASS. Loop test: harness checks (i)-(v) PASS (ideal receiver = model to 1e-9); table 1 at scan 100 / 4096: goodput 3-31 kbit/s below the model in AWGN (ACK after the sender's time-out); table 2: scan 10 / 1024 median +12.9 kbit/s (`analysis/results/loop_0086/table.md`). Pi (`analysis/results/stagetimers_pi_0086/report.md`): `StageTimers` costs nothing measurable, `a1_bench` unchanged. HAT group 3 PASS: tone at +9.26 kHz, image 48.6 dB down, slot phase static in 1200 starts, X1 at 437.700 MHz -19.4 dB relative to 430.000 MHz.

## Task 0087: refactor round 2, accounting, large loop run, HAT group 4 (2026-12-07; done 2026-12-07)
Bit-identity (vectors, 597 TX burst hashes, 144-exchange hash, differential checker 3000 + 300 after the Q-c / Q-d change); Q-d enumeration test (every mode, rate and data length with fewer than `RX_SFO_MIN_PILOTS` pilots); `static_assert` checks shown to fail for a wrong constant; the four pointer types with their tests; raw-pointer and local-reference lists; `assert_aborts` with the text in every abort test and the mutation spot check failing all five in the debug build; Pi cost of the wrappers (`demod_bench`, `a1_bench`, same session). Loop run: 8 seeds, 10 kB / 100 kB / 1 MB, table 2 spread. Accounting: the five cases against the loop's measured exchange. HAT group 4: GPIO driver tests (every forbidden transition refused), levels at the FSU with their spread, nothing above the computed limit, TX quiet at the end of every script. Results: `docs/cpp-port/review-package-0087.md`, `analysis/results/loop_0087/`, `analysis/results/exchange_accounting_0087/`, `analysis/results/hat_bringup_0084/report.md`. **Result 2026-12-07: PASS.** Bit identity: 597 burst hashes identical, differential checker 3000 + 300 PASS with every count equal to 0086 (`analysis/results/demod_port_0087/`), `a1_bench --fast` 1116 count fields identical; Q-d enumeration: 264 000 cases, at most 16 922 samples against 20 000; the `static_assert`s fail with the expected text for a wrong constant; mutation spot check: all five removed checks fail their tests; 7 builds 0 failed (vext 326 / scalar 326 / neon 328 / timing 331 tests), slow sweeps PASS; Pi: no measurable cost (`analysis/results/pointers_pi_0087/report.md`). Loop run: 8 seeds, gain of scan 10 / 1024 median +8.2 kbit/s on the 0086 rows, -1.0 kbit/s at 1 MB (`analysis/results/loop_0087/README.md`). Accounting: header counted twice (36.75 ms) in `hwprofile` / `linkrate`, `run_exchange` matches the loop to 0.9 ms (5 cases, `tests/test_exchange_accounting_0087.py`). HAT group 4 PASS: `tests/test_hat_pa.py` (every forbidden transition refused), J2 = -0.34 dBm + 1.000 x dBFS (residual 0.04 dB, repeat 0.1 dB), nothing above the computed limits, TX quiet at the end of every script; findings: LO leakage -2.8 dBm, TX -> RX isolation about 60 dB.


## Task 0088: one exchange definition, loop goodput, SX1255 TX LO calibration (2026-12-07; done 2026-12-08)
The five reference cases of the accounting report equal `run_exchange` through the loop to 1e-6 s for every `hwprofile` preset (a double count fails the test); `airtime.burst_s` equals the C++ burst for 11 modes x 3 rates (`finding_airtime_model_differs` 0); every superseded figure carries the marker and has a row in `docs/goodput-figures-status.md`; the published loop table reproducible from one command with the decomposition shares adding up to the measured exchange; the 1 MB fading rows with a time-varying channel (seeds, sign stated). Calibration: the chip's RF loopback with VBAT3 on (table of RX baseband level of the TX LO leakage vs TX gain), the calibration registers listed with page references, the FSU calibration (residual leakage in dBm and dBc, repeatability over power-ups and temperature), the dependency on TX gain and frequency, and the product tool within a stated tolerance of the FSU result; every script ends with the chip's TX bits off, GPIO22 low and both lines released. **Result 2026-12-08: PASS (with open decisions).** Definition test 15 / 15 for every preset, `finding_airtime_model_differs` 0, full pytest 2250 passed (the index test after regeneration), vectors unchanged; figures regenerated and marked (`analysis/results/accounting_fix_0088/report_A.md`, `docs/goodput-figures-status.md`); published loop table 480 / 480 arrived, decomposition residual 0 (`analysis/results/accounting_fix_0088/report.md`); time-varying run: scan 10 / 1024 negative at 1 MB in 128 / 128 pairs, fading rows 5.6-14.8 kbit/s at 1 MB, static check equal to per attempt (`analysis/results/loop_varying_0088/`). Calibration (`analysis/results/hat_txcal_0088/report.md`): loopback works with VBAT3 on and MODE 0x0F; residual median -37.5 dBm (lowest gain) / -39.8 dBm (tx_dac_gain 3) against -3.1 uncorrected, repeatable over a power-cycle and 48.7 degC; correction scales as 10^(-gain/20); product tool +6.9 dB against the FSU at the lowest gain (outside the proposed 6 dB, inside the FSU scatter: the tolerance is the owner's decision), -1.0 dB at dac 3; every script ended with TX bits off, row 1, both lines released.

## Standing rule: the `slow` C++ sweeps (owner, 2026-12-08)
The `slow`-tagged sweeps of the C++ module (`LayoutSweep`, `HeaderSweep`; task 0086) run **before every change of `cpp/src/rx/` or `cpp/src/frame/`
and before a release**, on the sim-box when long (`docs/sim-box-procedure.md`); the default test actions skip them. Command (question 2 of
`docs/cpp-port/review-package-0086.md`, section 2.3; also in `cpp/README.md`): after `python3 cpp/build.py release`,
`cpp/build/native-release-vext/bin/modem_tests --suite LayoutSweep --suite HeaderSweep --only slow --data-cases=3000` (the ASan + UBSan run: the
same with `native-asan-vext`, about 40 minutes). Pass: 0 failed.

## Task 0089: refactor round 3, LO effect, scan knobs, tracking, HAT group 5 (2026-12-08; done 2026-12-09)
Bit-identity of every decoded result after the status split (vectors, 597 TX burst hashes, 144-exchange hash, differential checker 3000 + 300 with the status mapping stated); one test per new `DemodStatus` value; `forward.h` completeness scan shown to fail for a missing entry, a wrong kind and a stray forward declaration; `NullableOwnPtr` without `->` (abort tests of the removed assert gone); the spike's I2S tools rebuilt and one board loop capture equal to the previous build's. LO-effect simulation: penalty in dB per mode against the LO level (-50 .. -15 dBc, three phase angles). Scan-knob factorial and tracking study reproducible from one command each. Group 5: RX / TX chip delays over at least 100 starts with the spread, detectors 1 and 2, the profile-field list against the H3-era assumption, the loop table with the measured delay; limits at J1 (-30 dBm) predicted before every burst; every script ends with the chip's TX bits off, GPIO22 low and both lines released. **Result 2026-12-09: PASS.** A: 597 burst hashes byte-identical, differential checker 3000 + 300 every count equal to 0087 (status mapping in package 0089 section 3), slow sweeps PASS in release, 7 build families 0 failed (vext 323 / 0 / 2, scalar 323, release 312 / 0 / 13, TSan 0 warnings, timing 328, armhf / AArch64 314 / 0 / 13), the `forward.h` scan fails for each seeded error (8 tests), Pi `demod_bench` +0.01 % (`analysis/results/demod_port_0089/pi_check.md`); the board I2S tools equal (`hat_txcal_0089/a2_board_check.md`). B.1: penalty per mode, level and phase (`lo_effect_0089/summary.md`, N = 35 dB); B.3 / B.4 reproducible from one command each (`knobs_0089`, `tracking_0089`). Group 5: 100 / 100 starts each path, delay 4.59 samples (std 0.44), detectors 100 / 100, the profile-field list, the loop table with the measured delay (`loop_0089_g5`); the highest J1 prediction -32.9 dBm; every script ended with the end state verified. The absolute LO target check tested on the simulated chip (`tests/test_hat_txcal.py`).

## Task 0090: group 6, FSU checks, scan 10 / 4096, V3b specification (2026-12-09; done 2026-12-10)
Group 6a: every ladder mode through J2 -> 40 dB -> J1 with the stored correction at the working point, PER over at least 200 bursts and the SINR / EVM per mode, paired corrected / uncorrected / lowest gain, decoded by the Python and the C++ receiver; FSU: the residual LO line at (3, 4) as the linear-power mean of 5-10 sweeps against N = 35 dB, the AM/AM curve and compression point with the limit written before the first step, ACPR at +-25 / 40 / 50 / 75 / 100 kHz, the image, harmonics at 860 / 1290 MHz; the Lime at J1: decimator droop and alias rejection; every script ends with the chip's TX bits off, GPIO22 low and both lines released. Scan 10 ms / 4096 without the hand-over margin: decode bit-identical (vectors, 597 hashes, 144-exchange hash, differential checker 3000 + 300), the RX core thread's CPU fraction on the Pi at scan 100 ms and 10 ms, loop rows before / after. V3b in the Python receiver: the study's SINR gain reproduced, static channels unchanged within 1 dB, the ladder thresholds unmoved, vectors for the C++ port checked by a second implementation path. **Result 2026-12-10: PASS with two findings.**
- **Group 6a:** PER 0 in all 11 modes at (3, 4) with the correction, 400 bursts per mode, both receivers; the paired uncorrected and lowest-gain conditions are measured; 1 h unattended, 19 800 bursts, 0 lost.
- **FSU at J2:** LO 47.7 dB below the mean (N = 35 met, margin +12.7 dB); AM/AM linear to +17.06 dBm, no P1dB; ACPR, harmonics and spurs measured, at the floor (bounds); +-75 / +-100 kHz not measured.
- **Lime at J1:** droop -0.88 dB at +-17 kHz, aliases at least 42.7 dB down.
- **Limits:** written before every step; every script ended with the end state verified.
- **Scan 10 / 4096:** decode bit-identical in single-thread mode (597 hashes, differential checker 3000 + 300, loop arrival flags).
  - **Finding:** the Pi check in the worker layout failed: the hand-over point was short by the 1e-4 clock allowance. Fixed (`burst_read_end`).
  - After the fix: ASan 323 / 0 / 2. Pi A1 PASS at scan 100 and 10, RX core thread at most 0.316 per second.
- **V3b in Python:** (a)-(d) pass; the vectors are checked against the study's code path.
- **Finding:** one playback underrun of `i2s_duplex` with the receiver load on core 2 (open).

## Task 0091: LO into the RX, test time, harness fix, V3b in C++, 1 h run (2026-12-11; done)
L: RX stream DC line, noise floor and the weak-signal threshold (QPSK 1/2 and 64-QAM 5/6, 1 dB steps, at least 200 bursts per point) with the chip TX off, enabled-idle uncorrected and corrected, at (3, 4) and other gains; the board path alone with J1 and J2 terminated. T: stamp logic test (clean / dirty / other tree), `--durations` profile, parallel run with an identical result set. H: a synthetic split-burst test at 1024-sample blocks (one ACK, no retry) and a genuinely failed burst still failing. V: the C++ V3b against `v3b.json`, bit-identity of everything else (vectors, 597 TX hashes, differential checker), slow sweeps before and after, Pi load against A1 0.95, a test pinning the hand-over read end. U: 1 h `i2s_duplex` with mlock, the load printed (command line, CPU per core, decode fraction, occupancy), underruns counted per hour.

**Result (2026-12-11):**
- L: TX enabled and idle raises the threshold by +16 dB (board path); with the driver off, 0 dB. No DC removal in either receiver (finding).
- T: stamp tests pass; profile 4065 s; parallel run not possible (`pytest-xdist` not installed).
- H: the split-burst and failed-burst tests pass (`tests/test_iqloop_find_0091.py`); tables re-made, and the published table is now at scan 10 / 4096.
- V: C++ V3b against `v3b.json` passes; everything else bit-identical; `payload_read_end` pinned; loop +20.71 kbit/s on the acceptance rows.
- U: 2 h, 1 xrun per hour, mlock 1408 / 1408, 11263 / 11264 bursts.
- Reports: `analysis/results/update79_0091/report.md` and the part reports named there.

## Task 0092: DC removal, block 1024, test time, memlock, calibration notes (2026-12-13; done)
A: weak bursts at the threshold with the product's DC line (-54.6 dBFS, and -50.7 with wander) in both receivers, penalty against the DC-free case at 10 % PER (QPSK 1/2, 64-QAM 5/6; target below 0.1 dB); a DC-free stream changes no decode outcome (vectors, 597 TX hashes, differential checker 3000 + 300); published loop rows not lower beyond the seed scatter; `a1_bench` worker mode under ASan on the PC and the Pi check; slow sweeps before and after. B: the table and the Pi check at 1024. M: armhf and AArch64 neon cross-tests with counts per suite. T: identical collection and pass counts, planted faults caught by the shared sanitizer build, the xdist result set identical to the serial run. H: the weak sweep with the real DC removal (QPSK 1/2 and 64-QAM 5/6, at least 200 bursts per point), the continuous 1 h duplex start, the FSU reading at J2 with the driver off.

**Result (2026-12-13):**
- A: static line < 0.05 dB in both receivers; the measured Ct line 0.20 / 0.15 dB (above the 0.1 target); C not covered; DC-free: vectors 16 / 16, 597 hashes identical, checker 3000 + 300 identical counts; loop rows unchanged (58 / 60 identical); worker-mode ASan pass; Pi +0.0016; slow sweeps identical.
- B: Pi A1 0.253 at 1024, 1098 / 1098; hand-over 7.40 ms (presets updated); published table at 10 / 1024 (auto +0.8 .. +2.2 kbit/s; fixed 1 kB AWGN / ALPINE 30 -0.78).
- M: armhf / AArch64 equal at update 79 (323 / 0 / 13, 2 508 803 checks); the 0090 difference was one failing test.
- T: identical collection and counts, planted faults caught, compile plan identical; -135 s; xdist on the box: same result set except a 2 s budget test.
- H: QPSK 1/2 -116.2 dBm, 64-QAM 5/6 -100.2 dBm at J1, NF 9.9-10.1 dB; 1 h continuous start: 2 playback xruns, mlock held, 120 / 120; J2 driver-off line -74 dBm, stand-by floor-limited (at least 7 dB below -57 dBm).
- Report: `analysis/results/update80_0092/report.md`.

## Task 0093: the address with the SSID, guides 3.7 / 3.5, `BurstTransceiver` design, ACK decision (2026-12-15; done)
A: pure functions (canonical address, hash, `ack_for`, ownership, keys); a three-station exchange (OE3TEC-1 / -2 / -3: acknowledged and delivered only by the addressed station, ACK addressed to the full sender call, three rate books, probe answered by one, broadcast by nobody), or the two-station same-base case plus a filter test if the emulator cannot host three; 597 TX hashes identical for stations without SSID; slow sweeps before and after `frame/`; worker-mode `a1_bench` under ASan; Pi check. D: C++ decision against `RxAssembly.ack_wanted` and rules 1-5, whole exchanges against `run_exchange`, ACK samples bit-identical. E: tolerance 0 rows, checker, sweeps, published rows in kbit/s.
- Result: three-station test on the emulator (19 tests); no-SSID bytes identical (Python digest, 597 C++ TX hashes); slow sweeps 23701 checks before / after; worker-mode `a1_bench` ASan clean; Pi A1 0.2540; D: 261 ACK headers byte-identical, 247 / 251 exchange answers equal `run_exchange` (4 intended); E: Ct 0.10 / < 0.05 dB, published rows unchanged.
- Report: `analysis/results/update81_0093/report.md`.

## Task 0094: the product profile, the ACK margin, the per-burst late-ACK bound, CONNECT_REQ, the SSID in every specification (2026-12-16; done)
A: the image's `MODEM_HW_PROFILE` equals the product preset named in `docs/hardware/hw-profiles.md` (test), every preset is in the guide (test); published rows re-made with `pi4_hat150` where an earlier table used `pi4_batch_neon`. B: full published table with margin 10 and 12.5 ms in one run, per row in kbit/s. C: the C++ late bound equals Python `ack_timeout_for` over the decode-fit grid; no cell counted late at the receiver's own decode-ready time; vectors regenerated; ASan / UBSan. D: connect vectors and session tests with the 2-byte item; the ARDOP profile tests and the Pat run unchanged. E: public spec v1.1 with vectors equal to the repository's; the sweep table. F: `ack_for_burst` statuses on non-ASCII source and 17 codewords; one `MAX_LOCAL_CALLS`.
- Result: image / guide / `verify.sh` pinned to `PRODUCT_PRESET` by a test; margin table 10 vs 12.5 ms on the box (no losing row); C++ late bound within one sample of `ack_timeout_for` on 396 rows, 0 of 165 late; CONNECT_REQ vectors replaced, Pat run unchanged; public spec vectors checked against the code.
- Report: `analysis/results/update82_0094/report.md`.

## Task 0095: foundations for the layer: guides 3.8 / 3.6, base types, `Callsign`, closed integer types, `TRY`; the profile on the Pi (2026-12-18; done)
A: the cause of `pi4_batch_neon` on the Pi found, `tests/test_hw_profiles_0094.py` widened (every profile default in code and scripts is `PRODUCT_PRESET` or an explicit test choice), `verify.sh` prints the profile the running tool will use. B: Python refuses payload mode 11-14 and length <= 4 like C++ (shared exchange vectors). D: `SeqlockCell` single-thread tests and a two-thread stress test under the `tsan` build, a planted torn read caught; closed types: arithmetic, ordering, mixing does not compile, clock conversion round trip at 150 and 192 kS/s. E / F: 597 TX hashes, frame, exchange and decode vectors identical; slow sweeps before and after; `BurstQueue` tests unchanged in `transceiver/`. G: `release_error()` / `TRY` tests with aborts. Worker-mode `a1_bench` under ASan, cross builds under qemu (armhf, AArch64), Pi A1 against 0.2545.
- Result: A cause found (stale board copy of the tree, the file read by nothing), fixed and applied (tree id matched, `verify.sh` pi4_hat150 from the file); profile-default scan test with exceptions; B 7 vector cases on both sides, no published row affected; D TSan stress clean, torn read caught 3 / 3; E / F / G 597 TX and ACK hashes identical, slow sweeps identical, loop rows identical seed by seed (480), `a1_bench` ASan 18 / 18, armhf and AArch64 372 / 0, Pi A1 0.2545.
- Report: `analysis/results/update83_0095/report.md`.

## Task 0096: the `BurstTransceiver` skeleton in step mode, step 1 end to end (2026-12-19; done)
D: the published loop table on the layer identical seed by seed to 0095 (480 transfers), ACK hash unchanged, the note's two tests and the three-station case through the layer. C: a test fills the critical ring (counted, `EVENTS_LOST` at the head of the next poll). E: slow sweeps before / after, decode vectors, 597 TX hashes, worker-mode `a1_bench` under ASan + UBSan, TSan two-thread tests of `SeqlockCell<Settings>` and the rings, qemu armhf / AArch64, Pi A1 against 0.2545. F: a planted oversized test allocation fails cleanly under the memory limit; the sim-box check finds a planted untracked file.

- Result: D acceptance table identical (`--phantom-acks`, 480 transfers, every field); the strict default shows 3 row medians up, no reduction; `tests/test_layer_0096.py` (value errors, step 1 end to end, three stations, ring over-fill, decision vs `RxAssembly.ack_wanted`); ASan + UBSan, TSan, qemu armhf / AArch64, slow sweeps, Pi A1 0.2553. Open: memory per object 166 MiB vs 128 MiB. Report: `analysis/results/update84_0096/report.md`.

## Task 0097: worker mode on the Pi, ALSA, front end, service unit, step 2 (2026-12-19; done 2026-12-20)
C: step and worker mode give the same burst results and ACK decisions on one input file; TSan and ASan on worker mode; 10 min PC soak. D: `ExchangeSender` against `TxExchange` / `run_exchange` on shared vectors; the switching order and times from the recording back end; the loop with both sides in C++ identical seed by seed to the strict published table. E: SPI write blocking and lateness over at least 10^5 writes in product configuration (distribution, 99.99 %, worst) against a criterion stated before the run; first TX of the layer after the owner's go. F: unit file and memlock checked by `verify.sh`; whole-process memory measured. G: worker mode RX-only on the Pi 10 min, xruns 0; 1 h duplex run with the product load (may slip). Slow sweeps (RX stage blanking), qemu, Pi A1 against 0.2553.

Result (2026-12-20): see `analysis/results/update85_0097/report.md`. SPI timing criterion met (max 124.5 us / 100 000 writes), first TX of the layer decoded in modes 0, 4, 8, 10, 10 min ALSA RX run with 0 xruns, TSan / ASan / qemu clean, Pi A1 0.255. G.4 (1 h duplex run) slips to update 86.

## Task 0098: step 2 on hardware (2026-12-20; done)
B: an ACK before the TX read position is moved late and counted, never dropped (step mode with forced lead, worker mode FILE). C: 1 h worker-mode runs on the Pi with the product load at playback buffers of 12, 8, 4 periods (criterion: xruns per hour not above 2, A1 below 0.95), full exchanges through the cable if the board can answer itself; the published table re-made with `tx_output_latency`. E: the product process (Python + `modem_native`) on the Pi, VmLck / RSS under 512 MiB. F: the loop with feeds split at TX events and noise per absolute sample; Python path identical seed by seed; C++ sender against it. G: equal mean level per mode within 0.1 dB on built bursts; modes 0 / 4 / 8 / 10 decoded on the board, 0 clipped.

Result (2026-12-20): see `analysis/results/update86_0098/report.md`. 1 h runs 12 / 8 / 4 periods: 0 xruns; 4 periods chosen; `tx_output_latency_s` 5.0 ms; published table re-made (median row -0.65 %); Pi A1 0.255; TSan (16 worker suites x 3, 0 warnings), ASan full 633 passed; product process VmLck 191 MiB (file back end, the Pi lacks ALSA headers and scipy); G: the mean level is equal within 0.4 dB in the test (the builder's modes differ by 0.35 dB), 0.18 dB on the board.
