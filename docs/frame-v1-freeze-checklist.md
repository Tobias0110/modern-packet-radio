# Frame v1 freeze checklist (before the long on-air tests)

Principle: every element that the receiver cannot work around must be defined independent of any library and final before the coded on-air campaigns; a later change means frame v2 and new campaigns. The sounder v0 measurements (channel statistics) do not depend on any of this. Decisions of the owner, 2026-10-17: items 2, 3 and 5 accepted as recommended; item 4 decided differently (base mode 7.08 ksym/s, ADR 0019); item 1 follows the owner's instruction to define a portable interleaver first.

| # | Element | State | Recommendation |
|---|---|---|---|
| 1 | Interleaver | DONE 2026-10-17 (task 0012 part 1): `modem.fec.interleaver`, vectors in tests; NumPy-specific before | language-neutral xorshift32 Fisher-Yates (ADR 0018), verified, implement in task 0012 |
| 2 | SINR report field (header byte 18) | ACCEPTED, DONE (task 0012 part 2: `sinr_code` / `sinr_from_code`) | unsigned 0.25 dB steps from 0 dB would not express negative SINR although the base mode works near 0 dB; value = round((SINR dB + 10) x 4), range -10 .. +53.5 dB (code 254), 255 = no report |
| 3 | ACK semantics (bytes 11-12 and 16-17) | ACCEPTED, DONE (task 0012 part 2: `ack_for`, `ack_bitmap`; needed a CRC-32 per codeword, see `docs/frame-v1.md`) | ACK frame: sequence field = sequence number of the acknowledged data burst; bytes 16-17 = bitmap of the correctly received codewords, bit 0 = codeword 0; unused bits 0. Data frame: bytes 16-17 = 0 (reserved, piggy-backed acknowledgements are a v2 topic). The SINR report in an ACK refers to the acknowledged burst (payload SINR, header SINR if there was no payload) |
| 4 | Base symbol rate | DONE (task 0012 part 2); decided by the owner: **7.075 ksym/s (labelled 7.08 k)** for preamble, header, ACK and base mode (ADR 0019) | header, preamble and ACK always at 7.075 ksym/s (32 samples/symbol at 226.4 kS/s); payload rates 28.3 / 14.15 / 7.075 ksym/s all stay in the ladder, and the header is now never the weakest link (it has 3 or 6 dB more Es than a 14.15 / 28.3 k payload). Cost: about 10-14 % goodput at high SNR (ADR 0019) |
| 5 | Code | ACCEPTED (nothing to implement: BCC stays) | frame v1 = K=7 BCC; an LDPC code (possibly 1-2 dB better at these block sizes) would be v2 |
| 6 | Pilots, preamble, training, header layout, CRCs, Gray maps, puncturing patterns, scrambler offsets | defined by formula or table (`docs/frame-v1.md`) | keep as they are |
| 7 | Callsign field | 8 bytes ASCII, space padded (ADR 0008) | keep; SSID allowed as part of the 8 characters |
| 8 | Header pilot design, pilot spacing 16, corner amplitude | fixed | keep for v1 |

After the owner's decisions on 2-5 the tasks are: implement the interleaver and the field definitions in `modem/fec.py` and `sounder/frame_v1.py` (task 0012), update `docs/frame-v1.md`, re-run the coded loopback sweep for two or three modes (no change expected), then start the coded on-air phases.

Status 2026-10-17: items 1-5 are implemented in code, tests and `docs/frame-v1.md` (task 0012 parts 1 and 2). Remaining before the coded on-air campaigns: the loopback sweeps on the hardware (task 0012 acceptance) and the owner's review of the per-codeword CRC-32 (frame-v1 definition change, `docs/frame-v1.md`).
