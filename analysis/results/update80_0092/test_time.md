# Test time, task 0092 part T (candidates 1, 3, 4 and xdist on the sim-box)

## 1. The change
`tests/test_cpp_module.py`: a session fixture `asan_build` runs `cpp/build.py test --simd S --build-dir <tmp>` once per simd. `test_cpp_unit_tests_under_sanitizers[vext|scalar]` asserts on its (code, output) exactly as before; `test_test_framework_runner` uses the binaries of the vext build instead of building `native-asan-vext` again (it asserts that every program was linked: "programs in" in the build output, `modem_tests` and `framework_failing` exist). Its own build was `build.py build` into a tmp dir: the same `config()` (`act in ("test", "build")`), so the same flags. `cpp/build.py` is unchanged.
Side effects: run alone, the runner test now also runs the vext unit tests (about +7 min) because the fixture is the `test` action; the vext build no longer goes to `cpp/build` (the tests build below the pytest base temp). The 900 s build timeout of the runner is gone (the fixture has the 600 s of the sanitizer test, build plus unit tests, 430 s measured).

## 2. Time (the three tests alone, same PC, run alone, `--basetemp` below `~/.cache`)
The PC is shared with other agents; load is stated, CPU time is the load-independent figure.
| | wall | CPU (user+sys of the tree) | mean / max load1 during the run |
|---|---:|---:|---:|
| before (worktree at HEAD, `time_before2`) | 2363 s | 2096 s | 1.70 / 7.5 |
| after (main tree) | 2228 s | 1881 s | 1.31 / 3.8 |
| saving | 135 s | 215 s | |
Per test (wall): runner 1438 -> 1297 s; sanitizers[scalar] 491 -> 499 s; sanitizers[vext] 434 -> 432 s (these two are unchanged, as expected; the runner test lost its own ASan build). A first "before" run (2907 s, load 5-6) had to be discarded: `[scalar]` hit its 600 s timeout under load (an existing sensitivity of that test, not changed here).
Full suite: before 4065 s profiled in 0091 (3796 s in the last full run). Estimate after: minus about 135 s wall (215 s CPU) = about 3660 s (3930 s of the 4065 s profile). Only one of the three candidates saves anything: the shared build is one ASan compile of vext, the scalar build is needed by one test only, so candidates 3 and 4 gain nothing by themselves (the three tests keep their runs). Left alone as agreed: candidates 2 and 5-9 (NEON qemu, hat_0089, doppler, v3b, viterbi, set-ups). Per changed file: `tests/test_cpp_module.py` 3 tests 2363 -> 2228 s.

## 3. Quality evidence
(a) Collection: `pytest --collect-only -q` before / after: nothing removed or renamed; added only `test_stamp_records_the_host` (mine) and three tests that other agents committed or added meanwhile (`test_hat_0090::test_loop_mode_one_start_snapshots_and_xruns`, two in `test_hat_txcal.py`); 17 deselected both times (the existing `slow` marker, `pytest.ini`). The three tests: 3 passed before and after. Diff of the test file:
```diff
diff --git a/tests/test_cpp_module.py b/tests/test_cpp_module.py
index a792563..18e219a 100644
--- a/tests/test_cpp_module.py
+++ b/tests/test_cpp_module.py
@@ -38,10 +38,26 @@ def _run(*args, timeout=600):
     return r.returncode, r.stdout + r.stderr
 
 
+@pytest.fixture(scope="session")
+def asan_build(tmp_path_factory):
+    """Task 0092 T (candidates 1, 3, 4): one ASan + UBSan build and test run of `cpp/build.py test --simd S` per simd and session, in its own
+    directory below the pytest base temp. test_cpp_unit_tests_under_sanitizers[S] asserts on its (code, output); test_test_framework_runner takes the
+    binaries of the vext build instead of compiling the identical configuration (native-asan-vext) a second time. Returns get(simd) -> (code, output, bin dir)."""
+    done = {}
+
+    def get(simd):
+        if simd not in done:
+            build = tmp_path_factory.mktemp(f"asan_{simd}") / "build"
+            code, out = _run("test", "--simd", simd, "--build-dir", str(build))
+            done[simd] = (code, out, build / f"native-asan-{simd}" / "bin")
+        return done[simd]
+    return get
+
+
 @pytest.mark.skipif(not _have_compiler(), reason="no C++ compiler (g++ or $CXX): the C++ tests of cpp/ are not run")
 @pytest.mark.parametrize("simd", ["vext", "scalar"])
-def test_cpp_unit_tests_under_sanitizers(simd):
-    code, out = _run("test", "--simd", simd)
+def test_cpp_unit_tests_under_sanitizers(simd, asan_build):
+    code, out, _ = asan_build(simd)
     assert code == 0, out[-4000:]
     assert f"MODEM_SIMD={simd}: " in out and ", 0 failed" in out
     assert f"production kernel: {simd}" in out
@@ -95,15 +111,14 @@ def test_cpp_rx_vectors_are_current():
 
 
 @pytest.mark.skipif(not _have_compiler(), reason="no C++ compiler (g++ or $CXX): the C++ tests of cpp/ are not run")
-def test_test_framework_runner(tmp_path):
+def test_test_framework_runner(asan_build):
     """Task 0081 items B5/B6 (cpp-style-guide.md 9.3): the framework's own failing example reports 11 failed with exit code 1 under --isolate,
     a program without tests fails ("no tests ran"), the framework program of the migrated tests passes with and without --isolate, and an
     unknown --suite is an error at start-up."""
-    build = tmp_path / "build"
-    r = subprocess.run([sys.executable, str(BUILD), "build", "--simd", "vext", "--jobs", "4", "--build-dir", str(build)], cwd=REPO, capture_output=True,
-                       text=True, timeout=900)
-    assert r.returncode == 0, (r.stdout + r.stderr)[-4000:]
-    b = build / "native-asan-vext" / "bin"
+    # task 0092 T: the build is the shared ASan + UBSan build of test_cpp_unit_tests_under_sanitizers[vext] (the same configuration, native-asan-vext);
+    # it must have compiled and linked every program (a failing unit test of that build is reported by that test, not here)
+    _, build_out, b = asan_build("vext")
+    assert "programs in " in build_out and (b / "modem_tests").exists() and (b / "framework_failing").exists(), build_out[-4000:]
     # 900 s: the whole ASan modem_tests --skip slow takes 307 s at the end of task 0086 and 327 s after task 0087 on the PC (task 0087 E), above the former 300 s
     run = lambda *args: subprocess.run([str(a) for a in args], cwd=REPO, capture_output=True, text=True, timeout=900)
     f = run(b / "framework_failing", "--isolate")
```
(b) Planted faults, in a scratch git worktree (not in the main tree; removed), a suite `Plant` in `cpp/src/base/plant.test.cpp` selected by the env variable PLANT, run through the shared-build tests:
| plant | `[vext]` | `[scalar]` | evidence |
|---|---|---|---|
| use after free (`PLANT=uaf`) | FAILED | FAILED | `AddressSanitizer: heap-use-after-free plant.test.cpp:13` |
| out-of-bounds read (`oob`) | FAILED | FAILED | `AddressSanitizer: heap-buffer-overflow plant.test.cpp:21` |
| signed overflow (`ovf`) | FAILED | FAILED | `runtime error: signed integer overflow: 2147483647 + 1` |
| framework runner: one failing example removed from `failing.test.cpp` (10 instead of 11 failed) | `[vext]` passed, runner FAILED | | `assert ... "0 passed, 11 failed" in ...` with `0 passed, 10 failed` in the output |
Logs: scratch only (`plant_*.log`); without PLANT all pass (the "before" and "after" runs include no plant).
(c) Flags: `cpp/build.py` unchanged; the plan printed by its own `config()` / `plan()` before and after is byte-identical (diff empty). Both ASan configurations, for scalar and vext (REPO = repository path):
```
scalar: target=native-asan cxxflags: -std=c++17 -Wall -Wextra -Wpedantic -Wshadow -Werror -fno-exceptions -fno-rtti -IREPO/cpp/src -IREPO/cpp/generated -IREPO/cpp/tests -IREPO/cpp/third_party/pffft -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer -DMODULE_DEBUG -DMODEM_SIMD_ID=0
  ldflags: -fsanitize=address,undefined
  pffft: -std=gnu11 -w -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer -DMODULE_DEBUG -DPFFFT_SIMD_DISABLE -IREPO/cpp/third_party/pffft
vext: target=native-asan cxxflags: -std=c++17 -Wall -Wextra -Wpedantic -Wshadow -Werror -fno-exceptions -fno-rtti -IREPO/cpp/src -IREPO/cpp/generated -IREPO/cpp/tests -IREPO/cpp/third_party/pffft -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer -DMODULE_DEBUG -DMODEM_SIMD_ID=1 -DMODEM_HAVE_VEXT
  ldflags: -fsanitize=address,undefined
  pffft: -std=gnu11 -w -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer -DMODULE_DEBUG -IREPO/cpp/third_party/pffft
```
The runner test used the `build` action of the same `config()` (the `test` action differs only in running the programs).
(d) `git diff tests/ | grep -i 'slow|deselect|skip|trials|n_cases'` on the added / removed lines: no hit. No marker for selection, no trial counts, timeouts of the sanitizer and runner runs unchanged (the runner's 900 s build timeout is replaced as described in section 1).

## 4. xdist on the sim-box (`/work/venv-xdist`, pytest 9.2, xdist 3.9; nothing outside `/work`)
- `tests/conftest.py`: marker `xdist_group` registered, attached to the C++ build tests (groups `cpp_asan`: the two sanitizer tests and the runner, which share the session fixture; `cpp_cross`; `spike_build`; `cpp_release`) through `pytest_collection_modifyitems`; it changes neither selection nor order (the collection diff above was made with it in place). Run with `--dist loadgroup`. Shared files checked: `cpp/build*`, `cpp-spike/build`, the docker image, `/tmp/viterbi_wrap_0068_build`.
- Command: `sim-start NAME env MODEM_JOBS=1 /work/venv-xdist/bin/python -m pytest -q -n 54 --dist loadgroup ...` (MODEM_JOBS=1: no nested pools). One job at a time (the box was free).
- Result: 2484 tests: xdist 21 min (1261 s; 1267 s in the first run) against 38 min 45 s (2325 s) serial on the box; speed-up 1.8, bounded by the C++ group (the runner test, serial by design).
- Result set: serial and xdist run 2 have the same 2484 ids and the same outcomes (passed 2419 / 2418, skipped 8, failed 32 / 33, errors 25 / 25) with one exception: `test_find_existing::test_fast` (a 2 s time budget) passes serially and fails under 54 workers (load). `box_serial.xml`, `box_xdist.xml`, `box_xdist2.xml` here. Run 1 differed also in `test_i2s_duplex` (2 tests): the stale PC-built `cpp-spike` binary (glibc 2.38) was on the box before the first run; later runs found the box-built one (state of the tree, not parallelism).
- The box is not an acceptance gate: no docker (the NEON qemu test and the cross tests skip), Debian glibc 2.36 (binaries built on the PC do not start: `modem_server`, `i2s_duplex`; 25 errors / most failures), NumPy 1.26 (two hash tests), `/tmp` mapping of the viterbi wrap test, and a few tree-content tests. The same 32 / 25 / 8 appear in the serial run on the box. The C++ unit tests under ASan / UBSan do run there (compiler g++ 12).
- Stamp: `tools/test_stamp.py` now records `host` (`socket.gethostname()`) and `check` prints "on host X" (older stamps without the field still work); test `test_stamp_records_the_host`; `tools/sync-report.sh` unchanged. No stamp was written on the box.
- Procedure: appendix in `docs/sim-box-procedure.md`. Note: `sim-sync-down . analysis/results/update80_0092` brought the box's whole `analysis/results` content of that folder (`checker_*` folders of another job) into the tree: untracked, not committed by me.
