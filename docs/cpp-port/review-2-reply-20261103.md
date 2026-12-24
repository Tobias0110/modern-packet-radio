# Reply to the second review (`review-2-20261102.md`)

From Matthias, 2026-11-03, for Tobias (project lead and owner) and the planning assistant. Both documents are updated:
`cpp-style-guide.md` and `porting-guide.md`, written from the viewpoint of commit `d5d553d8f5` on `main`.

## Purpose and limits of the two documents
Tobias asked Matthias to lay out the style guide and the framework for porting the Python prototype to C++; Tobias then
starts the porting on his side. The two documents are that framework:
- **`cpp-style-guide.md` is a specification**: the language subset, the base data types and the containers. Setting it is
  our responsibility, and changes need only our approval. The porting agent works within it. (The review's "changes only
  by the agreement of both of you" is therefore corrected: the style guide is ours to keep; we welcome proposals.)
- **`porting-guide.md` is guidance**: general strategies, rules across groups of subsystems, things to look out for. It
  is not a plan and does not prescribe how individual functions are ported; the porting agent has the detailed context
  for that. Details we know now are kept as marked **Pointer** or **Hint** paragraphs, not as rules.
- **Project-specific decisions are out of scope** for both documents: the equivalence criterion and test tolerances, the
  performance budget in numbers, test data. They are listed below for Tobias.
- Both documents will always be somewhat out of date, which is why they stay at the level of larger structures. The
  porting itself starts from the current `main`.

## Answers to section 4 of the review
1. **Reference.** Yes: each porting task starts from the head of `main` and records its commit; `docs/cpp-handoff.md` and
   the ADRs specify the stages they describe; the vectors under `sim/vectors/` are the first tests (porting guide 2).
2. **Instance objects.** Yes. The binding exposes a Python type that wraps one C++ modem instance; the former module
   functions are its methods. Any number of instances can exist in one process, and they **share nothing**: their object
   graphs are completely separate, with no global mutable state (only C library resources such as `stderr` are common).
   The GIL is released around processing, so instances can run on different Python threads; one instance refuses a
   second concurrent call (style guide 7).
3. **Equivalence criterion and field excerpts as test input.** Out of scope for the documents; a decision for Tobias
   (below).
4. **Cross-compilation.** Yes, cross-compilation is the build route (porting guide 8).
5. **Updating the porting guide.** Both documents are ours, so the agents do not edit them. The porting guide is the
   seed of a document the project keeps itself (for example `cpp/PORTING_NOTES.md`), which the agents update as the
   porting proceeds; where they find our guide wrong, they record it there and report it to us (porting guide 1.1).

## How section 1 of the review was handled
1. **Out-of-date reference.** Handled by the reference rule of answer 1. The documents no longer describe individual
   stages, so they cannot pin an outdated version of one.
2. **Equivalence criterion.** For Tobias. The documents require comparison hooks per stage and an end-to-end comparison;
   the criterion is not ours to set. Bit equality of floating-point DSP is not expected.
3. **Performance budget.** The direction is in the porting guide: single-threaded first, one instance on one core keeps
   up with the worst-case input stream with headroom (the worst case is not necessarily the highest data rate: in the
   Python receiver it was the burst search on noise); faster is better in later rounds. The numbers are for Tobias.
4. **Instance objects.** Done (answer 2).
5. **Allocation check.** Not adopted, and here is the reasoning in full. The rule is a call-graph rule: code on the
   processing path does not call `new` or `malloc`, and calls no function that does, including the calls we make into
   libraries (they are used only in their documented non-allocating ways). This splits the code into allocating set-up
   code and processing code that reads like microcontroller code, which is the goal. The rule is trivial to comply with
   and easy to check by reading the code (also by a review agent), so no run-time counters are needed. We do not verify
   the internals of Eigen or PFFFT, because we cannot (style guide 3).
6. **Warnings against third-party code.** Adopted: our code always builds with the strict flags; third-party code is
   compiled with the strictest flags it reasonably allows, and its headers (and `Python.h`) are included as system
   headers (style guide 2.1).
7. **Streaming.** Agreed that it is a product requirement. We propose to design and test streaming **in the Python
   prototype first** and then port it, so that no new architecture is invented during the translation. We checked the
   prototype: `rx_v1.receive` processes whole blocks; some building blocks already have a streaming form or a written
   streaming specification (search decimator and rotator, edge overlap rule, blanker medians and delay line), but the
   orchestration (burst state across blocks, codeword-by-codeword decoding while a burst arrives) has none. The porting
   guide states that **the first C++ version, a close translation of the block receiver, cannot serve the TNC's radio
   ACK**; streaming is the next concern after it (porting guide 7).

## Section 2 of the review
- **Eigen on the board:** with cross-compilation the board does not have to compile Eigen.
- **Sanitizers and Python:** adopted: C++ unit tests run under the sanitizers on the development machine; Python tests use
  the normal build.
- **`-fcx-limited-range` and NEON flags:** flags that relax floating-point semantics are decided per measurement, after
  checking whether the algorithm depends on what they give up.
- **What Python needs from the module:** referenced as a pointer to `docs/tnc-design.md` sections 5, 6 and 6a.

## Section 3 of the review
Noted. The containers and the language subset stay as specified; if experience with the first translated module shows
a problem, we revise the style guide.

## Decisions for Tobias
Please prompt Tobias to decide these before the porting starts; the documents deliberately leave them open:
1. **Equivalence criterion** between the Python and the C++ implementation: per-stage tolerances and the end-to-end
   criterion (the review proposes measured 10 % PER thresholds within +-0.1 to 0.15 dB and field-recording burst counts
   within 0.1 %).
2. **Test data:** may short excerpts of field recordings (own transmissions only) be used as C++ test input, and are they
   kept in git or outside it?
3. **Performance budget:** the headroom on one core and the latency figures that count as "real time" for the product
   (the review proposes placeholders; they belong to Tobias's plan, corrected after the board spike).
4. **Streaming in Python first:** when the streaming receiver is designed and tested in the prototype, relative to the
   start of the close translation.
5. **The first C++ version without radio ACK:** confirm that a close port of the block receiver is acceptable as the
   first milestone.
6. **Board spike (task 0035):** update it to the cross-compilation route.
7. **Open interface questions** formerly listed in the porting guide: the receiver sample rate and the input sample
   format at the module boundary.
