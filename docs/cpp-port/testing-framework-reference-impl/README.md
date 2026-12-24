# Test framework: reference implementation

From Matthias, 2026-11-27, updated 2026-12-05 (tags). This folder is a working implementation of the test framework
that `cpp-style-guide.md` version 3.1, section 9.3, specifies. It is a **reference**, not a ready-made part of `cpp/`. The style guide is still the
binding text. The porting agent may take these files as they are or write its own. Either way, it lists any deviation
from 9.3 in its review package.

| File | Content |
|---|---|
| `test_framework.h` | The whole interface: `TestLocation`, `TestFailure`, `Test` (with tags), `Tester`, `TestSuite`, every check, `run_tests`, `test_option`, `isolated` |
| `test_framework.cpp` | The registry, the process-wide current-test record, option parsing, the runner, `--isolate`, `assert_aborts` |
| `example/example_types.h` | Stand-ins for `String`, `Error`, `ErrorCode` (with its name function) and `ErrorOr`, plus a CRC-16 to test |
| `example/example.test.cpp` | Passing tests: every kind of check, all four hooks, a worker thread, `test_option`, `assert_aborts`, tags |
| `example/failing.test.cpp` | Tests that fail on purpose, to show the failure output; built as a separate program |
| `example/main.cpp` | `main`, which skips the tests tagged `debug` in builds without `MODULE_DEBUG` |

## Building the example
```sh
FLAGS="-std=c++17 -O1 -g -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Werror -fsanitize=address,undefined"
g++ $FLAGS -DMODULE_DEBUG test_framework.cpp example/main.cpp example/example.test.cpp -pthread -o example_tests
./example_tests                 # 12 passed
./example_tests --isolate --data-vectors=some/file.json
./example_tests --only slow     # 1 passed, 11 skipped
g++ $FLAGS test_framework.cpp example/main.cpp example/example.test.cpp -pthread -o example_release
./example_release               # SKIP Checks/abort is detected (tag debug); 11 passed, 1 skipped
g++ $FLAGS test_framework.cpp example/main.cpp example/failing.test.cpp -o failing_tests
./failing_tests --isolate       # 8 failed, exit code 1
```
Checked with GCC and Clang (Clang also with `-Wsign-conversion`), under AddressSanitizer and UBSan, with and without
`--isolate`. The test object files must be linked directly. If they come from a static archive, the runner finds
no tests and fails ("no tests ran"); this was reproduced.

Output of `./failing_tests --isolate`:
```
FAIL Failing/soft checks go on, then the hard one ends the test (3 checks)
    example/failing.test.cpp:20: first soft check: expected 1, actual 2
    example/failing.test.cpp:21: second soft check: expected 1, actual 1.1 (difference 0.1, tolerance 0.01)
    example/failing.test.cpp:22: the hard check: expected true, actual false
FAIL Failing/span mismatch (1 check)
    example/failing.test.cpp:27: filter output: 2 of 4 elements outside 0.001 (bound 0.001, worst 0.5); first at [1]: expected 2, actual 2.5
FAIL Failing/bits (1 check)
    example/failing.test.cpp:31: signed zero: 1 of 4 bytes differ; first at byte 3: expected 0x00, actual 0x80
FAIL Failing/unwrap an error (1 check)
    example/failing.test.cpp:34: crc16: expected a value, actual the error "crc16 of an empty input"
FAIL Failing/wrong error code (1 check)
    example/failing.test.cpp:37: crc16 of nothing: expected the error code OUT_OF_MEMORY, actual INVALID_ARGUMENT ("crc16 of an empty input")
FAIL Failing/unexpected exception (0 checks)
    example/failing.test.cpp:38: the test threw an exception: boom
FAIL Failing/abort that did not happen (1 check)
    example/failing.test.cpp:39: should abort: expected an abort, actual a normal return
FAIL Failing/an abort (needs --isolate) (0 checks)
    example/failing.test.cpp:40: ended by SIGABRT

0 passed, 8 failed, 0 skipped, 8 checks
```

## Tags
`it(...)` returns the new `Test`, and `Test::tag(name)` adds a tag and returns the test again, so tags chain:
```cpp
it("an index out of range aborts", [] { /* ... */ }).tag("debug");
it("ten thousand random bursts", [] { /* ... */ }).tag("slow").tag("long-run");
```
Most tests have no tags. A tag is a non-empty word without `/`, and it must not equal a suite name (both are an error
at start-up).
- **`--only TAG`** (repeatable) runs only the tests that have one of the given tags.
- **`--skip TAG`** leaves out the tests that have the tag; `--skip` still takes a suite or `Suite/test` as well.
- **`run_tests(argc, argv, {"debug"})`** skips the tagged tests in every run of that program, as if the command line
  said `--skip debug`. A build uses it for tests that compile but cannot work in it (see `example/main.cpp`).
- The filters combine: a test runs when `--suite` / `--test` select it (all tests when neither is given), it has one of
  the `--only` tags (when any is given), and neither `--skip` nor a skipped tag leaves it out.
- **Every registered test is counted:** passed + failed + skipped is the same in every build and every selection. A
  selected test that a tag leaves out gets a line `SKIP Suite/test (tag debug)`; tests outside the selection are only
  counted. `--list` shows the tags: `Checks/abort is detected [debug]`.
- The reference that `it(...)` returns stays valid while the suite exists (the tests are kept in a `std::deque`), but it
  is meant for the `.tag(...)` chain only.

## Connecting it to the project's types
The framework knows the project's error types only through three adapters in `test_framework.h`, in namespace
`test_framework::detail`:
- **`error_text(result)`** returns `result.error().message().chars()`. This uses `Error::message()` from style guide 4,
  which returns a `String` with `chars()`.
- **`describe_code(code)`** prints an `ErrorCode`. The default prints `#number`. The project defines
  `std::string describe_code(ErrorCode)` next to the generated name table, in the namespace of `ErrorCode`. The framework
  finds it by argument-dependent lookup and prints the name instead (shown in `example_types.h`).
- **`describe(value)`** prints values in failure messages. The default works for numbers and for anything with an
  `operator<<`. It prints 8-bit integers as numbers, `bool` as `true`/`false` and enums as `#number`. For its own types,
  a test utility header adds `std::string describe(const T&)` in the namespace of the type.

The `ErrorOr` checks need `is_error()`, `error()` (with `code()` and `message()`) and `release_value()`. The span checks
need `size()` and `operator[]` (`assert_bits_equal` also needs `data()`). So `Span`, `Buffer` and `std::vector` all work,
including a `Span` with a signed size type.

## Where this implementation interprets section 9.3
These are interpretations of 9.3 or small additions to it. Items 1 and 2 are part of 9.3 since version 3.1; the others
are details the porting agent decides for itself.

1. **`assert_aborts` works without `--isolate`.** It forks its own child for the body, discards the child's stderr and
   switches off core files. So an abort test needs no special mode (in 9.3 since version 3.1).
2. **`assert_no_error(message, result)`** is added, the hard counterpart of `expect_no_error`. It is meant for
   `ErrorOr<void>`, which has no value for `assert_ok` to unwrap (in 9.3 since version 3.1).
3. **What "relative" means** for `assert_/expect_near` and `..._spans_near`: a last-but-one parameter
   `Tolerance::ABSOLUTE` (the default) or `Tolerance::RELATIVE`. For a single value, RELATIVE scales the tolerance by
   `|expected|`. For a span, it scales the tolerance by the RMS of the expected elements. Span differences are
   `|actual - expected|`, so complex elements work too. A NaN never passes.
4. **Names on the command line must exist.** `--suite`, `--test`, `--only` and `--skip` with an unknown name are an
   error at start-up, like an unknown option. Without this, a typo would silently select nothing. `--help` is added.
5. **Suite hooks with `--isolate`.** `before` and `after` run in the runner process, so that the state `before` makes
   reaches the forked test processes. Only the test, with its `before_each` and `after_each`, runs in the child. So with
   `--isolate`, a crash in a *suite* hook still ends the run.
6. **Failures of `after`** are reported as their own line, `FAIL Suite (after)`, and counted as a failure. A failing
   `before` fails every selected test of its suite with "before failed: …", and `after` still runs.
7. **Exceptions other than `TestFailure`** that escape a test or a hook are recorded as failures, at the test's
   location.
8. **Order and names.** Suites run in static-initialisation order (the link order of the files), and tests within a
   suite in declaration order. Suite names are unique, like full names: two `TestSuite` objects with the same name are
   an error at start-up.
9. **Exit codes.** 0 when every selected test passed. 1 for a failure, a usage error or a run without tests. `--list`
   and `--help` return 0.
10. **`isolated()`** tells a test whether it runs under `--isolate`. The failing example uses it so that a test that
    aborts on purpose does not end a run without `--isolate`.
11. **Namespace `test_framework`**, apart from the library's `modem`. Test files write `using namespace test_framework;`.

## Limits worth knowing
- **Forking with threads still running.** `--isolate` and `assert_aborts` fork. A test that forks while its own worker
  threads still run (for example inside a running `BurstTransceiver`) copies only the calling thread. Join the threads
  first, or use a threadless step mode for abort tests.
- **Checks in a forked child.** In `assert_aborts`, the checks inside the body run in the child and are not counted.
  Only the `assert_aborts` itself counts.
- **Checks outside a test abort.** A check with no test running aborts with a message saying so. This happens for a
  check in a suite lambda (static initialisation), or in a worker thread that outlived its test.
- **`assert_*` stays in the test's thread.** Use `expect_*` in other threads and in library callbacks. The library is
  built with `-fno-exceptions`, so a `TestFailure` must not unwind through it.
