# 0019 Base mode at 7.075 ksym/s (amends ADR 0014 and ADR 0015)
Status: accepted by the owner, 2026-10-17

## Context
ADR 0014 fixed the base mode as QPSK 1/2 at 14.15 ksym/s. The owner now wants the more robust variant, QPSK 1/2 at 7.075 ksym/s (labelled 7.08 ksym/s; 226.4 kS/s / 32), for preamble, header, header-only ACK and base-mode frames. This also removes the objection against 7.08 k payloads of the freeze checklist: the header is no longer the weakest link.

## Decision
- Preamble (Frank 8x8, 64 symbols), header block (196 symbols), header-only ACK and the base mode (QPSK 1/2) run at 7.075 ksym/s. Payload rates stay 28.3 / 14.15 / 7.075 ksym/s. Equal-power segments as before: the header has 3 dB more Es than a 14.15 k payload and 6 dB more than a 28.3 k payload.
- Range: the design threshold of the base mode, Es/N0 4.6 dB, corresponds to about -2.2 dB SNR in the 34 kHz reference bandwidth (about +0.8 dB at 14.15 k, about +3.8 dB at 28.3 k): 3 dB more range than the 14.15 k base mode.
- Timing (symbol time): preamble 9.0 ms, header block 27.7 ms, header-only ACK 36.7 ms; a 20-byte base-mode frame about 72 ms; the fixed cost of a data burst (preamble + header + training) about 38-42 ms; an exchange with ACK and turnarounds about 85 ms, against about 47 ms at 14.15 k.

## Cost (simulation, `sim/README_fading.md`, OLLA controller, 2 kB bursts)
Goodput at high SNR drops by about 10-14 % (100 km/h: 66 -> 58 kbps at 35 dB, 54 -> 46 kbps at 30 dB, 35 -> 31 kbps at 25 dB; 4 kB bursts lose 9-10 %). The base-mode-only goodput halves (12.7 -> 6.4 kbps). The gain is range: at 5 dB peak-power SNR in fading the link still delivers 1.7-2.8 kbps where the 14.15 k base mode delivers 0.2-0.8 kbps (mostly nothing), and at 15 dB the 7.075 k base is better (12.9 against 9.0 kbps at 100 km/h) because the 14.15 k base is at its limit there.

## Consequences
- Receiver: CFO hypothesis grid at most about 3 kHz apart (the preamble is now only about 8.5 kHz wide), header chain at 32 samples/symbol; task 0012 part 2 implements it and updates `docs/frame-v1.md`, ADR 0014/0015 references, the simulation tables and the base-mode and ACK loopback sweeps.
- Mitigations if the cost matters later (not part of v1): bursts of 4 kB or more; a second, faster header rate with its own preamble that the receiver searches in parallel (v2, new frame type).
