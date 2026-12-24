# On-air campaign report

Generated 2026-10-18 21:30 UTC by `analysis.onair_report` (task 0014 part 3). Structure follows `docs/onair-evaluation.md`. 2 sounder run(s), 3 frame v1 run(s); site card rows: 5.

## 1. Runs and sites

| # | Site | Run | Kind | Run directory | Type |
|---|---|---|---|---|---|
| 1 | Bench phase 0 RTL-SDR sounder_ppm0 | p0_sounder_ppm0 | sounder | `sounder_ppm0` | bench (no on-air) |
| 2 | Bench phase 0 RTL-SDR sounder_ppm30 | p0_sounder_ppm30 | sounder | `sounder_ppm30` | bench (no on-air) |
| 3 | Bench phase 0 RTL-SDR v1_qpsk7k | p0_v1_qpsk7k | v1 | `v1_qpsk7k` | bench (no on-air) |
| 4 | Bench phase 0 RTL-SDR v1_16qam34 | p0_v1_16qam34 | v1 | `v1_16qam34` | bench (no on-air) |
| 5 | Bench phase 0 RTL-SDR v1_64qam56 | p0_v1_64qam56 | v1 | `v1_64qam56` | bench (no on-air) |

## 2. Sounder v0 runs, per site

| # | Site | Frames | SNR p5 / 50 / 95 (dB) | SINR eq15 med | SINR 1-tap med | Delay run (us) | Delay frame p50 / p95 (us) | K (dB) | Fade 1 % / 5 % (dB) | Doppler RMS (Hz) | fd (Hz) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Bench phase 0 RTL-SDR sounder_ppm0 | 1501 | 40.8 / 42.1 / 42.4 | 33.8 | 25.8 | 2.10 | 0.00 / 1.09 | 26.3 | 0.3 / 0.2 | 15.08* | n/a |
| 2 | Bench phase 0 RTL-SDR sounder_ppm30 | 1501 | 41.3 / 42.8 / 43.0 | 35.7 | 25.9 | 1.59 | 0.00 / 2.24 | 28.6 | 0.2 / 0.2 | 3.78 | 5.35 |

\* Doppler spread not physical: a static channel (K at the cap) or a white spectrum near frame rate / sqrt(12) = 14.4 Hz at 50 frames/s (too low SNR), no physical Doppler value; fd and the Rayleigh theory are then not given and the run is left out of the Doppler distribution.

SNR = Es/N0 of the 28.3 ksym/s QPSK sounder; SINR from `analysis.analyze` (15-tap T/2 equalizer and single tap). Delay run = frequency-correlation fit of the run (resolves compact profiles below the 29 us resolution of 34 kHz), per frame values are coarse. K = Rician K-factor of the main tap, moment method (`analysis/fading_stats.py`); `>` marks the cap at 40 dB (static channel). Fade depth = depth below the median power exceeded 1 % / 5 % of the time. fd = sqrt(2) x RMS Doppler spread (Jakes).

### Fading: level crossing rate and average fade duration against Rayleigh theory

Thresholds relative to the mean (RMS) power, which is the convention of the Rayleigh formulas (`analysis.metrics.fading` uses the median; the Rayleigh median is 1.6 dB below the mean). Empirical values from the main-tap power, band-limited interpolated to 1 kHz when the complex tap is available. Theory at fd = sqrt(2) x measured RMS Doppler spread.

| # | Threshold (dB) | Time below meas. / Rayleigh | LCR meas. / theory (1/s) | AFD meas. / theory (ms) |
|---|---|---|---|---|
| 1 | -10 | 2.06 % / 9.52 % | 6.908 / n/a | 3.0 / n/a |
| 1 | -20 | 0.21 % / 1.00 % | 2.136 / n/a | 1.0 / n/a |
| 1 | -30 | 0.05 % / 0.10 % | 0.467 / n/a | 1.0 / n/a |
| 2 | -10 | 0.02 % / 9.52 % | 0.033 / 3.834 | 5.0 / 24.8 |
| 2 | -20 | 0.00 % / 1.00 % | 0.033 / 1.327 | 1.0 / 7.5 |
| 2 | -30 | 0.00 % / 0.10 % | 0.000 / 0.423 | n/a / 2.4 |

Theory is meaningful for a Rayleigh-like channel (K close to 0) with a Doppler spectrum of Jakes shape; a static or strongly Rician channel has fewer crossings than the Rayleigh formula. Frame rate about 50 per second: Doppler above about 25 Hz is not resolved. The per-frame estimate averages over 20 ms, so above fd x T_frame of about 0.15 (fd above about 8 Hz) fades deeper than about -15 dB come out shallow and the LCR at -20 / -30 dB is several times below theory (task 0014 part 2: emulator at 13.4 Hz).

### Doppler, offsets

| # | Doppler RMS (Hz) | Frame rate (Hz) | CFO mean / std (Hz) | CFO drift (Hz/s) | SFO (ppm) |
|---|---|---|---|---|---|
| 1 | 15.08 | 50.1 | -4612.03 / 36.05 | 3.766 | 32.09 |
| 2 | 3.78 | 50.1 | -103.20 / 7.42 | 0.572 | 17.94 |

### Absolute received power and path loss

| # | Site | Distance (m) | P_tx antenna port (dBm) | P_rx (dBm) | Path loss (dB) | Free space (dB) | Excess loss (dB) | Calibration uncertainty (dB) |
|---|---|---|---|---|---|---|---|---|
| 1 | Bench phase 0 RTL-SDR sounder_ppm0 | n/a | n/a | -68.8 | n/a | n/a | n/a | 0.4 |
| 2 | Bench phase 0 RTL-SDR sounder_ppm30 | n/a | n/a | -69.1 | n/a | n/a | n/a | 0.4 |

Path loss = P_tx + G_tx - RX cable loss - P_rx (RX antenna gain taken as 0 dBi); excess loss = path loss - free space (obstruction loss of the site).

- Run 1: path loss omitted: the site card lacks antenna_port_dbm or distance_to_tx_m.
- Run 2: path loss omitted: the site card lacks antenna_port_dbm or distance_to_tx_m.

### Trace-driven prediction (`sim/trace_rc.py` functions, `sim/ratecontrol.py` model)

| # | Mean Es/N0 (dB) | SNR 34 kHz avg (dB) | Trace (s) | Burst (B) | Base (kbps) | OLLA (kbps) | Genie (kbps) | OLLA cw PER |
|---|---|---|---|---|---|---|---|---|
| 1 | 43.3 | 42.5 | 30 | 2048 | 5.7 | 61.4 | 68.4 | 0.05 |
| 2 | 43.9 | 43.1 | 30 | 2048 | 6.4 | 69.4 | 76.0 | 0.00 |

Share of frames in which a mode meets Es/N0 >= PER10 threshold + 1 dB (PEP-limited), per symbol rate (28.3 / 14.15 / 7.08 k):

| Mode | Run 1 | Run 2 |
|---|---|---|
| QPSK 1/2 | 100 / 100 / 100 % | 100 / 100 / 100 % |
| QPSK 2/3 | 100 / 100 / 100 % | 100 / 100 / 100 % |
| QPSK 3/4 | 100 / 100 / 100 % | 100 / 100 / 100 % |
| QPSK 5/6 | 100 / 100 / 100 % | 100 / 100 / 100 % |
| 16QAM 1/2 | 100 / 100 / 100 % | 100 / 100 / 100 % |
| 16QAM 2/3 | 100 / 100 / 100 % | 100 / 100 / 100 % |
| 16QAM 3/4 | 100 / 100 / 100 % | 100 / 100 / 100 % |
| 16QAM 5/6 | 100 / 100 / 100 % | 100 / 100 / 100 % |
| 64QAM 2/3 | 100 / 100 / 100 % | 100 / 100 / 100 % |
| 64QAM 3/4 | 100 / 100 / 100 % | 100 / 100 / 100 % |
| 64QAM 5/6 | 100 / 100 / 100 % | 100 / 100 / 100 % |

Limits: frame rate about 50 per second (Doppler above about 25 Hz not resolved); missing frames are bridged by interpolation (deep fades under-represented, see section 5); noise assumed constant; an unloaded bench trace with very high SNR only shows the ceiling of the ladder.


## 3. Frame v1 runs: PER per mode with the prediction

**Bench phase 0 RTL-SDR v1_qpsk7k / `v1_qpsk7k`**: 80 bursts, header decode rate 1.000, payload bursts 79, payload PER 0.000, median SINR header 35.5 dB / payload 36.7 dB, bit errors 0.

| Mode | Rate | Bursts | PER meas. | PER predicted | Within 20 % | Basis | SINR median (dB) | Codeword PER | PER per codeword index |
|---|---|---|---|---|---|---|---|---|---|
| QPSK 1/2 | 7.08k | 79 | 0.000 | 0.000 | yes | flat channel at the measured SINR | 36.7 | 0.000 | 0: 0.00 |

**Bench phase 0 RTL-SDR v1_16qam34 / `v1_16qam34`**: 352 bursts, header decode rate 1.000, payload bursts 352, payload PER 0.000, median SINR header 35.1 dB / payload 34.6 dB, bit errors 0.

| Mode | Rate | Bursts | PER meas. | PER predicted | Within 20 % | Basis | SINR median (dB) | Codeword PER | PER per codeword index |
|---|---|---|---|---|---|---|---|---|---|
| 16-QAM 3/4 | 28.3k | 352 | 0.000 | 0.000 | yes | flat channel at the measured SINR | 34.6 | 0.000 | 0: 0.00 |

**Bench phase 0 RTL-SDR v1_64qam56 / `v1_64qam56`**: 400 bursts, header decode rate 1.000, payload bursts 400, payload PER 0.000, median SINR header 35.1 dB / payload 33.4 dB, bit errors 0.

| Mode | Rate | Bursts | PER meas. | PER predicted | Within 20 % | Basis | SINR median (dB) | Codeword PER | PER per codeword index |
|---|---|---|---|---|---|---|---|---|---|
| 64-QAM 5/6 | 28.3k | 400 | 0.000 | 0.000 | yes | flat channel at the measured SINR | 33.4 | 0.000 | 0: 0.00 |

Prediction: `sim/ratecontrol.py` link abstraction (EESM on the AWGN curves), along the sounder trace of the same site when the card has one, else flat at the measured payload SINR. Measured PER should lie within 20 % of the prediction (floor 0.02 absolute); larger deviations are findings (receiver tracking, interference, impulsive noise). Assumes the v1 bursts and the sounder were sent at the same peak power.

## 4. Campaign-wide distributions and the proposed ADR 0005 update

**WARNING: no on-air sounder runs; the distributions below use bench runs and only demonstrate the method.**

Over 2 sounder run(s) (one value per run; fewer than about 10 runs make the 95th percentile a rough figure).

| Quantity | Runs | Median | 95th percentile | Proposed target (95th x 1.5 .. x 2) |
|---|---|---|---|---|
| Run-level RMS delay spread (us) | 2 | 1.85 | 2.08 | 3.12 .. 4.16 |
| RMS Doppler spread (Hz) | 1 | 3.78 | 3.78 | 5.67 .. 7.56 |
| 1 % fade depth below the median (dB) | 2 | 0.2 | 0.3 | 0.4 .. 0.5 |

Delay spread: ALPINE 5.7 us, STRESS 14.2 us (ADR 0005). 95th percentile 2.08 us: at or below ALPINE (5.7 us): the equalizer can stay short. Proposed target 3.1 .. 4.2 us (below STRESS: ALPINE and STRESS stay as upper test cases). Pooled per-frame delay spread (coarse): median 0.00 us, 95th percentile 1.83 us. Doppler: 95th percentile spread corresponds to fd = 5.3 Hz, about 40 km/h at 144.88 MHz. The rule (docs/onair-evaluation.md section 6): target = 95th percentile x 1.5-2; the dB value of the fade depth is scaled the same way as stated in the rule.

![campaign](campaign.png)

## 5. Bridged and missing frames per run

| # | Run | Frames detected | Missing (counter gaps) | Bridged grid slots | Header CRC failed | Gaps (counter first-last, n) |
|---|---|---|---|---|---|---|
| 1 | `sounder_ppm0` | 1501 | 0 | 0 | 0 | none |
| 2 | `sounder_ppm30` | 1501 | 0 | 0 | 0 | none |

v1 run `v1_qpsk7k`: sequence numbers with no valid header in range: none.

v1 run `v1_16qam34`: sequence numbers with no valid header in range: none.

v1 run `v1_64qam56`: sequence numbers with no valid header in range: none.

## 6. Plots

`sounder_ppm0`:

![sounder_ppm0](sounder_ppm0_fading.png)

`sounder_ppm30`:

![sounder_ppm30](sounder_ppm30_fading.png)

## 7. Site card rows used

| run_id | site_name | utc_start | distance_to_tx_m | los_nlos | rx_antenna | rx_height_m | antenna_port_dbm | recorder_gain | notes |
|---|---|---|---|---|---|---|---|---|---|
| p0_sounder_ppm0 | Bench phase 0 RTL-SDR sounder_ppm0 | 20261018 |  | bench | none (Lime -> RF2 -> Homemade1 -> 48.5 dB -> RTL-SDR) |  |  | TUNER=38.6 | conducted phase-0 check (task 0016 part 2), no on-air transmission; input about -70 dBm |
| p0_sounder_ppm30 | Bench phase 0 RTL-SDR sounder_ppm30 | 20261018 |  | bench | none (Lime -> RF2 -> Homemade1 -> 48.5 dB -> RTL-SDR) |  |  | TUNER=38.6 | conducted phase-0 check (task 0016 part 2), no on-air transmission; input about -70 dBm |
| p0_v1_qpsk7k | Bench phase 0 RTL-SDR v1_qpsk7k | 20261018 |  | bench | none (Lime -> RF2 -> Homemade1 -> 48.5 dB -> RTL-SDR) |  |  | TUNER=38.6 | conducted phase-0 check (task 0016 part 2), no on-air transmission; input about -70 dBm |
| p0_v1_16qam34 | Bench phase 0 RTL-SDR v1_16qam34 | 20261018 |  | bench | none (Lime -> RF2 -> Homemade1 -> 48.5 dB -> RTL-SDR) |  |  | TUNER=38.6 | conducted phase-0 check (task 0016 part 2), no on-air transmission; input about -70 dBm |
| p0_v1_64qam56 | Bench phase 0 RTL-SDR v1_64qam56 | 20261018 |  | bench | none (Lime -> RF2 -> Homemade1 -> 48.5 dB -> RTL-SDR) |  |  | TUNER=38.6 | conducted phase-0 check (task 0016 part 2), no on-air transmission; input about -70 dBm |
