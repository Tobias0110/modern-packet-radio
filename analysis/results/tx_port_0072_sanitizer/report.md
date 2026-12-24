# C++ TX chain against the Python builder (task 0072 item 5f, parts i and ii)

Bursts: 100,000 (94,021 with payload, 5,979 header-only / ACK), 1,075,480,817 payload and 36,400,000 header coded bits, 7,840,350,184 samples compared. Wall time 1076.9 s (92.86 bursts/s on 2 jobs; CPU Python 788.2 s, C++ checker 1348.6 s). Params {"cases": 100000, "chunk": 20, "seed": 72005, "jobs": 2}.

Result: **PASS**: bursts with any mismatch 0.

| stage | mismatching bursts |
|---|---|
| cpp_error | 0 |
| header_bits | 0 |
| payload_bits | 0 |
| base_symbols | 0 |
| payload_symbols | 0 |
| pilot_stage | 0 |
| samples | 0 |
| info | 0 |

Largest errors relative to the RMS of the compared array (bound 1e-5): base_symbols 5.96e-08, payload_symbols 8.82e-08, pilot_stage 4.12e-08, samples 6.62e-07.

Integer stages (coded header bits, coded payload bits, BurstInfo) are compared exactly; symbols and samples are float32 against Python float64.

## What is compared and what is not

- Whole bursts only at pilot spacing 16: frame v1 fixes PILOT_SPACING = 16 (no header field, `build_burst` has no spacing argument). The random pilot spacings 8 / 16 / 32 / 72 are covered at the stage: in every case C++ `insert_pilots` of the data symbols (payload, or the header symbols of a header-only frame) at a random spacing against Python `frame_v1.insert_pilots(..., spacing=...)`.
- Payload lengths 1 .. 7936 B (about 20 % edge lengths at the codeword steps, the rest log-uniform), all 11 modes at all 3 payload symbol rates, random header fields (callsign of 1-8 characters in either case, dest, seq, version, flags, SINR byte, ACK bitmap).

Cases per pilot spacing: 8: 25086, 16: 24896, 32: 25020, 72: 24998.
Cases per kind: ack_only: 4433, ack_payload: 4001, data: 90020, data_only_header: 1546.
Mode / rate combinations covered: 33 of 33 (smallest count 2753).

Case with the largest sample error: {"id": 83591, "kind": "data", "has_payload": true, "mode": 4, "rate": 1, "n_user": 64, "spacing": 8, "type": 0, "version": 1, "source": "HSI8ANR/", "dest": 55836, "seq": 49024, "ack": 0, "sinr": 112, "flags": 7, "user_seed": 2724782581}
