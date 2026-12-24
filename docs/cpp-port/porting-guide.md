# Porting guide: from the Python modem prototype to the C++ module

**Version 3.6 of 2026-12-17** (version 1 2026-10-30, version 2 2026-11-03, version 3 2026-11-26, versions 3.1 and 3.2
2026-12-05, version 3.3 2026-12-08, versions 3.4 and 3.5 2026-12-12). Author: Matthias, on behalf of the project lead
(Tobias). Version 3 was written from the viewpoint of `main` as uploaded on 2026-11-22 (latest task 0076, 2026-11-20),
versions 3.1 and 3.2 against commit `13a7c5d` (task 0082), version 3.3 against the state of task 0087, versions 3.4 and
3.5 against the state of task 0090, version 3.6 against the state of task 0094. The changes are listed in section 10.

## 1 What this document is
- **Audience:** the project lead, who runs the porting agents, and the agents themselves.
- **Content:** general strategies, rules that apply across groups of subsystems, and things to look out for when the
  Python prototype is translated into C++ under the style guide (`cpp-style-guide.md`, binding). It is **not a plan**:
  it does not say which function to port how, in which order, or with which data structures. The porting agent decides
  that with the detailed context of the current code.
- **Not decided here:** project-specific criteria and numbers, such as the equivalence criterion between the Python and
  the C++ implementation, test tolerances, compiler flags, or performance targets. They are the project lead's and the
  porting agent's decisions.
- **Always partly out of date.** The repository moves on; this document stays at the level of larger structures.
  Paragraphs marked **Pointer** or **Hint** carry details that were valuable at the time of writing; they help, but they
  are not rules and may be outdated. Everything else is a rule for the translation.

### 1.1 Responsibilities and how the project uses this guide
- The style guide is binding; changing it is the guide author's responsibility. The porting agent writes the C++ and
  lists every deviation or interpretation in the review package of its task; the guide author reviews.
- The project keeps its **own porting notes** (`cpp/PORTING_NOTES.md`): a short decision log with links (decisions and
  their reasons, library semantics that had to be reproduced, deviations and their validation, open questions, the
  commit each task started from). This guide is not edited by the agents; where they find it wrong, they record that in
  the notes and report it to the authors.

## 2 Where the specification lives
- **The Python code is the executable specification.** Each porting task starts from the head of `main` and records its
  commit.
- **Pointer:** the ADRs in `docs/decisions/` and `docs/cpp-handoff.md` specify the stages they describe (written for this
  port); `docs/frame-v1.md` is the frame definition; the language-neutral test vectors under `sim/vectors/` and
  `sim/interleaver_vectors.json` are the first tests.
- **Pointer:** `docs/cpp-port/threading-model.md` (threads, cores, rings, overload policy) and
  `docs/cpp-port/module-interface.md` (what the module offers and how it is driven) describe the `BurstTransceiver`
  layer of section 6 (both written before the cut of section 7 and the rename; the design note below lists what
  changes); `docs/cpp-port/streaming-rx-0054.md` the checkpoint model for streaming reception;
  `docs/cpp-port/performance-budget.md` the project lead's budget numbers.
- **Pointer:** `docs/cpp-port/design-note-receiver-ack-20261212.md` gives the reasons for the cut of section 7 and for the
  name `BurstTransceiver`, specifies the receiver's ACK, and lists the documents that change.
- **Pointer:** what the Python layer above the modem needs from it (per-codeword delivery with CRC results, end-of-burst
  time stamps, channel power for listen-before-talk, overload flag, per-burst metadata, latency requirements) is listed in
  `docs/tnc-design.md` (sections 5, 6 and 6a at the time of writing).
- **Pointer:** the target hardware (an SX1255 transceiver on I2S to an H3-class board, rate adapters at the I/O boundary,
  the processing core at 226.4 kS/s) is described in `CLAUDE.md` and `docs/hardware/sx1255-interface.md`; the rule that
  board measurements run in the product configuration is in `CLAUDE.md`.
- **Pointer:** `docs/cpp-port/precision-study-20261029.md` (float32 study, operation counts, quantised Viterbi decoder).
- Protocol facts and constants are never copied into documents or code by hand (section 3).

## 3 Translating the algorithms
- **Port closely.** Translate the algorithmic steps of the Python code. Do not improve algorithms, thresholds, search
  grids or estimators during the translation; ideas go into the porting notes and are discussed with the project lead
  afterwards.
- **Port the product path, not the research knobs.** Options of the Python code that exist only for studies (alternative
  search modes, other clock grids, precision switches, oracle hooks, optional terms that are off by default) are not
  ported; asking the C++ for one of them is an error.
- **Re-implement library functions where needed** by reading the source of NumPy and SciPy and reproducing what the
  function does, including its edge semantics. **Where Python's behaviour is unspecified**, the port defines it, tests it
  and documents it as a deviation (for example the order of exactly equal peaks in `find_peaks`).
  **Hint:** semantics that mattered in this code base: `argmax` returns the first maximum; Python's `round()` rounds
  halves to even and `int()` truncates; negative indices wrap; `np.interp` clamps at the ends; `fftconvolve(..., "same")`
  and `upfirdn` have specific output alignments; `find_peaks` has its own plateau and distance rules; `np.vdot`
  conjugates its first argument. Keep the list of such traps in the porting notes.
- **Stricter than Python on invalid input.** Where Python behaves accidentally on invalid or hostile input (raises,
  returns negative lengths, indexes with negative slices), the C++ handles it explicitly and records it as a deviation.
  Python leaves a stack trace when something goes wrong; in C++ undefined behaviour makes such problems very hard to
  find. Which of the three ways applies (style guide 4) depends on where the input comes from:
  - data from the air, also indirectly: an outcome with a status (style guide 4.4);
  - configuration and argument values: an error;
  - a wrong size or shape of a buffer, or a wrong call order, from the module's own code: a programming error that
    aborts (style guide 4.6), even where Python raises a `ValueError`. Input from Python is checked by the binding.
  **Hint:** before a check becomes an abort, follow where its sizes come from; a size computed from a received header
  field is air data, also after the header's CRC.
- **Mathematically identical reformulations are allowed** when they are cheaper or avoid allocation (for example a
  factorisation instead of an explicit inverse, or computing only the filter outputs that are used).
- **Deviations in arithmetic or algorithm** are allowed only when a Python model of the deviation exists in the
  repository and has been validated against the reference.
  **Pointer:** the quantised Viterbi decoder (`sim/viterbi_int.py`) is such a model.
- **Protocol constants and the error codes are generated automatically** from one source into C++ headers, and a test
  fails when the checked-in header differs from what the generator produces.
- **Tables** are computed by the C++ code itself (style guide 3.4: fixed tables once in `create()` or at compile time,
  size-dependent tables into scratch), and tested against the Python values.
- **Comparison hooks:** the module exposes its stages to Python (test-only methods), so that each stage can be compared
  with its Python counterpart on the same input. The criterion for "equal enough" is set by the project lead.

## 4 Numerics
- `float` first, wider only where needed (style guide 2.8). Prefer reformulating a computation to widening it: values
  that grow without bound (a carrier phase computed from an absolute sample index, a sum over the whole input) lose
  precision in `float`, while a phase rotator re-anchored per block or a running window sum does not.
  **Pointer:** the float32 study found float32 sufficient for the receiver with exactly these reformulations; the port
  keeps double in the few reductions that decide a result.
- Absolute stream positions and time stamps can outgrow 32 bits (at 226.4 kS/s after about 2.6 hours): use 64-bit
  integers for them; positions inside a processed segment may be machine words.
- **Compiler flags that change floating-point behaviour, and the floating-point environment** (fused multiply-adds,
  complex multiplication rules, flush-to-zero, rounding mode) are decided by the porting agent from measurements, after
  checking whether the algorithm depends on what they change, and recorded in the porting notes. `-ffast-math` is not
  used.
- **Hint:** the quantiser relies on the default rounding mode (round to nearest, ties to even); whether locking the mode
  down matters for speed or signal quality is open and can be measured later.

## 5 Dependencies and licences
- **No Eigen.** The idea of version 2 was a library that takes NumPy's place during the translation; with our own SIMD
  kernels (style guide 8.2) and the `Matrix` helpers (style guide 5.5) the port goes directly to its own code and avoids
  a large dependency.
- **PFFFT** is the FFT behind our own `Fft` interface, kept unchanged in `cpp/third_party/` with its licence and built as
  its vendor documents it. On the processing path it is used only with set-ups and work buffers made in `create()`.
  **Hint (future, needs the project lead's agreement):** since PFFFT is small and in our tree, it could later become our
  own code: moved out of `third_party/` as a deliberate fork with its notice kept, brought up to our strict flags (or
  with the smallest set of warnings disabled), and adapted.
- **Copied code must comply with its source's licence.** Choosing the project's licence is not this guide's concern.
  **Pointer:** ADR 0029 and `docs/licensing.md` (and the rule in `CLAUDE.md` that copying from other GPL projects needs the
  owner's go per project).

## 6 Architecture of the module
- **Two layers** (style guide 7):
  - **DSP instances** do the data processing: one class per subsystem (receiver, transmitter and their parts) with its
    configuration, tables, buffers and statistics; no I/O, no threads, no locks. Created with its configuration, which
    sizes all buffers once; reconfiguring creates a new instance. Several instances can exist in one process and share
    nothing mutable.
  - **The `BurstTransceiver` layer** (the name: style guide 7.2) owns the DSP instances, the rings and queues, the worker
    threads and the module's overall state (operating state and mode, data to transmit and received, threading, the
    Python side), split into cohesive subsystem classes, with a threadless step mode for tests and emulators. It is the
    real-time part of the station; what it does on the air and what stays in Python is section 7.
- **Raw samples in, data out** (receive), **data in, raw samples out** (transmit). The signal conditioning the Python
  receiver does before and around detection belongs to the modem.
- **Run-time configuration** holds capacities and tuning parameters; protocol constants are fixed in code (generated).
- **Reporting:** everything the Python receiver reports per burst, plus timings per processing stage and internal state
  (counters) for performance analysis.
- **The streaming-ready design** of the DSP layer:
  - every function handles one unit (a codeword, a burst, an edge, a candidate) and keeps nothing between calls;
  - classes hold tables and scratch sized in `create()`, and no allocation follows;
  - streams exist only as `state + advance`, tested so that any split of the input gives the same output.
  This lets the receiver become streaming without a rewrite of its stages (section 8).

## 7 The cut between C++ and Python
The modem is implemented in two languages: the C++ module and the Python application above it. This section says where
the line between them runs and why. **How the interface is built** (functions, types, call order, queues, threads) is the
design of the `BurstTransceiver` layer, not this guide's.

- **The boundary rule.** Work that must happen **inside the radio turn-around of an exchange** (about 14 ms) belongs to
  the `BurstTransceiver` layer; work **between exchanges** stays in Python. Python on the shared cores, with the GIL and
  normal scheduling, cannot promise a reaction within milliseconds, and the C++ never calls into Python (style guide
  7.2). Throughput is not the reason: user data through KISS is a few kB/s, which Python handles easily.
- **The target: the cut lies at the exchange.** Python decides **what** is sent, to whom, at which rate, and **when** an
  exchange may start; the `BurstTransceiver` carries out **one exchange** on the air to its end and reports how it went.
  - **In Python:** the host interfaces (KISS, the native interface, ARDOP) and the ARDOP sessions; the AX.25 handling;
    the queues per next hop; aggregation and packing into codewords, including the burst's sequence number and the
    ACK-requested flag; rate control; reassembly and delivery; configuration and the choice of the hardware profile;
    the calibration flow; logging.
  - **In the `BurstTransceiver` layer**, next to the PHY and the I/O: the receiver's ACK; the sender's side of the
    exchange (listen-before-talk right before the transmission, the ACK slot and its time-out, the retries of the failed
    codewords, a probe followed by its data burst); the marking of its own transmissions; the switching of the TX/RX
    path around each burst; the moment a gain change is applied (between bursts).
- **What crosses the cut**, by content: bursts to send, with what their exchange needs, go down; the outcome of each
  exchange, the received bursts (codewords, CRC results, measurements), the channel state, events and counters come up;
  the operating state goes down. Python never has to act on sample-level timing; time stamps reach it for logs and
  statistics.
- **In steps.** The cut is reached in steps; each step is a decision of the project lead, who also sets their order:
  1. the receiver's ACK (decided 2026-12-12);
  2. the sender's side of the exchange, with a probe followed by its data burst, the TX/RX switching and the marking of
     own transmissions;
  3. listen-before-talk right before the transmission, and a next burst queued in the `BurstTransceiver` so that an
     exchange does not wait for Python;
  4. the timing of gain changes, with the design of the AGC loop.

  Until a step is done, its part stays in the Python prototype, and the interface carries what that part needs.
- **The Python prototype stays the specification of what moves** (section 2): for the exchange, `tnc/radio_ack.py`
  (`run_exchange`, `TxExchange`, `RxAssembly`). The emulator keeps the Python version; the C++ is checked against it
  through the threadless step mode.
- **The protocol does not change for the port.** Where a rule of the prototype reads a field of a higher layer's format
  (the ACK-requested flag in codeword 0 of `tnc.pack`), the `BurstTransceiver` applies the same rule with generated
  constants (section 3). It is the one place where the C++ reads into Python's format. A change of the frame or of a
  format is a protocol decision of the project lead, outside the port.
- **Settings that change at run time** (for example the own callsigns, the minimum ACK delay, whether pings are
  answered, the listen-before-talk parameters) are operating state of the `BurstTransceiver`, set by calls (style guide
  7.2); changing them does not recreate the module.
- **Time inside the module is the device sample counter:** time stamps of events, scheduled transmissions,
  own-transmission intervals, the ACK timing and the ACK time-out are 64-bit positions of the I2S stream (section 4),
  closed types in the C++ (style guide 5.11). They reach Python as plain integers; Python converts them to seconds for
  logs and statistics. Host time is for logs only.
- **The one lock of the `BurstTransceiver` layer** is the priority-inheritance mutex with its condition variable of the
  decode queue (`threading-model.md` 2c: a few integer operations per burst, never held during a copy or a decode,
  measured on the board). Everything else between threads is lock-free with one writer per queue, ring, cell or
  counter (style guide 7.2, 5.10). A second lock, or this one held longer, needs the agreement of the project lead
  and Matthias, with a trace that shows why.

## 8 Order of concerns
1. **Close translation of the Python prototype as it is.** The Python receiver processes whole sample blocks; the first
   C++ version does the same. Consequence: it **cannot yet serve the TNC's radio acknowledgement**, which needs codewords
   decoded while the burst is still arriving.
2. **The `BurstTransceiver` layer** (threads, rings, queues, state, the Python type) on top of the DSP instances, with the
   step mode for tests first; what it takes over from Python follows the steps of section 7.
3. **Streaming.** A product requirement. It is **designed and tested in the Python prototype first** and then ported, so
   that no new architecture is invented during the translation.
   **Pointer:** building blocks with a streaming form exist (decimator, fused filter, blanker, edge detector: `state +
   advance`); the checkpoint model of `streaming-rx-0054.md` covers the whole-burst stages.
4. **Real time.** One instance on one core must keep up with the **worst-case input stream**, with headroom (the amount is
   the project lead's decision). The worst case is not necessarily the highest data rate.
   **Pointer:** in the Python receiver the burst search on pure noise was the most expensive input (task 0034).
5. **Hardening** against hostile and broken input (random data, NaN/Inf, all-zero and saturated samples, headers sent to
   provoke failures; any station can transmit them), with a bound on the time per call. Kept small until the prototype
   has been recreated; a requirement afterwards.
6. **Performance rounds:** faster is better. Hand optimisation, fixed-point arithmetic, further SIMD kernels and threading
   inside an instance only where measurements show they pay.

## 9 Build and tests
- **Cross-compile** for the target on the development machine. The Python module is built against the target's Python
  headers and libraries.
  **Hint:** the cross-build image (`cpp-spike/Dockerfile`, Debian trixie-slim) has no Python at the time of writing. The
  Python build script (style guide 9.1) can either run inside the image (add `python3`; the module needs
  `python3-dev:armhf` there anyway) or run on the host and call the compiler inside the container. The image also still
  installs Eigen, which is no longer needed.
- **Acceptance of a module:** next to the unit tests, long differential runs against the Python reference and a sanitizer
  run. The numbers (cases, tolerances, how ties are counted) are the project lead's.
- C++ unit tests use the test framework (style guide 9.3) and the repository's language-neutral vectors where they exist,
  and vectors generated from the Python code where they do not. They run under the sanitizers on the development machine.
  SIMD variants are tested on the target CPU, not only on the development machine.
- **Hint:** the NEON kernels currently get no sanitizer coverage (the sanitizer builds run the `scalar` and `vext`
  variants on x86). Running the sanitizers for the armhf build under qemu is worth trying; likewise whether `fork` (for
  `--isolate`) behaves the same under `qemu-arm`.
- Python tests call the module (normal build) and compare stages and end-to-end results with the Python reference.
- The migration of the `CHECK` programs to the test framework is done (tasks 0081 and 0082); `run_vectors` became the
  suite `Vectors`, which reads the fixed directory `cpp/tests/vectors` (style guide 9.3, data-driven suites).
- **Hint, the test utilities:** a helper that other tests can use (the JSON reader is the first) is a utility of its
  own with its own suite, not part of the one test that needed it first.
- **Temporary code** (spikes, benches, port checks, harnesses, loop tools) is good and important: it is how the port is
  measured and checked. **It must not hold the module back.** When its job is done it is deleted. While it is still
  needed, it is kept working with the module **as far as needed**: when the module changes underneath it, the
  temporary code is updated so that it builds, runs and tests what it tests; it is not refactored to every new pattern
  of the style guide. Where it needs code of the module, it uses the module's code directly (no copies) and is fixed
  when a module change breaks it; it never holds the module's code at an older state.

## 10 Changes

### 10.1 From version 3.5 (2026-12-12) to version 3.6 (2026-12-17)
| Section | Change |
|---|---|
| 7 | Time stamps are closed types in the C++ and plain integers in Python; the decode queue's mutex is the one lock of the `BurstTransceiver` layer |

### 10.2 From version 3.4 to version 3.5 (both 2026-12-12)
| Section | Change |
|---|---|
| (all) | The `Modem` layer is renamed the `BurstTransceiver` layer (style guide 7.2) |
| 2 | Pointers: the threading model and module interface predate the cut and the rename; the design note covers both |
| 6 | The four rules added in 3.4 move to section 7; the `BurstTransceiver` is the real-time part of the station |
| 7 | New section: the cut between C++ and Python (boundary rule, the cut at the exchange as the target, what crosses by content, the steps, the prototype as specification; the 3.4 rules on protocol, operating state and time) |
| 8, 9, 10 | Former sections 7, 8, 9 |

### 10.3 From version 3.3 (2026-12-08) to version 3.4 (2026-12-12)
| Section | Change |
|---|---|
| 2 | Pointer to the design note on the receiver's ACK in the `Modem` layer |
| 6 | Python decides what is sent and when an exchange starts; work inside the radio turn-around belongs to the `Modem` layer, first the receiver's ACK; further parts of the exchange only by a later decision |
| 6 | The protocol does not change for the port; rules that read a higher layer's field are applied with generated constants |
| 6 | Settings that change at run time are operating state of the `Modem`, set by calls |
| 6 | Time inside the module is the device sample counter; host time for logs only |

### 10.4 From version 3.2 (2026-12-05) to version 3.3 (2026-12-08)
| Section | Change |
|---|---|
| 8 | Temporary code: deleted when its job is done, otherwise kept working as far as needed; it never holds the module back |

### 10.5 From version 3.1 to version 3.2 (both 2026-12-05)
| Section | Change |
|---|---|
| 3 | "Stricter than Python" split by where the input comes from: status, error or abort |

### 10.6 From version 3 (2026-11-26) to version 3.1
| Section | Change |
|---|---|
| 8 | The test migration hint replaced by its outcome (`Vectors` reads a fixed directory); hint on test utilities |

### 10.7 From version 2 (2026-11-03) to version 3
| Section | Change |
|---|---|
| 1 | Flags added to what this guide does not decide; responsibilities (agent writes and lists deviations, author reviews); the porting notes are a short decision log, not a copy of this guide |
| 2 | Pointers to the threading model, the module interface, the streaming model, the target hardware and the product-configuration rule |
| 3 | New rules: study options are not ported; unspecified Python behaviour is defined, tested and documented; the C++ is stricter than Python on invalid input; error codes generated like the constants; tables as in style guide 3.4 |
| 4 | Flags and the floating-point environment are the porting agent's decision by measurement (version 2: "build without them until decided"); hint on the rounding mode |
| 5 | No Eigen; PFFFT kept unchanged, forking it is a future option for the project lead; copied code must comply with its licence (replaces "no GPL code until the licence is chosen") |
| 6 | Two layers (DSP instances and the `Modem` layer); the streaming-ready design written out |
| 7 | The `Modem` layer as a step of its own |
| 8 | Acceptance by long differential runs and sanitizer runs; hints on the build image, sanitizers under qemu and migrating the tests |
| (removed) | The NumPy permutation reference of version 1 is obsolete (ADR 0018) and leaves `docs/cpp-port/` |
