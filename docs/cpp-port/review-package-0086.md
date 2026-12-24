<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0086 (the answers of 0085 section 9 applied pending Matthias, header and layout sweeps, coverage, the first two-modem IQ loop test)

For Matthias. Planning update 74, task `tasks/0086-update74-header-sweeps-thin-areas-two-modem-iq-loop-test-hat-group-3.md`, against
`cpp-style-guide.md` and `porting-guide.md` version 3.2 (not edited). Base: `cd1be1f` (end of 0085). The decoded results are bit-identical to the
base: the C++ vectors, the 597 TX burst hashes, the 144-exchange hash and the differential checker (3000 + 300 cases, every count equal to 0085;
section 7). **You have not answered the eight questions of 0085 section 9 yet: section A applies the planning chat's recommendations for 9.4, 9.5
and 9.7, each marked "pending Matthias"; whatever you veto is reverted.** Every reading where a rule or the task leaves a choice is marked
**Interpretation** and collected in section 8; questions in section 9.

Reused: `review-package-0085.md` (audit rows, reading B1, F1/F2, the mutation spot check), `cpp/test_framework/` (`assert_aborts`, tags),
`cpp/tools/a1_bench.cpp` (its RX chain, now shared), `sim/cmp.py` (channel), `tnc/radiolink.py` / `tnc/radio_ack.py` / `apps/filexfer/`
(link layer and file transfer, unchanged), `analysis/decode_model_pi_0079.py` and `pi_profile_0080` (decode time), `analysis/demod_port_0075.py`
(differential checker), `analysis/results/refactor_pi_0085/` (Pi reference).

| commit | section | what |
|---|---|---|
| `9fe7afb` | A.2 (pending Matthias) | `assert_aborts(message, body, expected_text)`; 110 abort tests name their text |
| `70d0b71` | A.3 (pending Matthias) | `StageTimers` in every build, timing tests tagged `timing` |
| `86ca44a` | D | the `a1_bench` RX chain moves to `cpp/tools/rx_chain.h`; tool `modem_server` |
| `31ceb65` | D | link-layer hooks for the IQ loop (no behaviour change) |
| `987fabb`, `2ba3de5`, `8d4751b`, `f71b8b2`, `716f798` | D | IQ medium (`sim/iqloop`), harness checks, suite `ModemServer`, `tools/loop_table.py`, the tables |
| `a22e0b4` | B | `LayoutSweep`, `HeaderSweep` |
| `521de86` | A.3 / F.2 | Pi: `StageTimers` cost, `a1_bench` unchanged |
| `02d9e24`, `70d67be` | A.1 (pending Matthias) | Q-c, Q-d, Q-g become statuses |
| `4a4ee8b` | F.1 | differential checker after A.1 |
| `3f3b553`, `7fe1197`, `c0eb975` | C | coverage action, 22 gap tests, coverage tables |
| `6ef5aaa` | B.4 | every test action runs `modem_tests --skip slow`; the slow sets by an explicit command |

HAT group 3 (item E) is not C++: `analysis/results/hat_bringup_0084/report.md` (PASS; X1 at 437.700 MHz -19.4 dB; the owner decides).

## 1. Section A: your open questions, the recommendations applied (pending Matthias)

### 1.1 Q-c, Q-d, Q-g become statuses (0085 question 9.4; commit `02d9e24`) — **pending Matthias**
No new status value: each condition already has an outcome name in the 0085 table (style guide 4.4: a status never repeats a meaning), so
`status_name` / `status_succeeded` are unchanged.

| site | before | now | where it is detected | test |
|---|---|---|---|---|
| Q-c payload stage pilot count | `Error ARGUMENT_OUT_OF_RANGE` | `npil != block - n_data`: `PAYLOAD_BAD_FIELDS`; `npil > max_pilots`: `PAYLOAD_TOO_LONG` | new `payload_segment_fits(...)` in `rx/demodulator.h`, called by `payload_stage` | forced at function level (`block - n_data +- 1`, `max_pilots + 1`, exactly `max_pilots`; every real layout of 11 modes x 6 lengths fits) |
| Q-d short-burst arena | `Error ABOVE_CAPACITY` | `PAYLOAD_TOO_LONG` (style guide 4.4: "announces a payload above the capacity") | `payload_segment_fits` | forced (`DEMOD_SHORT_SAMPLES` with `RX_SFO_MIN_PILOTS - 1` pilots fits, one sample more does not) |
| Q-g `eq_regressors` positions | `Error ARGUMENT_OUT_OF_RANGE` through `demodulate` | header stage: the round counts in `rounds_not_decodable`, `HEADER_NOT_DECODABLE` when no round keeps a header; payload stage: `PAYLOAD_NOT_DECODABLE` | new `eq_positions_inside(...)` (`rx/equalizer.h`, the same one-definition helpers `tap_position` / `tap_inside` as `eq_regressors`), new `ClockGrid::positions_inside()` | forced at function level (16 probes x 2 tap counts incl. NaN / +-inf agree with `eq_regressors`; the shortest stream that holds every grid position and one sample less) |

Through `demodulate` all three stay **U** (unreachable by the arithmetic; 0085 section 2.5): no test reaches them from a burst.
**Side fix:** the pilot loop of `payload_stage` wrote `m_r.pil[npil++]` before the Q-c check, so past `max_pilots` the `Span` bounds abort came
first and the old `Error` could never be reached; it now counts without writing past the capacity.
**Signatures:** private `payload_stage` returns `ErrorOr<bool>` with an out `DemodStatus& stopped` (it replaces three bools);
`header_stage`'s out-parameter `not_trainable` is renamed `not_decodable`. Public additions: `payload_segment_fits`, `eq_positions_inside`,
`ClockGrid::positions_inside`. `eq_regressors` and `ClockGrid::finish` keep their `Error` for direct callers (Interpretation A1-2).

### 1.2 `assert_aborts` matches the abort message (0085 question 9.5; commit `9fe7afb`) — **pending Matthias**
- `assert_aborts(message, body, expected_text, loc = here())`: the child's stderr goes through a pipe (kept up to 64 KiB); the test passes only
  when the child died by `SIGABRT` and `expected_text` is a substring of its stderr. A mismatch prints the expected text and the actual stderr
  (400 characters, `<empty>` when silent). The two-argument form stays; one implementation, with and without `--isolate`.
- **110 of 110 abort tests name their text**: the `fatal` message for 91 sites, the `MODULE_ASSERT` message for 19 (`Span`, `Matrix`, `Buffer`,
  `String`, `ClockGrid`, `BurstBuilder`, ...). The text is the message after `fatal: ` / `assertion failed: `, never the `file:line` prefix.
- Selftest: one passing case ("abort message is matched") and three failing cases (another text, no abort with a text given, a silent abort
  with a text given); the pinned counts in `tests/test_cpp_module.py` follow (`framework_failing --isolate` 0 / 11, `framework_selftest` 13).
- **Mutation spot check repeated in the ASan (debug) build: all five now fail**, against two of five in 0085:

| removed check | test | outcome now |
|---|---|---|
| `fec/puncture.cpp:59` `fatal("puncture_bits: output size differs from the number of kept bits")` | `puncture.test.cpp:46` | FAIL: the `Span` "index out of range" abort came instead of the expected text |
| `frame/crc.cpp:68` `fatal("crc32_append: codeword shorter than its CRC-32")` | `crc.test.cpp:46` | FAIL: `Span` "slice out of range" instead |
| `tx/sequences.cpp:22` `fatal("frank: output size is not m * m")` | `sequences.test.cpp:44` | FAIL: no abort |
| `rx/decimator.cpp:34` `fatal("decimator_taps: output size is not DECIMATOR_TAPS")` | `decimator.test.cpp:43` | FAIL: `Span` "index out of range" instead |
| `dsp/rate_adapter.cpp:126` `fatal("RateAdapter::advance: output span too small (carve it with block_capacity)")` | `rate_adapter.test.cpp:184` | FAIL: no abort |

  Sites that share one message (for example the two viterbi tests at lines 159 and 162) still cannot be told apart (Interpretation A2-2).
  `docs/cpp-port/testing-framework-reference-impl/` is untouched.

### 1.3 `StageTimers` in every build (0085 question 9.7; commit `70d0b71`) — **pending Matthias**
- `base/stage_timing.h` has no `MODULE_STAGE_TIMING` guard any more: `StageTimers`, `StageId`, `StageClock`, `STAGE_BEGIN` / `STAGE_END` always
  exist; without a clock (the default) a timer call is one null check of the clock pointer. Only the six `#ifdef` lines go in
  `rx/demodulator.{h,cpp}`, `rx/clock_grid.h`, `rx/tracking.h` (no logic change). The "macros are empty statements" test is gone; the five
  `StageTiming` tests and the demodulator's fake-clock test are tagged `timing` and run with the injected fake clock everywhere (nothing is
  skipped; the tag serves `--only timing` / `--skip timing`). `demod_bench --stages` works in every build. **The timing build family is gone**
  (section 4 of 0085 listed its three `#ifdef` sites in 4.1; they no longer exist).
- **Pi check (product configuration, `analysis/results/stagetimers_pi_0086/report.md`): nothing measurable.** `demod_bench`, 200 cell-passes,
  new against the 0085 binary in the same session: mean -0.09 %, range -1.34 % to +0.81 %, pass-to-pass noise 1.08-1.38 %.
  **Placement:** core 3 SCHED_FIFO 70 alone on its core; `isolcpus=2-3 irqaffinity=0-1` read from the board; governor performance; never
  throttled; 36.5-42.3 degC; 2026-12-06 19:11-19:28.

### 1.4 Not done
9.1 (remove `DEGENERATE`, `NOT_FINITE`, `TOO_MANY_RESULTS`): your call. 9.2 (reading B1) is now tested by section 2 but still needs your
agreement; 9.3, 9.6, 9.8 unchanged.

## 2. Section B: the "impossible by construction" reading as a test (commits `a22e0b4`, `70d67be`, `6ef5aaa`)
**No finding.** No sweep produced an abort, an `Error` from `demodulate`, a sanitizer report or a crash; there is no F3. The receiver code is
unchanged by B (A.1 changed it afterwards; the sweeps pass after A.1 too, section 7).

### 2.1 `LayoutSweep` (`cpp/src/rx/layout_sweep.test.cpp`)
For a (length, mode) it cuts the buffers with `demodulate`'s slice formulas out of buffers of the **default `Demodulator`'s region sizes**
(`max_block` / `max_pilots` from `frame_bounds` and `create()`), in `demodulate`'s order: the pilot positions of `payload_stage` with the Q-c
condition, the real `PilotTracker::advance` / `payload_track` / `track_normalise` (audit rows 52, 53, 55), the real
`PayloadDecoder::decode_payload` with the `pay_zt` / `pay_nv` / user / codeword slices (rows 26, 28-30, 35, 61-65) and the `sinr_payload`
re-encode `encode_codeword` -> `qam_map` -> `insert_pilots` (rows 38, 40, 42). A slice outside a region is reported as a failure before `Span`
would abort. One case in five has silent symbols (the erased-codeword path).

| test | tag | cases | release | ASan + UBSan |
|---|---|---|---|---|
| `payload_layout` refuses every length above 8000 and every mode above 10 (16 modes x 65536 lengths minus the 11 x 8001 valid) | none | 960 565 refusals, all errors | | |
| lengths 1..4 (no user bytes): a layout; `decode_payload` refuses 1..3 with an error | none | | | |
| every codeword boundary +-8, 8000 +-8, 5..8, 200 seeded lengths, all 11 modes | none | 5 148 | about 25 s | 2 min 24 s |
| **every length 5..8000 x 11 modes** (747 956 codewords decoded, 149 592 erased) | `slow` | 87 956 | 7 min 26 s | 38 min |

Run times on the PC while other agents ran (load 5-9 on 4 cores): inflated.

### 2.2 `HeaderSweep` (`cpp/src/rx/header_sweep.test.cpp`) through `Demodulator::demodulate`
Header bytes and CRC-16 are built by the test, not by `header_pack`: every callsign byte 0x00-0xFF (at position b mod 8, the other bytes
random), every mode 0..15 x rate 0..3, flags 0x00 / 0xFF, every version and type, random bits 6-7 of the mode byte, one broken header CRC;
length classes 0..16, around 500 / 1000 / 1500, 7999..8002, 9000, 0x7FFF, 0x8000, 0xFFFE, 0xFFFF and random; the largest block (mode 0, 8000,
rate 0) and a burst over the 3 s limit; broken codeword CRC-32 masks. Cuts on four base bursts at every class (inside the preamble, inside
the header, at the header end, after the header's filter tail, inside each codeword, at the burst end, one sample short), each as "stream ends"
and "zeros from here"; 25 cuts at +-12 samples around the end of `payload_stage`'s segment (`TRUNCATED` flips to `DECODED` exactly at 0).
Mixed blocks: clipped, silent, DC, noise, x1e-4, x1e3. Candidate cells: extra cells near and anywhere, at both stream ends, +-6 kHz CFO,
`y0` = 4 000 000 000, a displaced first cell. Streams without a burst (noise, silence, DC, clipped square wave, 1-4000 samples). Plus 300
seeded random cases. `--data-trace=1` prints each case and its status.
**Expected per case:** a value, never an `Error`, a valid status; for intact bursts the header exactly; version != 1 or a broken CRC:
`HEADER_FAILED`; then `HEADER_ONLY`, `PAYLOAD_BAD_FIELDS` (rate 3 or length > 8000), `PAYLOAD_TOO_LONG` (over 3 s), otherwise `PAYLOAD_DECODED`
with exactly the sent codeword flags and user bytes and a finite SINR.

| set | tag | cases | result |
|---|---|---|---|
| default | none | 928 (266 payloads decoded as sent, 171 header-only, 25 header failed, 59 other expected statuses; all 9 statuses occur) | 0 failures; 32 s ASan |
| random | `slow` | 3000 (`--data-cases=N`) | 0 failures; 45 s release, about 3.5 min ASan |

Statuses are identical between the release and ASan builds and between runs.
**The sweep has teeth:** on a scratch copy the two old failures were re-created in today's `sinr_header` / `sinr_payload`: F2 (`header_pack`
before the re-encode) gives 762 failing cases (`TEXT_NOT_ASCII`), F1 (the old `frame_payload` size `fatal`) ends the default set in `SIGABRT`
at "seed 4022 ... length 501". (A reverse-apply of `23be07c` no longer applies; these are hand-made equivalents.)

### 2.3 Which set runs where (commit `6ef5aaa`)
A `MODULE_DEBUG` program skips only `debug`-tagged tests in a release build and nothing by tag otherwise, so without a change `build.py test`
would have run the slow sweeps (38 min in ASan). **Every test action of `cpp/build.py` and the framework runner test in
`tests/test_cpp_module.py` now run `modem_tests --skip slow`**; the slow sets run by an explicit command. **Nightly-sized command** (after
`python3 cpp/build.py release`; swap in `native-asan-vext` for the ASan run, about 40 minutes, a sim-box or nightly run):

    cpp/build/native-release-vext/bin/modem_tests --suite LayoutSweep --suite HeaderSweep --only slow --data-cases=3000

## 3. Section C: coverage (commits `3f3b553`, `7fe1197`, `c0eb975`; `analysis/results/coverage_0086/`)
- **Tool:** `python3 cpp/build.py coverage` (native -O0 `--coverage` vext build in `cpp/build-cov`, `-DMODULE_DEBUG`, no sanitizer; only the
  library, the test code and `modem_tests`; runs `modem_tests --skip slow`) and `tools/cpp_coverage.py` (gcov `-b -j`, merged per line and
  branch, exception edges left out; tables per file). `abort()` is wrapped at link time (`-Wl,--wrap=abort`, a shim generated in the build
  directory) so the `assert_aborts` children write their counters before they die; without it every line before a tested `fatal` would count
  as not executed. **Not on the ASan build the task named** (Interpretation C-1): the coverage build is a plain -O0 build without a sanitizer;
  the ASan runs are in the test matrix of section 7.
- **Totals (`cpp/src`, vext): lines 94.9 % -> 95.6 % (5278 -> 5319 of 5563), branches 81.3 % -> 82.8 % (3070 -> 3127 of 3775).**
  `before` = main at `a22e0b4` plus the coverage action; `after` = plus the six `edges.test.cpp` suites. **Both are before A.1**: the new
  status paths of `demodulator.cpp` / `equalizer.cpp` / `clock_grid.cpp` are tested by A.1's own tests, not counted here (Interpretation C-2).
- **Files that changed:**

| file | lines % before -> after | branches % before -> after |
|---|---|---|
| base/error_or.h | 97.9 -> 98.9 | 73.7 -> 75.4 |
| dsp/fft.cpp | 87.1 -> 94.6 | 73.5 -> 92.6 |
| fec/soft_status.cpp | 85.7 -> 100 | 66.7 -> 100 |
| fec/viterbi.cpp | 92.0 -> 94.0 | 81.2 -> 90.6 |
| frame/payload.cpp | 94.6 -> 98.2 | 86.1 -> 91.7 |
| rx/blanker.cpp | 96.7 -> 97.1 | 82.9 -> 83.5 |
| rx/burst_queue.cpp | 89.7 -> 96.6 | 80.0 -> 88.0 |
| rx/clock_grid.cpp | 93.6 -> 94.7 | 81.0 -> 82.1 |
| rx/decimator.cpp | 96.0 -> 98.0 | 90.0 -> 94.0 |
| rx/floor_tracker.cpp | 95.2 -> 96.8 | 84.6 -> 92.3 |
| rx/header_decode.cpp | 83.6 -> 88.5 | 75.9 -> 84.5 |
| rx/power_edges.cpp | 95.7 -> 97.8 | 87.5 -> 89.8 |
| rx/search.cpp | 96.0 -> 96.4 | 81.7 -> 82.1 |
| rx/tracking.cpp | 93.1 -> 94.4 | 83.1 -> 86.1 |
| tx/burst.cpp | 89.3 -> 89.8 | 73.1 -> 76.0 |
| tx/burst_stages.cpp | 93.7 -> 94.8 | 84.7 -> 87.3 |

  The full per-file table with the uncovered line numbers in five groups is `analysis/results/coverage_0086/after.md` (and `before.md`).
- **Uncovered after, grouped:**
  - **155 lines propagate a callee's error**, almost all `return Error{x.error()}` after `Buffer::create`: they need an allocation failure and
    there is no allocator fault injection (question 9.3; answered 2026-12-08: none is added, the lines stay uncovered with this reason). Not every one is proven to be an allocation failure; some propagate callee errors of
    sizes fixed by constants (Interpretation C-3).
  - **39 lines unreachable by construction**, each with its reason in `unreachable.json`. Examples: the PFFFT size refusals of `Fft::create` /
    `FftBank::create` (sizes range-checked first); interleaver state 0 (needs n = 2^32 - 0x6D6F646D > INT32_MAX); `puncture_pattern` line 40
    (every mode has a pattern); the blanker limiter spanning 3 windows (events are at most 4096 samples, a window 22 640); `BurstQueue`
    "no free slot" and "full but nothing waits" (contradict the slot counters); capacity fatals behind `advance()`'s own check; the constant
    header pilot count in `refine.cpp`; callee failures in `burst_stages.cpp` for sizes the function itself carves.
  - **Kernel variants:** `fft_kernel_pffft.cpp` 28-29 (the name `pffft-scalar`); **not compiled in vext:** 14 NEON-only and scalar-selector
    sources (fft, rate_adapter, viterbi, blanker, idle), which need `build.py cross` / `cross-a64` (their tests run in the armhf / AArch64
    families of section 7, without counters).
  - **Left as gaps (another agent changed these files at the same time):** 12 error-path lines and 13 others in `demodulator.cpp` (382, 385,
    393, 421, 423, 475-477, 612-613, 647-648), 1 in `equalizer.cpp` (77).
  - **24 data-dependent corner cases** that need crafted signals: `blanker.cpp` 231-232 (forced split at 4096 samples: pulse trains at 9-90
    samples spacing switch the detector off as "occupied" before a hit chain gets long enough; no input found) and 371 (a group open at
    `finish()`), `search.cpp` 283-284, 298, 413-414 (candidate list overflow), `tracking.cpp` (degenerate fit, the exact +-pi unwrap, bin range),
    `power_edges.cpp` 79 (plateau), `idle_kernel_scalar.cpp` 54 (rounding clamp), `clock_grid.cpp` 199, 220, `idle_select_vext.cpp` 20.
- **22 new tests in six suites** (`cpp/src/{base,dsp,fec,frame,rx,tx}/edges.test.cpp`); each checks a value, an error code or an abort text:
  `BaseEdges` (`error()` on a value-less `ErrorOr<void>` aborts with its text), `DspEdges` (six `Fft` abort texts; `memory_bytes()`; **the
  150 kS/s adapter 566/375 with 128-sample I2S blocks**: block capacity 195, 566 outputs after 375 inputs, 1510 after 1000, block outputs sum to
  `output_length`, delay (16*566-1)/2/(150000*566) s), `FecEdges` (`SoftStatus` names and the abort for 7; Viterbi 0 / max+1 info bits;
  trace-buffer abort texts; an all-zero LLR vector), `FrameEdges` (`payload_layout(-1)`, `n_symbols(-1)`, mode 11, 7937 bytes, three
  `descramble` size errors), `RxEdges` (four `BurstQueue` abort texts and `take()` on empty, decimator texts, `ClockGridStatus` names,
  `PowerEdges` arguments, floor clamps -40.125 / -139.875 dB, `PilotTracker` arguments, blanker `ABOVE_CAPACITY` and **window edges** (pulses at
  the first sample, 3 samples before and 3000 after the 22 640-sample limiter boundary, 40 before the end; blocks of 128 / 1000 / 4097 give
  identical output), `HeaderDecoder` erased with trace, `ramp_magnitude` before a spectrum, `search_ranked` edge not a multiple of 4),
  `TxEdges` (builder capacity, `burst_length` and `render_burst` argument errors). Not tagged `slow`; they add about 10 s to the default run.
- **C.3 (missing parameter sweeps as `slow` tests): none added**: no reachable gap needed a parameter sweep (the blanker's forced split is a
  signal problem, not a parameter range). The `Matrix` / `MatrixSpan` bounds, the `BurstQueue` capacity limits and the rate adapter at
  192 / 150 / 200 kS/s were already tested; C added their abort texts and the 128-sample block counts.

## 4. Framework and build changes (one look)
- `assert_aborts` with the expected text (1.2); its selftest cases.
- Tag `timing` (1.3); the timing build family removed.
- `build.py coverage` (section 3); `build.py test` and the runner test use `--skip slow` (2.3).
- Registered tests: see section 7 for the counts per family against 0085 and the reason per suite.

## 5. Section D: the first two-modem IQ loop test
### 5.1 Architecture: what is tool code, what the `Modem` layer replaces
```
apps/filexfer NativeStation  <->  tnc RadioLink (aggregation, p-CSMA, radio ACK; unchanged)  <->  sim/iqloop IqEnv (Python, the medium)
  <->  cpp/tools/modem_server A (TX build + streaming RX chain of rx_chain.h)  <->  chip model A <-> sim/cmp.py channel <-> chip model B  <->  modem_server B
```
- **C++ (tool code only, nothing in `cpp/src`, no `Modem` layer):** the `a1_bench` RX chain (adapter -> blanker -> fused filter -> scan -> search
  -> demodulate, knobs `--scan-ms`, `--block`) is now `cpp/tools/rx_chain.h`, host-templated, used by `a1_bench` and the new
  `cpp/tools/modem_server.{h,cpp}`. The server speaks a framed protocol on stdin / stdout (`docs/cpp-port/modem-server-protocol.md`):
  `u32 type, u32 len, payload`, little endian, one reply per request (type | 0x80; 0xFF = error text); `TX_BURST` (header fields, mode / rate,
  core or device rate, user bytes -> complex64 IQ), `RX_FEED` (device-rate samples -> 112-byte event records: status, header fields, codeword
  bitmap, start / end at the core rate, `done_dev` = the stream position at which the result was known, SINR, CFO, SFO, user bytes),
  `STATUS`, `QUIT`. Options `--device-rate`, `--block`, `--scan-ms`, `--gate`, `--no-compact`. Deterministic, no clock: the stream position is
  the clock. **The `Modem` layer and its Python binding replace `modem_server` later**; the protocol is meant to stay small until then.
- **Deviations of the server from `a1_bench`** (Interpretation D-1): stream compaction (absolute indices kept, for long streams); non-success
  results are reported as events too; **a failed header's fields are zeroed** in the event (the chain leaves undefined values there, which made
  the replies non-deterministic).
- **TX at the device rate** goes through the tools' resampler proxy: the library has no TX rate adapter yet (Interpretation D-2).
- **Python:** `sim/iqloop/{server,timing,chip,medium,run}.py`. `IqEnv` replaces `ChannelEnv` as each station's `env`; the link layer runs
  unchanged. **Hooks (no behaviour change; `ChannelEnv` has none of them):** `radio_ack.run_exchange` calls `env.on_transmission(...)` and
  `env.ack_detect_s()` if present; `RadioMedium._exchange` passes `ready_fn=getattr(env, "ready_fn", None)`. 61 link-layer tests pass.
- **Suite `ModemServer` in `modem_tests`:** framing (`STATUS`, unknown type, broken `TX_BURST`, partial sample, `QUIT`), one burst through the
  loop with header fields and user bytes.
- **`a1_bench` unchanged after the move (F.2):** PC `--fast` before / after at the default and at scan 10 / block 1024: all 115 count and
  configuration fields identical, timing fields within the run-to-run spread. Because the timing code moved behind a host interface it was
  also checked on the Pi (`stagetimers_pi_0086/report.md`): 36 case-passes, every verdict PASS, every count identical, decode CPU mean +0.09 %
  (Placement as in 1.3, with the product neighbours on cores 0-2).

### 5.2 Harness checks (pass before any table; `tests/test_iqloop_0086.py`)
(i) pass-through: 100 kB byte-identical (SHA) at all 11 modes, AWGN 40 dB (`slow`, 43 s; a 20 kB check at modes 0, 5, 10 by default);
(ii) known answer: identity chip and channel, 11 modes x 3 rates plus an ACK burst in one stream, every header field and user byte equal, all
CRCs pass; the reported start lags by a constant 183 device samples (1.22 ms, filters and adapters), spread under 4; (iii) timing invariants on
ALPINE 25 dB with real timing and offsets (monotonic clock, causal chain from TX to ACK detection, events never backwards, each decoded burst
once); (iv) **ideal receiver = model to 1e-9 relative** (21.3907 = 21.3907 kbit/s at mode 0, 78.0097 at mode 10; with a loss-free decode and
the model's times any difference is a loss and would be a finding); (v) seeded repeat in the same and in fresh processes: identical.

### 5.3 The tables (`analysis/results/loop_0086/table.md`, `.json`; 24 + 12 rows, one seed, 60 s on the PC)
Assumptions (in the table header too): profile `pi4_batch_neon`; **sender time-out in stream time** (an ACK whose end lies before the time-out
in the sender's stream counts; `ack_rule` "stream"); RX filter delay **7 ms, the H3-era value of `hwprofile.py`, until HAT group 5 measures
it**; TX filter delay and chip turn-around 0 (unknown, parameters); 150 kS/s, I2S periods of 128 frames; per-station CFO +-2.5 kHz and SCO
+-25 ppm fixed per run; channel per attempt from `sim/cmp.py`; one exchange at a time, no third station, idle channel.
- **Table 1 (present receiver, scan 100 ms / 4096-sample blocks): every transfer arrives, but the goodput is 3 to 64 kbit/s below the exchange
  model; in AWGN, where the model is fair, 3 to 31 kbit/s.** Cause: data burst end -> ACK end in the sender's stream is 122-210 ms against
  time-outs of about 108-214 ms (chain wait 40-75 ms, decode, 2 x 7 ms filter delay, 39 ms ACK): 3-10 time-outs per transfer with their
  retries. For ALPINE / STRESS the model column has no fading (AWGN PER tables), so there it is an upper reference only.
- **Table 2 (scan 100 / 4096 against 10 / 1024): median +12.9 kbit/s (min -5.2, max +29.4)**, time-outs 5-9 -> 0 in every row, wait about
  41-61 -> 18-23 ms; the 0081 model gave +0.4 to +8.7 (it has no time-out / retry feedback). The two negative rows are fading rows with one
  seed. **Option C is an `a1_bench` constant and was not run. No default or preset changed.**

### 5.4 Findings of D (for the owner; no fix in this task)
1. **The goodput gap of table 1** (above): a receiver-timing effect that the model does not have. The scan-wait decisions come after the
   refactor (task file, "Not in this task").
2. **Model air time vs the real burst:** `airtime.burst_s` is up to 0.89 ms longer than the real C++ burst in every attempt; the ACK air time
   differs from `hw.ack_s` too (the model is slightly conservative).
3. **Header possibly counted twice in two models (open, for the owner):** `apps/filexfer/linkrate.frame_airtime_s` = `links.burst_airtime_s`
   (header included) + 90 ms, and if the 90 ms of ADR 0016 contains the 36.7 ms header it is counted twice; `hwprofile.exchange_time_s` does
   the same when given a burst with the header. Example 64-QAM 5/6, 1000 B: `run_exchange` 180.2 ms, `linkrate` 187.5 ms, `hwprofile` 217.0 ms;
   the ideal IQ loop matches `run_exchange`. Neither function was changed.
4. **The file engine draws its transfer id from an unseeded `random.Random`** (runs differed by up to 16 kbit/s between processes); the
   harness seeds `node.rng`, the engine is unchanged.
5. **Probe time-out 63 ms against probe round trips of 66-73 ms** at scan 10 with the 7 ms filter delays (an earlier harness version ended an
   ALPINE 22 dB run in "link lost"; not in the committed tables, where probes are 0). Worth checking with the burst-end trigger work.

### 5.5 Not done in D
The large sim-box run (`tools/loop_table.py --seeds 8 --sizes 10000,100000,1000000 --jobs 54`, the owner's call); a 192 kS/s row and the
`"host"` ACK rule are wired but not in the tables; a time-varying channel over a whole transfer (`sounder/channel_emu.py`) is not used (the
per-attempt `sim/cmp.py` draw is the first version).

## 6. Pi (item F.3)
`StageTimers` cost and `a1_bench` (1.3, 5.1); HAT group 3 in `analysis/results/hat_bringup_0084/report.md`. One thing at a time on the board,
fan fitted, temperature watched, a `Placement:` line on every number.

## 7. Verification (item F)
At `6ef5aaa` (base `cd1be1f` rebuilt for the counts). `modem_tests --skip slow`; p / f / s = passed / failed / skipped.

| build | family | `modem_tests` p / f / s | checks | `framework_selftest` | checks |
|---|---|---|---|---|---|
| ASan + UBSan vext | vext | 312 / 0 / 2 | 2 506 503 | 13 / 0 / 0 | 165 |
| ASan + UBSan scalar | scalar | 312 / 0 / 2 | 2 506 497 | 13 / 0 / 0 | 165 |
| release vext (`--isolate`) | vext | 302 / 0 / 12 | 2 506 455 | 12 / 0 / 1 | 164 |
| TSan vext | vext | 312 / 0 / 2 | 2 506 503 | 13 / 0 / 0 | 165 |
| armhf scalar (qemu) | scalar | 302 / 0 / 12 | 2 506 453 | 12 / 0 / 1 | 164 |
| armhf neon (qemu) | neon | 304 / 0 / 12 | 2 508 012 | 12 / 0 / 1 | 164 |
| AArch64 neon (qemu) | neon | 304 / 0 / 12 | 2 508 012 | 12 / 0 / 1 | 164 |

- 0 failed everywhere, 0 TSan warnings. Skipped: the 2 `slow` sweeps; in release and cross builds also the 10 `debug`-tagged abort tests.
- **Registered tests per family (p + f + s): vext 314, scalar 314, neon 316, each +38 against 0085 (276 / 276 / 278); equal within each
  family. The timing family (281) is gone (1.3).** The base rebuilt: 276 / 0 / 0, 2 384 119 checks, equal to the 0085 table.
- **Per suite (ASan vext, base against HEAD):** every suite whose test files did not change keeps its 0085 count exactly (FuncPointer, Fft,
  FftBank, SmallLinalg, Scrambler, BurstQueue, IdleGate, IdleKernel, IdleSearch, MatchedFilter, RunningMedian, Search, FecStages, JsonReader,
  TxStages, VectorReader, Vectors). 34 more suites with edited test files (the abort texts of A.2) keep their counts too. Changed counts:
  Demodulator 228 -> 1 408 (A.1 tests, A.3 tag), Equalizer 115 -> 154 (A.1), StageTiming 1 -> 42 (A.3: the five tests run in every build).
  New suites: BaseEdges 3, DspEdges 42, FecEdges 22, FrameEdges 13, TxEdges 18, RxEdges 114 946 (C), HeaderSweep 5 935, LayoutSweep 117
  (default sets, B), ModemServer 28 (D). Sum of the deltas +122 384 = 2 506 503 - 2 384 119.
- **Bit identity:** `tx_burst_hash` of the base and of HEAD: 597 lines, byte-identical. pytest vectors / hash / 144-exchange tests: 7 passed;
  `tests/test_cpp_module.py` whole: 9 passed (43.5 min). Differential checker after A.1 (`analysis/results/demod_port_0086/`): 3000 release cases
  (seed 75077, chunk 20) and 300 ASan + UBSan cases (seed 75078) PASS, every count identical to 0085.
- **Slow sets** (section 2): exhaustive layout sweep in release and ASan, 3000 hostile cases in release and ASan: 0 failures (before A.1); after
  A.1 the A.1 agent ran `HeaderSweep` and `LayoutSweep` (all tests incl. `slow`) in ASan and release: PASS.
- `tests/test_iqloop_0086.py`, `tests/test_hat_group3.py`: 14 passed (with `MODEM_SERVER` set to the release build).
- Full pytest of the repository: 2139 passed, 5 skipped, 11 deselected, 0 failed (54 min, release `modem_server` in `cpp/build`).

## 8. Interpretations (all, for one look)
- **A1-1** Existing `DemodStatus` values reused, no reason field: the result does not tell Q-d from `block > m_max_block`, nor Q-g from an
  untrainable equaliser (`rounds_not_decodable` now means "could not train its equaliser or its regressor positions leave the filtered range").
- **A1-2** Argument values stay errors: `eq_regressors` and `ClockGrid::finish` keep their `Error` for direct callers; the demodulator asks the
  predicate first, and the `DEMOD_TRY(eq_regressors...)` lines behind the checks cannot fire from `demodulate` any more.
- **A1-3** The payload-stage Q-g check uses only the first and last row: exact, because the positions are affine in the row with step > 0 and
  IEEE arithmetic is monotone; the clock-grid check uses the extreme rows at all 13 grid points.
- **A1-4** The first payload position outside makes the whole payload not decodable (Python raises), not one grid point infinite cost; the
  clock-grid pick is unchanged.
- **A1-5** The side fix of the pilot loop (1.1).
- **A1-6** The new `ClockGrid` test sits in `demodulator.test.cpp` ("Q-g, clock grid"), for file ownership while another agent added tests.
- **A1-7** `positions_inside()` before `begin()` returns false (a defined query, not a call-order error; no new abort site).
- **A2-1** The expected text is the message after `fatal: ` / `assertion failed: `, never `file:line`.
- **A2-2** The mutation check removed the five checks in one build, not one build per site (the tests are independent). Sites sharing one
  message cannot be told apart.
- **A2-3** A multi-line `assert_aborts` call reports the line where the call starts (`__builtin_LINE`); a stderr ending in a newline prints it
  inside the quotes (cosmetic).
- **A3-1** The tag `timing` skips nothing by default: all six tests run with the fake clock.
- **B-1** "Carve exactly as demodulate": the same slice formulas, cut from buffers of the default instance's region sizes; it also checks that
  every layout fits them.
- **B-2** The layout sweep runs the SINR re-encode in every case (the receiver runs it only when every CRC passes; the sizes are the same); the
  tracking half window uses rate `(length + mode) % 3` (the size checks do not depend on the rate).
- **B-3** Lengths 1..4 stop at `header_has_payload` in the receiver and are tested at function level only.
- **B-4** "Every length value the field can carry": refused for all of 8001..65535 at function level; through `demodulate` with sampled values
  (one branch, `PAYLOAD_BAD_FIELDS`); every length 5..8000 through the decoder slices.
- **B-5** For mode >= 11, rate 3 or length > 8000 the hostile transmitter renders a stand-in payload (mode % 11, rate 0, 300 bytes); the
  receiver stops before reading it.
- **B-6** Check counts include the tests' own `assert_no_error` calls while building bursts; the verdict per sweep is one `expect_equals` on the
  failure count plus at most 20-25 failure lines.
- **B-7** "`build.py test` runs the default set" read as `--skip slow` on every test action (2.3).
- **C-1** Coverage from a plain -O0 gcov build, not the ASan build.
- **C-2** `before` / `after` are both before A.1 (1.1).
- **C-3** "Propagation" is its own column; not every such line is proven to be an allocation failure.
- **C-4** "Default sets" = `--skip slow`; `before` includes the default sets of `HeaderSweep` and `LayoutSweep`.
- **C-5** The error-path column is a rule of thumb on the line text (names an error, abort or status).
- **D-1** The server's deviations from `a1_bench` (5.1).
- **D-2** TX at the device rate through the tools' resampler proxy.
- **D-3** Sender time-out in stream time; ACK detection beyond `run_exchange`'s slot is waited for.
- **D-4** CFO +-2.5 kHz and SCO +-25 ppm per station, so the difference between the stations stays within the +-5 kHz / +-50 ppm of CLAUDE.md.
- **D-5** Half duplex: a station's own TX interval is blanked in its RX stream, its own leakage is not modelled; noise is present during own TX.
- **D-6** Header-only bursts (ACK, probe) decode in the decode model's constant c0; the ACK build takes 0.8 ms.
- **D-7** A decode that completes after the sender's time-out is not handed to the link layer (no duplicate delivery); the time-out path is
  otherwise the model's.
- **D-8** A burst that would land before the already-fed stream position is shifted and counted as a "conflict" (0 in every row: the medium
  feeds block-aligned chunks).
- **D-9** Fixed-policy modes by Es/N0 band chosen by hand (QPSK 3/4, 16-QAM 3/4, 64-QAM 3/4), not tuned.

## 9. Questions for you
1. **A.1, A.2, A.3 (pending Matthias):** keep or veto each (0085 questions 9.4, 9.5, 9.7). A veto is reverted in the next task.
2. 0085 9.2: the sweeps of section 2 found nothing against reading B1. Agreed now, and should the `slow` sets run nightly (on the sim-box) or
   only before a release? **Answered 2026-12-08 (`reply-20261208.md`; the owner's decision): before every change of `rx/` or `frame/` and before a
   release, on the sim-box when long; the command of section 2.3 is in `cpp/README.md` and `docs/test-plan.md` (task 0089 A.6).**
3. Allocator fault injection for the 155 propagation lines (a `Buffer::create` that fails on the n-th call in test builds), or leave them
   uncovered with the reason? **Answered 2026-12-08: no fault injection; the lines stay uncovered with the reason recorded (allocation happens in
   `create()` only).**
4. `modem_server`'s protocol (`modem-server-protocol.md`): anything you want different before the `Modem` layer's binding takes its place?
   **Answered 2026-12-08: no changes; disposable tool code, kept working only (porting guide 8).**
5. A1-1: should a status carry a reason field when two causes share one name (Q-d vs `block > m_max_block`, Q-g vs untrainable)?
   **Answered 2026-12-08, done in task 0089 A.3** (no reason field, one status value per cause).
6. Still open from 0085: 9.1, 9.3, 9.6, 9.8.
