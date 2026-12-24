# Task 0002 RTL-SDR recording and channel analysis

## Goal
Record the sounder signal with an RTL-SDR and extract channel metrics offline. Results feed ADR 0005 (design targets) and the receiver design (M3).

## Recorder (`analysis/record.py`)
- RTL-SDR via pyrtlsdr or SoapySDR. Manual gain (log it), no AGC. Avoid the DC spike by tuning 50-100 kHz away from the signal. Sample rate 250 ksps (or 1.024 Msps and decimate).
- Parameters: centre frequency, offset, ppm correction, gain, duration. Write raw `cu8` or `cf32` plus SigMF metadata (frequency, sample rate, gain, ppm, start time UTC, device).
- Optional: merge a GPS/speed log (GPX/NMEA/CSV, see `docs/documents-needed.md` item 7) by timestamp.

## Analysis (`analysis/analyze.py`)
1. Shift to baseband, resample to a multiple of the symbol rate.
2. Frame detection by preamble correlation with a coarse frequency search of +-10 kHz, fine CFO from preamble/pilots, sample-clock offset tracking (up to 50 ppm).
3. Per frame: LS channel estimate on T/2 taps (up to 31 taps) using the whole known frame, ridge-regularised; noise floor estimate.
4. Metrics per frame and per run:
   - RMS delay spread and mean excess delay at the 34 kHz resolution (with noise-floor handling, documented thresholds)
   - SINR with a single-tap receiver and with the modem-like equalizer (15 taps, T/2, trained on 64 symbols), defined exactly as in `sim/cmp2.py:sc_sinr`
   - total channel power time series: CDF, level-crossing rate and average fade duration for thresholds -10, -20, -30 dB relative to median
   - Doppler spectrum from the time series of the main tap (needs frame period of at most about 10 ms for 70 cm)
   - carrier frequency offset drift
5. Outputs: CSV per run, summary JSON, figures (CDF of fading, delay spread histogram, SINR over time, Doppler spectrum), position/speed columns when a GPS log is given.

## Self-test
Pass synthetic signals through the ALPINE and STRESS channels of `sim/cmp.py` plus CFO +-5 kHz and SFO +-50 ppm and check that the analysis recovers the known profiles
(RMS delay spread within 15 %, CFO within 10 Hz at SNR of at least 10 dB).

## Acceptance
pytest self-tests pass; a documented example run on a recording from the bench loopback; `analysis/README.md` explains usage and metric definitions.
