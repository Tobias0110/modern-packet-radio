# Task 0012 Freeze frame v1: interleaver and field definitions

Read ADR 0018, `docs/frame-v1-freeze-checklist.md` and `docs/frame-v1.md`.

## Part 1: interleaver (approved direction)
Replace `modem.fec.interleaver` by the definition of ADR 0018 (`sim/interleaver.py`); keep a plain pure-Python/NumPy implementation of the same integer algorithm (no NumPy generator). Tests: the vectors of `sim/interleaver_vectors.json` (first 16 entries and SHA-256 for n = 2, 16, 100, 1024, 2012, 4012, 8016), inverse permutation round trip, a noiseless encode/decode round trip for all modes. Update the docstrings, `docs/frame-v1.md` and ADR 0014 (remove the NumPy statement); `sim/fec_bcc.py` already supports the new permutation (`PERM_SOURCE = "xorshift"`), make it the default there too. Then re-run the AWGN PER check of `sim/interleaver_check.py` through `modem.fec` (PER 10 % points within 0.3 dB of the earlier results) and the coded loopback sweep for QPSK 1/2, 16-QAM 3/4 and 64-QAM 5/6 (250 bytes); no change is expected.

## Part 2: field definitions and base rate (accepted by the owner 2026-10-17)
Implement: SINR report encoding round((SINR dB + 10) x 4), 255 = none; ACK semantics (ACK frame: sequence field = acknowledged data burst, bytes 16-17 = bitmap of correctly received codewords, bit 0 = codeword 0; data frame: bytes 16-17 = 0); and the **base symbol rate 7.075 ksym/s** of ADR 0019 for preamble, header, ACK and base mode (32 samples/symbol at 226.4 kS/s); all three payload rates stay in the ladder.
Receiver points that change with the narrower base signal (about 8.5 kHz wide): the CFO hypothesis grid of the preamble search must be at most about 3 kHz apart (it was 0, +-5, +-10 kHz for a 17 kHz wide preamble) while still covering at least +-12 kHz; the header chain runs at 32 samples/symbol; the quiet-gap and power-edge detector windows stay as they are. Update `docs/frame-v1.md` (layout, timing table, open issues), `sounder/frame_v1.py`, `analysis/rx_v1*.py`, the simulation tables, the tests (CFO +-5 / +-10 / -11.5 kHz at the new rate, all modes), and re-run the loopback sweeps for the base mode (20 bytes) and the header-only ACK at 7.075 ksym/s and for the three reference modes (250 bytes at 28.3 ksym/s, unchanged payload; their headers now have 6 dB more Es).

## Acceptance
Tests pass, documents updated, sweep results recorded in `docs/test-plan.md`, ADR 0018 status updated, checklist items marked.
