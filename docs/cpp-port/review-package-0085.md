<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0085 (guides 3.2: status-code table, the 69-site abort audit, signatures, the remaining style rules, test-side leftovers)

For Matthias. Planning update 73, task `tasks/0085-update73-library-side-status-codes-aborts-style-rules-and-1h-hat-run.md`, against
`cpp-style-guide.md` and `porting-guide.md` version 3.2 and `reply-20261205b.md`. Everything here is bit-identical to the base (`ae4d744`):
the C++ vectors, the 597 TX burst hashes and the 144-exchange hash (section 7). Every reading of a rule where the guide leaves a choice is
marked **Interpretation** and collected again in section 8; the questions for you are in section 9.

Reused: `review-package-0081.md` section 4 (status-code table rows 1-3), `review-package-0083.md` (doubtful sites, `\u`), `cpp/test_framework/`
(`assert_aborts`, tags), `tools/demod_port_check` and `analysis/demod_port_0075.py` (differential checker), `analysis/results/refactor_pi_0081/`
(Pi reference numbers).

| commit | section | what |
|---|---|---|
| `965dea3` | E | `hat-datasheet-notes.md` section 4 checked against the 74LVC1G74 datasheet (not a C++ change) |
| `08a43f3` | C | PRBS-9 table at compile time |
| `d1e8b0c` | C | `FuncPointer<Signature>` |
| `a7cc43d` | C | `String::clone()` |
| `420e0fe` | D | `--list` with tests a tag skips |
| `ea6f9f6` | A | status-code table, `status_name` / `status_succeeded` / `succeeded()` |
| `23be07c` | B (F1/F2) | the receiver's SINR re-encodes the decoded bits; no TX encoders on the receive path |
| `0fc727a` | B | the 69 sites become `fatal` / `MODULE_ASSERT`, signatures, abort tests |
| `c6cc310` | C | `Matrix` / `MatrixSpan`; `small_linalg` and the equaliser's scratch on views |
| `7dcd712` | C | the `BurstBuilder` keeps the render state |
| `84e8961` | C | implicit `Span<T>` -> `Span<const T>`; `to_const()` removed |

## 1. Status-code table (item A; style guide 4.4)

| former error | where | now | success values (written at the enum) |
|---|---|---|---|
| `DEGENERATE` of the equaliser (`eq_train`, `eq_train_select`, `eq_press`) | `rx/equalizer.h` | `EqStatus {TRAINED, NOT_TRAINABLE}` in `EqFit`, `EqSelection` and the new `EqPress` | `TRAINED` |
| clock grid "no grid point could be evaluated" | `rx/clock_grid.h` | `ClockGridStatus {ESTIMATED, SKIPPED, NOT_ESTIMABLE}` | `ESTIMATED`, `SKIPPED` |
| `NOT_FINITE` of `adaptive_scale`, `quantise_with_scale`, `soft_demap` (noise variance) | new `fec/soft_status.h` | `SoftStatus {VALID, ERASED}`; `adaptive_scale` returns `SoftScale {status, scale}`; an erased codeword gets zero soft values, zero bits, `cw_ok` 0, counted in `PayloadDecodeResult::n_erased`; an erased header gets the defaults with `crc_ok` false | `VALID` |
| the above, met by `Demodulator::demodulate` (six `reword` sites) | `rx/demodulator.h` | `DemodStatus::HEADER_NOT_DECODABLE` (no header kept and at least one header round could not train; `BurstResult::rounds_not_decodable`), `PAYLOAD_NOT_DECODABLE` (payload equaliser or clock grid); `BurstResult::n_erased`; the six `reword` sites are gone | `HEADER_ONLY`, `PAYLOAD_DECODED` |
| `TOO_MANY_RESULTS` of `window_edges`, `detect`, `IdleSearch::detect` | `rx/search.h`, `rx/idle_search.h` | the extra results are dropped and counted: `WindowEdges {count, dropped}`, `DetectResult {count, edges_dropped, candidates_dropped, dropped()}`, `IdleCounters::edges_dropped / candidates_dropped` | (counters, no status) |

- Every status enum has `const char* status_name(X)` and `bool status_succeeded(X)` (overloads with the same names), a `switch` over all
  values without `default`, `fatal` after the switch (an out-of-range value of the enum's storage). Result structs with a `status` field
  have `bool succeeded() const`. Tests: every value's name and success flag.
- **The `-Wall` property (4.4):** checked by adding an enumerator `TEMP_PROBE` to `DemodStatus` and compiling: `enumeration value
  'TEMP_PROBE' not handled in switch [-Werror=switch]` in both functions; removed again. `-Wswitch` is in `-Wall` and the build has `-Werror`.
- **Interpretation A1:** "not decodable" is a `DemodStatus` only when the burst as a whole has no usable outcome; a single erased codeword
  in an otherwise decoded payload stays `PAYLOAD_DECODED` with `cw_ok` 0 for it and `n_erased` counted (the codeword is an outcome inside a
  successful call, like a failed CRC).
- **Interpretation A2:** `SKIPPED` of the clock grid (the grid is not run for short payloads, as in Python) counts as success.
- **Interpretation A3:** `HEADER_NOT_DECODABLE` wins over `NO_HEADER` / `HEADER_FAILED` only when no round kept a header and at least one
  round could not train; a round that could not train while another round kept a header is counted in `rounds_not_decodable` only.
- `DEGENERATE`, `NOT_FINITE` and `TOO_MANY_RESULTS` have no library user left; they stay in the generated table (removing an `ErrorCode`
  is a change of `error_codes.json` and its drift test, outside this task). **Question 9.1.**
- **Differential checker (A3 of the task):** where Python raises (its `ValueError` / `LinAlgError` for a degenerate fit, a non-finite
  scale) and C++ returns one of the new statuses, `demod_port_check` treats the cell as equal and counts it in `python_error_cpp_status`
  (any other C++ result against a Python error: `python_error_cpp_other`, a failure). Per-cell listing: section 7. Porting guide 3: the
  deviation is recorded, the Python `ValueError` is not the model.

## 2. The abort audit (item B; style guide 4.6)

### 2.1 Recount
`grep -rn "OUTPUT_TOO_SMALL\|SIZE_MISMATCH\|CALL_ORDER" cpp/src cpp/generated` at `965dea3`: **78 lines in 33 files** = **69 library
sites in 30 files** (OUTPUT_TOO_SMALL 33, SIZE_MISMATCH 30, CALL_ORDER 6) + 7 lines in the two generated files (the enum, the name switch
and the `ALL` array) + 2 lines in `error_or.test.cpp` (an `Error` built by the test, not a site). The 69 equal the 0081 figure; 0081 said
29 files, 30 is right (I could not tell which file the 0081 count left out). The task's 71 / 31 could not be reproduced. No test expected one
of the three codes by name; about 50 tests asserted `is_error()` on these sites and are now abort tests.

### 2.2 How a verdict was decided
Each size and each call order was followed to its origin up to the public entries (`Demodulator::demodulate`, `BurstBuilder::build_burst`,
the stream objects `Blanker`, `FusedFilter`, `RateAdapter`, `ClockGrid`, `PilotTracker`, and the diagnostic APIs).

- **Interpretation B1 (the decisive reading, question 9.2):** a check is reachable from air data only when a received value can make its
  **two sides disagree**. Where both sides are computed by the same formula from the same received value (for example the decoder's
  symbol count `n_symbols(k, mode)` and the slice the demodulator cut with the same `payload_layout` of the same header length), no received
  value can make them differ: "impossible by construction", abort. The received values themselves are bounded before any of these sites by
  the existing statuses (`PAYLOAD_BAD_FIELDS` for a length or mode `payload_layout` refuses, `PAYLOAD_TOO_LONG` for a block above the
  instance's capacity). Rows 3, 26, 28-30, 35, 38, 40, 42, 61-65 depend on this reading. Read literally ("any size computed from a received
  field is air data"), these rows would be statuses that can never occur.
- The one place where the two sides used **different** formulas was F1 (2.4); it was fixed, not turned into an abort.
- **Interpretation B2 (rows 11, 14):** a condition that mixed an argument value with a size (`sps < 1 || out.size() != ...`) is split: the
  argument value stays `ARGUMENT_OUT_OF_RANGE` (a failure of the call, A4 of the task), the size part aborts.
- **Interpretation B3 (constant geometry, rows 23, 44, 58, 69):** checks whose condition depends only on constants cannot be tested by an
  abort test. Rows 23 and 44 (and their `ABOVE_CAPACITY` siblings, which guard a write into a fixed-size array before the check) are `fatal`
  because a release build could write out of bounds first; rows 58 and 69 are `MODULE_ASSERT`. Every `create()` / `decode()` of a debug
  test executes them. A `static_assert` would be the stronger form where the operands are `constexpr`; not done (the counts are computed by
  functions that are not `constexpr` today). **Question 9.3.**
- **Interpretation B4 (call order, the 6 CALL_ORDER rows):** `MODULE_ASSERT` only where a release build that continues cannot read or write
  out of bounds or use uninitialised data; checked per site:
  - rows 24, 25 `ClockGrid::advance` / `finish` without `begin`: `MODULE_ASSERT`. The constructor initialises the burst state; a release build
    computes a wrong result from it, nothing out of bounds.
  - rows 46, 48 `Blanker::advance` after `finish`, `finish` twice: `fatal`. Continuing drains the `RunningMedian` ring a second time; its
    pop / erase would read stale or out-of-window entries.
  - rows 54, 56 `PilotTracker` with no pilot stored: `fatal`. `m_pos[m_count - 1]` with `m_count == 0` indexes -1.
  - row 32 (a SIZE_MISMATCH, payload bits handed to a burst without payload): `MODULE_ASSERT`; the bits are never read.
- **Interpretation B5 (public entries without a library caller, rows 2, 8, 16, 18, 20-22, 37, 39, 46-50):** the sizes come from the caller;
  the abort is a requirement on the caller, which today is a test or a tool and later the `Modem` layer (2.6).
- Every abort site carries a comment `impossible by construction: ...` naming where both sides come from.

### 2.3 The table (69 sites)
Verdicts: **F** = `fatal` (abort test untagged, runs in every build), **A** = `MODULE_ASSERT` (abort test tagged `debug`), **U** = no abort
test possible (the condition depends only on constants). Origin: where the compared sizes or the call order come from. Python reach: none
for every row (2.6). Line numbers at `84e8961` (the line of the `fatal` / `MODULE_ASSERT`). The origin column was written during the audit
(at `965dea3`, line numbers there); it names the call chains below the public entries:

- D-hdr: `demodulate` -> header stage -> `eq_train_select` / `eq_regressors` / `PilotTracker` / `track_normalise`
- D-hdec: `demodulate` -> `HeaderDecoder::decode` -> `soft_demap`, `quantise_codeword`, `HeaderBlockDecoder::decode` -> `decode_bytes`
  (`deinterleave_soft`, Viterbi, `pack_bits`), `header_unpack`
- D-pay: `demodulate` -> payload stage -> `ClockGrid`, `eq_regressors`, `equalise_rows`, `eq_train_select`, `PilotTracker`, `track_normalise`
- D-pdec: `demodulate` -> `PayloadDecoder::decode_payload` -> `decode_codeword` (`soft_demap`, `quantise_codeword`, `deinterleave_soft`,
  Viterbi), `descramble`
- D-sinrH / D-sinrP: the receiver's SINR through the transmitter's encoders (`header_pack`, `frame_payload`, `unpack_bits`, scrambler).
  **These chains left the receive path in `23be07c` (F1/F2, 2.4);** the SINR now runs through `CodewordEncoder::encode_codeword`,
  `qam_map` and `insert_pilots` only, with sizes from the decoded bits of the same layout. A row that names them has that caller no more.
- D-create: `Demodulator::create` and the `create()` of its parts; T-build / T-create: `BurstBuilder::build_burst` / `create`.

| id | file:line | function | code | check | origin of the sizes / order | verdict |
|---|---|---|---|---|---|---|
| 1 | `fec/interleaver.cpp:66` | Interleaver::permutation_for (private; via interleave_bits / deinterleave_soft) | OUTPUT_TOO_SMALL | out_size != n | in/out are slices of the same n_tx (decode_codeword: q and dq), of HEADER_CODED_BITS (header), or kept (n_tx) vs out_bits (already compared with n_tx at codeword_encoder.cpp:47). n_tx = coded_bits(8*lay.bytes[cw]) in D-pdec/D-sinrP = air length, but both sides are the same variable | F |
| 2 | `fec/viterbi.cpp:55` | ViterbiDecoder::decode_codeword_traced | SIZE_MISMATCH | trace buffers: decisions != k+CONV_TAIL or metrics != VITERBI_STATES | caller-supplied output spans (tests carve them from k) | F |
| 3 | `fec/viterbi.cpp:72` | ViterbiDecoder::decode (private) | SIZE_MISMATCH | soft.size() != coded_bits(k_info, pattern(mode)) | soft = dq = m_deinterleaved.slice(0,n_tx), n_tx = coded_bits(k, puncture_pattern(mode)), k = out_bits.size(): same k and same mode (air header.mode/length via payload_layout) on both sides. Header: HEADER_CODED_BITS vs coded_bits(HEADER_INFO_BITS) (checked at header_block.cpp:30) | F |
| 4 | `fec/puncture.cpp:59` | puncture_bits | OUTPUT_TOO_SMALL | kept.size() != expected punctured count of full.size() | full = m_coded.slice(0, 2(k+CONV_TAIL)), kept = m_kept.slice(0, n_tx), n_tx = coded_bits(k, pattern): same arithmetic as expected | F |
| 5 | `fec/bit_packing.cpp:13` | pack_bits | OUTPUT_TOO_SMALL | bytes.size() != ceil(bits/8) | m_bits (HEADER_INFO_BITS = 8*HEADER_BYTES) -> out (HEADER_BYTES, compared at header_block.cpp:59): constants | F |
| 6 | `fec/bit_packing.cpp:29` | unpack_bits | OUTPUT_TOO_SMALL | bits.size() != 8*bytes.size() | header: constants; TX: framed.slice(from,size) -> m_info.slice(0, 8*size), size = layout.bytes[i]; D-sinrP: framed = m_r.framed.slice(0,header.length), bits = m_r.bits.slice(0, 8*header.length): the same air length on both sides | F |
| 7 | `fec/conv_encoder.cpp:31` | conv_encode | OUTPUT_TOO_SMALL | coded.size() != 2(k+CONV_TAIL) | coded = m_coded.slice(0, 2(k+CONV_TAIL)) with the same k | F |
| 8 | `dsp/rate_adapter.cpp:126` | RateAdapter::advance | OUTPUT_TOO_SMALL | out.size() < produced | out sized by the caller; produced = output_length(m_n_in+n) - m_m_out with n = I/O block size (<= m_max_block, device constant, no air content). Public helper block_capacity(n) | F |
| 9 | `tx/burst_stages.cpp:40` | header_segment_symbols | SIZE_MISMATCH | header_bits != 2*HEADER_SYMBOLS or scratch != HEADER_SYMBOLS or out != BURST_BASE_SYMBOLS | m_header_bits (HEADER_CODED_BITS), m_data.slice(0,HEADER_SYMBOLS), m_base (BURST_BASE_SYMBOLS): create-time constants | F |
| 10 | `tx/burst_stages.cpp:71` | payload_segment_symbols | SIZE_MISMATCH | payload_bits.size() != layout.n_coded_bits | payload_bits = m_payload_bits.slice(0, payload_coded_bits(n_user, mode)) and layout = payload_layout(payload_length(n_user), mode): same host n_user | F |
| 11 | `tx/burst_stages.cpp:77` | payload_segment_symbols | OUTPUT_TOO_SMALL | sps < 1 \|\| data_scratch.size() < n_data | sps = PAYLOAD_SPS[rate] (rate validated in burst_length as ARGUMENT); scratch = m_data.span() sized max(max_data_symbols, HEADER_SYMBOLS) at create | F (B2: `sps < 1` stays an error) |
| 12 | `tx/burst_stages.cpp:82` | payload_segment_symbols | OUTPUT_TOO_SMALL | out.size() != TRAIN_LEN + block_length | out = m_payload.slice(0, TRAIN_LEN + pilot_block_length(payload_data_symbols(length,mode))) | F |
| 13 | `tx/burst_stages.cpp:121` | render_start | SIZE_MISMATCH | base.size() != BURST_BASE_SYMBOLS | m_base.const_span(): created with BURST_BASE_SYMBOLS | F |
| 14 | `tx/burst_stages.cpp:129` | render_start | SIZE_MISMATCH | taps_base != span*BASE_SPS+1 or (has_payload and (sps_payload<1 or taps_payload != span*sps+1)) | taps_of_rate(r) = slice of rrc_tap_count(PAYLOAD_SPS[r], RRC_SPAN) = span*sps+1 by construction | F (B2: `sps < 1` stays an error) |
| 15 | `tx/burst_stages.cpp:153` | render_start | OUTPUT_TOO_SMALL | ramp_scratch.size() < max(ramp_head, ramp_tail) | m_ramp = RRC_SPAN/2*BASE_SPS; ramp_head/tail = render.ramp_symbols*{BASE_SPS, sps_last}; ramp_symbols in 1..span/2 is checked just above (NOT_SUPPORTED, stays Error); PAYLOAD_SPS max = BASE_SPS = 32 | F |
| 16 | `tx/burst_stages.cpp:232` | render_burst | OUTPUT_TOO_SMALL | out.size() != state.n_samples | caller-supplied out; n_samples from burst_sample_count of the symbol counts | F |
| 17 | `tx/pulse.cpp:59` | rrc_taps | OUTPUT_TOO_SMALL | out.size() != span*sps+1 | every caller creates its buffer with RRC_TAPS[k] = {129,257,513} = 16*sps+1 (modem_constants.h:196) or rrc_tap_count(sps, RRC_SPAN) | F |
| 18 | `tx/pulse.cpp:128` | shape_add | OUTPUT_TOO_SMALL | out.size() != symbols*sps + taps - 1 | caller-supplied out | F |
| 19 | `tx/sequences.cpp:22` | frank | OUTPUT_TOO_SMALL | out.size() != m*m | constants: frank(8) into PREAMBLE_LEN = 64; frank(TRAINING_FRANK_M = 6) into TRAIN_LEN = 36 | F |
| 20 | `rx/fused_filter.cpp:74` | FusedFilter::advance | OUTPUT_TOO_SMALL | out.size() < outputs that become complete | out by the caller; block n <= m_max_block (else ABOVE_CAPACITY); public helper fused_block_capacity(n) | F |
| 21 | `rx/fused_filter.cpp:89` | FusedFilter::finish | OUTPUT_TOO_SMALL | out.size() < remaining outputs | out by the caller; remaining <= 17 (header comment) | F |
| 22 | `rx/fused_filter.cpp:98` | FusedFilter::filter | OUTPUT_TOO_SMALL | out.size() != fused_length(y.size()) | out by the caller; fused_length(n) public helper | F |
| 23 | `rx/demodulator.cpp:283` | Demodulator::create | SIZE_MISMATCH | counted header pilots != 14 | constants: is_pilot_position(i, HEADER_SYMBOLS=182, PILOT_SPACING=16) over HEADER_BLOCK=196 -> 14 | F, U |
| 24 | `rx/clock_grid.cpp:144` | ClockGrid::advance | CALL_ORDER | begin() not called | call order in payload_stage: begin, then advance loop, then finish; no data path | A |
| 25 | `rx/clock_grid.cpp:227` | ClockGrid::finish | CALL_ORDER | begin() not called | call order, as row 24 | A |
| 26 | `rx/payload_decode.cpp:94` | PayloadDecoder::decode_codeword | SIZE_MISMATCH | symbols.size() != n_symbols(k, mode) | AIR-DERIVED BOTH SIDES: symbols = m_gathered.slice(0, lay.symbols[cw]) and k = 8*lay.bytes[cw] from payload_layout(kept.length, kept.mode) (header fields); layout.symbols[i] was itself computed by n_symbols(8*bytes[i], mode), the very function checked here | F |
| 27 | `rx/payload_decode.cpp:99` | PayloadDecoder::decode_codeword | SIZE_MISMATCH | trace spans != n_tx | caller-supplied diagnostic spans | F |
| 28 | `rx/payload_decode.cpp:147` | PayloadDecoder::decode_payload | SIZE_MISMATCH | block.size() != pilot_block_length(lay.n_data, spacing) | AIR-DERIVED BOTH SIDES: block = m_r.pay_zt.slice(0, block) with block = pilot_block_length(layout(kept.length,kept.mode).n_data, PILOT_SPACING) (demodulate:771); decode_payload recomputes lay from the same (length, mode) | F |
| 29 | `rx/payload_decode.cpp:150` | PayloadDecoder::decode_payload | SIZE_MISMATCH | noise_var.size() not block_length and not 1 | m_r.pay_nv.slice(0, block): the same air-derived block | F |
| 30 | `rx/payload_decode.cpp:157` | PayloadDecoder::decode_payload | SIZE_MISMATCH | user.size() != user_length(length) or cw_ok.size() != n_codewords | AIR-DERIVED BOTH SIDES: user = m_r.user.slice(0, m_user_n), m_user_n = user_length(kept.length) (demodulate:772); cw_ok = Span(cw_ok, r.n_codewords), n_codewords = payload_layout(kept.length, mode).n_codewords | F |
| 31 | `frame/tx_frame.cpp:76` | TxFrameEncoder::encode_payload | OUTPUT_TOO_SMALL | out_bits.size() != layout.n_coded_bits | host n_user -> payload_length -> layout; out = m_payload_bits.slice(0, payload_coded_bits(n_user, mode)) (start_burst:165) | F |
| 32 | `frame/tx_frame.cpp:129` | TxFrameEncoder::encode_burst | SIZE_MISMATCH | no payload but payload_bits not empty | start_burst slices m_payload_bits.slice(0, 0) when !has_payload | A |
| 33 | `frame/header.cpp:71` | header_pack | OUTPUT_TOO_SMALL | out.size() != HEADER_BYTES | packed[HEADER_BYTES] local array | F |
| 34 | `frame/header.cpp:101` | header_unpack | SIZE_MISMATCH | data.size() < HEADER_BYTES | bytes[HEADER_BYTES] local array filled by decode_bytes | F |
| 35 | `fec/quantise.cpp:37` | quantise_with_scale | OUTPUT_TOO_SMALL | out.size() != llr.size() | decode_codeword: kept = llr.slice(0,n_tx), q = m_quantised.slice(0,n_tx); header: m_llr, m_quantised both HEADER_CODED_BITS | F |
| 36 | `frame/crc.cpp:68` | crc32_append | SIZE_MISMATCH | codeword.size() < CRC_BYTES | codeword = framed.slice(to, codeword_size(payload_length(user.size()), i)), >= 4 bytes because payload_length adds 4 per codeword | F |
| 37 | `frame/crc.cpp:80` | crc32_check | SIZE_MISMATCH | codeword.size() < CRC_BYTES | caller-supplied | F |
| 38 | `fec/codeword_encoder.cpp:51` | CodewordEncoder::encode_codeword | OUTPUT_TOO_SMALL | out_bits.size() != n_tx | TX: out_bits.slice(to, layout.coded[i]) with layout.coded = coded_bits(8*bytes); header: HEADER_CODED_BITS (checked equal to coded_bits(176, mode) at header_block.cpp:30); D-sinrP: coded = m_r.coded.slice(0, layout.coded[cw]), k = 8*layout.bytes[cw], layout from air header.length/mode (same layout both sides) | F |
| 39 | `tx/burst.cpp:142` | BurstBuilder::build_burst | OUTPUT_TOO_SMALL | out.size() != burst_length(...) | expected = burst_length(has_payload, mode, rate, user.size()) from host/Python input; out carved by the caller | F |
| 40 | `tx/mapper.cpp:38` | qam_map | OUTPUT_TOO_SMALL | out.size() != qam_symbol_count(n_bits, bps) | TX: slices layout.symbols[i] / layout.coded[i] (symbols = ceil(coded/bps) by the same n_symbols formula); header constants; D-sinrP: known_data.slice(symbol_offset, layout.symbols[cw]) with coded = layout.coded[cw], both from the air-header layout | F |
| 41 | `tx/pilots.cpp:69` | pilot_mask | OUTPUT_TOO_SMALL | out.size() != pilot_block_length(n_data, spacing) | mask = Buffer(HEADER_SYMBOLS_WITH_PILOTS = 196) vs pilot_block_length(182, 16) = 196 | F |
| 42 | `tx/pilots.cpp:98` | insert_pilots | OUTPUT_TOO_SMALL | out.size() != pilot_block_length(n_data, spacing) | D-sinrP: data = known_data.slice(0, layout.n_data), out = known.slice(0, block) with block = pilot_block_length(layout.n_data) passed from demodulate:771 (air length, same layout) | F |
| 43 | `rx/decimator.cpp:34` | decimator_taps | OUTPUT_TOO_SMALL | out.size() != DECIMATOR_TAPS | Buffer::create(DECIMATOR_TAPS) | F |
| 44 | `rx/refine.cpp:93` | Refiner::create | SIZE_MISMATCH | counted header pilots != 14 | constants as row 23 | F, U |
| 45 | `rx/blanker.cpp:38` | blanker_fir_taps | OUTPUT_TOO_SMALL | out.size() != BLANKER_TAPS | Buffer of BLANKER_TAPS | F |
| 46 | `rx/blanker.cpp:325` | Blanker::advance | CALL_ORDER | advance after finish() (no reset()) | stream control of the caller (Modem), not data | F |
| 47 | `rx/blanker.cpp:332` | Blanker::advance | OUTPUT_TOO_SMALL | out < blanker_output_capacity(n) or events < blanker_event_capacity(n) | caller carves out / events with the public helpers from the same n (x.size() = I/O block) | F |
| 48 | `rx/blanker.cpp:350` | Blanker::finish | CALL_ORDER | finish() twice | stream control | F |
| 49 | `rx/blanker.cpp:353` | Blanker::finish | OUTPUT_TOO_SMALL | out/events smaller than the capacity of 0 input samples | caller carves from blanker_output_capacity(0) / blanker_event_capacity(0) | F |
| 50 | `rx/equalizer.cpp:202` | eq_train | OUTPUT_TOO_SMALL | w.size() < ncols + constant | caller-supplied weights | F |
| 51 | `rx/equalizer.cpp:231` | eq_train_select | OUTPUT_TOO_SMALL | weights.size() < stride + (try_constant?1:0) | all callers pass Span<Cd>(w, stride) over a stack array Cd w[RX_NT_HDR] / w[RX_NT_PAY] with stride = the same constant and try_constant = false | F |
| 52 | `rx/tracking.cpp:88` | track_normalise | SIZE_MISMATCH | gain, zt, nv sizes differ from z | hdr: z = hdr_z.slice(PREAMBLE_LEN, HEADER_BLOCK), hdr_gain/hdr_zt/hdr_nv = HEADER_BLOCK arrays; pay: pay_z, pay_gain, pay_zt, pay_nv all .slice(0, block) with the same air-derived block | F |
| 53 | `rx/tracking.cpp:218` | PilotTracker::advance | SIZE_MISMATCH | z.size() != pos.size() or ref.size() != pos.size() | hdr_pil/hdr_zpil/hdr_ref are 14-element arrays; pay: pil/zpil/ref .slice(0, npil) with the same npil; grid: pilots(npil), m_z.slice(0,npil), ref(npil) | F |
| 54 | `rx/tracking.cpp:412` | PilotTracker::check_output | CALL_ORDER | no pilots stored (m_count < 1) | advance() with npil >= 1 always precedes: header 14; payload npil = ceil(n_data/15) + 1 >= 1 for any n_data (pilot_block_length), not data-dependent | F |
| 55 | `rx/tracking.cpp:417` | PilotTracker::check_output | SIZE_MISMATCH | gain.size() != n_symbols | header_stage: n_symbols = HEADER_BLOCK, gain = hdr_gain (HEADER_BLOCK); payload_stage: n_symbols = block, gain = pay_gain.slice(0, block) | F |
| 56 | `rx/tracking.cpp:442` | PilotTracker::track_at_pilots | CALL_ORDER | no pilots stored | preceded by advance(npil) with npil >= RX_SFO_MIN_PILOTS (30) when the grid is not skipped | F |
| 57 | `rx/tracking.cpp:445` | PilotTracker::track_at_pilots | SIZE_MISMATCH | gain.size() != m_count | gain = m_g.slice(0, npil), m_count = npil just stored by advance(npil) | F |
| 58 | `frame/header_block.cpp:31` | HeaderBlockDecoder::create | SIZE_MISMATCH | coded_bits(176, rate-1/2 pattern) != HEADER_CODED_BITS | constants (HEADER_CODED_BITS = 2*HEADER_SYMBOLS = 364 = coded_bits(176) ) | A, U |
| 59 | `frame/header_block.cpp:59` | HeaderBlockDecoder::decode_bytes | SIZE_MISMATCH | soft.size() != HEADER_CODED_BITS | soft = m_quantised.const_span() (HEADER_CODED_BITS buffer) | F |
| 60 | `frame/header_block.cpp:62` | HeaderBlockDecoder::decode_bytes | OUTPUT_TOO_SMALL | out.size() != HEADER_BYTES | bytes[HEADER_BYTES] | F |
| 61 | `rx/demap.cpp:30` | soft_demap | SIZE_MISMATCH | noise_var.size() not n and not 1 | header: m_data_nv / m_data both HEADER_SYMBOLS; payload: m_gathered_nv.slice(0, n) vs m_gathered.slice(0, n), n = lay.symbols[cw] (air-derived, same variable) | F |
| 62 | `rx/demap.cpp:34` | soft_demap | OUTPUT_TOO_SMALL | llr.size() != n*bits_per_symbol | header: m_llr = HEADER_CODED_BITS = 182*2; payload: llr = m_llr.slice(0, symbols.size()*bits_per_symbol) (:95) | F |
| 63 | `frame/payload.cpp:95` | frame_payload | OUTPUT_TOO_SMALL | framed.size() != payload_length(user.size()) | TX only since `23be07c`: framed = m_framed.slice(0, payload_length(n_user)), the expression checked. Before, also the receiver's SINR with the received length L and user_length(L): F1 (2.4) | F |
| 64 | `frame/payload.cpp:123` | descramble | SIZE_MISMATCH | user.size() != raw_length - 4*codeword_count(raw_length) | AIR-DERIVED BOTH SIDES: bits = m_bits.slice(0, bit_offset), bit_offset = sum 8*lay.bytes[cw] = 8*header.length; user = m_r.user.slice(0, user_length(header.length)) with user_length = length - 4*codeword_count(length), exactly the expression checked here | F |
| 65 | `frame/payload.cpp:126` | descramble | SIZE_MISMATCH | cw_ok.size() != codeword_count(raw_length) | cw_ok = Span(cw_ok, lay.n_codewords) = codeword_count(header.length) (layout.n_codewords) | F |
| 66 | `rx/header_decode.cpp:50` | HeaderDecoder::decode | SIZE_MISMATCH | z.size() != HEADER_SYMBOLS_WITH_PILOTS | z = m_r.hdr_zt (HEADER_BLOCK = HEADER_SYMBOLS_WITH_PILOTS = 196) | F |
| 67 | `rx/header_decode.cpp:53` | HeaderDecoder::decode | SIZE_MISMATCH | noise_var.size() not 196 and not 1 | m_r.hdr_nv: HEADER_BLOCK floats | F |
| 68 | `rx/header_decode.cpp:56` | HeaderDecoder::decode | SIZE_MISMATCH | trace spans != HEADER_CODED_BITS | caller-supplied diagnostic spans | F |
| 69 | `rx/header_decode.cpp:67` | HeaderDecoder::decode | SIZE_MISMATCH | data symbols after removing pilots != HEADER_SYMBOLS | constants (is_pilot_position over 196 positions, spacing 16) | A, U |

Totals: 64 `fatal` (rows 23 and 44 included), 5 `MODULE_ASSERT` (24, 25, 32, 58, 69); no status, no row stays an error, **no row open**.
The `ABOVE_CAPACITY` siblings of rows 23 and 44 (`demodulator.cpp` / `refine.cpp`, constant geometry) became `fatal` with them.

### 2.4 F1 and F2: two receive-path errors that air data could reach (fixed in `23be07c`)
The audit found two places where `demodulate()` returned an `Error` for a received burst; both were in the SINR measurement, which re-built
the transmitted symbols through the **transmitter's** encoders:
- **F1 (row 63):** `sinr_payload` called `frame_payload` with the header length `L` and `user_length(L)`; `frame_payload` recomputes
  `payload_length(user_length(L))`, which differs from `L` for 60 lengths in 5..8000 (501-504, 1001-1004, ..., 7501-7504). A header with such a
  length and all codeword CRCs valid made `demodulate()` return `OUTPUT_TOO_SMALL`.
- **F2:** `sinr_header` re-encoded the received header with `header_pack`, which refuses a callsign byte above 0x7F (`TEXT_NOT_ASCII`);
  `header_unpack` accepts any byte, so a CRC-valid header with such a byte made `demodulate()` return an error.

Fix, as `analysis/rx_v1.py` does it: the SINR re-encodes the **decoded bits** (header: the kept round's info bits; payload: the payload
decoder's info bits) with the codeword encoder; `frame_payload`, `header_pack`, `unpack_bits` and the scrambler are no longer on the
receive path (the `Scrambler` and two arena regions left the `Demodulator`). For every header and length a conforming transmitter builds
the bits are the same, so the output is bit-identical. Test: `demodulator.test.cpp` "a header with a callsign byte above 0x7F or a payload
length that no user size gives is demodulated without an error (audit F1 / F2)" (a burst with a valid CRC-16 and a byte above 0x7F, one with
length 501 and all codeword CRCs valid). **The test fails without the fix** (checked on HEAD with `23be07c` reverted in a scratch worktree): the callsign byte
0xC3 gives `demodulate()` the error `TEXT_NOT_ASCII: header_pack: callsign byte 2 is not ASCII (0xC3)`; with ASCII callsigns, the length
501 ends in `fatal: frame_payload: output size is not payload_length(user.size())` (SIGABRT). **Without F1 fixed first, section B would
have turned a received length into an abort**, exactly what 4.6 forbids; this is why the fix came before B. **No vector, test or pytest reached F1 or F2 before** (every TX length is
`payload_length(n)`, every TX callsign ASCII).

### 2.5 Errors on the receive path that stay as they are (open, question 9.4)
Three `Error` returns of `demodulate` take values derived from the header; none can fire by arithmetic, none was changed:

| # | site | code | derived from | why it cannot fire |
|---|---|---|---|---|
| Q-c | `demodulator.cpp` payload stage, pilot count | `ARGUMENT_OUT_OF_RANGE` | pilot count of the header length | `npil = ceil(n_data / 15) + 1` and the block is bounded by `m_max_block` before (`PAYLOAD_TOO_LONG`) |
| Q-d | `demodulator.cpp` short-burst arena | `ABOVE_CAPACITY` | length x sps when `npil < 30` | at most about 18 200 samples against a limit of 20 000 |
| Q-g | `equalizer.cpp` `eq_regressors` (via header stage, payload stage, `equalise_rows`, `ClockGrid::cost`) | `ARGUMENT_OUT_OF_RANGE` | positions from the refined start, the block and the clock grid's eps | the 700-sample `RX_PAD` leaves about 660 samples at sps 32 even at +-90 ppm |

Three readings: an `Error` (A4 of the task: argument values and capacities stay errors), a status (4.4: the value is derived from a received
field), or an abort ("impossible by construction"). Kept as errors, not decided. Four more were checked and stay errors because the
received value is bounded before (Q-e capacities of `ClockGrid` / `PilotTracker`, Q-f the header filter range, Q-h `k` of a codeword,
Q-i `user_length` below 4).

### 2.6 Python reach and the binding requirement
- `cpp-spike/pyext/spikeext.cpp`, the only Python extension, exposes a counter and `sum_mod32`, no library code: **no Python entry point
  reaches any of the new aborts.**
- **Requirement on the `Modem` layer and binding step (style guide 7.3, 4.6):** everything from Python is checked before the C++ is
  called; buffers handed to the library are carved with the library's capacity helpers (`burst_length`, the `max_*` of `create()`, the I/O
  block sizes of `Blanker`, `FusedFilter`, `RateAdapter`); user length, mode and rate are checked against the `create()` limits. Rows 8, 16,
  18, 20-22, 37, 39, 46-50 are the conditions this step must meet.

### 2.7 Signatures and the macros
Functions whose only failures were these sites lose `ErrorOr`:

| function | old | new |
|---|---|---|
| `puncture_bits`, `unpack_bits`, `decimator_taps`, `blanker_fir_taps`, `track_normalise`, `crc32_append`, `header_unpack` | `ErrorOr<void>` | `void` |
| `crc32_check` | `ErrorOr<bool>` | `bool` |
| `FusedFilter::finish` | `ErrorOr<int32_t>` | `int32_t` |
| `Blanker::finish` | `ErrorOr<BlankerOutput>` | `BlankerOutput` |
| `quantise_with_scale` | `ErrorOr<SoftStatus>` (after A) | `SoftStatus` |
| `quantise_codeword` | `ErrorOr<SoftScale>` (after A) | `SoftScale` |

**12 functions** change signature; every other function with a site keeps another failure (argument value, capacity, invalid bit, memory)
and stays `ErrorOr`. No caller loses `ErrorOr` as a consequence (each has a failure of its own). In the library 10 call sites lose their
check (3 `DEMOD_TRY`, the rest `TRY` / `is_error` blocks); about 27 header comments now say that a size or order violation aborts.
**`TRY_ASSIGN` and `DEMOD_TRY` do not become unnecessary:** both are still used in `matched_filter`, `idle_gate`, `refine`, `search` and
`demodulator` (about 60 `ErrorOr` sites in `demodulator.cpp` alone).

### 2.8 Abort tests and the mutation spot check
- Every testable site has an `assert_aborts` test in its module's `.test.cpp` (`fatal`: untagged; `MODULE_ASSERT`: tag `debug`), 8
  `debug`-tagged tests from this section (10 with the two of section C: `Matrix` bounds, `render_block` without a burst). Former `is_error` tests on these sites are abort tests; abort-test bodies write `(void)f(...).is_error();` where
  the function still returns `ErrorOr`, because an unchecked `ErrorOr` aborts by itself (style guide 4.1).
- **Mutation spot check, one check removed per file group** (`puncture.cpp`, `crc.cpp`, `sequences.cpp`, `decimator.cpp`,
  `rate_adapter.cpp`): in the **release** build all five abort tests failed, as they must. In the **debug** (ASan) build only two of five
  failed: in the other three the span's own debug check (`Span::operator[]` / `slice`, also an abort) fired at the next access instead of
  the removed `fatal`, so the test still saw an abort. **Finding for the framework (question 9.5):** `assert_aborts` cannot tell which abort
  fired (the child's stderr is discarded); in a debug build an untagged `fatal` test proves only "something aborts". The release test run
  is what proves the `fatal` sites, so it stays in the matrix (section 7).

## 3. The remaining style rules (item C)

| rule | state before | change |
|---|---|---|
| PRBS tables (3.4) | PRBS-15 already a table filled once in `Scrambler::create()`; PRBS-9 (pilot signs) computed per call | PRBS-9 is a `constexpr` table computed at compile time (`tx/pilots.cpp`); no hand-copied table |
| `FuncPointer<Signature>` (5.7) | raw function pointer for the stage timers' clock | `base/func_pointer.h`, `template <typename Signature> using FuncPointer = Signature*;`, tests; `StageClock = FuncPointer<uint64_t()>` |
| `String::clone()` (5.3) | missing | own block referenced only by the clone; tests |
| `OwnPtr` family (5.6) | missing | **not added**: no library user (every owning object is a member or a `Buffer`); added when a site needs it (5.5's rule "an operation is added when ... needed" read for types too) |
| `Matrix` / `MatrixSpan` (5.5) | hand-written `r * stride + c` in `small_linalg` and the equaliser | `base/matrix.h` (header only) as 5.5 shows; `Matrix<T>` wraps a `Buffer<T>` (64-byte aligned, zero-filled); `create()` gives `SIZE_OUT_OF_RANGE` for a negative shape or an overflowing `rows * cols`; `at`, `row`, `row_block`, `col_window`, `sub`, `as_span` debug-checked (`MODULE_ASSERT`, as `Span`). `cholesky_factor(MatrixSpan<Cd>)`, `cholesky_solve(MatrixSpan<const Cd>, Span<Cd>)`, `cholesky_inverse(MatrixSpan<const Cd>, MatrixSpan<Cd>, Span<Cd>)`; the equaliser's `train_core` takes R as `MatrixSpan<const Cf>`, its stack scratch `A`, `M`, `Ai` are `p x p` views; `eq_regressors`, `eq_apply`, `train_core` index through views. Same operation order and types |
| render state in `BurstBuilder` (2.9, reply-20261126 item 7) | `start_burst` returned a `BurstRenderState` (views into the builder) for the free `render_block(state, out)` | `ErrorOr<BurstInfo> start_burst(...)`, members `ErrorOr<int32_t> render_block(Span<Cf> out)` and `int32_t render_remaining() const`; the state is private. One burst in flight per builder, from a successful `start_burst` to the next `start_burst` / `build_burst` (a failed `start_burst` ends the one before); stated in the header. The free `render_start` / `render_block` / `render_remaining` stay as the stateless computation (`render_burst` is the loop over them) |
| `Span<T>` -> `Span<const T>` (5.2, 2.5) | explicit `to_const()` | a converting constructor constrained to `Span<U>` -> `Span<const U>`; `to_const()` and its 174 calls (34 files, `cpp/tools` included) removed; `static_assert`s that `Span<const T>` does not convert to `Span<T>` and that no element type converts to another; one run-time test. No overload became ambiguous (`-Werror` build clean at the first try) |

- **Interpretation C1 (3.4):** "generated, no hand-copied tables" read as: computed by the compiler or once at `create()` from the defining
  recurrence; PRBS-15 left as it was (built once, not per call).
- **Interpretation C2 (5.3):** `clone()` of a static (literal) `String` returns the same static text without allocating; a heap string gets a
  new block.
- **Interpretation C3 (5.7):** the stage timers' clock is the only function pointer in the library and now uses the alias (`StageClock`);
  the kernel-variant tables of the tests (`{"vext", viterbi_acs_vext}` ...) keep plain function-pointer members (test code, nothing injected).
- **Interpretation C4 (5.5):** `MatrixSpan` also has a default constructor (empty view, as `Span`) and `data()`; the conversion to
  `MatrixSpan<const T>` is a constrained template, no other conversion.
- **Interpretation C5 (5.5, "an operation is added when at least two places need it"):** only the inside of the equaliser and
  `small_linalg` moved to views. The equaliser's public interface (`R, rows, stride, col0, ...`) stays flat: the demodulator and the clock
  grid hand in sub-ranges of their arena arrays, and moving it would change those callers, the tests and the vector drivers for no gain
  now; it moves when the demodulator's arena gets matrix views. `small_linalg` lost its `p` parameter (`p = rows()` of the square view).
- **Interpretation C6 (2.9):** `start_burst` returns the `BurstInfo` (it used to fill an out-parameter and return the state).
  `render_block` with no burst in flight is `MODULE_ASSERT` (tag `debug` test), not `fatal`: the idle state is value-initialised with
  `n_samples == 0`, so a release build returns 0 samples before reading anything (4.6: call order that cannot corrupt memory).
- Historical text in `review-package-0070.md` and `reply-20261126.md` still names `to_const()`; left as written.
- Not changed, **question 9.6:** the optional trace parameters `const HeaderTrace*` / `CodewordTrace*` and the `StageTimers*` of the
  demodulator are raw nullable pointers; 5.6 would make them `Nullable<T>`, which does not exist until the `OwnPtr` family is added.

## 4. Test-side leftovers (item D)

### 4.1 The ten `#ifdef` sites (Q1 of reply-20261205b, "registered when it compiles")

| # | file | guarded | outcome | why |
|---|---|---|---|---|
| 1 | `base/stage_timing.test.cpp` | `MODULE_STAGE_TIMING`, the whole suite | `#ifdef` | `StageTimers` and its clock exist only in the timing build |
| 2 | `rx/demodulator.test.cpp` (fake clock) | `MODULE_STAGE_TIMING` | `#ifdef` | helper for 3; uses the timing types |
| 3 | `rx/demodulator.test.cpp` "stage timers with a clock leave the results unchanged ..." | `MODULE_STAGE_TIMING` | `#ifdef` | calls `set_stage_clock` / reads `StageTimers`, absent in other builds |
| 4 | `fec/viterbi.test.cpp` variant table entry `vext` | `MODEM_HAVE_VEXT` | `#ifdef` | `viterbi_acs_vext` is compiled only into the vext build |
| 5 | `fec/viterbi.test.cpp` variant table entry `neon` | `MODEM_HAVE_NEON` | `#ifdef` | intrinsics kernel, neon build only |
| 6, 7 | `rx/idle_kernel.test.cpp` (helper and test) | `MODEM_HAVE_NEON` | `#ifdef` | NEON kernels |
| 8 | `dsp/rate_adapter.test.cpp` (inside a test) | `MODEM_HAVE_NEON` | `#ifdef` | `rate_adapter_fir_neon` |
| 9, 10 | `rx/blanker.test.cpp` (inside a test, and a test) | `MODEM_HAVE_NEON` | `#ifdef` | `blanker_mix_neon`, the NEON block-power kernel |

All ten stay under `#ifdef`: none compiles in every build of its family without compiling the kernel or the timing types into builds that
do not have them. Five of them are not tests but entries or helpers inside a test; the registered test counts per family are therefore
fixed by the build family as style guide 9.3 says. **Option for you (question 9.7):** compile `StageTimers` in every build (its cost is a
null check per stage when no clock is set) and tag the three timing tests `timing`; then the timing family disappears.

### 4.2 `--list`
`cpp/test_framework/test_framework.cpp`: `--list` lists every selected test with its tags; a test a tag skips stays in the list with
` (skipped)` (your example `Checks/abort is detected [debug] (skipped)`). A test left out by `--only` / `--skip SUITE` is outside the
selection and not listed. Selftest via `tests/test_cpp_module.py::test_test_framework_runner`: the list with `--skip debug` equals the
list without it, line by line, apart from the one `(skipped)` mark. The reference in `testing-framework-reference-impl/` is unchanged.

### 4.3 Counts per family
Per build at `84e8961` (`modem_tests` passed / failed / skipped, checks; `framework_selftest` the same):

| build | family | modem_tests | checks | selftest |
|---|---|---|---|---|
| ASan + UBSan vext | vext | 276 / 0 / 0 | 2 384 119 | 12 / 0 / 0, 164 |
| release vext (`--isolate`) | vext | 266 / 0 / 10 | 2 384 071 | 11 / 0 / 1, 163 |
| TSan vext (no warnings) | vext | 276 / 0 / 0 | 2 384 119 | 12 / 0 / 0, 164 |
| ASan + UBSan scalar | scalar | 276 / 0 / 0 | 2 384 113 | 12 / 0 / 0, 164 |
| armhf scalar (qemu) | scalar | 266 / 0 / 10 | 2 384 069 | 11 / 0 / 1, 163 |
| armhf neon (qemu) | neon | 268 / 0 / 10 | 2 385 628 | 11 / 0 / 1, 163 |
| AArch64 neon (qemu) | neon | 268 / 0 / 10 | 2 385 628 | 11 / 0 / 1, 163 |
| stage timing (vext, ASan) | timing | 281 / 0 / 0 | 2 384 205 | 12 / 0 / 0, 164 |

**passed + failed + skipped is equal within each family:** vext 276, scalar 276, neon 278, timing 281 (276 + the 6 timing tests - 1
test that runs only in a product build). The 10 skipped are the `debug`-tagged abort tests.

**Against the update 71 figures** (base `ae4d744` rebuilt: vext 234 tests / 2 384 913 checks, scalar 234 / 2 384 907, timing 239 /
2 384 999: equal to the figures): +42 tests, -794 checks in vext, scalar and timing alike (the per-suite deltas are the same in all three).
**All 15 suites whose test files did not change have exactly their base check count** (Buffer, BurstQueue, Check, Error, ErrorCode,
ErrorOr, Fft, FftBank, IdleGate, IdleKernel, JsonReader, MatchedFilter, RunningMedian, StageTiming, VectorReader). The changed suites:
- fewer checks, all from section B: a call to a function that lost `ErrorOr` no longer has a check on its result (Puncture -441: the loop
  over every mode and length checked `puncture_bits(...).has_value()` 440 times; BitPacking -299, Vectors -330 (`fec_codewords.json`
  -210, `tx_frame.json` -58, `tx_shape.json` -62, `rx_decode.json` +24), FecStages -33, Payload -35, Blanker -27, FusedFilter -9, TxStages -9,
  Crc -2, Header -2, Decimator -1, Scrambler -1); and `is_error` checks inside one test that became separate abort tests;
- more checks: status tests and new tests (Demodulator +109 with the F1/F2 test, Matrix +70 new, PayloadDecode +47, ClockGrid +31,
  Equalizer +26, IdleSearch +22, Burst +14, Quantise +14, String +10 new, TxFrame +10, Tracking +8, Demap +6, Interleaver +6, FuncPointer +4
  new, HeaderBlock +4, CodewordEncoder +4, Span +3, Viterbi +3, ConvEncoder +2, RateAdapter +2);
- changed test files with the same sum: BurstStages, Mapper, Pilots, Pulse, Search, Sequences, SmallLinalg.

### 4.4 Still open from package 0083 (question 9.8)
The four doubtful expected / actual sites (both sides from the code under test, kept as they are): `puncture.test.cpp` "code rate of the
pattern equals the rate of the mode", `rate_adapter.test.cpp` "io rate x L equals the core rate x M", `scrambler.test.cpp`
"scrambler_byte against bytes ^ original", `burst_queue.test.cpp` "pushed = taken + dropped + waiting"; and the JSON reader's `\u` above
0x7F reading as `?`. Nothing changed.

## 5. HAT (items 0 and E; not C++)
The 1 h group 2 run passed (0 overruns, 540 000 000 frames, DMA interrupts on core 0, `IISM` 0, no throttle, maximum 49.7 degC with the
fan): `analysis/results/hat_bringup_0084/report.md`. The PA-control reading of `docs/hardware/hat-datasheet-notes.md` section 4 agrees
with the 74LVC1G74 datasheet; JP1 open recorded.

## 6. Pi acceptance (item F3)
`analysis/results/refactor_pi_0085/report.md` (commit `2e53370`). Placement: `demod_bench` core 3 SCHED_FIFO 70 alone; `a1_bench` core 3
FIFO 70 with the TX thread and I/O proxy on core 2, the decode worker on core 2 SCHED_OTHER, 50 % loads on cores 0-1; `isolcpus=2-3
irqaffinity=0-1` read from the board; governor performance; never throttled. Build `84e8961` AArch64 NEON.
- `demod_bench`, 200 cell-passes against task 0081: mean -0.75 %, range -2.31 % to +0.34 % (pass-to-pass noise 1.07 %); all decoded.
- `a1_bench` 0:7936:0 and 10:7936:0, two passes: decode CPU within -0.5 % to +0.6 %, wall within +1.4 %; PASS, 0 dropped.
- **The abort checks have no measurable cost.**

## 7. Verification (item F)
All at `84e8961` (C++) / `5c44e18` (the shim fix and the index):
- **Builds and counts:** section 4.3 (8 builds, 0 failed; families equal; the 15 unchanged suites equal update 71).
- **597 TX burst hashes** (`cpp/tools/tx_burst_hash`, release builds of `ae4d744` and HEAD): identical, byte for byte.
- **Full pytest:** 2122 passed, 3 failed at the first run, all three from this task and fixed in `5c44e18`: the Viterbi port shim
  (`analysis/viterbi_port_0070_shim.cpp`, compiled by its own test outside `cpp/`) still called `to_const()`, and `docs/INDEX.md` was
  out of date; the three then pass. The vector drift tests and both 144-exchange hash tests (`test_tx_build_model_0075`,
  `test_decode_model_0076`) pass.
- **Differential checker** (`analysis/demod_port_0075.py`, Python reference against C++ `demodulate`): 3000 cases (release, seed 75077) and
  300 cases (ASan + UBSan, seed 75078), **PASS, 0 failures** (`analysis/results/demod_port_0085/`). Python raised in no case of either
  run, so **no cell met a former error that is now a status** (`python_error_cpp_status` 0, `python_error_cpp_other` 0); the new statuses
  are covered by the unit tests (silent streams, erased codewords), not by the generated recordings.
- **F1/F2 before the fix:** 2.4.
- **Did any vector or test reach the new aborts before?** No: every former `is_error` test of the 69 sites constructed the wrong size on
  purpose (now abort tests); no vector file, differential case or pytest run hits an abort (all pass in the release build, where `fatal`
  is active and the tests are not expecting one).

## 8. Interpretations (all, for one look)
A1-A3 (section 1), B1-B5 (2.2), C1-C6 (3); the abort-test body form `(void)f(...).is_error()` (2.8); `HeaderTrace` /
`CodewordTrace` got their third field `scale` initialised to `0.0` in the tests (`-Wextra`, missing initialiser).

## 9. Questions for you
1. `DEGENERATE`, `NOT_FINITE`, `TOO_MANY_RESULTS` have no library user: remove them from `error_codes.json` (a drift-tested change), or keep?
2. Reading B1 (two sides of the same formula of the same received value = impossible by construction): agreed?
3. Constant-geometry checks: `MODULE_ASSERT` / `fatal` as done, or `static_assert` with `constexpr` count functions?
4. Q-c, Q-d, Q-g (2.5): error, status or abort?
5. `assert_aborts` cannot tell which abort fired (2.8): match the abort message (for example a substring of the `fatal` text on the child's
   stderr), or accept that the release run proves the `fatal` sites?
6. Raw nullable trace / timer pointers: add `Nullable<T>` (and with it the `OwnPtr` family) now, or when a second user appears?
7. `StageTimers` in every build and a `timing` tag (4.1)?
8. The four doubtful sites and `\u` (4.4).
