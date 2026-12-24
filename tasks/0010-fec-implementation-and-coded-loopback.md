# Task 0010 Implement the coded frame v1 and verify the coded thresholds on the loopback

Read ADR 0014 and `sim/fec_bcc.py` (reference simulation) first.

## Part 1: coding library (`modem/fec.py` or similar, new package)
- Encoder: K=7 code (133, 171 octal), 6 tail bits, puncturing patterns for 2/3, 3/4, 5/6 exactly as in `sim/fec_bcc.py`; pseudo-random bit interleaver with a fixed documented seed (same permutation rule as the simulation for the same length); Gray mapper for QPSK/16-QAM/64-QAM; exact max-log soft demapper; soft Viterbi decoder (vectorised NumPy is fine, numba optional; keep a plain reference implementation).
- Tests: known-answer vectors (encode a fixed input and compare with the simulation), puncture/depuncture round trip, noiseless decode, and AWGN packet error rate at the PER 10 % points of `sim/fec_K2000_thresholds.json` within 0.3 dB for at least QPSK 1/2, 16-QAM 3/4 and 64-QAM 5/6.
- Report decoding speed (frames per second for 250-byte frames per mode), to inform the platform choice.

## Part 2: frame v1 in the sounder / receiver
- Frame v1 per ADR 0014 and ADR 0015: preamble and coded header (22-byte header v1, QPSK 1/2) at the base symbol rate 14.15 ksym/s, then payload in the mode named in the header, at its own symbol rate and constellation, after a short training sequence; scrambled CRC-32 payload, pilots every 16 symbols; header-only ACK frame. Generator and receiver in the existing `sounder` / `analysis` structure (dual-rate parser: header first, then payload); frame v0 stays available. Payload content for tests: known PRBS-based bytes regenerable from the counter.
- Packets mode with all 11 modes of the ladder and symbol rates 28.3 / 14.15 / 7.08 ksym/s for the payload. Measure the header decode rate and the PER of the base-mode frames (header-only ACK and a 20-byte payload frame) versus SINR at 14.15 ksym/s, and the timing overhead of the mixed-rate burst.

## Part 3: coded loopback sweep (switch path `loopback`, as task 0007)
For at least QPSK 1/2, QPSK 3/4, 16-QAM 1/2, 16-QAM 3/4, 64-QAM 2/3 and 64-QAM 5/6, and for 250-byte and 20-byte payloads: sweep the SINR as in task 0007, at least 500 frames per point near the transition, and measure PER (CRC-32) versus the equalizer SINR and the header decode rate. Compare the SINR for PER 10 % and 1 % with the simulation (ADR 0014); report the implementation loss of the whole chain per mode. Also check one mode with a +-3 kHz carrier offset.

## Acceptance
Library with tests, frame v1 working over the loopback, the coded PER curves and the comparison table in `docs/test-plan.md`, ADR 0014 status updated, ROADMAP ticked.
