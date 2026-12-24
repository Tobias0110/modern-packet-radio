# 0017 C++ implementation of the receiver core: language, features and rules (OPEN, for discussion)
Status: open, 2026-10-17. Nothing is to be implemented in C++ until this ADR is accepted by the owner.

## Context
The Python modem (`modem/fec.py`, `analysis/rx_v1*.py`) is the reference. It decodes 24 frames/s of 250 bytes on one core (about 350/s batched), which is too slow for streaming at the highest modes (a 64-QAM 5/6 frame lasts about 14 ms and takes about 42 ms to decode unbatched). The owner has decided on C++ with rules to be followed; the rules themselves are still to be supplied and agreed.

## Compute budget (estimates, to size the target; not measured)
- Viterbi (K=7, 64 states): at most about 133 kbit/s of information (28.3 ksym/s x 5 bit x 16/17 for 64-QAM 5/6), i.e. about 133 k trellis steps/s, about 9 million state updates/s. With scalar code at roughly 10-20 cycles per state update this is 90-180 Mcycles/s; SIMD (8 x 16-bit lanes) reduces it by a factor of about 5-8. Traceback memory about 4 kB per 500 information bits x 64 states (about 32 kB for a 500-byte codeword; less with a sliding window).
- Soft demapper: 28.3 k symbols/s x 6 bits x about 10 operations is about 2 Mop/s. Equalizer (15 taps, 2 samples/symbol): about 3.4 M real multiply-accumulates/s. Pilot tracking negligible.
- Front end: RRC matched filter of 128 taps at 226.4 kS/s is about 29 M complex MAC/s if done directly (about 7 M with polyphase decimation to 2 samples/symbol); the preamble correlator at full rate is of the same order unless done in the decimated domain or by FFT. The continuous front end, not the decoder, dominates the load.
- **Target decided by the owner (2026-10-17): NanoPi NEO Core** (Allwinner H3: four Cortex-A7 cores up to 1.2 GHz with NEON, 256 MB or 512 MB DDR3, 100 Mbit Ethernet, USB host ports, TF card / optional eMMC, Armbian or Ubuntu Core; board data from FriendlyElec and press sources). The budget above is small for this platform: the whole receiver should use a fraction of one core even without hand-written SIMD. Consequences: Linux user space (soft real time, no hard real-time guarantee); 32-bit ARMv7 (use fixed-width types, `float` rather than `double` in hot loops because NEON does not vectorise double); the heap rule can be relaxed to "no allocation in the per-sample path". Open: the H3 has USB 2.0 host ports only; HackRF and RTL-SDR work there, the LimeSDR Mini v2 uses a USB 3.0 interface chip (FT601) and may not run on USB 2.0 or only at a reduced rate: to be verified before the board is planned as transmitter host.

## Prerequisite found in the reference: the interleaver is NumPy-specific
`modem.fec.interleaver(n)` is `np.random.default_rng(12345).permutation(n)`: the permutation depends on NumPy's generator and shuffle algorithm and differs for every codeword length n, so a C++ implementation cannot reproduce it, and an air interface must not be defined by a library call. Before porting, the interleaver needs a language-independent definition (for example a Fisher-Yates shuffle driven by a specified 32-bit generator with documented constants and seed, or a structured permutation) and a re-check that the PER curves do not change; the Python reference, the tables in the tests and the documentation (`docs/frame-v1.md`) are then updated. Everything else on the air interface (generator polynomials, puncturing patterns, Gray maps, Frank sequences, PRBS polynomials, CRCs, header layout) is already defined by formula or table.

## Proposal to react to (draft rules, not decided)
1. Standard C++17 (C++20 only if the chosen toolchains support what is used). Compiler warnings as errors (`-Wall -Wextra -Wpedantic -Wconversion -Wshadow`), clang-tidy and cppcheck in the build, sanitizers (ASan/UBSan) in the tests.
2. The receiver core is a separate library without operating-system, I/O, threading or logging dependencies; drivers, files and threads live in thin adapters. A C interface (`extern "C"`) around the core for Python and other callers.
3. No exceptions and no RTTI in the core; errors are returned as values.
4. No dynamic allocation in the real-time path: buffers are fixed-size (`std::array` or a fixed-capacity container) or allocated once at initialisation; no recursion; bounded loops.
5. No virtual dispatch in per-sample or per-bit code; modes (constellation, rate, symbol rate) as template parameters or `constexpr` tables so that the compiler can unroll and vectorise; trellis, puncturing and demapper tables generated at compile time (`constexpr`) or by a script into headers.
6. Fixed-width integer types; explicit saturation arithmetic for the Viterbi (8-bit LLRs, 16-bit path metrics with normalisation); float or fixed point in the demapper and equalizer to be decided with the target.
7. Verification against the Python reference with bit-exact test vectors (encoder, interleaver, puncturing, Viterbi on fixed LLR input, header and CRC) and AWGN PER checks at the simulated thresholds; the C++ tests run in the same CI as the Python tests (CTest with a small test framework).
8. Intrinsics (NEON/SSE) only after the portable version works, isolated in separate files behind the same interface.

## Questions for the owner
1. Which rules do you want to follow (your own list, or a published standard such as MISRA C++:2023, the C++ Core Guidelines, AUTOSAR C++14 or JSF AV)? Please supply the document or the list.
2. Target platform: decided (NanoPi NEO Core, see above). Still open: is any hard real-time deadline needed beyond keeping up with the sample stream on Linux?
3. Floating point or fixed point on the target; is use of the standard library (containers, algorithms, `<complex>`) allowed in the core?
4. Build system and toolchain preferences (CMake, compilers, cross-compilation), formatting rules (clang-format file).
5. Licence of the C++ code (see the repository licence question).

## Owner's decisions 2026-10-29 (planning update 31)
* Target confirmed: NanoPi NEO Core (Allwinner H3). Runtime: Python application plus a native C++ module (CPython wrapper), control logic in Python. Product goal: KISS-compatible TNC (`docs/product-kiss-tnc.md`).
* Rules: the colleague's draft (`docs/cpp-port/style-guide-draft-20261018.md`) answers question 1 of this ADR but is under review (`docs/cpp-port/review-20261029.md`); where it differs from the draft rules above it will replace them once agreed. The interleaver prerequisite of this ADR is done (ADR 0018); the draft guide still uses the old NumPy one and must be corrected.
* Status stays open until the colleague has answered and the rules are rewritten here. Preparation in Python and on the board (tasks 0034 and 0035) may proceed; no production C++.

## Study results 2026-10-30 (task 0034, planning update 32)
`docs/cpp-port/precision-study-20261029.md`, `docs/cpp-port/review-addendum-20261030.md`: float32 is enough for the whole receiver except a stream-index phase (block rotator, double anchor per block) and a whole-input cumulative sum (window sums); the Viterbi should be 8-bit LLRs with a per-codeword scale and int16 path metrics (loss at most 0.018 dB); the real-time load is the idle burst search, not the decoder, so the search is made cheaper in Python first (task 0036) and the port follows that definition. These replace the draft rules 6 (float or fixed point "to be decided") above.

## Update 2026-12-15 (task 0093, planning update 81)
Control logic stays in Python, **except the work inside an exchange's turn-around** (the receiver's ACK first, then the sender's side with the TX/RX switching, listen-before-talk and the timing of gain changes): that moves into the C++ `BurstTransceiver` (porting guide 7, `docs/cpp-port/design-note-receiver-ack-20261212.md`).
