<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0091 V (V3b in C++, the read-end function of the payload segment)

For Matthias. Task `tasks/0091-update79-lo-into-rx-test-time-harness-fix-v3b-cpp-1h-run.md` items V.1-V.7.
- The specification is `docs/cpp-port/v3b-specification.md`, from task 0090 R2.
- The guides are style guide 3.5 and porting guide 3.3; neither was edited.
- Base: `8a2156d`.
- `cpp/src/` changes in `rx/` only: a new stage `rx/v3b.*`, one accessor in `rx/tracking.*`, and the payload stage of `rx/demodulator.*`.
- The waveform, frame v1 and the native protocol do not change. **Redundancy check:** no protocol change.

Reused: `review-package-0090.md` (form and verification), `analysis/demod_port_0075.py` (differential checker), `cpp/tools/tx_burst_hash`, `HeaderSweep` / `LayoutSweep`, `tools/gen_cpp_v3b_vectors.py`, the vector suite.
New: `cpp/src/rx/v3b.{h,cpp,test.cpp}`, `cpp/tests/v3b_vectors.{h,cpp}` (checker of the kind `v3b`), `cpp/tools/v3b_env.h`, `payload_read_end()`, this package.

| commit | what |
|---|---|
| `118a695` | `rx/v3b` (`V3bEqualizer::create / solve / apply`, `V3bStatus`), `PilotTracker::ramp_rho()`, the checker of kind `v3b`, unit tests, four `forward.h` entries |
| `2fe2489` | the demodulator's payload stage with V3b (`RX_EQ_V3B_DEFAULT`, `Demodulator::set_v3b`), `payload_read_end()` and its test, `burst_read_end()` calls it, `MODEM_V3B` for the tools, `demod_port_check` with V3b off unless `DEMOD_PORT_V3B=1` |

## 1. Design
- **Two steps, as the Python function** (`analysis/rx_v1_eq.py` `v3b` / `v3b_solve` / `v3b_interp` / `v3b_ramp`):
  - `solve(const V3bInput&)` takes the known rows of one burst (36 training symbols and the pilots, undivided). For every candidate half window (10 / 20 / 40 / 1000 ms) it computes the ridge least-squares taps at every update time (the training centre, then each pilot). The prior is the burst-average taps, weighted by `V3B_KAPPA` times the noise power of one regressor element. The window with the smallest error estimate wins; the first wins on ties.
  - `apply(regs, first, rows, z)` divides the payload rows of one block by the carrier ramp and interpolates the taps linearly between the updates.
  - The data rows are not needed by `solve()`, so the demodulator keeps generating them block by block as before.
- **Numerics:** the regressor rows are float32 (as everywhere); the prefix sums, the Cholesky factors, the solves and the application are double; the output is float32.
  - `solve()` uses prefix sums of xᴴx and xᴴd over the known rows, so a window's normal equations cost one subtraction.
  - It reuses the Cholesky factor when consecutive updates have the same window (always for the 1000 ms window), which removes the per-update factorisation of the whole-burst window. The numbers are identical.
- **Scalar only.** The scalar kernel is the specification; there is no NEON variant. If the Pi cost (section 3) asks for one, the first candidates are the rank-1 prefix update (54 complex multiply-accumulates per known row) and the 9x9 Cholesky.
- **Integration (payload stage of `Demodulator`):**
  - With V3b on, the second tracking (`payload_track`) and `track_normalise` are replaced by V3b; the output has unit gain and one `nv` for all symbols.
  - The carrier ramp comes from `PilotTracker::ramp_rho()` on the retrained taps' output at the pilots (option 2 of specification section 6).
  - An undivided copy of the known rows is kept in a new arena region `Rk`.
  - `equalise_rows` is split into `block_regressors` plus the apply; the results are identical (section 4).
  - The V3b solve is timed under `PAY_TRACK` and the data rows under `PAY_EQ_ROWS` (no new `StageId`).
- **The switch:** `RX_EQ_V3B_DEFAULT` in `rx/v3b.h` (`true`) is the default of every new `Demodulator`; `Demodulator::set_v3b(bool)` sets one instance. The tools (`modem_server`, `a1_bench`, `demod_bench`) read `MODEM_V3B=0|1`. `demod_port_check` runs with V3b off (the Python default) unless `DEMOD_PORT_V3B=1`.
- **Outcomes:** `V3bStatus::NOT_SOLVABLE` occurs when a window's normal matrix is not finite or not positive definite. With finite data the ridge makes it positive definite, so only a non-finite received value reaches it. That is air data, so it is an outcome, not an abort: the demodulator reports `PAYLOAD_EQ_NOT_TRAINABLE`, and a test covers it. No new `DemodStatus`.

## 2. The hand-over function (V.6, your question 3)
- `int64_t payload_read_end(double p0, int32_t n_symbols, int32_t sps)` in `rx/demodulator.h` returns `payload_segment(...).hi`: the first stream length at which the payload decode has every sample it reads, with the 1e-4 clock allowance.
- `burst_read_end()` in `cpp/tools/rx_chain.h` now calls it instead of rebuilding the expression. It keeps its `max(end, start + burst_samples + RX_PAD)` clause.
- Test (`demodulator.test.cpp`, "payload_read_end is the first stream length ..."): both stored payload bursts, V3b off and on (4 runs). Fed up to exactly that end, each decodes (`PAYLOAD_DECODED`, the same codeword results). One sample less gives `PAYLOAD_TRUNCATED`. The test also checks that the form `burst_read_end()` uses gives the same end.

## 3. Cost
- **Memory:** a default `Demodulator` (5662 pilots) grows from about 10.9 MB to 18.69 MB.
  - The largest items are the prefix sums (4.9 MB), the taps (1.6 MB) and the known rows (0.8 + 0.4 MB).
  - The test bound "default instance below 16 MB" became 20 MB. That bound had no source in the documents; it is a budget question for you (section 6).
- **CPU, PC** (`demod_bench --bytes 2000 --mode 6`, release, PC under load, minimum of 7): about 15.5 ms with V3b off and 17.6 ms with it on, for a 243 ms burst.
- **CPU, Pi** (V.4; `analysis/results/pi_checks_0091/`; AArch64 NEON build `cpp/build-pi91`):
  - Placement: RX core thread on core 3 at SCHED_FIFO 70; decode worker on core 2 at SCHED_OTHER; TX build proxy on core 2 at FIFO 70; I/O proxy on core 2 at FIFO 80; housekeeping 0.5 on cores 0 / 1; isolcpus=2-3 irqaffinity=0-1 read from the board; board idle; governor performance; not throttled.
  - `run_board_a1.sh`, 18 cases × 2 passes:
    - highest real-time second **0.321 with V3b on against 0.318 off** (A1 limit 0.95), in both the 1-byte case on core 3;
    - core 2 at most 0.129 against 0.116;
    - every decode correct (1098 / 1098).
  - The decode itself, which runs in the worker, grows with the payload:
    - 0:7936 B: 258 → 317 ms (+23 %);
    - 6:7936: +18 %; 10:7936: +16 %;
    - 2048 B: +10 .. +18 %; 512 B: +0.3 .. +2.6 ms; header-only: 0.
  - Decode fit (`run_board_demod.sh`, core 3 FIFO 70, 198 cells): c2 per symbol 3.95 / 4.36 / 5.54 µs with V3b against 3.18 / 3.68 / 4.69 µs without (+24 / +18 / +17 %); c1 unchanged.
  - **The Pi cost allows the default ON** (task V.2). The longer decode moves the ACK of a long burst later. The loop rows with the V3b decode time are in `analysis/results/h4_rerun_0091/`.

## 4. Evidence
- **Vectors** (`cpp/tests/vectors/v3b.json`, kind `v3b`, the bounds of specification section 4: taps 1e-6 of the largest tap, z 1e-5 of the RMS, scores and nv 1e-6 relative, the same chosen window). 4 cases, 85 updates, 16 single solves. Worst errors:
  - error estimates 2.7e-8; nv 2e-8;
  - taps 5.5e-8; window sums 5e-9;
  - leverage 2.9e-9; z 1.3e-7.

  `gen_cpp_v3b_vectors.py --check` passes. The file left `vectors_pending/` (the R2 question of package 0090 is closed).
- **Bit identity with V3b off:**
  - `tx_burst_hash`: 597 lines, byte-identical (a binary built before the change against the new one).
  - Differential checker: 400 cases in 40 chunks through the old and the new `demod_port_check`, the complete RESULT output identical in 40 of 40.
  - The 3000 + 300-case runs of task 0090 were not repeated: the sim-box was busy, so the 400 cases on the PC substitute for them.
  - A new test compares V3b off against on on the stored bursts: header symbols, start, CFO, clock estimate, tap counts and `sinr_pay_train` are identical, and both decode the stored bytes.
- **C++ V3b against Python `EQ_V3B`:** the task-0075 checker with time-varying bursts (ALPINE / STRESS, fd 1-5 Hz, modes 2-10, 100-2500 B, Es/N0 design + 1..8 dB, CFO and SFO). 240 + 1500 cases, 0 failures in every kind. Largest errors: `pay_z` 9.0e-6 relative RMS, `pay_nv` 1.2e-5 relative, `pay_sinr_db` 5.6e-5 dB. The decode outcome is identical in 100 %.
- **Receiver-level gain** (the same 240 cases, both languages agree): V3b off against on, codewords 245 / 319 of 474, payloads 120 / 139 of 230.
- **Loop acceptance (V.5, `analysis/results/v3b_loop_0091/report.md`):** two-modem loop on the sim-box, fixed harness, `pi4_hat150`, scan 10 ms / 4096, 8 paired seeds, the same `modem_server` with `MODEM_V3B=0` / `1`. ON minus OFF, paired median per row:
  - the time-varying 1 MB rows (ALPINE 20 / STRESS 25 at fd 1, 2, 3, 5 Hz): **median +22.97 kbit/s** (+2.57 .. +27.35);
  - all time-varying long rows: median +24.67 (+0.81 .. +49.91);
  - static long rows: median +0.06 (-0.19 .. +3.89); static short rows: 0.00.

  No static row loses more than 0.19 kbit/s (AWGN 15 dB 1 MB, 63.77 -> 63.56). Weak spot: STRESS at 5 Hz with 1 MB gains only +0.81 .. +2.43.
- **Loop with the V3b decode time on the Pi (H.4, `analysis/results/h4_rerun_0091/report.md`; supersedes the V.5 numbers above):** V.5 gave both sides the decode time without V3b. The re-run gives ON its own fit (`pi_v3b`) and uses the updated preset.
  - Acceptance rows: **median +20.71 kbit/s** (+2.43 .. +26.93). STRESS 25 at 3 Hz falls from +23.05 to +16.18.
  - All time-varying long rows: median +24.51 (+2.43 .. +51.69).
  - Static long rows: median +0.10 (-1.01 .. +3.44). 10 of 94 rows are below OFF, the worst -1.01 kbit/s (ALPINE 20 100 kB): the static rows pay the longer decode and gain nothing.
- **Slow sweeps** (`modem_tests --suite LayoutSweep --suite HeaderSweep --only slow --data-cases=3000`, release vext, PC), before the change and after it with V3b on:
  - both 2 passed;
  - HeaderSweep 23 675 checks, LayoutSweep 26;
  - the status tally of the 3000 random cases is unchanged;
  - the exhaustive part: 87 956 cases, 0 failures.
- **Families** (`--skip slow`): ASan + UBSan vext 332 / 0 / 2, ASan + UBSan scalar 332 / 0 / 2, release vext `--isolate` 321 / 0 / 13, timing family 337 / 0 / 2. The AArch64 cross build was made for the Pi check (`cpp/build-pi91`). The armhf cross-test and TSan were not run (plain scalar code; listed as open).

## 5. Deviations and interpretations
1. `RX_EQ_V3B_DEFAULT = true` differs on purpose from the Python default (`EQ_V3B = False`), as the task asks (on for the product chain if the Pi cost allows; section 3).
   - The default and the constants `V3B_KAPPA`, `V3B_WINDOWS_MS`, `V3B_MIN_PILOTS` and `V3B_LEVERAGE_CLIP` are hand-kept in `rx/v3b.h`, not in the generated `modem_constants.h`, because they are not options of the Python receiver's generator.
   - The vector file carries kappa and the windows, and the checker fails if they differ.
2. `solve()` / `apply()` call `fatal()` on geometry errors: pilot count above the instance, taps outside 1..stride, spans shorter than the geometry, pilots not increasing. These come from the demodulator's own layout and cannot be caused by air data. Each check comes before the access it guards.
3. Stack objects above the 512 B guideline in `V3bEqualizer::solve`: `Cd L[81]` (1296 B) plus `rhs`, `y` and `s` (144 B each). This is the pattern of `eq_train`.
4. The comparison hooks `taps()`, `leverage()` and `window_sums()` hand out views of internal buffers. The documented lifetime is: valid after a successful `solve()` until the next.
5. With V3b on, the second `payload_track` does not run. So the `half_margin` diagnostics see only the first tracking, and `pay_ramp_margin` comes from `ramp_rho()`. The `PilotTracker` state is reset and refilled for the ramp; this is not the old second tracking.
6. Python computes per-window leverage and residual with fewer than 6 pilots but ignores them; C++ skips them, so `leverage()` is 0 there.
   - A burst without pilots would have one update whose taps are used everywhere, where Python would divide by zero.
   - Layouts always have at least 2 pilots, so this is unreachable.
7. The old stored-bursts test sets V3b off explicitly, because its stored results are those of the Python default. The other demodulator and sweep tests run with the default (on).
8. The tools read the V3b setting from environment variables. This is tool code, not library code.
9. No new `StageId` and no new `DemodStatus` (section 1).

## 6. Questions for you
**The three open questions of package 0090, section 7:**
1. **Where the scan / block defaults live.** Answer: they stay in the `rx_chain.h` tool until the `Modem` layer, which owns them as settings. This is the planning lean too. Nothing moved in this task.
2. **`v3b.json` without a checker.** Closed: the checker of kind `v3b` exists and the file is in `cpp/tests/vectors/`; `vectors_pending/` is empty.
3. **The hand-over bound.** Both parts of your choice are done: `payload_read_end()` in `rx/` gives the end, the tool calls it, and the test pins it at exactly that end (section 2). Lean: keep both; the function is the single source and the test guards the demodulator's real reads.

**New:**

4. **The memory bound** of a default `Demodulator`: 20 MB now, 18.69 MB used. Should V3b's prefix sums be float, or computed per window, to stay under the old 16 MB? Lean: keep double, because the vectors' tolerances were set with it, and set the bound from the product's memory budget once the `Modem` layer exists.
5. **The V3b default** is a hand-kept constant in `rx/v3b.h`. Should it become a setting of the `Modem` layer, like the scan defaults? Lean: yes, at the `Modem` layer; until then the constant.
