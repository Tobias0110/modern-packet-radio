# Review package: C++ task 0074 (idle chain, blanker, PFFFT)
For Matthias (the decisions worth your time are on one page: `for-matthias-onepager-20261119.md`). Claude Code wrote the code; you review only. Python is the executable specification; the port continues from `review-package-0073.md`. Content: what the idle-load study already did (section 1), PFFFT behind `Fft`, the idle chain (fused filter, gates B / D, idle search), the blanker, the float32 tie rule, long runs, board timing. Nothing here changes the Python receiver, the waveform, frame v1 or any on-air byte; **no goodput change** from the C++ work.
Reused: the 0073 front end (`decimator`, `power_edges`, `search`, `refine`), its vector generator and checker, `analysis/idle_load_0054.py` as the reference of the idle chain, the stored vectors `sim/vectors/stages/idle_stages.json`, `idle_*_fused.cf32`, `sim/vectors/channel_filter/taps.f64`, `sim/vectors/blanker/`, the spike's PFFFT copy, `tools/nano-board/`, the sim-box procedure, `modem/parallel.py`.

## 1. What we already did for the idle load (item 4a: read before the modules)
Sources: `docs/cpp-port/idle-load-0054.md` (study, sim-box results, regression), `docs/cpp-handoff.md` section 12 (the C++ idle stage, accepted 2026-11-06), `docs/cpp-port/performance-budget.md` (sections 3a, 5 and the measured lines), `docs/cpp-port/board-spike-20261108.md` (A2, B1), `analysis/results/rx_board_0073/report.md`.

**Task 0054 (Python study, 2026-11-05).** Of the 327 Mflop/s of the ungated idle receiver, 147 are the 128-point FFTs of the coherent search on noise (61 searches per s that never find a burst), 37 its matched filter and 131 the channel filter plus decimator. Two changes:
* **Fused decimating filter** (stage 1'): the 125 channel-filter taps used as the 4:1 decimating filter, `z[m] = f[4m]`, no 81-tap stage: 131 -> 28 Mflop/s; output -61 dB rms from today's `z`, detection loss 0.002 +- 0.001 dB (sim-box, 4000 bursts per point).
* **Gate** (stage 12) in front of the full coarse search: half-symbol grid (241 positions), 64 bins, peak `rho`; **gate B threshold 0.20 (default)**, **gate D 0.17 (fallback)**. Full searches on noise 60 -> 0.85 per s (B) / 6.6 (D); detection loss 0.064 +- 0.004 dB (B) / 0.006 (D), limit 0.1 dB; false candidates in 1e5 s: 119 (base), 105 (B), 116 (D); noise gate statistic median 0.13-0.15, 99.9 % at 0.23-0.24.
* Together **327 -> 83 Mflop/s**, projected **8 % of an A7 core with NEON, 33 % scalar** (assumed rates 1000 / 250 Mflop/s, not measured).
* Regression (task 0056): 0 discordant payload passes of 32 800 for fused, fused + B and fused + D; interference set (31 cases) identical.

**What the owner accepted (2026-11-06, ADR 0025 addendum, handoff section 12):** the C++ idle receiver uses fused + gate B, gate D as the fallback, the gate switchable (off / B / D); Python v2 stays the reference; equivalence rule: payload passes within 0.05 %, interference set identical, burst counts within 0.1 %.

**Board values so far.**
| what | core fraction | source |
|---|---:|---|
| spike proxy, ungated idle (PFFFT NEON) | 0.463 | board spike A2 (task 0061) |
| spike proxy, fused filter, no gate | 0.346 | same |
| spike proxy, fused + gate B, scalar fused filter / gate D | 0.164 / 0.185 | same; split: fused filter 51.6, gate MF 13.7, gate FFT 64 45.3, search FFT 3.0, search MF 14.2, ranking FFT 7.7, blanker + edges 26.6 ms per s |
| spike proxy, fused + gate B with the NEON fused filter | 0.146 | task 0062 (the idle part of A1) |
| **A1** (gated idle 0.146 + resampler 0.033 + data burst and ACK per exchange, worst case 1 B 64-QAM 5/6 at 28.3 ksym/s) | **0.426** (sensitivity 0.550) | task 0062, NEON matched filter, Viterbi and fused filter (update 54) |
| **C++ port, ungated detect** (scalar 81-tap decimator, scalar FFT, every edge searched) | **0.416** | task 0073, `rx_board_0073` |

**What the criteria say.** Row 1 of the budget (`idle_search` <= 25 % of one core) is the original placeholder; since update 51 it is **superseded by A1** (target <= 0.70, hard <= 0.90, sustained load of the receive instance under conforming traffic, resampler and front end included). The 0.25 of this task is row 1 used as a target for the idle chain alone; the idle chain's part of A1 was 0.146 + 0.033.
**What A1 counts** (proxy of task 0062, `cpp-spike/src/pipeline_proxy.h`): idle = **blanker passes** (detector at 226 k plus band power at 453 k, budget estimate 5 Mflop/s), **fused filter**, **power edges**, **ranking** FFTs 2048, **gate** (MF 129 taps + 64-point FFTs), the **remaining full searches** (FFT 128 + MF 129); plus the **resampler** 192 -> 226.4 kS/s; per exchange the data burst (81-tap matched filter over the burst, 50 trainings, 3 equaliser passes, demap, Viterbi) and the ACK decode (estimate). **Not counted:** the 125-tap channel filter at the full rate for a found burst (handoff section 12: computed from a ring buffer only for a burst; 113 Mflop/s of burst air time = about 0.11 core with the measured NEON FIR rate, 0.2 scalar, during bursts only), `refine` (8 ms per candidate on the board in 0073), the header stage, tracking, `train_select`, the clock grid, the blanker's event handling. **Finding for the owner:** A1 under-counts the burst-time channel filter; at the A1 worst case (19 ms bursts in a 94 ms exchange) it adds about 0.02-0.04 core with NEON. It does not change the verdict (0.426 against 0.70) but it belongs in the next A1 recomputation.
**Consequence for item 4c:** A1 counts the blanker, so the blanker detector is ported in this task (module 6, vectors `sim/vectors/blanker/`); the full-rate 125-tap channel filter is not counted in A1 and stays for the next update.

**What is in `cpp/` and what is missing.**
| stage | in `cpp/` | |
|---|---|---|
| 1 decimator 81 taps (Python v2 reference path) | yes (0073) | not used by the idle chain |
| 1' fused decimating filter | this task | |
| 2 power edges, 3-10 burst search v2, 11 refine | yes (0073) | |
| 12 gate B / D | this task | |
| FFT | scalar reference (0073); PFFFT production kernel this task | |
| blanker detector and blanking (module 6) | this task (item 4c) | |
| channel filter 125 taps at 226.4 kS/s for a found burst (module 6) | missing | next update |
| RX rate adapter 192 -> 226.4 kS/s | missing (spike proxy only) | |
| receive glue, retained buffer, `push` / `process` (module 7) | missing | |


## 2. PFFFT wrapper (item 3)
PFFFT (`cpp/third_party/pffft/`, unchanged copy of marton78/pffft 7ae36e8c, FFTPACKv5 licence) is third-party C and not held to `cpp-style-guide.md`; the wrapper (`src/dsp/fft_kernel_pffft.cpp`, `fft.cpp`) is. Sizes: PFFFT from 16 to 4096 points in every build (complex SIMD needs a multiple of 16, the scalar PFFFT build would also take smaller sizes, the wrapper uses 16 as the minimum so the sizes do not depend on `MODEM_SIMD`); 2, 4 and 8 use our scalar radix-2 kernel (the reference, unchanged). The kernel is `pffft_transform_ordered` (complex, natural order, forward unscaled, backward unscaled; `Fft::inverse` divides by N as before).

Deviations from the style guide (three lines):
1. **Allocation:** `pffft_new_setup` calls `malloc` and `pffft_aligned_malloc` inside PFFFT, in `Fft::create` only (rule 6: nothing is allocated after `create`; the work and staging arrays are our `Buffer<float>`, 2 N floats each, made in `create`; `~Fft` calls `pffft_destroy_setup`). The transforms keep no state between calls, but the work array is written by every call: **one `Fft` must not run two transforms at the same time (one `Fft` per thread)**; this is stated in `fft.h`.
2. **`assert` inside PFFFT:** PFFFT uses plain `assert` (alignment of input / output, `in != out` in internal helpers, ifac size); they stay active in every build of ours (no `NDEBUG`) and abort. They cannot fire through the wrapper (sizes checked in `create`, alignment handled below); `MODULE_ASSERT` in the wrapper checks partial overlap of in / out.
3. **Alignment of in / out:** PFFFT asserts `VALIGNED` (16 bytes in the SSE build, 4 bytes in the NEON and scalar builds). The wrapper passes the caller's arrays straight through when both are 16-byte aligned (all `Buffer` arrays are 64-byte aligned; in-place is allowed by PFFFT) and otherwise copies through the aligned `stage` array (one extra `memcpy` in and out), so any `Span<std::complex<float>>` works; tested with arrays offset by 8 bytes.

## 3. Idle chain (items 4b, 6)
| file (`cpp/src/rx/`) | what |
|---|---|
| `fused_filter.h/.cpp/.test.cpp` | stage 1': `FusedFilter`, the 125 channel-filter taps (`CHANNEL_FILTER_TAPS_F64` in the generated constants, from the stored `sim/vectors/channel_filter/taps.f64`; the drift test checks them against `CF.taps()`) as a 4:1 decimating filter, `z[m] = f[4m]`, "same" alignment, zeros outside the stream. `create(max_block)`: taps and one work buffer (124 + max_block). State: the last 124 samples, `n_in`, `m_out`. `advance`, `finish`, `filter` (whole array), `reset`; any split of the input (1-sample blocks included) is bit-identical |
| `idle_gate.h/.cpp/.test.cpp` | stage 12: `IdleGate::statistic(z, z0, c, f_hz, rho)` = peak `rho` of the half-symbol (241 positions), 64-bin map; false when the map reaches outside the stream (the edge is let through, as Python). Thresholds B 0.20, D 0.17 from `GATES` of the study. `create()`: a 64-point `Fft`, MF taps, conjugated preamble, scratch |
| `idle_search.h/.cpp/.test.cpp` | `IdleSearch`: owns a `BurstSearch`, an `IdleGate`, the edge list; `set_gate(Off / B / D)` at run time; `detect` = edges -> ranking -> gate -> `search_ranked` -> merge, as `idle_load_0054.detect`; `IdleCounters` (edges, gate evaluations, passes, searches, coarse maps, candidates) |
| `idle_kernel.h`, `idle_kernel_scalar.cpp`, `idle_select_*.cpp` | kernel boundary: `idle_fir` (real taps on complex data, any step: fused filter, gate MF and `BurstSearch::mf_grid`), `idle_gate_row`, `idle_max_norm`, `idle_window_sums` |
| `search.h/.cpp`, `power_edges.cpp` (changed) | `search_edge` split into `rank_hypotheses` + public `search_ranked` (+ static `hypotheses`); `mf_grid` and the window sums call the idle kernels; **bit-identical** (all 0073 vectors unchanged) |
| `cpp/tools/tie_rule.h`, `idle_port_check.cpp`, `rx_port_check.cpp`, `idle_bench.cpp`, `run_board_idle.sh`, `run_idle_sanitizer_long.sh`; `tools/make_idle_noise.py`; `analysis/rx_port_0074.py` | item 6 rule, item 5 checker and driver, item 4e bench |
**Vectors:** new `cpp/tests/vectors/rx_idle.json` (8.5 kB: taps, an xorshift stream for the fused filter, 12 amplitude-step noise streams: noise only, statistics 0.3-1.5 % below / above 0.20 and 0.17, edge near the start, near the end, an edge without ranking); the stored `idle_stages.json` and `idle_*_fused.cf32` read as they are. Largest errors in all three builds: fused stream 1.5e-6 of the RMS (bound 1e-4), gate statistic 3e-7 relative (bound 1e-3), probes 2e-6; every decision exact. An edge near the ends cannot change a decision: the gate map and the coarse map have the same stream bounds (`c - 544 .. c + 1049`), so an edge the gate lets through is dropped by the full search.
**Deviations and interpretations:**
1. **Ranking ties** (found by the long run, case 80058: two hypothesis scores within 1.5e-8): a different first / second hypothesis is a tie when the swapped scores are within 1e-6; everything downstream of that edge is then counted as "downstream of a ranking tie", not compared. A different band hypothesis was first not classifiable and a FAIL; since 7cc04a6 the checker recomputes the two band powers by a direct DFT in double on either stream, and a difference within 1e-6 is the tie kind `ranking_band` (section 7).
2. **Proxies** where the checker cannot see the decision variable: refine start, `2 |frac(start_f) - 0.5|`; candidate edge label, the relative difference of the `rho` of the same best cell.
3. **NaN gate statistic:** Python lets a NaN statistic through (comparison false); C++ reads it as 0 and gates the edge (hostile input only).
4. `FusedFilter` returns an error (state unchanged) for a block above `max_block` or a short output span, instead of aborting.
5. `search_edge` split into two public calls (above), so that the gate sits between ranking and search without a copy of the search.

## 4. Blanker (item 4c; module 6, side-band detector and blanking)
A1 counts the blanker (section 1), so it is ported now; the 125-tap channel filter at the full rate is not (next update).
| file (`cpp/src/rx/`) | what |
|---|---|
| `blanker.h/.cpp/.test.cpp` | streaming `Blanker`: `create(-75000.0)` (only the layout `r226_o-75_n12` of the handoff; another offset is an error), `advance(x, out, events)`, `finish(out, events)` -> `ErrorOr<BlankerOutput>`; output = input delayed (usually about 620 samples, bound `BLANKER_MAX_DELAY` 4864) with the events zeroed, sample indices unchanged; events = int64 `[start, stop)` = the erase-mask intervals. Mix table 4528 values, 65-tap symmetric low-pass, block power over 9 outputs, 125- and 7-block running medians, floor tracker, groups, guard, limiter. State: raw ring 8192, mix 4528, two 128-entry rings, 100 x 960 uint16 histograms (192 kB). Any split identical (tested at 1 .. 39999 samples) |
| `blanker_kernel.h`, `blanker_kernel_scalar.cpp`, `blanker_select_*.cpp` | block-power kernel (symmetric fold, float32) |
| `running_median.h/.cpp/.test.cpp`, `floor_tracker.h/.cpp` | exact running median (sorted window, binary insert / erase); sliding 10 s histogram floor (0.25 dB bins) |
| `cpp/tests/blanker_vectors.*`, `tests/vectors/blanker.json`, `cpp/tools/blanker_bench.cpp` | vector checker of `sim/vectors/blanker/` (plain and Kaiser) and the bench |
**Results (3 builds):** events 6 of 6 exact on both sets, blank mask bit-equal, FIR taps bit-equal, block power 1.9e-6 / 3.0e-6 relative (bound 1e-5), medians 6e-7, occupied blocks 470 = Python, floor -15.9 dB against -16.0 (budget 0.5 dB); **0 ties** within 1e-6 of a threshold. Native x86: 18.1 ms per second of input (kernel 7.4 ms).
**Deviations and interpretations:**
1. Floor: the sliding 10 s histogram the handoff section 5 allows, not NumPy's percentile over a whole window.
2. **Start-up rule (not in the handoff):** the 62 edge medians at the stream start (built from the replicated first value, up to 10 dB low) are kept out of the floor, and no block counts as occupied before 64 floor values; without it the first 156 blocks were wrongly "occupied" (626 against 470).
3. Limiter: the causal variant of handoff section 6 (allowed there); the vectors never reach it.
4. An open group is split at 4096 samples (`BLANKER_MAX_EVENT`) to bound the delay line (only a pulse train every 3 blocks makes such a group).
5. NaN / Inf block powers become `FLT_MAX` so the medians stay ordered (hardening; samples untouched).
6. The scalar kernel is the symmetric fold (33 multiplications per axis), taken as the reference form.
7. `finish()` applies the batch end rules; for fewer than 4 blocks the indices are clamped where Python raises.
8. Ties counted in `BlankerStats` and printed by the checker (none occurred).
9. `blanker.json` is hand-written (it names the stored sets); no generator.
**Corrections to the handoff (reported, not edited):** section 6 "final 3 blocks after the last hit" is "final once block last + 2 is decided as non-hit" (merge distance 2; the vectors confirm it); section 5 does not mention the start-up artefact of deviation 2; section 4 "about 800 samples" of delay is about 620 plus an open event (bound 4864).

## 5. Float32 tie rule (item 6)
`cpp/tools/tie_rule.h`: **"tie (float32 rule, answers page section 7: decision variables differ by < 1e-6 relative)"**; every decision mismatch is a tie or a FAIL, ties are counted per kind with the largest relative difference and printed in the RESULT line of `rx_port_check` and `idle_port_check` (and in the tie table of the 0073 / 0074 reports). Kinds: power edge (ratio against 1.15 or a neighbour within W), candidate count (`rho` against 0.3 or a merge competitor), candidate edge label, cell `n0`, cell count (`rho` against 0.6 x best), refine start, gate B / D (statistic against threshold), ranking (order), and the two kinds added after the sim-box run (section 7): `cell_peak_row` and `ranking_band`. Reference: the one 0073 flip (case 193239) is a power-edge tie at 9e-9.

## 6. Licence findings for the owner (item 2d)
Tracked PDFs: the design study (ours) and `docs/regulation/FNV-Bandplan-oevsv-2023-03-22.pdf` (OeVSV, listed in `THIRD_PARTY.md`; ask the OeVSV or replace by a link before publishing). `docs/manuals/` is ignored, only its README is tracked. (Note 2026-11-20: the bandplan PDF is untracked since task 0075 item 5b, owner decision; it stays in the history.) Files with position-like values **not named** in `docs/before-going-public.md`: the 12 `analysis/results/noise_rec_rtlsdr_*/noise_check.json`, `tools/gps/test_gps_tracker.py` (a fixture), `docs/onair-site-card.csv` (not checked for what the values are); probable false positives (numeric columns): a few CSV / JSON result files and `cpp/tests/vectors/fft.json`. The planned `tools/privacy_scan.py` should cover them. `sse2neon.h` is only in the spike copy (the NEON path does not need it); `docs/licensing.md` point 6 corrected accordingly.

## 7. Long runs and board timing
**Differential runs against `analysis/idle_load_0054.py`** (`analysis/rx_port_0074.py`, checker `cpp/tools/idle_port_check.cpp`; fused stream, power edges, ranking, gate statistic and B / D decisions, the full-search cell of every edge, the three candidate lists):
* PC, ASan + UBSan with PFFFT: 12 000 cases PASS, 0 flips, 102 candidate-edge-label ties (2.9e-7); fused stream 2.3e-6 of the RMS.
* armhf NEON build (with the two NEON kernels) under qemu: 5000 cases PASS, 0 flips in 77 083 decisions, 39 edge-label ties (2.5e-7); fused stream 1.5e-6, gate statistic 6.8e-7 (`analysis/results/rx_port_0074/neon_qemu_5000/`).
* Sim-box `rx0074` (x86 release, vext kernels, PFFFT, 54 jobs): 6 000 000 cases (2.1e11 samples, 21.7 M power edges, 39.1 M gate decisions, 19.5 M full-search cells; 12 860 s), **PASS with the item 6 rule: 0 flips in 92 747 179 decisions**. The run itself used the checker from before the two new tie kinds and listed 12 flips in 12 chunks (7 `cell_n0`, 5 `ranking`); re-run with the current checker, all 12 chunks PASS, and the 12 are 7 `cell_peak_row` ties (largest 1.1e-7) and 5 `ranking_band` ties (2.4e-8). Ties over the whole run: candidate edge label 41 226 (6.7e-7, 0.7 % of the candidates), cell `n0` 54, power edge 32, ranking 11, candidate `n0` 9, gate D 1 (2.7e-8), gate B 0. Gate pass rates C++ = Python to all digits (noise: B 0.0130, D 0.1052; with bursts B 0.669, D 0.714); largest errors: fused stream 5.4e-6 of the RMS, gate statistic 2.3e-6, rho 7.2e-7, CFO 6.9 Hz; none outside its bound (`analysis/results/rx_port_0074/`, addendum at the end of its report).
* **Two new kinds of tie, each looked at once by hand (item 6):** `cell_peak_row`: two coarse rows of one hypothesis map with peaks within 1e-6 (often exactly equal in float32); C++ and Python take different rows for the third cell, the fine cells then differ by percent at noise level (rho 0.12-0.18, never a candidate); the checker re-runs `cells()` with either row on top and accepts only if that gives Python's cell. `ranking_band`: the band hypothesis (most power after the edge) on noise with two band powers within 1e-8. Both were FAIL in the first pass of the run (12 chunks at the end); with the extended checker all 12 PASS. Candidate lists were identical in every case.
* PFFFT in the loop of the 0073 checker: 4000 cases, 0 flips, 11 merge ties.

**Board** (`analysis/results/fft_board_0074/`, `analysis/results/idle_board_0074/`; idle, governor `performance`, 1296 MHz before and after every pass, 32-47 degC):
| | scalar radix-2 | PFFFT scalar build | PFFFT NEON |
|---|---:|---:|---:|
| FFT 1024 (us) | 164.5 | 63.6 | 58.9 |
| coarse batch 481 x 128 (ms) | 7.47 | 3.17 | 2.82 |

Whole idle chain including the blanker, core fraction of one A7 core (gate off / B / D):
| input | scalar build | NEON build with the NEON kernels |
|---|---|---|
| synthetic, 12 edges per s | 0.399 / 0.251 / 0.264 | 0.313 / **0.178** / 0.189 |
| synthetic, 27 edges per s | 0.638 / 0.317 / 0.391 | 0.529 / **0.237** / 0.304 |
| recorded noise (23.1 edges per s) | 0.569 / 0.315 / 0.331 | 0.468 / **0.235** / 0.249 |
* **Gate B with NEON passes 0.25 on all three inputs** (margin 0.07 / 0.013 / 0.015); gate D passes except at 27 edges per s (0.304). Without the blanker gate B NEON is 0.090 / 0.149 / 0.147, the 0.146 idle part of A1 (task 0062). The ungated C++ chain of 0073 (0.416) is now 0.225 (NEON, without the blanker).
* Per module (NEON, gate B, 27 edges per s): blanker 0.088, fused filter 0.032, edges 0.007, ranking 0.022, gate 0.088, search 0, merge 0. The blanker is the largest module; half of it (mixing, medians, floor, delay line) is still scalar.
* Searches per second (full, coarse maps in brackets), off / B / D: recorded noise 23 (55) / 1.4 (3.7) / 2.6 (6.3); synthetic 27 edges per s 27 (65) / 0 / 5 (12); the study's 61 per second ungated matches the 65 coarse maps.
* **NEON kernels** (rule: keep a kernel only if its stage improves by more than 10 % on the board): `idle_fir` kept (fused filter 0.059 -> 0.032, -46 %; gate -12 %), `blanker_block_power` kept (blanker 0.134 -> 0.088, -34 %); `idle_gate_row` (slower) and `idle_max_norm` (3 % of the gate) written, measured and deleted; window sums not written (double sums, 0.007). The A7's float multiply-accumulate is slow (about 2.6 cycles per MAC): the FIR gains 1.8x, PFFFT NEON 5-12 % over its scalar build.
* **If more margin is needed** (no threshold, gate level or filter changed here; owner's decision): the scalar rest of the blanker in NEON (at most about -0.045, probably -0.02; the only option that touches no decision), the gate on the best hypothesis only (about -0.059 at 27 edges per s, a change of the gate definition), a cheaper edge stage (a threshold change).
* The synthetic 12 edges per s input is a tail seed (xorshift noise through the fused filter gives 12-31 edges per s, mean 21); 27 is the 0073 seed through the fused filter.
