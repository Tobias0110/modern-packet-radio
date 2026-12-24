# Task 0095 B: Python follows C++ on invalid payload modes

Redundancy check: no protocol change (no field, key or message added or changed; the C++ rule and the wire format are untouched; only the Python
receiver reference now applies the rule that the C++ `decide_ack` already had).

## The rule (C++ `cpp/src/exchange/ack_decision.cpp`, rule 2, status `NO_PAYLOAD_INVALID`)
`header_only = (mode id == 15)`; refused when `!header_only && !header_has_payload(h)`, with `header_has_payload = mode != 15 && mode < 11 && length > 4`
(CRC_BYTES = 4). So a burst is refused when it is not mode id 15 and has mode id 11 .. 14 (the ladder ends at 10), or a payload length of 0 .. 4.
Mode id 15 is header-only whatever its length (the C++ does not look at the length there; the probe and ACK form is mode 15, length 0).
The refusal comes after `no_header`, `ssid_invalid`, `source_not_ascii` and before `payload_over_capacity` (same order as C++).

## What changed
| place | before | now |
|---|---|---|
| `analysis/rx_v1.py` `ack_refusal(rec)` | a burst with mode 11 .. 14 or length <= 4 had `has_payload` False and was answered as header-only (header-SINR ACK) | cause **`payload_invalid`**: `ack_for_burst` returns None and counts it in `rx_v1.ACK_REFUSED["payload_invalid"]` (the lower-case name of `NO_PAYLOAD_INVALID`) |
| `rx_v1.receive` | no payload stage for such a burst (`has_payload` False): nothing is decoded or delivered | unchanged (it never delivered such a burst; delivery needs `has_payload`) |
| `tools/gen_cpp_exchange_vectors.py` | 'mode 12 with a length' and 'mode 6 with length 4' only | 7 single cases added (below) |
| `tests/test_cpp_exchange_vectors.py` | checked only that the file is the generator output | Python `ack_refusal` is checked against the committed status of every single case; boundary tests |

Places checked and not changed: `tnc/radio_ack.py` (`RxAssembly.ack_wanted(probe=True)` is the header-only rule: the sender builds only mode 0 .. 10 data
bursts or mode 15 probes; `run_exchange` has no air data to refuse), `tnc/radiolink.py` (simulated channel, header-only = `burst.probe` / `ping`),
`sounder/frame_v1.py` (`Header.has_payload` is the C++ `header_has_payload`, already the same predicate; `NO_PAYLOAD = 15`), `sim/iqloop` (the two
modems are the C++ `modem_server`, so rule 2 was already the C++ one; `has_payload` there is the sender's own flag: header-only = probe / ACK).
Other `analysis/` scripts that read `h.has_payload` only select bursts for statistics and do not answer.

## Vector cases (single bursts; both sides read the same `cpp/tests/vectors/exchange.json`)
| case | header | status |
|---|---|---|
| mode 12 with a length (existing) | mode 12, length 304 | NO_PAYLOAD_INVALID |
| mode 6 with length 4 (existing) | mode 6, length 4 | NO_PAYLOAD_INVALID |
| mode 11 with a length (new) | mode 11 | NO_PAYLOAD_INVALID |
| mode 14 with a length (new) | mode 14 | NO_PAYLOAD_INVALID |
| mode 11 with length 0 (new) | mode 11, length 0 | NO_PAYLOAD_INVALID |
| mode 6 with length 0 (new) | mode 6, length 0 | NO_PAYLOAD_INVALID |
| mode 10 (the last valid) with a length (new) | mode 10 | ANSWER_FLAG |
| mode 6 with length 5, accepted (new) | mode 6, length 5, one user byte in codeword 0 | NO_FLAG_CLEAR (valid payload: not refused; one byte leaves no room for the offset, so no flag) |
| mode 15 with a length is still header-only (new) | mode 15, length 300 | ANSWER_HEADER_ONLY |
| header-only to the primary / aux / alias (existing) | mode 15, length 0 | ANSWER_HEADER_ONLY |

Regeneration with `python3 tools/gen_cpp_exchange_vectors.py`: **no existing vector changed** (all 127 earlier single cases identical by name and content, all
other sections identical; 7 single cases appended before the random ones, the branch counts differ only by the new cases). C++: `modem_tests --suite Vectors`
(release build): 17 passed, 0 failed, exchange.json 134 single bursts (10973 checks). Python: `tests/test_cpp_exchange_vectors.py` 17 passed.
Python-side check: `ack_refusal` equals the cause of the committed status for every single case with a good CRC and type data, and None for every later rule.

## No published row sends such a burst
`analysis/results/update83_0095/check_published_rows.py` (run output):
- the sender's rate ladder is `fec.MODES` = 11 modes (ids 0 .. 10); `Header.pack` is only given `opt.mode` of that ladder, probes and ACKs use id 15 with length 0;
- the smallest data burst of any transfer is a 1-byte frame: `tnc.pack.n_user_for([1])` = 5 bytes, payload length 9 (> 4);
- over every committed loop table with a `modes` column (36 `table.json` files, 18356 rows, including the published `h4_rerun_0091/table_hat150_v3b_104096`
  with 720 rows of sizes 1 B .. 1 MB and `h4_rerun_0091/table_hat150_v3b`), the mode ids of the data bursts are 0 .. 10 in every file; none is 11 .. 14.
The published table therefore changes in no row (the loop's receivers are the C++ modems, which refused such bursts before; Python's `rx_v1` is not in that path).
