<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0095 (planning update 83)

For Matthias. Sections A and B of the task (profile on the Pi, Python on invalid modes) are not for review. Sections C to G follow
the task's lettering.

## C. Guides 3.8 / 3.6 taken up

Documents only (no code in this part). Every interpretation of the new rules and of the reply `reply-20261217.md`:

1. **Event drop policy (answer 5).** `threading-model.md` section 5 now says: rings per producing thread, a critical and a bulk class, bulk dropped and counted when full. I wrote "the critical class is not dropped silently" for the other class; the reply does not say what happens when a critical ring is full, so that case is still open (an event that cannot be queued would have to be counted and reported at least; to be settled when `EventQueue` is written). The old text ("oldest of the lowest kind") is replaced; `module-interface.md` (event table, Q10) carries a pointer to the change and keeps its history.
2. **The one lock (answer 3).** Named in `threading-model.md` section 5 as the decode queue's priority-inheritance mutex with its condition variable. I read "this one held longer" as: never during a copy or a decode (the rule section 2c already states).
3. **Who decides the ACK (answer 1).** The "link layer" row of the thread table and section 5 now say that the TX thread decides and owns the answered table. The 0077 bench text in section 2c ("ACK build") stays as the history of the bench; it is marked as such already.
4. **Front end switched by the TX thread (answer 6, owner 2026-12-18).** Recorded in section 5 and in the "service" row, with the SPI write measurement of update 85 as the open condition. I read the owner's "for now" as: the decision holds until the measurement says otherwise; it is not a final product decision. The design's second half of question 6 (gain writes by the TX thread or the service thread) is not separately answered by the reply; the owner's decision names "later gain writes" for the TX thread, which I took as covering it.
5. **`FrontEnd` / `IoBackend` (reply section 3.1).** Appended to the design as a change; the design's parts 1, 6, 7 are not rewritten. I read "closed `enum class` of back ends and a `switch`" as including the recording back end of step mode as one value of the enum, not a separate class.
6. **`Host` template (answer 7).** Read as: `RxStage::service()` has no sink argument at all; results go into the queues. The reply's "CPU clock stays the stage timers' injected clock, in the timing build only" is recorded without further detail.
7. **`BurstQueue` path.** Documents now say `transceiver/burst_queue.*`; the file move itself is done by another agent of this task (parts F).
8. **Block default.** The reply (3.2) says 1024 stays. `modem-server-protocol.md` still said 4096 and a scan of 100 ms (the code has had 1024 / 10 ms since tasks 0092 / 0090); corrected to the code.
9. **Time stamps in Python (answer 12).** No document outside the design and the porting guide states the time stamp form of the future binding; `module-interface.md` (the older C-like interface with `t0_s` and `rx_latency_s`) carries a note at its head that its form is redesigned, so I did not edit it further.
10. **What was not changed.** Records (reports, older review packages, task files, ADR history, reply and design-note files) stay; the list is in `analysis/results/update83_0095/docs_in_line.md`.

## D. `SeqlockCell` and the closed types

New: `cpp/src/base/seqlock_cell.h` (+ `.test.cpp`, suite `SeqlockCell`, 3 tests), `cpp/src/base/closed_types.h` (+ `.test.cpp`, suite
`ClosedTypes`, 3 run-time tests and 40 compile-time checks), `RateAdapter::core_position` / `device_position` in `dsp/rate_adapter.*` (+ one
test in `RateAdapter`), the closed-type block of `forward.h`, and the scan `tests/test_cpp_forward_h.py` extended for that block (4 new tests).

Interpretations and deviations:
1. **`SeqlockCell` interface as 5.10, `valid_from` outside the cell.** `Snapshot { T value; uint64_t generation; }`, `publish` returns the new
   generation (sequence / 2). The design's `valid_from` (the device counter at publication, part 5.2) is read by the publishing owner next to
   `publish()` and posted with the generation in `SETTINGS_APPLIED`; I did not put a second value into the cell, because 5.10 lists only the
   generation and the device counter is not known to a base type.
2. **Memory orders.** `publish`: `fetch_add(1, acq_rel)` (odd), the words with `store(release)`, `store(seq + 2, release)`. `read`: `load(acquire)`
   of the sequence, of each word, of the sequence again; retry while odd or changed. No fences (GCC TSan). The header states why this is enough.
   `static_assert`s: `T` trivially copyable, `std::atomic<uint64_t>::is_always_lock_free` (true on x86-64, armhf Cortex-A7 and AArch64: the cross
   builds compile it). A value whose size is not a multiple of 8 is padded with zeros in its last word.
3. **The tests.** Single thread (generation 0, 1, 2; the newest value; an 11-byte value; a value with closed types); the stress test: one writer
   publishes 20 000 values of 33 fields (32 x 8 bytes + a tag, all derived from the generation) while a reader reads in a loop and counts torn
   values, snapshots whose generation is not the value's, and generations going backwards: all 0. **TSan build** (`python3 cpp/build.py tsan`,
   then `modem_tests --suite SeqlockCell`, three runs): 3 passed, no ThreadSanitizer report. **Planted fault** (the second sequence check of
   `read()` removed, then restored; the file compared with the saved copy): the stress test failed in three of three runs with 3272, 6215 and 3962
   torn values.
4. **Closed types: assignment kept.** 2.5 deletes copy and move assignment in our classes. The closed types keep the compiler-generated copy
   constructor and copy assignment (we write no `operator=`), as `NonNull` / `Nullable` do: they replace integers in plain-data structs
   (`Header`, `Settings`), whose fields are assigned. They are trivially copyable (a `SeqlockCell` of a struct holding them works; tested).
5. **`Id` representation.** `static_assert` that `Rep` is an unsigned integer (both project ids are unsigned protocol fields) and that the size
   equals the representation; the size checks of the templates sit in the default constructors (the class is complete there).
6. **Negative compile checks.** C++17 has no `requires`-expression and the framework has no compile-failure runner, so the checks use the detection
   idiom in the test file (`std::void_t<decltype(a == b)>` traits, test code only) and `static_assert` that each forbidden expression is not
   well-formed: an `Id` against its integer, against an `Id` of another tag (also of the same representation) and against the other project
   `Id`; no order and no arithmetic on an `Id`; position + position; count + position; position against count; every mix of `DeviceClock` and
   `CoreClock` (positions, counts, position ± count of the other clock); any plain integer. Also: no implicit construction and no conversion back.
7. **`forward.h` block.** After the list: the tags (alphabetical: `AddressHashTag`, `CoreClock`, `DeviceClock`, `SsidCodeTag`), then the aliases
   (alphabetical). The guide's example names the tag before its alias; a single alphabetical block cannot do that (`AddressHash` sorts before
   `AddressHashTag`, and the alias needs the tag declared), so the tags come first as a block of their own. `Id`, `SampleCount`, `SampleIndex`
   and `SeqlockCell` are in the main list. The scan checks: tags declared only (never defined by the library), after the list, alphabetical;
   aliases after the tags, alphabetical, naming a library template; nothing else in the file; no other file forward-declares a tag. Negative
   tests for the order, a tag inside the list, a defined tag and a stray tag.
8. **The clock conversion.** On `RateAdapter` (where L / M lives; the io rate is its `create` argument, a setting of the profile):
   `core_position(DeviceSample i) = ceil(i L / M)` (the first core sample at or after the device sample; equals `output_length(i)`, the
   outputs that exist after i inputs), `device_position(CoreSample j) = floor(j M / L)`. Because L > M for every design (the core rate is above
   every device rate), device -> core -> device is exact; core -> device -> core gives j' <= j with j - j' < L / M. The filter's group delay is
   not part of the mapping (it is a property of the signal, `delay_seconds()`); a caller that converts the position of an event in the filtered
   stream subtracts it where it matters. No count conversion yet (introduced where it is used, 5.11). Test: every 7th position from -3000 to
   200 000 and positions beyond 2^32 / 2^40, at 192, 150 and 200 kS/s (the three designs; nothing assumes one of them).
9. **Overflow.** No check in the closed types' arithmetic (int64; a position at 226.4 kS/s reaches 2^62 after about 640 000 years); stated in
   the header. The conversion is exact for |position| below 2^63 / L.
10. Test counts after D: ASan + UBSan `modem_tests --skip slow` 378 passed, 0 failed, 2 skipped (was 372 tests; +6); framework self-test 13.

## E. `Callsign` and the closed types in `frame/` and `exchange/`

New: `cpp/src/frame/callsign.h` (`struct Callsign { uint8_t bytes[CALLSIGN_FIELD_LEN]; }` with hand-written `==` / `!=`) and its test
(suite `Callsign`). Changed types:

| where | before | after |
|---|---|---|
| `Header` (`frame/header.h`) | `uint8_t source[8]`, `uint16_t dest`, `uint8_t src_ssid` | `Callsign source`, `AddressHash dest`, `SsidCode src_ssid` |
| `callsign_hash` | `ErrorOr<uint16_t>` | `ErrorOr<AddressHash>` (it makes the hashes) |
| `LocalCall` (`exchange/settings.h`) | `uint16_t address_hash`, `uint8_t base[8]`, `uint8_t ssid_code` | `AddressHash`, `Callsign`, `SsidCode` |
| `Settings` | `int64_t min_ack_delay, turnaround, ack_duration, answer_expiry`; `DecodeModel::margin` | `DeviceSampleCount` each |
| `AckCandidate::burst_end` | `int64_t` | `DeviceSample` |
| `AckDecision::ack_dest`, `SourceAddress::hash` | `uint16_t` | `AddressHash` |
| `late_ack_bound` | `int64_t` | `DeviceSampleCount` |
| `AckTiming::earliest_start`, `late_after`; `ack_is_late(…, ack_start, …)` | `int64_t` | `DeviceSample` |
| `AnswerTable` entry, `contains` / `record` / `live` | `uint8_t source[8]` + `memcmp`, `uint8_t ssid`, `int64_t` times | `Callsign` + `==`, `SsidCode`, `DeviceSample` / `DeviceSampleCount` |

**Proof of no change.** The 597 TX burst hashes (`tx_burst_hash`): sha256 of the list `68a32072...2314f` before (HEAD `3c89b47` build) and
after, files identical; `tx_burst_hash --ack` (the six ACK bursts made by `decide_ack` + `ack_header`): `1a812e13...a6a9` before and after,
identical. Python's no-SSID hash (`analysis/nossid_hash_0093.py`, Python only, run for completeness): `381080fc...1871`, as in update 81. The
exchange vectors (`cpp/tests/vectors/exchange.json` as committed by `29b12da`, 134 single cases): the C++ suite `Vectors/.../exchange.json`
passes (10973 checks) and `tests/test_cpp_exchange_vectors.py` passes (17); the frame vectors (`tx_frame.json`, `rx_decode.json`, ...) pass in
the same `Vectors` suite. Test counts: ASan + UBSan 379 passed, 0 failed, 2 skipped; release 366 passed, 14 skipped (the release build skips the
`debug`-tagged tests).

**Where a plain integer is kept, and why (the boundaries):**
1. `header_pack` / `header_unpack`: `dest.value()`, `src_ssid.value()` into the bytes, `AddressHash(...)` / `SsidCode(...)` from them (the wire).
2. `callsign_hash`: builds the `AddressHash` from the CRC (the one producer of a hash in C++).
3. `source_address`: `src_ssid.value()` to write the SSID text (`-1` .. `-15`, `-A` .. `-Z`) that is hashed (a text boundary).
4. `header_ssid_status` and the range checks of `header_pack` / `check_settings`: `value()` compared with `MAX_SSID_CODE` (a range of the
   protocol, not an identity: an `Id` has no order, by design).
5. Error messages (`String::format`): `value()` / `count()` (a log line, a C interface).
6. `late_ack_bound`: `min_ack_delay.count()`, `turnaround.count()` into the float decode term (the model is float in samples, 0094 C.2.2;
   the closed types have no float arithmetic), the rounded term comes back as a `DeviceSampleCount`. `ack_timing`: `(turnaround.count() + 1) / 2`
   (a halving; `SampleCount` has no division in 5.11, so the count is taken out once and wrapped again; the comment says so).
7. Test and tool readers of JSON and binary records (`tests/exchange_vectors.cpp`, `rx_decode_vectors.cpp`, `tx_shape_vectors.cpp`,
   `vectors.test.cpp`, `tx_stages.test.cpp`, `demodulator.test.cpp`, `header_sweep.test.cpp`, `header_block.test.cpp`, `header.test.cpp`;
   `tools/a1_bench.cpp`, `demod_port_check.cpp`, `tx_port_check.cpp`, `modem_loopback.cpp` (JSON print), `modem_server.h` (event wire),
   `tx_burst_hash.cpp`): construct the closed types from the file values and take `value()` / `count()` / `index()` out to compare with them.

Interpretations and deviations:
1. **`Callsign` in its own header** `frame/callsign.h` (the header, `settings.h` and `answer_table.h` hold it by value and need the complete
   type; `header.h` would pull the whole frame header into `settings.h`). `==` compares the eight bytes as they are (no case folding, no
   stripping), as the `memcmp` did; its test shows that `oe3tec` and ` OE3TEC` are other calls.
2. **The earliest ACK start is a position.** The task lists "the earliest ACK start" with the counts. `AckTiming::earliest_start` is a sample
   position (`burst_end + delay`), so it is a `DeviceSample`; the delay inside it (`max(ceil(TA / 2), min_ack_delay)`) is a `DeviceSampleCount`.
   `late_ack_bound` (a distance from the burst end) and `answer_expiry` are `DeviceSampleCount`; `late_after` is again a position.
3. **Not converted:** `Header::seq` (a sequence number; not in the guide's list of closed types, "introduced where its values are used, not
   ahead of them"; a candidate `Id` for step 2), `DecodeModel` coefficients (float samples per bit / symbol: a model, not a count), the answered
   table's write counter `order` and `evicted()` (counters of the table, not samples).
4. **`memset` of structs became value-initialisation.** The closed types have a `constexpr` default constructor (zero), so `Header`,
   `Settings`, `AckCandidate` and `DecodeModel` are no longer trivially default-constructible and GCC's `-Wclass-memaccess` rejects
   `memset(&s, 0, sizeof s)`. Tests and tools now write `Settings s{};` (every field zero, as before); no library code did this.
   `Header none{}` in `modem_server.h` likewise. They stay trivially copyable (a `SeqlockCell<Settings>` compiles).
5. **Test adapters.** `test_framework/modem_adapters.h` (test code) gained `describe` for `Id`, `SampleIndex`, `SampleCount` and `Callsign`, so
   `expect_equals` compares and prints them without `value()` where both sides are closed types.
6. **`Settings` not yet published through a `SeqlockCell`.** The reply puts that with the start of the layer; nothing reads `Settings` from
   two threads yet (update 84). The cell's test shows that a value with closed types goes through it.

## F. The integer rule and `BurstQueue`

### F.1 The integer rule (style guide 2.8): the inventory
Method: a scan of the code with comments and string literals blanked, for the words `int`, `short`, `long`, `long long`, `unsigned`
(alone or combined), `char`, the functions `lround`, `lrint`, `labs`, `ldiv`, `strtol`, `strtoul`, `atol`, `atoi` (with and without `f` / `std::`),
and integer literals with a `u` / `l` / `ll` suffix (their type is `unsigned` / `long` / `long long`). Each hit is classed:
- **char-text**: `char` for text (`const char*`, `char text[9]`, `static_cast<char>` of a callsign byte): not a number, allowed (2.7, 2.8);
- **C interface**: a cast into a `printf` / `String::format` argument (`%d` / `%u` / `%lld` need `int` / `unsigned` / `long long`), `fatal_at`'s
  `int line` (`__LINE__`), `vsnprintf`'s `int` result: the stated exception, converted at the call;
- **number**: a machine-width type used as a value; **function**: an `l...` / `ato...` function; **literal**: a suffixed literal.

**Counts, `cpp/src` (library and its unit tests, `cpp/third_party` excluded), after this task:** 13 number, 3 function, 144 literal; 51 C
interface and 106 char-text (allowed). In the library code proper (not `*.test.cpp`): **9 number** (8 of them the `static_assert` probe
`NonNull<int>` in `base/pointers.h`, 1 the PFFFT call `pffft_new_setup(static_cast<int>(n), ...)`, a C interface), **0 functions**, 39 literals.

| file | number | function | literal | note |
|---|---|---|---|---|
| `base/pointers.h` | 8 | | | `sizeof(NonNull<int>) == sizeof(int*)` probes: the element type is irrelevant; `int32_t` would do |
| `base/stage_timing.test.cpp` | 1 | | | `int unused` |
| `base/string.h` | | | 2 | |
| `dsp/fft.test.cpp`, `fft_bank.test.cpp` | | | 11, 9 | LCG constants |
| `dsp/fft_bank.cpp`, `fft_bank.h` | | | 1, 1 | |
| `dsp/fft_kernel_pffft.cpp` | 1 | | 2 | the PFFFT C interface (`int n`): an exception |
| `fec/conv_encoder.cpp`, `viterbi_kernel_scalar.cpp` | | | 2, 2 | |
| `fec/interleaver.test.cpp` | | 1 (`atoi`) | | |
| `fec/viterbi.test.cpp` | | | 1 | `ULL` |
| `frame/crc.cpp`, `crc.test.cpp` | | | 8, 2 | CRC polynomials / masks |
| `frame/payload.cpp`, `scrambler.cpp` | | | 1, 3 | |
| `rx/blanker.test.cpp` | | 2 (`lround`) | 5 | |
| `rx/clock_grid.test.cpp`, `decimator.test.cpp`, `fused_filter.test.cpp`, `idle_gate.test.cpp`, `idle_kernel.test.cpp`, `idle_search.test.cpp`, `matched_filter.test.cpp`, `payload_decode.test.cpp`, `running_median.test.cpp`, `v3b.test.cpp`, `edges.test.cpp`, `demodulator.test.cpp` | | | 8, 4, 4, 4, 4, 4, 3, 2, 3, 5, 3, 3 | LCG / seeds |
| `rx/demodulator.cpp` | | | 1 | `LL` |
| `rx/header_sweep.test.cpp` | | | 31 | |
| `rx/layout_sweep.test.cpp` | 2 | | 7 | `static_cast<long long>` in `expect_equals` |
| `transceiver/burst_queue.test.cpp` | | | 3 | |
| `tx/mapper.test.cpp` | 1 | | | `__builtin_popcount(static_cast<unsigned>(...))`: a builtin's interface |
| `tx/pilots.cpp` | | | 5 | |

**Converted in the files this task touches** (no behaviour change; every value fits and the arithmetic is the same width as before):
`frame/header.cpp` (`1u` -> `uint32_t{1}`, 2), `exchange/ack_decision.cpp` (`1u` -> `uint32_t{1}`, 3), `exchange/ack_timing.test.cpp`
(`5000000000ll` -> `int64_t{5000000000}`, 6), `dsp/rate_adapter.test.cpp` (LCG literals -> `uint32_t{...}`, 8),
`tests/tx_shape_vectors.cpp` (`atoi` -> `strtoll` + cast to `int32_t`, 2), `tools/tx_burst_hash.cpp` (`int ack_hashes()` -> `int32_t`). Left in
touched files as C interfaces: the `%u` / `%d` / `%lld` casts of `header.cpp`, `settings.cpp`, `rate_adapter.cpp`, `exchange_vectors.cpp`, and
`main(int argc, char** argv)`.

**Not converted, with a size (test code and tools, outside `cpp/src`):** 284 number, 53 function, 44 literal (plus 104 C interface, 254
char-text). The large ones: `tools/a1_bench.cpp` (36 number, 15 function), `tools/demod_port_check.cpp` (27, 2), `tools/idle_port_check.cpp`
(26, 1), `test_framework/test_framework.h` / `.cpp` (22 + 18, 1: Matthias's reference implementation, not ours to change), `tools/rx_port_check.cpp`
(17, 1), `tools/idle_bench.cpp` (17, 5), `tests/rx_decode_vectors.cpp` (13), `tools/modem_loopback.cpp` (11, 1), `tools/tx_port_check.cpp` (10);
the rest below 10 each. Most are `int` loop counters and `atoi` / `strtol` of command-line options in the tools. **Estimated size of the
remaining library conversion:** about an hour (9 numbers of which 8 are the `pointers.h` probe, 3 test functions, 144 literals, mostly
`u`-suffixed constants of test generators); tools and tests about half a day. Interpretation: the rule names "library" code; I read the
unit tests in `cpp/src` as part of it (listed above) and the tools / vector readers as test code whose conversion is listed only.

### F.2 `BurstQueue` to `cpp/src/transceiver/`
`git mv` of `rx/burst_queue.{h,cpp,test.cpp}` to `transceiver/`; the include guard `MODEM_TRANSCEIVER_BURST_QUEUE_H`; the includes of
`transceiver/burst_queue.cpp`, `.test.cpp`, `rx/edges.test.cpp` and `tools/a1_bench.cpp`; the header comment names the move. Nothing else is in
`transceiver/`. `cpp/build.py` needs no change (its source list is the glob `src/*/*.cpp`, so the new directory is part of the library and its
test of `modem_tests`); `forward.h` already lists `BurstQueue` (one list for the whole library). `cpp/README.md` lists `src/exchange/` and
`src/transceiver/`. `docs/cpp-port/README.md` names no source path of the queue (nothing to change); `threading-model.md` already had the new
path (the documents agent's commit). The queue's tests are unchanged: suite `BurstQueue` (same file, moved) and the abort test in
`rx/edges.test.cpp` (it stays there, beside the other edge tests; only its include changed): the test of a `transceiver/` class sits in an
`rx/` test file until the layer has edge tests of its own.

## G. `release_error()` and `TRY`

### G.1 The primitives (`base/error_or.h`)
`ErrorOr<T>::release_error()` and `ErrorOr<void>::release_error()` move the error out and leave the object `EMPTY`; `ErrorOr<void>` got
`void release_value()` (it empties a success, so `TRY` treats both forms alike). Both abort in every build when the state is wrong
(`release_error()` without an error, `release_value()` of an `ErrorOr<void>` without success) and, in debug builds, when nothing was checked
first (the same `require_checked` as `value()` / `error()`; `ErrorOr<void>` now has it too). `TRY(expression)` is the macro of style guide
4.3, word for word, as a GNU statement expression under `__extension__` (so `-Wpedantic -Werror` stays on). New tests in
`base/error_or.test.cpp` (suite `ErrorOr`, 5 tests): `release_error` moves the error out (code and message kept, object empty); `release_value`
of `ErrorOr<void>`; `TRY` hands out the value (also a move-only `Buffer`) or returns the error unchanged into an `ErrorOr` of another value
type, for `ErrorOr<T>` and `ErrorOr<void>`; aborts of a wrong-state `release_error` / `release_value` (all builds, `assert_aborts` with the
expected text); aborts of an unchecked `release_error` / `release_value` (tag `debug`).

### G.2 The local macros
`TRY_ASSIGN` (`rx/matched_filter.cpp`, `idle_gate.cpp`, `refine.cpp`, `search.cpp`: 33 uses) and `DEMOD_TRY` (`rx/demodulator.cpp`: 30 uses) are
removed; their uses became `TRY` or, where the caller has context, the explicit form with `reword` (below).

### G.3 The review of the pass-through sites
Policy (style guide 4.2 / 4.3): **context** (`return x.error().reword(...)`) where an error leaves a component (a `create()` that builds another
module class: refiner, decoders, tracker, V3b, clock grid, encoders, interleaver, Viterbi decoder, scrambler, power edges, burst search, idle
gate, the blanker's medians and floor tracker, the matched filters per rate), at the stages of the demodulator and the TX chain (header stage
with its round, payload stage, payload decode, header decode with its round, the SINR steps, the header / payload segments of `start_burst`
and `render_block`, the header block / payload of `encode_burst`), where the same callee is called twice in one function (first / second
training, tracking and equalisation of the header and payload stages), and at loop indices (codeword of `payload_layout`, `decode_payload` and
the known payload symbols, grid point of `ClockGrid::finish`, rate index of the RRC taps). **`TRY`** where the caller adds nothing: `Buffer`,
`Fft` and `FftBank` creates inside a `create()` (their messages name the class and the size), helpers of the same file or class, thin
wrappers, single-call checks whose message names everything. **`return x.release_error();`** where the check sits behind a `STAGE_END`
(`ClockGrid::cost`, 5; `Demodulator::payload_stage`'s `m_grid.finish()`, 1): `TRY` would return before the timer is closed, so the explicit
form keeps the order of the timed build; and in the test-support readers (`tests/json_reader.cpp`, `vector_reader.cpp`,
`tracking_vectors.cpp`, 17), since `TRY` is not for test code (4.3).

**Counts (library, `cpp/src` without `base/error_or.*`):** 275 pass-through points reviewed: 196 `return Error{x.error()};` (186 in the
two-line form, 10 one-line in `Blanker::create`), 63 macro uses (33 `TRY_ASSIGN`, 30 `DEMOD_TRY`) and 16 `if (x.is_error()) return x;` (an
`ErrorOr<void>` returned whole: the same pass-through, converted with the rest). Result: **60 context** (`reword`), **209 `TRY`**, **6
`release_error()`**; plus 17 `release_error()` in the test-support readers. Left: 0 `Error{x.error()}` anywhere in `cpp/` (src, tests, tools,
test framework); the abort sites `fatal(...)` after a checked call (`ack_timing.cpp`, `ack_decision.cpp`) are not pass-throughs and stay.

**Before / after (messages as `Error::message()` prints them; before, every one was the innermost line alone):**
```
IdleSearch::create(0, IdleGateKind::B)
  before: SIZE_OUT_OF_RANGE: PowerEdges: max_z must be positive
  after:  SIZE_OUT_OF_RANGE: IdleSearch: burst search
              due to: BurstSearch: power edges
              due to: PowerEdges: max_z must be positive
ClockGrid::create(1000, 1 << 20)
  before: SIZE_OUT_OF_RANGE: PilotTracker: 1048576 pilots need an FFT above 131072 points
  after:  SIZE_OUT_OF_RANGE: ClockGrid: pilot tracker
              due to: PilotTracker: 1048576 pilots need an FFT above 131072 points
Demodulator::create(1 << 30)
  before: OUT_OF_MEMORY: ClockGrid: out of memory
  after:  OUT_OF_MEMORY: Demodulator: clock grid
              due to: ClockGrid: out of memory
```
(the "after" lines are the output of the release build of this commit; the "before" lines follow from the old copy `Error{x.error()}`, which
passed the innermost error on unchanged).

**Interpretations:**
1. The helpers in `base/error_or.test.cpp` use `TRY`: the macro itself is under test there; every other test keeps `assert_ok`.
2. The `return x;` pass-through of an `ErrorOr<void>` (16 sites, not in the 182 of the task) was converted with the rest: it is the same
   "pass the error up unchanged" and the guide names `release_error()` / `TRY` as its forms.
3. Where a `create()` built all members first and checked them afterwards (`Blanker::create`), `TRY` now checks each at once: on a failure the
   later members are no longer allocated; the success path is the same allocations in the same order.
4. Values that were held as `x_or` and released later became plain locals at the first statement (`Buffer<Cf> w = TRY(...)`), or `auto x =
   TRY(...)` with the uses changed from `x.value()` / `x.release_value()` to `x` / `std::move(x)`; nothing else in those functions changed.
5. No behaviour change on the success path: the 597 TX burst hashes and the ACK hashes are identical (digests below); the release tests give
   370 passed, 0 failed, 15 skipped (E: 366 / 14; +4 run and +1 skipped are the 5 new `ErrorOr` tests, one tagged `debug`). Only error
   messages gain context lines; no test compared a message that changed.

Hashes after G: `tx_burst_hash` 597 lines, sha256 `68a32072...b2314f`; `--ack` sha256 `1a812e13...19a6a9` (both as at the baseline 3c89b47).
