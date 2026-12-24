# On-air campaign report

Generated 2026-10-18 19:37 UTC by `analysis.onair_report` (task 0014 part 3). Structure follows `docs/onair-evaluation.md`. 8 sounder run(s), 0 frame v1 run(s); site card rows: 8.

## 1. Runs and sites

| # | Site | Run | Kind | Run directory | Type |
|---|---|---|---|---|---|
| 1 | Bench loopback QPSK | loopback_qpsk | sounder | `loopback_sounder_qpsk_20261014T205308Z` | bench (no on-air) |
| 2 | Bench loopback 16QAM | loopback_16qam | sounder | `loopback_sounder_16qam_20261014T205330Z` | bench (no on-air) |
| 3 | Bench loopback 64QAM | loopback_64qam | sounder | `loopback_sounder_64qam_20261014T205352Z` | bench (no on-air) |
| 4 | Bench emulator snr20 fd 5 Hz | emu_snr20_fd5 | sounder | `snr20_fd5` | bench (no on-air) |
| 5 | Bench emulator snr20 fd 13.4 Hz | emu_snr20_fd13 | sounder | `snr20_fd13` | bench (no on-air) |
| 6 | Bench emulator snr30 fd 5 Hz | emu_snr30_fd5 | sounder | `snr30_fd5` | bench (no on-air) |
| 7 | Bench emulator snr30 fd 13.4 Hz | emu_snr30_fd13 | sounder | `snr30_fd13` | bench (no on-air) |
| 8 | Bench phase 0 HackRF (conducted) | phase0_hackrf | sounder | `phase0_hackrf_0014` | bench (no on-air) |

## 2. Sounder v0 runs, per site

| # | Site | Frames | SNR p5 / 50 / 95 (dB) | SINR eq15 med | SINR 1-tap med | Delay run (us) | Delay frame p50 / p95 (us) | K (dB) | Fade 1 % / 5 % (dB) | Doppler RMS (Hz) | fd (Hz) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Bench loopback QPSK | 500 | 45.3 / 46.0 / 46.4 | 40.8 | 30.4 | 0.00 | 0.00 / 0.00 | >40.0 | 0.0 / 0.0 | 0.07* | n/a |
| 2 | Bench loopback 16QAM | 500 | 45.7 / 46.3 / 46.8 | 41.6 | 30.4 | 0.15 | 0.00 / 0.26 | >40.0 | 0.0 / 0.0 | 0.07* | n/a |
| 3 | Bench loopback 64QAM | 500 | 45.8 / 46.2 / 46.6 | 41.4 | 29.7 | 0.18 | 0.00 / 1.34 | >40.0 | 0.0 / 0.0 | 0.06* | n/a |
| 4 | Bench emulator snr20 fd 5 Hz | 3005 | 8.5 / 18.2 / 24.4 | 17.3 | 17.7 | 0.00 | 7.84 / 42.04 | -2.6 | 15.0 / 10.0 | 3.58 | 5.06 |
| 5 | Bench emulator snr20 fd 13.4 Hz | 3004 | 7.3 / 16.3 / 22.8 | 12.8 | 13.2 | 0.37 | 10.47 / 100.93 | -2.1 | 13.5 / 9.1 | 9.28 | 13.13 |
| 6 | Bench emulator snr30 fd 5 Hz | 3004 | 14.4 / 24.8 / 31.8 | 22.0 | 22.0 | 0.11 | 5.90 / 43.10 | -3.7 | 15.8 / 10.0 | 3.56 | 5.04 |
| 7 | Bench emulator snr30 fd 13.4 Hz | 3004 | 10.5 / 20.8 / 28.7 | 14.7 | 14.8 | 0.19 | 9.88 / 97.76 | -1.5 | 12.9 / 8.7 | 9.33 | 13.19 |
| 8 | Bench phase 0 HackRF (conducted) | 1501 | 37.8 / 38.4 / 38.7 | 34.9 | 25.7 | 1.61 | 0.00 / 2.58 | 38.6 | 0.1 / 0.1 | 0.19 | 0.27 |

\* Doppler spread not physical: a static channel (K at the cap) or a white spectrum near frame rate / sqrt(12) = 14.4 Hz at 50 frames/s (too low SNR), no physical Doppler value; fd and the Rayleigh theory are then not given and the run is left out of the Doppler distribution.

SNR = Es/N0 of the 28.3 ksym/s QPSK sounder; SINR from `analysis.analyze` (15-tap T/2 equalizer and single tap). Delay run = frequency-correlation fit of the run (resolves compact profiles below the 29 us resolution of 34 kHz), per frame values are coarse. K = Rician K-factor of the main tap, moment method (`analysis/fading_stats.py`); `>` marks the cap at 40 dB (static channel). Fade depth = depth below the median power exceeded 1 % / 5 % of the time. fd = sqrt(2) x RMS Doppler spread (Jakes).

### Fading: level crossing rate and average fade duration against Rayleigh theory

Thresholds relative to the mean (RMS) power, which is the convention of the Rayleigh formulas (`analysis.metrics.fading` uses the median; the Rayleigh median is 1.6 dB below the mean). Empirical values from the main-tap power, band-limited interpolated to 1 kHz when the complex tap is available. Theory at fd = sqrt(2) x measured RMS Doppler spread.

| # | Threshold (dB) | Time below meas. / Rayleigh | LCR meas. / theory (1/s) | AFD meas. / theory (ms) |
|---|---|---|---|---|
| 1 | -10 | 0.06 % / 9.52 % | 0.100 / n/a | 6.0 / n/a |
| 1 | -20 | 0.02 % / 1.00 % | 0.100 / n/a | 2.0 / n/a |
| 1 | -30 | 0.00 % / 0.10 % | 0.000 / n/a | n/a / n/a |
| 2 | -10 | 0.06 % / 9.52 % | 0.100 / n/a | 6.0 / n/a |
| 2 | -20 | 0.02 % / 1.00 % | 0.100 / n/a | 2.0 / n/a |
| 2 | -30 | 0.00 % / 0.10 % | 0.000 / n/a | n/a / n/a |
| 3 | -10 | 0.06 % / 9.52 % | 0.100 / n/a | 6.0 / n/a |
| 3 | -20 | 0.02 % / 1.00 % | 0.100 / n/a | 2.0 / n/a |
| 3 | -30 | 0.00 % / 0.10 % | 0.000 / n/a | n/a / n/a |
| 4 | -10 | 7.47 % / 9.52 % | 3.084 / 3.628 | 24.2 / 26.2 |
| 4 | -20 | 0.30 % / 1.00 % | 0.383 / 1.255 | 7.9 / 7.9 |
| 4 | -30 | 0.01 % / 0.10 % | 0.067 / 0.401 | 1.7 / 2.5 |
| 5 | -10 | 6.03 % / 9.52 % | 4.852 / 9.417 | 12.4 / 10.1 |
| 5 | -20 | 0.29 % / 1.00 % | 0.634 / 3.258 | 4.6 / 3.1 |
| 5 | -30 | 0.02 % / 0.10 % | 0.133 / 1.040 | 1.9 / 1.0 |
| 6 | -10 | 7.32 % / 9.52 % | 2.835 / 3.613 | 25.8 / 26.3 |
| 6 | -20 | 0.32 % / 1.00 % | 0.384 / 1.250 | 8.5 / 8.0 |
| 6 | -30 | 0.02 % / 0.10 % | 0.067 / 0.399 | 2.5 / 2.5 |
| 7 | -10 | 5.43 % / 9.52 % | 4.485 / 9.461 | 12.1 / 10.1 |
| 7 | -20 | 0.22 % / 1.00 % | 0.434 / 3.273 | 5.1 / 3.0 |
| 7 | -30 | 0.00 % / 0.10 % | 0.033 / 1.045 | 1.0 / 1.0 |
| 8 | -10 | 0.02 % / 9.52 % | 0.033 / 0.196 | 6.0 / 485.0 |
| 8 | -20 | 0.01 % / 1.00 % | 0.033 / 0.068 | 2.0 / 146.6 |
| 8 | -30 | 0.00 % / 0.10 % | 0.000 / 0.022 | n/a / 46.1 |

Theory is meaningful for a Rayleigh-like channel (K close to 0) with a Doppler spectrum of Jakes shape; a static or strongly Rician channel has fewer crossings than the Rayleigh formula. Frame rate about 50 per second: Doppler above about 25 Hz is not resolved. The per-frame estimate averages over 20 ms, so above fd x T_frame of about 0.15 (fd above about 8 Hz) fades deeper than about -15 dB come out shallow and the LCR at -20 / -30 dB is several times below theory (task 0014 part 2: emulator at 13.4 Hz).

### Doppler, offsets

| # | Doppler RMS (Hz) | Frame rate (Hz) | CFO mean / std (Hz) | CFO drift (Hz/s) | SFO (ppm) |
|---|---|---|---|---|---|
| 1 | 0.07 | 50.1 | 0.07 / 0.08 | -0.004 | 0.00 |
| 2 | 0.07 | 50.1 | 0.08 / 0.06 | -0.002 | -0.00 |
| 3 | 0.06 | 50.1 | 0.06 / 0.05 | -0.002 | 0.00 |
| 4 | 3.58 | 50.1 | 0.04 / 6.85 | -0.021 | -0.00 |
| 5 | 9.28 | 50.1 | -0.24 / 13.93 | 0.017 | 0.00 |
| 6 | 3.56 | 50.1 | 0.15 / 5.81 | 0.003 | -0.00 |
| 7 | 9.33 | 50.1 | 0.05 / 12.36 | 0.026 | -0.00 |
| 8 | 0.19 | 50.1 | -115.00 / 0.69 | -0.067 | 0.78 |

### Absolute received power and path loss

| # | Site | Distance (m) | P_tx antenna port (dBm) | P_rx (dBm) | Path loss (dB) | Free space (dB) | Excess loss (dB) | Calibration uncertainty (dB) |
|---|---|---|---|---|---|---|---|---|
| 8 | Bench phase 0 HackRF (conducted) | n/a | n/a | -58.1 | n/a | n/a | n/a | 0.3 |

Path loss = P_tx + G_tx - RX cable loss - P_rx (RX antenna gain taken as 0 dBi); excess loss = path loss - free space (obstruction loss of the site).

- Run 1: absolute power omitted: no receiver calibration for this run (file missing, another receiver, or the run's gain setting is not calibrated).
- Run 2: absolute power omitted: no receiver calibration for this run (file missing, another receiver, or the run's gain setting is not calibrated).
- Run 3: absolute power omitted: no receiver calibration for this run (file missing, another receiver, or the run's gain setting is not calibrated).
- Run 4: absolute power omitted: no receiver calibration for this run (file missing, another receiver, or the run's gain setting is not calibrated).
- Run 5: absolute power omitted: no receiver calibration for this run (file missing, another receiver, or the run's gain setting is not calibrated).
- Run 6: absolute power omitted: no receiver calibration for this run (file missing, another receiver, or the run's gain setting is not calibrated).
- Run 7: absolute power omitted: no receiver calibration for this run (file missing, another receiver, or the run's gain setting is not calibrated).
- Run 8: path loss omitted: the site card lacks antenna_port_dbm or distance_to_tx_m.

### Trace-driven prediction (`sim/trace_rc.py` functions, `sim/ratecontrol.py` model)

| # | Mean Es/N0 (dB) | SNR 34 kHz avg (dB) | Trace (s) | Burst (B) | Base (kbps) | OLLA (kbps) | Genie (kbps) | OLLA cw PER |
|---|---|---|---|---|---|---|---|---|
| 1 | 47.2 | 46.4 | 10 | 2048 | 6.4 | 46.7 | 76.9 | 0.00 |
| 2 | 47.5 | 46.7 | 10 | 2048 | 6.4 | 46.7 | 76.9 | 0.00 |
| 3 | 47.4 | 46.6 | 10 | 2048 | 6.4 | 46.7 | 76.9 | 0.00 |
| 4 | 21.1 | 20.3 | 60 | 2048 | 6.4 | 38.9 | 48.2 | 0.11 |
| 5 | 20.8 | 20.0 | 60 | 2048 | 6.4 | 40.9 | 48.9 | 0.10 |
| 6 | 29.5 | 28.7 | 60 | 2048 | 6.4 | 57.2 | 67.7 | 0.10 |
| 7 | 30.4 | 29.6 | 60 | 2048 | 6.4 | 63.8 | 71.4 | 0.10 |
| 8 | 39.5 | 38.7 | 30 | 2048 | 6.4 | 70.0 | 76.9 | 0.00 |

Share of frames in which a mode meets Es/N0 >= PER10 threshold + 1 dB (PEP-limited), per symbol rate (28.3 / 14.15 / 7.08 k):

| Mode | Run 1 | Run 2 | Run 3 | Run 4 | Run 5 | Run 6 | Run 7 | Run 8 |
|---|---|---|---|---|---|---|---|---|
| QPSK 1/2 | 100 / 100 / 100 % | 100 / 100 / 100 % | 100 / 100 / 100 % | 97 / 99 / 99 % | 89 / 96 / 99 % | 99 / 100 / 100 % | 92 / 98 / 100 % | 100 / 100 / 100 % |
| QPSK 2/3 | 100 / 100 / 100 % | 100 / 100 / 100 % | 100 / 100 / 100 % | 96 / 98 / 99 % | 84 / 93 / 97 % | 98 / 99 / 100 % | 88 / 95 / 99 % | 100 / 100 / 100 % |
| QPSK 3/4 | 100 / 100 / 100 % | 100 / 100 / 100 % | 100 / 100 / 100 % | 95 / 98 / 99 % | 81 / 91 / 97 % | 97 / 99 / 100 % | 85 / 93 / 98 % | 100 / 100 / 100 % |
| QPSK 5/6 | 100 / 100 / 100 % | 100 / 100 / 100 % | 100 / 100 / 100 % | 93 / 97 / 99 % | 78 / 88 / 95 % | 96 / 98 / 100 % | 82 / 91 / 97 % | 100 / 100 / 100 % |
| 16QAM 1/2 | 100 / 100 / 100 % | 100 / 100 / 100 % | 100 / 100 / 100 % | 83 / 91 / 96 % | 57 / 73 / 85 % | 91 / 96 / 98 % | 66 / 78 / 89 % | 100 / 100 / 100 % |
| 16QAM 2/3 | 100 / 100 / 100 % | 100 / 100 / 100 % | 100 / 100 / 100 % | 75 / 86 / 93 % | 46 / 62 / 78 % | 87 / 93 / 96 % | 56 / 71 / 82 % | 100 / 100 / 100 % |
| 16QAM 3/4 | 100 / 100 / 100 % | 100 / 100 / 100 % | 100 / 100 / 100 % | 69 / 83 / 91 % | 39 / 57 / 73 % | 84 / 91 / 96 % | 50 / 65 / 78 % | 100 / 100 / 100 % |
| 16QAM 5/6 | 100 / 100 / 100 % | 100 / 100 / 100 % | 100 / 100 / 100 % | 60 / 78 / 88 % | 30 / 50 / 66 % | 80 / 89 / 94 % | 44 / 60 / 73 % | 100 / 100 / 100 % |
| 64QAM 2/3 | 100 / 100 / 100 % | 100 / 100 / 100 % | 100 / 100 / 100 % | 37 / 59 / 78 % | 12 / 30 / 49 % | 67 / 79 / 88 % | 29 / 43 / 59 % | 100 / 100 / 100 % |
| 64QAM 3/4 | 100 / 100 / 100 % | 100 / 100 / 100 % | 100 / 100 / 100 % | 26 / 50 / 71 % | 7 / 21 / 41 % | 60 / 75 / 85 % | 23 / 37 / 52 % | 100 / 100 / 100 % |
| 64QAM 5/6 | 100 / 100 / 100 % | 100 / 100 / 100 % | 100 / 100 / 100 % | 17 / 40 / 62 % | 4 / 15 / 32 % | 52 / 68 / 81 % | 17 / 31 / 45 % | 100 / 100 / 100 % |

Limits: frame rate about 50 per second (Doppler above about 25 Hz not resolved); missing frames are bridged by interpolation (deep fades under-represented, see section 5); noise assumed constant; an unloaded bench trace with very high SNR only shows the ceiling of the ladder.


## 4. Campaign-wide distributions and the proposed ADR 0005 update

**WARNING: no on-air sounder runs; the distributions below use bench runs and only demonstrate the method.**

Over 8 sounder run(s) (one value per run; fewer than about 10 runs make the 95th percentile a rough figure).

| Quantity | Runs | Median | 95th percentile | Proposed target (95th x 1.5 .. x 2) |
|---|---|---|---|---|
| Run-level RMS delay spread (us) | 8 | 0.16 | 1.18 | 1.76 .. 2.35 |
| RMS Doppler spread (Hz) | 5 | 3.58 | 9.32 | 13.98 .. 18.64 |
| 1 % fade depth below the median (dB) | 8 | 6.5 | 15.6 | 23.3 .. 31.1 |

Delay spread: ALPINE 5.7 us, STRESS 14.2 us (ADR 0005). 95th percentile 1.18 us: at or below ALPINE (5.7 us): the equalizer can stay short. Proposed target 1.8 .. 2.4 us (below STRESS: ALPINE and STRESS stay as upper test cases). Pooled per-frame delay spread (coarse): median 5.47 us, 95th percentile 67.18 us. Doppler: 95th percentile spread corresponds to fd = 13.2 Hz, about 98 km/h at 144.88 MHz. The rule (docs/onair-evaluation.md section 6): target = 95th percentile x 1.5-2; the dB value of the fade depth is scaled the same way as stated in the rule.

![campaign](campaign.png)

## 5. Bridged and missing frames per run

| # | Run | Frames detected | Missing (counter gaps) | Bridged grid slots | Header CRC failed | Gaps (counter first-last, n) |
|---|---|---|---|---|---|---|
| 1 | `loopback_sounder_qpsk_20261014T205308Z` | 500 | 0 | 0 | 0 | none |
| 2 | `loopback_sounder_16qam_20261014T205330Z` | 500 | 0 | 0 | 0 | none |
| 3 | `loopback_sounder_64qam_20261014T205352Z` | 500 | 0 | 0 | 0 | none |
| 4 | `snr20_fd5` | 3005 | 0 | 0 | 177 | none |
| 5 | `snr20_fd13` | 3004 | 0 | 0 | 410 | none |
| 6 | `snr30_fd5` | 3004 | 0 | 0 | 59 | none |
| 7 | `snr30_fd13` | 3004 | 0 | 0 | 229 | none |
| 8 | `phase0_hackrf_0014` | 1501 | 0 | 0 | 0 | none |

## 6. Plots

`loopback_sounder_qpsk_20261014T205308Z`:

![loopback_sounder_qpsk_20261014T205308Z](loopback_sounder_qpsk_20261014T205308Z_fading.png)

`loopback_sounder_16qam_20261014T205330Z`:

![loopback_sounder_16qam_20261014T205330Z](loopback_sounder_16qam_20261014T205330Z_fading.png)

`loopback_sounder_64qam_20261014T205352Z`:

![loopback_sounder_64qam_20261014T205352Z](loopback_sounder_64qam_20261014T205352Z_fading.png)

`snr20_fd5`:

![snr20_fd5](snr20_fd5_fading.png)

`snr20_fd13`:

![snr20_fd13](snr20_fd13_fading.png)

`snr30_fd5`:

![snr30_fd5](snr30_fd5_fading.png)

`snr30_fd13`:

![snr30_fd13](snr30_fd13_fading.png)

`phase0_hackrf_0014`:

![phase0_hackrf_0014](phase0_hackrf_0014_fading.png)

## 7. Site card rows used

| run_id | site_name | utc_start | distance_to_tx_m | los_nlos | rx_antenna | rx_height_m | antenna_port_dbm | recorder_gain | notes |
|---|---|---|---|---|---|---|---|---|---|
| loopback_qpsk | Bench loopback QPSK | 20261014T205308Z |  | bench | none (cable loopback via 30 dB attenuator) |  |  |  | bench loopback, no on-air transmission; example for analysis.onair_report |
| loopback_16qam | Bench loopback 16QAM | 20261014T205330Z |  | bench | none (cable loopback via 30 dB attenuator) |  |  |  | bench loopback, no on-air transmission; example for analysis.onair_report |
| loopback_64qam | Bench loopback 64QAM | 20261014T205352Z |  | bench | none (cable loopback via 30 dB attenuator) |  |  |  | bench loopback, no on-air transmission; example for analysis.onair_report |
| emu_snr20_fd5 | Bench emulator snr20 fd 5 Hz | 20261018 |  | bench | none (cable loopback via 30 dB attenuator; Rayleigh emulator fd 5 Hz in the TX path) |  |  |  | bench loopback with the channel emulator (task 0014 part 2), no on-air transmission |
| emu_snr20_fd13 | Bench emulator snr20 fd 13.4 Hz | 20261018 |  | bench | none (cable loopback via 30 dB attenuator; Rayleigh emulator fd 13.4 Hz in the TX path) |  |  |  | bench loopback with the channel emulator (task 0014 part 2), no on-air transmission |
| emu_snr30_fd5 | Bench emulator snr30 fd 5 Hz | 20261018 |  | bench | none (cable loopback via 30 dB attenuator; Rayleigh emulator fd 5 Hz in the TX path) |  |  |  | bench loopback with the channel emulator (task 0014 part 2), no on-air transmission |
| emu_snr30_fd13 | Bench emulator snr30 fd 13.4 Hz | 20261018 |  | bench | none (cable loopback via 30 dB attenuator; Rayleigh emulator fd 13.4 Hz in the TX path) |  |  |  | bench loopback with the channel emulator (task 0014 part 2), no on-air transmission |
| phase0_hackrf | Bench phase 0 HackRF (conducted) | 20261018T192950Z |  | bench | none (Lime -> RF2 -> Homemade1 -> 48.5 dB -> HackRF) |  |  | AMP=0,LNA=40,VGA=20 | conducted phase-0 receiver check, no on-air transmission; input -58.05 dBm by the FSU (task 0014 part 1) |
