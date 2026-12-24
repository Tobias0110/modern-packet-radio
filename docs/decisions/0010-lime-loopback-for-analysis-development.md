# 0010 Use LimeSDR TX+RX loopback to develop the analysis and receiver
Status: accepted, 2026-10-13

## Context
The Lime transmits and receives at the same time; TX and RX share one board and one reference clock, so they hear each other without a cable. Only one Lime is available, and over-the-air tests need a second receiver (RTL-SDR, HackRF).

## Decision
First recordings for the analysis and receiver (task 0002) come from the Lime loopback (task 0004): high-quality 12-bit RX, no carrier or sample-clock offset between TX and RX, controllable level.
Carrier offset is injected with a deliberate TX/RX frequency difference; sample-clock offset and multipath are injected in software. Over-the-air recordings with RTL-SDR/HackRF follow.

## Consequences
The receiver pipeline can be validated before field tests. Loopback does not test oscillator behaviour of independent radios; that is covered by the later RTL-SDR/HackRF recordings.
