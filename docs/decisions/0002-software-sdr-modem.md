# 0002 Pure software SDR modem
Status: accepted, 2026-10-12

## Context
Chip modems (CMX7364 etc.) were studied. They limit the design to one function image (FSK or QAM), provide no multipath specification,
and fix the pilot density at about 11 %. A software modem allows free choice of pilots (1 per 16-72 symbols), equalizer and FEC.

## Decision
The modem is implemented in software on an SDR (I/Q) front end. Chip modems are set aside, not excluded for good.

## Consequences
We own synchronisation, DC/IQ-imbalance handling, AGC and TX/RX timing. Platform class (host computer, embedded, FPGA) is still open (M3/M4).
