<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0089 (guides 3.4, refactor round 3)

For Matthias. Planning update 77, task `tasks/0089-update77-guides-3-4-refactor-round-3-lo-effect-scan-knobs-tracking-study-hat-group-5.md`
part A, against `cpp-style-guide.md` 3.4 and `porting-guide.md` 3.3 (not edited), your answers of `reply-20261208.md`. Base: `08e918d`. Every
decoded result is bit-identical to 0087 (section 8); only the status of a failed round is finer (A.3). Every reading where a rule or the task leaves a
choice is marked **Interpretation** and collected in section 10; questions in section 11. This package replaces the working notes
`review-package-0089-part1-notes.md` (A.1, A.2, A.5, A.6; merged here, the notes file is removed).

Reused: `review-package-0087.md` (form, verification commands, counts), `analysis/demod_port_0075.py` (differential checker), `cpp/tools/tx_burst_hash`,
the `HeaderSweep` / `LayoutSweep` suites (statistics of A.3), `tests/test_cpp_constants.py` (the `TEST_` code scan, model of the `forward.h` scan).
Existing: style guide 6.1 (the rule), no earlier forward-declaration list. New: `cpp/src/forward.h`, `tests/test_cpp_forward_h.py`, the five status values.

| commit | item | what |
|---|---|---|
| `1348954` | A.1 (answer 1) | `NullableOwnPtr` without `operator->` |
| `68ac863` | A.2 (answer 2) | `cpp/tools/i2s_file.h` on `Span`; the spike's I2S tools built against `cpp/src` |
| `b8d454c` | A.2 | the board check of the rebuilt `i2s_play` / `i2s_rec` (parent) |
| `74836a9` | A.5, A.6 | the copy rule without a number; 0086 questions 2-5 closed |
| `979c0f9` | A.3 (0086 answer 5) | one `DemodStatus` value per cause; checker, `rx_chain.h`, `sim/iqloop`, protocol document |
| `5997139` | A.4 (style guide 6.1) | `cpp/src/forward.h`, the include pass, the scan |
| (this file) | A.7 | the package, the verification |

## 1. A.1: `NullableOwnPtr` without `operator->` (answer 1; commit `1348954`)
- Removed from `cpp/src/base/pointers.h`: `NullableOwnPtr::operator->` and its `MODULE_ASSERT` text "NullableOwnPtr::operator-> on a null
  pointer". `OwnPtr::operator->` / `ref()` never went through it (they read `m_inner.m_pointer` as a friend), so `OwnPtr` is unchanged.
- **Users moved onto `get()` (the pointer list):** the library, the tools and the other tests had **no** user of `NullableOwnPtr::operator->`
  (grep, and the build without the operator compiles). The only users were in `cpp/src/base/pointers.test.cpp`, test "NullableOwnPtr is null by
  default, takes an OwnPtr, moves and clears": `slot->value` (twice), `other->value`, `from_owner->value`. The block that read the object twice now
  takes the `NonNull` once into a block-local variable (style guide 5.6 example) and checks a write through it; the single reads call `get()->`.
- **Abort-test list:** the debug-tagged test "NullableOwnPtr::operator-> on null aborts in debug builds" (one `assert_aborts` on the removed text)
  is deleted with the assert; no other test, pytest or list names the text. The text remains only in the historical record
  `review-package-0087.md` section 5.1.
- A compile-time check (no test count): a detection trait in `pointers.test.cpp` asserts that `NonNull` and `OwnPtr` have `operator->` (the
  detector works) and that `Nullable` and `NullableOwnPtr` have none.
- **Interpretation A1-a:** the `get()` / `NonNull` pattern is applied in the test code too, although test code may use references (9.3): the test
  shows the pattern the guide prescribes.

## 2. A.2: `cpp/tools/i2s_file.h` on `Span` (answer 2; commits `68ac863`, `b8d454c`)
- `put_le` / `get_le` take the whole header span, an offset and a byte count (`Span::slice` checks the range in debug builds);
  `encode_header(const Header&, Span<uint8_t>)`, `decode_header(Span<const uint8_t>, Header&, uint16_t&)`; both `fatal` when the span is not 64
  bytes (a programming error of the caller). The returned message stays `const char*` (static text, exception of 2.7). The file format is unchanged.
- Call sites, one line each (porting guide 8, "kept working as far as needed"): `cpp/tools/stageb_convert.cpp` (`decode_header`),
  `cpp-spike/src/i2s_play.cpp` (`decode_header`), `cpp-spike/src/i2s_rec.cpp` (`encode_header`, two calls).
- `cpp-spike/build.sh`: the include path `-I../cpp/src` and `../cpp/src/base/check.cpp` for `i2s_rec` / `i2s_play` in every variant that builds
  them (native, cross, cross-scalar, cross-a64); nothing else of the script changed. `tests/test_i2s_file.py` compiles the two spike tools the same way.
- **Interpretation A2-a:** "nothing else of the spike changes" read as "no change beyond what the new signature forces": the three call
  expressions wrap the existing `uint8_t hb[64]` in a `Span`; arrays, I/O and options untouched; `Span` got no array constructor.
- **Interpretation A2-b:** the spike tools are built without `MODULE_DEBUG` (as before): `Span`'s index checks are compiled out there, the two size
  checks of the header functions are `fatal` and active in every build.
- Checks: old and new AArch64 tools under `qemu-aarch64` on the same 5000 random frames: frame files byte-identical except `start_time_ns` (by
  design), playback output byte-identical. **Board (`b8d454c`):** the rebuilt tools equal the previous build on file devices and on a live loop
  capture with the cabling as it is (LO line -62.79 against -62.81 dBFS); the new build is the default on the Pi.

## 3. A.3: one `DemodStatus` value per cause (0086 answer 5; commit `979c0f9`)
### 3.1 The values
| # | value | succeeded | cause (site in `rx/demodulator.cpp`) | reachable through `demodulate()` | test |
|---:|---|:---:|---|---|---|
| 0 | `NO_HEADER` | no | no round gave a header stage (refine invalid, segment outside the stream) and no round met a cause below | yes | statuses test |
| 1 | `HEADER_FAILED` | no | kept header without valid CRC / version | yes | statuses test, `HeaderSweep` |
| 2 | `HEADER_ONLY` | yes | header accepted, no payload | yes | stored bursts, statuses test |
| 3 | `PAYLOAD_TRUNCATED` | no | payload segment not inside the stream | yes | statuses test |
| 4 | `PAYLOAD_TOO_LONG` | no | payload segment longer than the instance | yes | statuses test |
| 5 | `PAYLOAD_BAD_FIELDS` | no | rate index or length not demodulable | yes | `HeaderSweep` |
| 6 | `PAYLOAD_DECODED` | yes | payload stage and decode ran | yes | stored bursts |
| 7 | **`HEADER_EQ_NOT_TRAINABLE`** | no | `header_stage`: preamble training or pilot retraining `NOT_TRAINABLE` | yes (silence) | silent-stream test |
| 8 | **`HEADER_POSITIONS_OUTSIDE`** | no | `header_stage`: regressor positions outside the filtered range (Q-g) | no (geometry, below) | `eq_positions_inside` tests |
| 9 | **`PAYLOAD_EQ_NOT_TRAINABLE`** | no | `payload_stage`: training (taps 1 / 3) or retraining `NOT_TRAINABLE` | yes (short burst, silent payload) | silent-stream test |
| 10 | **`PAYLOAD_CLOCK_NOT_ESTIMABLE`** | no | `payload_stage`: `ClockGridStatus::NOT_ESTIMABLE` | yes (300 B burst, silent payload) | silent-stream test |
| 11 | **`PAYLOAD_POSITIONS_OUTSIDE`** | no | `payload_stage`: `ClockGrid::positions_inside()` false, or the rows at the estimated clock outside the stream (Q-g) | no (geometry) | `ClockGrid::positions_inside` test, `eq_positions_inside` tests |

Values 0-6 keep their numbers (they are `modem_server`'s status byte); the former 7 `HEADER_NOT_DECODABLE` and 8 `PAYLOAD_NOT_DECODABLE` are
gone. `status_name` / `status_succeeded` list every value. `BurstResult::rounds_not_decodable` is split into **`rounds_eq_not_trainable`** and
**`rounds_positions_outside`** (one count per header cause; the old total is their sum and is not kept: one source per quantity). `header_stage`
reports its cause through a `DemodStatus& stopped` (as `payload_stage` already did) instead of `bool& not_decodable`.

**Tests:** the enumeration test "every demodulator status has its name and the success flag of the design" now checks all 12 values with their
numbers (the status byte), names and success flags, plus the abort of `status_name` for a value outside the enum (18 -> 37 checks). The silent-stream
test reaches the three reachable causes: silence at three cells (every round `HEADER_EQ_NOT_TRAINABLE`, `rounds_eq_not_trainable` 3,
`rounds_positions_outside` 0), the stored 300 B burst with a silent payload (`PAYLOAD_CLOCK_NOT_ESTIMABLE`: 75 pilots, the clock grid runs and
no grid point trains), and a new 40 B burst (below `RX_SFO_MIN_PILOTS`, no clock search) silent from 1200 samples before its training sequence
(`PAYLOAD_EQ_NOT_TRAINABLE`; a sweep of the lead: 800 to 2000 samples give this status, up to 400 the header's pulse tails still train the
equaliser and the payload is decoded with erased codewords) (15 -> 42 checks).

**The two positions causes are not reachable through `demodulate()`:** in the header stage the filtered range is `[s - RX_PAD, s + 260 * 32 +
RX_PAD)` with `a = start_f - lo` in `[RX_PAD, RX_PAD + 1)`, so the first and last regressor windows lie `RX_PAD - HEADER_REACH` inside it for any
finite `start_f`; in the payload stage the segment carries `RX_PAD` plus the 1e-4 clock margin. They stay statuses (your 0087 decision for Q-g)
and are tested where the check lives (`eq_positions_inside` in `equalizer.test.cpp`, `ClockGrid::positions_inside` in `demodulator.test.cpp`);
question 1 of section 11.

### 3.2 Which cause a burst reports when header rounds fail for different causes
**Interpretation A3-a:** when no header is kept, the burst's status is **the most advanced cause any round reached**: `HEADER_EQ_NOT_TRAINABLE`
if at least one round's equaliser could not be trained, otherwise `HEADER_POSITIONS_OUTSIDE` if at least one round's positions were outside,
otherwise `NO_HEADER`; the two counts keep every round's cause. Reasons: (1) the positions check comes before the training in `header_stage`, so a
round that failed at the training had valid positions; "most advanced" says how far the receiver came; (2) it does not depend on the order of
the cells (the last round is the weakest cell, so "the cause of the last round" would report the least likely candidate); (3) the sweeps
(section 8): in the `HeaderSweep` default set (928 cases) 8 header rounds of 5 bursts were not trainable and none had its positions outside; in
the `slow` random set (3000 cases, release) 69 rounds of 35 bursts were not trainable, none outside; **0 bursts with both causes**. The other
causes in the slow set: `PAYLOAD_CLOCK_NOT_ESTIMABLE` 7, `PAYLOAD_EQ_NOT_TRAINABLE` 2, `PAYLOAD_POSITIONS_OUTSIDE` 0. A burst whose rounds failed for both causes did not occur in any sweep, and cannot occur through `demodulate()` today
(3.1), so the rule decides no observed case; it is defined for when the geometry changes.

### 3.3 Who follows
- **Differential checker** (`cpp/tools/demod_port_check.cpp`, `analysis/demod_port_0075.py`): see 3.4.
- **`cpp/tools/rx_chain.h`**: the `default:` of the status switch is replaced by the explicit list (`PAYLOAD_TOO_LONG`, `PAYLOAD_BAD_FIELDS` and
  the five causes; same handling: `other_status`, `host.unfinished`), so a new value does not compile until it is placed. `modem_server`'s
  `STATUS` counts are unchanged (answer 4 of 0086: keep it working only); the event carries the value itself.
- **`modem_server`'s protocol** (`modem-server-protocol.md`): the status byte's field is unchanged; its value list now names 7-11. Redundancy
  check: no field added, removed or widened (the byte held 0-8, now 0-11).
- **`sim/iqloop/server.py`** `STATUS_NAMES` follows the enum; new pytest `tests/test_iqloop_0086.py::test_status_names_follow_the_cpp_enum`
  parses the enum in `demodulator.h` and compares. No other pytest named the old values.
- **`HeaderSweep`** (`header_sweep.test.cpp`): the status list and the tally of the new values, plus the per-cause round counts and the count of
  bursts with both causes in its summary line (printed, no new check).

### 3.4 The checker's status mapping (how the C++ statuses compare with the Python reference)
Python's `receive()` has the statuses ok / header / truncated (`PY_STATUS` of `analysis/demod_port_0075.py`) and **raises** where the C++
demodulator reports one of the five causes. The checker now maps every value explicitly in one `switch` without `default`
(`python_raises_for(DemodStatus)`):

| C++ status | Python counterpart | checker |
|---|---|---|
| `NO_HEADER` | no burst for the group | compared (found / stage ran) |
| `HEADER_FAILED` | burst with status "header" | compared |
| `HEADER_ONLY` | status "ok", no payload | compared |
| `PAYLOAD_TRUNCATED` | status "truncated" | compared |
| `PAYLOAD_DECODED` | status "ok" with payload | compared (every field) |
| `PAYLOAD_TOO_LONG`, `PAYLOAD_BAD_FIELDS` | none (no limit in Python; Python raises for bad fields) | a case with a Python error and one of these is listed as a NOTE (`python_error_cpp_other`), as before |
| `HEADER_EQ_NOT_TRAINABLE`, `HEADER_POSITIONS_OUTSIDE`, `PAYLOAD_EQ_NOT_TRAINABLE`, `PAYLOAD_CLOCK_NOT_ESTIMABLE`, `PAYLOAD_POSITIONS_OUTSIDE` | Python raises (the case is not compared) | counted as the same outcome (`python_error_cpp_status`, a recorded deviation since 0085), now also **per value** in `python_error_cpp_by_status` of the RESULT line and the report |

The set of values counted as "the same outcome" is exactly the old pair split into its five parts, so every count of the checker is unchanged.
A C++ cause status where Python decoded is a FAIL as before; its detail line now prints the status name instead of the number.

## 4. A.4: `cpp/src/forward.h` (style guide 6.1; commit `5997139`)
### 4.1 The file
88 library types in namespace `modem` (every class, struct and `enum class` defined at namespace scope in `cpp/src/*/*.h` and
`cpp/generated/*.h`; the `.cpp` files define types only in anonymous namespaces): 41 `struct`, 39 `class`, 8 `enum class`.

| kind | count | names |
|---|---:|---|
| class templates | 9 | `Buffer`, `ErrorOr`, `Matrix`, `MatrixSpan`, `NonNull`, `Nullable`, `NullableOwnPtr`, `OwnPtr`, `Span` (all `template <typename T>`) |
| enum class | 8 | `ClockGridStatus`, `DemodStatus`, `EqStatus`, `IdleGateKind`, `RampShape`, `SoftStatus` (`uint8_t`); `ErrorCode` (`uint16_t`); `StageId` (`int32_t`) |
| class | 30 | `Blanker`, `BurstBuilder`, `BurstQueue`, `BurstSearch`, `ClockGrid`, `CodewordEncoder`, `Decimator`, `Demodulator`, `Error`, `Fft`, `FftBank`, `FloorTracker`, `FusedFilter`, `HeaderBlockDecoder`, `HeaderDecoder`, `IdleGate`, `IdleSearch`, `Interleaver`, `MatchedFilter`, `PayloadDecoder`, `PilotTracker`, `PowerEdges`, `RateAdapter`, `Refiner`, `RunningMedian`, `Scrambler`, `StageTimers`, `String`, `TxFrameEncoder`, `ViterbiDecoder` |
| struct | 41 | `AdaptiveTrack`, `BlankerOutput`, `BlankerStats`, `BlankEvent`, `BurstBits`, `BurstInfo`, `BurstRender`, `BurstRenderState`, `BurstResult`, `ClockGridBurst`, `ClockGridMargins`, `ClockGridResult`, `CodewordDecode`, `CodewordTrace`, `DemodDiagnostics`, `DetectResult`, `EqFit`, `EqPress`, `EqSelection`, `FftTables`, `Header`, `HeaderTrace`, `HeaderTrack`, `IdleCounters`, `IdleEdgeInfo`, `PayloadDecodeResult`, `PayloadLayout`, `PayloadSegment`, `PayloadTrack`, `PuncturePattern`, `Ranking`, `RefineResult`, `SearchCandidate`, `SearchCell`, `SinrReport`, `SoftScale`, `StringBlock`, `TrackInfo`, `TrackMargins`, `ViterbiTables`, `WindowEdges` |

Not listed: `FuncPointer` (an alias), nested types (`Demodulator::Parts`, `BurstRender::Ramp`, ...), the `ErrorOr<void>` specialisation, the
third-party `PFFFT_Setup` (stays in `dsp/fft_kernel.h`), the test and tool types `JsonDocument` (`tests/json_reader.h`) and `WorkerCtx`
(`a1_bench.cpp`), which keep their own declarations. `forward.h` includes `<cstdint>` for the underlying types and nothing else.
`base/pointers.h` included it instead of its own `OwnPtr` / `NullableOwnPtr` declarations; no other file forward-declares a library type.
**Interpretation A4-a:** "alphabetical" is case-insensitive (`BlankEvent` after `Blanker` and `BlankerStats`), ties by the plain character order.

### 4.2 The include pass
Method, for every library header H and every library include I of H (all 58 headers, 196 quoted includes):
1. compile H alone (`-fsyntax-only`, the strict flags, three configurations: vext, scalar, vext + `MODULE_DEBUG` + `MODULE_STAGE_TIMING`) with I
   replaced by `forward.h` **and I's include guard predefined**, so that I cannot come in through any other include either: if H compiles, H does not
   need I;
2. compile with only the line replaced (I may still come in through another include of H);
3. a text classification of every use of I's types in H by the rule of 6.1: a member or value (not inside `NonNull<>` / `Nullable<>`, not a
   reference), any use in an inline body or initialiser, the parameters and return of an inline function definition, a default argument, a
   template body, `sizeof` need the complete type; the parameters and returns of a function declaration, references, `NonNull` / `Nullable`
   members need the name.
An include became `forward.h` when H needs only names from it (by 3, and 1 or 2 compiles); it was dropped when H uses nothing of it at all (1
compiles, no use). Repeated until nothing changed (the second round found nothing). Then every translation unit of the build (964 compile
commands over the configurations) was compiled and every source, test and tool file got the includes it uses, by the same compile test.

| | count |
|---|---:|
| library headers / quoted library includes before | 58 / 196 |
| **full includes that became `forward.h`** | **77** (in 46 headers; most are `base/error_or.h` and `base/span.h` in headers that only declare functions) |
| includes dropped as unused by the header (`frame/tx_frame.h`: `header_block.h`, `payload.h`; `rx/payload_decode.h`: `frame/payload.h`; `rx/tracking.h`: `dsp/fft_kernel.h`; `fec/quantise.h`, `frame/crc.h`: `base/error_or.h`) | 6 |
| forward declarations replaced (`base/pointers.h`) | 2 |
| includes added to source, test and tool files (56 files; the eight NEON-only kernel and selector files by hand, checked by the cross builds) | 68 |
| headers that compile alone, every configuration | 58 of 58 |

Kept as full includes where the name would compile but the rule asks for the complete type: `base/buffer.h` -> `span.h` and `base/matrix.h` ->
`buffer.h` (template bodies and members), `base/frame_geometry.h` -> `span.h` (`constexpr` template bodies), `base/stage_timing.h` ->
`pointers.h` (the `STAGE_*` macro bodies call `Nullable`), `frame/header_block.h` -> `frame/header.h` and `rx/header_decode.h` /
`rx/payload_decode.h` -> `base/pointers.h` (constants and default arguments).
**Interpretation A4-b:** an enum used as a member or value keeps its full header (`base/error_or.h` -> `error_codes.h` for `Error::m_code`,
`tx/burst_stages.h` -> `tx/pulse.h` for `RampShape` members), although the opaque declaration with its underlying type in `forward.h` is a
complete type and would compile: 6.1 lists "a member or value of that type" among the uses that need the full header, and every user of
`Error` names an `ErrorCode` value (making `error_or.h` name-only would move `error_codes.h` into about 130 source files).
**Interpretation A4-c:** includes of headers that define no type (`base/check.h`, `modem_constants.h`, `base/frame_geometry.h`, the kernel
headers) are not part of the pass (6.1 is about type names); they are unchanged.
**Interpretation A4-d:** the headers of `cpp/tests` and `cpp/tools` were not converted (6.1: they "may" include `forward.h`); they gained only the
includes their sources use.

### 4.3 The scan (`tests/test_cpp_forward_h.py`)
Parses (comments, literals and preprocessor lines blanked) every class / struct / `enum class` at namespace scope: the definitions in namespace
`modem` of the library headers are the library types. Checks: every type listed, nothing else listed, the same kind, template parameter list and
underlying type, case-insensitive alphabetical order, no name twice, nothing in the file but the declarations; **no forward declaration of a
library type in namespace `modem` anywhere else in `cpp/`** (library, generated, tests, tools, test framework) **or in the spike's I2S tools**.
Negative demonstrations (each a test on a mutated copy): a missing entry (`Demodulator` removed), a wrong kind (`class BurstResult`), a wrong
underlying type (`DemodStatus : int32_t`) and template list (`Span<T, U>`), a wrong order and an extra line (an alias), a stray forward declaration
(`struct SearchCandidate;` in a fake library header; a global `struct Header;` and a type in an anonymous namespace are other types and are not
reported). 8 tests.

### 4.4 Build time (release vext, all 161 translation units, 3 jobs, PC; measured twice each, alternating)
| | before (`08b0920`) | after (`5997139`) |
|---|---|---|
| clean: compile CPU (sum over the units) | 195.2 s, 193.4 s | 192.9 s, 193.1 s |
| clean: compile wall time, 3 jobs | 76.7 s, 75.6 s | 75.3 s, 75.2 s |
| preprocessed lines (all units) | 8 822 645 | 8 829 121 (+0.07 %: `forward.h` in 46 more headers' units) |
| incremental: units that include a library header, summed over the headers (what a change of every header once rebuilds) | 1 829 | 1 789 (-40) |
| incremental, examples (units / compile CPU after touching the header) | `frame/payload.h` 31 / 58 s; `frame/header_block.h` 27 / 54 s; `fec/codeword_encoder.h` 30 / 57 s; `rx/search.h` 26 / 51 s; `base/span.h` 143 / 178 s | 18 / 35 s; 22 / 44 s; 27 / 50 s; 25 / 48 s; 143 / 176 s |

`cpp/build.py` has no incremental mode (every run compiles everything), so "incremental" is measured as the units a dependency-tracking build would
recompile after a change of the header (from `g++ -MM`) and their compile CPU. **No noticeable change**: the clean build is within the run-to-run
spread (about 1 %); a change of a mid-level frame or FEC header rebuilds 10-40 % fewer units. The base headers (`span.h`, `buffer.h`,
`error_or.h`) stay in nearly every unit because the members and inline bodies need them.

## 5. A.5: the copy rule without a number (answer 4; commit `74836a9`)
`grep` over `cpp/` and `docs/cpp-port/` (your guides and `testing-framework-reference-impl/` excluded): the byte threshold was only in
`review-package-0087.md` (section 7 interpretation, section 12 item 8, section 13 question 4); no code comment and no rule document carried it. All
three now state your rule: small plain-data structs outside inner loops are copied; anything larger, or anything in an inner loop, is a `NonNull`.

## 6. A.6: 0086 questions 2-5 closed (commit `74836a9`)
- Q2: the rule and the command of `review-package-0086.md` section 2.3 in `cpp/README.md` ("Build and tests") and `docs/test-plan.md` ("Standing
  rule: the `slow` C++ sweeps").
- "Pending Matthias" replaced by the answer for Q2-Q5 in `review-package-0087.md` section 9 and question 5, `review-package-0086.md` section 9
  questions 2-5 and the coverage row of section 3 (Q3), `analysis/results/coverage_0086/README.md` (Q3) and `decision-sheet-20261104.md`.
- **Interpretation A6-a:** "the audit rows" read as the rows that carried these questions (the coverage propagation rows, the 0086 / 0087 question
  rows); the 69-site abort audit table of `review-package-0085.md` has no "pending" mark; the "pending Matthias" marks of 0086 A.1-A.3 (0085
  questions 9.4, 9.5, 9.7, answered in `reply-20261206.md`) are not questions 2-5 and were left as written.

## 7. Pi check (task A.7: `demod_bench`, decode CPU of the include and status changes)
**Result (Pi 4, product configuration core 3 SCHED_FIFO 70, `isolcpus=2-3`, 0x0 throttled): no measurable cost.** `demod_bench`, 99 cells + header-only, 2 passes, median of 5, `f1ff29f` against `74836a9`: all decoded in both, mean +0.01 %, median -0.05 %, range -4.02 % to +1.15 % (pass-to-pass noise up to 3.7 % in the 512 B cells); details `analysis/results/demod_port_0089/pi_check.md`. (Original plan:) **What to measure** (product configuration, `Placement:` line, as
`analysis/results/pointers_pi_0087/` and `refactor_pi_0085/`): `cpp/build.py cross-a64` of `08e918d` (or `74836a9`) and of the tree of this
package; `demod_bench` (the stored bursts and the 28.3 k / 7.08 k data bursts, every mode it covers) on core 3, SCHED_FIFO as in
`threading-model.md` section 2, 5 alternating runs each, median decode CPU per burst and the decoded bytes (must be equal). Expected: no
measurable cost; A.3 adds two `int32_t` counts and an `if` per round, A.4 changes no code generation (the object files differ only where
an include order changed inlining, which nothing here should do).

## 8. Verification
At the tree of `5997139` (A.3 + A.4 on top of A.1 / A.2), PC, `--jobs 3`, one build family at a time. `modem_tests --skip slow`;
p / f / s = passed / failed / skipped. "Before" = the base `08e918d` as measured in the part-1 notes (vext ASan) and the release run of
`08b0920` (= the A.1 / A.2 tree, rebuilt here), and `review-package-0087.md` section 10 for the families not rebuilt at the base.

| build | family | 0087 | after A.1 / A.2 | after A.3 / A.4 (this tree) | `framework_selftest` |
|---|---|---|---|---|---|
| ASan + UBSan vext (`build.py test`) | vext | 324 / 0 / 2, 2 506 509 | 323 / 0 / 2, 2 506 508 | **323 / 0 / 2, 2 506 554** | 13 / 0 / 0, 165 |
| ASan + UBSan scalar (`build.py test --simd scalar`) | scalar | 324 / 0 / 2, 2 506 503 | 323 / 0 / 2, 2 506 502 | **323 / 0 / 2, 2 506 548** | 13 / 0 / 0, 165 |
| release vext (`modem_tests --isolate --skip slow`) | vext | 312 / 0 / 14, 2 506 458 | 312 / 0 / 13, 2 506 458 | **312 / 0 / 13, 2 506 504** | 12 / 0 / 1, 164 |
| TSan vext (`build.py tsan`, own build dir) | vext | 324 / 0 / 2, 2 506 509 | (not run) | **323 / 0 / 2, 2 506 554**, 0 warnings | - |
| timing family (ASan vext, `--define MODULE_STAGE_TIMING`) | vext + timing | 329 / 0 / 2, 2 506 595 | (not run) | **328 / 0 / 2, 2 506 640** | 13 / 0 / 0, 165 |
| armhf neon (`build.py cross-test`, qemu) | neon | 314 / 0 / 14, 2 508 015 | (not run) | **314 / 0 / 13, 2 508 061** | 12 / 0 / 1, 164 |
| AArch64 neon (`build.py cross-a64-test`, qemu) | neon | 314 / 0 / 14, 2 508 015 | (not run) | **314 / 0 / 13, 2 508 061** | 12 / 0 / 1, 164 |

- **Registered tests per family (p + f + s): vext 325, scalar 325, neon 327, timing 330** (each one less than 0087: A.1).
- **Per suite.** Release vext, `08b0920` against this tree (all 68 suites compared by script): **only `Demodulator` changes, 9 tests,
  1 308 -> 1 354 checks** (A.3: the enumeration test 18 -> 37 checks: 12 values x number, name, success flag plus the abort test; the
  silent-stream test 15 -> 42: the per-cause counts and the short-burst case with its builder checks). The debug families gain the same +46
  (vext 2 506 508 -> 2 506 554, scalar 2 506 502 -> 2 506 548, timing 2 506 594 -> 2 506 640 after A.1's -1), the neon families too
  (2 508 015 - 0 + 46: A.1's removed check was a debug-tagged test, skipped there). A.1 (from the part-1 notes): `Pointers` 11 tests / 55 checks
  -> 10 / 54 in the debug builds; in release and cross builds one skipped test less. A.4 changes no test of `modem_tests`; it adds
  `tests/test_cpp_forward_h.py` (pytest, 8 tests).
- **Bit identity:** `tx_burst_hash` of `08b0920` and of this tree (release vext): 597 lines, byte-identical. The `Vectors` suite (every
  `cpp/tests/vectors/*.json`) and the stored-burst test pass in every family; pytest 144-exchange hash tests (`test_tx_build_model_0075`,
  `test_decode_model_0076`), `test_cpp_constants.py`, `test_cpp_forward_h.py` and the `STATUS_NAMES` test: 17 passed.
- **Slow sweeps once in release** (`modem_tests --suite LayoutSweep --suite HeaderSweep --only slow --data-cases=3000`): 2 passed, 0 failed
  (`HeaderSweep` 23 675 checks, `LayoutSweep` 26), as in 0087. Status tally of the 3000 random cases: `NO_HEADER` 326, `HEADER_FAILED` 567,
  `HEADER_ONLY` 227, `PAYLOAD_TRUNCATED` 102, `PAYLOAD_TOO_LONG` 49, `PAYLOAD_BAD_FIELDS` 606, `PAYLOAD_DECODED` 1 079, `HEADER_EQ_NOT_TRAINABLE`
  35, `HEADER_POSITIONS_OUTSIDE` 0, `PAYLOAD_EQ_NOT_TRAINABLE` 2, `PAYLOAD_CLOCK_NOT_ESTIMABLE` 7, `PAYLOAD_POSITIONS_OUTSIDE` 0 (sum 3000; the
  44 former "not decodable" bursts split 35 / 0 / 2 / 7 / 0); header rounds not trainable 69, positions outside 0, bursts with both causes 0.
- **Differential checker** (`analysis/results/demod_port_0089/`): 3000 release cases (seed 75077, chunk 20,
  release `demod_port_check`) and 300 ASan + UBSan cases (seed 75078, chunk 10) **PASS**, 0 failures; **every count, tie, largest error and the
  coverage identical to 0087**; the only new field is `python_error_cpp_by_status` (all zero: no Python error occurred in either set, so no
  group needed the mapping of 3.4; the mapping is exercised by the code path, not by these seeds).
- Not run here: the full pytest (the parent runs it once), the Pi check (section 7).

## 9. Not C++
Part A changes no receiver behaviour, default, preset, waveform or protocol field (goodput unchanged). B and C of task 0089 are reported in their
own result folders.

## 10. Interpretations (all, for one look)
1. A1-a: the `get()` / block-local `NonNull` pattern also in the test code.
2. A2-a: "nothing else of the spike changes" = no change beyond what the new `i2s_file.h` signature forces.
3. A2-b: the spike tools stay without `MODULE_DEBUG`; the header size checks are `fatal`.
4. A3-a: the burst's header status is the most advanced cause any round reached (`HEADER_EQ_NOT_TRAINABLE` before `HEADER_POSITIONS_OUTSIDE`);
   per-cause round counts replace `rounds_not_decodable`.
5. A3-b: one value per cause, not per site: the preamble training and the pilot retraining of the header are one cause (equaliser not
   trainable), so are the two trainings of the payload; the two payload positions checks (clock grid, rows at the estimated clock) are one cause.
6. A3-c: values 0-6 keep their numbers (modem_server's status byte); the five causes take 7-11, header causes first.
7. A4-a: case-insensitive alphabetical order in `forward.h`.
8. A4-b: an enum member or value keeps the enum's full header.
9. A4-c: includes of headers without types are outside the pass.
10. A4-d: the headers of `cpp/tests` and `cpp/tools` are not converted.
11. A4-e: an include that the header does not use at all is dropped (not replaced by `forward.h`); the source files that used it include it.
12. A6-a: "the audit rows" = the rows that carried questions 2-5.

## 11. Questions for you
1. **A.3 positions causes:** `HEADER_POSITIONS_OUTSIDE` and `PAYLOAD_POSITIONS_OUTSIDE` cannot be reached through `demodulate()` from the burst
   geometry (3.1). Keep them as statuses (your 0087 decision for Q-g), or should they become `fatal` like Q-c / Q-d (reading B1 of 4.6: impossible
   by construction), which would remove two values again?
2. **A.4 enums:** is an `enum class` used as a member or value "a type whose name is enough" (the opaque declaration with its underlying type in
   `forward.h` is complete), or does it keep its full header as done here (A4-b)? The answer decides whether `error_or.h` includes `forward.h` and
   every user of an `ErrorCode` value includes `error_codes.h`.
3. **A.4 order:** case-insensitive alphabetical (A4-a), or the plain character order (`BlankEvent` before `Blanker`)?
