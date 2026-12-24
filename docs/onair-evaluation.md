# Evaluation of the on-air tests (plan, definitions, expectations)

Purpose: decide in advance what is measured, how it is evaluated and what the results change, so that every on-air run produces comparable numbers. Companion of `docs/onair-test-procedure.md`. Everything marked (estimate) is a prediction to be compared with the measurements.

## 1. What each run type delivers
| Run | Waveform / tool | Delivers |
|---|---|---|
| Phase 0 conducted | sounder v0 and frame v1 into the HackRF and the RTL-SDR through at least 50 dB | receiver chain check, absolute level calibration of both receivers (tasks 0014, 0016) |
| Phase 1a/1b short range | sounder v0, then frame v1 bursts | chain verification, antenna and cable losses, first fading/delay numbers outdoors |
| Phase 2 valley sites (stationary) | sounder v0 (2-3 min per run), frame v1 modes when the SNR allows | channel statistics per site, PER per mode, input for the design targets |
| Phase 3 mobile | as phase 2 with GPS log | Doppler and fading versus speed |

## 2. Per run (sounder v0, `analysis.analyze`, existing outputs)
From `frames.csv` / `summary.json`: mean SNR (Es/N0 of the 28.3 k QPSK signal) and its distribution; equalizer SINR `sinr_eq15_db` and single-tap SINR; run-level RMS delay spread (fit to the averaged channel, 34 kHz resolution); fading statistics (CDF of the channel power, level crossing rate, average fade duration at -10 / -20 / -30 dB); Doppler spectrum and RMS Doppler spread; carrier offset and drift. Additional evaluations:
- **Rician K-factor** of the main tap from the amplitude distribution (moment method); Rayleigh fading means K close to 0 (stationary valley sites are expected between K = 0 and about 10 dB).
- **Level crossing rate and fade duration against theory**: with the measured Doppler spread compare LCR and AFD with the Rayleigh formulas (as used for the 3 ms / 20 dB statement in the design study).
- **Absolute received power and path loss** (needs the receiver calibration of task 0014 and the site card): P_rx = calibrated level; path loss = P_tx at the antenna port + G_tx + G_rx - cable losses - P_rx, compared with free space at the measured distance; excess loss is the obstruction loss of the site.
- **Trace-driven prediction** (`sim/trace_rc.py RUN_DIR`): the measured channel gain trace (complex main tap, band-limited interpolation to 1 kHz; validated on synthetic Rayleigh traces: 34.8 / 33.8 kbps against 35.3 / 34.8 kbps from the Jakes simulation at 100 and 36 km/h; on the emulator recordings with known gain see docs/test-plan.md, task 0014 part 2: amplitude from the received power, coherent main-tap phase, noise-floor mean SNR; goodput within 10 % of the hardware loop for 512 B bursts, optimistic by up to 40 % for 2048 B bursts at fd 13.4 Hz) is fed into the rate-control model: share of time each mode of the ladder is usable at each symbol rate, and predicted goodput of the OLLA controller, the genie and the base mode for several burst sizes at the measured SNR (`--tx-pep-offset` shows what a different TX power would give). Limits: frame rate about 50 per second, so Doppler above about 25 Hz is not resolved; missing frames are bridged by interpolation (deep fades under-represented, the number of bridged frames is reported); noise assumed constant.

## 3. Per run (frame v1, `analysis.rx_v1`)
Header decode rate, PER per mode and per codeword index, ACK bitmap statistics, SINR per codeword. Compare with the prediction made from the SINR trace of the sounder run of the same site and the AWGN/fading curves (`sim/fec_*.json`, `sim/fading_*.json`): measured PER should lie within 20 % (or 1.5 dB in threshold) of the prediction; larger deviations are findings (receiver tracking, interference, impulsive noise).

## 4. Site card (one row per run, `docs/onair-site-card.csv`)
Site name, run id, UTC start, latitude/longitude, distance and bearing to the transmitter, LOS / NLOS, receive antenna type and height, cable, weather, TX antenna and height, TX gain and operating point, listen result, recorder settings (device, gain elements, rate; the columns `recorder_device` and `recorder_gain` describe the receiver's recorder, e.g. `rtlsdr` and `TUNER=49.6`), notes. The report links each row to its run directory.

## 5. Expected values (free space, antennas 0 dBi, average power; estimates)
### Receivers (measured; thermal noise in 34 kHz -128.7 dBm)
| Receiver and setting | Noise in 34 kHz | Noise figure | Clip input | Linear range | Source |
|---|---|---|---|---|---|
| HackRF clone, LNA 40 / VGA 20, AMP off, 1 MS/s device rate (task 0014; the AMP had no effect then) | -101.8 dBm | about 27 dB | above -58 dBm (not reached) | 43.5 dB | task 0014 part 1 |
| **HackRF clone, AMP on, LNA 40 / VGA 20, 2 MS/s** (recommended field setting) | -114.3 dBm | 14.3 dB | -57.2 dBm | 57.1 dB | task 0020 |
| HackRF clone, AMP on, LNA 40 / VGA 30, 2 MS/s | -114.8 dBm | 13.8 dB | -69.3 dBm | 45.5 dB | task 0020 |
| HackRF clone, AMP on, LNA 32 / VGA 30 / VGA 20, 2 MS/s | -114.2 / -111.1 dBm | 14.5 / 17.6 dB | -61.8 / -49.0 dBm | 52.3 / 62.1 dB | task 0020 |
| HackRF clone, AMP on, LNA 24 / VGA 30 (SDRangel's "LNA 30" is set as 24: 8 dB steps), 2 MS/s | -111.7 dBm | 17.0 dB | -53.5 dBm | 58.2 dB | task 0020 |
| HackRF clone, AMP on, LNA 16 / VGA 20, 2 MS/s (short range) | -97.9 dBm | 30.8 dB | above -45.6 dBm (not reached) | 52.4 dB | task 0020 |
| RTL-SDR, tuner 49.6 (highest gain, weak signals, listen-before-talk) | -116.5 dBm | 12.2 dB | -66.3 dBm | 46.5 dB | task 0016 part 1 |
| RTL-SDR, tuner 38.6 | -115.2 dBm | 13.5 dB | -66.3 dBm | 45.2 dB | task 0016 |
| RTL-SDR, tuner 28 | -106.0 dBm | 22.7 dB | -54.1 dBm | 48.1 dB | task 0016 |
| RTL-SDR, tuner 19.7 / 14.4 / 8.7 (short range) | -98.0 / -92.4 / -89.0 dBm | 30.7 / 36.3 / 39.7 dB | none up to -54 dBm | 43.8 / 38.3 / 34.8 dB | task 0016 |

RTL-SDR (R820T, 8-bit ADC, 250 kS/s, 144.925 MHz; `analysis/rx_calibration_rtlsdr.json`): the noise in dBFS hardly changes between tuner 19.7 and 49.6 (-54.4 to -53.2 dBFS), so the floor is set after the tuner (checked with the Lime isolated: same floor, i.e. the dongle's own noise); above 38.6 more gain brings little. Tuner 0 has no usable range. Calibration uncertainty 0.4 dB (Lime level reproducibility and fit residual; the FSU absolute level is not included), the absolute levels of phase 0 deviated by 0.9-1.2 dB from the expectation: the reference is the Lime level, not an FSU reading at that moment (an FSU reading at the time of the calibration would remove this limit). Frequency: about +30 ppm (+30.2 against the Lime, +29.2 against the FSU), drift span 1.7 ppm over 30 minutes after a cold start, warm up 20 minutes. HackRF: TCXO, -0.2 to -0.3 ppm. HackRF rows of task 0020: CW against the Lime operating-point table minus a nominal 49.3 dB chain, absolute level +-1.5 dB (the FSU-anchored task 0014 entry gives 3 dB lower input for the same reading, cause not measurable without the FSU at the chain end; with that anchor the HackRF NF would be about 3 dB better). VGA 40 is not usable (the DC offset alone peaks at -8 to -13 dBFS, the 8-bit ADC clips at -90 to -97 dBm). Below 2 MS/s device rate the noise is 3-5 dB higher (aliasing); the recorder now uses at least 2 MS/s for the HackRF.

### Expected SNR and ranges
External noise comes on top of the receiver noise: the listen run gives the site noise. Free-space path loss at 144.88 MHz: 25.2 dB at 3 m, 45.2 dB at 30 m, 55.7 dB at 100 m, 75.7 dB at 1 km, 85.2 dB at 3 km, 95.7 dB at 10 km. SNR in 34 kHz = RX power + 128.7 dBm - noise figure.

| Distance | RX power at -10 dBm TX | SNR HackRF (NF 27 dB, measured) | SNR RTL-SDR (NF 12 dB, measured; earlier assumption NF 5 dB: +7 dB) | (NF 10 dB, assumed earlier) | (NF 20 dB) |
|---|---|---|---|---|---|
| 3 m | -35 dBm | 66.5 dB | 81.5 dB | 83 dB | 73 dB |
| 30 m | -55 dBm | 46.5 dB | 61.5 dB | 63 dB | 53 dB |
| 100 m | -66 dBm | 36 dB | 51 dB | 53 dB | 43 dB |
| 1 km | -86 dBm | 16 dB | 31 dB | 33 dB | 23 dB |
| 3 km | -95 dBm | 6.5 dB | 21.5 dB | 23 dB | 13 dB |
| 10 km | -106 dBm | -4 dB | 11 dB | 13 dB | 3 dB |

At short range the SNR is far above what the chain can use: the Lime's own EVM and the 8-bit ADC cap the SINR at about 40 dB, so use low TX power (-20 dBm) and low receiver gain, and do not read a high SINR as a better channel. Free-space range upper bounds for the design SNR of a mode plus a fade margin of 10 dB (quasi-static Rayleigh; 5 dB for a strong line of sight is a factor 1.78 more); km:

| Mode (average-power SNR in 34 kHz, design) | HackRF -10 / 0 dBm | RTL-SDR (NF 12 dB) -10 / 0 dBm | RTL-SDR with the superseded NF 5 dB -10 / 0 dBm |
|---|---|---|---|
| QPSK 1/2 at 7.075 k, base (-2.2 dB) | 2.6 / 8.2 | 14.5 / 45.9 | 32.5 / 102.7 |
| QPSK 1/2 at 28.3 k (3.8 dB) | 1.3 / 4.1 | 7.3 / 23.0 | 16.3 / 51.5 |
| 16-QAM 1/2 at 28.3 k (9.8 dB) | 0.65 / 2.1 | 3.6 / 11.5 | 8.2 / 25.8 |
| 16-QAM 3/4 at 28.3 k (12.9 dB) | 0.45 / 1.4 | 2.6 / 8.1 | 5.7 / 18.1 |
| 64-QAM 2/3 at 28.3 k (17.4 dB) | 0.27 / 0.85 | 1.5 / 4.8 | 3.4 / 10.8 |
| 64-QAM 5/6 at 28.3 k (20.0 dB) | 0.20 / 0.63 | 1.1 / 3.6 | 2.5 / 8.0 |

Computed as d = 10^((P_tx + 128.7 - NF - SNR_design - 10 dB - 75.7) / 20) km with 75.7 dB the free-space loss at 1 km; the NF 12 dB column is 0.45 times the former NF 5 dB values (7 dB worse). Real valley paths add 20-40 dB of obstruction loss (about a factor of 10 to 100 in distance) and external noise of 10-20 dB; so with -10 dBm only the nearest sites reach the upper modes and the farther non-line-of-sight sites may need 0 dBm for the base mode. These predictions are exactly what the first runs test.

### Delay spread floor from the transmitter side
On a cable through Homemade1 the analysis finds a run-level RMS delay spread of 1.6-2.1 us and a single-tap SINR of 25.8 dB against 33.8-35.7 dB equalized (RTL-SDR; HackRF phase 0: 25.7 / 34.9 dB, 1.6 us), while the loopback without the filter gives 30.4 / 40.8 dB and 0.0 us: the dispersion of the Homemade1 filter. The filter is in the antenna path too, so on-air delay spreads have a floor of about 1.6 us from the transmitter side. Do not interpret delay spreads below about 2 us as channel properties (ALPINE is 5.7 us, so this matters only for the quietest sites), and compare single-tap and equalized SINR with this offset in mind.

## 6. What the results change (decision rules)
- **Design targets (ADR 0005):** target RMS delay spread = 95th percentile over all sites and runs times 1.5-2; Doppler and fade depth likewise. If the measured delay spread exceeds STRESS (14 us) at any site, the equalizer span and the ladder are re-checked; if everything stays below ALPINE (5.7 us), the equalizer can stay short.
- **Receiver model validation:** trace-driven prediction against measured PER and against the closed-loop goodput of ADR 0016 within 20 %: if met, the simulations are trusted for design decisions; otherwise the deviation is investigated before any further modem work (task 0013 shows how).
- **Go for mobile tests:** stationary phase 2 finished at at least three sites, listen-before-talk and gating behaved, no interference reports, GPS logger available.
- **Report:** one Markdown report per campaign (table per site, plots, predictions against measurements, open findings), produced by the tool of task 0014 and committed (small files).
