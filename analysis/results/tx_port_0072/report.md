# C++ TX chain against the Python builder (task 0072 item 5f, parts i and ii)

Bursts: 3,000,000 (2,820,130 with payload, 179,870 header-only / ACK), 32,808,181,257 payload and 1,092,000,000 header coded bits, 238,989,623,448 samples compared. Wall time 1607.9 s (1865.81 bursts/s on 54 jobs; CPU Python 66031.8 s, C++ checker 18982.3 s). Params {"cases": 3000000, "chunk": 50, "seed": 72005, "jobs": 54}.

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

Largest errors relative to the RMS of the compared array (bound 1e-5): base_symbols 5.96e-08, payload_symbols 9.01e-08, pilot_stage 4.58e-08, samples 6.78e-07.

Integer stages (coded header bits, coded payload bits, BurstInfo) are compared exactly; symbols and samples are float32 against Python float64.

## What is compared and what is not

- Whole bursts only at pilot spacing 16: frame v1 fixes PILOT_SPACING = 16 (no header field, `build_burst` has no spacing argument). The random pilot spacings 8 / 16 / 32 / 72 are covered at the stage: in every case C++ `insert_pilots` of the data symbols (payload, or the header symbols of a header-only frame) at a random spacing against Python `frame_v1.insert_pilots(..., spacing=...)`.
- Payload lengths 1 .. 7936 B (about 20 % edge lengths at the codeword steps, the rest log-uniform), all 11 modes at all 3 payload symbol rates, random header fields (callsign of 1-8 characters in either case, dest, seq, version, flags, SINR byte, ACK bitmap).

Cases per pilot spacing: 8: 749577, 16: 750572, 32: 750443, 72: 749408.
Cases per kind: ack_only: 134897, ack_payload: 120156, data: 2699974, data_only_header: 44973.
Mode / rate combinations covered: 33 of 33 (smallest count 84793).

Case with the largest sample error: {"id": 2925808, "kind": "data", "has_payload": true, "mode": 7, "rate": 1, "n_user": 7935, "spacing": 72, "type": 0, "version": 5, "source": "L3A664", "dest": 45755, "seq": 1721, "ack": 0, "sinr": 17, "flags": 53, "user_seed": 2526217756}
