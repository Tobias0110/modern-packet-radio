> **Draft received from the owner's colleague, dated 2026-10-18, stored unchanged below this banner (2026-10-29). Under review: see `review-20261029.md`.
> Do not implement from it yet. Known stale facts: section 10 (the interleaver is no longer NumPy's, ADR 0018), `BASE_SPS` (32, not 16), CFO hypotheses (9), target (NanoPi NEO Core / H3), receive chain (blanker, channel filter, ADR 0022/0023 missing).

# C++ port of the frame v1 modem: style guide and porting guidance

Status: agreed with the project owner on 2026-10-18 (decisions marked *proposal* are suggestions of this document that the owner has not
confirmed yet; follow them unless told otherwise). Audience: the coding agent that performs the port, and reviewers.

The Python prototype is fast enough for simulation and bench work but too slow for field tests on a single-board computer. This document
says what to port, how the C++ code must look, how memory is handled, which libraries replace NumPy/SciPy, and how equivalence with the
Python reference is proven. Read it completely before writing code, together with `docs/frame-v1.md`, ADR 0014 and ADR 0015.

---

## 1 Scope

### 1.1 What is ported
Only the computational modem: raw samples in, data bytes out (receive), and data bytes in, raw samples out (transmit), for **frame v1**.

| Python (reference) | C++ (`cpp/`) | Content |
|---|---|---|
| `sounder/coding.py` | `cpp/sounder/coding.{h,cpp}` | PRBS-9/15, CRC-16/CCITT-FALSE, CRC-32 (zlib), bit/byte conversion |
| `sounder/qam.py` | `cpp/sounder/qam.{h,cpp}` | Gray QAM map, corner amplitude (hard demap only for tests) |
| `sounder/pulse.py` (`rrc`, `rc_ramp`) | `cpp/sounder/pulse.{h,cpp}` | RRC taps, raised-cosine ramp |
| `sounder/frame_v1.py` | `cpp/sounder/frame_v1.{h,cpp}` | sequences, header v1, scrambler, codeword split, pilots, shaping, `build_burst` |
| `modem/fec.py` | `cpp/modem/fec.{h,cpp}` | K=7 code, puncturing, interleaver, soft demapper, Viterbi |
| NumPy `default_rng(seed).permutation` | `cpp/modem/numpy_random.{h,cpp}` | bit-exact PCG64 permutation (section 10) |
| `analysis/sync.py` (`to_baseband` only) | `cpp/analysis/sync.{h,cpp}` | DC removal, frequency shift, rational resampling |
| `analysis/rx_v1_sync.py` | `cpp/analysis/rx_v1_sync.{h,cpp}` | power edges, coherent preamble search, refinement |
| `analysis/rx_v1_eq.py` | `cpp/analysis/rx_v1_eq.{h,cpp}` | Lagrange sampling, ridge LS equalizer, pilot tracking |
| `analysis/rx_v1.py` (`receive` and helpers) | `cpp/analysis/rx_v1.{h,cpp}` | header and payload stages, sample clock, orchestration |
| NumPy/SciPy functions used above | `cpp/dsp/*.{h,cpp}` | replacements (section 9) |
| – | `cpp/core/*` | containers, errors, memory accounting, timing, checks (section 6) |
| – | `cpp/modem_api.{h,cpp}` | the `Modem` class (section 3) |
| – | `cpp/python/modem_native.cpp` | CPython extension module (section 13) |

The mirrored file names are deliberate: every C++ function can be traced to the Python function it replaces.

### 1.2 What is not ported
- All I/O: SDR devices (SoapySDR, LimeSDR, RTL-SDR, HackRF), files, SigMF metadata, command lines, the bench switch, listen-before-talk
  (`analysis/listen.py`), logging. These stay in Python (or elsewhere) and talk to the modem through the Python module.
- Frame v0, the channel-sounding analysis (`analysis/analyze.py`, `chanest.py`, `sinr.py`, `metrics.py`), the bench tools, the
  simulations in `sim/`, `synth_v1.py`.
- `frame_v1.test_payload` (SHAKE-128) and the bit-error count against it: computed in Python from the payload bytes the modem returns.
- Burst scheduling (gaps between bursts, `packet_blocks_v1`), `V1Config`, `v1_params`.

### 1.3 The Python code is the specification
- Port the **algorithmic steps** one to one. Do not "improve" algorithms, thresholds, search grids or estimators during the port. Ideas for
  improvements go into `cpp/PORTING_NOTES.md` and are discussed with the owner afterwards.
- Allowed: replacing a computation by a mathematically identical one that is cheaper or does not allocate (examples in section 8.3).
- Required equivalence (owner's rule): **TX symbols and RX decoded bits must be the same.** The arithmetic follows the same steps, so the
  outputs agree up to floating-point rounding. Exact equality of floating-point values with NumPy is *not* a goal; do not imitate Python
  number types.
- If the Python code changes later, the C++ code follows. Every C++ function carries a comment naming the Python function it ports
  (`// port of analysis/rx_v1_eq.py: train`).

---

## 2 Target platform and build

### 2.1 Target
- Banana Pi class single-board computer with an older Allwinner ARM CPU (owner: "like an Allwinner CPU from 2013"). Working assumption until
  checked on the board: **Allwinner A20, dual Cortex-A7, 32-bit ARMv7-A, NEON + VFPv4, about 1 GB RAM**. First action of the coding agent
  on the board: `cat /proc/cpuinfo`, `uname -m`, `gcc --version`, and record the result in `cpp/PORTING_NOTES.md`. If it is a 64-bit ARMv8
  (`aarch64`) part, adjust the compiler flags; nothing else in this guide changes.
- Consequences of ARMv7 (design for them from the start):
  - NEON vectorises **float only**. Double arithmetic runs on the scalar VFP unit: keep double to the places listed in section 8.1.
  - There is **no `unsigned __int128`** on 32-bit GCC: the PCG64 generator (section 10) needs a portable 64×64→128 multiply.
  - `size_t` and pointers are 32 bit.
  - The cores are slow (about 1 GHz, in-order): expect 10-20 times less speed than a desktop core.
- The code must also build and pass all tests on an x86-64 Linux development machine (scalar fallback for every NEON intrinsic).

### 2.2 Build
- C++17 (GCC as shipped with the board's distribution). A newer standard only if a concrete need arises; record it in `PORTING_NOTES.md`.
- No build system beyond a single `cpp/Makefile` (plus an optional `cpp/build.sh` wrapper). Targets: `debug`, `release`, `test`,
  `python`, `clean`. Build directly on the board; no cross-compiling setup is required.
- Flags:
  - common: `-std=c++17 -Wall -Wextra -Wshadow -Wdouble-promotion -fcx-limited-range`
    (`-Wdouble-promotion` catches accidental double arithmetic in float code; `-fcx-limited-range` makes `std::complex` multiplication a
    plain formula like NumPy's instead of a library call that handles infinities, which is several times slower).
  - debug: `-O0 -g -fsanitize=address,undefined -DMODEM_DEBUG -DEIGEN_RUNTIME_NO_MALLOC`
  - release ARMv7: `-O3 -DNDEBUG -mcpu=cortex-a7 -mfpu=neon-vfpv4 -mfloat-abi=hard`; release x86-64: `-O3 -DNDEBUG -march=native`
  - Exceptions and RTTI are not used (section 5); `-fno-exceptions -fno-rtti` may be added but are not required.
  - Never `-ffast-math`: the code relies on NaN/`isfinite` (metrics that are not available are NaN, as in Python).
- Third-party code is vendored under `cpp/third_party/` with its licence file: Eigen 3.4 (MPL-2.0, compile with `-DEIGEN_MPL2_ONLY`) and
  PFFFT (BSD-like FFTPACK licence). No GPL code (project rule until the licence is chosen). List both in `cpp/third_party/README.md`.

---

## 3 Architecture

### 3.1 Data flow
```
transmit:  TxRequest (header fields, payload bytes, mode, rate, level)
             -> frame_v1::encode_payload / fec::encode_block / insert_pilots / shape / ramps / scaling
             -> complex<float> samples at 226.4 kS/s (view into the modem's TX buffer)

receive:   complex<float> samples at the configured input rate and offset (any number of bursts)
             -> sync::to_baseband (DC removal, shift, resample to 226.4 kS/s)
             -> rx_v1_sync::detect (power edges, coherent search)  -> candidates
             -> per candidate: refine -> header_stage -> fec decode -> Header unpack (ambiguity cells on CRC failure)
             -> busy filter (burst overlap) -> per burst: payload_stage -> fec decode -> descramble -> CRC-32 -> SINR
             -> RxResult (bursts, header fields, payload bytes, metrics) (views into the modem's RX buffers)
```

### 3.2 The `Modem` class
One class represents the modem: configuration, all tables, all buffers, the statistics. It does no I/O.

```cpp
class Modem {
public:
    static ErrorOr<Modem> create(const ModemConfig& config);   // validates, computes capacities and tables, allocates everything
    Modem(Modem&& other);
    ~Modem();                                                  // buffers release themselves

    ErrorOr<TxView> transmit(const TxRequest& request);        // samples valid until the next transmit()
    ErrorOr<RxView> receive(Span<const std::complex<float>> samples);   // results valid until the next receive()
    const ModemStats& stats() const;
    void reset_stats();
    const ModemCapacities& capacities() const;
    const ModemConfig& config() const;

private:
    Modem(...);   // only moves the already created members into place (section 5.3)
    ModemConfig m_config;
    ModemCapacities m_capacities;
    ModemTables m_tables;     // RRC taps, PRBS periods, trellis, interleaver permutations, QAM tables, resampler filter, ...
    FftSetups m_fft;          // PFFFT setups and work buffers
    TxWork m_tx;              // TX buffers
    RxWork m_rx;              // RX buffers, scratch, result records
    ModemStats m_stats;
};
```
- **Reconfiguring = creating a new instance.** There is no `reconfigure()`; the old instance is destroyed and a new one created.
- Each member struct (`ModemTables`, `TxWork`, `RxWork`, `FftSetups`) has its own `static ErrorOr<X> create(const ModemConfig&, const
  ModemCapacities&)`; `Modem::create` calls them in order and moves the results into the private constructor.
- The processing stages are **free functions** in the namespaces of their Python modules (`fec::decode_blocks`, `rx_v1_eq::train_select`).
  They receive their inputs, outputs and scratch as `Span`s and never allocate. `Modem::transmit` and `Modem::receive` only orchestrate.

### 3.3 Configuration (`ModemConfig`)
Runtime configuration (owner: "yes to all"), each field with the Python default:

| Group | Field | Default (Python source) |
|---|---|---|
| capacity | `input_sample_rate` | 226400 (any rate; `sync.to_baseband`) |
| capacity | `input_offset_hz` | 0 (signal offset in the input, `sounder:nominal_offset_hz`) |
| capacity | `max_input_samples` | to be chosen by the caller (e.g. 2 s at the input rate) |
| capacity | `max_bursts_per_call` | e.g. 64 |
| capacity | `max_candidates_per_call` | e.g. 256 (power edges that get a coherent search) |
| capacity | `max_payload_bytes` | user bytes per burst, e.g. 2048 (header field allows 65531) |
| capacity | `enabled_payload_rates` | bit mask of rate indices 0/1/2 (28.3 / 14.15 / 7.08 k), all |
| detection | `cfo_hypotheses_hz` (≤ 8) | 0, +5000, -5000, +10000, -10000 (`HYPOTHESES`) |
| detection | `edge_ratio`, `edge_window_ms` | 1.15, 8.0 |
| detection | `coherent_threshold`, `accept_rho`, `search_symbols` | 0.3, 0.85, 60 |
| detection | `ambiguity_cells` (≤ 3) | 3 (`AMBIGUITY_CELLS`) |
| equalizer | `eq_columns_header`, `eq_columns_payload` (≤ 9) | 9, 9 (`NT_HDR`, `NT_PAY`) |
| equalizer | `tap_counts` (≤ 4 entries, odd, ≤ columns) | 1, 3, 5, 9 (`TAP_COUNTS`) |
| equalizer | `kappa`, `pilot_pass` | 4.0, true |
| tracking | `track_ms` | 10.0 |
| sample clock | `sfo_track`, `sfo_range_ppm`, `sfo_step_ppm`, `sfo_min_pilots` | true, 90, 15, 30 |
| windows | `pad_samples` | 700 (`PAD`) |

Protocol constants are **not** configurable and live as `constexpr` in the module headers: `FS = 226400`, `BASE_SPS = 16`,
`PAYLOAD_SPS = {8, 16, 32}`, preamble (Frank 8×8), training (Frank 6×6), `PILOT_SPACING = 16`, `HEADER_BYTES = 22`,
`MAX_CW_BYTES = 500`, `TRAIN_LEN = 36`, RRC alpha 0.2 and span 16, generator polynomials, puncture patterns, `INTERLEAVER_SEED = 12345`,
scrambler and CRC definitions, `MAX_EQ_COLUMNS = 9`, `MAX_TAP_COUNTS = 4`, `MAX_CFO_HYPOTHESES = 8`.

`Modem::create` validates every field and returns an error with a clear message for invalid values (e.g. "tap_counts: entries must be odd
and <= eq_columns_payload").

### 3.4 Capacities (`ModemCapacities`)
Computed once from the configuration by a documented, tested function `compute_capacities(config)`. All buffer sizes derive from it;
`Modem::capacities()` reports it (the Python side prints it). It contains at least:
- `max_framed_bytes = max_payload_bytes + 4` (CRC-32), `max_codewords = ceil(max_framed_bytes / 500)`.
- `max_data_symbols`: the maximum of `payload_layout(L, mode).n_data` over all 11 modes and all `L <= max_framed_bytes`. Compute it by
  iterating (cheap at construction); do not assume monotonicity.
- `max_payload_block_symbols = n + ceil(n / 15) + 1` for that `n` (pilot mask), `max_payload_sps` = largest enabled payload sps.
- `max_burst_samples` (TX buffer): the length `build_burst` returns for the worst case.
- `max_info_bits_per_codeword = 8 * min(500, max_framed_bytes)`, Viterbi steps `T = K + 6`, decision storage `T * 64` bits.
- `max_baseband_samples`: output length of `to_baseband` for `max_input_samples`.
- FFT sizes needed (256, 1024, and every power of two the pilot ramp estimator can request, see `rx_v1_eq._ramp`).
- `bytes_allocated` per buffer group (reported in the statistics).

Reference sizes (frame v1 at 226.4 kS/s; `build_burst` length = `4288 + (44 + payload block symbols) · sps`; complex float = 8 bytes;
QPSK 1/2 is the largest mode for a given payload):

| User payload | Mode / payload rate | Codewords | Burst duration | Burst samples (complex float) |
|---|---|---|---|---|
| 20 B | QPSK 1/2 @ 14.15 k | 1 | 37 ms | 66 KiB |
| 250 B | QPSK 1/2 @ 28.3 k | 1 | 97 ms | 172 KiB |
| 500 B | QPSK 1/2 @ 7.08 k | 2 | 635 ms | 1.1 MiB |
| 2048 B | QPSK 1/2 @ 7.08 k | 5 | 2.5 s | 4.3 MiB |
| 4096 B | QPSK 1/2 @ 7.08 k | 9 | 5.0 s | 8.6 MiB |

The receiver needs several buffers of this order (baseband input, matched-filter windows, regressor matrices), so the RX work memory is
a few times the largest burst plus `max_input_samples`. On a 1 GB board a `max_payload_bytes` of a few kB is unproblematic.

### 3.5 Results and statistics
`RxView` holds a `Span<const RxBurst>` and a `Span<const uint8_t>` with all payload bytes; each `RxBurst` refers to its bytes by offset and
length. `RxBurst` contains every per-burst value that `rx_v1.receive` puts into a record today, except `is_test` and `bit_errors`:
`start`, `start_f`, `t_s`, `cfo_hz`, `rho`, `edge` (metric), `hdr_ok`, `status` (enum: ok, header, truncated, too_long), all header fields
(`Header` struct), `sinr_hdr_train_db`, `sinr_hdr_db`, `sinr_pay_train_db`, `sinr_pay_pilot_db`, `sinr_pay_db`, `pay_ok` (tri-state:
none / false / true), `n_bits`, `sfo_ppm`, header and payload tap counts, and the **descrambled payload including the 4 CRC bytes even when
the CRC fails** (Python needs it for the bit-error count against `test_payload`). Unavailable values are NaN, as in Python.

`ModemStats` (owner: computation timings and internal state):
- Counters: `transmit_calls`, `bursts_built`, `receive_calls`, `input_samples`, `power_edges`, `candidates`, `candidates_dropped`
  (capacity), `refine_failures`, `header_attempts`, `headers_ok`, `bursts_reported`, `payloads_ok`, `payloads_failed`, `truncated`,
  `too_long`, `ambiguity_retries`.
- Timing per stage: `calls`, `total_ns`, `max_ns` for at least: `tx_encode`, `tx_shape`, `to_baseband`, `energy_steps`, `coherent_search`,
  `refine`, `header_stage`, `header_decode`, `sample_clock`, `payload_stage`, `payload_decode`, `payload_sinr`, `receive_total`,
  `transmit_total`. Time source: `clock_gettime(CLOCK_MONOTONIC)` in `cpp/core/timing.{h,cpp}`.
- Memory: `bytes_allocated_at_create`, `allocations_after_create` (must stay 0, section 4).

---

## 4 Memory model

Owner's rules: the modem allocates **once, at construction, with dynamic memory** sized from the configuration, and then treats every
buffer as a fixed array. Scratch and temporary buffers are also created once. No allocation happens in `transmit` or `receive`.

1. **All heap memory goes through `cpp/core/memory.{h,cpp}`** (`memory_allocate(bytes, alignment)`, `memory_free(ptr, alignment)`),
   implemented with C++ `new`/`delete` for raw memory (owner's preference over `malloc`/`free`):
   `::operator new(bytes, std::align_val_t(alignment), std::nothrow)` (C++17 aligned, returns `nullptr` instead of throwing) and the
   matching `::operator delete(ptr, std::align_val_t(alignment))`. The module counts allocations and live/peak bytes. Objects inside raw
   memory are created with placement new by the core containers only; the rest of the code never calls `new`/`delete` itself.
2. **Allocation guard:** `memory_forbid_allocations(true)` is set at the start of `transmit`/`receive` and cleared at the end; in debug builds
   an allocation while forbidden aborts with a message, in release it increments `allocations_after_create`. Tests assert the counter stays 0.
3. **Eigen:** debug builds define `EIGEN_RUNTIME_NO_MALLOC` and call `Eigen::internal::set_is_malloc_allowed(false)` together with the guard.
   Use Eigen only on `Eigen::Map` views over `Buffer` memory, or on fixed-size / fixed-maximum-size matrices
   (`Eigen::Matrix<std::complex<double>, Eigen::Dynamic, Eigen::Dynamic, 0, 9, 9>`), which live on the stack.
4. **PFFFT:** setups (`pffft_new_setup`) are created at construction for every size in `capacities`. Every call passes an explicit work
   buffer (never `NULL`, which would use a stack array). Buffers are 16-byte aligned (use 64 for everything to be safe).
5. **Scratch reuse:** stages use explicit scratch `Span`s that the orchestrating function hands down. Where two stages never live at the same
   time they may share one scratch buffer; document the sharing in `RxWork`/`TxWork` with a comment listing which stages use which region.
   Never keep pointers into scratch across stage boundaries.
6. **No other memory:** no VLAs, no `alloca`, no large stack arrays (keep stack objects below about 16 KiB; Eigen fixed matrices up to 9×9
   are fine), no static mutable buffers (the only global mutable state is the Python module's singleton slot).
7. **Capacity overruns at runtime are results, not crashes:** more power edges than `max_candidates_per_call` → keep the first ones in time,
   count `candidates_dropped`; a header announcing a payload above `max_payload_bytes` or a disabled rate → burst status `too_long`, header
   reported, payload skipped; input longer than `max_input_samples` → `receive` returns an error.

---

## 5 Language subset

### 5.1 Allowed
- Classes and structs with member functions, constructors and destructors; namespaces (one per ported Python module, plus `dsp`, `core`).
- `enum class` with an explicit underlying type (`enum class BurstStatus : uint8_t`).
- `constexpr` constants and simple `constexpr` functions; `static_assert`; references; `const` everywhere it applies.
- Templates **only for the core containers** of section 6 (`Buffer<T>`, `Span<T>`, `ErrorOr<T>`, `Optional<T>`, and the array-length
  parameter of `String::from_literal`). The one explicit specialisation is `ErrorOr<void>`. No SFINAE, variadic templates, type lists or
  heavy compile-time evaluation. `<type_traits>` only for `static_assert` checks inside the containers (e.g. `std::is_trivially_copyable`).
- `auto` to avoid repeating long type names (`auto result = func();`, `auto tables = ModemTables::create(config, caps);`, Eigen `Map`
  types), with two exceptions: never for the result of an Eigen arithmetic expression (it stores an unevaluated expression that refers to
  temporaries: wrong values or a crash), and never for numeric initialisers whose type matters (`auto x = 0.5;` is a double; on ARMv7 that
  is slow, see section 8.1).
- `std::complex<float>` and `std::complex<double>` as the complex types (also required by Eigen and layout-compatible with PFFFT's
  interleaved format and NumPy's `complex64`). Their operators are library operators and may be used.
- From the standard library only: `<cstdint>`, `<cstddef>`, `<cstring>`, `<cmath>`, `<complex>`, `<cstdio>`, `<cstdlib>`, `<cstdarg>`,
  `<ctime>`/`<time.h>`, `<climits>`, `<cfloat>`, `<new>` (placement new), `<utility>` (`std::move` only), `<type_traits>` (see above).
- C-style functions for anything that looks like I/O or text (`snprintf`, `fprintf(stderr, ...)`, `memcpy`, `memset`).
- Eigen and PFFFT as libraries (we use them; we do not copy their style).
- NEON intrinsics (`<arm_neon.h>`) in clearly separated hot-path functions, each with a scalar fallback selected by
  `#if defined(__ARM_NEON)`, and a test that compares both.

### 5.2 Not allowed
- Inheritance and virtual functions. Lambdas. Exceptions (`throw`, `try`) and RTTI (`dynamic_cast`, `typeid`).
- **Overloading operators ourselves**, including `operator[]`, `operator()`, `operator==` and arithmetic operators. Copy and move
  *assignment* operators are declared `= delete` in our classes (declaring them deleted is not overloading); objects are moved by
  constructors only. Use named functions: `span.at(i)`, `a.equals(b)`.
- STL containers, strings, algorithms, iostreams, smart pointers, `std::function`, `std::optional`, `std::variant`.
- `new`/`delete` outside `core/memory.cpp` and the core containers (placement new); `malloc`/`free` anywhere.
- Macros, except: include guards, `CHECK*` test macros, the `MODEM_DEBUG` / `MODEM_ASSERT` debug checks, and feature tests like `__ARM_NEON`.
- Recursion, `goto`, global mutable state (except the Python singleton slot), `-ffast-math`.
- Implicit narrowing that hides cost on ARM: double literals in float code (write `0.5f`), `std::sqrt(double)` on float values, `abs` instead
  of `std::abs`.

### 5.3 Constructors
Constructors are **simple data population sites**: they store arguments and move members into place. Anything that can fail or does work
(allocating memory, computing tables, validating) happens in a `static ErrorOr<T> create(...)` function, which then calls the constructor.
Classes that own memory are move-only: copy constructor `= delete`, copy/move assignment `= delete`, move constructor defined.

### 5.4 Naming and formatting
- Functions, methods, variables, members, namespaces, files: `snake_case`, taken from the Python names wherever a Python counterpart exists
  (`encode_block`, `train_select`, `coherent_search`; private Python helpers keep their name without the leading underscore and live in an
  anonymous namespace: `_ramp` → `ramp`).
- Types and classes: `PascalCase` (`Modem`, `ErrorOr`, `RxBurst`, `Header`). Constants: `UPPER_SNAKE` as in Python (`BASE_SPS`, `TRAIN_LEN`).
- Private members of classes: prefix `m_` (*proposal*); plain data structs have no prefix.
- Files: `name.h` / `name.cpp`, tests `name.test.cpp` next to them. `#pragma once` is not used; include guards `MODEM_<PATH>_H`.
- Four spaces, 120 columns (as the Python code). Every function has a one-line comment with the Python function it ports and anything that
  differs in form (not in math).
- Integer types from `<cstdint>` with explicit width: `int32_t` for indices and counts (signed, like Python, so differences and negative
  offsets are safe; all lengths fit: 13.6 M samples per minute at 226.4 kS/s), `int64_t` for products that can exceed 2^31, `uint8_t` for
  bits and bytes, `uint16_t`/`uint32_t` for protocol fields and CRCs, `uint64_t` for the random generator. `size_t` only at C library calls.
- Bits inside the modem are one `uint8_t` per bit (0/1), as in the Python code; bytes at the API boundary.

---

## 6 Core types (`cpp/core/`)

All core types are in namespace `core`, header-mostly, each with its own `name.test.cpp`.

### 6.1 `Buffer<T>` (owning, allocated once)
```cpp
template <typename T> class Buffer {       // T must be trivially copyable (float, double, complex, integers, POD structs)
public:
    static ErrorOr<Buffer<T>> create(int32_t count);   // zero-filled, 64-byte aligned, through core::memory
    Buffer();                                          // empty, no allocation
    Buffer(Buffer&& other);
    ~Buffer();
    T* data();                 const T* data() const;
    int32_t size() const;
    T& at(int32_t i);          const T& at(int32_t i) const;   // bounds check in MODEM_DEBUG builds
    Span<T> span();            Span<const T> const_span() const;
    Span<T> slice(int32_t start, int32_t count);               // checked in debug builds
    void fill_zero();
};
```
Never resized. Hot loops use the raw pointer from `data()` (allowed as a view) rather than `at()`.

### 6.2 `Span<T>` (non-owning view)
`{T* data; int32_t size;}` with `at()`, `slice()`, `data()`, `size()`, `is_empty()`. Used for every function parameter that takes an array.
`Span<const T>` for inputs. Spans never outlive the buffer they view.

### 6.3 `String` (immutable, reference counted, NUL-terminated)
Owner's design: a non-mutable string whose bytes live in a shared, reference-counted heap block, so copies share the text. The text is
always NUL-terminated so that it can be handed to C functions directly. Single-threaded: plain (non-atomic) reference count.

```cpp
struct StringBlock {
    uint32_t ref_count;
    uint32_t length;           // bytes without the NUL
    char bytes[];              // unsized array at the end: length bytes followed by a NUL
};                             // allocated as one piece: sizeof(StringBlock) + length + 1 bytes

class String {
public:
    String();                                                   // empty: points at a static "", no block
    static String from_chars(const char* chars, int32_t length); // copies into a new block; aborts on out-of-memory
    static String from_c_string(const char* c_string);
    static String format(const char* fmt, ...) __attribute__((format(printf, 1, 2)));   // vsnprintf into a new block
    template <uint32_t N> static String from_literal(const char (&text)[N]);         // no block, no allocation, length N - 1
    String(const String& other);                                // shares: ref_count + 1 (nothing for static text)
    String(String&& other);
    ~String();                                                  // ref_count - 1, frees the block at 0 (nothing for static text)
    int32_t length() const;
    bool is_empty() const;
    const char* chars() const;                                  // always NUL-terminated
    String substring(int32_t start, int32_t length) const;      // copies into a new block (keeps the NUL rule)
    bool equals(const String& other) const;

private:
    const char* m_chars;           // block->bytes, or the static text
    uint32_t m_length_and_static;  // bits 0-30: length; bit 31: 1 = static text without a block
};
```

**How `from_literal` works without a flag field.** A string literal cannot carry a hidden bit in its pointer: GCC places literals in
mergeable sections with 1-byte alignment, so a literal can start at an odd address and the low pointer bit is not free. (The block pointer
of an allocated string would have free low bits, but the literal is the case that needs marking.) The bit is therefore hidden in the
**length**: bit 31 of `m_length_and_static` (no string comes near 2 GB). Consequences:
- `chars()` needs no branch: `m_chars` always points at NUL-terminated text, either `block->bytes` or the literal.
- Only the copy constructor and the destructor test the bit. For an allocated string they find the block from the text pointer
  (`m_chars - offsetof(StringBlock, bytes)`) and change its reference count.
- `String` stays two words (8 bytes on ARMv7).
- `from_literal` takes a `const char (&)[N]`, so it accepts arrays only and gets the length at compile time. It must only be used with string
  literals or other arrays of static storage duration (a local `char` array would dangle); this is a review rule, the compiler cannot check it.

Notes:
- `char bytes[]` (a flexible array member) is standard C but a GCC/Clang extension in C++. It is accepted for this one struct; do not build
  with `-Wpedantic -Werror`.
- `format` uses C varargs, so a `String` cannot be passed for `%s` directly (class objects cannot go through `...`); pass `.chars()`. The
  `format` attribute makes GCC warn when that is forgotten.
- An out-of-memory condition inside `String` aborts with a fixed message (there is no way to report an error about the error).
- Fixed messages in `transmit`/`receive` use `from_literal`, so error paths there do not allocate and the allocation guard of section 4
  stays strict.

### 6.4 `Error` and `ErrorOr<T>`
Owner's design: a function returns either its value or an error. `ErrorOr<T>` is created **implicitly** from a `T` (success) or from an
`Error` (failure), so ordinary `return` statements work in both cases. The value lives in in-place storage, is constructed with placement
new only when there is one, and is destroyed only then. Accessing the part that is not there aborts.

```cpp
struct Error {                      // wraps the message; made explicitly at the place where the error is detected
    String message;                 // never empty
};

template <typename T> class [[nodiscard]] ErrorOr {
public:
    ErrorOr(T&& value);             // implicit: success, moves the value into the storage
    ErrorOr(const T& value);        // implicit: success, copies (numbers, spans, small structs)
    ErrorOr(Error&& error);         // implicit: failure (aborts on an empty message)
    ErrorOr(ErrorOr&& other);       // takes over value or error; other becomes EMPTY
    ErrorOr(const ErrorOr&) = delete;
    ~ErrorOr();                     // destroys T only in state HAS_VALUE

    bool is_error() const;          // marks the object as checked
    bool has_value() const;         // marks the object as checked
    const String& error() const;    // the message; aborts unless HAS_ERROR
    const T& value() const;         // aborts unless HAS_VALUE
    T release_value();              // aborts unless HAS_VALUE; moves the value out and destroys the storage; state = EMPTY

private:
    alignas(T) uint8_t m_storage[sizeof(T)];
    String m_error;
    uint8_t m_state;                // HAS_VALUE = 1, HAS_ERROR = 2, EMPTY = 3 (released or moved from)
#ifdef MODEM_DEBUG
    mutable bool m_checked;
#endif
};

template <> class [[nodiscard]] ErrorOr<void> {
public:
    ErrorOr();                      // implicit: success, so `return {};` works
    ErrorOr(Error&& error);         // implicit: failure
    ErrorOr(ErrorOr&& other);
    ErrorOr(const ErrorOr&) = delete;
    bool is_error() const;
    bool has_value() const;
    const String& error() const;
private:
    String m_error;
    uint8_t m_state;
#ifdef MODEM_DEBUG
    mutable bool m_checked;
#endif
};
```
`ErrorOr<T>` has no default constructor, so `return {};` is only valid for `ErrorOr<void>` and cannot accidentally mean "success with an
empty value". The explicit one-byte state marks "neither value nor error" (after `release_value()` or a move), and the abort messages say
exactly what went wrong ("value() on an ErrorOr holding the error: <message>", "value() after release_value()").

Usage:
```cpp
ErrorOr<ModemTables> ModemTables::create(const ModemConfig& config, const ModemCapacities& caps) {
    auto taps = Buffer<float>::create(caps.max_rrc_taps);
    if (taps.is_error())
        return Error{String::format("RRC taps: %s", taps.error().chars())};
    ...
    return ModemTables(taps.release_value(), ...);    // implicit success
}

ErrorOr<void> check_request(const TxRequest& request, const ModemCapacities& caps) {
    if (request.payload.size() > caps.max_payload_bytes)
        return Error{String::from_literal("payload longer than max_payload_bytes")};
    return {};
}

auto checked = check_request(request, m_capacities);
if (checked.is_error())
    return Error{checked.error()};                      // passes the message on: shares the block, no copy, no allocation
```

Enforcing "may not be discarded and has to be unwrapped":
- `[[nodiscard]]` on the class makes ignoring a returned `ErrorOr` a compiler warning (an error with `-Werror`, which the Makefile may
  enable).
- In debug builds the destructor aborts if the object held a value or an error and neither `is_error()` nor `has_value()` was ever called
  (unless it was moved from or released). This catches code that stores the result but never checks it.

Method names follow the snake_case rule (`release_value`), not the camelCase spelling used in the discussion.

### 6.5 `Optional<T>`
In-place storage with `emplace(T&& value)`, `clear()`, `has_value()`, `value()` (aborts when empty). Needed for the Python module's singleton
slot (`Optional<Modem>`), and wherever a member may legitimately be absent.

### 6.6 Checks
`cpp/core/check.h`: `MODEM_ASSERT(cond, "message")` (debug builds only: prints file, line, message to stderr and aborts) and
`core::fatal("message")` (all builds: used by the containers when a non-existing value or error is accessed).

---

## 7 Error handling rules
- **Failures** use `ErrorOr<T>` / `ErrorOr<void>`: invalid configuration, invalid request (unknown mode, payload above capacity, rate not enabled,
  callsign not ASCII or longer than 8), input longer than `max_input_samples`, allocation failure in `create`.
- **Normal outcomes are not errors.** Where Python returns `None` or an empty list as a regular result (`refine` near the edges,
  `coherent_search` near the ends, `header_stage`/`payload_stage` when the recording ends, no burst found), the C++ function returns a
  `bool found` or a small result struct with a flag. "No burst" is an empty `RxView`, not an error.
- Error messages are short, specific and in English; in hot paths they are literals (`Error{String::from_literal("...")}`), elsewhere
  `String::format` may add numbers and the message of the error being passed on.
- Programming errors (index out of range, accessing an empty `ErrorOr`) abort via `MODEM_ASSERT` / `core::fatal`; they are never returned as
  errors.

---

## 8 Numerics

### 8.1 float or double
Default `float` (`std::complex<float>`) for samples, filters, symbols, LLRs and Viterbi path metrics. Use `double` where the Python code
depends on float64 for correctness:

| Where | Why |
|---|---|
| Phase of `derotate` and of the `to_baseband` shift: `2π·cfo·(n + n0)/fs` with n up to millions | a float phase loses the fraction; compute the phase in double (per sample or per block with a double-precision rotator re-anchored every block) and only the final `exp` result in float |
| Fractional sample positions: `start_f`, `p0 + sp·(1 + eps·1e-6)·k`, Lagrange `pos`/`f` | positions near 1e5–1e6 leave float only 0.01–0.1 sample resolution |
| Ridge LS (`rx_v1_eq.train`): normal equations `A = Fᴴ F`, `Fᴴ b`, solve, residuals, hat diagonal, PRESS | ill-conditioned sums over thousands of rows; accumulate and solve in `std::complex<double>`, store weights as float |
| Cumulative power sums (`energy_steps`, `np.cumsum` over the whole input) | float cumsum loses precision after about 10^6 samples |
| `refine` and `_ramp`/`track`/`track_global` phase fits, `np.polyfit`, parabolic peak interpolation, the 2001-point ramp grid | small differences of large numbers |
| `pilot_noise`, `_sinr`, `db()` | ratios of sums; cheap |
| Table generation at construction (RRC, Kaiser resampler taps, Bessel I0) | computed once in double, stored as float |

### 8.2 Semantic traps (must match Python exactly)
Write a test for each of these.
- **Ties:** `np.argmax`/`argmin` return the first maximum/minimum. The Viterbi selects `c1 > c0` (strict). Python's `sort` is stable
  (`cells.sort(key=-rho)`).
- **Negative indices wrap in Python:** `rx_v1_eq._ramp` reads `X[k - 1]`, which is `X[nfft - 1]` for `k = 0`; it reads `X[(k + 1) % nfft]`
  explicitly. Reproduce both wraps.
- **Rounding:** Python `round()` rounds halves to even (`sinr_code`); `int(x)` truncates toward zero (`int(start_f)`, `int(p0 + ...)`);
  `np.floor` in `lagrange`; `round(gap_s * FS)`. Use `std::nearbyint` (default rounding mode = half to even), `static_cast` truncation and
  `std::floor` accordingly.
- **`np.interp`** clamps outside the range (used in `track` for amplitude and angle). `track` interpolates the **angle without unwrapping**;
  do not "fix" this.
- **`np.angle`, `np.unwrap`** (only in `refine`), `np.polyfit(..., 1, w=w)` (weighted least squares where the weights multiply the residuals,
  i.e. squared weights in the normal equations).
- **`np.fft.fftfreq`** mapping of bin index to frequency (upper half negative); `np.fft.fft(x, n)` zero-pads or truncates to `n`.
- **`fftconvolve(y, h, "same")`** returns the centred part: `out[n] = Σ_k h[k] · y[n + (L-1)/2 - k]` for the odd RRC lengths 129 / 257 / 513;
  `np.convolve` in the burst shaper is the full convolution.
- **`scipy.signal.resample_poly`** (in `to_baseband` with the ratio from `Fraction(...).limit_denominator(5000)`, e.g. 566/625 for 250 kS/s,
  and in `energy_steps` with 1/4): filter `firwin(2·half_len + 1, 1/max(up, down), window=("kaiser", 5.0)) · up` with
  `half_len = 10·max(up, down)` (12 501 taps for 566/625, 81 for 1/4), plus SciPy's padding and output alignment. Read
  `scipy/signal/_signaltools.py::resample_poly` and `_upfirdn` and reproduce the alignment exactly; a shift of one sample moves every burst.
- **`scipy.signal.find_peaks(r, height=ratio, distance=W)`**: local maxima including the middle of flat plateaus, then the height filter,
  then the distance rule that keeps the higher peaks first (`_local_maxima_1d`, `_select_by_peak_distance` in
  `scipy/signal/_peak_finding.py`). Reproduce exactly.
- **`np.resize`** in `puncture_mask` repeats the pattern; `-(-a // b)` is ceiling division; `divmod` in `codeword_sizes`.
- **`to_baseband`**: the DC removal runs only when `|offset| > 20 kHz`; block means over 0.1 s, the remainder gets its own mean.
- **Absolute phase reference:** `derotate(y, cfo, n0)` uses the absolute sample index `n + n0`; keep it.
- **`coherent_search`** masks `peak[max(0, i-3):i+4]` after each cell and stops below 0.6 of the best rho; `detect` merges candidates whose
  preambles are less than `64·16` samples apart, keeping the stronger one.
- **`receive`**: ambiguity rounds (best cell first, alternatives only for groups whose header failed), then the "busy" filter in time order,
  then payloads. Processing groups one after the other gives the same result as Python's batched rounds (each group's rounds are
  independent); keep the busy filter after all headers are resolved.
- **`Header.unpack`**: callsign decoded as ASCII with replacement and right-stripped; `has_payload` requires `mode != 15`, `mode < 11` and
  `length > 4`.

### 8.3 Allowed mathematically identical replacements
- `np.linalg.eigvalsh` in `train`: the eigenvalues are only used in `p1 = Σ ev/(ev+λ)` and `p2 = Σ ev²/(ev+λ)²`. These equal
  `trace(A (A+λI)⁻¹)` and `trace((A (A+λI)⁻¹)²)`, so no eigensolver is needed. Use a Cholesky factorisation (`Eigen::LLT`) of `A + λI`.
  (Python clips negative eigenvalues to 0; they only arise from rounding, so the difference is negligible. Note it in `PORTING_NOTES.md`.)
- `np.linalg.inv` followed by products: solve with the factorisation instead of forming the inverse, except where the inverse itself is
  needed (hat diagonal: `diag(Fn Ai Fnᴴ)`, compute row by row).
- `fftconvolve` (matched filter): direct FIR or overlap-save, whichever is faster on the board; the result is the same convolution.
- Batching across bursts (`decode_blocks` over all bursts of a recording): decode codeword by codeword.
- `np.random.default_rng(12345).permutation(n)`: the generator of section 10, computed once per needed length at construction.
- Evaluating only the needed output samples of a filter (e.g. the matched filter at symbol positions plus the Lagrange neighbours) instead of
  filtering a whole window, as long as the values used are the same.

---

## 9 Library replacement map

| NumPy / SciPy / Python | Used in | C++ replacement |
|---|---|---|
| arrays, slicing, broadcasting, `np.r_`, `np.concatenate` | everywhere | `Buffer`/`Span`, explicit loops writing into preallocated outputs |
| `np.fft.fft` | `coherent_search` (256 and 1024 bins on 64 symbols), `_ramp` (power-of-two sizes) | PFFFT complex forward, `pffft_transform_ordered` (canonical order is needed for argmax and `fftfreq`), unnormalised like NumPy. Sizes below PFFFT's minimum (check the header: complex sizes must be multiples of 16): use a small scalar DFT, never pad further (padding changes the frequency grid) |
| `fftconvolve` | matched filters | `dsp::fir_same` (direct, NEON) |
| `upfirdn`, `np.convolve` | burst shaping | `dsp::upfirdn` (polyphase interpolation: only non-zero inputs are multiplied) |
| `resample_poly` | `to_baseband`, `energy_steps` | `dsp::resample_poly` (polyphase, taps designed at construction, exact SciPy alignment) |
| `firwin` with Kaiser window, Bessel I0 | resampler design | `dsp::firwin_kaiser` at construction (double) |
| `find_peaks` | `energy_steps` | `dsp::find_peaks` (exact SciPy semantics) |
| `np.linalg.inv`, `eigvalsh`, `@` | `train`, `press`, `R @ w` | Eigen (`Map`, fixed-maximum-size matrices, `LLT`) |
| `np.polyfit(deg=1, w=...)`, `np.unwrap`, `np.angle`, `np.interp`, `np.median`, `np.argmax`, parabolic interpolation | sync, eq | `dsp::polyfit_line`, `dsp::unwrap`, `dsp::interp`, `dsp::argmax`, `dsp::parabolic_peak` (small, tested) |
| `np.random.default_rng(seed).permutation(n)` | interleaver | `numpy_random::permutation` (section 10) |
| `zlib.crc32` | payload CRC | table CRC-32 (IEEE, reflected, init/xorout 0xFFFFFFFF) |
| `struct.pack/unpack` | header | explicit big-endian byte writes |
| `hashlib.shake_128` | test payload | not ported (Python side) |
| `functools.lru_cache` tables | RRC, PRBS, QAM axes, trellis | `ModemTables`, computed in C++ at construction (owner: C++ computes its own tables) |
| dataclasses, dicts | `Header`, `info`, records | plain structs (`Header`, `BurstInfo`, `RxBurst`) |

Eigen rules: use it for the small dense linear algebra (normal equations, factorisation, matrix-vector products over the regressor matrix)
and where its vectorised array expressions clearly help. Always assign expressions to explicitly typed destinations, use `.noalias()` for
products, never `auto` for an expression result. Map Buffers as column-major (`Eigen::Map<Eigen::Matrix<std::complex<float>, Eigen::Dynamic, Eigen::Dynamic>>`
over `n × columns`).

---

## 10 The interleaver: bit-exact NumPy permutation

`fec.interleaver(n) = np.random.default_rng(12345).permutation(n)`. It has been verified (2026-10-18, NumPy 2.5.3) that the following pure
algorithm reproduces it exactly for n = 1, 2, 7, 100, 376, 2006, 3011, 4012, 8012, 12345. Reference script:
`docs/cpp-port/numpy_permutation_reference.py` (pure Python, compares itself with NumPy).

1. **SeedSequence(12345)**: entropy words = `[12345]` (uint32 words of the seed, least significant first). Pool of 4 uint32 words mixed with
   `hashmix`/`mix` (constants `INIT_A = 0x43b0d7e5`, `MULT_A = 0x931e8875`, `MIX_MULT_L = 0xca01f9dd`, `MIX_MULT_R = 0x4973f715`,
   shift 16), then `generate_state(8 words)` with `INIT_B = 0x8b51f9dd`, `MULT_B = 0x58f38ded`. All arithmetic modulo 2^32.
2. **PCG64 seeding**: the 8 words form 4 uint64 (pairs, low word first): `initstate = (u[0] << 64) | u[1]`, `initseq = (u[2] << 64) | u[3]`;
   `inc = (initseq << 1) | 1`, `state = 0`, step, `state += initstate`, step. Step: `state = state · M + inc mod 2^128` with
   `M = 2549297995355413924 · 2^64 + 4865540595714422341`.
3. **Output**: `next64` = step, then XSL-RR: `rotr64(hi(state) ^ lo(state), state >> 122)`. `next32` returns the low half of a fresh
   `next64` and buffers the high half for the following call.
4. **Bounded integer** `random_interval(max)`: `max == 0` → 0; mask = `max` with all lower bits set; repeat `v = next32() & mask` until
   `v <= max` (values here are below 2^32, so only the 32-bit branch is used).
5. **Permutation**: `a = [0 .. n-1]`; for `i = n-1` down to `1`: `j = random_interval(i)`, swap `a[i]`, `a[j]`.

C++ notes: implement 128-bit state as two `uint64_t` with a portable 64×64→128 multiply (ARMv7 has no `__int128`). The generator is
restarted from the seed for every length (each `permutation(n)` call in Python creates a fresh generator). Permutations for every codeword
length that the configuration allows are computed at construction (lengths depend on K and the puncture rate), or, if that is too much
memory for large `max_payload_bytes`, for the lengths actually used: the generator costs about n steps, so computing a permutation per
codeword at receive time is also acceptable *if* it is written into a preallocated buffer (decide by measuring; record the choice).
Store permutations as `uint16_t` when n < 65536 (always true: at most 2·(4000+6) = 8012 coded bits per codeword).

If a future NumPy release changed this algorithm, the C++ implementation and the reference script become the specification of the
interleaver, and the Python `fec.interleaver` is switched to the reference script.

---

## 11 Module-by-module porting notes

### 11.1 Transmit
- `coding`: `prbs15_period` (32 767 bits) and `prbs9_period` (511 bits) as tables; `prbs15(offset, n)` indexes the table cyclically.
- `frame_v1.encode_payload`: CRC-32 over the user bytes (big endian appended), XOR with `scrambler_bits(seq, 8·len)` starting at
  `(4099·seq + 1) mod 32767`, `codeword_sizes` (first codewords one byte longer), `fec.encode_block` per codeword into one symbol buffer.
- `fec.encode_block`: `conv_encode` (A then B, 6 tail bits), `puncture` (pattern repeated from position 0 over A1 B1 A2 B2 ...),
  `interleave` (`tx[i] = coded[perm[i]]`), `qam_map` with zero padding of the last symbol.
- `insert_pilots`: pilot before data 0, 15, 30, ... and one closing pilot; values `±corner · e^{jπ/4}` with signs from PRBS-9.
- `build_burst`: segment amplitudes `sqrt(sps/16)`, RRC shaping of `[preamble, header block]` at 16 sps and `[training, payload block]` at the
  payload sps, the payload segment added starting at `p_train - 8·sps`, raised-cosine ramps over `ramp_symbols·sps` samples at both ends,
  optional RMS scaling over the whole burst. Return `BurstInfo` with all timing values of Python's `info` (peaks, counts, durations).
- `Header.pack`: 22 bytes, big endian, CRC-16 over bytes 0-19; callsign upper case, space padded to 8; `dest` given as hash or computed from a
  callsign (`callsign_hash`, 0xFFFF → 0xFFFE).

### 11.2 Receive
- `sync.to_baseband`: input `complex<float>` at `input_sample_rate`, shift by `-input_offset_hz`, resample to 226.4 kS/s. (Input formats
  other than complex float, e.g. RTL-SDR `cu8`, are converted by the Python I/O side; see the open notes.)
- `rx_v1_sync.energy_steps`: decimate by 4, power, double cumulative sum, ratio after/before, `find_peaks`.
- `coherent_search`: for each timing hypothesis the 64 matched-filter samples times the conjugate preamble, FFT to 256 bins, normalised
  energy; 2405 FFTs of 256 points per hypothesis in the worst case: the main detection cost, vectorise it.
- `refine`, `header_stage`, `track_global`, `train`, `train_select`, `press`, `regressors`, `lagrange`: see section 8 for precision.
- `sample_clock`: 13 grid points each rebuild the regressors and retrain: the main payload cost for long bursts. Keep the structure; make
  the inner pieces fast.
- `track`: local linear regression over `2·half + 1` pilots with the window clipped at the ends (`a0 = clip(i - half, 0, m - w)`).
- Decoding: `soft_demap` (exact max-log per axis with the Gray labels), `deinterleave`, `depuncture` (zeros at punctured positions),
  `viterbi` (64 states, path metric normalisation by subtracting the maximum each step, terminated in state 0, traceback from state 0).
  Store decisions as bits: 64 bits per step (a `uint64_t` per step or two `uint32_t` on ARMv7).
- After a CRC pass: re-encode and compute `sinr_pay_db` against all payload symbols, as Python does.

---

## 12 Performance
- Correctness first, in plain scalar C++; then measure with `ModemStats` on the board; then optimise the measured hot spots. There is no
  speed target yet (owner: "we will find out later"); report the stage timings for 250-byte bursts in all modes at all rates.
- Single-threaded. Speed comes from SIMD (owner): Eigen and PFFFT where they fit, NEON intrinsics for the FIR filters, the polyphase
  resampler, derotation, soft demapping and the Viterbi add-compare-select (64 states map naturally onto NEON lanes).
- Avoid repeated work that Python does for convenience but that is mathematically unnecessary (section 8.3), e.g. derotating and filtering a
  whole window when only symbol positions are used.
- Watch for hidden double arithmetic on ARMv7 (`-Wdouble-promotion`), complex multiplication through library calls (`-fcx-limited-range`),
  `std::abs(complex)` (uses `hypot`; where only a magnitude squared is needed, use `std::norm`), and `std::exp(complex)` in inner loops
  (use a rotator re-anchored per block in double).

---

## 13 Python module (`cpp/python/modem_native.cpp`)
- Raw CPython C API (owner's choice), no pybind11/nanobind, no NumPy C API. Inputs through the buffer protocol (`PyObject_GetBuffer` with
  `PyBUF_C_CONTIGUOUS | PyBUF_FORMAT`, format `"Zf"` = complex64, checked); outputs are **copies** in new Python objects (`bytes` for
  samples and payloads, `dict`/`list` for records and statistics). The Python side wraps sample bytes with
  `np.frombuffer(b, np.complex64)` (a copy is already made by the module, owner: "let Python copy the data just to be safe").
- From Python's point of view the module is a **singleton**: one `Optional<Modem>` slot in the module. Free functions:
  - `configure(config: dict) -> None`: destroys the current modem first (frees memory on a 1 GB board), then creates a new one; on error raises
    `ValueError` with the `ErrorOr` message and leaves the module unconfigured.
  - `capacities() -> dict`, `config() -> dict`
  - `transmit(header: dict, payload: bytes | None, mode: int, rate: int, rms_dbfs: float | None, ramp_symbols: int = 4) -> (bytes, dict)`
  - `receive(samples) -> list[dict]` (one dict per burst, with `payload` as `bytes` including the CRC-32 bytes)
  - `stats() -> dict`, `reset_stats() -> None`
  - test hooks with a leading underscore for the stage comparisons of section 14 (e.g. `_fec_encode_block`, `_fec_decode_blocks`,
    `_numpy_permutation`, `_to_baseband`, `_energy_steps`, `_coherent_search`, `_refine`, `_header_stage`, `_payload_stage`, `_train`,
    `_track`); they use the configured modem's scratch buffers.
- The GIL is released around `transmit`/`receive` (`Py_BEGIN_ALLOW_THREADS`) so that Python I/O threads (SDR reading) keep running. The
  module is not re-entrant: a busy flag makes a second concurrent call raise `RuntimeError`.
- A thin Python wrapper `modem/native.py` converts between the module's dicts and `sounder.frame_v1.Header`, NumPy arrays and the record
  format of `analysis.rx_v1.receive`, so the existing tools can switch receivers with a flag.
- Build: `make python` uses `python3-config --includes --ldflags` and `--extension-suffix`, and writes the extension next to the wrapper (or a
  path the wrapper adds).

---

## 14 Testing
- **C++ unit tests:** one `name.test.cpp` per module, a plain `main()` that calls `test_*` functions; `CHECK(cond)`,
  `CHECK_EQ(a, b)`, `CHECK_NEAR(a, b, tol)` from `cpp/core/check.h` print file, line and values and count failures; the program returns
  non-zero on any failure. `make test` builds and runs all of them (debug flags with sanitizers). Nothing fancier.
- Contents: round trips (puncture/depuncture, interleave/deinterleave, header pack/unpack, bits/bytes), known-answer vectors copied from
  Python output into the test source (short arrays only: CRCs, PRBS starts, first permutation entries, encoder impulse response, QAM points),
  noiseless encode/decode for all 11 modes and K = 1, 160, 176, 2000, 4000, container behaviour (aborts tested in a child process or
  left to review), the allocation guard (`allocations_after_create == 0` after transmit and receive).
- **Python comparison tests** (`tests/test_cpp_*.py`, pytest, skipped when the module is not built):
  - stage by stage, same input to the Python function and the C++ test hook; tolerances: float stages `rtol 1e-4` (relative to the RMS of
    the reference), estimates (CFO 0.1 Hz, timing 1e-3 samples, SFO 0.1 ppm, SINR 0.01 dB), integer and bit outputs exact;
  - TX: `build_burst` against `transmit` for all 11 modes × 3 rates, ACK, several payload sizes including multi-codeword: symbols exact,
    samples within `1e-5` relative, `info` timing identical;
  - RX: the scenarios of `tests/test_frame_v1.py` (noiseless all modes, CFO ±5/±10 kHz with 50 ppm, 250 kS/s input at +50 kHz, 475 ms
    burst with ±50 ppm, two-path channel, noise only, PER near zero at design + 3 dB) run through the C++ receiver must give the same
    decoded headers and payload bytes as the Python receiver;
  - a short PER sweep (e.g. `analysis.v1_sweep_sim` with fewer frames) through both receivers: PER curves within the statistical error.
- Decisions at the margin (a header that decodes at exactly the threshold) may differ by floating-point rounding; tests use operating points
  away from the margin, and statistical tests compare rates, not individual bursts.

---

## 15 Work order for the coding agent
Each step ends with its tests passing on x86-64 and on the board, and a short entry in `cpp/PORTING_NOTES.md`.
1. Board check (section 2.1), Makefile skeleton, vendored Eigen and PFFFT building on the board.
2. `core`: memory accounting and guard, `check.h`, `String`, `Error`, `ErrorOr` (with `ErrorOr<void>`), `Buffer`, `Span`, `Optional`,
   `timing`.
3. `coding`, `qam`, `pulse` (RRC, ramp), CRC/PRBS tables.
4. `numpy_random::permutation` (section 10) with tests against the reference script's output.
5. `fec` encode path, then decode path (`soft_demap`, `viterbi`); noiseless and known-answer tests.
6. `frame_v1` TX (`Header`, payload framing, pilots, shaping, `build_burst`), `Modem::create` (config, capacities, tables), `Modem::transmit`.
7. Python module with `configure`, `transmit`, `stats` and the TX comparison tests.
8. `dsp` replacements (`resample_poly`, `firwin_kaiser`, `find_peaks`, FIR, PFFFT wrapper, small helpers), each compared with SciPy/NumPy.
9. RX stages in order: `to_baseband`, `energy_steps`, `coherent_search`, `detect`, `refine`, `rx_v1_eq` (lagrange, regressors, train,
   press, train_select, ramp, track, track_global), `header_stage`, `sample_clock`, `payload_stage`, `receive`; test hook and comparison test
   for each.
10. End-to-end comparison tests, allocation-guard test, statistics.
11. Measure on the board, then optimise hot spots with SIMD; every optimisation keeps the comparison tests green.

---

## 16 Open notes for the implementation agent
- **RX device sample rate (ask the owner when the I/O side is built):** the RTL-SDR supports 225-300 kS/s, so it could run directly at
  226.4 kS/s and skip the 566/625 resampler; the current recorder instead tunes 75 kHz off-centre (DC spike) at 250 kS/s or more and
  resamples. The modem supports any input rate; the choice affects only speed.
- **Input formats:** the modem takes complex float. Whether `cu8`/`cs8` conversion (with the scalings of `rx_v1.load` and
  `listen.to_cf32`) moves into the modem is open.
- **Streaming:** the modem works on whole sample blocks that may contain several bursts (owner). A burst cut by a block boundary is not
  decoded; the Python I/O side must overlap blocks for now (and drop duplicates by start time). A later refactor may make the receiver
  handle partial bursts; keep stage functions free of assumptions about whole recordings to make that easy.
- **Performance target:** to be defined after the first measurements on the board.
- Open protocol points from `docs/frame-v1.md` (negative SINR report, meaning of the acknowledged field) are unaffected by the port.
