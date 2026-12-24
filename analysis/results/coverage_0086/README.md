# Coverage of cpp/src, task 0086 C

Command (PC, `--jobs 2`; about 7 minutes: build 1 minute, tests 5 minutes at -O0):

    python3 tools/cpp_coverage.py --label after --jobs 2          # build, run, write after.md / after.json
    python3 tools/cpp_coverage.py --label after --no-build         # only the report from the existing .gcda files
    python3 tools/cpp_coverage.py --reclassify before --label before   # regroup the uncovered lines of before.json after editing unreachable.json

`tools/cpp_coverage.py` calls `python3 cpp/build.py coverage` (action added to the build script: native -O0 `--coverage` vext build in `cpp/build-cov`,
`-DMODULE_DEBUG`, no sanitizer; only the library, the test code and `modem_tests` are built, and `modem_tests --skip slow` runs), then gcov (`-b -j`)
over every `.gcda`, merged per source line and branch (exception edges left out).

- The `slow`-tagged sweeps are not skipped by a MODULE_DEBUG program by default (only the tag `debug` is skipped in a release build): the coverage run passes `--skip slow`.
- `abort()` is wrapped at link time (`-Wl,--wrap=abort`, a generated shim in the build directory) so that the child of `assert_aborts` dumps its gcov counters before it dies; without it every line before an abort test's `fatal()` would count as not executed.
- Columns of the table: error paths = uncovered lines whose text names an error, abort or status (rule of thumb, not yet tested); other; propagation = `return Error{x.error()}` lines of a callee's error (an allocation failure of `Buffer::create`, no allocator fault injection exists; Matthias 2026-12-08: none is added, the lines stay uncovered with this reason); unreachable = listed with the reason in `unreachable.json`; kernel variant.
- NEON-only and scalar-selector sources are not compiled in a vext build and are listed under "Not compiled" (they need `build.py cross` / `cross-a64`).
- `before` = main at a22e0b4 plus the coverage action; `after` = plus the six `edges.test.cpp` suites.
- `rx/demodulator.*`, `rx/equalizer.*` (another agent changes them): gaps listed in the table only, not tested here.
