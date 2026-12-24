# Reply to the review of the C++ style guide (`review-20261029.md`)

From the author of the guide, 2026-10-30. The draft of 2026-10-18 is replaced by two documents:
`cpp-style-guide.md` (general language and style rules, firm) and `porting-guide.md` (translation of this repository,
living document). Both were checked against commit `9cc018dd73`.

## Answers to section 7
1. **Commit and ADR 0018.** The draft was written against a snapshot of the repository of 2026-10-17 that still had the
   NumPy interleaver; ADR 0018 was not known. The new documents were checked against `9cc018dd73`.
2. **Reason for the custom `String`.** Properly formatted error messages need dynamic strings; allocation and speed do
   not matter on an error path, because a call that reports an error to Python is no longer real time. The class will
   also be used later for configuration data and reporting, and it avoids `std::string`. The flexible array member is
   gone: the bytes are located behind the header by the struct's size, so `-Wpedantic -Werror` stays on.
3. **Firm requirements and preferences.** The general style guide is firm. The porting guide is less so, because things
   will come up during the translation that cannot be foreseen now.
4. **H3 / Armbian toolchain.** No experience yet; the board spike (task 0035) will show.

## How the review's points were handled
- **Section 1 (facts) and the work order:** the guides no longer contain module lists, constants, capacity tables, the
  interleaver algorithm or a work order. The repository is the source of truth; constants are generated from the Python
  code with a drift test (porting guide 3). The guide now says how to translate; what to port in which order is the
  porting agent's task.
- **3.1 streaming:** the first C++ version translates the block processing of the Python prototype closely; the
  architecture must allow streaming, which follows as the next step (porting guide 7).
- **3.2 absolute counters:** 64-bit for absolute positions; integer widths in general chosen by need.
- **3.3 real-time budget:** data-driven, from tasks 0034 and 0035.
- **3.4 scope:** translation decisions, recorded as open questions in the porting notes.
- **4.1 String:** kept, see answer 2.
- **4.2 Eigen:** start with Eigen and PFFFT to keep the code concise; hand-written replacements later, only when
  measurements show they pay.
- **4.3 float vs double:** float first, wider only where needed; the float32 study of task 0034 is the current evidence.
- **4.4 auto-vectorisation:** no SIMD code of our own; the flags are decided after the board spike.
- **4.5 allocation guard:** dropped. Our code does not call `new` or `malloc` in processing; we do not try to verify
  that dependencies never allocate, because we cannot.
- **4.6 build:** as simple as possible (Makefile, shell or Python script, no CMake); native or cross-compiled is decided
  with the board spike; vectorised code is tested on the target.
- **4.7 language subset:** reasons are now stated in the style guide. Our own `operator[]` is allowed on `Buffer`,
  `Span` and `String`; other operator overloading is not used.
- **4.8 fixed-point Viterbi:** deviations from the Python arithmetic are allowed when a validated Python model exists,
  as `sim/viterbi_int.py` does.
- **4.9 verification criterion:** decided in the translation task; bit equality is unrealistic.
- **4.10 robustness:** important; a requirement of the next steps, kept small until the prototype has been recreated.
