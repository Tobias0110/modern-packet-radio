# Task 0001 Sounding waveform generator and LimeSDR Mini v2 transmit tool

## Goal
A Python package in `sounder/` that generates the known test waveform (same pulse shaping, symbol rate and framing as the future modem) and transmits it with the LimeSDR Mini v2.
Used for bench measurements (task 0003), channel sounding (M2) and PER-per-mode tests (M3).

## Waveform "sounder frame v0"
- Symbol rate default 28,300 sym/s (configurable), RRC alpha 0.2, filter span at least 12 symbols; reference implementation `rrc()` in `sim/cmp.py`.
- Frame = preamble + header + payload with scattered pilots.
  - Preamble: 64 symbols, constant amplitude, autocorrelation sidelobes at most -18 dB (for example Zadoff-Chu or m-sequence based). Document the choice.
  - Header (4-QAM, in clear): ASCII callsign (default OE3TEC, 8 bytes padded), frame counter (32 bit), mode id, CRC-16. The callsign is never scrambled or encrypted (ADR 0008).
  - Pilots: known BPSK symbols at maximum amplitude every P-th symbol, P in {8, 16, 32, 72}, default 16.
  - Payload: PRBS-15 bits (public scrambler) mapped to QPSK (default), 16-QAM or 64-QAM (Gray), default 400 symbols. For packet-mode tests add a CRC-32 over the payload bits.
- Modes: `sounder` (frames back to back, continuous), `packets` (bursts with raised-cosine ramp and configurable gap), `cw` (unmodulated carrier at a configurable offset, for frequency and power measurements).
- All frame parameters live in one module (`sounder/common.py`) imported by the analysis (task 0002).

## Device and software
- Host: Ubuntu 24.04, SoapySDR already finds the radio: driver `lime`, "LimeSDR Mini [USB 3.0]", module FT601, serial 1DBB79BB097F95 (`SoapySDRUtil --find`, `LimeUtil --find`). Use the SoapySDR Python API first; record library versions in the run metadata.
- Generate at an integer number of samples per symbol (default 8). Check the minimum sample rate the Lime accepts; if needed upsample with a polyphase filter and verify out-of-band images with the analyzer.
- Transmit as cyclic/continuous buffer. Parameters: centre frequency (default 144.925 MHz), gain, antenna/TX port, analog filter bandwidth, calibration (DC, IQ).
- Digital scaling: peaks below clipping with back-off equal to the waveform peak-to-mean ratio (default RMS -12 dBFS); report digital RMS and peak.
- SigMF-style metadata for every run (parameters, device serial, versions, timestamps).

## Safety and regulation
- Default is `--dry-run` (write `.cf32` plus metadata). `--transmit` radiates and requires `--callsign` (callsign in every frame). Lowest gain by default.
- `--conducted` (cable and attenuator into the analyzer, no antenna) is for bench tests and does not require the callsign field; `cw` mode is allowed only with `--conducted`.
- Before any on-air test the operator listens on 144.925 MHz; keep power minimal; occupied bandwidth must stay within 40 kHz (verify with task 0003 first).

## Open items to resolve and record in `docs/test-plan.md`
Output power versus gain at 145 MHz, which TX port/band path is used at 145 MHz, usable external reference clock input, DC offset/LO leakage behaviour.

## Acceptance
- pytest passes: 99 % occupied bandwidth at most 34 kHz; PAPR within 0.5 dB of 5.2 / 6.8 / 7.3 dB for QPSK / 16-QAM / 64-QAM with PRBS payload; preamble autocorrelation sidelobes; pilot positions; callsign present in every header; generated RRC equals the reference.
- `python -m sounder.tx --dry-run ...` writes a cf32 file and metadata; usage in `sounder/README.md`.
- Transmit path tested on the bench with the analyzer or an attenuated loopback (the project owner performs the physical test).
