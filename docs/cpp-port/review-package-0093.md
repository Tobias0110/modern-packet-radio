<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0093 (planning update 81)

For Matthias. Task `tasks/0093-update81-*.md`. The guides are style guide 3.7 and porting guide 3.5; neither was edited, nor
`testing-framework-reference-impl/`. Base: `f22de76`. Each part of the task has its own section.

## A. The SSID in the address (frame v1 header byte 19)

Owner, 2026-12-15: the SSID is part of the address, every SSID is an individual station. The destination hash is the CRC-16 of the canonical full
call; the sender's SSID code travels in frame v1 header byte 19 (the former reserved `flags` byte); item kind 3 is retired (reserved, never reused).
Specification: `docs/frame-v1.md` (table, section "The address with the SSID" with the **Redundancy check**). The Python side (callsign, frame_v1,
rx_v1, pack, aggregator, radiolink, session, native) is the reference; the C++ side changes only `frame/`, the generated constants and the vectors.

Reused: `cpp/tools/tx_burst_hash`, the differential checker `analysis/demod_port_0075.py`, the vector generators `tools/gen_cpp_*_vectors.py`,
`tools/gen_cpp_constants.py`. New: `SsidStatus` and `header_ssid_status` in `frame/header.*`, one test in `frame/header.test.cpp`.

### A.1 What changed in `cpp/`
| file | change |
|---|---|
| `src/frame/header.h/.cpp` | `Header::flags` -> `Header::src_ssid` (same byte 19, same width); `header_pack` returns `FIELD_TOO_WIDE` for a code above `MAX_SSID_CODE` (Python `Header.pack` raises `ValueError`); `header_unpack` copies the byte as it is; new `enum class SsidStatus { VALID, OUT_OF_RANGE }` with `status_name` / `status_succeeded` and `header_ssid_status(const Header&)` (Python `Header.address_ok`); comments on `dest` / `callsign_hash`: the hash is of the canonical full call, the canonicalisation is Python's |
| `src/forward.h` | `enum class SsidStatus : uint8_t;` (alphabetical, after `Span`) |
| `src/frame/header.test.cpp` | `src_ssid` default 0; new test "byte 19 is the sender's SSID code": 41 packs and unpacks, 42 is `FIELD_TOO_WIDE`, a received 0xC0 unpacks with `OUT_OF_RANGE`, the status names, `callsign_hash("OE3TEC-1")` against the Python value |
| `src/frame/header_block.test.cpp`, `src/rx/header_sweep.test.cpp`, `tests/*vectors*.cpp`, `tests/tx_stages.test.cpp` | field and JSON key renamed (`flags` -> `src_ssid`); the random header in `header_block.test.cpp` draws a valid code 0..41; `HeaderSweep` keeps byte 19 = 0xFF as a case (air data: the demodulator decodes any byte 19, the range is the link layer's check) |
| `tools/modem_server.h`, `modem_loopback.cpp`, `demod_port_check.cpp`, `tx_port_check.cpp` | the wire byte / JSON key of the tools renamed; its position in the TX_BURST request and the event is unchanged (`docs/cpp-port/modem-server-protocol.md`) |
| `generated/modem_constants.h/.json` | new `MAX_SSID_CODE` (41), and `OFFSET_BYTES` (2) and `ACK_FLAG` (0x8000) of `tnc/pack.py` for part D |
| `tests/vectors/tx_frame.json` | regenerated: the cases that had `flags` 1 / 255 / random now have `src_ssid` 1 / 41 / random 0..42 (header bytes 19-21 differ, payload digests unchanged); `rx_decode.json`, `tx_shape.json`: key renamed only (the values 58 / 253 in `rx_decode.json` come from headers with a broken CRC and are only unpacked) |

### A.2 Interpretations and deviations (for your review)
1. **The code range as a status, not an error, on receive.** Byte 19 is air data (style rule: never an abort for anything air data can reach). `header_unpack` stays as it was (it reports nothing but `crc_ok`); the link layer asks `header_ssid_status`. Today no C++ caller needs it (the C++ receiver hands headers to Python, which drops the burst); it is there for the `BurstTransceiver` step 1 (the receiver's own ACK: an OUT_OF_RANGE header is never answered).
2. **On send the range is an `Error` (`FIELD_TOO_WIDE`)**, like `type` above 15: a sender holds the code from its own settings, so a wrong code is a failure of the caller's data, not air data; Python raises `ValueError` at the same point.
3. **`callsign_hash` is unchanged**: it hashes the text it is given. The canonical form (`-0` dropped, `-05` -> `-5`, upper case) is made by `tnc/callsign.py` `address()`; C++ receives hashes and codes (the task's rule). A C++ caller that hashes a text it did not get from Python must canonicalise first; none exists.
4. **No `bits 6-7` field.** The two upper bits of byte 19 are part of the code (a value above 41 is OUT_OF_RANGE), not a separate field; a later use would be a protocol change of its own.
5. **Not run here** (the task gives them to the main session): the slow sweeps `LayoutSweep` / `HeaderSweep` before and after, the Pi check, `a1_bench` in worker mode.

### A.3 Checks
- ASan + UBSan (`cpp/build.py test`, MODULE_SIMD vext): `modem_tests` 342 passed, 0 failed, 2 skipped (2,508,072 checks); second program 13 / 0 / 0. The new test "byte 19 is the sender's SSID code" 9 checks.
- Release (`cpp/build.py release`): `modem_tests --skip slow` 330 passed, 0 failed, 13 skipped.
- **The 597 TX burst hashes (`tx_burst_hash`) are identical** to the base `f22de76` (sha256 of the list `68a32072...2314f` both times): a station without an SSID sends the same samples.
- Differential checker (`analysis/demod_port_0075.py`): 3000 cases (seed 75077, chunk 20, release) PASS, 0 failures; 300 cases under ASan (seed 75078, chunk 10) PASS, 0 failures.
- Vectors: `gen_cpp_tx_vectors.py --check`, `gen_cpp_tx_shape_vectors.py --check`, `gen_cpp_constants.py --check` up to date; `tests/test_cpp_forward_h.py`, `tests/test_cpp_constants.py` pass.
- Not run (main session): `LayoutSweep` / `HeaderSweep`, the Pi check, `a1_bench` in worker mode.

Commits: `7ce810a` (Python), `cd6962f` (scripts, vectors), `68175a7` (documents), `fb7be8a` (C++), `983ccc3` (tests), and the one adding this package.

## B. The package of 2026-12-12 taken up (guides 3.7 / 3.5, design note, the rename)

Written by the porting agent for Matthias. Section A (the frame change in `cpp/src/frame/`) and the design questions are in the other sections of `review-package-0093.md`. Your three files (`cpp-style-guide.md`, `porting-guide.md`, `design-note-receiver-ack-20261212.md`) were not edited.

### B.1 The rename `Modem` -> `BurstTransceiver` (design note 9.4 table A)
Done (lines found by content; comment-only in C++, no build needed):
- `docs/cpp-port/threading-model.md` (3 places: sections 1, 6a twice), `docs/cpp-port/modem-server-protocol.md` (2), `docs/hardware/sx1255-tx-calibration.md` (4).
- `cpp/test_framework/test_framework.cpp` 73 (our copy), `cpp/src/tx/burst.cpp` 139, `cpp/src/rx/fused_filter.cpp` 71, `cpp/src/rx/blanker.cpp` (4 comments), `cpp/src/dsp/rate_adapter.cpp` 123, `cpp/tools/rx_chain.h` (2), `cpp/tools/modem_server.h` 4.
- `ROADMAP.md`: the current "Next after 0092" line only; the earlier "Next after" lines are history.
- **One occurrence not in your grep** (added by task 0092 after 2026-12-12): `cpp/src/rx/dc_remover.h` 29 ("the later Modem layer"): renamed as well.
- Decision sheet: section 39 (from the planning patch) already records the rename and the answers 7a-7c; the **Q4 row of section 2 is now marked superseded**; the entries of sections 27-38 stay as written.

**Left for you (the standing project rule: the folder `docs/cpp-port/testing-framework-reference-impl/` is never edited by us):** `testing-framework-reference-impl/README.md` line 125 ("inside a running `Modem`") and `testing-framework-reference-impl/test_framework.cpp` line 73 (comment "Modem test"). Our copy `cpp/test_framework/test_framework.cpp` carries the changed comment, so the two copies differ in that comment until you change yours.

Left as they are (table B and C of 9.4, records): tasks, review packages 0085-0090, `reply-*.md`, `for-matthias-20261205.md`, the decision-sheet entries of 27-38, ROADMAP lines 329 to 427, `style-guide-draft-20261018.md`, and the "Modem to client" / "Modem / sounder" / "Data Modem Application" / "Modem model" uses.

### B.2 Documents of design note section 10
Superseded text is marked, not deleted, in the records.
- `threading-model.md`: row "link layer" (the sender's ACK time-out until step 2; the receiver's ACK in the `BurstTransceiver`), the rules line (the ACK request queue), a paragraph on the cut with the step that moves each row (section 2); 2c "ACK build" (marked as the 0077 bench behaviour, the product path pointed to); section 3 (floor rule of 4.4 instead of `t_end + 14 ms`; `mdm_rx_note_own_tx` internal from step 2).
- `module-interface.md`: a note at the top; 3.0 rule 4 and Q4 marked superseded; `decode_ready` informational; the ACK event, the operating-state setters and the counters added as draft; 64-bit device sample time stamps; `mdm_rx_note_own_tx` internal from step 2; `mdm_status` marked pre-version-3.
- `decision-sheet-20261104.md`: Q4 row superseded (section 39 was in).
- `docs/tnc-design.md`: section 1 (the cut and the steps), section 6 requirement 2 (push callback contradicts style guide 7.2: marked), 6a item 3 (device samples; floor rule).
- `docs/product-kiss-tnc.md`: the exception of porting guide 7. `docs/decisions/0017-...md`: update line. `docs/hardware/sx1255-interface.md` section 6 (AGC policy in Python, the moment in the `BurstTransceiver`, step 4). `docs/hardware/hat-with-pa-review.md`: the switching is driven by the TX thread (step 2).
- `tnc/radio_ack.py`: the module docstring and the docstrings of `TxExchange` and `RxAssembly` only (specification of step 2 and of the receiver's ACK rule).
- Code comments citing the porting guide: "porting guide 8" -> 9 in `cpp/build.py` 28, `cpp/tools/i2s_file.h` 31, the five `tools/gen_cpp_*_vectors.py` and, not in your list, `tests/test_cpp_forward_h.py` 148; `cpp/src/rx/search.test.cpp` 78 "porting guide 7.4" -> "porting guide 8, item 5 (hardening)". No other citation of sections 7-9 exists in the code (the citations of porting guide 3 stay).
- `docs/cpp-port/README.md` lists the design note, the requirements file, `reply-20261212.md` and the new guide versions; `cpp/PORTING_NOTES.md` has the log entry linking the note. `docs/INDEX.md` is regenerated by the lead.
- Unchanged as your note says: ADR 0020, the frame definition, `performance-budget.md`.

### B.3 Scan: what guides 3.7 / 3.5 change for the existing code (cpp/src, cpp/tools)
Diff of 51e802c against the previous versions: style guide 3.6 / 3.7 (7.2 the class and its naming, operating state by calls; 7.3 configuration against operating state; renames in 8.2 and 9.3), porting guide 3.4 / 3.5 (new section 7 the cut; sections 7-9 become 8-10; pointers).

Checked and consistent (no change):
- No thread, mutex, host clock or Python call in `cpp/src` (7.1: DSP instances have no threads); threads live only in tool code (`cpp/tools/a1_bench.cpp`), which is temporary code under 3.4.
- Operating-state setters of instances (`Demodulator::set_v3b`, `set_dc_fit`, `IdleSearch::set_gate`) already read "for the next `demodulate()` calls": the takeover point of 7.2 for one unit of work. The publication without a lock is the layer's job.
- The decode queue (`rx/burst_queue.h`) is bounded, drops the oldest waiting burst and counts it: the 7.2 queue rule.
- Test-framework comment (9.3) renamed; no class or identifier called `Modem` exists in `cpp/`. The namespace `modem`, `modem_server` and `modem_loopback` keep their names (design note 9.3).

Fixed here: the comment renames and section citations of B.1 / B.2.

Open, as work for the next update (sizes are the porting agent's estimates):
1. **The ACK-requested flag constant is not generated** (porting guide 7, "protocol does not change for the port"): `ACK_FLAG = 0x8000` and `OFFSET_BYTES` live in `tnc/pack.py` and are not in `cpp/generated/modem_constants.h`. Step 1 (design note 4.2 rule 6) needs it: add to `tools/gen_cpp_constants.py` and the drift test. About 1 h; part of D of this task if it is done, else update 82. **Done in part A (see A.1).**
2. **Header field `flags` (byte 19) -> `src_ssid`** in `cpp/src/frame/header.*`: section A of this task (the address change), not a 3.7 / 3.5 finding.
3. **Time stamps as 64-bit device sample indices** (porting guide 7, last item): the library already works in sample indices (`stage_timing.h` takes an injected clock for benchmarks only); the places where the layer's events carry them are the layer's design. Check of `cpp/tools/modem_server.*` (host time in its messages) when it is replaced: part of the layer work, not a separate task.
4. **Operating state versus configuration (7.3):** the defaults of the scan block and the DC / V3b switches live in `cpp/tools/rx_chain.h`, and the layer takes them over as fields (reply-20261212 R1-b). Sorting every constructor argument of `create()` into configuration (sizes, capacities, rates) and operating state (switches) is a review of about 20 `create` signatures: about half a day, best together with the layer's settings snapshot (design question of C).
5. **Layer naming rule in new text:** "transceiver" alone must only mean the RF hardware. The docs of the I/O and the IQ loop use "simulated transceiver" for the loop's front end (allowed by 7.2); a grep of `docs/` for "transceiver" without the prefix is a 30-minute check at the next documentation pass (not done: none found in `cpp/`).

### B.4 Contradictions found between documents (reported, not resolved)
- `docs/tnc-design.md` section 6 requirement 5 and section 11 item 3 (and `docs/native-interface.md` / `docs/native-protocol.md`) still say the destination hash is of the base call without SSID. Section A of this task supersedes it; I marked only what section 10 lists (the other text is the A agent's, the planning update 42 decision is to be marked superseded there). **Done in part A: all four marked superseded.**
- The design note 9.4 says the decision sheet "entries at lines 209 and 214 stay as written"; line 294 (section 38, written 2026-12-13) also uses `Modem`. Treated as a record and left.
- Design note 10 lists `docs/INDEX.md` for the porting agent, the task text lets the lead regenerate it: not touched here.

## D. The receiver's ACK decision in C++ (step 1 of the cut; pure functions, no thread)

Specification: design note section 4 (rules 1-7 of 4.2, the table of 4.1, the content of 4.3, the timing of 4.4) and section 5, decisions 7a-7d;
Python reference `tnc/radio_ack.py` (`RxAssembly.ack_wanted`, `run_exchange`), `sounder/frame_v1.py` (`ack_for`, `address_hash`),
`analysis/rx_v1.py` (`ack_for_burst`), `tnc/hwprofile.py`. Reused: `frame/header.*` (`header_pack`, `callsign_hash`, `sinr_code`,
`header_ssid_status` of part A), `frame/payload.h` (`codeword_count`, `codeword_size`), `tx/burst.h` (`BurstBuilder`, the ACK is a header-only
burst of the same TX code), `cpp/tools/tx_burst_hash`, the vector-generator pattern of `tools/gen_cpp_*_vectors.py`. New: the module below.

**Home (waiting for your answer):** a new module directory `cpp/src/exchange/`, as the layer design proposes (`burst-transceiver-design.md` part 1,
part 8, questions 1, 2 and 13). Its question 1 proposes that the TX thread owns the answered table and calls `decide_ack`; nothing here depends on
that: the functions take the table and the settings as arguments and own no thread. **The home and the caller wait for your answer to C**; moving the
files later is a rename.

### D.1 What is new in `cpp/`
| file | content |
|---|---|
| `src/exchange/settings.h/.cpp` | `struct LocalCall { address_hash, base[8], ssid_code }`, `struct Settings` (ACKs on/off, header-only answered (7b), up to `MAX_LOCAL_CALLS` local calls with entry 0 the primary, minimum ACK delay, TA, late-ACK bound, answer expiry; all times in device samples). A plain value: no setter, no thread, no publishing. `check_settings()` = the checks the binding makes (style 7.3), in one place for the binding and the tests. `struct AckTiming`, `ack_timing()`, `ack_is_late()` (note 4.4) |
| `src/exchange/answer_table.h/.cpp` | `class AnswerTable`: `create(capacity)` (1..256, `Buffer` allocated once), `contains(header, now, expiry)`, `record(header, burst_end, expiry)`, `live()`, `evicted()` |
| `src/exchange/ack_decision.h/.cpp` | `struct AckCandidate` (note 4.1 inputs, one fixed record), `enum class AckStatus` (4 ANSWER values, 12 NO values, one per cause), `struct AckDecision { status, local_call, ack_dest }`, `decide_ack(candidate, table, settings)`, `ack_header(candidate, decision, settings)` (note 4.3), `enum class SourceAddressStatus` + `source_address(header)` (the hash of the full source call) |
| `src/exchange/*.test.cpp` | suites `ExchangeSettings` (6 tests), `AnswerTable` (6), `AckDecision` (11, one tagged `debug`) |
| `src/forward.h` | the nine new types, alphabetical |
| `generated/modem_constants.h/.json`, `tools/gen_cpp_constants.py` | `MAX_LOCAL_CALLS` (11) from `tnc/native_wire.py` (rule 3 and the `Settings` array). `ACK_FLAG`, `OFFSET_BYTES` came with part A |
| `tools/gen_cpp_exchange_vectors.py` -> `tests/vectors/exchange.json` (kind `exchange`, 183 kB), `tests/exchange_vectors.h/.cpp`, `tests/vectors.test.cpp` | the shared vector set, see D.4 |
| `tools/tx_burst_hash.cpp` | new option `--ack`: six ACK bursts made by `decide_ack` + `ack_header` + `build_burst` (with and without SSIDs): status, packed header, sha256 of the samples. The default output is unchanged |
| `tests/test_cpp_exchange_vectors.py` (pytest) | the file is the generator output, every status is covered with both answers and SSID cases, the divergences are the two causes of D.3, the stated bounds |

### D.2 Interpretations and deviations of note section 4 (for your review)
1. **Rule 3 on full-call hashes (task 0093 A).** The note says "the hash of the base callsign of a local call"; part A made the address the full call.
   `Settings` holds per local call the hash Python made (`frame_v1.address_hash`), so a later change of what is hashed needs no C++ change. No
   local call is hashed in C++.
2. **The ACK's source is the addressed local call, not the primary** (task A.3, `frame_v1.ack_for(..., source=addressed)`). Note 4.3 and section 5
   say "the primary base callsign"; `Settings` therefore carries base and SSID code of **every** local call (`LocalCall`), and `AckDecision.local_call`
   says which one was addressed.
3. **The ACK's destination is formed in C++** from the received source field and byte 19 (`source_address`): the field without surrounding white
   space, upper case, `-` and the SSID text when the code is not 0, hashed with the generated CRC of `callsign_hash`. It is pinned to Python by 241
   stored headers. **Deviation:** where Python's `tnc.callsign.address` re-canonicalises a received text (a source field that itself ends in `-0` or
   `-0N`, which no Python sender writes: `split()` gives a base without such a tail), the C++ hashes the text as received; 2 of the 241 cases and 1
   single case are marked `canonical_differs` and check the literal hash. Porting `address()` would put the canonicalisation into C++, which the
   task excludes.
4. **Rule 2 has five causes besides the CRC:** type not data; SSID code above 41 (part A: an invalid header, never acknowledged); a source byte
   above 0x7F (the destination cannot be formed; Python's `ack_for_burst` raises `UnicodeEncodeError` there, a Python defect for air data, noted
   here); a mode 11..14 or a length of at most 4 with a mode other than 15 (no payload, not header-only); a length of more than 16 codewords (the ACK
   bitmap has 16 bits; Python's `ack_bitmap` raises). All are statuses, never aborts (style 4.4/4.6). They are checked before rule 3, so the
   counter "not addressed to us" does not count them.
5. **Rule 4 tests the mode nibble = NO_PAYLOAD (15)**, as the note says ("mode id 15"); it decides alone (a header-only burst never reaches rule 5).
6. **Rule 6 needs codeword 0 with at least `OFFSET_BYTES` user bytes** (Python `pack.ack_requested`: a 1-byte codeword 0 never asks). The length comes
   from the header (`codeword_size(length, 0) - CRC_BYTES`), so the candidate carries only the first two user bytes. `ACK_FLAG` is the generated one.
7. **The answered table's key is the full source call as received** (the 8 bytes of the source field and byte 19), not its 16-bit hash: exact, no
   collisions, no CRC per lookup. The design document's wording "full source call hash" is replaced by this. "Oldest" = written longest ago (a
   write counter); a free or expired entry is used before a live one is evicted (`evicted()` counts those). Expiry is an argument (from `Settings`),
   because it depends on the minimum ACK delay, which is operating state.
8. **The status enum is `AckStatus` and the result `AckDecision`** (style 4.4: a result struct with a status); the design document called the enum
   `AckDecision`. `status_succeeded` = an ACK is to be sent.
9. **SINR values are `double`** (rx_v1 floats are float64; `sinr_code` rounds half up at quarter-dB steps, a float32 input could move a boundary).
10. **TA / 2 is rounded up** in device samples (never earlier than `HwProfile.ack_floor`). The earliest start is
    `burst_end + max(ceil(TA/2), min_ack_delay)`; "as soon as the decision is ready" is the caller's (the layer's) `max(that, ready)`.
11. **`check_settings`** is a C++ function the binding is to call (7.3); `decide_ack` itself only guards the array read (`fatal` for
    `n_local_calls` outside 1..11, unreachable from Python once the binding checks). `ack_header` for a decision that does not answer is a
    `MODULE_ASSERT` (call order).

### D.3 Rules 1-7 against `run_exchange` (note 4.2: "if the porting agent finds an exchange where they answer differently, it reports it")
251 transmissions in 58 exchanges (first transmission, header lost, ACK lost, repeats of subsets, retries to the limit, probes, 7b refusal,
interleaved sources, two sources with the same sequence alternating, 40 random-loss scenarios): **247 equal, 4 differ, two causes, both expected:**
- **3 x a single-codeword burst whose first transmission was not answered (header lost, or codeword 0 lost) and whose repeat loses codeword 0 again:**
  `run_exchange` answers every repeat whose header was seen (it knows it is a repeat); the rules find nothing in the table and refuse by rule 7 (one
  codeword). Effect: the sender waits for its time-out instead of an ACK with bitmap 0, then repeats; no data is lost (the ACK would have
  acknowledged nothing). Cost per such repeat: the time-out instead of the ACK slot, at least the margin m (10 ms in the product profile) plus the decode-time allowance of the sender, rare (two losses of
  codeword 0 in a row on a one-codeword burst).
- **1 x a burst without an ACK request (flag clear) whose codeword 0 is lost, with more than one codeword:** rule 7 answers (it cannot read the
  flag); `run_exchange` has no ACK slot for it. Effect: one ACK on the air that the sender ignores (39 ms of air, no goodput effect on this
  exchange; it occupies the channel). This is note rule 7 as written.
Goodput statement: neither changes the published loop rows (they use `run_exchange` / the Python link layer, not this code). If the first cause
should be closed, the rule-7 refusal for a single codeword could answer when the table has no entry and the burst is a repeat, which a receiver
cannot know: a question, not a change.

### D.4 Stated numbers (decision 7c and note 4.1; `tools/gen_cpp_exchange_vectors.py --bounds`)
- **Late-ACK bound: replaced in task 0094 C** (owner, 2026-12-16). The single number given here (53.21 ms = TA + ACK) and its caveat are
  replaced by a per-burst bound: the sender's own time-out `HwProfile.ack_timeout_for` (TA + ACK + m + max(0, g - TA/2), g = max(TA/2, min ACK
  delay, f x (1 + k))), computed with the receiver's decode model in `Settings`. The rule, the numbers and the checks are in
  `review-package-0094.md` section C.
- **Answer expiry** = 4 x (longest burst + its ACK time-out): longest burst = 7936 user bytes, mode 0 at 7.08 ksym/s = 9.708 s; **41.84 s =
  8032379 samples at 192 kS/s (6275296 at 150 kS/s)** for `pi4_batch_neon` (42.28 s for `pi4_hat150`, 39.06 s for `protocol`); with the minimum
  ACK delay at 500 ms unchanged for the Pi profiles (their expected decode time of that burst is longer). Longer is safe (a same-sequence burst of
  the same source within 42 s is a repeat in practice; the 16-bit sequence wraps far later).
- Both are `Settings` fields that Python derives with the device rate; the functions `late_ack_bound_s` / `answer_expiry_s` of the generator are the
  derivation until the binding has its own.
- The ACK has no listen-before-talk (ADR 0020): nothing here senses. Late ACKs are counted, not cut off (`ack_is_late` only reports).

### D.5 Checks
- **Bit identity of the ACK:** the packed ACK header of `ack_header` equals `rx_v1.ack_for_burst` / `frame_v1.ack_for` byte for byte in all 59
  answered single cases and all 202 answered exchange transmissions (with and without SSIDs, aux letter SSIDs, aliases, header-only, missing and
  clipped SINRs, payload not demodulated). The samples: `BurstBuilder` against `frame_v1.build_burst` for three ACK headers at every 16th sample:
  largest error 4.2e-7 of the RMS (bound 1e-5, as the TX shape vectors; float32 against float64, so not bit-equal as numbers). `tx_burst_hash --ack`:
  the six ACK headers made by `decide_ack` + `ack_header` are the bytes Python's `ack_for_burst` gives for the same bursts (checked once by a script),
  their sample digests pin the C++ samples for later changes; **the default `tx_burst_hash` output is unchanged** (597 lines, sha256 of the list
  `68a32072...2314f`, as in A.3).
- Vector set: 241 source addresses, 127 single bursts covering all 16 statuses with both answers and SSID cases, 58 exchanges (251 transmissions),
  3 ACK bursts, 16 timing rows; the C++ test `Vectors/.../exchange.json` 5896 checks. `gen_cpp_exchange_vectors.py --check` and
  `gen_cpp_constants.py --check` up to date.
- Planted faults (then restored): rule 7 with `< 1` instead of `<= 1`, and no table write: each fails the unit suite and the vector test.
- ASan + UBSan (`cpp/build.py build --build-dir cpp/build-0093d`, MODULE_DEBUG, vext): `modem_tests --skip slow` **366 passed, 0 failed,
  2 skipped** (2,514,391 checks); the 23 new tests (6,318 checks with the exchange vector file) all pass. Release (`cpp/build.py release
  --build-dir cpp/build-0093d-rel`): `modem_tests --skip slow` **353 passed, 0 failed, 14 skipped** (2,514,332 checks).
- pytest (`--basetemp ~/.cache/pytest-0093d`): `test_cpp_exchange_vectors.py`, `test_cpp_forward_h.py`, `test_cpp_constants.py`,
  `test_spdx_headers.py`: 22 passed.
- **Not touched: `rx/`, `frame/`, the chain and the worker path** (no chain change; the decision is not called by any receiver code yet). So the
  slow sweeps, `a1_bench` in worker mode and the Pi check do not apply to D (the verification agent runs them for A and E).
