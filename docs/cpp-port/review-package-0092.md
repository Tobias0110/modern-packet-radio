<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0092 A, B, M (receiver DC removal, the 1024-sample block, your answers of 2026-12-12)

For Matthias. Task `tasks/0092-update80-rx-dc-removal-block-1024-test-time-memlock-calibration-notes.md` sections A, B and M.
- The guides are style guide 3.5 and porting guide 3.3; neither was edited, nor `testing-framework-reference-impl/`.
- Base: `21bcf4e`.
- `cpp/src/` changes in `rx/` only: a new stage `rx/dc_remover.*`, a column variant of the equaliser's selection in `rx/equalizer.*`, the payload stage of
  `rx/demodulator.*`, `burst_read_end()` moved into `rx/demodulator.*`; two `forward.h` entries; one generated constant (`RX_DC_FIT_TOL`).
- The waveform, frame v1 and the native protocol do not change. **Redundancy check:** no protocol field changed.
- Sections M.2 (the worker-mode check of the update-79 V3b) and M.3 (the 3-check difference armhf / AArch64, the armhf cross-test) were run by another
  agent of the same task in its own worktree; their results are in that agent's section of this package (added by the main session), not here.

Reused: `analysis/rx_dc_line_0091.py` (the DC simulation, extended), `analysis/demod_port_0075.py` (differential checker, two switches added),
`cpp/tools/tx_burst_hash`, `HeaderSweep` / `LayoutSweep`, `a1_bench` (worker mode), the vector suite, `review-package-0091.md` (form).
New: `analysis/rx_dc.py` (the Python reference of the stage), `cpp/src/rx/dc_remover.{h,cpp,test.cpp}`, `cpp/tests/dc_vectors.{h,cpp}` (checker of the kind
`dc_removal`), `cpp/tests/vectors/dc_removal.json` and its generator `tools/gen_cpp_dc_vectors.py`, `cpp/tools/dc_env.h`, `tests/test_rx_dc_0092.py`, this package.
Results: `analysis/results/update80_0092/dc_removal.md` (the acceptance numbers; this package gives the design and the code questions).

| commit | what |
|---|---|
| `30bf19b` | Python reference: `analysis/rx_dc.py`, `rx_v1.DC_REMOVE` / `DC_FIT` (default off), the DC regressor of the pilot pass, `rx_dc_line_0091` `wander` / `run92` / `report92`, the checker switches |
| `f51b50d` | C++: `rx/dc_remover`, `eq_train_select_column`, `Demodulator::set_dc_fit`, the chain's gate and calls, `MODEM_DC*`, vectors and tests; `RX_BLOCK_DEFAULT = 1024`; `burst_read_end()` into `rx/demodulator.h` |
| `d4ae4d6` | the stage's start-up from the quietest chunk; the DC column's own tolerance `DC_FIT_TOL` / `RX_DC_FIT_TOL` |
| `983f0cd` (main session's commit) | carries this task's fix of `tests/test_hat_0090.py::test_decode_of_fake_captures`: the C++ receiver now gets half of the uncorrected fake-leak bursts through, the test asserts that the leak hurts (C++ worse than corrected, Python > 0.5) |
| (this package) | the review package, `dc_removal.md` and the small result files |

## A. The receiver DC removal

### A.1 What the stage does (`rx/dc_remover.h`, reference `analysis/rx_dc.py`)
- **Owner's design:** no high-pass filter (the single carrier sits at the LO and has energy at DC). (a) A slow estimate taken only over samples that no burst
  covers, subtracted before the detectors; (b) one complex constant per burst in the equaliser's solve.
- **(a), the stage.** The core-rate stream is cut into chunks of `DC_CHUNK = 1024` samples (4.5 ms). Per chunk the stage keeps the sum of the samples after
  the blanker and the sum of the estimate it subtracted from them; their sum over 1024 is the chunk's raw mean (a blanked, zeroed sample then counts as "equal
  to the estimate", it neither pulls nor pushes). The caller marks ranges (`exclude(lo, hi)`) and moves a frontier (`commit(frontier)`): a complete chunk
  that ends before the frontier is folded into the estimate when no range covers it, else skipped.
  - Fold of the k-th chunk mean m: `est += w (m - est)`, `w = max(1/k, 1/DC_TAU_CHUNKS)`: the plain mean of the first chunks, then the exponential average
    with `DC_TAU_S = 2 s` (`DC_TAU_CHUNKS = 442`).
  - **Start-up** (nothing folded yet, about the first 0.12 s): the raw mean of the quietest complete chunk so far (smallest raw variance). A burst raises a
    chunk's variance, a constant line does not. (The first version took the ungated mean of the first 4 chunks; a burst at the stream start then pulled the
    estimate, 1.7 dB of header SINR on one short test recording. Changed in `d4ae4d6`.)
  - A ring of `DC_RING = 2048` chunks (9.3 s); a frontier held back longer drops the oldest chunk unfolded (`DcStats::dropped`).
  - Numerics as the reference: the estimate and the sums complex double, the subtraction float (`x - complex<float>(est)`).
- **The gate (`cpp/tools/rx_chain.h`, header comment):** from what the chain already knows, no new detector:
  - every owned power edge: `[edge - 4096, edge + 8320)` (8320 = preamble + header: whatever the edge becomes);
  - every search candidate: `[min n0 - REFINE_WINDOW_BEFORE - 4096, max n0 + HDR_SAMPLES + RX_PAD)`;
  - every burst whose header stage ran (status not `NO_HEADER`): `[start - 4096, start + (header_ok ? burst_samples : 8320) + 4096)`;
  - **the frontier** = `min(4 (scan_a + W) - 4096, earliest pending candidate - REFINE_WINDOW_BEFORE - 4096)`: no edge before it is still unknown, and no
    pending candidate's samples are passed. At scan 10 ms this lags the stream by about 26 chunks (118 ms).
  - Order in `process_block`: adapter -> `dc.subtract` (in place) -> blanker -> `dc.accumulate` (the blanker's output) -> filter, scan, decode -> `dc_commit`.
    In worker mode the RX thread's probe gives the burst range, so the worker never touches the stage (no shared state).
- **(b), the DC regressor (`Demodulator`, payload stage).** In the payload retraining (the pilot pass), one more column: `u_i = exp(-j wdc pos_i)`,
  `wdc = 2 pi cfo / FS` (a DC at the receiver is a tone at -cfo after the derotation), divided by the tracked gain on the pilot rows like the rows themselves.
  It goes through the same leave-one-out choice as the existing constant (`eq_train_select_column`, PRESS factor `1 + RX_DC_FIT_TOL`, 0.1 like
  `EQ_CONST_TOL`; a lower value halves the penalty of the measured product line and costs up to 0.05 dB on a DC-free stream: an owner's choice, `dc_removal.md`
  section 3). If chosen, the DC
  value `c = -d / beta` (d: the column's weight, `beta = sum_k w_k exp(-j wdc tau_k)` over the taps) is removed from every later regressor row
  (`dc_clean`), so the tracking and V3b run unchanged on clean rows.
- **Switches:** `RX_DC_REMOVE_DEFAULT` (`rx/dc_remover.h`) and `RX_DC_FIT_DEFAULT` (`rx/demodulator.h`), both `true`; `Demodulator::set_dc_fit(bool)`. The
  tools read `MODEM_DC=0|1` (both parts), `MODEM_DC_STAGE`, `MODEM_DC_FIT` (one part each; `cpp/tools/dc_env.h`); `demod_port_check` follows
  `DEMOD_PORT_DC_FIT` (both sides of the checker). The Python receiver's `rx_v1.DC_REMOVE` / `DC_FIT` stay off (see A.5, deviation 3).

### A.2 Where the stage lives (the question for you)
- **Proposal and lean (planning lean too): a library stage with a state object in `rx/`, which is what the code is now.** `DcRemover` is a DSP instance
  (create() sizes the ring, no allocation after it, no I/O, no threads); the chain tool only computes the ranges and the frontier from what it knows and calls
  `exclude` / `commit`. The `Modem` layer will own the same behaviour by calling the same object; only the gate (which ranges, which frontier) is chain
  logic, and it moves with the chain into the `Modem` layer's RX subsystem.
- The alternative, `dsp/`, fits a stage without receiver knowledge; this one needs the burst ranges, so `rx/` reads better. The alternative of keeping it in
  the chain tool would leave the `Modem` layer to re-implement it.
- **Open for you:** whether the gate computation (the four `dc_*` helpers of `rx_chain.h`, 30 lines) should move into `rx/` as a small "gate" function next to
  the stage now, or with the chain when the `Modem` layer is built. Lean: with the chain.

### A.3 The time constant
`DC_TAU_S = 2 s`. Data and reason in `dc_removal.md` section 2: on the HAT's captures (L, 150 kS/s) the estimator's residual against the 100 ms centred mean is
-97..-100 dBFS for every tau from 0.03 to 5 s in the TX-off and driver-off states (15-17 dB below the in-channel noise of -83 dBFS). The lag of the frontier
(118 ms) and the line's 1/f wander set that floor, not tau. Within that flat range the longer tau is taken: an ungated signal (a burst the gate does not know)
moves the estimate by its length over tau; 2 s is the owner's "a few seconds"; the white-noise variance of the estimate is -133.6 dBFS (negligible).

### A.4 Cost
- Per sample: 2 float subtractions (subtract) and 2 double additions (accumulate); a few operations per chunk; during the start-up also the raw sum and power.
- PC, `a1_bench --fast --worker-core -1 --cases idle --span 30`: RX thread 0.0669 -> 0.0673 of a core (+0.0004, two runs each).
- **Pi estimate:** about +0.001 of core 3 on A1 (0.318 / 0.321 today, limit 0.95). The Pi check is the main session's.
- The DC regressor doubles the trainings of the pilot pass (4 -> 8 candidates): data decode +2.3 to +2.6 % on the PC (`a1_bench --fast`, 10:7936:0 33.7 -> 34.5 ms,
  0:7936:0 152.1 -> 155.8 ms, 6:512:0 5.37 -> 5.48 ms; ACKs unchanged, no payload).

### A.5 Deviations and interpretations (A)
1. **(b) is a constant in the burst-average solve plus row cleaning, not a regressor inside each V3b window.** The task says "one complex constant regressor in
   the V3b solve (and in the burst-average solve of the V3b-off path)". The constant is fitted once in the burst-average retraining (whose taps are V3b's ridge
   prior) and removed from the rows; V3b then sees clean rows. Reason: one definition for both paths, V3b unchanged (its vectors and specification stay
   valid). Consequence: a DC that moves within a burst is not followed (dc_removal.md section 3 shows what that costs in state C).
2. **The header stage and the clock grid have no DC fit.** The stage (a) has removed the slow part before them; the header is 260 symbols.
3. **The C++ defaults are on, the Python defaults off.** `RX_DC_REMOVE_DEFAULT` / `RX_DC_FIT_DEFAULT` are `true`; `rx_v1.DC_REMOVE` / `DC_FIT` are `False`.
   The Python receiver is the reference of seven vector generators (`gen_cpp_rx_decode_vectors.py`, `gen_cpp_rx_vectors.py`, ...) and of many short-recording
   tests; switching it on changes those outputs (short recordings get a stage estimate from a single chunk). The C++ vector set passes with the C++ switches
   on, which is the "DC-free stream changes no outcome" check. Flipping the Python default is left for the owner (open point).
4. **The stage is not split-invariant** (porting guide 6: "any split of the input gives the same output"): the estimate changes at the caller's commits, so
   the subtracted value depends on when the chain commits. The vector file therefore records the call script (subtract / accumulate / exclude / commit with
   their arguments) and the checker replays it; every value is bit-identical (worst 0).
5. **The tools read environment variables** (`MODEM_DC`, `MODEM_DC_STAGE`, `MODEM_DC_FIT`, `DEMOD_PORT_DC_FIT`): tool code, as `MODEM_V3B`.
6. **Stack array** `Cd wfit[RX_NT_PAY + 1]` in the payload stage (the selection's weights with the column), 16 x (RX_NT_PAY + 1) bytes, below the 512-byte
   guideline; the weights are copied into the existing `w`.
7. **No new `DemodStatus`, no new `StageId`:** the column fit is timed in the existing retraining stage; `dc_clean` in `PAY_EQ_ROWS`.
8. **`DcStats::late`** counts ranges registered after their chunks were folded (the frontier was ahead of what the chain knew); it is a statistic, not an
   error. It is 0 in the vector cases and in the modem_server test.

## B. Scan 10 ms with 1024-sample blocks
- **The default:** `RX_BLOCK_DEFAULT = 1024` in `cpp/tools/rx_chain.h` (5.3 ms at 192 kS/s; 4096 until 2026-12-13); `modem_server` (`ModemServer::Config`)
  and `a1_bench` (`Options`) take it from there, their usage texts say 1024. The i2s tools have no RX block (ALSA periods only). `RX_SCAN_MS_DEFAULT` stays
  10 ms. The harness rule `sim/iqloop/medium.py::IqEnv._find` is unchanged. Not changed (main session): `sim/iqloop/run.py` and `sim/iqloop/server.py` still
  default to block 4096 / scan 100 ms for their own runs, `tools/loop_table.py` has its own `--table1-scan`.
- **Not a block count:** two retries in `decode_service` wait 4096 core samples (`p->need = rx.y_count + 4096`, 18 ms; a truncated payload estimated too
  early, a header not yet found). The comment said "the next block"; at 1024 it is about 3.5 blocks. The number is unchanged (a change of it changes
  decode timing; left for the trigger research).
- **Goodput:** the owner's decision rests on update 79's +1.05 kbit/s median per row of the product table; the before / after rows are the main session's.

### B.1 Where the events are produced
- `cpp/tools/rx_chain.h` `decode_service()` is the only place that ends a candidate: `HEADER_ONLY` and `PAYLOAD_DECODED` call `host.result(...)`;
  `HEADER_FAILED`, `PAYLOAD_TOO_LONG`, `PAYLOAD_BAD_FIELDS` and the five `*_NOT_TRAINABLE` / `*_POSITIONS_OUTSIDE` / `*_NOT_ESTIMABLE` causes call
  `host.unfinished(...)`; `NO_HEADER` is retried once 4096 samples later, then dropped without an event.
- In `modem_server` both host calls go to `ModemServer::event()` (`cpp/tools/modem_server.h`), which queues one event per call for the next `RX_FEED` reply.
  In worker mode (`a1_bench`) the worker's result reaches the same host functions.
- **Why 1024 gives two candidates where 4096 gave one:** `add_candidate()` merges a new candidate with the last *pending* one (`BurstSearch::merge_candidate`,
  `SEARCH_MERGE_DISTANCE` = 2048 samples), and drops it as "the same burst again" when it lies within the merge distance of `last_done_n0`. At 4096 the first
  candidate was still pending when the scan reached the second edge (the decode waited for the block), so the two merged. At 1024 the first candidate's
  header stage runs as soon as `n0 + HDR_SAMPLES + RX_PAD` is in the stream, before the scan has passed the second edge. A `HEADER_FAILED` neither sets
  `busy_end` nor `last_done_n0`, so the later candidate is a new one and decodes.
- **Would a merge across `process_block` calls remove it at the source?** The merge already works across calls, but only against a pending candidate. Two
  ways would remove the case (analysis only; the change belongs to the trigger research):
  1. hold the decode of a pending candidate until the scan has passed `max n0 + SEARCH_MERGE_DISTANCE` plus the ranking look-ahead: the 4096 behaviour back,
     at a latency cost on every burst (up to about one scan step plus the look-ahead, which the ACK would carry);
  2. **hold only the `HEADER_FAILED` event** (the lean): keep the failed candidate for the merge distance; a new candidate within it is merged with it and
     decoded once, and the event `HEADER_FAILED` is emitted only when no merged decode follows. Successful bursts pay nothing; the superseded event never
     reaches the consumer, so the event rule of section B becomes unnecessary.
  Neither touches a burst whose second candidate lies beyond the merge distance (a power rise in mid-burst whose search finds another preamble position);
  then `busy_end` of the decoded burst is the guard, as today.

## M. Your answers of 2026-12-12 (`reply-20261212.md`)
- **M.1, answer 3 (`burst_read_end` into `rx/`):** done in this task. Update 79 had `payload_read_end(p0, n_symbols, sps)` in `rx/demodulator.h` and the
  tool's `burst_read_end(const BurstResult&)` called it, but still built the arguments (the header offset, the burst-sample count) and the header-only end
  (`start + burst_samples + RX_PAD`) itself. Now `int64_t burst_read_end(const BurstResult&)` is declared in `rx/demodulator.h` after `BurstResult`, defined in
  `demodulator.cpp` next to `payload_read_end` (using the demodulator's `HEADER_ROWS`), and `rx_chain.h` only calls it (two calls in `decode_service`); the
  tool's copy is deleted. The boundary test of update 79 (`demodulator.test.cpp`, "payload_read_end is the first stream length ...") now checks
  `burst_read_end(r)` against `payload_read_end` directly, besides the exact-end / one-less decode. The expression is unchanged (pure move: the 597 TX burst
  hashes, the vector set and `a1_bench` in worker mode are unchanged).
- **M.2 (point 4, worker path):** for the A + B code of this task, `a1_bench` in worker mode, ASan build on the PC: every data and ACK burst decodes in all
  18 default cases (section V of `dc_removal.md`). The update-79 V3b run: see the other agent's section.
- **M.3 (point 5):** the other agent's section.

### Your three open questions of package 0091 (repeated, still open)
1. **The memory bound of a default `Demodulator`:** 20 MB in the test, 18.69 MB used. **The 20 MB has no source in the documents** (nor had the old 16 MB):
   it is a budget question for you. Should V3b's prefix sums be float, or computed per window, to get under 16 MB? Lean: keep double (the vector tolerances
   were set with it) and set the bound from the product's memory budget once the `Modem` layer exists. This task adds the column `dc_col` (one complex double
   per training and pilot row, a few kB).
2. **The V3b default** is a hand-kept constant in `rx/v3b.h`. Should it become a setting of the `Modem` layer, like the scan defaults? Lean: yes, at the
   `Modem` layer; until then the constant. The same question now applies to `RX_DC_REMOVE_DEFAULT` and `RX_DC_FIT_DEFAULT`.
3. **The hand-over bound** (package 0091 question 3, from 0090): your answer 3 is done (M.1 above). Kept open only for your confirmation that the moved
   function is what you meant.

## Verification
See `analysis/results/update80_0092/dc_removal.md` (numbers) and the hand-off. In short: vector suite incl. `dc_removal.json` (bit-identical stage, column
fits nv 6.6e-16 / weights 1e-14); `DcRemover` suite; the `ModemServer` line test (passes with `MODEM_DC=1`, fails with `MODEM_DC=0`); `modem_tests --skip slow`
release 328 / 0 / 13; the 597 TX burst hashes identical; the differential checker 3000 (seed 75077, chunk 20) and 300 ASan (seed 75078, chunk 10) PASS with
the DC regressor off and on, with identical counts on DC-free cases; `HeaderSweep` / `LayoutSweep` slow `--data-cases=3000` before / after: 2 passed, 23701
checks each, identical text.
