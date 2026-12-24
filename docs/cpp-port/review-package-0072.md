# Review package: C++ task 0072 (TX chain)
For Matthias. Claude Code wrote the code; you review only. Python is the executable specification; the port continues from task 0070 (`review-package-0070.md`). Modules: scrambler (5a), frame header and header block (5b), payload encode (5c), mapper / pilots / training (5d), pulse shaping and burst build (5e); long runs (5f) in section "Results of the long runs". Nothing here changes the Python receiver, the modem, the waveform, frame v1 or any on-air byte; **no goodput change**.

## Your open questions of task 0070, answered by the planning chat (update 60): open for your veto
Taken as decided; overrule them in your review if you disagree.
| question (`review-package-0070.md` section 4) | answer | done in 0072 |
|---|---|---|
| `PORTING_NOTES.md` a full copy of the porting guide? | no: a short file of decisions with links; the porting guide is the one source | unchanged |
| quantise before or after the deinterleaver? | before, on the kept LLRs of a codeword; `deinterleave_soft` works on int8 | as built in 0070 |
| quantiser constants in the generated constants header? | yes | item 5d: `QUANT_BITS`, `QUANT_TARGET`, `QUANT_QMAX` from `sim/viterbi_int.py` (also `TRAINING_FRANK_M`, `PRBS9_TAP`), `quantise.h` uses them |
| next module | the scrambler, then the TX chain | items 5a-5e |
| `numpy_permutation_reference.py` | obsolete (ADR 0018 uses xorshift32 Fisher-Yates) | banner at the top of the file |
| `interleaver_long` stage vector | Python-only; our K = 3998-4000 codewords cover the C++ side | unchanged |

## Modules 5a-5c
Scrambler (5a), frame header and header block (5b), payload layout and integer TX chain (5c). Python is the executable specification (`sounder/coding.py`, `sounder/frame_v1.py`, `modem/fec.py`); nothing in Python, in the guides or in the 0070 modules was changed. No goodput effect. Scalar integer code only (no NEON: the stages are a few thousand byte operations per burst; no budget item asks for more).

### Files (lines)
| file | lines | what |
|---|---|---|
| `src/frame/scrambler.h/.cpp` | 51 + 95 | PRBS-15 (`prbs15`, `scrambler_bits`), one XOR for both directions (`scramble_bits`, `scramble_bytes`, `scrambler_byte`) |
| `src/frame/header.h/.cpp` | 84 + 172 | `Header`, pack / unpack, `callsign_hash`, `sinr_code`, `sinr_from_code`, `ack_bitmap`, `bitmap_flags` |
| `src/frame/header_block.h/.cpp` | 55 + 76 | `encode_header_block` (QPSK 1/2, 364 bits), `HeaderBlockDecoder` (soft int8 -> deinterleave -> 0070 `decode_codeword` -> pack -> unpack) |
| `src/frame/payload.h/.cpp` | 61 + 148 | `codeword_count/size`, `payload_length`, `user_length`, `n_symbols`, `payload_layout`, `frame_payload`, `descramble` |
| `src/frame/tx_frame.h/.cpp` | 76 + 137 | `TxFrameEncoder::encode_payload`, `encode_burst` (the entry point of the long run 5f), `rate_index`, `payload_coded_bits` |
| tests next to the code: `*.test.cpp` | 88, 122, 89, 134, 151 | unit tests of the five modules above |
| `tests/tx_stages.test.cpp` | 245 | `sim/vectors/stages/tx_stages.json` read directly |
| `tests/run_vectors.cpp` (+ kind `tx_frame`, about 300 lines) | 606 | generated cases |
| `tests/tx_inputs.h/.cpp` | 16 + 15 | test-only payload generator (xorshift32, same bytes as the Python generator) |
| `tools/gen_cpp_tx_vectors.py` (`--check`) | 302 | writes `tests/vectors/tx_frame.json` (142 kB) |
| `tests/test_cpp_module.py` | +6 | `test_cpp_tx_frame_vectors_are_current` |
`tools/gen_cpp_constants.py` was **not** changed: every constant needed was already generated (`SCRAMBLER_*`, `PRBS15_TAPS`, `HEADER_*`, `CALLSIGN_FIELD_LEN`, `SINR_CODE_*`, `MAX_*`, `CRC_BYTES`, `CW_USER`, `MODE_*`, `RATE_MASK`, `MODE_MASK`).

### Design
Same rules as 0070: every function handles one unit (one header, one payload, one burst) and keeps nothing between calls (rules 1 and 2 of the answers page); the objects (`Scrambler`, `HeaderBlockDecoder`, `TxFrameEncoder`) hold constant tables or scratch sized in `create()`, methods that only read are `const`; no allocation after `create`, no thread, no global, errors as `ErrorOr`. The scrambler's 32767-bit period is computed in `create()` (porting guide 3: tables are computed by the C++ code); an offset is an index, so any `seq` costs nothing. Scrambling and descrambling are one function (`scramble_bytes` / `scramble_bits` XOR in place); `descramble` works byte by byte on the decoder's bits and needs no scratch. Header, callsign hash, SINR byte and ACK bitmap are free functions on a plain `Header` struct with the exact field widths of the frame definition. The integer TX path stops where Python's `fec.encode_block` calls `qam_map`: header block and payload block as coded, interleaved bits (0 / 1 per byte); the mapper, pilots and shaping are float modules for later. `TxFrameEncoder` scrambles in the packed domain (`frame_payload`, then `scramble_bytes`, then `unpack_bits` per codeword) which is bit-identical to Python's `bytes_to_bits(framed) ^ scrambler_bits(...)`.

**Entry point of the long differential run (item 5f):**
```cpp
ErrorOr<TxFrameEncoder> TxFrameEncoder::create();
ErrorOr<BurstBits> TxFrameEncoder::encode_burst(const Header& header, bool has_payload, int32_t mode, int32_t rate,
                                                Span<const uint8_t> user, Span<uint8_t> header_bits /*364*/, Span<uint8_t> payload_bits);
ErrorOr<int32_t> payload_coded_bits(int32_t n_user, int32_t mode);   // size of payload_bits (<= MAX_PAYLOAD_CODED_BITS = 128192)
```
It does what `build_burst` does up to the bits (sets mode, rate, length from the payload; data frame with `ack != 0`, empty payload and too long payload are errors). The driver compares `header_bits` and `payload_bits` with Python's `fec.encode_block` output with `fec.qam_map` replaced by the identity (what `tools/gen_cpp_tx_vectors.py` does). `BurstBits.header` returns the header as sent, `payload_bits` / `n_codewords` the sizes. The receive-side counterparts for a round trip are `HeaderBlockDecoder::decode` and `descramble`.

### Deviations from and interpretations of the guides
1. Namespace `modem`, files in `src/frame/` (new files `scrambler`, `header`, `header_block`, `payload`, `tx_frame` next to `crc`): the layout is the 0070 proposal; yours to change.
2. `<cmath>` (`floor`, `isfinite`, `fabs`) in `sinr_code` and `rate_index` (guide 2.3). No other standard library.
3. Plain structs `Header`, `PayloadLayout` (fixed arrays of `MAX_CODEWORDS`), `BurstBits`, `SinrReport` are returned and passed by value or reference; `Header` has no constructor (`header_defaults()` is the "default constructor"); a `Header` is 24 bytes, `PayloadLayout` 204 bytes on the stack.
4. Small stack arrays: 22-byte header, 176-bit header info, 32-byte callsign text, 20 flags (guide 3.4 "no large objects on the stack": all below 256 bytes); no array above 204 bytes except in tests.
5. `ErrorOr<T>::value()` on a temporary aborts in the debug build (destroyed unchecked): the module code always checks `is_error()` first; the tests use `release_value()` on temporaries (a pattern of the 0070 tests).
6. Tests: own xorshift32 payload generator (`tests/tx_inputs.*`), the JSON reader and SHA-256 of 0070; `NAN` / `INFINITY` from `<cmath>` in the test code.
7. No SIMD, no vector extension in these modules.

### Where the Python spec was ambiguous or the C++ is stricter / different (every item is for your decision)
1. **`Header.source` is bytes, not a string.** The struct holds the 8 field bytes as on the air (upper-case, space padded); `callsign_text()` gives Python's rstrip-ed text (whitespace set of `str.rstrip` for ASCII: 9..13, 28..32). Python decodes received bytes above 0x7F with `errors="replace"`; C++ keeps the byte. `header_pack` and `callsign_hash` return an **error** for a byte above 0x7F where Python raises `UnicodeEncodeError` (a hostile on-air callsign makes the Python receiver's ACK path raise; the C++ one returns an error: a hardening item, guide 7 of the porting guide, for the receiver module).
2. **Field types are exact widths** (`uint8_t type`, `uint16_t seq`, ...). Python raises `struct.error` for values that do not fit (`type` above 15, `sinr` or `flags` above 255, negative numbers); in C++ only `type` above 15 stays representable and is an error. Python masks `version`, `mode`, `rate`, `dest`, `seq`, `ack` when packing; so does C++ (tested with `mode = 31`, `rate = 7`, `version = 17`).
3. `header_unpack` accepts more than 22 bytes (the Python slices ignore the rest) and returns an error for fewer. A wrong CRC is `crc_ok = false`, not an error (as Python).
4. `callsign_hash` accepts at most 32 characters after stripping (Python: any length): the limit sizes a stack buffer; a callsign has 8. White space stripped on both ends is the ASCII set of `str.strip`.
5. `sinr_code(double)`: Python `None` is NaN here; `inf` and `-inf` also give 255 (`np.isfinite`), as in Python. Rounding: `floor(x + 0.5)` clipped to 0..254 in double, as Python (tested at every exact .5 step).
6. `user_length(length)` returns an **error** for `length < 4` where Python returns a negative number; `descramble` returns an error for fewer than 4 bytes (Python indexes with negative slices there) and for a bit count that is not a multiple of 8 (Python: `packbits` pads).
7. `payload_layout` returns an error above 16 codewords (Python returns longer lists); `codeword_count` / `codeword_size` have no such limit (like `codeword_sizes`). `payload_length` / `frame_payload` limit at 7936 user bytes as Python. `payload_length(-1)` is an error (Python returns `n_user + 4`).
8. `has_payload` uses `CRC_BYTES` for the literal 4 of `length > 4`.
9. `rate_index(double)`: kept for the TX entry; `encode_burst` takes the index (0 / 1 / 2) directly, Python takes the symbol rate. A rate above 2 is an error.
10. The mode is the ladder index 0..10 only (Python `fec.mode` also takes names, dicts and ids).
11. The payload bits of a codeword are not padded to whole symbols (the mapper pads with zero bits, `qam_map`); `PayloadLayout.coded[]` has the unpadded counts and `.symbols[]` the padded symbol counts. `n_symbols` is `fec.n_symbols`, placed in `frame/payload` (the 0070 modules were not touched).
12. The header block decoder takes **quantised int8 soft values in transmission order** (the output of the quantiser of 0070 on the demapper's LLRs; QPSK LLRs, more than 0 = bit 0); the float demapper is a later module. `rx_v1` decodes the header with the float Viterbi; by audit 5.4 B the integer scalar kernel is normative, so a header decoded from the same LLRs can differ from Python's only where the two decoders differ (ties, quantisation), as for the payload codewords.
13. The Python `Header` default callsign `CALLSIGN` ("OE3TEC") is a station setting, not a frame constant: `header_defaults()` sets 8 spaces.

### Results
* **Tests**: 21 test programs, 0 failed, in each of three builds: native ASan + UBSan `MODEM_SIMD=vext`; native `--simd none`; armhf NEON under qemu (`cross-test`, production kernel `neon`). All with `--build-dir cpp/build/agent5abc`. New programs: `scrambler.test` (24432 checks), `header.test` (56), `header_block.test` (505), `payload.test` (18578), `tx_frame.test` (383), `tx_stages.test` (549); `run_vectors` 9941 checks with the new kind. Seven mutations of a copy of `tx_frame.json` (digest, header bits, packed header, CRC flag, SINR code, soft decode, scrambler digest) were all detected (7 failures).
* **Stage vectors `tx_stages.json` read directly** (bit-exact): `prbs15` (period digest and first 64 bits), `scrambler` (5 seq values, 64 bits and 2000-bit digests, also through the offset form), `callsign_hash` (5), `sinr_code` (12), `sinr_from_code` (5), `header` (3: pack, unpack, corrupted copy), `header_block` (196 symbols: the data bits of the QPSK map and the pilot positions), `codeword_split` (9), `payload_too_long`, `frame_payload_20` / `_600` (framed, scrambled, descramble), `descramble_one_error`, `modes` (`n_symbols`).
* **Generated vectors `tests/vectors/tx_frame.json`** (142 kB, `python3 tools/gen_cpp_tx_vectors.py --check` current; pytest wrapper added): prbs15 30 (offsets incl. negative and 100000), scrambler 33 (incl. 64000 bits), callsign_hash 53, sinr_code 270 (every exact half step) + `sinr_from_code` 256, ack / bitmap_flags 51, headers 26 (field extremes, odd callsigns, masked fields, corrupted copies), codeword_sizes / payload_length / payload_layout 93 (all 11 modes), frames 76 (all 11 modes x 1 / 20 / 250 B, the 495 .. 7936 byte steps with 3 modes each, 5 seq values, ACK and header-only frames; 27 with full bits, the rest by SHA-256 of the bits), errors 4, descramble 11 (up to 7936 B, flipped bits), header_decode 8 (0 to 10 sign flips).
* Not done: no long run (item 5f is yours to start; the entry point is `encode_burst`); no timing (the integer stages are tiny next to the Viterbi).

### Open questions
1. Should `Header.source` stay bytes with `callsign_text()` (this draft), or a `String`? (a `String` would allocate on the processing path)
2. Item 6 above: error instead of Python's negative `user_length` / odd `descramble` for fewer than 4 bytes. Right for the receiver (hostile `length` field)?
3. Where `n_symbols` should live (`fec/puncture` next to `coded_bits`, or `frame/payload` as now).
4. The ACK bitmap helpers take `uint8_t` flags (0 / 1); acceptable instead of a bool array (no `std::vector<bool>`, guide 2.2)?

## Modules 5d-5e
Task 0072 items 5d (mapper, pilots, Frank sequences, quantiser constants) and 5e (RRC shaping, ramp, burst build). Python is the specification (`sounder/frame_v1.py`, `sounder/qam.py`, `sounder/pulse.py`, `sim/viterbi_int.py`). Nothing here changes Python, the waveform or an on-air byte; **no goodput change**.

### Files (lines)
| file | lines | what |
|---|---|---|
| `src/tx/mapper.h/.cpp` | 28 + 57 | Gray 4 / 16 / 64-QAM `qam_map` (zero padding of the last symbol), `corner_amplitude`, `qam_symbol_count` |
| `src/tx/pilots.h/.cpp` | 31 + 98 | `pilot_block_length`, `pilot_mask`, `pilot_values` (PRBS-9 run from the start in every call, no table), `insert_pilots` |
| `src/tx/sequences.h/.cpp` | 23 + 32 | `frank(m)`, `segment_amplitude(sps)` |
| `src/tx/pulse.h/.cpp` | 39 + 116 | `rrc_taps` (RRC alpha 0.2, optional Kaiser window renormalised to unit energy), `ramp_window` (rc / hann2 / blackman), `shape_add` (full convolution accumulated into the output) |
| `src/tx/burst_stages.h/.cpp` | 70 + 157 | the two stages as free functions: `header_segment_symbols`, `payload_segment_symbols` (bits -> symbols) and `render_burst` (symbols -> samples: shaping of both segments, ramps, RMS scaling), plus `burst_sample_count` and the peak positions |
| `src/tx/burst.h/.cpp` | 81 + 196 | `BurstBuilder::create(max_user_bytes, kaiser_beta)`, `burst_length`, `max_burst_length`, `build_burst`: composition of `TxFrameEncoder::encode_burst` (5a-5c) and the two stages |
| unit tests `src/tx/*.test.cpp` | 87 + 49 + 110 + 113 + 126 + 158 | one per module |
| `tests/tx_shape_vectors.h/.cpp` | 15 + 394 | kind `tx_shape` checker (test-only; `run_vectors.cpp` got one include and one `else if` branch) |
| `tools/gen_cpp_tx_shape_vectors.py` | 144 | generator with `--check`; writes `cpp/tests/vectors/tx_shape.json` (101 kB), `burst_tx_d64qam56_14k.cf32` (84 kB), `burst_tx_d64qam56_7k.cf32` (97 kB) |
| `tools/tx_bench.cpp` | 129 | board timing tool of item 5f(iii) (not run on the board) |
| changed | | `tools/gen_cpp_constants.py` (+10: group `quantiser`), `cpp/generated/modem_constants.h/.json` (regenerated, +5 constants), `src/fec/quantise.h` (literals removed, includes the header), `tests/test_cpp_module.py` (+1 drift test) |

### Design
`build_burst` is a composition of three separately testable steps with explicit buffers between them: (0) `encode_burst` of 5a-5c gives the header and payload bits; (1) `header_segment_symbols` / `payload_segment_symbols` turn bits into the two symbol segments (QAM map per codeword, as `encode_payload` maps per codeword, pilots every 16 symbols, Frank preamble and training, amplitude `sqrt(sps / 16)`); (2) `render_burst` shapes the base segment (32 samples per symbol) and the payload segment (8 / 16 / 32) into one cleared buffer, adds them (the filter tails overlap as in Python), applies the ramps and the optional RMS scaling. The stages are free functions; the class only owns scratch (header bits, payload bits, symbol buffers, a ramp buffer) and the constant RRC taps of sps 8 / 16 / 32, all allocated in `create(max_user_bytes, kaiser_beta)` for the largest payload in every mode. Nothing is carried from one call to the next (rule 1 / 2 of the answers page; test: the same burst before and after other bursts, and from a builder of another size, is bit-identical). The taps depend only on the Kaiser beta given to `create()` (like the Viterbi tables on the code); ramp length and shape and the RMS target are per-call arguments (`BurstRender`). The caller owns the output buffer (`burst_length()` / `max_burst_length()` give the size).

```
BurstBuilder::create(max_user_bytes, kaiser_beta)           // KAISER_BETA = 6.0 is the frame_v1 default, 0 = plain RRC
ErrorOr<int32_t>   burst_length(has_payload, mode, rate, n_user) const
ErrorOr<BurstInfo> build_burst(header, has_payload, mode, rate /*index 0..2*/, user, BurstRender, Span<complex<float>> out)
BurstRender burst_render_defaults()                        // ramp 4 symbols, raised cosine, no RMS scaling (NaN)
```
**Composition with 5a-5c is complete** (`tx_frame.h` of the other agent was used as it stands; no change to it was needed).

### Float type and error bounds
Scalar code, no NEON, no `-ffast-math`. **float32** for symbols, taps and samples (porting guide 4: float first; the precision study covers the receiver, the TX path has no wider need: an output sample is a sum of at most 17 products of values near 1 with taps below 0.3). Constants (levels, Frank phases with the angle reduced in integers first, pilots, RRC taps, Kaiser window with a series for I0, ramp windows) are computed in double and rounded once. The convolution accumulates in float in a fixed order. Bounds: integer stages (mapped bits, pilot positions, burst length, peak positions, symbol counts) exact; symbol values within 1e-6 absolute (unit-energy symbols; float rounding is 6e-8); taps and ramps within 1e-7; shaped samples within 1e-6 absolute for unit-size symbols and **within 1e-5 of the burst RMS** for complete bursts (the criterion of the task).
Largest errors measured (native ASan, `none`, armhf NEON all within these; NEON run in brackets where it differs): mapper 3.6e-8, pilots 0 (identical float), Frank 2.5e-15, RRC taps 0 (identical float; the compare value is the Python double rounded to float, so the taps carry the float rounding of at most 1.5e-8 against the double), ramps 6e-8, shapes 6.1e-8 (6.7e-8), **complete bursts: 1.2e-7 absolute = 4.87e-7 of the RMS (NEON 1.07e-7 = 4.36e-7), i.e. 20 times below the bound**. Vectors: the 4 bursts (ACK, 16-QAM 3/4 at 28.3, 64-QAM 5/6 at 14.15 and at 7.08 ksym/s: all three payload rates), 15 mapper cases with zero padding, 36 pilot cases (spacings 8 / 16 / 32 / 72), 9 ramps, 4 shapes, plus the stage vectors `mapping` (3 tables), `modes` (11), `frank`, `pilot_mask` (6), `pilot_values` (3 + the 511 wrap), `segment_amplitude`, `shape`, `ramp`, `pulse_taps.json` (6 tap sets). 3774 checks in the `tx_shape` file alone.

### Quantiser constants (item 5d)
`QUANT_BITS` (8), `QUANT_TARGET` (0.5) and `QUANT_QMAX` (127) now come from `sim/viterbi_int.py` (`make_decoder` defaults and `qmax_of`) through `tools/gen_cpp_constants.py` into `modem_constants.h`; `quantise.h` lost its two literals and includes the header; `tests/test_cpp_constants.py` (drift test) is green. The same group holds `TRAINING_FRANK_M` (6, from `frame_v1.TRAINING`) and `PRBS9_TAP` (5, from `coding._lfsr(9, 5, ...)`): the Python sources have these as literals inside a call, so the generator states the source in the comment and asserts what it can (`len(TRAINING) == TRAIN_LEN`).

### Deviations from or interpretations of Matthias's guides
1. **Scope of `build_burst`**: the default shaping only. Ported: Kaiser or plain RRC (create argument), ramp 1 .. span/2 symbols in three shapes, RMS scaling. **Not ported** (Python study options of task 0031): `ramp_mode "taper"`, the "extend" mode with a ramp above span/2 (extra symbols), `preamble_ramp`, other RRC spans. They return an error instead of silently differing.
2. **Pilot spacing in `build_burst` is the constant 16** (`PILOT_SPACING`), because `frame_v1.build_burst` has no argument for it. `insert_pilots` / `pilot_mask` take any spacing >= 2 and are tested at 8 / 16 / 32 / 72. The long run of item 5f(i) ("random pilot spacings") cannot compare whole bursts at other spacings against Python: open question 1.
3. **Rate as an index** (`rate` 0 / 1 / 2, use `rate_index(symbol_rate)` of `tx_frame.h`), not a symbol rate in Hz.
4. **No allocation per call, but large output buffers**: the caller provides the samples (up to 2.1 M `complex<float>` = 16.6 MB for 7936 B of QPSK 1/2 at 7.08 ksym/s); `create(max_user_bytes)` takes the payload limit so that a station that only sends short frames does not allocate for 7936 B.
5. **`std::complex<float>`** as the sample type (style guide 2.6 allows it); `<cmath>` (`sin`, `cos`, `sqrt`, `pow`) in the mapper, sequences, pulse and burst stages (guide 2.3, as the quantiser).
6. **PRBS-9 has no table**: `pilot_values` runs the LFSR from the start in every call (nothing to own, nothing carried); at most about 4600 steps per burst.
7. **Test-only**: `tests/tx_shape_vectors.cpp` is a helper outside `src/` (the 0070 convention) so that `run_vectors.cpp` stays small; it reads the stage files of `sim/vectors/stages/` directly. `tools/tx_bench.cpp` uses POSIX `clock_gettime` (as `viterbi_bench`).
8. **`-fcx-limited-range` is not needed**: complex values are handled as pairs of floats in the loops. The NEON cross build contracts `a * b + c` into fused multiply-adds (GCC default `-ffp-contract=fast`, not `-ffast-math`); the errors above include it.

### Results of the builds
* `bash cpp/build.sh --build-dir cpp/build/agent5de` (native -O1, ASan + UBSan, `MODEM_SIMD=vext`): 27 test programs, 0 failed (the 6 new unit tests 2393 + 296 + 18799 + 2488 + 442 + 446 checks; `run_vectors` 13715 checks).
* `bash cpp/build.sh test --simd none ...`: 27 programs, 0 failed.
* `bash cpp/build.sh cross-test ...` (armhf -O3 NEON, qemu-arm in docker): 27 programs, 0 failed.
* `pytest tests/test_cpp_constants.py` and the `*_vectors_are_current` tests of `tests/test_cpp_module.py`: passed; `tools/gen_cpp_tx_shape_vectors.py --check` and `tools/gen_cpp_constants.py --check`: up to date.
* `cpp/tools/tx_bench.cpp` (PC, release -O3, not the board; 7936 B, 28.3 ksym/s, 5 repetitions): 4.8 ms (64-QAM 5/6) to 21.8 ms (QPSK 1/2) per burst, ratio to air time 0.008 to 0.009 on the PC, of which the shaping alone is 3.6 to 18.0 ms (about 75 %). **This is not the board number**: item 5f(iii) must measure it on the A7 (usage in the file header: `tx_bench [--bytes N] [--rate R] [--reps K] [--mode M]`). If the A7 is about 10 times slower than this PC, shaping would be the part a NEON kernel replaces.

### Open questions
1. `build_burst` of Python uses the fixed spacing 16; should the C++ builder get a spacing argument for the 5f(i) differential run (then the Python builder needs one too, which this task may not change), or is the spacing tested through `insert_pilots` only (this draft)?
2. Sample type: `std::complex<float>` (this draft) or interleaved `float` pairs for the I/O adapters (the SX1255 path converts to 16-bit anyway)?
3. Is a per-call `BurstRender` (ramp, shape, RMS) and a `create`-time Kaiser beta the right split, or should the taps be recomputed per call (about 0.1 ms)?
4. Free functions in `burst_stages.h` plus a thin class (this draft), or all of it in the class?

## Results of the long runs (item 5f)
* **(i) sim-box** (54 jobs, 27 min): 3 x 10^6 random bursts (all 11 modes x 3 symbol rates, payload 1-7936 B, about 10 % header-only / ACK, random header fields), built by the Python builder and by `TxFrameEncoder` + `BurstBuilder`: coded header and payload bits and `BurstInfo` identical in every case, **0 mismatches**; largest relative error (against the array RMS, bound 1e-5) samples 6.8e-7, symbols 9.0e-8. Frame v1 fixes the pilot spacing at 16 (no header field, `build_burst` has no argument), so whole bursts run at 16; the random spacings 8 / 16 / 32 / 72 of the task are compared at the `insert_pilots` stage in every case (4.6e-8). `analysis/results/tx_port_0072/report.md`, driver `analysis/tx_port_0072.py`, checker `cpp/tools/tx_port_check.cpp` (standalone: reads the case file Python writes).
* **(ii) PC, ASan + UBSan**: 10^5 bursts of the same generator, 0 mismatches, no sanitizer report (samples 6.6e-7). `analysis/results/tx_port_0072_sanitizer/report.md`, `cpp/tools/run_tx_sanitizer_long.sh`.
* **(iii) board** (idle, `performance`, 1296 MHz throughout, 37-42 degC): `build_burst` of a 7936 B burst at 28.3 ksym/s 30.9 ms (64-QAM 5/6) to 128 ms (QPSK 1/2), 0.052-0.060 of a core at 100 % TX occupancy, the spike proxy's figure (0.055): criterion B unchanged, **no NEON shaping kernel** (scalar float32 stays). `analysis/results/tx_board_0072/report.md`.

