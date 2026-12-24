# 0009 Sounder frame v0
Status: accepted, 2026-10-13 (task 0001; accepted by the project owner, waveform verified on the FSU in task 0003)

## Context
Task 0001 fixes the field list of the sounder frame but leaves the preamble sequence, pilot grid, pilot amplitude, bit order,
CRC variants and the peak-to-mean definition open. The analysis (task 0002) and later the modem need these fixed in one place.

## Decision
Definition in `sounder/common.py` (single source), summary in `sounder/README.md`:
- Preamble: Frank code 8x8 (64 symbols, constant amplitude). Aperiodic autocorrelation sidelobes -27.8 dB, against -24.4 dB for the best
  length-64 Zadoff-Chu root; periodic autocorrelation is ideal. At symbol-spaced lags this holds after RRC matched filtering.
- Header: 17 bytes in QPSK, in clear: callsign (8 bytes, upper case, space padded), counter (uint32), mode id (uint8), **payload length
  (uint16, added to the task's field list so a receiver needs no side information)**, CRC-16/CCITT-FALSE. Bits MSB first, I before Q.
- Pilots: one at the start of every P-symbol block of the data section (header + payload) plus a closing pilot after the last data symbol,
  so channel interpolation covers the whole frame. BPSK on the diagonal at the payload constellation's corner amplitude (largest symbol
  magnitude), sign sequence PRBS-9, the same in every frame.
- Payload: PRBS-15 (x^15 + x^14 + 1, seed all ones) continuing across frames (frame n starts at bit n * payload bits mod 32767), so the
  spectrum has no frame-rate lines and the receiver regenerates the payload from the counter. Packet mode: CRC-32 (zlib) in the last 32 bits.
- RRC span 16 symbols (task minimum 12). 99 % occupied bandwidth 30.3 kHz.
- Peak-to-mean is measured as max/mean instantaneous power over one PRBS-15 period of shaped payload. This reproduces the datasheet values
  within 0.3 dB (5.41 / 7.12 / 7.22 dB against 5.2 / 6.8 / 7.3 dB); a 1e-4 CCDF point would give 5.1 / 6.5 / 6.7 dB. The datasheet does not
  state its definition. Corner-amplitude pilots raise the frame-stream value by up to about 0.4 dB (64-QAM).

## Consequences
Frame of 565 symbols (19.96 ms) at the defaults. The analysis can locate pilots, header and payload from `frame_layout()` and
regenerate every known symbol from the decoded counter. Changes to any item above need a new frame version.
