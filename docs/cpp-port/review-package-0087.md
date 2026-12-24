<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0087 (guides 3.3, refactor round 2; the exchange-time accounting, the large loop run, HAT group 4)

For Matthias. Planning update 75, task `tasks/0087-update75-guides-3-3-refactor-round-2-exchange-time-accounting-large-loop-run-hat-group-4.md`,
against `cpp-style-guide.md` 3.3 and `porting-guide.md` 3.2 (not edited). Base: `08d14ba`. Your answers of `reply-20261206.md` replace the
planning chat's recommendations that 0086 had applied where they differ (9.4 for Q-c / Q-d, 9.5 argument order, 9.7). The decoded results are
bit-identical to 0086 (section 10). Every reading where a rule or the task leaves a choice is marked **Interpretation** and collected in section 12;
questions in section 13.

Reused: `review-package-0085.md` (audit table, reading B1, the mutation spot check), `review-package-0086.md` (sweeps, the IQ loop), `cpp/test_framework/`,
`analysis/demod_port_0075.py` (differential checker), `tools/loop_table.py` (loop harness, unchanged), `analysis/results/refactor_pi_0085/` (Pi reference).

| commit | item | what |
|---|---|---|
| `5cf7aa6` | A.1 (9.7) | revert of 0086 A.3: `MODULE_STAGE_TIMING` and the timing build family return |
| `cf0239c` | A.3 (9.5) | `assert_aborts(message, expected_text, body)`: 133 call sites reordered |
| `be55aa0`, `e0f9541` | A.6 (9.8) | `\u` above 0x7F is `TEST_NOT_SUPPORTED` in the test JSON reader |
| `c9306e5` | A.2 (9.4) | Q-c, Q-d `fatal`, the room check before the write; Q-g stays a status |
| `a8001c2` | A.4 (9.3) | `static_assert` for rows 23, 44, 58, 69; `base/frame_geometry.h` |
| `33e2f6d` | A.5 (9.6) | the four pointer types and the `Pointers` suite |
| `b26a0fb` | A.5, A.7 | raw pointers and local references out of the library (and the local references of `cpp/tools`) |
| `b25c35a` | A.5 (fix) | the NEON branch of the rate-adapter vector test (compiled only by the cross builds) |
| `31e65fc`, `a3947bd` | A.5 | raw pointers out of `cpp/tools`; `tools/file_read.h` |
| `27eefed` | E | differential checker after A.2 / A.5 / A.7 |

Not C++, for the owner (one line each, section 11): the large loop run, the exchange-time accounting, the I/O-layer requirement in
`threading-model.md` 6a, HAT group 4.

## 1. A.1: timing keeps its own build family (9.7; commit `5cf7aa6`)
The `MODULE_STAGE_TIMING` guard is back around `StageTimers`, `STAGE_BEGIN` / `STAGE_END` and the six timing tests (5 `StageTiming`, 1 `Demodulator`);
`demod_bench --stages` needs the timing build again. Kept from 0086 because they do not depend on it: `cpp/tools/rx_chain.h`, `modem_server`, the A1
statuses. **`a1_bench --fast` (PC, release, `08d14ba` against the final tree), at the default and at scan 10 ms / block 1024: in both, all 18
cases with all 1116 count and configuration fields identical**; only timing fields differ (run-to-run). No Pi check is needed for A.1 itself
(the timing code leaves the product builds again); the Pi check of section 5.4 covers the whole of A.

## 2. A.2: Q-c and Q-d are `fatal`, Q-g stays a status (9.4; commit `c9306e5`)
- **Q-c (pilot count).** Three helpers in `rx/demodulator.h` / `.cpp`, each `fatal` with its own text: `require_pilot_room(npil, max_pilots)`
  is called **before** the write `m_r.pil[npil++] = i` (4.6: the check that guards memory comes before the access; what 0086 A1-5 left was the count
  identity after the loop, so the write itself was unguarded), then `require_pilot_count(block, n_data, npil)` checks the identity
  `npil == block - n_data`. Enumeration test over every mode and length (88 000 layouts): the pilot count equals `block - n_data` in each, at most
  4275 against the instance bound of 4275 (the bound is the pilot count of `m_max_block`, so the largest layout meets it exactly).
- **Q-d (short-burst buffer).** `require_short_segment(npil, length)`; the segment length is one formula, `payload_segment()`, used by the
  stage and by the test. Enumeration over every mode, length and rate (264 000 cases, 4686 with fewer than `RX_SFO_MIN_PILOTS` = 30 pilots):
  **the longest segment is 16 922 samples (mode 2, length 78, rate 2) against `DEMOD_SHORT_SAMPLES` = 20 000, margin 3078 samples.** (The audit
  had "about 18 200"; the enumeration gives the exact figure; the comments say 16 922 since `9c9be3c`.) `payload_segment_fits`
  and its status test are gone.
- **Q-g stays a status**, unchanged from 0086 A1: the regressor positions outside the filtered range make the round "not decodable"
  (`not_decodable = true`); **Interpretation:** no new status value, it maps to the existing outcome. `rounds_not_decodable` counts the rounds
  whose header stage could not train its equaliser **or** whose regressor positions fell outside the stream (Q-g); both end in
  `HEADER_NOT_DECODABLE` when no header is kept.
- Abort tests: one per helper with its text. Updated audit rows:

| row | site | verdict before | now |
|---|---|---|---|
| Q-c.1 | pilot room, before `m_r.pil[npil++]` | (unguarded write; identity after the loop, status in 0086) | `fatal`, "impossible by construction: the block was bounded by `m_max_block` in `demodulate()`, `m_max_pilots` is the pilot count of that bound"; enumeration test |
| Q-c.2 | pilot count identity | status (0086) | `fatal`, "impossible by construction: `npil` = `block - n_data` by `pilot_block_length`"; enumeration test |
| Q-d | short-burst buffer | status (0086) | `fatal`, "impossible by construction: at most 16 922 against 20 000 over every mode, rate and length"; enumeration test |
| Q-g | `eq_regressors` positions | status (0086) | status (unchanged) |

## 3. A.3: `assert_aborts(message, expected_text, body)` (9.5; commit `cf0239c`)
The 133 three-argument call sites in `cpp/src` and the framework reordered by script (0086 had 110 plus the sites added since); the two-argument
form stays for the framework's own tests and the tests of `fatal` itself. ASan vext 307 passed, selftest 13 passed after the change.
**Mutation spot check (debug ASan build), the five removed checks and their failing tests:**
1. `fatal("puncture_bits: output size differs from the number of kept bits")` removed: FAIL `Puncture/puncturing keeps exactly the positions the pattern marks`
2. `fatal("crc32_append: codeword shorter than its CRC-32")` removed: FAIL `Crc/a codeword shorter than the CRC aborts (a programming error)`
3. `fatal("frank: output size is not m * m")` removed: FAIL `Sequences/the segment amplitude follows the samples per symbol and a wrong order is an error and a wrong size aborts`
4. `fatal("decimator_taps: output size is not DECIMATOR_TAPS")` removed: FAIL `Decimator/the decimator taps are symmetric with unit sum, and a buffer of the wrong length aborts`
5. `fatal("RateAdapter::advance: output span too small (carve it with block_capacity)")` removed: FAIL `RateAdapter/a too small output span aborts (a programming error)`

## 4. A.4: constant geometry as `static_assert` (9.3; commit `a8001c2`)
- **New header `cpp/src/base/frame_geometry.h`** (**Interpretation:** the name): `constexpr` `pilot_block_length`, `is_pilot_position`,
  `count_pilot_positions`, `count_set`, `kept_count`. They are the **one** definition: `tx/pilots`, `rx/payload_decode` and `fec/puncture` call them
  at run time, the `static_assert`s evaluate them at compile time. Suite `FrameGeometry` checks them against the Python reference values.
- Rows 23 (`rx/demodulator.cpp`), 44 (`rx/refine.cpp`), 58 (`frame/header_block.cpp`), 69 (`rx/header_decode.cpp`) and the `ABOVE_CAPACITY`
  siblings of 23 and 44 are `static_assert`s at the top of their files; the run-time checks, their abort tests and the "U" verdict are gone.
- **Language level: `-std=c++17`** (`cpp/build.py`, native and cross). In C++17 a `constexpr` function may hold loops, locals and `if`, and may call
  `fatal` / `MODULE_ASSERT` on a branch that is not evaluated; it cannot use `ErrorOr`, `String`, `Buffer`, `std::complex` arithmetic or anything
  with a non-trivial destructor. So `is_pilot_position` over the 196 header positions is fine at compile time; `n_symbols`, `payload_layout` and
  `puncture_pattern` (they return `ErrorOr`) are not, and the count functions take plain integers and constant arrays instead. `coded_bits(176)`
  of row 58 is `kept_count` over the rate-1/2 pattern.
- **A wrong constant fails to compile** (scratch change, not committed): `HEADER_PILOTS` 15 gives
  `error: static assertion failed: the header block has HEADER_PILOTS pilot positions` / `note: the comparison reduces to '(14 == 15)'`;
  `REFINE_HEADER_PILOTS` 15 the same for refine; `HEADER_CODED_BITS + 2` fails the `kept_count` assert of `header_block.cpp`.

## 5. A.5: the four pointer types and the raw-pointer audit (9.6; commits `33e2f6d`, `b26a0fb`, `b25c35a`, `31e65fc`, `a3947bd`)
### 5.1 The types (`cpp/src/base/pointers.h`, suite `Pointers`)
As 5.6 shows them. Each is one pointer wide (`static_assert`).
- `NonNull<T>`: built from `T&` (implicit; a reference cannot be null), from `const OwnPtr<T>&`, or by `NonNull::from_pointer(T*)` (checked);
  `NonNull(T&&)` is deleted (a temporary would dangle); `->`, `ref()`, `raw()` (for C interfaces), `is_same()` (no `operator==`); `NonNull<T>` converts to `NonNull<const T>`.
- `Nullable<T>`: default null, built from `T*` or `NonNull<T>`; `is_null()`, `get()` (checked, returns `NonNull<T>`), `raw()`, `clear()`; **no `->`**
  (**Interpretation:** every use goes through `get()`, so the null check is visible at the use).
- `OwnPtr<T>`: `create_from(T&&)` returns `ErrorOr<OwnPtr>` (`OUT_OF_MEMORY`), move-only, `->` / `ref()`.
- `NullableOwnPtr<T>`: from `OwnPtr<T>&&`, `is_null()`, `->` (debug-checked), `get()` / `take()` (checked), `set()`, `clear()`.
- **Null checks are `fatal`** with their texts: "NonNull::from_pointer: null pointer", "Nullable::get on a null pointer", "NullableOwnPtr::get on a
  null pointer", "NullableOwnPtr::take on a null pointer". **Debug checks are `MODULE_ASSERT`**: "NullableOwnPtr::operator-> on a null pointer",
  "OwnPtr::operator-> after a move", "OwnPtr::ref after a move". One abort test per text (the debug ones tagged `debug`); what does and does not
  compile is shown with type-trait `static_assert`s in the test (`NonNull` not default-constructible, not constructible from a temporary or from
  `T*` implicitly; `Nullable` constructible from `T*`; no copy of `OwnPtr`).

### 5.2 The library (`b26a0fb`)
- **Optional pointers → `Nullable<T>`:** `const HeaderTrace*` (`header_decode`), `const CodewordTrace*` (`payload_decode`), `StageTimers*`
  (`stage_timing.h` macros, `clock_grid`, `tracking`, `demodulator`; the macros do `if (!m_timers.is_null()) m_timers.get()->...`, timing family only).
  `FftTables::pffft_setup` is a `Nullable<PFFFT_Setup>` (null when the size uses the scalar kernel); `fft_pffft_destroy_setup` gets `.get()`.
- **Raw pointer parameters → `Span` / `MatrixSpan`:** FFT (`fft_kernel.h`, PFFFT / scalar kernels, `FftBank::forward` / `inverse`, `FftTables`
  holds `Span`s of the twiddles, bit reversal and PFFFT work buffers), rate adapter kernel (scalar / neon) and its selectors, idle kernels and
  selectors, `fused_filter`, `matched_filter`, `search`, `idle_search`, `equalizer` (`scaled_row`, `train_core`), `tracking`, `running_median`,
  `refine`, `demap`, `puncture`, `viterbi_kernel_vext`, `clock_grid`, `floor_tracker`, `power_edges`. `frame_geometry.h` `count_set` /
  `kept_count` take a `Span` (the `Span` constructors and accessors became `constexpr` for that).
- **Remaining raw pointers in `cpp/src` (outside tests), each under an exception of 2.7:**
  - inside the base types: `base/string.cpp`, `base/buffer.h`, `base/span.h`, `base/matrix.h`, `base/pointers.h`;
  - `const char*` static text (`fatal`, `status_name`, `error_code_name`);
  - `data()` locals of inner loops / SIMD kernels, never stored or passed on except to an intrinsic: `dsp/fft.cpp:100`, `dsp/fft_kernel_scalar.cpp:28-39`,
    `dsp/rate_adapter_kernel_scalar.cpp:11-14`, `dsp/rate_adapter_kernel_neon.cpp:16-20`, `fec/viterbi_kernel_{scalar,vext,neon}.cpp` (`in`),
    `rx/blanker_kernel_scalar.cpp:14-19`, `rx/blanker_kernel_neon.cpp:20-64`, `rx/idle_kernel_scalar.cpp:13`, `rx/idle_kernel_neon.cpp:36-65`;
  - C interfaces at the call: `memcpy` in `blanker.cpp` (ring copy), the PFFFT calls.
- New test: `BurstSearch::hypotheses` aborts with "BurstSearch::hypotheses: output span smaller than 3" (the Span made the bound a check).

### 5.3 `cpp/tools` (`31e65fc`, `a3947bd`)
- `a1_bench.cpp`: the context structs hold `NonNull` where they are built complete (`TxCtx`, `IoCtx`, `WorkerCtx`, `Rx`: options, shared state,
  ring, resampler, stream, CRC table, demodulator) and `Nullable` where they are zero-filled and assigned later (`Rx.wk`, `Rx.shared`,
  `LoadCtx.shared`, `MonCtx.shared`, `ThreadRef.ti`); the monitor's per-second arrays are `Span<double>` slices of one buffer. **Each thread
  function takes `NonNull<Ctx>::from_pointer(static_cast<Ctx*>(arg))` once at entry and `.get()` of a `Nullable` once at entry** (no null check
  per access in a loop; `ThreadRef.ti.get()` runs about once per second per thread). `tx_emit` takes `TxCtx&`, `describe_self` a `Span<char>`,
  `hist_percentile_ms` a `Span<const int32_t>`.
- `rx_bench.cpp`: `BenchFn` is `FuncPointer<void(SearchBench&)>` (5.7); the eight bench functions take `SearchBench&`.
- `modem_server.h` / `.cpp`: `Out::raw(const void*, len)` and `In::raw(void*, n)` became `array<T>(Span<const T>)` / `value<T>(const T&)` /
  `text(const char*)` and `array<T>(Span<T>)` / `value<T>(T&)`; `read_all` takes `Span<uint8_t>`.
- `tools/file_read.h` (new): `read_bytes<N>(f, object)` (`static_assert(sizeof(T) == N)`) and `read_span<B>(f, span)` (`static_assert(sizeof(T) == B)`)
  replace `read_exact(FILE*, void*, size_t)` in the four port checks; every field of their case-file formats now has its byte count checked against
  the object at compile time (all matched; `ex.source`, `char[9]` holding 8 bytes and a NUL, reads through a `Span` of its first 8).
- `viterbi_stress.cpp` `same()` takes two `Span<const T>`; `modem_loopback.cpp` an index loop instead of `char* p`; the function-pointer
  typedefs of `blanker_bench`, `idle_bench`, `rate_adapter_bench`, `viterbi_bench` are `FuncPointer<...>`.
- **Remaining raw pointers in `cpp/tools`, each under an exception of 2.7:**
  - C interfaces at the call: the thread entry `void* arg` and its one `static_cast` (`a1_bench.cpp` five thread functions, `rx_bench.cpp`), the
    `pthread_create` arguments, `argv` / `char** files` (`modem_loopback.cpp:179`, `argv + i`), `strtok` / `strtol` end pointers
    (`a1_bench.cpp`, `rx_bench.cpp:96-97`, `viterbi_stress.cpp:48-54`, `viterbi_bench.cpp:174`, `stageb_convert.cpp:80-120`), `FILE*`, the
    `qsort` comparator (`stageb_convert.cpp:37`), `memcpy` / `memset` / `memmove` / `fread` arguments, `reinterpret_cast<const uint8_t*>` that
    only builds a byte `Span` at the call (`tx_burst_hash.cpp:57`, `modem_loopback.cpp:97`);
  - `const char*` static text: name tables, `Options.cases` / `noise_file` (pointing into `argv`), `ThreadInfo.name`, `modem_server.h` `fail` / `Out::text`.
- **Not changed: `cpp/tools/i2s_file.h`** (**Interpretation:** it is included by `cpp-spike/src/i2s_play.cpp` and `i2s_rec.cpp`, the HAT
  bench tools outside the module and outside the guide; its `put_le(uint8_t*)` / `get_le(const uint8_t*)` stay until the `Modem` layer's I/O
  replaces those tools).
- `a1_bench` (PC, release, old binary of the commit before against new): `--fast` and threaded runs on short cases with a worker, a TX
  neighbour, the monitor and load threads: every count field identical (data / ACK / bad / drop, exchanges, `all_ok`), the `RESULT` key lists
  and `#info` lines identical (md5); only timings differ.

### 5.4 Pi cost of the wrappers (`analysis/results/pointers_pi_0087/report.md`, commit `b76cc43`)
Same session on the Pi 4, new (the tree of `a3947bd`, all of A) against `08d14ba` (base), product configuration. **Placement:** `demod_bench` and
the `a1_bench` process on core 3 SCHED_FIFO 70 alone; `a1_bench` with TX core 2 FIFO 70, I/O core 2 FIFO 80, worker core 2 SCHED_OTHER, 50 %
loads on cores 0-1, monitor core 1 FIFO 80; `isolcpus=2-3 irqaffinity=0-1` read from the board; throttled 0x0 in all 12 readings.
- `demod_bench` 200 cell-passes: **mean -0.16 %, median -0.20 %**, range -1.58 to +1.90 % (the largest is new's own pass-to-pass jitter in one cell;
  pass 1 of that cell +0.33 %); noise (pass to pass) 1.25 % new, 0.99 % old.
- `a1_bench` 36 case-passes: every verdict PASS, every count identical; worker decode CPU mean -0.22 % (-2.08 to +0.86 %).
- **No measurable cost** of the wrappers, the Span parameters, the `fatal` checks of A.2 or the `constexpr` geometry of A.4.

## 6. A.6: `\u` above 0x7F (9.8; commits `be55aa0`, `e0f9541`)
The four doubtful expected / actual sites stay. The test JSON reader returns `TEST_NOT_SUPPORTED` (0xF009, generated by `tools/cpp_error_codes.py`
like the others) for a `\u` escape above 0x7F, in values and keys, instead of writing `?`; tests for the 0x7F boundary and the message. The pytest
scan that library code never uses `TEST_` codes still passes.

## 7. A.7: references only as parameters and return types (2.7; commits `b26a0fb`, `31e65fc`)
Searched for local references, reference members and range-for references in `cpp/src` and `cpp/tools` (test code exempt).

| site | was | now | choice |
|---|---|---|---|
| `rx/blanker.cpp` (10 functions) | `State& s = m_state;` | `m_state.` directly | the object itself |
| `dsp/fft_bank.cpp` (`create`) | `FftTables& t = bank.m_tables[lg];` | `const NonNull<FftTables> t(bank.m_tables[lg]);`, `t->` | `NonNull` (a table entry of another object) |
| `rx/demodulator.cpp` | `MatchedFilter& mf = mf_for(sps_index);` | `const NonNull<MatchedFilter> mf(...)` | `NonNull` (a member chosen at run time) |
| `rx/demodulator.cpp` | `const TrackInfo& info = m_tracker.info();` | `const NonNull<const TrackInfo> info(...)` | `NonNull` (the struct is large) |
| `rx/demodulator.cpp` | `Cf& v = m_r.Rt[...]` | indexed access `m_r.Rt[...]` | the object itself |
| `rx/demodulator.cpp` | `const SearchCell& cell = candidate.cells[round];` | copy | copy (small POD) |
| `rx/demodulator.cpp` `CallScope` (timing family) | member `StageTimers&` | member `NonNull<StageTimers>` | `NonNull` (a member) |
| `tools/demod_port_check.cpp` | `const Header&` | copy | copy (small POD) |
| `tools/tx_port_check.cpp` | `const BurstInfo&` | copy | copy (small POD) |
| `tools/idle_port_check.cpp` | `const IdleCounters&` | copy | copy (small POD) |
| `tools/*` (several) | `dg`, `sym`, `c`, `st` aliases | `r.diag`, `cw_symbols`, `cands[a]`, `demod.stage_timers()` | the object itself |
| `tools/a1_bench.cpp` `A1Host` | member `Rx& rx` | member `NonNull<Rx> rx` | `NonNull` (a member) |
| `tools/rx_chain.h`, `rx_port_check`, `tie_rule.h`, `idle_bench`, `a1_bench` | local references to large objects | `NonNull` locals | `NonNull` |
| `tools/rx_bench.cpp:341` | range-for `const auto& it` | `const auto it` | copy (small struct) |

**Rule (Matthias, `reply-20261208.md` answer 4; replaces the byte threshold of this interpretation, task 0089 A.5):** small plain-data structs
outside inner loops are copied (`SearchCell`, `Header`, `IdleCounters`, `BurstInfo`); anything larger, or anything in an inner loop, is a
`NonNull` (`TrackInfo`, the FFT tables, `MatchedFilter`). No number.

## 8. A.8 (9.1)
`DEGENERATE`, `NOT_FINITE`, `TOO_MANY_RESULTS` stay, unused: nothing to do.

## 9. A.9: questions 2-5 of `review-package-0086.md` (answered 2026-12-08, `reply-20261208.md`)
Open when this package was written; the planning chat's recommendations applied, nothing was built for them. Closed in task 0089:
- Q2: the `slow` sweeps run **before every change of `rx/` or `frame/` and before a release**, on the sim-box when long (there is no CI). **Answered 2026-12-08: the owner's decision, as recommended; written into `cpp/README.md` and `docs/test-plan.md` (task 0089 A.6).**
- Q3: **no allocator fault injection**: allocation happens in `create()` only; the 155 propagation lines stay uncovered with that reason. **Answered 2026-12-08: no allocator fault injection; the lines stay uncovered with this reason.**
- Q4: `modem_server`'s protocol stays as documented (`modem-server-protocol.md`). **Answered 2026-12-08: no changes; disposable tool code, kept working only (porting guide 8).**
- Q5: **no reason field in a status**; a per-cause counter where the cause matters (as `rounds_not_decodable`). **Answered 2026-12-08: no reason field and no shared status: one `DemodStatus` value per cause; done in task 0089 A.3.**

## 10. Verification (at the tree of `a3947bd`; `9c9be3c` changes two comments only)
`modem_tests --skip slow`; p / f / s = passed / failed / skipped.

| build | family | `modem_tests` p / f / s | checks | `framework_selftest` | checks |
|---|---|---|---|---|---|
| ASan + UBSan vext | vext | 324 / 0 / 2 | 2 506 509 | 13 / 0 / 0 | 165 |
| ASan + UBSan scalar | scalar | 324 / 0 / 2 | 2 506 503 | 13 / 0 / 0 | 165 |
| release vext (`--isolate`) | vext | 312 / 0 / 14 | 2 506 458 | 12 / 0 / 1 | 164 |
| TSan vext | vext | 324 / 0 / 2 | 2 506 509 | - | - |
| timing family (ASan vext, `--define MODULE_STAGE_TIMING`, at `b26a0fb`) | vext + timing | 329 / 0 / 2 | 2 506 595 | 13 / 0 / 0 | 165 |
| armhf neon (qemu) | neon | 314 / 0 / 14 | 2 508 015 | 12 / 0 / 1 | 164 |
| AArch64 neon (qemu) | neon | 314 / 0 / 14 | 2 508 015 | 12 / 0 / 1 | 164 |

- 0 failed everywhere, 0 TSan warnings. Skipped: the 2 `slow` sweeps; in release and cross builds also the debug-tagged abort tests (12, two more
  than 0086: the `MODULE_ASSERT` texts of `OwnPtr` / `NullableOwnPtr`).
- **Registered tests per family (p + f + s): vext 326, scalar 326, neon 328 (+12 each against 0086: 314 / 314 / 316); the timing family
  returns with 331** (the four `StageTiming` tests that A.1 guarded again, plus the clock test of every build).
- **Per suite (ASan vext, base `08d14ba` against the final tree):** 61 suites keep their counts exactly. Changed: `Pointers` new (11 tests, 55
  checks), `FrameGeometry` new (3, 74), `JsonReader` 16 -> 17 tests (175 -> 186 checks; A.6), `ErrorCode` 37 -> 39 checks (the new code), `Search`
  3 -> 4 tests (33 -> 38; the `hypotheses` abort), `StageTiming` 5 -> 1 tests (42 -> 1; A.1: four tests back in the timing family), `Demodulator`
  1408 -> 1308 checks (A.2: the Q-c / Q-d status tests replaced by the enumeration and abort tests, A.4: the run-time geometry checks gone).
  Sum: +12 tests, +6 checks (2 506 503 -> 2 506 509).
- **Bit identity:** `tx_burst_hash` of main before A.5 (`6ac6970`) and after: 597 lines, byte-identical. **Differential checker after A.2 / A.5 / A.7
  (`analysis/results/demod_port_0087/`): 3000 release cases (seed 75077, chunk 20) and 300 ASan + UBSan cases (seed 75078) PASS, every count
  identical to 0086** (only the timing fields and the checker binary's source hash differ). The 144-exchange hash tests and the vector drift
  tests run in the full pytest (below).
- **Slow sweeps once in release** (`modem_tests --suite LayoutSweep --suite HeaderSweep --only slow --data-cases=3000`): 2 passed, 0 failed
  (`HeaderSweep` 23 675 checks, `LayoutSweep` 26).
- `a1_bench --fast` unchanged (section 1); Pi (section 5.4): no measurable cost.
- **Full pytest of the repository: 2200 passed, 5 skipped, 11 deselected, 1 failed (42.6 min); the failure was `test_test_framework_runner`:
  its 300 s time-out for the whole ASan `modem_tests --skip slow`, which takes 327 s on the PC now and 307 s already at the 0087 base
  (`08d14ba`; the large sweeps unchanged, +20 s spread over the suites, most likely the debug bounds checks of the new `Span` parameters). The time-out
  is 900 s now (the build step's), and the test passes (23 min).** The 144-exchange hash tests and the vector drift tests pass.

## 11. Not C++ (for the owner; one line each)
- **Large loop run** (`analysis/results/loop_0087/`, 8 seeds, sim-box): the +12.9 kbit/s of scan 10 ms / 1024 blocks was seed 1; over 8 seeds
  the median gain is +8.2 kbit/s on the 0086 rows, +11.7 at 10 kB, +3.4 at 100 kB, -1.0 at 1 MB (1 MB fading: 21 of 24 seeds negative, a hypothesis
  about the per-attempt channel model in the README). Seed-1 rows byte-identical to 0086. No default changed.
- **Exchange-time accounting** (`analysis/results/exchange_accounting_0087/report.md`): the header is counted twice in `hwprofile` and `linkrate`
  (36.75 ms per exchange, known since task 0051, where the owner kept the conservative column); `run_exchange` matches the loop; `airtime.burst_s`
  is 0.887 ms long at 28.3 k (the ramp `RAMP_S` = 2.3 ms). Correcting raises goodput (64-QAM 5/6 2048 B 65.2 -> 75.3 kbit/s); nothing changed, the owner decides.
- **`threading-model.md` 6a**: the I/O thread counts frames against time and does not trust the end of a read (group 3). No code.
- **HAT group 4** (`analysis/results/hat_bringup_0084/report.md`): PASS; TX-side LO leakage -2.8 dBm at J2 at the lowest gain, on-board TX -> RX
  isolation about 60 dB, the chip's rf loopback useless with the TX supply off. GPIO driver `tools/hat_pa.py` with the PA-control rule built in.

## 12. Interpretations (all, for one look)
1. A.2: Q-g maps to the existing "not decodable" outcome, no new status value.
2. A.2: Q-c is two checks (room before the write, identity after the loop), each `fatal` with its own text.
3. A.4: the header name `base/frame_geometry.h`; the `constexpr` functions replace the run-time copies (one definition), not only feed the asserts.
4. A.5: `Nullable<T>` has no `->`; every use goes through `get()` (checked), so the null check is visible at the use.
5. A.5: a context struct that is zero-filled and assigned member by member holds `Nullable`; a thread function takes `get()` once at entry
   and works on the `NonNull` (no check per access in timed loops).
6. A.5: `tools/i2s_file.h` unchanged (shared with `cpp-spike`, outside the guide).
7. A.5: `read_bytes<N>` / `read_span<B>` keep the byte count of the file format at the call and check it at compile time (instead of
   deriving it from the object, which would hide a format change).
8. A.7: "a copy where the struct is small": small plain-data structs outside inner loops are copied; anything larger or in an inner loop is a
   `NonNull` (Matthias's wording, `reply-20261208.md` answer 4; the byte threshold first written here was removed in task 0089 A.5).
9. A.7: range-for references count as local references (2.7 names them); tools are not test code, so they are not exempt.

## 13. Questions for you
1. **A.5 `Nullable<T>` without `->`:** every use goes through `get()` (checked). Is that what 5.6 means, or should `Nullable` have a
   debug-checked `->` like `NullableOwnPtr`?
2. **A.5 `cpp/tools/i2s_file.h`** keeps `uint8_t*` helpers because `cpp-spike/` includes it. Leave it until the `Modem` layer replaces the
   spike's I2S tools, or move the spike onto `Span` now?
3. **A.5 `tools/file_read.h`:** `read_bytes<N>` keeps the file format's byte count at the call and checks it at compile time. Agreed, or do you
   want the count derived from the object?
4. **A.7:** the copy threshold for small plain-data structs. Agreed? (Answered 2026-12-08: no number; small plain-data structs outside inner
   loops are copied, anything larger or in an inner loop is a `NonNull`.)
5. Still open from 0086: questions 2-5 (section 9; answered 2026-12-08, `reply-20261208.md`).
