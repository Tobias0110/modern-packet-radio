# Performance budget of the C++ receiver on the NanoPi (task 0053 item 9)

Status: **placeholders of the planning assistant (review 2 point 3), written down before the work so that the board spike (task 0035) has a pass or
fail.** The numbers below are the spike's pass / fail criteria. **A changed number needs the owner** (decision recorded as an ADR or in the ROADMAP);
the spike and the parser (`cpp-spike/parse_results.py`) read them from `docs/cpp-port/performance-budget.json` and may not edit them.
Target: Allwinner H3, 4 x Cortex-A7, armhf, NEON-VFPv4, 226.4 kS/s input chain (CLAUDE.md: no feature above this rate).
**All H3 values in sections 1 to 5 are history (H3 / NanoPi, frozen as the reference board). The restatement for the Raspberry Pi 4 (BCM2711, the product host since 2026-11-27, task 0080) is section 6; targets, limits and the load definition are unchanged.**

## 1. The budget

| # | Criterion (json id) | Limit | Python prototype (PC, i5-4570S 2.9 GHz) | Estimate on the A7 (this document, section 3) | What the spike measures |
|---|---|---|---|---|---|
| 1 | Idle search, noise only: share of one A7 core (`idle_search`) | <= 25 % of one core | 278 ms CPU per s of input = 28 % of a PC core (noise, search v2 "fast"); 473 ms (ladder); 292 ms (impulse noise) | **about 30-35 % with NEON kernels (assumption), 120 % scalar: at risk** | `bench_pipeline` `idle_second` (with PFFFT), one core, others idle; repeated with 3 cores busy |
| 2 | 7936 B 64-QAM 5/6 burst (0.52 s, 14 716 symbols): decode time after the burst (`burst_decode`) | <= 150 ms | no direct measurement; ladder mean 7.7 ms header + 31.7 ms payload per burst (153 ms mean burst), the large burst is costlier | **about 60-100 ms with NEON kernels and int16 Viterbi, 240-280 ms scalar** | `bench_pipeline` `burst_7936B_64qam56` (proxy, see section 4) |
| 3 | End of burst to decoded frame at the KISS port (`end_to_kiss`) | <= 50 ms | not applicable (batch decode) | **3-6 ms if decoded codeword by codeword while the burst arrives (streaming); 60-100 ms (the whole burst) if not: criterion fails without streaming** | `bench_pipeline` `tail_codeword_500B` (last codeword: 4000 Viterbi steps, 800 symbols equalised and demapped, one training) |
| 4 | Whole receiver, idle search plus decoding at 100 % channel occupancy (`whole_receiver`) | <= 2 of the 4 cores | 0.47 core at the ladder; 1.0-1.4 s of PC CPU per s of input in the v1 search (task 0034) | **about 0.5 core (item 1 + item 2 / 0.52 s)** | derived by the parser from items 1 and 2; plus a run with all four cores busy |
| 5 | Viterbi K=7 int16, steps per second (`viterbi_rate`, ADR 0017) | >= 133 k steps/s at the top rate | - | 1-3 M steps/s scalar (41-82 Mcycles per 64 k steps at 1 GHz) | `bench_viterbi` |
| 6 | Channel-select FIR 125 taps, samples per second (`channel_fir`) | >= 1.131 M samples/s (5 x the 226.4 k stream: at most 20 % of a core) | included in item 1 (channel filter 14 ms of 278 ms) | scalar about 2-3 MS/s, NEON about 10 MS/s (assumption) | `bench_fir` |

Items 5 and 6 are kernel-level limits derived by the spike author: item 5 is the ADR 0017 requirement (133 k steps/s); item 6 requires the
channel filter to run at 5 x the stream rate (1.131 MS/s), i.e. to take at most 20 % of one core. They are **new and also need the owner's
agreement**; items 1-4 are the review's placeholders unchanged.

Verdict categories of the parser: PASS, "PASS (tight)" (more than 70 % of a "<=" limit, or less than 1.4 x a ">=" limit), FAIL, n/a (not measured).
Overall: feasible / feasible but tight / not feasible as budgeted / incomplete.

## 2. Python measurements behind the numbers

Sources: `analysis/results/rx_opcount_20261030_fast/` (task 0034, search v2 "fast", final field path), `docs/cpp-port/porting-notes-inputs.md`.
PC: Intel i5-4570S 2.9 GHz (2013), one thread, Python / NumPy / SciPy (a PC with SIMD and a 25 MB-class cache hierarchy, not comparable with the A7).

| input | CPU ms per s of input | note |
|---|---:|---|
| noise only | 278 | no candidates; power edges 24.8/s, coherent-search calls 61/s, FFT points 4.09 M/s |
| engine-on impulse noise (`idle_noise`) | 292 | FFT points 4.40 M/s, blanker events 4/s |
| field idle recordings (`idle1`..`rpm2300`) | 751-787 | 6.9 candidates/s: header, payload, sample-clock grids |
| ladder (bursts at the operating point) | 473 | |
| search v1 (previous default) | 1000-1400 | task 0034 original figures; v2 is 2.2 x faster in the field regression |

Per burst (ladder, 20 s slice, `porting-notes-inputs.md`): header 7.7 ms, payload 31.7 ms (mean over all modes), search 0.10 s per second of channel time.

## 3. Load estimate per stage (from the operation counts)

Operation counts per second of input, noise column (task 0034, `table.md`); 1 MAC = 2 flop.

| stage | count per s of input | Mflop/s | ms at 1000 Mflop/s (NEON) | ms at 250 Mflop/s (scalar) |
|---|---|---:|---:|---:|
| channel filter, 125 real taps on complex (ADR 0023) | 226.4 k samples x 125 x 2 MAC = 56.6 MMAC | 113 | 113 | 453 |
| decimating 81-tap FIR 4:1 (search v2) | 9.17 MMAC | 18 | 18 | 73 |
| coherent search FFTs (1024-point class) | 4.09 M FFT points, 149 Mflop (task 0034 estimate) | 149 | 149 | 596 |
| matched filter in the search | 15.2 MMAC | 30 | 30 | 122 |
| blanker detector and band power | 679 kS, about 8 flop per sample (my estimate) | 5 | 5 | 22 |
| power edges, window sums | 226 kS, about 5 flop (my estimate) | 1 | 1 | 5 |
| **idle total** | | **316** | **316 ms = 32 % of a core** | **1.27 s = 127 % of a core** |

Burst of 7936 B, 64-QAM 5/6 at 28.3 ksym/s (0.52 s, 14 716 symbols, about 64 000 information bits):

| stage | work | Mflop or Mcycles | ms NEON-class | ms scalar |
|---|---|---:|---:|---:|
| matched filter 81 taps over 118 k samples | 19 MMAC | 38 Mflop | 38 | 152 |
| equalizer training, 50 x (64 x 15 normal equations plus 15 x 15 Cholesky; 49 per burst in the ladder) | 50 x 0.1 Mflop | 5 Mflop | 5 | 20 |
| equalizer application, 3 passes of 15 complex taps | 5.3 Mflop | 5 Mflop | 5 | 21 |
| soft demap, 14.7 k symbols | | 0.5 Mflop | 0.5 | 2 |
| Viterbi 64 k steps x 64 states = 4.1 M state updates, 10-20 cycles each (ADR 0017) | | 41-82 Mcycles | 7-16 (SIMD, factor 5-8) | 41-82 at 1 GHz |
| **total** | | | **about 55-65 ms** (plus the unmodelled stages below) | **about 240-280 ms** |

Assumptions, stated as such: **Cortex-A7 at 1008 MHz; 1000 Mflop/s sustained for NEON float kernels (peak is 4 flop/cycle = 4 Gflop/s for
vmla.f32 on d registers, much less for the memory-bound filters) and 250 Mflop/s for scalar VFP code (about 0.25 flop/cycle).** These are my
assumptions from general knowledge of the A7, **not measured and not from a datasheet in the repo; the spike replaces them** (section 4). The
x86 test run of the benchmark programs on the development PC gives the idle second in 91 ms and the burst proxy in 32 ms (single core, PFFFT);
the A7 will be several times slower than that, which is why item 1 is flagged as at risk.

What the estimate leaves out (each adds load; the spike cannot measure them yet): resampling 250 -> 226.4 kS/s in the front end (18 ms per s in
Python), USB handling and the SDR driver, the Python wrapper and KISS framing, header decode (7.7 ms per burst in Python), tracking loops,
`train_select`, the sample-clock grid (13 retrains), the blanker's event handling, memory and cache effects on 512 MB DDR3 with a 512 kB L2, thermal
throttling. The payload code is the K = 7 (133,171) convolutional code with puncturing, **not LDPC** (the earlier wording of the porting notes was wrong, corrected in update 45); the Viterbi row is the right kernel.

Cheap reductions if item 1 fails (all keep the 226.4 kS/s rate): symmetric channel-filter taps (halves 113 Mflop), polyphase decimation, FFT only
where the power-edge detector fires (already so), int16 or fixed-point filter kernels, a cheaper first-stage detector before the coherent search.

## 3a. Idle stage with fused filter and gate (ADR 0025 addendum 2026-11-06, accepted; task 0057 item 3)
Planning numbers from `docs/cpp-port/idle-load-0054.md` section 2 (operation counts of the Python study per second of input noise at 226.4 kS/s, plain form, 1 MAC = 2 flop, rates of section 3: 1000 Mflop/s NEON, 250 Mflop/s scalar, **not measured on the board**):

| idle variant | Mflop/s | % of one A7 core, NEON | % scalar |
|---|---:|---:|---:|
| today (v2: 125-tap filter at 226.4 kS/s, 81-tap decimator, no gate) | 327 | 32.7 | 131 |
| fused decimating filter only (every 4th output of the 125 taps) | 224 | 22.4 | 90 |
| fused + gate B (64 bins, threshold 0.20) | **83** | **8.3** | **33** |
| fused + gate D (threshold 0.17, fallback) | 98 | 9.8 | 39 |

The projected idle share of item 1 becomes **8 % (NEON) / 33 % (scalar)** with fused + gate B against the limit of 25 %: NEON passes with a wide margin, the scalar figure still misses the limit (the gate must be on, and NEON kernels are needed; a folded-tap kernel is worth one test in the spike, idle-load section 2). Stage split of fused + gate B: decimating filter 28.3, gate matched filter 11.6, gate 64-point FFTs 28.4, remaining searches 2.7, blanker 5, edges 1, rankings 5.6 Mflop/s. At 100 % channel occupancy the burst filter (113 Mflop/s of burst time) comes on top of the 28 Mflop/s idle filter: +10 Mflop/s against today (about 1 % of a core). The earlier rows of section 1 (278-316 ms per s, 32 % NEON) are the figures without the gate (idle-load counts 327 Mflop/s with the same assumptions; the 3 % difference is the budget's rounding of the stage list). **The board spike is the check:** `bench_pipeline` `idle_second` has to be re-run with the fused filter and the gate (gate off / B / D switchable, section 4 row 1 and the spike plan), the three CPU shares replace the table above, and the decision rule of item 1 (<= 25 % of one core) applies to the gated figure. Limits in the json stay unchanged until the owner approves a change.

## 4. What the board spike must measure to confirm or change each number

| Item | Measurement (program, `run_board.sh`) | Decision rule | Measured 2026-11-08 (task 0060, `board-spike-20261108.md`, 1296 MHz, no throttling) |
|---|---|---| --- |
| 1 idle search | `bench_pipeline` `idle_second`: CPU time of one second of noise through the idle work set (the proxy replays the operation counts above: channel filter, blanker passes, 81-tap decimation, window sums, 3996 FFTs of 1024 points, matched filter), PFFFT build, median of 7, one core, other cores idle; again with the other three cores running `spin` | median <= 0.25 s per s. FAIL: the owner decides between a cheaper detector, a higher limit (and the effect on the number of cores left for the rest) or another board | 0.480 core (FAIL); 3 cores busy 0.490; PFFFT with NEON 0.459 |
| 2 burst decode | `bench_pipeline` `burst_7936B_64qam56`: matched filter 118 k samples, 50 trainings, 3 equaliser passes, demap, 64 000 Viterbi steps (int16) | median <= 150 ms. Also report the scalar-against-NEON ratios of the kernels | 150.4 ms (FAIL); 3 cores busy 150.4 ms |
| 3 end to KISS | `bench_pipeline` `tail_codeword_500B` | median <= 50 ms; valid only with codeword-by-codeword streaming (review 2 point 7). Without streaming the whole-burst figure of item 2 replaces it and the criterion cannot be met: the first version then cannot run the TNC with the radio ACK (`docs/tnc-design.md` section 5) | 6.1 ms (PASS) |
| 4 whole receiver | parser: item 1 + item 2 / 0.52 s, also from the four-cores-busy run | <= 2.0 cores | 0.77 core (PASS); 3 cores busy 0.78 |
| 5, 6 kernels | `bench_viterbi`, `bench_fir` (scalar, blocked, NEON) | at or above the limits | Viterbi int16 614.6 k steps/s (PASS); FIR 125 NEON 2.05 MS/s (PASS) |
| A7 throughput assumptions | the kernel rates (FIR MS/s, FFT us, Viterbi steps/s, complex MAC rate float / double) give the real Mflop/s per kernel; the parser prints them | replace the assumptions of section 3 by the measured values and recompute the table; the owner approves a changed limit | FIR NEON 1023, FIR scalar 565, complex FIR scalar 536, PFFFT 1024 814 (NEON 868), cMAC float 549 Mflop/s; Viterbi 33 cycles per state update |
| compile cost | `#compile` lines: native build on the board (time, peak memory), Eigen kernel against plain kernel, cross route | Eigen on 512 MB: if the native compile does not fit, cross-compilation stays the only route (review 2 should-fix) | cross 20 s for all programs, Eigen 6.8 s / 413 MB against 0.83 s / 94 MB; native not run (Eigen missing on the board) |
| flags | `-fcx-limited-range` on / off for `std::complex` multiply, `-ffast-math` and q-register `vmla.f32` in the disassembly, PFFFT against naive FFT | decides the flag and the FFT library in the revised style guide | `-fcx-limited-range` +47 % (float); q-register vmla only with `-ffast-math`; PFFFT 1.7 x naive; PFFFT cross build scalar (needs `-DPFFFT_ENABLE_NEON`) |

Proxy limits: the benchmark replays the work of the Python receiver's stages with plain kernels on synthetic data. It does not implement the
receiver, so its numbers say how fast the A7 is at this much work, not what the C++ receiver will cost; the first translated module re-measures
against this budget.

## 5. Criteria after the board spike (planning update 51, 2026-11-08)
Rows 1 to 3 of section 1 were placeholders of the planning assistant; the first board run (`board-spike-20261108.md`) showed that they were not derived from a requirement. After the discussion of 2026-11-08 (owner: the modem has one receive channel; decoding must not fall behind, not even briefly in a way that costs goodput; the board also runs the link layer; no user applications on the board; one board with one clock, no clock test) the proposed criteria are below. **Proposal of the planning assistant; the owner went ahead on 2026-11-08 and can change any number.** The json and the parser follow this section (task 0061).
| # | criterion | limit | what it replaces |
|---|---|---|---|
| A1 | **load of each core under conforming traffic** (owner, 2026-11-08: must not fall behind; **load definition of 2026-11-21, task 0077 item 2**): the gated idle search plus the **protocol-conformant worst case**, i.e. data burst and its radio ACK in alternation (exchange = burst + 53.25 ms, `docs/tnc-design.md`), for every mode and size down to the smallest allowed data burst, plus a sensitivity line (lost ACK: data burst twice); **load of a core = the CPU time of all threads of the test that run on that core, divided by the wall time of the stream seconds of the case (end of the lead to the end of the tail), one clock, no occupancy window; per core, not summed over cores**; also the **RT load per second** (highest second over the case) of the real-time cores 2 and 3 against 0.95 (the RT throttle) | **per core: target <= 0.70, hard <= 0.90**; RT second < 0.95; resampler and front end included; row 1 (idle chain <= 0.25 of its core) stays a separate criterion (owner decides on a miss) | `a1_bench` per core (task 0077); old sum `a1_sum_old` printed for history only |
| A2 | **hostile or broken traffic** (flood: back-to-back worst-cost bursts, random headers, saturated or NaN input): the modem **does not crash, does not stall and recovers** to normal operation within 1 s after the flood ends; it does **not** have to follow the flood (whole bursts or sample blocks are dropped, counted, flagged with `discontinuity`, `docs/cpp-port/threading-model.md` section 5) | no crash, bounded queue, recovery <= 1 s; the measured worst case (A: 0.756 core, about 0.79 with the resampler) shows that the H3 would even follow it | new |
| B | **both instances at the same time** (receiver proxy and transmitter proxy on two cores, other two cores busy): the receiver instance's load must not grow by more than 10 % against running alone; the sum of RX and TX instances <= 2.0 cores | as stated | row 4 |
| C | **latency tail**: last codeword decoded plus `mdm_tx_build_ack` (8832 samples) after the end of a burst | <= 8 ms measured on the board, leaving >= 6 ms of the 14 ms ACK window for the I/O chain (I2S period, chip filter delays; unknown, `sx1255-interface.md` section 5) | row 3 (50 ms was too loose: the requirement is 14 ms) |
| D1 | **ACK chain** (statistic since 2026-11-13, owner, task 0065 item 3): end of burst to the start of the ACK at the antenna = I2S RX period + **wake-up lateness of the I/O thread at the 99.99 % of a 1 h run under the D2 load** + tail codeword + ACK build + I2S TX queue + chip filter delays. **Tail rule:** the maximum of the hour is reported with the D1 it would give, and the wake-ups above the sender's 5 ms acceptance margin (`tnc-design.md`: ACK lost at 58 ms = 14 + 39 + 5) are counted per hour and converted into a retransmission rate and a goodput cost in both columns; that cost must be stated and negligible. A systematic stall (xruns every minute) is not a tail and must be zero (D2) | <= 14 ms at the 99.99 % (the requirement of `tnc-design.md`); every part measured or marked unknown | replaces the proposed D limits (1 / 3 ms), which were not derived from a requirement |
| D2 | **no I2S xruns** with the chosen period and ring sizes in a long run (loopback or the real SX1255) under the D2 load (cores 0 and 1 saturated): a late ACK costs one retransmission, a lost sample block costs a burst. Since task 0065 also: **the RT load of every core that carries the I/O thread stays below 0.95 in every second** (highest second reported; RT throttling, addendum 4 S7), and the I/O thread never shares a core with a thread whose load can reach 100 % | 0 xruns in 1 h, rings >= 20 ms | new |
| E | rows 5 and 6 (Viterbi rate, channel FIR rate) | unchanged | |
Reading of the first board run against A: ungated idle 0.48 plus the worst burst load 0.69 (250 B, 64-QAM 5/6, 28.3 ksym/s) = 1.17: **fails**; with the gate (projected 0.11-0.14, not measured) and a NEON Viterbi (projected, not measured) about 0.4: would pass. Task 0061 measures both.
**Measured 2026-11-08 (task 0061, `board-spike-20261108.md` addendum; numbers only, limits unchanged):** A 0.756 core (gate B, NEON Viterbi; ungated + scalar 1.23); B 1.018 and 0.381 cores; C 3.55 ms; D with SCHED_FIFO 80: 99.99 % 1912 us, max 4354 us (FAIL against 1 / 3 ms; normal priority: max 50.8 ms); E Viterbi 612.5 k (NEON 2.42 M) steps/s, FIR 2.04 MS/s.

**Measured 2026-11-08 late evening (task 0062, `board-spike-20261108.md` addendum 2; numbers only, limits unchanged):** A1 0.426 core (sensitivity 0.550; NEON fused filter, ACK decode estimated); A2 proxy: backlog bounded at 210 ms, recovery 327 ms after a 1.3 x flood, no stall on NaN / Inf / saturated / denormal input; D1 known parts 9.24 ms (I2S periods 2 x 0.67 + max jitter 4.35 + C 3.55), chip filter delays unknown; D2 not measurable yet. The old A and D rows are superseded in the json.

**Why A is split (owner's question 2026-11-08: can flooding-like traffic appear with more than two stations?).** Every burst occupies airtime, so no traffic can exceed 100 % of the time; the question is which share of the time can be filled with the most expensive bursts. Conforming stations send a data burst and wait for its ACK, so for 250 B 64-QAM 5/6 at 28.3 ksym/s at most 19 / (19 + 53.25) = 26 % of the time carries the expensive burst; more stations do not change that, they only interleave exchanges (listen-before-talk with p-persistent back-off puts gaps between them; retries and the ACK belong to the exchange that won the channel). Broadcast frames (UI) are sent in the base mode, which costs about 0.11 core per second of air, a factor 6 less. What more stations add is **collisions and hidden terminals**: overlapping or garbled bursts are decoded like real ones and fail only at the end, so they cost as much per airtime as normal bursts; this is the reason for the sensitivity line (share doubled). A continuous stream of back-to-back expensive bursts needs a misbehaving or hostile transmitter: that is A2.

**Update 53 (owner, 2026-11-10; numbers pending, limits unchanged):** (1) A1 is computed fully scalar (scalar Viterbi and scalar fused filter) because the first C++ port is scalar-only; the NEON values above stay as the later option. (2) The TX rate adapter (226.4 -> 192 kS/s) is part of the transmit instance in criterion B and its group delay is part of D1, next to the RX adapter. (3) Jitter step 3 runs with `isolcpus=2-3` and the RX and TX threads at SCHED_FIFO together. Task 0063.

**Measured 2026-11-10 (task 0063 items 1a and 3a; limits unchanged):** A1 fully scalar (`cross-scalar` build, no NEON at all) **0.907** (64-QAM 5/6, 28.3 ksym/s, 7936 B; sensitivity 1.08): above the hard limit 0.90. One NEON kernel alone: burst matched filter 0.643, Viterbi 0.765, fused filter 0.882; matched filter and Viterbi 0.535 (`cpp-spike/results/a1-exchange-scalar-20261110.md`). B with the TX adapter (RX on core 3, TX on core 2): RX CPU x1.014 (limit 1.10), TX instance 0.099 core at 100 % occupancy (0.055 without the adapter), sum 0.43 cores (limit 2.0). D1 gains the adapter delays 42 + 35 us and about 1.4 ms of ACK adapter CPU.

**Measured 2026-11-10 (task 0063 items 1b and 2; limits unchanged):** jitter step 3 (`isolcpus=2-3`): receive thread max 339 µs with the transmit thread running. **D2: 0 xruns in 1 h** (twice; wired I2S loopback, H3 master, period 128, ring 20 ms, cores 0 and 1 loaded; ring fill at most 28 %; second hour 691 M frames with 0 bit errors). **D1** with the measured I2S wake-up lateness (5.65 ms max over the two hours, DMA interrupt on CPU0) instead of the timer jitter: known parts 12.2 ms with the NEON kernels (1.8 ms left for the SX1255 filters), about 16.5 ms scalar-only (FAIL). Details: `board-spike-20261108.md` addendum 3, C4.

**Update 54 (owner, 2026-11-12):** NEON is allowed everywhere; the first port uses the NEON matched filter, Viterbi and fused filter, so A1 is the 0.426 row of addendum 3 C1 (target 0.70, sensitivity 0.550). D1 is recomputed in task 0064 item 3d with the lateness measured after the DMA interrupt moved to core 3.


**Measured 2026-11-12 (task 0064 item 3; limits unchanged):** D2 with the DMA interrupt on core 3 and a long-running transmit proxy: 0 xruns, 0 bit errors in 1 h with the receive proxy at SCHED_OTHER on core 3, worst I/O wake-up 9.36 ms; with the receive proxy at SCHED_FIFO 70 on core 3 and busy housekeeping cores: xruns (9-59 per minute), cause open. D1 (NEON) = 6.55 ms + I/O wake-up: 12.2 ms with addendum 3's 5.65 ms (1.8 ms left for the SX1255 filters), 15.9 ms with step 4's 9.36 ms (FAIL), 7.4 ms with idle housekeeping cores. `board-spike-20261108.md` addendum 4 S3/S4.

**Measured 2026-11-13 (owner decision 1 of task 0064; limits unchanged):** DMA interrupt back on CPU0. Receive proxy SCHED_OTHER on core 3: 0 xruns, 0 bit errors in 1 h, worst I/O wake-up **6.67 ms**, so **D1 (NEON) 13.2 ms, 0.8 ms left** for the SX1255 filters. Receive proxy SCHED_FIFO 70 on core 3 with busy housekeeping cores: still about 40 xruns per minute, so the stall does not depend on the interrupt placement (cause by the root trace: RT bandwidth throttling, the RT threads on core 3 reach 950 ms per second; an hour with the receive proxy at 0.42 core still had 101 xruns). `board-spike-20261108.md` addendum 4 S7.

**Update 55 (owner, 2026-11-13):** D1 is judged with the 99.99 % wake-up lateness of a 1 h run under the D2 load; the maximum (5.65 to 9.36 ms in the hours of task 0063 and 0064) is a tail event: the sender accepts an ACK about 5 ms late (`tnc-design.md`), a later one costs one retransmission. A systematic stall (xruns every minute) is not a tail and must be zero. The numbers and the goodput cost of the tail come from task 0065 item 3; the limits do not change.

**Measured 2026-11-13 (task 0065, `board-spike-20261108.md` addendum 5; limits unchanged):** arrangement 8a (I/O thread SCHED_FIFO on core 2 with the TX thread, RX FIFO alone on core 3, DMA interrupt on cores 0-1), cheap I/O thread (only copies): **D2: 0 xruns, 0 bit errors in 1 h**, highest second RT 0.58 (core 2) / 0.61 (core 3); flood on core 3 (A2): the I/O thread did not xrun, the receive proxy recovered in 1.0 s. **D1 at the 99.99 % (0.73 ms): 7.3 ms, 6.7 ms left** for the SX1255 filters; with the hour's maximum (5.27 ms) 11.8 ms, 2.2 ms left. Tail: 4 wake-ups above 5 ms per hour = p 1.5e-6 per ACK, one extra retransmission per 190 h at 1 exchange per second, **goodput cost below 0.001 kbit/s in both columns** (7936 B, 64-QAM 5/6, 103.4 / 110.0 kbit/s).
| D1 (NEON, 6.55 ms known parts) | 99.99 % statistic | maximum (tail event) |
|---|---|---|
| 8a, task 0065 (1 h) | 7.3 ms, 6.7 ms left | 11.8 ms, 2.2 ms left |
| I/O on core 3, RX SCHED_OTHER, task 0064 S7 (1 h) | 7.2 ms, 6.8 ms left | 13.2 ms, 0.8 ms left |
| I/O on core 3, no RX load, task 0063 (2 x 1 h) | 7.0-7.2 ms | 12.2 ms, 1.8 ms left |


**Update 56 (owner, 2026-11-15):** criterion A2's recovery of exactly 1.0 s (addendum 5 U3) is the backlog cap of the test, not a property of the receiver; task 0066 item 5 measures caps of 1 s, 0.5 s and 0.3 s against the largest backlog of conforming traffic and proposes a cap. The limit (recovery within 1 s) does not change.

**Update 57 (owner, 2026-11-15):** the overload backlog cap is 0.5 s (A2: recovery 0.39 s measured, limit 1 s unchanged; above the 303 ms backlog of conforming whole-burst decode).

**Update 65 (owner, 2026-11-21, task 0077 item 2): one load definition.** A1 is judged **per core** with the definition in the row above. The former A1 of tasks 0062-0076 ("idle fraction + decode fraction" of the receiver thread, the idle part over the stream seconds and the decode part over the occupancy window: two denominators) is replaced; it is printed once as `a1_sum_old` for comparison and not used for a verdict. History restated on the new basis where the logs allow it (`analysis/results/a1_board_0076/report.md`, board run B of task 0076, RX thread alone on core 3 with idle chain and decode, pinned, product configuration; the "RX thread CPU / wall" column is the new core-3 load): **core 3: 0.35 - 0.89** (old sum 0.41 - 0.93); the two 1-byte cases 0.86 / 0.89 (old sum 0.91 / 0.93) are **below the hard limit 0.90 under the new definition**, 12 of 17 exchange cases above the target 0.70; the noise-only line 0.26; core 2 (TX build and I/O proxy): 0.07 - 0.18. The 0.426 of task 0062 and the 0.907 of task 0063 were proxy sums on the old basis and are history.

| case (task 0076 run B) | old sum | core 3 (new) | case | old sum | core 3 (new) |
|---|---:|---:|---|---:|---:|
| idle | 0.258 | 0.260 | 0:7936:0 | 0.821 | 0.660 |
| 10:7936:0 | 0.787 | 0.701 | 0:2048:0 | 0.748 | 0.664 |
| 10:2048:0 | 0.858 | 0.792 | 0:512:0 | 0.823 | 0.757 |
| 10:512:0 | 0.882 | 0.832 | 0:1:0 | 0.907 | 0.863 |
| 10:1:0 | 0.934 | 0.892 | 10:max:1 | 0.549 | 0.485 |
| 6:7936:0 | 0.754 | 0.655 | 10:max:2 | 0.409 | 0.354 |
| 6:2048:0 | 0.814 | 0.744 | 10:7936:0r | 0.752 | 0.669 |
| 6:512:0 | 0.835 | 0.785 | 10:512:0r | 0.758 | 0.716 |
| 6:2048:0r | 0.760 | 0.699 | 0:7936:0r | 0.812 | 0.653 |

## 6. Restatement for the Raspberry Pi 4 (task 0080 item 4a; measurements of tasks 0078 and 0079)

Status: the sections above stay as written (H3 / history). The **limits and targets are unchanged** (A1 target 0.70, hard limit 0.90; idle 0.25; RT second 0.95; D1 5 ms margin; D2 0 xruns) and so is the **load definition** of update 65 (CPU time of all threads of the test on a core over the wall time). Only the measured column is new. Board: Raspberry Pi 4 Model B Rev 1.1, 4 x Cortex-A72 at 1500 MHz, `isolcpus=2-3 irqaffinity=0-1`, governor performance, never throttled (`analysis/results/raspi_0078/report.md` Placement; `analysis/results/pi_i2s_loopback_0079/report.md` Placement). Every number below is from the file named in the last column; H3 values are quoted from the same reports.

| item | H3 (history) | Pi 4 | source |
|---|---|---|---|
| Decode time, NEON build, 99 burst cells | reference | **4.65 - 6.37 times faster, median 5.00**; header-only 19.10 -> 4.34 ms | 0078 report, result line 1 and section 1 |
| Decode time 7936 B, rate 0, QPSK 1/2 / 64-QAM 5/6 | 1627.6 / 282.7 ms | 255.6 / 56.9 ms | 0078 report, section 1 |
| Core 2 against core 3 (decode speed) | not measured | 0.995 - 1.005 (median 0.999) | 0078 report, section 1 |
| A1 per core, worker on core 2 (SCHED_OTHER), highest value of all cases | core 3 0.930 (10:1:0, FAIL), core 2 0.680 | **core 3 0.225, core 2 0.118**, all verdicts PASS (target 0.70) | 0078 report, result line 4 and section 3 |
| RT second, highest (limit 0.95) | core 3 1.00, core 2 0.40 | **core 3 0.246, core 2 0.061** | 0078 report, result line 4 |
| Idle line (idle chain in the whole receiver, core 3; limit 0.25) | 0.260 | **0.070** | 0078 report, result line 5 |
| Idle chain bench, 12 inputs x adapters | 0.173 - 0.273 core | 0.049 - 0.074 core | 0078 report, result line 5 |
| Ring backlog max (limit 0.5 s); dropped bursts | 0.521 s | 0.030 s; 0 dropped | 0078 report, result line 4 |
| I/O proxy lateness in A1 (limit 5 ms) | 0.149 ms | max 0.10 ms | 0078 report, section 3 (highest values) |
| Timer jitter, SCHED_FIFO 80, memory load on cores 0-1, RT thread alone on core 3 | 99.99 % 175 us, max 192 us (10 min) | 99.99 % 80 us, max 83.3 us (60 s; core 2: 83 / 86.2 us); idle core 3 max 18.9 us | 0078 report, section 5 (the Pi runs are 60 s, the H3 runs 10 min; the memory loads differ) |
| Memory | 512 MB board; decode instance arena 12.75 MB, probe instance 0.81 MB (`threading-model.md` 2c) | 3795 MB RAM on the test board; same arena (same code) | `docs/raspi-board-procedure.md` board record; 0079 report diagnosis |
| I2S loopback, D2: xruns in 1 h under the product load, 2 x 32-bit slots / 2 x 24-bit slots | 0 (task 0065) | **0 / 0**, 691 M frames each, 0 mismatches | 0079 report, results tables |
| I2S loopback, I/O wake-up lateness over 1 h, resident decode | p99.99 0.73 ms, max 5.27 ms (task 0065) | 32 bit: p99.99 0.29 ms, **max 5.023 ms**, 4 wake-ups > 5 ms; 24 bit: p99.99 0.31 ms, **max 5.041 ms**, 2 wake-ups > 5 ms | 0079 report, results tables |
| DMA interrupt (PCM, 1500 per s per direction) | CPU0 (affinity 0-1) | **core 0** (affinity 0-1, effective 0) | 0079 report, test (5) |

**D1 (owner decision 2026-11-27): accepted by the owner on the Pi (5.023 ms with 32-bit slots / 5.041 ms with 24-bit slots against 5 ms).** Reason: the 20 ms buffer absorbed every event (0 xruns, D2 met) and the goodput effect is 0 kbit/s (`pi_i2s_loopback_0079/report.md`, "For the owner (D1)"). The numbers were measured with the saturating memory load (`jitter --memload`) on cores 0 and 1, which is a worst case; **no re-run with a realistic load** (owner's decision; option (b) of the report is not taken). The limit in the json is not changed: the acceptance is for the measured Pi configuration. Two process-related facts that the numbers rest on: the first hour of the loopback test, with a decode process started every 5 s, gave 10.1 ms and 594 wake-ups above 5 ms; with one resident decode it gave 5.023 ms (`threading-model.md` section 2d).

Goodput: nothing in this restatement lowers goodput (0 kbit/s, as reported in 0078 and 0079). Open points of the 0079 report (hash-pattern lock failure on the Pi, slave mode against the real SX1255) are HAT tests, not budget items.
