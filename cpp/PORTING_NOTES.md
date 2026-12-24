# Porting notes (the project's porting document, porting guide 1.1)

Kept by the porting agents: decisions and their reasons, library semantics reproduced, deviations and their validation, open
questions, the commit each task started from. `docs/cpp-port/porting-guide.md` itself is not copied here (it stays Matthias's
document; open question 1 below). Earlier inputs: `docs/cpp-port/porting-notes-inputs.md`.

## Tasks and start commits
* Task 0070 (skeleton, Viterbi; 2026-11-17): started from `15b2cd6`.
* Task 0081 (guides version 3, build script, errors, test framework; 2026-12-02): started from `ff8e9df` (the viewpoint of Matthias's reply of
  2026-11-26 is `main` of 2026-11-22; his answers apply from this task on). Interpretations: `docs/cpp-port/review-package-0081.md`.
* Task 0081 (2026-12-02): the SIMD option value `none` is renamed `scalar` (files `*_select_scalar.cpp`, build dirs `<target>-scalar`); result logs and reports before this task say `none`.
* Task 0093 (planning update 81, 2026-12-15): Matthias's package of 2026-12-12 taken up: guides style 3.7 / porting 3.5 and the design note `docs/cpp-port/design-note-receiver-ack-20261212.md` (the cut at the exchange, step 1 the receiver's ACK, section 9 the rename `Modem` -> `BurstTransceiver`, section 10 the documents to bring in line). Log: the class name `Modem` became `BurstTransceiver` in the living documents and code comments of 9.4 table A (the two files under `docs/cpp-port/testing-framework-reference-impl/` are Matthias's and stay); comments citing porting guide sections 7/8/9 now cite 8/9/10 where listed; the scan of what 3.7 / 3.5 change for the existing code is in `docs/cpp-port/review-package-0093.md` section B.

## Decisions
* **Task 0083 (guides 3.1, 2026-12-05):** framework 3.1 with tags (debug-only tests `.tag("debug")`, skipped by `main.cpp` without
  `MODULE_DEBUG`; `#ifdef` stays only around tests that do not compile elsewhere: NEON 2 tests, stage timing 5); every test file hand-passed
  (names, expected / actual, `assert_ok`, descriptions); `Error::reword(context)` as in style guide 4.2; the `TEST_` error group; the JSON
  reader `cpp/tests/json_reader.*` with its own suite. Interpretations: `docs/cpp-port/review-package-0083.md`.
* **Build (task 0081):** `cpp/build.py` (plain Python, style guide 9.1) replaced `build.sh`; it produced byte-identical objects and binaries for every
  target (build.sh's archive order followed the locale's glob collation; build.py sorts by bytes). The cross builds run the command list inside
  the docker images (no Python there). Operations scripts (`cpp/tools/*.sh`) stay bash and call build.py.
* **Errors (task 0081):** one generated `ErrorCode` list (`tools/cpp_error_codes.py`, 16 codes); `Error` = code + optional message, `reword` keeps
  the code; `ErrorOr` keeps value or error in one storage, every access must follow `is_error()` / `has_value()` (debug builds abort), a move
  takes the checked mark over. Not yet migrated tests and the tools unwrap with `must()` (`cpp/tests/must.h`) until update 70.
* **Test framework (task 0081):** Matthias's reference implementation taken unchanged into `cpp/test_framework/`; a test file that includes it
  is a suite of `modem_tests` (one program per build variant).
* **Test migration (task 0082, 2026-12-03):** every test file is a suite of `modem_tests` (the 42 CHECK programs converted by
  `tools/migrate_cpp_tests.py`, check counts per suite equal to the old programs); `run_vectors` is the suite `Vectors` (one test per
  `cpp/tests/vectors/*.json`, listed at static initialisation; a missing or empty directory registers one failing test). `test.h` is gone;
  `must()` stays for the tools and, until update 71, inside the tests.
* **Audit 5.3 option A** (owner 2026-11-17): NumPy digests stay as the guard of the Python stack; `taps.f64` compared with 1e-12
  (`tests/test_channel_filter.py`); the C++ tests compare against stored vectors only.
* **Audit 5.4 option B** (owner 2026-11-17): the scalar integer Viterbi kernel is normative for every vector; the float decoder is
  a plausibility check on the tie-free stage cases; E2E PER points accept the receiver.
* **Viterbi arithmetic:** int8 soft values (+-127; -128 also decodes bit-exactly), int16 **wrapping** metrics without normalisation,
  survivor from P1 iff the signed 16-bit difference c1 - c0 is > 0, start penalty 4096. Python model: `sim/viterbi_int.py` (porting
  guide 3, validated model of the deviation from the float decoder); wrapping proven and tested by task 0068
  (`analysis/results/viterbi_wrap_0068/report.md`: bound, 11 M codewords, 0 mismatches). Decisions do not depend on the start
  penalty above 3072 (6 steps x 2 x 256), so the model's -16384 and the port's 4096 give identical decisions and final metrics.
* **Decoder interface:** `ViterbiDecoder::create(max_info_bits)` allocates the scratch; `decode_codeword(soft, mode, out_bits)` takes
  the kept soft values after the deinterleaver, depunctures by mode, runs the production kernel, traces back from state 0 and
  writes K bits (one per byte, as `fec.viterbi` returns bits). No state is carried between calls (rule 1 of the answers page).
* **Puncturing table:** one place, `src/fec/puncture.h` (`puncture_pattern(mode)`, `coded_bits`, `depuncture_soft`), built from
  the generated `PUNCT_*` and `MODE_CODE_NUM/DEN`; item 2 adds the bit `puncture()` there.

## Traps (Python / NumPy semantics that matter)
* `np.resize` repeats the puncture pattern over the whole codeword including the tail: `coded_bits` counts the partial period.
* Viterbi tie rule: `sel = c1 > c0` (strict); with all-zero soft values every survivor comes from P0.
* `int16(uint16 x)` is implementation-defined before C++20: the scalar kernel tests `d != 0 && d < 0x8000` on the unsigned difference.
* GCC vector casts are bit casts; the wrapping adds are done on unsigned vectors (signed vector overflow would be undefined).

## Deviations from or interpretations of the guides (for the review)
Per task in `docs/cpp-port/review-package-NNNN.md`; task 0081 (guides version 3): `review-package-0081.md`.

## Open questions
1. Should this file start as a full copy of `porting-guide.md` (as guide 1.1 suggests) or stay a log next to it? (Matthias)
2. GCC vector extensions in the module at all (style guide 2.1 / 8; proposal 20261109 Q1): used for the default kernel by the owner's
   decision of 2026-11-17; Clang would need `__builtin_shufflevector`. (Matthias)
