# cpp-spike: NanoPi feasibility spike (task 0035, prepared by task 0053 item 10)

Throwaway benchmark programs (plain C++17, no dynamic memory in the timed loops). Not production code; the real C++ port starts after the spike.
Pass / fail criteria: `docs/cpp-port/performance-budget.md` and `.json` (a changed number needs the owner).
No radio, no USB device, no network use on the board, no changes to the eMMC (boot from the separate SD card, `docs/cpp-port/nanopi-preparation.md`).

## What is in here

| Program | Measures |
|---|---|
| `bench_fft` | complex float FFT 256 / 1024 points: naive radix-2 against PFFFT (BSD-like licence, `third_party/pffft`, commit in `VERSION.txt`) |
| `bench_fir` | channel-select FIR 125 real taps on complex float (scalar, blocked/auto-vectorised, explicit NEON), 65-tap complex FIR |
| `bench_viterbi` | K=7 (133,171) 64 states, soft input: float and int16 metrics, steps/s (ADR 0017: about 133 k) |
| `bench_linalg` | complex 9x9 Cholesky + solve (double, float), complex MAC rate double against float |
| `bench_pipeline` | proxies built from the task 0034 operation counts: one second of idle search, a 7936 B 64-QAM 5/6 burst, the last codeword of a burst |
| `bench_vec_strict` / `bench_vec_fast` | float dot product and complex FIR without / with `-ffast-math`; `disasm_check.sh` counts q-register `vmla.f32` |
| `bench_cmul_strict` / `bench_cmul_limited` | `std::complex` multiply without / with `-fcx-limited-range` |
| `bench_eigen_plain` / `bench_eigen_eigen` | same equalizer-training kernel plain and with Eigen; `build.sh` records compile time and peak memory of both |
| `pyext/spikeext` | trivial CPython extension (item 5a below): `import` works, a loop with the GIL released gives the right sum |
| `spin` | busy loop that loads the other three cores for the "all cores busy" run |

## Steps for the owner

1. **Cross-compile on the PC with Docker** (about 2 minutes the first time, 30 s afterwards; the Eigen compile needs about 0.5 GB):
   ```
   docker build -t nanopi-spike-cross cpp-spike/
   docker run --rm -v "$PWD/cpp-spike:/work" -u "$(id -u):$(id -g)" nanopi-spike-cross ./build.sh cross
   ```
   Result: `cpp-spike/build/cross/bin/` (static armhf binaries, Cortex-A7 NEON-VFPv4 hard float), `build/cross/compile.txt`. Without Docker:
   `sudo apt install g++-arm-linux-gnueabihf libeigen3-dev` and `./build.sh cross` in `cpp-spike/`. Native build on the PC: `./build.sh native`
   (`./build.sh all` for both; needs only g++; Eigen is skipped if its headers are missing).
2. **Run on the board, over ssh** (the board is up, booted from the spike SD card, governor `performance`, `ssh user@nanopi` works):
   ```
   cd cpp-spike && ./run_board.sh --ssh user@nanopi
   ```
   It copies `bin/` and the scripts to `~/cpp-spike-run` on the board, runs everything and copies `results/results-<timestamp>.txt` back.
3. **Or by hand** (no ssh): copy `cpp-spike/build/cross/bin` (as `bin`), `run_board.sh`, `disasm_check.sh` and `build/cross/compile.txt`
   (as `cross-compile.txt`) to one folder on the board, then on the board: `./run_board.sh` (one command, one file
   `results/results-<host>-<date>.txt`). Copy that file back.
4. Optional, if the board has a compiler and Eigen (`sudo apt install build-essential libeigen3-dev`): `./build.sh native` on the board first
   gives the native compile time and memory (`/usr/bin/time` needed; the run script adds them to the results).
5. Check on the PC: `python3 cpp-spike/parse_results.py cpp-spike/results/results-....txt --markdown board-tables.md` prints the board record, the
   pass / fail table against the budget, the load table of task 0035 item 3, kernel, flag and compile-time tables.

Before step 2 or 3, `./run_board.sh --quick` is a check that everything runs (a few seconds; numbers not valid).

## CPython extension (task 0054 item 5a) and sysroot

`pyext/spikeext.cpp` (plain CPython C API, no pybind11): function `sum_mod32(n)` (sum of 0..n-1 mod 2^32, loop inside `Py_BEGIN_ALLOW_THREADS`), type `Counter` wrapping a C++ instance with a counter (`add`, `sum_mod32`, `value`), `ABI` string. `pyext/check.py` checks import, results (against Python integer arithmetic), the overflow error, and that a Python thread keeps running during the loop (GIL released).

* **Native (x86, local python3):** `./build.sh ext-native` (needs `python3-config` and the Python headers; builds `build/ext-native/spikeext.cpython-<ver>-<arch>.so` and runs `check.py`). Checked on the PC: Python 3.14.4, g++ 15.2.0, result `pyext ok`.
* **Cross (board):** the extension must be built against the board's own Python headers. Python version to match: the board's `python3 --version` (Armbian trixie image: expected 3.13.x; the `.so` is named `cpython-313`, so a different minor version does not import). One-time sysroot, on the PC with the board reachable (or by usb stick; board needs `sudo apt install python3-dev` first):
  ```
  mkdir -p cpp-spike/sysroot/usr/include cpp-spike/sysroot/usr/lib
  # on the board:  python3 --version ; ls /usr/include/python3.* /usr/include/arm-linux-gnueabihf/python3.*
  scp -r user@nanopi:/usr/include/python3.13 cpp-spike/sysroot/usr/include/
  scp -r user@nanopi:/usr/include/arm-linux-gnueabihf cpp-spike/sysroot/usr/include/     # holds python3.13/pyconfig.h
  scp -r user@nanopi:/usr/lib/arm-linux-gnueabihf/libpython3.13* cpp-spike/sysroot/usr/lib/   # optional, see below
  ```
  (replace 3.13 by the board's version). `cpp-spike/sysroot/` is git-ignored. The extension is not linked against libpython (Debian extension modules take the symbols from the importing `python3`); the library files are only kept for completeness and a later link check. Libstdc++ and libgcc are linked statically.
  Then, in the Docker image (the sysroot sits inside the mounted folder):
  ```
  docker run --rm -v "$PWD/cpp-spike:/work" -u "$(id -u):$(id -g)" nanopi-spike-cross ./build.sh ext-cross
  ```
  Without the sysroot the step stops with exit code 3 and "sysroot missing: copy the board's python3-dev files to cpp-spike/sysroot, see cpp-spike/README.md". `./build.sh full` runs native, cross and both extension builds.
* **On the board:** `run_board.sh` runs `python3 pyext/check.py pyext` if `build/ext-cross/spikeext*.so` exists (over ssh it is copied; by hand copy the `.so` and `pyext/check.py` to a `pyext/` folder next to the script) and records `#info pyext_check: PASS ...` or `FAIL ...` and `#info pyext_python`. The check passes when `import` works and all loop results are right.
* Layout test (done here, not the board's files): the Docker image installed Debian trixie `libpython3.13-dev:armhf` into a scratch sysroot and the cross build produced an ARM EABI5 hard-float `spikeext.cpython-313-arm-linux-gnueabihf.so` (VFPv4, only `libc.so.6` needed). It has not been imported on the board.

## Compiler and flags (task 0054 item 5c)

| Build | Compiler (`--version`) | Flags |
|---|---|---|
| native on the PC (`./build.sh native`) | g++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0 | C++: `-std=c++17 -O3 -Wall -Wextra -Isrc` (no `-march`); PFFFT C: `gcc -O3 -w`; variants add `-ffast-math` or `-fcx-limited-range`; Eigen variant adds `-DUSE_EIGEN -DEIGEN_RUNTIME_NO_MALLOC -isystem <eigen3>` (skipped on the PC: no `/usr/include/eigen3`) |
| native in the Docker image (checked, x86) | g++ (Debian 14.2.0-19) 14.2.0 | same as above, Eigen built with the image's `libeigen3-dev` |
| cross, Docker image (`./build.sh cross`) | arm-linux-gnueabihf-g++ (Debian 14.2.0-19) 14.2.0 | `-mcpu=cortex-a7 -mfpu=neon-vfpv4 -mfloat-abi=hard -static` plus the C++ flags above |
| extension native | g++ 15.2.0 (PC) | `-std=c++17 -O2 -Wall -Wextra -fPIC -shared -fvisibility=hidden -Wno-missing-field-initializers -static-libstdc++ -static-libgcc` + `python3-config --includes` |
| extension cross | arm-linux-gnueabihf-g++ 14.2.0 | the same plus `-mcpu=cortex-a7 -mfpu=neon-vfpv4 -mfloat-abi=hard -I sysroot/usr/include/python3.X -I sysroot/usr/include` |

`build.sh` prints the compiler line and flags at the start of every build; no `-DNDEBUG` (Eigen assertions stay on in the Eigen variant, like the rest of the spike).

## Allocation check in tests (task 0054 item 5b)

The only Eigen user in the spike is `bench_eigen_eigen`. Its build adds `-DEIGEN_RUNTIME_NO_MALLOC`, and `src/bench_eigen.cpp` calls `Eigen::internal::set_is_malloc_allowed(false)` around every call of the kernel in the timed section (and `true` afterwards), so an accidental Eigen heap allocation aborts the run with an assertion. Test code only; production code is governed by the style guide's call-graph rule, not by this flag. Checked: the Eigen variant runs through in the Docker image (Eigen from `libeigen3-dev`; fixed-size matrices do not allocate). The PC has no Eigen headers, so the PC build skips it. For later C++ tests that use Eigen: add the same flag and the same call around the processing section.

## Expected duration

Setup about 15 minutes (Docker build, copying). Run on the board: about 10-20 minutes (estimate; the x86 PC needs 25 s with a 15 s busy phase; the A7
is 10-30 x slower and the busy phase lasts 40 s by default, `--busy-s`). Keep the board powered and cooled; the run records temperature and
frequency before, in between and after. The other cores are idle for the single-core runs (benchmarks are pinned to core 0 with `taskset`).

## What to send back

The one results file `results-*.txt` (a few kB) and, if you ran it, the output of the parser. Nothing else. Please also note the image name and
whether the governor was `performance` (the file records the governor and the frequency actually used).

## Known limits

* Observation (not changed here): the cross build of PFFFT prints "building float with simd disabled !" (scalar PFFFT path), although the README below says NEON; check the PFFFT NEON macro before reading the FFT numbers.

* The benchmarks are proxies of the receiver's work, not the receiver; NEON is explicit only in the 125-tap FIR (others rely on the compiler).
  An explicit NEON Viterbi is "if time" in task 0035 and not included.
* The binaries are static, so glibc of the board does not matter. PFFFT builds with its NEON path on armhf (`-mfpu=neon`).
* No QEMU run was possible here (the owner's note: binfmt did not work); the ARM binaries are built, not run, on the PC.

* Stage-B file tools (task 0075 item 4): `src/i2s_rec.cpp` and `src/i2s_play.cpp` (I2S frame files, `docs/hardware/i2s-file-format.md`; file and pipe devices need no ALSA, tested on the PC and under qemu-arm; the ALSA path is compiled in when the headers exist and has not been run on the board).
