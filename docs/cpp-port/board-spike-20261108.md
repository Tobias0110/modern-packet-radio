# Board spike 2026-11-08: NanoPi NEO Core, first real-CPU numbers (task 0060)

Measurement only: the throwaway spike of `cpp-spike/` (task 0035) run on the board against `docs/cpp-port/performance-budget.md`. No production C++, no change to the Python code, the specification, the budget limits or the spike code. Results: `cpp-spike/results/results-20261108-130500.txt` (main run), `results-20261108-130800-neonpffft.txt` (PFFFT with NEON, see section 2), `board-tables-20261108.md` (parser output).
Reused: `cpp-spike/` (benchmarks, `Dockerfile`, `build.sh`, `run_board.sh`, `parse_results.py`, `disasm_check.sh`, `pyext/`), `docs/cpp-port/performance-budget.md` / `.json`, `docs/cpp-port/idle-load-0054.md` (stage split for the gate recomputation), `docs/nanopi-board-procedure.md`, the `sim-*` helpers as the model for `tools/nano-board/`.

## Board record
| item | value |
|---|---|
| board / card | NanoPi NEO Core, spike SD card (`/dev/mmcblk0p1` is `/`); eMMC `mmcblk2` not mounted, not touched; no station process |
| user | `klaus` (the procedure first said `bench`; owner 2026-11-08: `klaus` replaces it), sudo only for `cpupower frequency-set -g performance` |
| image | Armbian 26.11.0-trunk.122 (nanopineo, trixie), kernel 6.18.60-current-sunxi armv7l |
| CPU | 4 x Cortex-A7 (part 0xc07), NEON-VFPv4; frequency steps 480 MHz to **1.296 GHz** |
| memory | 484 MB (408 MB available), zram swap 242 MB |
| compiler on the board | gcc 14.2.0 (Debian); **Eigen missing** (`libeigen3-dev`), so no native build; `python3-dev` 3.13 present |
| governor | `performance`, set with the sudoers line before each run and read back |
| frequency | 1 296 000 kHz before, after the single-core part, after the four-core part, at the end, and in every 1-s sample of a logger running through the whole run (136 samples): **no throttling** |
| temperature | 38.5 degC start, 40.8 after the single-core part, 50.9 after the four-core part, peak 63.9 (logger), 49.0 end |

**Clock note:** the budget's section 3 assumed 1008 MHz; this board runs at 1296 MHz (28 % faster). All numbers below are at 1296 MHz. A board limited to 1008 MHz (cooling, image) would be about 22 % slower.

## 1. Pass / fail against the budget (single core, other cores idle; spike as built)
| # | criterion | measured | limit | status | three other cores busy |
|---|---|---:|---:|---|---:|
| 1 | idle search, share of one core | **0.480** (480 ms per s) | <= 0.25 | **FAIL** | 0.490 |
| 2 | 7936 B 64-QAM 5/6 burst decode | **150.4 ms** | <= 150 ms | **FAIL (by 0.4 ms)** | 150.4 ms |

### Item 1, idle search: FAIL, 0.480 against 0.25
Proxy `bench_pipeline` `idle_second` (PFFFT), median of 7, the ungated work set of the budget (no gate option in the proxy, see below):

| stage of the proxy | ms per s of input | budget Mflop/s | measured Mflop/s |
|---|---:|---:|---:|
| channel filter 125 taps (NEON kernel) | 112.5 | 113 | 1006 |
| blanker passes (scalar) | 22.6 | 5 (estimate) | - |
| 81-tap decimator (scalar) | 37.7 | 18 | 486 |
| power edges (scalar) | 2.3 | 1 | - |
| matched filter 81 taps (NEON kernel) | 30.5 | 30 | 1000 |
| 3996 FFTs of 1024 points, PFFFT as built (scalar, section 2) | 276.1 | 149 (task 0034 count) | 540 by that count; 741 by 5 N log2 N |
| **total** | **480.4** | 316 | |

The filters run at the budget's NEON assumption (1000 Mflop/s); the FFT block is 55 % of the idle load and runs at about half of it. With PFFFT built with NEON (section 2) the idle second is 458.7 ms: **0.459, still FAIL**.

**Gate B (ADR 0025 addendum) is not in the proxy**, so the gated figure is not measured. The 8 % / 33 % projection of `idle-load-0054.md` is arithmetic on assumed rates; recomputed here with the measured rates (fused + gate B stage split of `idle-load-0054.md`, Mflop/s from the Python operation counts):

| stage (fused + gate B) | Mflop/s | rate used (measured, this run) | ms per s |
|---|---:|---|---:|
| decimating channel filter | 28.3 | NEON FIR 1006 Mflop/s (486 if it ran like the scalar decimator) | 28 (58) |
| gate matched filter | 11.6 | NEON FIR 1000 | 12 |
| gate 64-point FFTs | 28.4 | PFFFT 256-point rate 803 Mflop/s (5 N log2 N; 64 points not measured) | 35 |
| remaining searches | 2.7 | PFFFT 1024-point 814 | 3 |
| blanker | 5 | measured proxy stage | 23 |
| power edges | 1 | measured proxy stage | 2 |
| rankings | 5.6 | PFFFT 814 | 7 |
| **total** | 83 | | **110 (140)** = **11 % (14 %) of one core** |

The projection passes the 25 % limit on paper, but it is not a measurement: it needs the gate and the fused filter in the proxy (or the first translated module) to count. Ungated, the same arithmetic gives 327 Mflop/s -> 433 ms; the measured 480 ms is 11 % above it (the 1024-point FFT block counted at 149 Mflop by task 0034 costs 204 Mflop by 5 N log2 N).
Options already named in the budget for a FAIL of item 1 (owner decides): a cheaper detector (the gate of ADR 0025 is that, projected above), a higher limit and its effect on the cores left (whole receiver item 4 below), another board; the section 3 reductions (symmetric filter taps, polyphase decimation, int16 kernels, a cheaper first-stage detector).

### Item 2, burst decode: FAIL, 150.4 ms against 150 ms
| piece of the proxy | ms |
|---|---:|
| matched filter 81 taps over 118 k samples (NEON kernel) | 38.6 |
| 50 equalizer trainings 64 x 15 (scalar, 0.167 ms each) | 8.4 |
| 3 equalizer passes, 15 complex taps | 7.3 |
| soft demap 64-QAM | 0.8 |
| **Viterbi K=7 int16, 64 000 steps (scalar)** | **91.9** |
| proxy total (median of 9) | **150.4** |

The Viterbi is 61 % of the burst: 614.6 k steps/s scalar int16 = 2109 cycles per step at 1296 MHz = 33 cycles per state update (the budget assumed 10-20 cycles and 7-16 ms with SIMD, factor 5-8 on 41-82 ms scalar). The spike has no SIMD Viterbi, so the NEON column of the budget's burst estimate is not measured. With the other three cores busy: 150.4 ms (no change).
Options already named in the budget (owner decides): the SIMD Viterbi the budget's 55-65 ms estimate assumes (ADR 0017, factor 5-8 on the Viterbi share), a higher limit, another board. The streaming route (item 3) makes the end-to-KISS time independent of the whole-burst time.

### Items 3-6
| # | criterion | measured | limit | status | three other cores busy |
|---|---|---:|---:|---|---:|
| 3 | end of burst to KISS, tail codeword 500 B (streaming) | 6.1 ms | <= 50 ms | PASS | 6.1 ms |
| 4 | whole receiver at 100 % occupancy (item 1 + item 2 / 0.52 s) | 0.77 core | <= 2.0 | PASS | 0.78 |
| 5 | Viterbi K=7 int16 scalar | 614.6 k steps/s | >= 133 k | PASS (x4.6) | 587.7 k |
| 6 | channel FIR 125 taps (NEON) | 2.05 MS/s | >= 1.131 MS/s | PASS (x1.8) | 1.87 MS/s |

Item 3 is valid only with codeword-by-codeword streaming (budget section 4); without it the whole-burst 150.4 ms replaces it and the criterion fails. Item 4 passes even with both failing items: the receiver needs 0.77 of the four cores at 100 % occupancy (the impulse case adds 0.02).

**Parser verdict: not feasible as budgeted (items 1 and 2 fail); the numbers need the owner.**

## 2. Kernel rates against the assumptions (1000 Mflop/s NEON, 250 Mflop/s scalar)
| kernel | measured | Mflop/s | against the assumption |
|---|---:|---:|---|
| FIR 125 real taps on complex, NEON | 2.05 MS/s | 1023 | = NEON assumption |
| FIR 125, scalar | 1.13 MS/s | 565 | 2.3 x the scalar assumption |
| FIR 125, blocked (auto-vectorised) | 0.73 MS/s | 363 | slower than scalar |
| FIR 65 complex taps, scalar / planar | 1.03 / 1.27 MS/s | 536 / 659 (8 flop per complex MAC) | 2.1-2.6 x the scalar assumption |
| FFT 1024, PFFFT as built (scalar) | 62.9 us | 814 (5 N log2 N) | |
| FFT 1024, PFFFT with NEON (`-DPFFFT_ENABLE_NEON`) | 59.0 us | 868 | +7 % only |
| FFT 1024, naive radix-2 | 108.0 us | 474 | |
| FFT 256, PFFFT as built / NEON / naive | 12.75 / 11.79 / 22.5 us | 803 / 869 / 455 | |
| complex MAC float / double | 68.6 / 44.0 M/s | 549 / 352 | double 1.56 x slower |
| Viterbi K=7 int16 / float, scalar | 614.6 / 456.3 k steps/s | 33 / 44 cycles per state update | budget assumed 10-20 cycles |
| Cholesky + solve 9x9 complex, float / double | 4.1 / 6.1 us | | |
| equalizer training 64 x 15, plain / Eigen | 167 / 243 us | | Eigen 1.46 x slower |

Scalar float code runs at 360-660 Mflop/s, not 250; the NEON FIR is at the 1000 assumed. Recomputing the budget's section 3 with these rates: idle (ungated) about 430-480 ms per s (measured 480), fused + gate B 110-140 ms per s (section 1, not measured). Burst: the Viterbi is the only stage far off the budget (92 ms scalar against 7-16 ms assumed with SIMD).

## 3. Flags and FFT library
| experiment | result | |
|---|---|---|
| `-fcx-limited-range`, `std::complex<float>` multiply | 50.4 -> 74.3 M/s (+47 %), as fast as the manual form (77.2) | |
| `-fcx-limited-range`, `std::complex<double>` | 32.6 -> 39.6 M/s | |
| `-ffast-math`, dot product 4096 / complex FIR 65 | 244 -> 320 M/s / 1.2 -> 2.5 MS/s | |
| q-register `vmla.f32` / `vfma` in the disassembly | strict build: 0 (scalar `s` registers only); `-ffast-math`: 1 (dot) and 3 (complex FIR) | without fast-math GCC does not vectorise float reductions |
| PFFFT against naive radix-2 | 1.71-1.77 x faster (as built) | |
| **PFFFT cross build scalar?** | **yes: `build.sh cross` compiles PFFFT with "simd disabled"**; PFFFT enables NEON only with `-DPFFFT_ENABLE_NEON` (`simd/pf_neon_float.h`). Built that way (scratch build, `build.sh` unchanged): 1024 points 62.9 -> 59.0 us, idle second 480 -> 459 ms | open point of task 0054 item 5 answered; whether `build.sh` gets the define is the owner's choice |

## 4. Compile cost
Cross route (Docker on the PC, `nanopi-spike-cross`): image check 60 s (cached), `build.sh cross` 20 s wall for all 14 programs; largest single compile `eigen_eigen` 6.8 s / 413 MB, the plain kernel 0.83 s / 94 MB (Eigen x8.1 time, x4.4 memory). **Native build on the board: not done**, `libeigen3-dev` is missing on the board (`sudo apt install libeigen3-dev` if the owner wants the row; the 413 MB Eigen compile against 408 MB available would be tight). The cross route works; it stays the build route.

## 5. CPython extension on the board (task 0054 item 5a)
Cross-built against the board's own `python3.13` headers (sysroot copied from the board, git-ignored): `import spikeext` works on the board's Python 3.13.5, results right, the loop releases the GIL (a Python thread ticked 871 times during it); 3 x 10^8 iterations in 0.93 s. **PASS.**

## 6. Load of one core per second of input (task 0035 item 3; parser, from the proxy rates)
| case | CPU ms | air ms | load of one core | with the idle search |
|---|---:|---:|---:|---:|
| idle (noise), ungated | 480 | 1000 | 0.48 | - |
| idle, impulse case (+7 % FFT work) | 501 | 1000 | 0.50 | - |
| idle, fused + gate B (projection, section 1, not measured) | 110-140 | 1000 | 0.11-0.14 | - |
| 250 B 64-QAM 5/6, 28.3 ksym/s | 12.9 | 19 | 0.69 | 1.17 |
| 2048 B 64-QAM 5/6, 28.3 ksym/s | 43.3 | 127 | 0.34 | 0.82 |
| 250 B 16-QAM 3/4, 14.15 ksym/s | 16.0 | 58 | 0.28 | 0.76 |
| 2048 B 16-QAM 3/4, 14.15 ksym/s | 66.1 | 418 | 0.16 | 0.64 |
| 250 B QPSK 1/2, 7.075 ksym/s | 36.0 | 317 | 0.11 | 0.59 |
| 2048 B QPSK 1/2, 7.075 ksym/s | 225 | 2477 | 0.09 | 0.57 |
Back-to-back 250 B bursts at the top rate on the same core as the ungated idle search exceed one core (1.17); spread over two cores, or with the gate, they fit.

## 7. Verdict for the H3
**Tight, feasible with the work the budget already names; not feasible as budgeted today.** The whole receiver needs 0.77 of 4 cores and the streaming tail is 6 ms against 50, so the H3 has the capacity. The two per-core limits fail: the ungated idle search (0.48 against 0.25; the gated projection, 0.11-0.14, is arithmetic and has to be measured) and the burst decode (150.4 against 150 ms, the scalar Viterbi is 92 ms of it). Both are the owner's decision with the budget's options (sections 1 above); the spike was not tuned.

## 8. Still missing
- USB with the Lime (or the RTL-SDR) on the board's USB 2.0 port: not measured (not allowed on this card).
- The front-end DSP (resampling 250 -> 226.4 kS/s, about 20 Mflop/s), USB / SDR driver, header decode, tracking loops, `train_select`, the clock grid, the blanker's event handling, the Python wrapper and KISS framing: not counted (budget section 3).
- The gate and the fused filter in the proxy (item 1 gated row), a SIMD Viterbi (item 2): not in the spike.
- Native build on the board (Eigen missing).
- Proxy limits (budget section 4): the benchmark replays the stage work with plain kernels on synthetic data; it says how fast the A7 is at this much work, not what the C++ receiver will cost; the first translated module re-measures.

# Addendum: task 0061 (planning update 51, 2026-11-08 evening): criteria A-E of budget section 5
Run `cpp-spike/results/results-20261108-184305.txt` (parser tables `board-tables-20261108b.md`), jitter `jitter-20261108-A-sched_other.txt` (normal priority) and `jitter-20261108-B-sched_fifo_80.txt` (SCHED_FIFO 80, after the owner's `rt_group_sched=0`). Same board and card, 1296 MHz in all 197 one-second samples, peak 70.6 degC, no throttling. New in the spike: NEON Viterbi (`kernels.h` `viterbi_i16_neon`), fused filter + gate B / D in `bench_pipeline`, PFFFT with `-DPFFFT_ENABLE_NEON` (775 q-register float instructions in `pffft.o`), `bench_tx` (resampler, ACK and burst build, tail + ACK), `bench_concurrent`, `jitter`. Reused: everything of section 1 above; `analysis/results/idle_load_0054/ops.json` (gate counts), `sounder/frame_v1.py` (ACK and burst layout, RRC), `tools/nano-board/`.

## A1. Verdicts (owner's terms: one receive channel, no fall-behind)
| | criterion | measured | limit | status |
|---|---|---:|---|---|
| A | sustained receiver load, max over the load cases (gate B, NEON Viterbi) | **0.756 core** (worst: back-to-back 250 B 64-QAM 5/6 at 28.3 ksym/s) | target <= 0.70, hard <= 0.90 | **PASS, above the target** |
| B | receiver load concurrent / alone (TX thread on core 1, cores 2-3 busy) | 1.018 (worst repetition 1.019) | <= 1.10 | PASS |
| B | receiver + transmitter instances | 0.381 core (RX 0.325 at 100 % 7936 B occupancy + TX 0.056); with the worst A case 0.756 + 0.056 = 0.81 | <= 2.0 | PASS |
| C | last 500 B codeword (NEON Viterbi) + ACK build 8832 samples | 3.55 ms (NEON ACK) / 3.26 ms (NEON Viterbi + scalar ACK, derived) | <= 8 ms | PASS |
| D | jitter, 1 ms wake-ups, SCHED_FIFO 80, core 0, cores 1-3 busy + memcpy load, 10 min (600 000 wake-ups; run after the owner set `rt_group_sched=0` and rebooted) | median 131 us, 99.9 % 1043 us, **99.99 % 1912 us**, **maximum 4354 us**; 713 wake-ups (0.12 %) >= 1 ms late, 8 >= 3 ms | 99.99 % <= 1 ms, max <= 3 ms | **FAIL** (both) |
| E | Viterbi scalar 612.5 k steps/s, NEON 2.42 M; FIR 125 NEON 2.04 MS/s | >= 133 k / >= 1.131 M | PASS |
Rows 1-4 of section 1 (informational now): ungated idle 0.463 core, burst 151.1 ms scalar (83.3 ms with the NEON Viterbi), tail 6.9 ms scalar (2.1 ms NEON), whole receiver 0.754.
**Verdict for the H3:** with the gate and the NEON Viterbi, **one receive channel does not fall behind**: the worst sustained case uses 76 % of one core (24 % headroom; the resampler adds 3.3 %, giving about 79 %), the transmitter takes 6 % of another core, and both run side by side with 2 % interference. That is **feasible but tight against the 0.70 target**. **Criterion D fails as proposed:** with SCHED_FIFO the worst wake-up in 10 minutes was 4.35 ms late and 99.99 % were within 1.91 ms (at normal priority: 51 ms worst, 10 % beyond 1 ms). A 0.33-0.67 ms ALSA period (sx1255-interface section 5) would see xruns at this jitter; periods of about 5 ms or more would absorb it, which costs ACK latency in the 14 ms chain. The kernel is `PREEMPT_NONE`, `HZ=250`, cpuidle on, all interrupts may land on core 0. Options (owner decides; not tested): the D limit was a proposal to be calibrated by this measurement (section 5); a preemptible or PREEMPT_RT kernel; core 0 isolated from interrupts and other tasks (`isolcpus` / `irqaffinity`); cpuidle limited on the real-time core; larger I2S periods with the ACK chain re-budgeted.

## A2. Measured stage numbers
| item | ms per s of input (or per item) | note |
|---|---:|---|
| idle, ungated (PFFFT NEON) | 463.3 | was 480.4 with scalar PFFFT |
| idle, fused filter, no gate | 346.2 | |
| **idle, fused + gate B** | **163.8** | projection of section 1 was 110-140 |
| idle, fused + gate D | 185.0 | |
| gate B split: fused filter 125 taps 4:1 (scalar) / gate MF 129 / gate 64-point FFTs / search FFT 128 / search MF 129 / ranking FFTs 2048 / blanker + edges | 51.6 / 13.7 / 45.3 / 3.0 / 14.2 / 7.7 / 26.6 | the fused filter runs scalar (28.3 Mflop/s at 548 Mflop/s); a NEON kernel at the measured 1006 Mflop/s would make it about 28 ms (not measured) |
| burst 7936 B, scalar / NEON Viterbi | 151.1 / 83.3 ms | Viterbi 64 000 steps 27.0 ms NEON |
| tail codeword 500 B, scalar / NEON Viterbi | 6.9 / 2.1 ms | the scalar figure was 6.1 ms in the first run (code reorganised into `pipeline_proxy.h`) |
| resampler 192 -> 226.4 kS/s (283/240, 16 taps per phase, 4528-tap Kaiser prototype, 64 flop per output = 14.5 Mflop/s) | 39.4 scalar / 32.6 NEON | 3.3-3.9 % of a core; not in A |
| ACK build 8832 samples (260 symbols at 32 sps, RRC 513 taps, ramps) | 1.14 scalar / 1.46 NEON ms | the NEON variant of the spike is slower (not tuned) |
| burst build 7936 B (118 440 samples) | 24.0 scalar / 26.2 NEON ms | TX load at 100 % occupancy 0.056 core |
| FFT 1024 / 256 PFFFT NEON | 58 / 12 us | 62.9 / 12.75 us scalar build |

## A3. Matthias's question Q4: worst-case time of `push()` for a 10 ms block (numbers only)
| case | time per 10 ms block | basis |
|---|---:|---|
| idle, gate B (mean) | 1.6 ms | 163.8 ms per s / 100 |
| idle, gate D (mean) | 1.8 ms | 185.0 / 100 |
| idle, ungated (mean) | 4.6 ms | 463.3 / 100 |
| idle, gate B, a block that triggers one full coarse search (derived) | about 1.6 + 20 ms | search FFT + MF 17.2 ms per s at 0.85 searches per s (ops.json); per-block maxima were not measured |
| burst end, decode in `push()` codeword by codeword (streaming), NEON / scalar | + 2.1 / 6.9 ms per 500 B codeword | tail proxy |
| burst end, whole 7936 B burst decoded in one `push()` (batch), NEON / scalar | 83.3 / 151.1 ms | burst proxy |
| worst sustained, 250 B 64-QAM 5/6 back to back, gate B, NEON (mean) | 7.6 ms | criterion A 0.756 |
Means are from medians of whole-second proxies; the per-block maximum of a real receiver depends on where the stages fall in the blocks and is not measured by the spike.

## A4. What is still missing
the D options above (kernel preemption, core isolation); the optional I2S loopback (owner: overlay and bridge J2 pin 19 to 21); the H3 manual's I2S slave limits; USB is gone from the final hardware (SX1255 on I2S) so the USB row of section 8 is obsolete; the ALSA / I2S I/O path itself; the proxy limits of section 8 still apply.

# Addendum 2: task 0062 (planning update 52, 2026-11-08 late evening): A1 / A2 / D1 / D2, jitter matrix, SIMD kernels
Runs:
- `cpp-spike/results/results-20261108-simd062.txt`: Viterbi, vext, pipeline with the NEON fused filter, overload, hardening. 1296 MHz throughout, 43-48 °C, governor `performance`.
- `jitter-20261108-B3-sched_fifo_80-core3.txt`.
- Parser tables in `board-tables-20261108c.md`; A1 table in `a1-exchange-20261108.md`.

Reused: `cpp-spike` (kernels, `pipeline_proxy.h`, `bench_*`, `jitter`, `spin`, `run_board.sh`, `parse_results.py`), `tools/nano-board/`, `tnc/airtime.py` and `sounder/frame_v1.py` (burst and ACK lengths), the task 0061 stage numbers.
New:
- `image/nanopi/` (item 1);
- `cpp-spike/a1_exchange.py`, `src/bench_overload.cpp`, `src/vext_kernels.h`, `src/bench_vext.cpp`;
- the NEON fused filter in `pipeline_proxy.h`;
- qemu-user in the cross image, `tests/test_neon_qemu.py`.

## B1. Criteria of section 5 (planning update 52); numbers unchanged
| criterion | measured / computed | limit | status |
|---|---:|---|---|
| A1 conforming traffic: gated idle search + resampler + (data burst + ACK decode) per exchange, every mode x rate x size down to 1 user byte | **0.426 core** (worst: 1 B 64-QAM 5/6 at 28.3 ksym/s, exchange 94 ms) | target 0.70, hard 0.90 | **PASS (under the target)** |
| A1 sensitivity (data-burst share of airtime doubled) | 0.550 core | same | PASS |
| A2 flood of worst-cost bursts at 1.3 x real time for 10 s, then normal traffic (proxy) | backlog bounded at 210 ms (bound 200 ms + 1 block), 208 blocks dropped and counted, **recovery 327 ms**, normal traffic after the flood 136 of 137 bursts (the lost one straddled the recovery); no crash, no stall | recovery <= 1 s | **PASS** |
| A2 hardening inputs (zero, 1e30, Inf, NaN, denormal 1e-40; Viterbi LLR +-127, alternating, zero) | every kernel finished; time / random 0.998-1.001 on the A7 (scalar FIR, NEON FIR, NEON Viterbi) | no crash, no stall | PASS |
| D1 ACK chain (below) | 9.2 ms with the maximum jitter of 4.35 ms; 6.8 ms with the 99.99 % jitter; chip filter delays unknown | <= 14 ms | **PASS for the known parts; 4.8 ms left for the chip filters** |
| D2 no I2S xruns in 1 h | not measurable (no I2S yet) | 0 | open |
| B, C, E | unchanged from addendum 1 | | PASS |

**A1 notes.**
- Load per second = gated idle search with the NEON fused filter (0.146) + resampler (0.033) + (burst CPU + ACK CPU) / (burst + 53.25 ms).
- **ACK decode: estimated, not measured.** It uses the burst model for a header-only burst (preamble + 196 header symbols, 39 ms, 50 trainings), 11.5 ms. The 50 trainings make it conservative.
- The smallest bursts are the worst case: the fixed per-burst work (matched filter, 50 trainings) is spread over the shortest exchange.
- With the scalar fused filter A1 is 0.444 (sensitivity 0.569).
- Back-to-back bursts without ACKs (the old A, 0.756) are now only A2's hostile case.

**A2: what the proxy shows and what it does not.**
- It shows that the drop policy of `threading-model.md` section 5 bounds the backlog, counts the drops and recovers within 1 s on the A7 with the I/O thread at SCHED_FIFO. The RX thread's work is real kernel time (NEON Viterbi steps) calibrated to the measured stage costs.
- It does not show the receiver's own state handling after a discontinuity: there is no search state, no tracking loops, no event queue.
- **Finding:** dropping single oldest blocks while the flood lasts breaks almost every flood burst (11 of 131 decoded at 1.3 x). At a flood of exactly 1.0 x nothing is dropped and all 166 decode (backlog 140 ms).
- **Suggestion (owner / Matthias decide):** dropping whole bursts (or a backlog bound that is cut back to 0 at a burst boundary) would decode about 1/1.3 = 77 % of a 1.3 x flood instead of 8 %. It costs nothing for conforming traffic.

**Hardening, denormals.** On the A7 neither the scalar nor the NEON FIR slows down on denormal input. NEON flushes to zero, and the scalar build does not slow down measurably. On the PC (x86, scalar) the same input is 13 x slower. A C++ receiver that ever runs on x86 needs flush-to-zero (MXCSR FTZ/DAZ) set on its RX thread.

## B2. D1: the 14 ms ACK chain (end of the data burst at the antenna to the start of the ACK at the antenna)
| part | value | basis |
|---|---:|---|
| I2S RX period (last samples of the burst reach memory) | 0.67 ms | proposal 0.33-0.67 ms (`sx1255-interface.md` section 5); larger value |
| wake-up jitter of the RX thread, SCHED_FIFO 80 | **0.26 ms max / 0.24 ms 99.99 % with `isolcpus=3`** (step 2); 4.35 / 1.91 ms without isolation | jitter matrix B3 |
| tail codeword (NEON Viterbi) + ACK build 8832 samples | 3.55 ms | criterion C |
| I2S TX period (first ACK samples leave the SoC) | 0.67 ms | as RX |
| SX1255 RX and TX filter delays (decimation / interpolation chains) | **unknown** | not in the datasheet extract in the repo |
| **sum of the known parts** | **5.15 ms** with isolcpus (9.24 ms without) | |
| left for the chip filter delays | **8.85 ms** (4.76 ms without) | |

The jitter does not cause xruns by itself when the ring holds many periods (D2: rings >= 20 ms). It delays the moment the thread sees the end of the burst, which is why it belongs in D1 and not in the period. The task 0061 remark that 0.33-0.67 ms periods "would see xruns" is therefore only true for a 2-period ring; with D2's 20 ms rings the period can stay small.

## B3. Jitter matrix (`image/nanopi/jitter-matrix.md`)
| step | configuration | median | 99.9 % | 99.99 % | max | >= 1 ms | >= 3 ms | temperature |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 1 | baseline (0061 run B): RT on core 0, cores 1-3 busy + memcpy | 131 µs | 1043 µs | 1912 µs | 4354 µs | 713 | 8 | 35->70 °C |
| 1b | RT on core 3, cores 0-2 busy + memcpy, no isolation (no root needed) | 126 µs | 977 µs | 1944 µs | 5348 µs | 509 | 15 | 37->71 °C |
| 2 | `isolcpus=3 irqaffinity=0-2` (owner's `apply.sh`, 2026-11-10), RT on core 3, cores 0-2 busy + memcpy | **114 µs** | **224 µs** | **237 µs** | **263 µs** | 0 | 0 | 31->65 °C |
| 3, 4 | collapse into step 2 (no cpuidle driver on this kernel; busy load already pinned to 0-2) | | | | | | | |

Step 1b shows that the device interrupts on CPU0 are not the main cause: core 3, which has no device interrupts, is no better. What is left on core 3 is kernel work: per-CPU kworkers, timers, RCU, and memory-bus contention from the memcpy load on a non-preemptible kernel. `isolcpus` removes the movable part of it. **Step 2 result (2026-11-10, `jitter-20261110-S2-isolcpus3.txt`): maximum 263 µs in 600 000 wake-ups, none >= 1 ms, 1296 MHz throughout.** It is below the 1.5 ms stop rule, so steps 3-4 are not run. A preemptible kernel is not needed for D1 on this evidence. The governor stayed `performance` after the owner's reboot without anybody setting it (`verify.sh`, 2026-11-10).

## B4. SIMD: NEON fused filter, vector extensions, qemu
**NEON fused filter (125 taps, 4:1):**
- 26.0 ms per second of input, against 51.6 ms scalar.
- Gated idle second: gate B 145.7 ms (was 163.8), gate D 167.2 ms (was 185.0).
- Accuracy: max abs difference / output RMS 2.6e-6 over 3000 random blocks.

**Vector-extension variant (GCC `vector_size(16)`, one source, no intrinsics, no `#ifdef`):**

| kernel | A7 scalar -O3 | A7 hand NEON | A7 vext | x86 scalar no-vec / -O3 | x86 vext SSE2 / AVX2 |
|---|---:|---:|---:|---:|---:|
| Viterbi K=7 int16, M steps/s, saturating | 0.60 | **2.41** | 1.31 | 5.65 / 7.53 | 17.3 / 21.2 |
| Viterbi, wrapping metrics (bit-exact here: saturation never triggers for int8 LLRs over 4000 steps) | | | **2.29** | | 25.8 / 34.2 |
| complex FIR 15 taps, M outputs/s | 3.96 (planar autovec 4.97-5.33) | - | **2.97** | 40.9 / 47.2 (planar 200) | 162 / 154 |
| complex FIR 65 taps | 0.93 (planar 0.78-1.28) | - | 0.73 | 9.6 / 14.3 | 38.9 / 38.0 |

**Correctness and build:**
- Bit-exact: vext Viterbi (saturating and wrapping) 0 of 1000 blocks on the A7, under qemu and on x86. Hand NEON 0 of 1000.
- FIR: max abs difference / RMS 7.5e-7 (15 taps) and 1.5e-6 (65 taps).
- No warnings with `-Wall -Wextra` on either target.
- Disassembly: q registers on ARM (vext Viterbi 256 of 643 instructions, with 168 `vldr` and 102 `vstr` spills); xmm on x86 (VEX xmm with `-mavx2`; 16-byte vectors never become ymm).

**Lines:**

| kernel | scalar | hand NEON | vext |
|---|---:|---:|---:|
| Viterbi | about 40 | about 66 | about 73 |
| FIR | 11 | - | 24 |

**What was awkward:**
- Saturation by compare-and-select costs about 8 vector operations per add, and GCC does not turn it into `vqadd` / `paddsw`. This is the 1.31 against 2.41 M gap.
- Signed vector overflow is undefined, so the adds go through unsigned vectors.
- The decision bits need a shift-and-add tree because there is no movemask.
- `__builtin_shuffle` is GCC-only; clang has a different builtin.
- The byte packing assumes little endian.
- On the A7 the vext Viterbi spills heavily; the vext FIR is slower than plain scalar.

**Where it helps and where it does not:**
- **It helps** for integer kernels whose operations exist in every SIMD set (the wrapping Viterbi: 95 % of hand NEON on the A7, 3.4-4.5 x scalar on x86, from one source).
- **It does not help** where the fast path needs a special instruction (saturating add), nor for the float complex FIR on the A7 (slower than scalar; the planar layout with auto-vectorisation is the better portable route there).
- For the code base it would mean, per kernel:
  - one scalar reference file;
  - one vext file, used where it measures well;
  - a hand-NEON file only where vext loses (Viterbi with saturation);
  - no `#ifdef` in the vext files;
  - the build flags (`-mfpu=neon-vfpv4` or `-mavx2`) selected by the target.

**NEON under qemu-user on the PC: works.**
- qemu-arm 10.0.13 in the `nanopi-spike-cross` image (`qemu-user` added to the Dockerfile; container only, no binfmt on the host) runs the static armhf binaries.
- Wall time per check run, Docker start included: `bench_viterbi --check` 4.5 s, `bench_pipeline --check` 1.3 s, `bench_vext --check` about 23 s.
- `tests/test_neon_qemu.py` (2 tests, about 6 s) runs in the ordinary suite and skips without Docker, the image or the binaries.
- Speed under qemu means nothing; correctness does. The NEON kernels' bit-exact tests can be part of the normal test suite.

## B5. Verdict for the H3 (owner's terms)
- **One receive channel, conforming traffic: does not fall behind, with room.** The worst protocol-conformant case (data burst and ACK in alternation, smallest burst at the top rate) uses 43 % of one core; with the share of expensive bursts doubled, 55 %. The resampler and the gated search are included. This is under the 0.70 target.
- **Hostile traffic: recoverable.** The proxy shows a bounded backlog and 0.33 s recovery after a 1.3 x flood, and no kernel stalls on NaN, Inf, saturated or denormal input. Following a flood is not required; whole-burst dropping would follow 77 % of it (suggestion).
- **ACK in 14 ms: feasible on paper.** The known parts sum to 9.2 ms with the worst jitter seen; the SX1255 filter delays (unknown) must stay under 4.8 ms. The jitter itself (max 4-5 ms on this kernel) is the largest single part. The jitter matrix (isolcpus) is waiting for the owner's `apply.sh`.
- D2 (no xruns, 1 h) needs I2S hardware (loopback or SX1255).

## B6. Suggestions (numbers in section 5 unchanged; the owner decides)
- A1 has room (0.43 against 0.70): no further SIMD work is needed for the receiver's load. The NEON Viterbi and fused filter are enough.
- A2: drop whole bursts instead of single blocks under overload (above).
- D1: give the chip-filter part a number as soon as the SX1255 decimation and interpolation delays are known (Semtech question). If the jitter is not reduced by step 2, D1 still passes when those delays are under 4.8 ms.
- Section 5 could name the D1 jitter input as "maximum over a 10-minute run on the shipped kernel configuration".

**Update 2026-11-10 (jitter matrix step 2 after the owner's `apply.sh`):** with core 3 isolated (`isolcpus=3 irqaffinity=0-2`), the jitter is median 114 µs, 99.99 % 237 µs, maximum 263 µs, and no wake-up >= 1 ms. D1 known parts are 5.15 ms of 14 ms, leaving 8.85 ms for the SX1255 filter delays. Even the superseded D limits (1 / 3 ms) would now pass. Consequence for the image: the real-time I/O and RX threads go on the isolated core(s) and are pinned there. With `isolcpus=3`, other work uses cores 0-2 only, so the receiver instance needs an explicit CPU placement in the threading model (proposal; Matthias / owner).


# Addendum 3: task 0063 (planning update 53, 2026-11-10): A1 scalar, jitter step 3, I2S loopback, rate adapters, blanker order
Board as before (NanoPi NEO Core H3, kernel 6.18.60 `PREEMPT_NONE`, governor `performance`, 1296 MHz in every run), booted after the owner's `apply.sh --with-i2s-loopback` with `rt_group_sched=0 isolcpus=2-3 irqaffinity=0-1`; `verify.sh --with-i2s-loopback` all PASS. Limits of budget section 5 unchanged; no goodput change.

## C1. A1 fully scalar (item 1a): above the hard limit
`cpp-spike/results/a1-exchange-scalar-20261110.md` (`cross-scalar` build, `-mfpu=vfpv4`: no NEON anywhere).

| configuration | A1 max | sensitivity max |
|---|---:|---:|
| fully scalar | **0.907** (64-QAM 5/6, 28.3 ksym/s, 7936 B) | 1.081 |
| + NEON Viterbi only | 0.765 | 1.012 |
| + NEON fused channel filter only | 0.882 | 1.056 |
| + NEON burst matched filter (81 taps at 226.4 kS/s) only | **0.643** | 0.712 |
| + NEON Viterbi and matched filter | 0.535 | 0.658 |
| everything NEON (task 0062) | 0.426 | 0.550 |

**The first port cannot be scalar-only on the H3 for the 64-QAM 5/6 top rung at 28.3 ksym/s (0.907 > 0.90).** Neither kernel the task names (Viterbi, fused filter) brings it under 0.70 alone; the single kernel that does is the burst matched filter. Stopped there (no design). All other modes stay under 0.80 scalar.

## C2. Jitter step 3 (item 1b): `isolcpus=2-3 irqaffinity=0-1`
`cpp-spike/results/jitter-20261110-S3-isolcpus23.txt`, `image/nanopi/jitter-matrix.md` step 3. SCHED_FIFO 80, 1 ms grid, 10 min each; busy cores 0 and 1 plus memcpy.

| run | thread (core) | median | 99.9 % | 99.99 % | max | >= 1 ms | temp |
|---|---|---:|---:|---:|---:|---:|---|
| 3a alone | receive (3) | 87 µs | 157 µs | 175 µs | 192 µs | 0 | 39 -> 61 °C |
| 3b both | receive (3) | 54 µs | 145 µs | 196 µs | **339 µs** | 0 | 61 -> 73 °C |
| 3b both | transmit (2) | 133 µs | 234 µs | 783 µs | 1600 µs | 38 | same |

The transmit outliers come with the start and exit of the proxy load (`bench_tx` restarted in a loop on core 2: kernel work of exec / exit on a non-preemptible kernel); a real transmit thread does not exec, so this is pessimistic.

## C3. I2S loopback (item 2)
**(a) Internal LOOP bit:** `sun4i-i2s` exposes no control or device-tree property for `I2S/PCM_CTL` bit 3, and its regmap cache rewrites the register (bit cleared) on every stream start and stop. The only route is a register write from user space after the stream has started: `image/nanopi/i2s/i2s0-loop.sh` (root, `/dev/mem`; installed by `apply.sh --with-i2s-loopback`; the owner runs it). With the wire J2-19 to J2-21 in place the internal loop gives the same data path, so it was not needed; it remains for a board without the wire. It would test DMA and xruns only, not pins or clocking.

**(b) Wired loopback, H3 as clock master** (`sx1255-i2s0-loopback.dts`: 192 kHz, 2 x 32-bit slots, `mclk-fs` 128, dummy codec `test-codec`, one duplex PCM `hw:loopback,0`; `cpp-spike/src/i2s_duplex.cpp`: one linked duplex handle, blocking read of one period then write, I/O thread SCHED_FIFO 80 on core 3, 24-bit hash pattern checked slot by slot). Raw: `cpp-spike/results/i2s-20261110-pass1-nolock.txt` (sweep and D2, xruns and timing), `i2s-20261110-pass2.txt` (20 starts and D2 with every slot checked).

| period (frames / ms) | ring | xruns | read lateness 99.9 / 99.99 % / max | max ring fill | clock ppm |
|---|---|---:|---|---:|---:|
| 64 / 0.33 | 20 ms | 0 | 552 / 678 / 2203 µs | 416 frames (2.2 ms) | -2.63 |
| 64 / 0.33 | 40 ms | 0 | 594 / 755 / 2527 µs | 480 | -2.20 |
| 128 / 0.67 | 20 ms | 0 | 223 / 409 / 1772 µs | 336 | -2.62 |
| 128 / 0.67 | 40 ms | 0 | 253 / 625 / 1823 µs | 336 | -2.43 |
| 256 / 1.33 | 20 ms | 0 | 99 / 233 / 1205 µs | 224 | -2.51 |
| 256 / 1.33 | 40 ms | 0 | 121 / 1199 / 1715 µs | 336 | -2.37 |
| **D2: 128, 1 h, cores 0 and 1 busy + memcpy** | 20 ms | **0** | 467 / 632 / **5368 µs** | 1040 frames (5.4 ms of 20 ms) | -3.11 |
| D2 pass 2, same, every slot checked: 0 bit errors | 20 ms | **0** | 256 / 396 / **5645 µs** | 1088 frames | -3.08 |

Sweep: 120 s each, board otherwise idle (33-42 °C); D2 under load 60-62 °C; 1296 MHz throughout. Read lateness = interval between two returns of the blocking read minus the period.

- **D2: PASS** (0 xruns in 1 h under load, ring 20 ms, period 128; the ring never filled beyond 27 %). **Pass 2 (`i2s-20261110-pass2.txt`), same hour under load with every slot checked: 691 188 832 frames verified, 0 mismatches, 0 bit errors, 0 xruns, one acquisition (delay 33.5 frames = 174 µs, slot shift 1), no resync; lateness 99.9 / 99.99 % / max 256 / 396 / 5645 µs, ring fill at most 1088 frames, clock -3.08 ppm, 64 °C.**
- **Slot alignment is not fixed at start (finding).** The first 30 s run after boot locked with the data in place (delay 26 frames); every later start (the 7 runs of pass 1 and 20 of 20 starts of pass 2) came up with the capture **shifted by one 32-bit slot**, i.e. L and R swapped (seen directly with `aplay` / `arecord` and a known pattern), and pass 1's frame-based checker therefore never locked (its xrun and timing numbers are valid). The checker now searches the delay in slots. The round-trip delay changes with every start: 12.5-33.5 frames (65-175 µs) over 20 starts. For the SX1255 (I on one slot, Q on the other) a one-slot shift means **I and Q swapped (spectrum mirrored) and half a sample of skew between them**; the I/O layer cannot assume a fixed slot phase after a start or an xrun recovery. Whether this comes from the H3 master start, the linked start of two DMA channels or the dummy codec is not known; it has to be checked in the slave case with the SX1255 (a known tone through the chip's digital loopback or the RF loopback at start-up would detect it).
- **Read lateness is larger than the timer jitter.** On the isolated core 3 the timer test (C2) never exceeded 339 µs, but the period wake-ups through the DMA interrupt reached 1.2-2.5 ms on the idle board and 5.4 and 5.6 ms once in each loaded hour (99.99 % 396-632 µs). The DMA interrupt (`1c02000.dma-controller`) is served on CPU0 (`irqaffinity=0-1`), which runs the load. Not verified hypothesis: the DMA completion runs as a softirq / tasklet that is deferred to `ksoftirqd/0` (SCHED_OTHER) under load and waits for a 4 ms scheduler tick (HZ 250). Candidates (image changes, the owner decides; not done): DMA interrupt affinity to core 3 (`/proc/irq/30/smp_affinity`, a `files/` service), or a preemptible kernel (`jitter-matrix.md`, image-build stage). D1 below uses the measured maximum, 5.65 ms.
- **Clock:** the 192 kHz frame count against `CLOCK_MONOTONIC_RAW` is -3.1 ppm over the hour (-2.2 to -2.6 ppm over the 120 s runs; driver hw time stamps -3.1 to -4.5 ppm). Both clocks come from the board's 24 MHz crystal, so this is the frequency ratio of the audio PLL (24.576 MHz from 24 MHz), not a crystal tolerance. In the real case the SX1255 is the master and its crystal sets the rate; the H3 then only counts it.
- Pin timing: no scope or logic analyser in the repo; not measured.

**(c) What the master loopback does not prove (the real case is the H3 as slave of the SX1255):**
1. Slave mode (`BC_FC` on the H3 side: BCLK and LRCK in from J2-17 / J2-15): the input path, the FIFO behaviour when the clock comes from outside, and start-up when the clock is already running.
2. The SX1255's slot format (24-bit slots, BCLK 9.216 MHz in mode B2): as master the H3 driver gives LRCK 256 kHz with 24-bit slots, which is why the loopback uses 32-bit slots; in slave mode this trap does not apply, but the 24-bit slot setting is untested.
3. Signal integrity and timing at the pins (setup / hold at 9.216 MHz, cable to the SX1255 board).
4. Clock tolerance and drift of the SX1255 crystal; the loopback measures only one crystal against itself.
5. The slot phase at start (above): whether I and Q come out in place with the SX1255 as master.
6. The SX1255 filter delays (D1), its start-up time and the SPI configuration.

## C4. D1 with the new numbers (ACK chain, limit 14 ms)
| part | NEON kernels | scalar only |
|---|---:|---:|
| I2S RX period (128 frames at 192 kHz) | 0.67 ms | 0.67 ms |
| wake-up lateness of the I/O thread (measured through I2S, max of the two D2 hours) | 5.65 ms | 5.65 ms |
| I2S FIFOs + start offset (round trip of the loopback, max of 20 starts) | 0.18 ms | 0.18 ms |
| tail codeword + ACK build (criterion C) | 3.55 ms | 7.84 ms |
| TX adapter on the ACK (8832 samples, CPU) | 1.40 ms | 1.40 ms |
| adapter group delays RX + TX | 0.08 ms | 0.08 ms |
| I2S TX period | 0.67 ms | 0.67 ms |
| **sum of the known parts** | **12.2 ms** | **16.5 ms: FAIL** |
| left for the SX1255 filter delays | **1.8 ms** | none |
| same with the timer jitter of C2 (0.34 ms) instead of the I2S lateness | 6.9 ms, 7.1 ms left | 11.2 ms, 2.8 ms left |

D1 passes for the known parts only with the NEON kernels, and the margin for the chip filters shrinks from 8.85 ms (addendum 2, with the timer jitter) to 1.8 ms because the real I/O path wakes up later than the timer test. Moving the DMA interrupt off the loaded core is the first thing to try (owner's decision, image change).

## C5. Rate adapters (item 3) and blanker order (item 4)
- TX adapter 226.4 -> 192 kS/s (polyphase 240/283, Kaiser beta 9, 16 taps per output, scalar): 35.8 ms per s of output = **3.6 % of a core**, the same for a 64-QAM burst and the CW tone. B with the adapter (RX core 3, TX core 2): RX CPU x1.014 (limit 1.10); TX instance 0.099 core at 100 % occupancy (0.055 without). `cpp-spike/results/results-20261110-txadapt063.txt`.
- Requirements (derived in `docs/hardware/radio-interface-requirements.md`, "Rate adapter requirements"; `analysis/results/rate_adapter_0063/`): ripple <= 0.05 dB (achieved 0.0006 / 0.0015 dB), stopband RX >= 91 / TX >= 86 dB (achieved 107 / 99-102 dB), EVM floor >= 53 dB per adapter (achieved about 110 dB); group delay 41.7 µs RX, 35.3 µs TX; 12 taps per phase is the minimum, 16 pass with >= 13 dB margin. Both adapters run in the core threads; the I/O thread only copies.
- Blanker order (`analysis/results/blanker_order_0063/`): blanking at 192 kS/s before the adapter (B) does not beat resample-then-blank at 226.4 (A, the plan): upper 95 % bound of goodput B - A +0.016 kbit/s at 5 impulses/s (criterion 0.5 kbit/s); pooled B slightly worse (297 bursts lost, 203 rescued of 72 000). Field recordings converted 250 -> 192 -> 226.4 decode like 250 -> 226.4 within noise. **Option A stays.**

## C6. For the owner and Matthias (proposals; nothing applied)
1. **Scalar-only first port:** fails A1 (0.907) and D1 (16.5 ms) on the H3 at the top rung. Options: a NEON matched filter (A1 0.643) plus the NEON Viterbi for the tail (C), or keep the scalar port and disable 64-QAM 5/6 at 28.3 ksym/s on the H3 (goodput cost: the top rung only; not computed here). The owner decides.
2. **DMA interrupt on the isolated core** (`smp_affinity` of IRQ 30 to core 3), then repeat D2 and read the lateness again. This would be jitter-matrix step 4 (I2S).
3. **I/O layer:** detect the I2S slot phase after every start and xrun recovery; it cannot be assumed (C3).
4. **Placement:** the I/O thread on an isolated core, not on 0-1: a loaded, non-isolated core gave 4.35 ms of timer jitter (step 1). This contradicts point 4 of `proposal-for-matthias-20261110.md` (I/O thread on the non-isolated cores); see the note there.

# Addendum 4: task 0064 (planning update 54, 2026-11-12): H3 manual, I2S slot phase, DMA interrupt on the isolated core, NEON tolerances
Board as in addendum 3; the owner applied the tree three times on 2026-11-12 (step 4: DMA interrupt service and `i2s0-regs.sh`; step 5: `threadirqs`; step 5b: `threadirqs` removed, `ksoftirqd/3` at FIFO 75); `verify.sh --with-i2s-loopback` passes after each. Manual notes: `docs/hardware/h3-manual-notes.md` (item 1). Limits unchanged; no goodput change.
## S1. Where the I2S slot shift arises (item 2)
Sources: `docs/hardware/h3-manual-notes.md` (item 1), `cpp-spike/results/i2s-start-path-20261112.md` (item 2a, driver read), raw results `cpp-spike/results/i2s-20261112-e4e5.txt`, `i2s-20261112-e123-pass1-firstslot.txt`, `i2s-20261112-e123-pass2-steady.txt`. Board after the owner's apply of 2026-11-12 (DMA interrupt on core 3), wired loopback, H3 master, 192 kHz, 2 x 32-bit slots.

**What the experiments show**
- **E4 (first start after a reboot against a later start):** the first stream after the reboot came up **in place** (slot shift 0, delay 21 frames, 115 M frames, 0 errors); the next start, 5 s after the first stream stopped, came up **shifted by one slot** (delay 23.5 frames). This repeats 2026-11-10 (in place after boot, shifted afterwards).
- **E5 (registers, dumped by the owner during both streams):** CTL, FMT0, FMT1, CLKD, CHCFG, TX0CHSEL, RXCHSEL, TX0CHMAP and RXCHMAP are **identical** in the in-place and the shifted stream (CTL 0x00060117, FMT0 0x00001f77, TX0CHSEL 0x00001031, RXCHSEL 0x00001001, both maps 0x76543210). Only FIFO levels and the sample counters differ. TXCNT - RXCNT read back to back is 8-10 samples in both dumps; two registers cannot be read at the same instant, so the parity of that difference carries no information.
- **E1 (capture restarted 20 times, playback running), E2 (playback restarted 20 times, capture running), E3 (start order linked / capture first / playback first, prefill full / half / one period, start threshold, S24_LE words):** every start whose steady state could be measured is **phase 1** (the slot that carries channel 0 is the second slot), with the steady fraction above 0.999 in every start: 20/20 linked, 20/20 E1, 19/20 E2 (1 too short), 20/20 capture first, 20/20 playback first (full and half prefill), 20/20 S24_LE. Unknown: E2 with one period of prefill (segments too short for the steady measure, 9 of 9 measurable ones phase 1) and the start-threshold variant (playback underran in every start). E2 with no prefill: the playback start fails with EPIPE (an empty ring cannot start).
- The phase of the **first** valid slot after a start was mixed in E2 (7/13); these slots carry left-over data and are not the steady phase. The first-slot measure of pass 1 is superseded.

**Where it arises: table**

| candidate | evidence | verdict |
|---|---|---|
| mapping registers (TXnCHMAP, RXCHMAP, CHSEL offsets) | identical in the in-place and the shifted stream (E5); the driver writes TX and RX symmetrically (item 2a) | **excluded** |
| TX engine start (`TX_EN` at an arbitrary LRCK phase, empty FIFO) | restarting only the playback 20 times never changes the phase (E2) | **excluded as the per-start cause** |
| RX engine start (`RX_EN` at an arbitrary LRCK phase) | restarting only the capture 20 times never changes the phase (E1) | **excluded as the per-start cause** |
| start order, prefill, start threshold, word format | phase 1 in every variant (E3) | **excluded** |
| DMA start (`maxburst` 8, DRQ after enable) | the delay varies by start (21-34 frames) but the parity does not | **excluded as the per-start cause** |
| state of the I2S block that survives a stream stop | in place only on the first stream after a reboot (2 of 2 boots), shifted on every later start (every one of more than 200 later starts in tasks 0063 and 0064); the driver resets the block (reset line) only at probe, never on stop or runtime suspend; `GL_EN` is cleared at runtime suspend, but the FIFOs and the internal slot counters are not reset by it (the manual says nothing on what `GEN = 0` resets) | **most probable: one slot of state left over from the first stream** (a word in a FIFO or a slot counter not reset by flush / GEN), not proven |

What the loopback cannot separate: whether the left-over slot sits on the TX side (the H3 sends R first) or the RX side (the H3 stores R first). Both sides are the H3. With the SX1255 each direction is checked on its own (a known tone from the SX1255 receive path, and our known pattern through the SX1255 transmit path into the RF loopback).

## S2. Fix ladder (proposal; the owner decides)
1. **Configuration fix:** none found. The mapping is symmetric and correct; inverting LRCK polarity or swapping RXCHMAP would only invert the error, which then is wrong on the first start after boot. Not proposed.
2. **Start-sequence workaround in the I/O layer** (no OS change): (a) a **slot-phase check at every start and every xrun recovery** (the marker-pattern decoder of the spike is the prototype; with the SX1255 the check needs a known signal: the chip's digital or RF loopback at start-up, the owner's self-calibration plan, `sx1255-interface.md` section 1); (b) correction in software: if the phase is 1, the I/O thread drops one 32-bit word once (half a frame of delay, 2.6 µs at 192 kHz), so the stream is aligned for the rest of the run; on the TX side the same by prefixing one zero word. (c) Alternative without a check: open and close one stream at boot ("warm-up start") so the block is always in the shifted state, then correct by one slot statically. It relies on the unproven "once after boot" behaviour and is fragile; not proposed as the main fix.
3. **Driver change:** assert the module reset (`has_reset`, bus soft reset bit 12) in `sun4i_i2s_runtime_suspend` / `resume`, or flush both FIFOs and clear `GEN` before `TX_EN` / `RX_EN` in the order the manual gives (enable first, `GEN` last). Effort: a small patch to `sun4i-i2s.c` plus an image kernel package that is rebuilt for every Armbian kernel update (same cost as the preemptible kernel of `jitter-matrix.md`). Only if (2) cannot work. A patch also needs a test on the SX1255 in slave mode.
- **Whatever the fix, the I/O layer needs the slot-phase check** (2a). The real case is the H3 as slave of the SX1255: repeat E1, E2 and E4 in slave mode when the chip is on the bench (the SoC cannot be the slave of itself; no external clock source is planned).
- **Cost of an uncorrected swap:** I and Q exchanged = the complex conjugate of the signal (spectrum mirrored about the centre) plus half a sample (2.6 µs) of skew between I and Q. The carrier offset changes sign, the pilots are conjugated and the constellation is mirrored: **nothing decodes**, and our transmissions would be received by nobody (and occupy the mirrored channel when the SX1255 centre is offset). It is a hard failure, not a loss of margin.

## S3. DMA interrupt and I/O thread on core 3 (item 3)
**Users of the DMA controller on this board (3a):** only I2S0 (DRQ 3, channels 0 and 1); UART0 has a `dmas` property but takes no channel (`/sys/class/dma/dma0chan*/in_use`). The manual: one controller, 12 channels, one shared interrupt (GIC 82 = Linux IRQ 30). Moving it to core 3 touches nothing else. Two USB host controllers (`usb4`, `usb5`, 0 counts) sit on cores 2 / 3 despite `irqaffinity=0-1`; `verify.sh` reports them.

**Interrupt cost:** 3000 DMA interrupts per second (two streams, 1500 periods per second each); on an otherwise idle board about **0.2 % of core 3** (10 softirq ticks in 60 s).

**Results** (raw: `cpp-spike/results/i2s-20261112-step4-rxother.txt`, `i2s-20261112-step5-probes.md`, `i2s-20261112-step5b-aborted.txt`, `i2s-20261112-step4-rxfifo70-aborted.txt`; scripts `cpp-spike/board-scripts/i2s_step4.sh`, `i2s_step4_probe.sh`; long-running proxies `cpp-spike/src/proxy_load.cpp`):

| arrangement (period 128, ring 20 ms; cores 0 and 1 busy unless noted) | duration | xruns | read lateness 99.99 % / max |
|---|---|---:|---|
| addendum 3: DMA interrupt on CPU0, I/O thread core 3, no receive proxy | 1 h (x2) | 0 | 396-632 µs / 5.37-5.65 ms |
| **step 4**: DMA interrupt core 3, receive proxy **SCHED_OTHER** on core 3, transmit proxy FIFO 70 core 2 (long-running) | 1 h | **0** (0 bit errors in 691 M frames) | 842 µs / **9.36 ms** |
| step 4, receive proxy **SCHED_FIFO 70** on core 3 (the real arrangement) | 60 s | **56** | 933 µs / 50 ms |
| step 5 `threadirqs` | - | - | **does not work on 6.18.60 armhf**: boot WARNING `kernel/jump_label.c:199` (static key enabled before `jump_label_init()`), no handler is threaded |
| **step 5b**: as step 4 with `ksoftirqd/3` at FIFO 75, receive proxy FIFO 70 | 60 s | **59** | 566 µs / 1.6 ms |
| step 5b, core 0 idle (memcpy on core 1 only), transmit proxy on | 300 s (stopped) | **45** | 313 µs / 11.3 ms |
| step 5b, cores 0 and 1 **idle**, receive proxy FIFO 70 (with or without the transmit proxy) | 60 s | 0 | 68-369 µs / 0.13-0.42 ms |

**Findings**
1. **A SCHED_FIFO receive thread on core 3 plus saturated housekeeping cores stalls the I2S path** with the DMA interrupt on core 3: the probes (`i2s-20261112-step5-probes.md`) show that it needs both conditions (FIFO receive thread on core 3 **and** cores 0 and 1 both busy with SCHED_OTHER work); either alone gives 0 xruns. At the xruns the ring was at most 57 % full: the I/O thread did not fall behind; the period updates (DMA tasklet -> `snd_pcm_period_elapsed`, all on core 3, no workqueue: `virt-dma.c`, `pcm_dmaengine.c`) arrived too late and ALSA declared the xrun. `ksoftirqd/3` at FIFO 75 does not change it. The kernel logged `sched: RT throttling activated` once; the RT load on core 3 (about 0.65 core) is below the 0.95 limit, so throttling is not proven. **Cause open**; the next diagnostic needs root (owner): `perf sched record` or `trace-cmd` with `sched_switch`, `sched_wakeup`, `irq` and `softirq` events over a failing minute, and a temporary `kernel.sched_rt_runtime_us=-1` to test throttling.
2. **The long-running transmit proxy** (never restarted, FIFO 70 on core 2, burst + ACK + adapter every 0.5 s = 0.13 core) caused no outliers on core 3 in the hour of step 4. The 1.6 ms outliers of step 3b came with the restarts of `bench_tx` (exec / exit), as assumed.
3. **Step 4 does not reach the stop criterion** (I2S maximum below 1.5 ms under the D2 load): the best hour with the DMA interrupt on core 3 has 9.36 ms, worse than addendum 3 (5.65 ms, interrupt on CPU0). Below 1.5 ms is reached only with idle housekeeping cores (0.13-0.8 ms in 60 s probes).
4. **Not measured yet, and the deciding comparison:** DMA interrupt back on CPU0 (service disabled) with the SCHED_FIFO receive thread on core 3 under the D2 load. Addendum 3 measured that interrupt placement only without a receive proxy. **Measured 2026-11-13: S7** (the stall stays with the interrupt on CPU0).
5. A preemptible kernel (`CONFIG_PREEMPT` / `PREEMPT_RT`, image build, `jitter-matrix.md`) is listed only; with it `threadirqs` is implied and the softirq work runs in threads with settable priorities.

**Spike notes:** the spike's I/O thread hashes every received sample (0.21 core); a real I/O thread only copies. A blocking `snd_pcm_readi` can return fewer frames than asked under load; `i2s_duplex` now reads the rest (`short_reads` in its output).

## S4. D1 recomputed (item 3d; NEON kernels, limit 14 ms)
| part | value |
|---|---:|
| I2S RX period (128 frames) | 0.67 ms |
| wake-up lateness of the I/O thread (L) | see below |
| I2S FIFOs + start offset (round trip 21-34 frames, item 2) | 0.18 ms |
| tail codeword + ACK build (NEON Viterbi, criterion C) | 3.55 ms |
| TX adapter on the ACK | 1.40 ms |
| adapter group delays | 0.08 ms |
| I2S TX period | 0.67 ms |
| **sum without L** | **6.55 ms** |

| L from | L | D1 | left for the SX1255 filters |
|---|---:|---:|---:|
| addendum 3, interrupt on CPU0, 1 h under D2 load (no receive proxy) | 5.65 ms | 12.2 ms | 1.8 ms |
| step 4, interrupt on core 3, receive proxy SCHED_OTHER, 1 h under D2 load | 9.36 ms | 15.9 ms | **FAIL** |
| step 5b, receive proxy FIFO 70, idle housekeeping cores (60 s probes, max) | 0.81 ms | 7.4 ms | 6.6 ms |
| **S7 (2026-11-13): interrupt on CPU0, receive proxy SCHED_OTHER on core 3, 1 h under D2 load** | **6.67 ms** | **13.2 ms** | **0.8 ms** |
| real arrangement (FIFO receive thread on core 3) under the D2 load | xruns | - | **not achieved** (S7: RT throttling; 1 h at 0.42 core: 101 xruns, max 18.0 ms) |

The best arrangement measured over a full hour under the D2 load is still addendum 3's (interrupt on CPU0): D1 12.2 ms, 1.8 ms left. Step 4 does not improve it.

## S5. NEON kernels in the first port (item 4; documents only, Matthias proposes the code layout)
Owner, 2026-11-12: NEON wherever it makes sense; the scalar-only first port is dropped. In order of effect on the budget (addendum 3 C1): **burst matched filter** (81 taps at 226.4 kS/s; alone it takes A1 from 0.907 to 0.643), **Viterbi K=7** (0.765 alone; it also keeps the ACK tail C at 3.55 ms instead of 7.84 ms), **fused channel filter** (0.882 alone). All three: A1 0.426.

| kernel | type | test against the scalar reference | measured difference (tasks 0061 / 0062) | proposed limit |
|---|---|---|---|---|
| Viterbi K=7 (int16 metrics) | integer | **bit-exact** | 0 bit errors in 4000 steps, 0 of 1000 blocks (hand NEON and vector extensions, A7, qemu, x86) | identical output |
| fused channel filter (PFFFT + gate) | float | max abs difference / output RMS over random blocks | 2.6e-6 (3000 blocks, `results-20261108-simd062.txt`) | **1e-5 of the output RMS** |
| burst matched filter (81-tap real FIR on complex input) | float | same | **not measured** (only its speed); a FIR of the same family: 7.5e-7 (15 taps) and 1.5e-6 (65 taps) of RMS (vector extensions) | **1e-5 of the output RMS**; the first port measures it |
| for reference: RX resampler, ACK build (NEON) | float | max abs difference, unit-amplitude signals | 1.8e-7 and 3.6e-7 | (not needed in the budget) |

Why 1e-5 of RMS: it is about 4 x the largest measured float difference (2.6e-6) and leaves room for a different summation order, and it is -100 dB, far below every quality requirement (the rate adapters may add an EVM floor of -53 dB, `radio-interface-requirements.md`; the 64-QAM 5/6 threshold is about 20 dB SINR). The same number was already proposed in `proposal-for-matthias-20261109.md`. A test fails if a NEON file exists but the build silently uses the scalar path (lesson of the spike: the PFFFT NEON define was missing once).

## S6. For the owner (proposals; nothing applied)
1. **Slot phase:** implement the check-and-correct of S2 (2a, 2b) in the I/O layer; repeat E1, E2, E4 in slave mode with the SX1255.
2. **Interrupt placement:** step 4 is not better. Proposal: disable `i2s-dma-irq-core3.service` (interrupt back on cores 0-1) and run the missing comparison (S3 finding 4) with the same 1 h test; keep `ksoftirqd/3` at FIFO 75 or revert it with the service.
3. **Root-only diagnostic** of the stall (S3 finding 1): `perf sched` / `trace-cmd` over a failing minute, and a temporary `sysctl kernel.sched_rt_runtime_us=-1` test. The owner runs them; Claude Code writes the commands.
4. **`threadirqs` stays out** of the image on this kernel; remove it by hand if it is still in `extraargs` (done on 2026-11-12).
5. If the stall cannot be removed: the receive thread does not need SCHED_FIFO on core 3 when it is alone there (step 4 hour: 0 xruns with it at SCHED_OTHER), at the price of a 9.4 ms worst wake-up of the I/O thread, which fails D1.

## S7. Follow-up 2026-11-13: interrupt back on CPU0 (owner decision 1) and the stall
The owner disabled `i2s-dma-irq-core3.service` and rebooted (DMA IRQ 30 on CPU0, `ksoftirqd/3` back at SCHED_OTHER). Same load as S3 (cores 0 and 1 busy, long-running transmit proxy FIFO 70 on core 2, I/O thread FIFO 80 on core 3). Raw: `cpp-spike/results/i2s-20261113-step6-cpu0-probes.md`, `i2s-20261113-step6-cpu0-rxother.txt`.

| receive proxy on core 3 (interrupt on CPU0) | duration | xruns | read lateness 99.99 % / max |
|---|---|---:|---|
| none | 60 s | 0 | 715 µs / 0.96 ms |
| SCHED_OTHER | 60 s | 0 | 733 µs / 1.23 ms |
| **SCHED_OTHER** | **1 h** | **0** (0 bit errors in 691 M frames) | **602 µs / 6.67 ms** |
| SCHED_FIFO 70 | 5 x 60 s | 39-43 per minute | 700-735 µs / 7.5-50.1 ms |

**Findings**
1. **The stall does not depend on the interrupt placement.** With the interrupt on CPU0 a SCHED_FIFO receive thread on core 3 plus busy housekeeping cores still gives about 40 xruns per minute; the DMA softirq no longer runs on core 3 (`ksoftirqd/3` 0-1 ticks per minute).
2. **What is starved** (`/proc/<tid>/schedstat` before and after one FIFO minute, `cpp-spike/board-scripts/core3snap.sh`, no root): the two SCHED_OTHER per-CPU kernel threads on core 3, `ksoftirqd/3` (runnable but waiting 18.8 s of the minute, ran 6.6 ms in 42 slices) and `kworker/3:0-events` (waiting 9.6 s, ran 4.4 ms in 33 slices); 42 slices match the 42 segments (xrun restarts) of that minute. Three of five maxima are 50.1 ms, the SCHED_OTHER reserve per second (`sched_rt_runtime_us` 950000 / 1000000). Likely chain: the FIFO receive thread holds back a per-CPU work item or softirq on core 3, the I2S path depends on it (directly or through a flush run on a busy housekeeping core; unbound workqueues are limited to cores 0-1), and the 50 ms reserve finally lets it run. Which work item and which waiter: root trace `cpp-spike/board-scripts/i2s_stall_trace.sh` (owner decision 2, read-only `perf record`).
3. **Best measured arrangement over a full hour with a receive load on core 3:** interrupt on CPU0, receive thread SCHED_OTHER on core 3: 0 xruns, max 6.67 ms (step 4 with the interrupt on core 3: 9.36 ms). **D1 (NEON) = 6.55 + 6.67 = 13.2 ms, 0.8 ms left** for the SX1255 filters (S4). Without a receive load the hour gave 5.65 ms (12.2 ms).
4. **For the owner:** keep the service disabled (interrupt on cores 0-1). Until the stall is understood the receive DSP thread runs at SCHED_OTHER on core 3 (D1 margin 0.8 ms); a SCHED_FIFO receive thread there is not usable on this kernel under full housekeeping load. No goodput change.
5. **Root trace (owner decision 2, `cpp-spike/results/i2s-20261113-stall-trace.md`): the cause is RT bandwidth throttling.** The RT threads on core 3 (I/O thread + FIFO receive proxy) used exactly 950 ms in every 1 s window (`sched_rt_runtime_us` 950000 per 1000000); for the remaining 50 ms the kernel holds back every RT task on core 3 and the core sits idle while the woken I/O thread waits (20 gaps of 40-51 ms in 20 s). Not a kernel bug; the `ksoftirqd/3` / `kworker/3:0` starvation (finding 2) is a side effect. Busy housekeeping cores matter because the spike I/O thread (hashing every sample) grows from about 0.21 to 0.48 core under the memcpy load.
6. **Confirmation:** receive proxy FIFO 70 with less work: 0 xruns in 60 s at 0.33 and 0.43 core (max 0.90 / 1.13 ms), but the **hour at 0.42 core failed** (101 xruns, max 18.0 ms; core 3 RT about 0.91 on average, some seconds reach 0.95). A FIFO receive thread on core 3 needs clear margin below 0.95 in every second, or the RT limit lifted (`kernel.sched_rt_runtime_us = -1`, image change, owner decides; then a runaway RT thread can hold core 3 for good, and `psi_avgs_work` / `vmstat` work on core 3 waits until the RT threads sleep).
7. **For the owner (proposals):** (a) keep the receive DSP thread at SCHED_OTHER on core 3 (measured: 0 xruns in 1 h, D1 13.2 ms, 0.8 ms left); or (b) FIFO receive thread with an RT budget for core 3 (I/O + DSP) of at most about 0.8 core under full load, checked once the real I/O thread exists (the spike's hashing I/O thread does not fit with A1 0.426); or (c) `kernel.sched_rt_runtime_us = -1` in `image/nanopi/` (`files/etc/sysctl.d/`), then the FIFO arrangement's 60 s probes suggest a worst wake-up near 1 ms (D1 about 7.7 ms), to be confirmed by an hour. No goodput change in any of them.


# Addendum 5: task 0065 (planning update 55, 2026-11-13): I/O thread on core 2, flood, load curve, D1 by percentile, E6, slot correction
Board: NanoPi NEO Core, kernel 6.18.60 (`PREEMPT_NONE`), `isolcpus=2-3 irqaffinity=0-1`, governor `performance`, 1296 MHz in every run (no throttling; 37-73 °C). Wired I2S loopback (H3 master, 192 kHz, 2 x 32-bit slots), period 128, ring 20 ms. Tree of task 0065 applied by the owner once, one reboot (`i2s-dma-irq.service` installed, not enabled; `i2s0-rebind.sh`). Scripts `cpp-spike/board-scripts/i2s_step8.sh`, `i2s_loadcurve.sh`, `i2s_corr20.sh`, `rt_sampler.py` (RT time per core and second from `schedstat`, no root); raw logs `cpp-spike/results/i2s-20261113-step8a-hour.txt`, `-step9-loadcurve.txt`, `-corr20.txt`, `-e6-rebind.md`.

## U1. Cheap I/O thread (item 1a)
`i2s_duplex --checker-core N`: the SCHED_FIFO I/O thread only reads one period into an RX ring and writes one period from a TX ring (lock-free single-producer rings, 1024 periods = 0.68 s each, locked in memory); a SCHED_OTHER checker thread on core N checks every captured slot (bit errors, slot phase) and a generator thread fills the TX ring. If the checker falls behind, the I/O thread drops whole periods and counts them (`rx_ring_dropped_frames`); "0 bit errors" is claimed only for checked frames.
| load | I/O thread (core 2) | checker (core 0) | generator |
|---|---|---|---|
| idle board | 0.089-0.10 core | 0.13-0.14 core (hash pattern; marker 0.22) | 0.02 |
| cores 0 and 1 saturated (D2 load) | 0.30-0.31 core (highest second 0.31) | 0.22-0.24 | 0.06 |
The single-thread spike needed 0.21 (idle) to 0.48 (loaded). The I/O thread's own CPU still triples under the memcpy load (memory-bus contention; load curve U4). In no run did the checker skip a period (0 dropped frames).

## U2. Steps 8a and 8b (item 1b)
Receive proxy SCHED_FIFO 70 alone on core 3; I/O thread FIFO 80 and long-running transmit proxy FIFO 70 (0.13 core) on core 2; checker on core 0; cores 0 and 1 saturated (spin + memcpy); slot correction on.
| arrangement | run | xruns | bit errors | read lateness 99.9 / 99.99 % / max | > 1.5 ms / > 5 ms | highest second RT core 2 / core 3 |
|---|---|---:|---:|---|---|---|
| **8a** (DMA interrupt on cores 0-1) | 60 s, RX 0.43 (0.44) | 0 | 0 | 418 / 761 µs / 0.85 ms | 0 / 0 | 0.58 / 0.58 |
| 8a | 60 s, RX 0.55 (0.61) | 0 | 0 | - / 691 µs / 0.81 ms | 0 / 0 | 0.53 / 0.77 |
| **8a** | **1 h, RX 0.43 (0.44)** | **0** | **0** (691 M frames, all checked) | **391 / 726 µs / 5.27 ms** | **12 / 4** | **0.58 / 0.61** (no second above 0.90) |
| 8b (DMA interrupt on core 2, `ksoftirqd/2` SCHED_OTHER) | 60 s, RX 0.43 | 0 | 0 | - / 897 µs / 0.94 ms | 0 / 0 | 0.71 / 0.56 |
| 8b | 60 s, RX 0.55 | 0 | 0 | - / 862 µs / 0.91 ms | 0 / 0 | 0.62 / 0.62 |
- **The RT throttling of addendum 4 S7 is gone:** no core carries more than 0.77 RT in any second. The I/O thread no longer shares a core with a thread that can reach 100 %.
- **8b is not better:** 99.99 % 0.86-0.90 ms against 0.69-0.76 ms, and 0.1 core more RT load on core 2 (the interrupt work). `ksoftirqd/2` ran 20 ticks in 2 minutes (the softirq runs at interrupt exit, as expected). The hour was run with 8a; `i2s-dma-irq.service` is disabled again (owner).
- **Stop rule (item 1d):** the maximum of the hour is 5.27 ms (not below 1.5 ms; 5 ms or more). The tail is 12 wake-ups above 1.5 ms and 4 above 5 ms per hour, spread over the hour (none in the first 5 min, about one per 5 min after). The load curve (U4) shows no wake-up above 1.5 ms at up to 75 % housekeeping load in 5 minutes each. No further kernel options were tried.

## U3. Flood phase (item 1c, criterion A2 on the real arrangement)
8a, receive proxy at 0.43 core; from t = 25 s for 60 s it decodes back to back (100 % of core 3; input cost 1.3 core per second of input; backlog capped at 1 s, beyond that input is dropped and counted).
- Core 3 was throttled as expected (RT above 0.95 in 33 of the 60 s; the proxy got 0.94-1.03 core per second).
- The proxy dropped 47.7 s of input in total (backlog at 1 s from the second flood second on) and **recovered 1.0 s after the flood** (backlog 0, then 0.44 core per second as before).
- **The I/O thread on core 2: 0 xruns, 0 bit errors**, 99.99 % 729 µs; the 120 s run had 5 wake-ups above 1.5 ms and one of 5.1 ms (the 60 s runs without flood had none, the hour had 12 per hour, so this is not clearly an effect of the flood).

## U4. Load curve (item 2): lateness against housekeeping load
8a, receive proxy 0.43; DUTY = `spin` duty on cores 0 and 1 (10 ms period) and memcpy duty on core 1 (`jitter --memload SECONDS DUTY`, new); 5 minutes per point (450 000 reads).
| duty cores 0 and 1 | xruns | 99.9 % | 99.99 % | max | > 1.5 ms | > 5 ms | I/O thread CPU | highest second RT core 2 / 3 |
|---|---:|---|---|---|---:|---:|---|---|
| 0 % | 0 | 216 µs | 430 µs | 0.70 ms | 0 | 0 | 0.10 | 0.27 / 0.56 |
| 25 % | 0 | 275 µs | 650 µs | 0.79 ms | 0 | 0 | 0.16 | 0.35 / 0.53 |
| 50 % | 0 | 341 µs | 705 µs | 0.94 ms | 0 | 0 | 0.18 | 0.34 / 0.67 |
| 75 % | 0 | 298 µs | 679 µs | 0.87 ms | 0 | 0 | 0.21 | 0.42 / 0.69 |
| 100 % | 0 | 412 µs | 717 µs | 1.08 ms | 0 | 0 | 0.30 | 0.50 / 0.52 |
| 100 %, 1 h (U2) | 0 | 391 µs | 726 µs | 5.27 ms | 12 | 4 | 0.30 | 0.58 / 0.61 |
- The 99.99 % grows from 0.43 ms (idle) to about 0.7 ms (25 % and more) and then stays flat; no point up to 75 % had a wake-up above 1 ms in 5 minutes. At 100 % the hour's tail rate (12 per hour above 1.5 ms) means about one per 5 minutes, so a 5-minute point cannot exclude a tail of that size at 75 % either: **only an hour at the point the owner names can.**
- **Which load is realistic: not known until the C++ link layer and the host interfaces exist.** One number: the Python link layer (KISS decode, AX.25, aggregation, pack, ACK handling, receiver unpack and KISS encode) costs 1.9 ms of PC CPU per 7936-byte exchange (30 frames of 256 B) and 0.14 ms per single 256-byte frame (`analysis/linklayer_cpu_0065.py`, results in `analysis/results/linklayer_cpu_0065/`; asyncio, TCP and the session layer not included). Scaled with the measured PC/H3 ratio of the C++ benchmarks (about 5x; 10x assumed for interpreted Python as an upper bound) that is 1-3 % of one core at the most frequent large exchanges (1.6 per second at 7936 B) and below 1.5 % at 10 small exchanges per second. The rest of the housekeeping (TCP, OS, service thread, SPI for the AGC) is unmeasured. Saturated cores 0 and 1 are far above anything known.

## U5. D1 by percentile (item 3)
**Reading of `tnc-design.md` (lines 85 and 104):** confirmed. The receiver sends the ACK 14 ms after the end of the burst; the sender calls it lost at 58 ms (14 ms turn-around + 39 ms ACK airtime + 5 ms). An ACK that starts up to about 5 ms late still ends before 58 ms. One caveat: the 58 ms is checked on the sender, whose own I/O wake-up and ACK decode also fall inside it; the 5 ms margin is therefore an upper bound for the receiver's lateness.

D1 = 6.55 ms (known parts, NEON kernels, addendum 4 S4) + L (I/O wake-up lateness) + SX1255 filter delays (unknown).
| arrangement (1 h under the D2 load) | L at 99.99 % | D1, left for the filters | L max | D1 with the max, left |
|---|---|---|---|---|
| **8a: I/O core 2, DMA interrupt cores 0-1, RX FIFO alone on core 3** | **0.73 ms** | **7.3 ms, 6.7 ms left** | 5.27 ms | 11.8 ms, 2.2 ms left |
| addendum 4 S7: I/O core 3, RX SCHED_OTHER on core 3 | 0.60 ms | 7.2 ms, 6.8 ms left | 6.67 ms | 13.2 ms, 0.8 ms left |
| addendum 3: I/O core 3, no receive load | 0.40-0.63 ms | 7.0-7.2 ms | 5.65 ms | 12.2 ms, 1.8 ms left |

**Cost of the tail (8a hour):** an ACK is late only if one of its about two wake-ups (the read of the last period, the write of the ACK's first period) is more than 5 ms late, beyond the slack. 4 wake-ups above 5 ms among 5.4 M per hour gives p = 2 x 4 / 5.4 M = **1.5e-6 per ACK** (assumes the late wake-ups are independent of the ACK timing; the counts are small: 4 events, 95 % upper bound about 9, p up to 3.4e-6).
| exchanges per second | late ACKs (retransmissions) per hour | goodput cost, 7936 B 64-QAM 5/6 28.3 ksym/s (103.4 conservative / 110.0 protocol kbit/s) |
|---|---|---|
| 1 | 0.005 (one per 190 h) | 0.00015 / 0.00016 kbit/s |
| 3 (smaller bursts only: a 7936 B exchange lasts 0.614 s) | 0.016 | below 0.0002 kbit/s |
| 10 (single 256 B frames: 14.4 / 19.5 kbit/s) | 0.053 | 0.00002 / 0.00003 kbit/s |
Each late ACK costs one exchange (`retransmission`), so the goodput loss is p / (1 + p) of the goodput: **negligible (below 0.001 kbit/s in both columns).** Even the stricter count (12 wake-ups above 1.5 ms per hour) gives p = 4.4e-6. A systematic stall (addendum 4 S7, 40 per minute) would cost whole bursts every few seconds: it must be zero and is zero here.

## U6. Slot phase: E6 and the correction (item 4)
- **E6 (owner ran `sudo i2s0-rebind.sh`; `cpp-spike/results/i2s-20261113-e6-rebind.md`):** the first stream after the driver rebind is **in place** (slot shift 0), starts 2-5 are shifted, exactly as after a reboot (first stream after this boot: 0, second: 1). The rebind asserts and deasserts the I2S0 bus reset (`sun4i_i2s_remove` / `sun4i_i2s_probe`, v6.18); the card goes away and comes back, nothing else is touched. **The leftover-state theory is confirmed** as far as the loopback shows. As a workaround the rebind gives only the first start; every restart after an xrun is shifted again.
- **Correction in the spike (`--correct-phase rx|tx|both`):** after every start and xrun recovery the checker finds the phase; on phase 1 the I/O thread drops one 32-bit word on RX once (or inserts one zero word on TX), then the checker verifies phase 0. In loopback TX and RX cannot be separated; the TX side is tested by the expected results rx -> 0, tx -> 0, both -> stays 1 (the two cancel): all three seen on the board (smoke runs) and in the selftest.
- **20 starts with the correction (rx), idle board:** phase 1 in all 20, **phase 0 after the correction in all 20**, 0 xruns, 0 bit errors; time from start to verified phase 0 **89-96 ms**. **5 provoked xruns** (30 ms without reading) in 60 s: each recovery came up with phase 1 and was corrected (6 corrections including the start), 0 bit errors, phase never non-zero afterwards; 98 688 frames (0.5 s) unchecked around the six starts. **The 1 h of U2 ran with the correction:** one correction at the start, phase 0 for the hour.
- **Cost:** the I/O thread pays one memmove per period after an RX shift (inside the 0.09-0.30 core above); the check itself ran in the checker thread (0.13-0.24 core because it checks every slot of a known pattern). The real modem has no known pattern in the received stream: the check after a start needs another method (S2 of addendum 4: a known tone through the chip's loopback, or the I/Q statistics). Its cost is not measured here.
- Side note: after a correction the spike's `delay_frames` counts from the re-acquisition point (about 4000 frames instead of 25); a bookkeeping artefact, not a physical delay. Not used for D1.

## U7. For the owner (proposals; nothing applied beyond the owner's apply)
1. **Thread layout:** I/O thread SCHED_FIFO on core 2 with the TX thread, RX core thread SCHED_FIFO alone on core 3, DMA interrupt on cores 0-1 (8a). `i2s-dma-irq.service` stays disabled; it can stay in the tree as a switch or be removed.
2. **D1:** 7.3 ms at the 99.99 % (6.7 ms left for the SX1255 filters); tail cost negligible. `kernel.sched_rt_runtime_us` stays at its default (no need with 8a).
3. **Load curve:** name the housekeeping load for the one-hour point (proposal: 50 %, the highest point that is still a large multiple of every known housekeeping number).
4. **Slot phase:** the check-and-correct goes into the I/O layer; the rebind is not needed. How the phase is found without a known pattern (SX1255 loopback tone or I/Q statistics) is the open design point, together with the SX1255 slave-mode repeat of E1/E2/E4/E6.
5. **Memory lock:** `mlockall` of the spike fits the 8 MB `memlock` limit of `klaus` only with rings of 1 MB; the real modem's service user needs its own `memlock` line in the image (`limits.d`), sized from its rings.

# Addendum 6: task 0066 (planning update 56, 2026-11-15): warm-up E7, SX1255 loopback and sxxcvr notes, slot-phase detectors, A2 cap, memlock, closing verdict
Board as in addendum 5 (kernel 6.18.60, `isolcpus=2-3`, governor `performance`, 1296 MHz, wired loopback H3 master, 192 kHz, 2 x 32-bit slots). One reboot by the owner, then `i2s_e7_root.sh` (sudo, with driver rebinds between the variants instead of one reboot each: E6 showed the same state) and `i2s_e7_user.sh` + three flood runs as klaus. Results `cpp-spike/results/i2s-20261115-e7-warmup.md`, `i2s-20261115-a2-caps.md`.

## V1. E7: warm-up (item 1)
| after a block reset | warm-up | time | steady phase of the following real starts |
|---|---|---:|---|
| reboot | W1 (open, prepare, close; no start) | 8.9 ms | 1st 0, then 1 (19) |
| rebind | none | - | 1st 0, then 1 (19) |
| rebind | **W2 (start, stop at once)** | **7.6 ms** | **1 (20 of 20)** |
| rebind | W3 / W5 (xrun) / W4 | 108 ms / 248 ms / 5.0 s | 1 (20 of 20 each) |
| after W4, no reset | 10 min and 1 h idle (runtime status `suspended`) | - | 1 (5 + 5) |
| no reset | 20 new processes with W2 / 20 without | - | 1 (40 of 40) |
| no reset | one process, W2, 100 starts | - | 1 (100 of 100) |
- **The cheapest warm-up that works is W2 (7.6 ms, 7.3-9.1 ms over 21 runs).** A stream must be triggered; prepare alone does not count. After it the phase is static: 230 of 230 later starts at the same steady phase, including runtime suspend (it does not reset the block) and program restarts (the state is in the block, not the process).
- **Stale first frames:** most starts (88 of 100 in part d) begin with up to 33 frames left over from the previous stream, then relock. The phase check decides on the **steady phase** (after the first 64 frames), never on the first frames.
- Not shown: SX1255 as master (H3 slave), 24-bit slots, TX or RX alone, suspend to RAM.

## V2. SX1255 loopback notes (item 2)
`docs/hardware/sx1255-loopback-notes.md`: the chip has a digital and an RF loopback bit (`CK_SEL` 0x10 bits 3 / 2), one sentence each in the datasheet, no levels, no timing, nothing on I2S mode B; it does not guarantee a muted TX pin during the RF loopback. Separate TX and RX PLLs (step 35.156 Hz) allow a TX LO offset (20 kHz = 569 steps) whose leakage tone is an absolute RX reference; LO leakage is specified only as -8 dBc relative. Semtech questions 6-11 added to `sx1255-interface.md` section 7.

## V3. sxxcvr study (item 3)
`docs/hardware/sxxcvr-notes.md` (MIT licence quoted in full, read only, nothing copied): **mode B2 works in silicon** with the SX1255 as I2S master and 32-bit slots (0x12 = 0x22, 0x13 = 0x2C, R = 256). **Warning:** the 24-bit-slot rates, including R = 192 (our 192 kS/s), are commented out as "did not work correctly"; cause unknown. One L/R swap after a rate change while running, cured by toggling the chip's RX / TX enable. Option A stays; the first bench test tries 24-bit slots at 192 kS/s early.

## V4. Slot-phase detectors (item 4, simulation)
`docs/cpp-port/slotphase-detector-notes.md`, `sim/slotphase_check.py`. A one-word shift is z = j(H_A x* + H_B x): mirror plus half a sample of skew; the unmirrored residual of a tone is tan^2(pi f/fs) = -9.4 dB at 20 kHz. TNR (tone to noise in 100 Hz) needed for P_wrong < 1e-6:
| observation | time | detector 1 (TX LO leakage at +20 kHz, RX absolute) | detector 2 (known TX tone, TX phase) |
|---|---|---|---|
| coherent 1024 | 5.3 ms | 21.6 dB | 21.6 dB |
| coherent 4096 | 21.3 ms | 15.6 dB | 15.5 dB |
| **coherent 16384** | **85.3 ms** | **9.6 dB** | **9.5 dB** |
| 16 x 1024 non-coherent | 85.3 ms | 10.4 dB | 10.2 dB |
(IRR 24 dB; 30 / 40 dB gain less than 1 dB.) Cost 1.3 ms FFT or 0.4 ms matched DFT on the H3, once per start. Own-burst decodes are a weak monitor: TX and RX both shifted cancel only for a TX-RX phase near 0 / 180 degrees (64-QAM EVM -12.7 dB at 90 degrees); N = 3 consecutive own-burst failures schedule the detectors at the next idle time.

## V5. A2 backlog cap (item 5)
| cap | recovery, model cap x A/(1-A), A = 0.43 | recovery measured (proxy, 10 ms steps) | I/O thread |
|---:|---:|---:|---|
| 1.0 s | 0.75 s | 0.86 s | 0 xruns, 0 drops, 0 bit errors, max 5.25 ms |
| 0.5 s | 0.38 s | 0.39 s | same, max 4.95 ms |
| 0.3 s | 0.23 s | (0.01 s: bookkeeping artefact of the idle work set on the first step) | same, max 4.87 ms |
Lower limit from conforming traffic (`analysis/rx_backlog_conforming_0066.py`): whole-burst decode peaks at a **303 ms** backlog (QPSK 3/4, 14.15 ksym/s, 7285 B, 3 s burst limit; 824 ms without the limit), per-codeword streaming at 12 ms. **0.3 s would drop conforming whole-burst traffic. Proposal: 0.5 s** (owner decides; `threading-model.md` section 5).

## V6. Memlock (item 6)
Sizing 32.7 MB locked (RX ring with the 1 s cap, 3 s burst buffers RX and TX, receiver working set 10 MB, stacks); `image/nanopi/shipped/etc/security/limits.d/90-modem-memlock.conf` sets 64 MiB for the placeholder `MODEM_SERVICE_USER`, **shipped image only, not applied** (klaus unchanged). A systemd unit needs `LimitMEMLOCK=64M` and `LimitRTPRIO=80` (limits.d covers logins only); `mlockall(MCL_FUTURE)` locks 8 MB per default thread stack, so threads get explicit small stacks.

## V7. Closing verdict for the H3 (owner's terms)
| criterion | limit | measured (NEON kernels, real thread layout 8a) | state |
|---|---|---|---|
| one receive channel, conforming traffic never falls behind (A1) | target 0.70, hard 0.90 core | **0.426 core** (worst: 1 B 64-QAM 5/6 at 28.3 ksym/s); sensitivity 0.550 | PASS |
| hostile traffic recoverable (A2) | no crash, no stall, recovery <= 1 s | flood 60 s at 1.3x: backlog bounded at the cap, recovery 0.39 s at cap 0.5 (0.75 s at 1.0), I/O untouched | PASS |
| concurrency (B) | <= 1.10 / <= 2.0 core | 1.018 / 0.81 core | PASS |
| last codeword + ACK build (C) | <= 8 ms | 3.55 ms | PASS |
| ACK chain D1 at the 99.99 % | <= 14 ms | **7.3 ms** (6.7 ms left for the SX1255 filters); with the hour's max 11.8 ms; tail cost < 0.001 kbit/s | PASS for the known parts |
| no I2S xruns (D2) | 0 in 1 h | 0 in 1 h (691 M frames, all checked, 0 bit errors) | PASS (loopback, H3 master) |
| I/O wake-up jitter | inside the 5 ms ACK slack | 99.99 % 0.73 ms, max 5.27 ms, 4 per hour above 5 ms | PASS (tail priced in D1) |
| slot phase | static and checkable before any sample reaches the core | W2 warm-up 7.6 ms, then 230/230 starts at one phase; one-word correction 20/20 starts, 5/5 xrun recoveries; detector design needs TNR >= 9.6 dB in 85 ms | PASS in master mode; slave mode open |
**The H3 is sufficient for one receive channel with the NEON kernels**, for everything that can be measured without the chip.

**Open until the SX1255 is on the bench:**
- slave-mode repeat (SX1255 as I2S master) of E1, E2, E4, E6 and E7 (warm-up and slot phase);
- B2 itself, and 24-bit slots at 192 kS/s (failing in sxxcvr: try them first, keep 32-bit alternatives in mind);
- the chip's filter delays for D1 (6.7 ms left);
- loopback tone levels (TNR for detectors 1 and 2), PLL pulling and phase noise over 85 ms, TX pin muting in RF loopback, whether the digital loopback works at I2S level;
- TX EVM through the chip, I2S pin timing at the NEO Core header.

# Addendum 7: task 0067 (planning update 57, 2026-11-15): pointers and one correction
No board run. New: rate and slot options `docs/hardware/sx1255-rate-slot-options.md`; adapters for 144 / 250 kS/s `analysis/results/rate_adapter_0067/report.md` (16 taps per phase pass at every rate; scaled cost: RX unchanged, so **A1 stays 0.426**; TX adapter 2.7 / 3.6 / 4.7 % of a core; **D1 6.9 / 7.3 / 7.7 ms** at the 99.99 % for 144 / 192 / 250 kS/s, the chip filters not included); first bench plan `docs/hardware/sx1255-first-bench-plan.md`; summary for Matthias `for-matthias-20261115.md`.
**Correction of V7, criterion B:** "0.81 core" for receiver + transmitter is 0.756 (the old criterion A, worst back-to-back case of task 0061) + 0.056 (TX); with the conforming-traffic figure A1 0.426 and the TX instance with its adapter (0.099 core at 100 % occupancy, C5) the sum is about **0.53 core**. Both are far below the limit of 2.0; the verdict does not change.
