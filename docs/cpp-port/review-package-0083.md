<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0083 (guides 3.1: framework tags, the hand pass over every test file, `Error::reword`, `TEST_` codes, the JSON reader)
For Matthias (and the owner). Update 71, the test side of your reply of 2026-12-05 (`reply-20261205.md`); update 72 is the library side,
73 the new tests. Started from `7e4d955`. **No library result changed:** `cpp/src` changed only in `base/error_or.h` / `error.cpp`
(`reword`), `rx/demodulator.cpp` (its six `reword` sites) and the generated `ErrorCode` list; the vectors, the 597 TX burst hashes and the
144-exchange hash pass unchanged (full pytest). No Pi measurement: no library computation changed.

## 1. Framework 3.1 and tags (item A)
* Your five reference files taken as they are into `cpp/test_framework/` (`main.cpp` with its include path `"test_framework.h"`).
* **`#ifdef MODULE_DEBUG` around tests -> `.tag("debug")`:** 6 tests (`Buffer`, `Span`, `String`, `Check`, two in `ErrorOr`). The
  `#ifdef MODULE_DEBUG` inside the test "a true MODULE_ASSERT continues" stays (it chooses the expected value, not whether the test exists).
* **`#ifdef`s that stay (they do not compile elsewhere):** 2 NEON-only tests (`Blanker`, `IdleKernel`: they call NEON kernels that exist only
  in NEON builds); 5 stage-timing tests (`StageTiming` 4, `Demodulator` 1: `StageTimers` exists only with `MODULE_STAGE_TIMING`). The other
  NEON / VEXT `#ifdef`s are inside tests (an extra kernel compared where the build has it) or in a table of kernel variants, not around tests.
* **Counts per build family (passed + failed + skipped = registered):**

| build | `modem_tests` | checks | `framework_selftest` |
|---|---|---|---|
| native ASan + UBSan `vext` / `scalar` (debug) | 234 passed | 2 384 913 / 2 384 907 | 12 passed |
| native release `vext` | 228 passed + 6 skipped (`debug`) = 234 | 2 384 900 | built |
| native TSan `vext` (debug) | 234 passed, no TSan report | 2 384 913 | 12 passed, no report |
| armhf `scalar`, qemu-arm (release) | 228 + 6 skipped = 234 | 2 384 898 | 11 + 1 skipped |
| armhf `neon`, qemu-arm / AArch64 `neon`, qemu-aarch64 (release) | 230 + 6 skipped = 236 (the 2 NEON tests) | 2 386 458 | 11 + 1 skipped |
| ASan `vext` with `MODULE_STAGE_TIMING` | 239 passed (the 5 stage-timing tests) | 2 384 999 | |

* **Selftest additions:** `tests/test_cpp_module.py` checks `--only slow` (1 passed, 11 skipped), `--skip slow` (a `SKIP` line), `--list` with
  tags, exit 1 when no test ran (`--only slow --skip slow`), an unknown tag, and that `modem_tests --skip debug` skips exactly 6. **A tag equal
  to a suite name** needs a program of its own (the error is at start-up): `cpp/test_framework/selftest/bad_tag.test.cpp` -> `framework_bad_tag`
  (exit 1, "is both a suite and a tag"); it is ours, not part of your reference.
* Interpretation: your `--list` leaves out the tests a program skips by tag (a release build lists no `debug` tests); taken as it is
  (question 3 of `for-matthias-20261205.md`).

## 2. The hand pass (item B)
All 42 suites, the `base/` pilot, `cpp/tests/vectors.test.cpp` and the 10 vector checkers. Done by hand per file (five review agents in parallel,
each site judged; I reviewed the results and checked them as below).
* **Names:** every placeholder is a sentence that states the behaviour ("a forward and inverse transform give back the input and the energy
  follows Parseval"); the `Vectors` tests keep their generated name ("the vector file X agrees with the C++ module").
* **Expected / actual: 20 swapped sites fixed** (counted by a script that compares every equality and `near` check with `7e4d955`):

| file | swapped | example (now expected, actual) |
|---|---|---|
| `src/rx/blanker.test.cpp` | 2 | `blanked` counted from the output, `whole.stats.blanked_samples` |
| `src/rx/equalizer.test.cpp` | 1 | `eq_press(...)` (reference), the PRESS of the selection |
| `tests/fec_stages.test.cpp` | 2 | `n_coded` of the vector file, `coded.size()` |
| `tests/tx_stages.test.cpp` | 3 | the period of the vector file, `SCRAMBLER_PERIOD` |
| `tests/vectors.test.cpp` | 2 | `want_ok.count()` of the file, `codeword_count(length)` |
| `tests/blanker_vectors.cpp` | 1 | `n_blocks` of the file, `n / BLANKER_BLOCK` |
| `tests/equalizer_vectors.cpp` | 3 | `kappa` of the file, `EQ_KAPPA` |
| `tests/rx_idle_vectors.cpp` | 1 | the tap count of the file, `FUSED_TAPS` |
| `tests/tx_shape_vectors.cpp` | 5 | `modes.count()` of the file, `N_MODES` |
| every other file | 0 | the converter's guess was right |

  Rules used where the case is not obvious: a value from a vector file (the Python reference) is expected and the C++ constant or result
  actual; between two outputs of the code under test, the independent count or the reference implementation is expected (`blanked` counted
  from the output, the direct sum against a kernel, the scalar kernel against the fast one); for an invariant between two counters, the
  quantity named first in the description. Doubtful sites (both sides from the code under test, kept as they are): `puncture.test.cpp`
  "code rate of the pattern equals the rate of the mode", `rate_adapter.test.cpp` "io rate x L equals the core rate x M",
  `scrambler.test.cpp` "scrambler_byte against bytes ^ original", `burst_queue.test.cpp` "pushed = taken + dropped + waiting".
* **Proof of the messages:** one forced failure per file group (the actual side changed by +1): `Buffer` "size: expected 100, actual 101",
  `Fft` "size of the created transform: expected 1024, actual 1025", `Blanker` "expected 216, actual 217", `IdleSearch` "expected 2, actual
  3", `FecStages` "number of coded bits: expected 92, actual 93", `TxStages` "period of the PRBS-15: expected 32767, actual 32768",
  `Vectors` (`equalizer_vectors.cpp`) "number of tap counts: expected 4, actual 5"; restored afterwards.
* **`must()` -> `assert_ok`:** all 556 `must()` sites in test code (the vector checkers and `vector_reader` included: they run only inside a
  test, so an `assert_ok` ends that test); no test file includes `must.h` any more; `assert_no_error` for `ErrorOr<void>`. The tools keep
  `must()` (206 sites). **`assert_*` where later checks depend:** a `has_value` check followed by `if (...) return / continue` became one
  `assert_*` (same check count); consequence: where the old code skipped one case of a loop and went on, the test now ends at the first
  failure (`tx_frame` burst round trip, some vector checkers). Where a loop over bursts should go on after one failure (`Demodulator`),
  `expect_*` and `continue` stay.
* **Descriptions:** the intent where the expected value is a bare number or the check is an invariant; the expression text where it already
  says it.
* **Casts:** the pilot's 37 casts removed (33 integer pairs plus four `static_cast<uint64_t>(t.calls())`-style casts on the actual side);
  other files a few; casts stay for `enum class` against an integer and for real float / integer conversions.
* **Check counts (the acceptance):** the update 70 figure counts no `assert_ok` (the old `must()` was no check), so every new `assert_ok`
  adds one. To compare like with like, update 70 (`13a7c5d`) was rebuilt with `must()` counting one check: 2 384 788 (`vext`), 2 384 782
  (`scalar`). **Every suite of the new build has exactly the count of that build**, apart from the four suites changed on purpose: `Error`
  9 -> 16 (three new `reword` tests), `ErrorCode` 51 -> 37 (drift test rewritten on the JSON reader; 17 codes), `VectorReader` 54 -> 11 and the
  new `JsonReader` 175 (the JSON tests moved and extended). So no check was dropped, added or merged by the hand pass.
* **Mutation spot check:** CRC-32 final xor and the quantiser's rounding (nearest -> truncation) changed in the library: 13 tests failed
  (`Crc`, `FecStages`, `TxStages`, `Quantise`, `Demodulator`, `Vectors` of five files); restored.

## 3. `Error::reword` (item C)
`reword(context)`: same code; message = context, a new line, four spaces, `due to: ` and the old stored message; context alone when there was
none; the code name only in `message()`, once. The six `demodulator.cpp` sites pass only their context
(`sel.error().reword(String::from_literal("header stage: equaliser training"))`). Tests in the suite `Error`: one reword, two chained
rewords (your "bake cookie" example with `NOT_SUPPORTED` as the code: the example's `OVEN_TOO_COLD` is not one of ours), no stored message,
the code name once. **For update 72:** all six sites go away with the status-code table (five equaliser / clock-grid failures become a
counted `DemodStatus`, the sixth is the payload decode error); `reword` then has no library caller, only its suite; it stays.
`JsonDocument::parse_file` (test code) uses `reword(path)` for parse errors.

## 4. `TEST_` error codes (item D)
One code: `TEST_ARGUMENT_OUT_OF_RANGE` (0xF003, group `test` 0xF0; the low byte repeats the general code). The readers need no other: every
failure of a test utility (a file that cannot be opened or read, malformed JSON, a raw file whose size is not a multiple of the element, bad
hex) is "an input it cannot use"; an allocation failure passes the library's `OUT_OF_MEMORY` up unchanged. Generated into the same list
(header, name table, JSON; the drift tests follow). **`tests/test_cpp_constants.py::test_test_error_codes_are_not_used_by_library_code`**
scans `cpp/src` outside `*.test.cpp` and fails on any `TEST_` code (checked with a probe file), and checks that each `TEST_` code names a
general code with the same low byte.

## 5. The JSON reader (item E)
`cpp/tests/json_reader.h/.cpp`, split out of `vector_reader` (which keeps the raw sample files and hex, and includes the JSON reader for the
checkers). Behaviour on malformed input: **an error value** (`TEST_ARGUMENT_OUT_OF_RANGE`, with the cause and the position, `parse_file`
adds the path in front by `reword`), never an abort; reading a value as the wrong type (`as_number()` of a string) is a programming error of
the test and aborts, as before. **Stricter than before** (it used to accept any escape and anything `strtod` reads): RFC 8259 grammar for
strings (only the defined escapes, `\u` with four hex digits, no raw control character) and numbers (no leading zero, no `+`, no hex, no bare
`.5`); **plus Python's `NaN`, `Infinity`, `-Infinity`**, which `json.dump` writes and two vector files contain (`tx_frame.json`,
`bursts.json`); `\u` above 0x7F reads as `?` (no vector file has one). Nesting up to 64 levels. Suite `JsonReader` (16 tests): containers,
every escape, numbers to the extremes of the vector files (1e300, 9.16e-29, 123456789012) and of double, the three Python tokens, literals
and whitespace, nesting 64 / 65, and every error path (unexpected end, bad token, bad escape and control character, bad number, trailing
text, unclosed or wrongly closed containers, a file that cannot be opened, the message text); plus "every JSON file the C++ tests read
parses" (all 39 vector files and `error_codes.json`). The `ErrorCode` drift test reads `cpp/generated/error_codes.json` with it.

## 6. Your three questions (`for-matthias-20261205.md` section 3)
1. Counts across builds (NEON-, VEXT- and timing-only tests): **open**; done per build family as proposed (section 1).
2. Aborts and signatures (`ErrorOr<T>` -> `T`; `fatal` against `MODULE_ASSERT`): **open**; needed for update 72.
3. `--list` and skipped tags: **open**; the reference is taken as it is.

## 7. Deviations from the guides
None beyond the interpretations above. `TRY_ASSIGN` / `DEMOD_TRY` stay (approved for now, style guide 2.6).
