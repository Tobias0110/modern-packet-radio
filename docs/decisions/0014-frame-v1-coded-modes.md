# 0014 Frame format v1 and coded mode ladder (proposed)
Status: accepted, 2026-10-16 (simulation results in `sim/fec_*`; confirmed by task 0010 on the cabled loopback: the full receiver loses 0.2-0.5 dB at PER 10 % for 250-byte frames, inside the equalizer allowance; `docs/test-plan.md`); base mode decided 2026-10-16. The header is the 22-byte header v1 of ADR 0015 at the base rate (`docs/frame-v1.md`); the base rate is now 7.075 ksym/s (ADR 0019 amends the 14.15 k base mode below).

## Context
Task 0007 showed the uncoded receiver follows theory within 0.55-1.1 dB (equalizer loss) and that an uncoded QPSK header needs about 12.5-13 dB Es/N0. The announce and ACK frames of ADR 0003 therefore need forward error correction, as do all data modes. The coded thresholds of the earlier simulations were taken from the CMX7364 data sheet; here they come from our own simulation.

## Decision (proposal)
- Code: K=7 convolutional code (133, 171 octal), 6 zero tail bits, punctured to 2/3, 3/4 and 5/6 (802.11 patterns), soft-decision Viterbi, a pseudo-random bit interleaver over the codeword, Gray mapping with exact max-log soft demapping. Chosen for simplicity and proven behaviour at packet sizes of 20-500 bytes. LDPC may later gain one or two dB at 2000-bit blocks (general knowledge, not measured here) and is a later optimisation.
- Mode ladder after removing the dominated mode 64-QAM 1/2 (threshold = Es/N0 for 10 % packet error, 250 byte, AWGN, ideal receiver; design = threshold + equalizer loss 0.6 / 0.75 / 1.05 dB for QPSK / 16-QAM / 64-QAM + 1 dB margin):

| Mode | bits/symbol | PER 10 % | PER 1 % | design threshold | info rate at 28.3 ksym/s (pilots 1 in 16) |
|---|---|---|---|---|---|
| QPSK 1/2 | 1.00 | 3.04 dB | 4.02 | 4.6 dB | 26.6 kbps |
| QPSK 2/3 | 1.33 | 4.81 | 5.60 | 6.4 | 35.5 |
| QPSK 3/4 | 1.50 | 5.60 | 6.50 | 7.2 | 40.0 |
| QPSK 5/6 | 1.67 | 6.55 | 7.25 | 8.2 | 44.4 |
| 16-QAM 1/2 | 2.00 | 8.83 | 10.00 | 10.6 | 53.3 |
| 16-QAM 2/3 | 2.67 | 10.83 | 11.83 | 12.6 | 71.0 |
| 16-QAM 3/4 | 3.00 | 11.90 | 12.94 | 13.7 | 79.9 |
| 16-QAM 5/6 | 3.33 | 13.10 | 14.04 | 14.9 | 88.8 |
| 64-QAM 2/3 | 4.00 | 16.15 | 17.18 | 18.2 | 106.5 |
| 64-QAM 3/4 | 4.50 | 17.48 | 18.59 | 19.5 | 119.9 |
| 64-QAM 5/6 | 5.00 | 18.75 | 19.52 | 20.8 | 133.2 |

  20-byte frames (announce, ACK) need about 1-1.5 dB less (K=160 results in `sim/fec_K160_thresholds.json`: QPSK 1/2 at 1.98 dB for PER 10 %). Halving the symbol rate (14.15, 7.08 ksym/s) adds 3 dB per step for the same mode. These agree with the CMX7364 data-sheet thresholds used before (64-QAM 0.83 at 21.2 dB against 20.8 dB here).
- Interleaver: the language-neutral xorshift32 Fisher-Yates permutation of ADR 0018 (`modem.fec.interleaver`).
- Header: the 17-byte header of frame v0 (callsign in clear, counter, mode id, payload length, CRC-16) coded with QPSK 1/2 at the symbol rate of its burst; it must be at least as robust as the weakest payload mode (QPSK 1/2: 2.0 dB for PER 10 % at this size).
- Payload: public scrambler, CRC-32, aggregated AX.25 frames in codewords of at most about 500 bytes (the PER grows with the block size; several codewords per burst); pilots every 16 symbols (BPSK, corner amplitude, may be reduced later), preamble Frank 8x8 as in v0.
- Mode selection: use a mode when the equalizer SINR is at least its design threshold; step up only with an extra 1.5 dB hysteresis; verify with measured PER.
- **Base mode (decided by the owner, 2026-10-16): the more robust variant, QPSK 1/2 at 14.15 ksym/s** (design threshold Es/N0 4.6 dB, which is about 0.8 dB SNR in the 34 kHz reference bandwidth; the 28.3 ksym/s variant would need about 3.8 dB). It is used for every header, for broadcast/UI/beacon traffic and as the fallback after any loss. A slower variant (7.08 ksym/s, 3 dB more range) may be added later as an optional beacon mode; it is not the base mode.

## Consequences
Net throughput on the ALPINE channel with this ladder and ideal rate adaptation: 14.6 / 27.4 / 45.8 / 67.3 / 86.9 / 96.3 kbps at 10 / 15 / 20 / 25 / 30 / 35 dB peak-power SNR (earlier ladder from the data sheet: 10.7 / 20.3 / 35.5 / 55.7 / 74.6 / 87.2); STRESS: 13.4 / 25.3 / 41.6 / 61.9 / 79.2 / 87.5. Frame time is long for the low modes (250 byte at QPSK 1/2 about 71 ms), longer than the coherence time of a fast mobile (31 ms at 100 km/h, 2 m); pilots every 16 symbols track the channel, and mobile operation should use shorter codewords.
