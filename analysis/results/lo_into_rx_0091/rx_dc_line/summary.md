# Receiver DC line (task 0091 L item 3): the cost of a constant line at DC of the receiver's own stream

AWGN, 250 user bytes, 200 bursts per point (paired seeds), C++ receiver (`modem_server`), `analysis/rx_dc_line_0091.py`. Line = constant added after the link and the noise, |c|^2 = burst's mean received signal power x 10^(dBc/10), random phase per burst. Penalty in dB of Es/N0 at 10 % PER (ML shift of the own no-line curve; in brackets the 95 % profile interval; `>` = above the grid).

## Main: carrier offsets of both stations drawn (+-2.5 kHz each), the line is at minus the CFO after derotation

| line (dBc) | QPSK 1/2 (no-line 1.9 dB) | 64-QAM 5/6 (no-line 17.3 dB) |
|---|---|---|
| -40 | <0.05 (-0.05..0.05) | <0.05 (-0.05..0.10) |
| -35 | <0.05 (-0.00..0.10) | 0.10 (-0.00..0.15) |
| -30 | <0.05 (-0.00..0.10) | 0.30 (0.20..0.35) |
| -25 | 0.10 (0.05..0.15) | 0.95 (0.85..1.05) |
| -20 | 0.10 (0.05..0.15) | 3.65 (3.55..3.75) |
| -15 | 0.30 (0.25..0.35) | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| -10 | 0.85 (0.80..0.95) | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| +0 | no 10 % point: PER 40 % at +12 dB above the no-line threshold | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| +5 | no 10 % point: PER 72 % at +33 dB above the no-line threshold | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| +10 | no 10 % point: PER 96 % at +33 dB above the no-line threshold | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| +20 | no 10 % point: PER 100 % at +33 dB above the no-line threshold | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| +30 | no 10 % point: PER 100 % at +33 dB above the no-line threshold | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| +40 | no 10 % point: PER 100 % at +33 dB above the no-line threshold | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| +50 | no 10 % point: PER 100 % at +33 dB above the no-line threshold | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| +60 | no 10 % point: PER 100 % at +33 dB above the no-line threshold | no 10 % point: PER 100 % at +33 dB above the no-line threshold |

## Variant cfo0: both carrier offsets 0 (line exactly on the signal's DC after derotation)

| line (dBc) | QPSK 1/2 (no-line 1.9 dB) | 64-QAM 5/6 (no-line 17.4 dB) |
|---|---|---|
| -30 | <0.05 (-0.05..0.05) | 0.30 (0.20..0.35) |
| -20 | 0.10 (0.05..0.15) | 3.90 (3.80..3.95) |
| -10 | 0.90 (0.85..0.95) | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| +0 | 2.80 (2.65..2.90) | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| +10 | no 10 % point: PER 100 % at +33 dB above the no-line threshold | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| +26 | no 10 % point: PER 100 % at +33 dB above the no-line threshold | no 10 % point: PER 100 % at +33 dB above the no-line threshold |
| +55 | no 10 % point: PER 100 % at +33 dB above the no-line threshold | no 10 % point: PER 100 % at +33 dB above the no-line threshold |

## Conclusion
No DC removal exists in either receiver (grep `cpp/src/rx`, `cpp/tools/rx_chain.h`, `analysis/rx_v1.py`: the filters, decimator and blanker have unit DC gain and no
high-pass; the only constant-offset handling is the equaliser's `OFFSET_LS` / `OFFSET_POST` of `rx_v1`, off by ADR 0021 and not ported to C++; the blanker's
detector looks at a side band, not at DC). A line at the receiver's DC therefore acts like an in-band tone (cfo0: a constant added to every symbol, so the
signal-to-line ratio is minus the dBc value). The receiver starts to lose where the TX-side study of 0089 said it does, now in absolute terms of the signal:
64-QAM 5/6 loses 0.1 dB at -35 dBc, 0.3 dB at -30, 1 dB at -25, 3.7 dB at -20 and has no 10 % point at -15 dBc or above; QPSK 1/2 loses 0.1 dB at -25 .. -20
dBc, 0.3 dB at -15, 0.9 dB at -10 (2.8 dB at 0 dBc with the line on the signal's DC), has a PER floor of 40 % at 0 dBc and decodes nothing from +10 dBc on
(header failures, then no detection). The carrier offset of the two stations (line at minus the CFO instead of on the signal's DC) makes no measurable
difference below 0 dBc. Consequence for the HAT: its own DC (+26 dBc at the QPSK 1/2 threshold, about +6 dBc at the 64-QAM 5/6 threshold) and the uncorrected
TX line (+55 / +35 dBc) are all far beyond the limit: with the receiver as it is, every one of them costs the whole link (PER 100 % up to Es/N0 +33 dB
above the threshold), not a fraction of a dB. A DC handling in the receiver (or in the I/O boundary; the line is constant, so a DC blocker / mean subtraction
is cheap) is needed, and it must reduce the line by roughly 26 + 25 = 51 dB for QPSK 1/2 (own DC) and 6 + 35 = 41 dB for 64-QAM 5/6 (own DC), more for the
uncorrected TX line (55 + 25 = 80 dB for QPSK, 35 + 35 = 70 dB for 64-QAM) to stay below 0.1 dB. Not studied: the real SX1255 DC varies with gain, temperature and
time, and a blocker next to the signal's own DC energy (the signal has spectral content at 0 Hz at the carrier) was not simulated: that is the next step.

