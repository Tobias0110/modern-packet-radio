# C++ port: documents and status (2026-11-02)
| File | What | State |
|---|---|---|
| `style-guide-draft-20261018.md` | Style guide and porting guidance from the owner's colleague, stored as received (banner added) | under review, stale in places, **do not implement from it yet** |
| `numpy_permutation_reference.py` | (deleted 2026-12-02, task 0081: obsolete since ADR 0018, Matthias `reply-20261126.md`; the earlier review packages 0070 and 0072 and his `review-20261029.md` / `style-guide-draft-20261018.md` still name it as history) | |
| `review-20261029.md` | Review by the planning assistant: facts to correct, architecture gaps, discussion points, what to keep, questions to the colleague | sent to the colleague by the owner; the answer is expected in a few days |
| `review-addendum-20261030.md` | What the measurements of task 0034 and the NanoPi notes change in the review; for the colleague together with the study | for the colleague |
| `cpp-style-guide.md` | **C++ style guide** (firm), from the colleague, 2026-10-30; replaces the draft | accepted as the basis (owner, 2026-11-02) |
| `porting-guide.md` | **Porting guide** (living document), from the colleague, 2026-10-30; checked against commit `9cc018dd73` (out of date, see review 2) | accepted as the basis with seven changes before porting starts; **reference decided (owner, 2026-11-02): head of `main` plus `docs/cpp-handoff.md` (and the ADRs), not `9cc018dd73`** |
| `review-reply-20261030.md` | The colleague's answers to the first review | received 2026-11-02 |
| `review-2-20261102.md` | Second review: seven points to fix before porting starts, spike items, questions | for the colleague |
| `precision-study-20261029.md` | Task 0034: operation counts, float32 study, quantised Viterbi | done |
| `nanopi-preparation.md` | What the owner prepares on the NanoPi NEO Core so that the feasibility spike (task 0035) can run | for the owner |
| `../product-kiss-tnc.md` | Product goal (KISS compatible TNC) and the staged plan | proposal |
| `precision-study-20261029.md` | task 0034: operation counts per second of input, float32 study, quantised Viterbi | done 2026-10-30: float32 everywhere is enough with a double-anchored block rotator for the CFO phase and window sums instead of a whole-input cumsum; 8-bit LLRs + int16 metrics lose nothing measurable; the search dominates the load |
| `spec-readiness-20261104.md` | Task 0053 item 4: per stage where it is specified, constants, vectors, gaps, equivalence class (bit-exact / tolerance); decisions needed | done 2026-11-04 (clock-grid row completed by item 8); vectors in `../../sim/vectors/stages/` (`tools/gen_stage_vectors.py`) |
| `module-interface.md` | Task 0053 item 6: the receiver as stage objects (state, history, latency, block-independence measured on the Python reference, where codeword-by-codeword delivery happens) and the C-like module interface draft (create / destroy per instance, hardware profile, push / pull events, TX build) with open questions Q1-Q12 for the colleague | draft 2026-11-04, for the colleague |
| `../../cpp/generated/modem_constants.h` (+ `.json`) | Task 0053 item 5: protocol constants generated from the Python sources by `tools/gen_cpp_constants.py` (183 constants in 11 groups); drift test `tests/test_cpp_constants.py`; the block-independence experiment is `analysis/block_independence_0053.py` | generated, committed |
| `performance-budget.md` (+ `.json`) | Task 0053 item 9: the review 2 point 3 placeholders as numbers with pass / fail criteria for the spike, Python measurements, A7 load estimate per stage (assumed NEON throughput, to be measured) | for the owner (a changed number needs the owner) |
| `../../cpp-spike/` | Task 0053 item 10: spike benchmarks (FFT naive / PFFFT, FIR, Viterbi, linear algebra, pipeline proxies, -ffast-math, -fcx-limited-range, Eigen vs plain), Docker cross-compile image, build / run scripts, results parser against the budget | ready; waits for the board |
| `review-2-reply-20261103.md` | The colleague's reply to review 2 (v3 documents, answers, seven decisions for the owner) | received 2026-11-03; `cpp-style-guide.md` and `porting-guide.md` above are the v3 versions; **Matthias owns both** (owner, 2026-11-04) |
| `decision-sheet-20261104.md` | The seven decisions mapped to what exists, proposed answers to Q1-Q12 of `module-interface.md` | for the owner (nothing decided until marked) |
| `reply-to-matthias-20261104.md` | Short reply to the colleague with the decisions | draft for the owner to send |
| `../nanopi-board-procedure.md` | Proposal: ssh access of Claude Code to a running test board, modelled on the sim box | proposal (task 0054 item 6) |
| `board-spike-*.md` | result of task 0035 | waits for the NanoPi |
| `cpp-style-guide.md` 3.7, `porting-guide.md` 3.5 (Matthias, 2026-12-12; task 0093) | Current guide versions: style guide 3.7 (7.2 the `BurstTransceiver` layer, 7.3 the binding), porting guide 3.5 (section 7 the cut between C++ and Python; the old sections 7-9 are now 8-10) | binding from planning update 81 |
| `design-note-receiver-ack-20261212.md` | Matthias's design note: the cut at the exchange, step 1 (the receiver's ACK), the rename `Modem` -> `BurstTransceiver` (9.4 occurrences), the documents to bring in line (10) | read-only; accepted as the basis (owner, 2026-12-15, decision sheet section 39); work in task 0093 |
| `burst-transceiver-requirements.md` | The requirements for the `BurstTransceiver` layer (renamed from `modem-layer-requirements.md`, items 8-10 added) | list kept by the project |
| `reply-20261212.md` | Matthias's reply of 2026-12-12 to review package 0090 (scan 10 ms, 4096-sample blocks; worker-path verification rule) | received |
| `review-package-0093.md` | Task 0093 review package for Matthias: the address with the SSID in `frame/`, the rename, what guides 3.7 / 3.5 change for the existing code | for Matthias |

Decisions of the owner, 2026-10-29: target **NanoPi NEO Core (Allwinner H3, 4 x Cortex-A7, USB 2.0)**; runtime = **Python application + native C++ module** (the control logic stays in Python); the first usable version is a **KISS-compatible TNC** (`docs/product-kiss-tnc.md`); the work continues while the colleague answers: precision study and operation counts (task 0034, Python), board feasibility spike (task 0035, after the board is prepared). No production C++ is written before the guide is revised and ADR 0017 is rewritten as the agreed rules.
The interleaver is **ADR 0018** (`modem/fec.py`, vectors `sim/interleaver_vectors.json`), not the NumPy permutation of the draft.

Open before any production C++: the colleague's answer; the owner's decision on burst search v2 (task 0036 done, ADR 0025 proposed; the port follows the accepted definition); the board numbers (task 0035, on a separate SD card); the front-end decision.
