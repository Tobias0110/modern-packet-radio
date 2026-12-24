<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0082 (migration of the 42 remaining test programs and `run_vectors` to the test framework)
For Matthias (and the owner). Second of three refactor updates (70 here; 71 the remaining rules and new tests). **Tests only: no file of `cpp/src` other than a `*.test.cpp` changed; every result is bit-identical.** You have not answered the pilot questions of `review-package-0081.md` section 1 yet, so this update follows the pilot as it is; if you decide differently the change is mechanical (section 3).

## 1. What was done
* **42 programs -> suites** (171 test functions, about 1300 checks): one `TestSuite` per file (named after the file, `BurstQueue`), one `it` per old test function in the old order, the old comment lines above a function moved into its lambda. `modem_tests` is now every test of the project (217 tests; 211 in release builds, which have no `MODULE_DEBUG` tests).
* **`run_vectors` -> suite `Vectors`** (`cpp/tests/vectors.test.cpp`): one test per file of `cpp/tests/vectors/*.json`, found by a directory listing at run time (the repository root is the working directory, as before). You suggested `--data-vectors=...` (porting guide); the framework passes data options, but a fixed directory needs no build-script argument and the file list cannot get out of step with the build. Say if you prefer the option.
* **Deleted:** `cpp/tests/test.h` / `test.cpp` (the `CHECK` macros). The 10 vector checkers (`cpp/tests/*_vectors.cpp`) use `expect_*`; they stay in the test archive (no registration happens in them).
* **Differential:** every old program's check count equals the sum over its suite (all 43); the vector files give 28 more checks (two per file: parse, has a kind); a mutation spot check (CRC-32 final xor, convolutional encoder mask) is caught by 6 tests.

## 2. What needs your answer (open, the pilot's questions apply to all 42 programs)
1. **Descriptions of the tests are placeholders:** the old function name with the underscores replaced ("round trip and parseval"), not the sentences 9.3 asks for. Do you want all 171 rewritten as sentences, or only when a file is touched?
2. **Descriptions of the checks are the expression text** (`expect_equals("q.waiting()", 0, q.waiting())`), the same text the old macros printed. In many places a real description needs the intent; do you want that everywhere?
3. **Argument order:** the old `CHECK_EQ(a, b)` had no expected / actual; the converter takes `b` as expected, `a` as actual. Where the old call was the other way round a failure message names the two values in swapped roles.
4. **Mixed integer types** needed no casts: `values_equal` compares signed and unsigned correctly, so the 42 programs have no `static_cast` pairs (the pilot has a few). Is that the behaviour you want from the framework?
5. **Large local arrays and loops now sit in lambdas** (a test body is a lambda inside `it`): readability of 100-line lambdas. Alternative: named functions called from the `it` (the old shape).
6. **`assert_*` was not used** by the converter: every migrated check is `expect_*`; a later check that depends on an earlier one (`const Buffer b = must(...)`) still uses `must()` (aborts). Replacing `must()` by `assert_ok` is update 71.

## 3. The converter
`tools/migrate_cpp_tests.py` (parenthesis- and literal-aware; it only handles the shape "`void test_x() {...}` + `main()` with `RUN_TEST`"). Kept so that you can see exactly what changed; re-running it is pointless (the files are migrated), but a change of the conventions above can be made by adapting it and checking out the old files from `f7391c0`.

## 4. Claude Code's verification (2026-12-03, on the PC)
| build | `modem_tests` | checks | `framework_selftest` |
|---|---|---|---|
| native ASan + UBSan, `vext` | 217 passed, 0 failed | 2 152 672 | 10 passed |
| native ASan + UBSan, `scalar` | 217 passed, 0 failed | 2 152 666 | 10 passed |
| native release, `vext` | 211 passed, 0 failed | 2 152 659 | built |
| native TSan, `vext` | 217 passed, 0 failed, no TSan report | 2 152 672 | 10 passed, no report |
| armhf `neon`, qemu-arm | 213 passed, 0 failed (211 + the 2 NEON-only tests) | 2 153 475 | 10 passed |
| armhf `scalar`, qemu-arm | 211 passed, 0 failed | 2 152 657 | 10 passed |
| AArch64 `neon`, qemu-aarch64 | 213 passed, 0 failed | 2 153 475 | 10 passed |

Planning chat's figures (native debug `vext`: 217 tests, 2 152 672 checks; 211 release) reproduced exactly.
* **Check counts against the old programs (independent of the planning chat):** the 42 old CHECK programs and `run_vectors` of `f7391c0` (ASan `scalar` binaries) were run again and compared with the new `scalar` suites: all 42 suites equal their old program; every vector file has exactly 2 checks more (parse, has a kind). The planning chat's "45 100 old" for the vector files is the `vext` figure; with `scalar` it is 45 094 (`tracking.json` takes a tie path that depends on the kernel: 6 checks less), so the old total differs by build, not by the migration.
* **Line-by-line review of all 42 files and the 10 checkers** (old vs new, every `CHECK*` matched to its `expect_*` with a parenthesis-aware parser): nothing dropped, duplicated, moved or mis-split; guarded tests keep their `#ifdef` (`MODEM_HAVE_NEON` in blanker and idle_kernel, `MODULE_STAGE_TIMING` in demodulator); `puncture`, `interleaver`, `burst`, `pilots` now list their tests in the old `RUN_TEST` order (= the order that ran). **No check became weaker.** Stronger: `CHECK_EQ` cast both sides to `long long`; `tracking.test.cpp` compared `double` values that way (`loo[0]`, `margins().ramp` / `.global`, truncated before), now exact; they pass.
* **Fixed by Claude Code:** (1) `Vectors` listed `cpp/tests/vectors` with the throwing `directory_iterator` during static initialisation: a wrong working directory terminated `modem_tests` before `main` (also `--list`), an empty directory registered zero tests and passed (the old runner exited 1 with "no vector files given"). Now the listing uses the `error_code` overload and a missing or empty directory registers one failing test ("cannot list cpp/tests/vectors: ..."); checked from `/tmp`. (2) Stale comments ("called by run_vectors.cpp", "through CHECK", `must.h`) in the test helpers and three rx tests; `build.py` docstring.
* **Left as it is (library code, not touched in this task):** `cpp/src/fec/quantise.h:11` still names `cpp/tests/run_vectors.cpp` in a comment; for update 71.
* The `--data-vectors=...` of porting guide 8 is a hint, not a rule: registration happens at static initialisation, before the options are read, so one test per file needs the fixed directory (section 1).
* No Pi measurement: no library or tool code changed (task item B).

## 5. Deviations from the guides
None beyond sections 1-2.
