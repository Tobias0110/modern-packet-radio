# analysis: recorder and channel analysis of sounder recordings (task 0002)

Records the sounder signal with an RTL-SDR or HackRF (receive only) and extracts channel metrics offline: frame detection, carrier and
sample-clock offsets, LS channel estimate, delay spread, SINR (single tap and 15-tap equalizer), fading and Doppler statistics.
Frame parameters (symbol rate, 8 samples per symbol, layout, preamble, pilots, header, PRBS) come from `sounder/common.py` and `sounder/frame.py`
(see `sounder/README.md`); the analysis never carries its own copy. Task description: `tasks/0002-rtlsdr-recording-and-analysis.md`.

| File | Role |
|---|---|
| `record.py` | RX-only recorder (SoapySDR, RTL-SDR / HackRF), writes cf32 or cu8 plus SigMF metadata |
| `listen.py` | RX-only spectrum statistics and occupancy of 144.4-145.4 MHz (task 0008) |
| `analyze.py` | Command line, two-pass analysis of a recording, summary, CSV, plots |
| `sync.py` | Baseband shift and resampling, matched filter, candidate detection, timing / CFO refinement, frame grid fit |
| `chanest.py` | LS channel estimate on T/2 taps, delay figures, average profile, run-level delay spread from frequency correlation |
| `sinr.py` | Per-frame SINR, single tap and 15-tap equalizer (definition of `sim/cmp2.py:sc_sinr`) |
| `metrics.py` | Run-level statistics: fading, Doppler spectrum, CFO / SFO |
| `gps.py` | GPS log of `tools/gps/gps_log.py` (task 0015): load, interpolation to frame times, distance / bearing, speed bins, expected Doppler |
| `doppler_check.py` | Measured Doppler of a moving run against the GPS speed over time, emulator setting choice (task 0015) |
| `synth.py` | Synthetic recordings through the ALPINE / STRESS channels of `sim/cmp.py` (self-test) |
| `results/<recording>/` | Committed results of example runs (small files only) |

Frame v1 (task 0010): `rx_v1.py` (receiver, `python3 -m analysis.rx_v1 rec.cf32`), `rx_v1_sync.py` (power edges, coherent preamble search,
refinement), `rx_v1_eq.py` (equalizer, pilot tracking), `synth_v1.py` (synthetic recordings) and `v1_sweep_sim.py` (header decode rate and PER
versus Es/N0 in simulation, timing table); see `docs/frame-v1.md`. The frame v0 analysis below is unchanged.

Field check (task 0017, `docs/field-runbook.md`): `python3 -m analysis.field_check --device rtlsdr --freq 144.880e6 --gain-elements TUNER=49.6
--duration 120 --site NAME --note TEXT [--gps-udp PORT]` records (or reads a recording given as argument), decodes frame v1 (or detects
sounder v0) in 10 s windows, prints a preliminary table after about 25 s of decoding and then the final one: bursts, header CRC rate,
SNR in 34 kHz (dBm when the receiver setting is calibrated), PER / SINR / goodput per mode and rate, the best sustainable mode (at
least 3 bursts, PER <= 10 %). Writes `field_check.json` and `bursts.csv` to `analysis/results/field_<stem>/` and one row to
`docs/onair-site-card.csv`. The windows are decoded in parallel (`--jobs`, default all cores, `MODEM_JOBS` overrides; workers read their
window with `np.memmap`): 33 s instead of 90 s for the 120 s rehearsal recording on 4 cores, identical result. New scripts with sweeps,
Monte-Carlo loops or many bursts use `modem.parallel` (`add_jobs_argument`, `pmap`, `spawn_seeds`).

## Usage

Run from the repository root.

```
python3 -m analysis.record --duration 60                                # RTL-SDR (--ppm 30 by default), 144.925 MHz, 250 kS/s cf32, gain 20.7 dB
python3 -m analysis.record --device hackrf --gain 30 --duration 60
python3 -m analysis.record --rate 1.024e6 --format cu8 --ppm 20 --gps track.gpx

python3 -m analysis.record --gps-udp 5005 --duration 60                 # also logs the GPS tracker datagrams to <out>.gps.jsonl
python3 -m analysis.analyze recordings/rec_rtlsdr_<UTC>.cf32
python3 -m analysis.analyze rec.cf32 --gps rec.gps.jsonl --tx-lat 48.1 --tx-lon 16.2    # adds speed / position columns
python3 -m analysis.doppler_check analysis/results/<run>                              # Doppler against GPS speed
python3 -m analysis.analyze file.cf32 --offset -75e3 --max-frames 200 --out /tmp/run --no-plots
```

### Recorder

Receive only: no transmitter is configured. Manual gain, AGC never enabled; the gain elements actually set are logged.

| Option | Default | Meaning |
|---|---|---|
| `--freq` | 144.925e6 | Signal centre frequency, Hz |
| `--offset` | 75e3 | Receiver is tuned to freq + offset, so the DC spike is 75 kHz away and the signal sits at -75 kHz in the file |
| `--rate` | 250e3 | Sample rate of the file (250e3 or 1.024e6) |
| `--gain` | 20.7 | Overall gain, dB |
| `--ppm` | RTL-SDR 30, HackRF 0 | Frequency correction, ppm (only applied when non-zero; `--ppm 0` switches it off; the applied value is stored as `sounder:ppm`). The RTL-SDR reads +30.2 ppm against the Lime (task 0016); `analysis.rx_v1 --device` uses the same defaults |
| `--duration` | 60 | Seconds |
| `--device` | rtlsdr | `rtlsdr` or `hackrf` |
| `--format` | cf32 | `cf32` or raw `cu8` (the HackRF has no CU8 and needs decimation, so it uses cf32) |
| `--out` | `recordings/rec_<device>_<UTC>` | Output base path |
| `--gps` | none | GPS / speed log, stored in the metadata as a path only |

The HackRF's lowest rate is 2 MS/s: the recorder picks the lowest supported integer multiple of `--rate`, records at that rate and decimates
with `resample_poly` (cf32 only). Overflows, levels (RMS, peak dBFS), gain elements, hardware info and ppm go into the metadata.
`recordings/` is git-ignored; commit only the `.sigmf-meta` and the results.

### Analysis

Reads `<file>.sigmf-meta` when present: `core:sample_rate`, `core:datatype` (`cf32_le` or `cu8`), the frame definition (`sounder:frame`, or
`sounder:tx.frame` as written by the transmitter) and the signal offset (`sounder:nominal_offset_hz`, else `sounder:signal_offset_hz`). Without
metadata it assumes a default QPSK frame, 226.4 kS/s and offset 0. `--offset` overrides the metadata. Output directory: `--out`, default
`analysis/results/<recording name>/`.

| Output | Content |
|---|---|
| `frames.csv` | One row per frame: `t_s, start, start_frac, counter, crc_ok, callsign, cfo_hz, snr_db, power_db, dc_db, rms_delay_s, rms_delay_raw_s, mean_excess_s, taps_used, sinr_1tap_db, sinr_eq15_db, main_tap_delay_s, main_tap_re, main_tap_im` |
| `summary.json` | `frames, crc_ok, callsigns, duration_s`; 5 / 50 / 95 % percentiles of `snr_db, sinr_1tap_db, sinr_eq15_db, frame_rms_delay_us, frame_mean_excess_us`; `average_profile`, `kernel_rms_us`, `run_delay` (rms_delay_us, mean_excess_us, PDP, R(df)), `fading` (CDF, per-threshold fraction / LCR / AFD), `doppler`, `offsets`, `thresholds`, `recording, frame, offset_hz, sample_rate_in` |
| `fading_cdf.png` | CDF of channel power relative to the median |
| `delay_spread.png` | Histogram of the per-frame RMS delay spread |
| `sinr.png` | SINR per frame over time, single tap and 15-tap |
| `doppler.png` | Doppler spectrum of the main tap |

### Campaign report (`onair_report.py`, `fading_stats.py`, task 0014 part 3)

```
python3 -m analysis.onair_report RUN_DIR [RUN_DIR ...] --site-card docs/onair-site-card.csv [--calibration analysis/rx_calibration.json]
    [--out analysis/results/onair_<date>/] [--tx-lat LAT --tx-lon LON] [--burst 512,2048] [--no-predict]
```

Inputs: sounder v0 directories (`frames.csv` + `summary.json` of `analysis.analyze`), frame v1 directories (`bursts.csv` + `summary.json` of
`python3 -m analysis.rx_v1 REC --out DIR`) or recordings (`.cf32` / `.cu8` with `.sigmf-meta`, analysed first into `<out>/analysis/<stem>/`). The
site card row whose `run_dir` matches the directory gives the site; runs without a row are listed as "unknown site"; a card row with `los_nlos`
(or site name) containing "bench" or "loopback" is a bench run and is kept out of the campaign distributions (if only bench runs exist, they are
used with a warning). Output: `report.md` (sections as in `docs/onair-evaluation.md`), `results.json`, `<run>_fading.png`, `campaign.png`.

Report content: SNR / SINR statistics, delay spread (run-level and per-frame percentiles), Rician K-factor, fade depth percentiles, LCR / AFD at
-10 / -20 / -30 dB against Rayleigh theory at fd = sqrt(2) x RMS Doppler spread, Doppler spread, speed table when `frames.csv` has the GPS columns
(`speed_bin`, `speed_mps`), absolute power / path loss / excess loss (only with a calibration file and card TX power and distance, else omitted
with a note), trace-driven prediction (`sim/trace_rc.py` functions and `sim/ratecontrol.py`), PER per mode of v1 runs next to the prediction,
campaign medians and 95th percentiles with the proposed ADR 0005 targets (95th percentile x 1.5-2), bridged / missing frames per run.

`fading_stats.py`: `k_factor` (moment method, formula and reference in the docstring), `rayleigh_lcr`, `rayleigh_afd`, `empirical_lcr_afd` (threshold
reference mean power or median: `analysis.metrics.fading` uses the median, the Rayleigh formulas the mean/RMS; the report uses the mean),
`upsample_complex` (band-limited interpolation of the 50 Hz main-tap series to 1 kHz; without it the crossings of a 10-20 Hz channel are undercounted),
`compare_with_rayleigh`. Calibration schema assumed by the report: `{"offset_db": x, "uncertainty_db": u, "settings": {"<recorder_gain>": {"offset_db": x}}}`,
P_dBm = `power_db` + offset (to be aligned with `analysis/rx_calibration.py` when part 1 exists). Estimator floors: a static channel (loopback) has K at the
40 dB cap and a Doppler spread near 0; a white spectrum (too low SNR) gives about 14 Hz at 50 frames/s; the report flags both and leaves such runs out of
the Doppler distribution. The main tap is made phase-coherent across frames first (`metrics.coherent_main_tap`: `analyze` derotates each frame with its
own CFO estimate; the correction references the frame centre and the median CFO; a carrier that drifts over minutes, as with the RTL-SDR, would need a
moving reference).
Example from the bench loopback results: `analysis/results/onair_example_loopback/` (site card there marks the runs as bench).
Tests: `tests/test_fading_stats.py`, `tests/test_onair_report.py`.

### `trace.py`, `trace_validation.py` and `sim/trace_rc.py` (task 0014 part 2)
`analysis/trace.py` turns the `frames.csv` of a sounder-v0 run into a 1 kHz channel-gain trace and a mean SNR, and feeds it to the rate-control model.
`load_frames` reads the run. `coherent_gain` makes the main-tap phase coherent between frames. `extract` builds the trace: amplitude from the main tap or
received power (not from `snr_db`, which saturates when the channel varies within a frame), deconvolution of the frame average, band-limited
interpolation in the complex plane, Wiener filling of missing frames flagged in `Trace.bridged`. `mean_snr34_db` gives the average-power SNR in 34 kHz
from the noise floor of P/snr (Es/N0 at 28.3 k is 0.797 dB more). `align` gives the lag to an emulator gain log. `compare_traces`, `fade_stats` and
`rayleigh_lcr_afd` give the statistics. `predict_goodput(g, snr34, bursts, convention="avg"|"pep")` runs `sim/ratecontrol.py`: "avg" for equal mean power
per mode (cabled loopback, `link_test`), "pep" for a peak-power-limited PA (on air). `python3 sim/trace_rc.py RUN_DIR [--convention pep|avg]` is the CLI.
`python3 -m analysis.trace_validation` reproduces the validation on `recordings/emu_v0_0014` (results in `analysis/results/trace_validation_0014/`, numbers
in `docs/test-plan.md`). Limits: fades deeper than about -15 dB are under-represented at fd x T_frame above 0.15 (fd above about 8 Hz); 2048 B goodput at
fd 13.4 Hz is optimistic by up to 40 %.

## Processing chain

1. Baseband: multiply by exp(-j 2 pi offset n / fs), rational resampling (`resample_poly`, denominator limit 5000) to 8 samples per symbol, then
   an RRC matched filter. `mf` is aligned with the raw samples (filter delay removed).
2. Candidates (`sync.detect`): differential correlation of `mf[n] mf*[n-8]` against the differential Frank sequence. A carrier offset only rotates
   it. Because the differential sequence of the Frank code is constant within each 8-symbol row, this peak is broad and finds the frame regions
   only roughly. Around each region a coherent time-frequency search follows: +-12 symbols of timing, the preamble modulation removed,
   512-point FFT over the 64 preamble symbols; the strongest cell gives timing and coarse CFO, unambiguous within +-Rs/2 = +-14.15 kHz.
3. Refinement (`sync.refine`): coherent preamble correlation within +-3 symbols after coarse CFO removal (parabolic sub-sample peak), then fine CFO
   from a linear fit to the phases of the two preamble halves and all pilots.
4. Frame grid (`sync.frame_grid`): robust fit of start = a + b k to all refined candidates, outliers (more than 2 symbols off) dropped
   and refitted; CFO as a running median (9 candidates) interpolated over time.
5. Second pass: every frame of the grid is visited, with the grid CFO, +-2 symbol timing search and the same fine CFO step.
6. Header: segment derotated, mean removed, 15-tap T/2 equalizer trained on the preamble (ridge 1e-2), header decoded. The counter of every
   frame is the grid index plus the majority offset between decoded header counter and grid index, so frames with a failed header CRC still get the
   right counter. `crc_ok` means the CRC passed and the counter agrees.
7. Channel estimate (`chanest.estimate`): LS fit of the whole known frame (neighbouring frames included) with 31 T/2 taps, -6 to +24 half symbols
   (-106 to +424 us), tap 0 = the path the timing locked to. Ridge 1e-3 of the mean diagonal. A constant column models the residual TX LO leakage
   at the signal centre: it is reported as `dc_db` (relative to the channel power) and removed before the SINR. Noise per sample from the
   residual; `snr_db` is the signal-to-noise ratio in the signal band (noise scaled by (1 + alpha) / sps).

## Metric definitions

| Metric | Definition |
|---|---|
| `snr_db` | Power of the fitted signal over the residual noise in the 34 kHz band, per frame |
| `sinr_1tap_db`, `sinr_eq15_db` | Exactly `sim/cmp2.py:sc_sinr`: matched filter, best of 4 sampling phases within T/2 (lowest training cost), training on the first 64 symbols (the preamble). Single tap: one complex gain. Equalizer: 15 T/2 taps, regularised LS with the ridge weight equal to the relative noise variance. SINR = signal over error power on all remaining symbols after a final gain fit |
| `rms_delay_s`, `mean_excess_s` (per frame) | Tap domain: taps with power above 4 x their noise variance and within 25 dB of the strongest. The estimator's own width (kernel, about 15 us RMS) is subtracted in squares; `rms_delay_raw_s` is without it. Coarse: a flat channel can read up to a few us. Mean excess is relative to the first significant tap |
| `run_delay.rms_delay_us` | Run-level figure: frequency correlation R(df) of the per-frame responses within +-13 kHz (250 Hz steps), each frame referenced to the fitted grid, LS noise contribution subtracted. NNLS fit of a non-negative delay profile on a 2 us grid to R(df), df > 0; bins below -25 dB dropped; RMS width of the rest. Mean excess from the same profile. A model fit, but resolves compact profiles far below the 29 us resolution |
| `average_profile` | Mean tap power minus noise variance over all frames, same dynamic range rule, kernel-corrected |
| `power_db` | 10 log10 sum of |h|^2 |
| Fading | Power relative to its median: CDF, level-crossing rate (downward crossings per second) and average fade duration at -10, -20, -30 dB |
| Doppler | Hann-windowed FFT of the complex main tap, one value per frame. Frame rate about 50 Hz, so +-25 Hz: enough for 2 m up to about 100 km/h. 70 cm needs a shorter frame period (task notes). `rms_doppler_hz` is the second moment. Caution (task 0015): `analyze` derotates every frame with its own fitted CFO, so the phase of `main_tap_re/im` is not coherent between frames; at small Doppler this spectrum is flat noise and `rms_doppler_hz` is meaningless. `doppler_check.coherent_tap` undoes the derotation (`start`, `cfo_hz` columns) and should be used for Doppler |
| Offsets | `cfo_hz_mean`, `cfo_hz_std`, `cfo_drift_hz_per_s` (linear fit); `sfo_ppm`: slope of the fractional frame start against the counter over the nominal frame length, positive = recorder clock fast relative to the transmitter. Only meaningful for the continuous sounder mode |

## Self-test

`python3 -m pytest tests/test_analysis.py`. `synth.py` generates recordings at 250 kS/s: one Rayleigh draw of the profile per frame (block fading),
frames overlap-added, sample-clock offset by cubic interpolation onto the recorder's time grid, CFO, white noise at a given in-band SNR.

| Case | True value | Recovered |
|---|---|---|
| ALPINE, RMS delay spread | 5.72 us | 5.4 - 5.7 us |
| STRESS, RMS delay spread | 14.24 us | 13.9 - 16.1 us (worst +13 %) |
| Flat channel, RMS delay spread | 0 | 0 - 0.5 us |
| CFO, +-5 kHz, SNR 10 - 30 dB | as set | error below 1 Hz |
| SFO, +-50 ppm, multipath | as set | within a few ppm |
| SFO, flat channel | as set | within 2 ppm |

The tests assert looser bounds (15 % delay spread, 10 Hz CFO, 10 ppm SFO; flat channel below 1 us).

## Example run: bench loopback

Cabled loopback on the Lime board via the bench switch and a 30 dB attenuator, TX gain 40, RX gain 20, shared clock
(`analysis/results/loopback_sounder_*_20261014T*/`, task 0006 setup in `bench/README.md`).

| Item | QPSK / 16-QAM / 64-QAM |
|---|---|
| Frames found / header CRC OK | 500 / 500 each |
| SNR | 46 dB |
| SINR, single tap | 29.7 - 30.4 dB |
| SINR, 15-tap equalizer | 40.8 - 41.6 dB |
| RMS delay spread | 0 - 0.2 us |
| CFO | 0.06 - 0.08 Hz |
| SFO | below 0.001 ppm (shared clock) |

On-board coupling without a cable (2026-10-13, `sounder/README.md`): SNR 21 - 22 dB, SINR 19.5 - 23.6 dB, 499 - 500 frames.

The single-tap SINR saturates near 30 dB although the SNR is 46 dB. Likely causes (not yet separated by measurement): the matched filter is
sampled on a grid of 1/8 symbol, so the best phase can be off the true peak by up to 1/16 symbol, and the truncated RRC and the analog
filters of TX and RX leave some intersymbol interference. All of these are linear and static; the 15-tap T/2 equalizer removes them and
reaches 41 dB. With multipath the single-tap figure is limited by the channel anyway.

## Limitations and not yet done

- GPS merge: no logger yet (`docs/documents-needed.md` item 7); `record.py` stores the path only, no position or speed columns.
- Packet-mode recordings: the grid fit assumes the continuous sounder, so bursts are not analysed and `sfo_ppm` is meaningless there.
- CFO beyond +-14 kHz is not detected (coarse search is limited to +-Rs/2).
- Per-frame delay figures are coarse at the 34 kHz resolution (about 29 us); use the run-level figure for compact profiles.
- Deep fades lose header CRCs; such frames keep their counter from the grid but are flagged `crc_ok = False`.
- Real RTL-SDR and HackRF recordings are still to come; all results so far are synthetic or Lime loopback.

### Listen-only occupancy (`listen.py`, task 0008)

```
python3 -m analysis.listen --duration 900 --gain 25                 # 15 min, 144.925 MHz, 1.024 MS/s
python3 -m analysis.listen --duration 20 --cal-freq 144.800e6        # ppm error of the dongle from a known carrier
```

Receive only, manual gain. Streams in chunks (no full I/Q is stored). Options: `--duration`, `--gain`, `--ppm` (passed to the driver
and recorded), `--freq`, `--rate`, `--device`, `--out` (default `analysis/results/listen_<UTC>/`), `--raw-dir` (default `recordings/`),
`--raw-seconds` (10 s cs8 snippets at start, end and at most 3 triggers; 0 = none), `--threshold-db` (10), `--cal-freq`.

Per second a Welch PSD (1 kHz bins, Hann, 50 % overlap, dB re full-scale^2/Hz, the 3 centre bins flattened because of the DC spike) and a
max-hold over 32 ms sub-blocks. Reads CU8, else CS8 (the Soapy RTLSDR driver offers CS8, CS16, CF32), else CF32. Clipping = fraction of
samples with |I| or |Q| >= 0.99 of full scale (raw codes 0 / 255 for CU8, -128 / 127 for CS8).

Floor per bin = 10th percentile over time, then a 101 kHz running median over frequency. Occupancy of a channel = fraction of seconds in
which its power (power rule) or the max-hold of any of its bins (peak rule) is more than the threshold above the floor; 12.5 and 25 kHz
channels on the absolute raster n x width. `planned_channel_free` is true if both occupancies of 144.908-144.942 MHz are <= 1 %. Carriers
are bin groups above threshold in >= 5 % of the seconds (`persistent` at >= 50 %), labelled when inside APRS 144.800 or the beacon segment.
`--cal-freq` measures the carrier's offset on the first seconds of raw I/Q (4 s FFT, parabolic interpolation): `ppm_error` > 0 means the
carrier appears too high with the driver ppm used in that run.

| Output | Content |
|---|---|
| `summary.json` | times (UTC, local), device, gain, clipping, ppm / calibration, floor, planned channel and neighbours, carriers, top occupancy |
| `occupancy_12k5.csv`, `occupancy_25k.csv` | per channel: both occupancies, max power / peak over floor, floor level, edge flag |
| `psd_timeseries.npz` | `psd_db`, `max_db` (float16, seconds x bins), `freqs_hz`, per-second clipping and planned channel power |
| `waterfall.png`, `noise_floor.png`, `occupancy.png` | plots, planned channel marked |

Tests: `tests/test_listen.py` (synthetic spectra, fake device).

## Receiver level calibration (task 0014 part 1)

`rx_calibration.py` relates the recorder's dBFS to the power at the receiver input, conducted (no radiation, switch path `fsu`, both steps need `--conducted`).
Step A measures the chain Lime -> switch RF2 -> Homemade1 -> about 48 dB of attenuators -> receiver cable with the FSU (sounder QPSK, -12 dBFS RMS, channel power
+-20 kHz) and compares it with `bench/operating_point.json` to report the attenuator and cable loss. Step B puts the receiver at the cable end and, per gain setting,
records a noise reference (TX muted) and the sounder at a list of TX gains (input power from the chain file), then fits the offsets.

```
python3 -m analysis.rx_calibration chain --conducted [--tx-gains 30:56:2] [--fsu-att 20 --fsu-ref -20]
python3 -m analysis.rx_calibration receiver --conducted --chain bench/results/rx_cal_chain_<UTC>/chain.json \
    [--device hackrf|rtlsdr] [--lna 0:40:8] [--vga 0,20,40] [--amp-settings 0:20,16:20|none] [--tx-gains 30:56:4] [--seconds 2]
python3 -m analysis.rx_calibration chain|receiver ... --fake       # software fakes (tests), nothing is touched
```

Result `analysis/rx_calibration.json` (RTL-SDR: `rx_calibration_rtlsdr.json`): `device`, `serial`, `freq_hz`, `rate_hz`, `measured`, `chain` (file, attenuation, repeatability),
`valid_for` (frequency, sample rate and gain settings measured), `uncertainty_db` with `uncertainty_components`, `reference_setting` with top-level `offset_db` /
`dbm_per_dbfs`, and `settings`: one entry per gain setting with `offset_db` (P_in dBm minus the frame `power_db` of `analyze`, so dBm = power_db + offset_db),
`dbm_per_dbfs` (P_in minus the band power in 34 kHz in dBFS), `noise_dbm_34k`, `noise_dbfs_34k`, `clip_input_dbm` (lowest input with clip fraction above 1e-4),
`linear_range_db` (noise floor to the highest linear point), `residual_db`, `points`, `slope`, `valid`, `elements`. The key is `setting_key(gain_elements)`, e.g.
`AMP=0,LNA=16,VGA=20` (names sorted, 0.1 dB), built from the read-back gains that `record.py` writes as `sounder:gain_elements`; `record.py` adds
`sounder:calibration` (`file`, `key`, `offset_db`, `dbm_per_dbfs`, `measured`, or a `note` when the setting or frequency is not calibrated), and `onair_report.py` looks the
run's setting up through that metadata (no absolute power when the setting cannot be determined or the run was recorded with another receiver). Linear points have clip fraction <= 1e-4 and
are at least 10 dB (`dbm_per_dbfs`) or 20 dB (`offset_db`, noise bias of the channel estimate) above the noise. Uncertainty: the FSU absolute level uncertainty is recorded as
"not verified" (the manual only states < 0.3 dB, 95 %, for RMS-detector power in general; no data-sheet value for 145 MHz is in the repo), so `uncertainty_db` is the
root sum of squares of the measured chain repeatability and the fit residual and excludes it.

## RTL-SDR on the laptop (task 0016)
Only the development PC is tested; the laptop run is for the owner. Receive only: nothing here can transmit. Same station as `docs/hardware/laptop-receiver-setup.md` (HackRF).

1. Packages (Ubuntu 24.04 / Debian 12 class): `sudo apt install rtl-sdr soapysdr-module-rtlsdr python3-soapysdr soapysdr-tools python3-numpy python3-scipy python3-matplotlib` (the module may be called `soapysdr0.8-module-rtlsdr` on Ubuntu 24.04).
2. udev rules: the `rtl-sdr` package ships them (`/etc/udev/rules.d/rtl-sdr.rules` or `/usr/lib/udev/rules.d/`); the user must be in the `plugdev` group (`sudo usermod -aG plugdev $USER`, log out and in).
3. Blacklist the DVB kernel driver: `echo 'blacklist dvb_usb_rtl28xxu' | sudo tee /etc/modprobe.d/blacklist-rtl.conf`, then unplug and replug the dongle (or `sudo rmmod dvb_usb_rtl28xxu` with the dongle unplugged).
4. Check: `rtl_test -t` (finds the tuner, no "usb_claim_interface" error; the line "PLL not locked" at start-up is harmless) and `SoapySDRUtil --find` (lists `driver = rtlsdr`).
5. Warm up 20 minutes (the carrier drifts by up to 1.9 Hz/s in the first minutes and 1.7 ppm over 30 minutes), then:

```
python3 -m analysis.record --device rtlsdr --gain-elements TUNER=49.6 --duration 10
python3 -m analysis.analyze recordings/rec_rtlsdr_<UTC>.cf32
```

   The recorder prints the applied ppm (30 by default), the levels and, for a calibrated setting, the calibration entry. A weak signal at tuner 49.6 shows RMS about -53 dBFS (noise); a flat spectrum or an RMS near the DC value means the dongle did not start: unplug, replug, record again.
6. The calibration travels with the repository: `analysis/rx_calibration_rtlsdr.json`, valid for this dongle (serial empty), 144.925 +-1 MHz, 250 kS/s and the tuner gains 8.7-49.6 listed in it (`docs/test-plan.md`, task 0016). Another dongle needs its own calibration (`analysis/rx_calibration.py --device rtlsdr`, conducted chain); without it the report gives no absolute power and the listen-before-talk refuses the device.
7. Gains: 49.6 for weak signals; 38.6 if strong out-of-band stations overload it; 8.7-19.7 at short range (20 dB pad above about -50 dBm input).
