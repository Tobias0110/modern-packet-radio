# Idle-load reduction study (task 0054 item 2)

Status: 2026-11-05. PC runs done (small samples). Three numbers wait for the sim-box run (section 7).
Code: `analysis/idle_load_0054.py`, test `tests/test_idle_load_0054.py`, results `analysis/results/idle_load_0054/`.
Nothing in `analysis/rx_v1*.py`, `channel_filter.py` or any receiver default was changed. The variants live only in the study module.

Existing: `docs/cpp-port/performance-budget.md` (idle search 32 % of one A7 core with NEON, 127 % scalar, limit 25 %), ADR 0025 and `analysis/results/search_v2_0039/` (detection and false-candidate studies of search v2), ADR 0023 (channel filter), `analysis/rx_opcount.py` (operation counts), `sim/search_study.py` (signal model and detection definition).
Reused: the signal model, thresholds and detection definition of `sim/search_study.py`; the search functions of `rx_v1_search.py` (called, not copied, except the 40-line `search_edge`, which is copied to add the gate and is checked to give the identical result without a gate); `modem/parallel.py`; the operation conventions of the budget.
New: the cheaper front ends, the gate, the tail extrapolation of the noise false-candidate rate, and this comparison.

## 1. Result in five lines

1. **Where the idle load is.** Of the 327 Mflop/s of the idle receiver, 147 Mflop/s are the 128-point preamble FFTs of the coherent search (4.3 M FFT points/s, 61 searches/s on noise that never lead to a burst), 37 are its matched filter, and 131 are the channel filter plus decimator. The filters are not the main item. The search on noise is.
2. **Cheapest exact change: the decimating channel filter** (`fused`, section 3). The 125 channel-filter taps already stop everything above 25 kHz by 70 dB, so the idle receiver needs the filter output only at every 4th sample, and the 81-tap decimator is not needed. 131 -> 28 Mflop/s. The output differs from today's by -61 dB (rms) and the detection loss is 0.0 dB in 1600 bursts. Not bit-exact, so the owner decides.
3. **Biggest saving: a gate in front of the coherent search** (`gateB`, section 4). Half-symbol grid, 64 bins, search only if the peak rho reaches 0.20 (the search threshold is 0.30). The full search then runs 0.9 times per second instead of 61. Detection loss 0.05 +- 0.02 dB (200 bursts per point; limit 0.1 dB). False candidates cannot rise (the gate only removes searches).
4. **Together:** 327 -> 83 Mflop/s = **8 % of an A7 core with NEON, 33 % scalar** (budget assumptions). Python CPU time per second of input 239 -> 93 ms. The scalar figure still misses the 25 % limit, the NEON figure passes with a wide margin.
5. **Symmetric (folded) taps save 25 % of the flops, not 50 %, and on a NEON core with fused multiply-add probably nothing** (section 2). Worth one kernel in the spike, not a design decision.

## 2. Variants and what they cost

Counts per second of input at 226.4 kS/s, noise only (20 s, seed fixed; `ops.json`). One MAC = 2 flop, FFT = 5 N log2 N, as in the budget. A folded (symmetric) FIR adds the two mirrored samples first: per tap pair 1 add + 1 MAC = 3 flop, against 4 flop for two plain MACs. That is 25 % fewer flops and half the multiplications (the ADR 0023 figure of 126 multiplications per sample). A7 NEON with `vmla` does an add as fast as a multiply-add, so the folded form saves loads and coefficient reads but probably not instructions. The table gives both columns; the spike measures which one is right.

| variant | what changes | exact? | mult/s of front end (plain / folded) | Mflop/s plain | NEON % | scalar % | Mflop/s folded | NEON % | scalar % | Python ms per s |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `base` | today: 125-tap filter at 226.4 kS/s, 81-tap decimator, search v2 | reference | 65.8 M / 33.1 M | 327 | 32.7 | 131 | 285 | 28.5 | 114 | 239 |
| `sym` | the same filters in folded form | yes, 4e-15 relative | 65.8 / 33.1 M | 327 | 32.7 | 131 | 285 | 28.5 | 114 | (numpy loop, see below) |
| `comp` | one polyphase filter (125 x 81 = 205 taps), only every 4th output | yes, 5e-15 | 23.2 / 11.7 M | 242 | 24.2 | 97 | 221 | 22.1 | 88 | 235 |
| `fused` | the 125 channel-filter taps as decimating filter, no 81-tap stage | no, -61 dB rms | 14.2 / 7.1 M | 224 | 22.4 | 90 | 207 | 20.7 | 83 | 225 |
| `gateA` | gate: all hypotheses, 128 bins, thr 0.20 | decisions | as base | 226 | 22.6 | 90 | 191 | 19.1 | 76 | 124 |
| `gateB` | gate: all hypotheses, 64 bins, thr 0.20 | decisions | as base | 186 | 18.6 | 74 | 150 | 15.0 | 60 | 100 |
| `gateC` | gate: best hypothesis only, 64 bins, thr 0.20 | decisions | as base | 160 | 16.0 | 64 | 126 | 12.6 | 50 | 74 |
| `gateD` | like B, thr 0.17 | decisions | as base | 201 | 20.1 | 80 | 164 | 16.4 | 66 | 114 |
| `edge1.20` | power-edge ratio 1.15 -> 1.20 (coarser energy gate) | decisions | as base | 208 | 20.8 | 83 | 172 | 17.2 | 69 | 121 |
| **`fused+gateB`** | decimating filter + gate B | decisions | 14.2 / 7.1 M | **83** | **8.3** | **33** | **73** | **7.3** | **29** | **93** |
| `fused+gateD` | decimating filter + gate D | decisions | 14.2 / 7.1 M | 98 | 9.8 | 39 | 87 | 8.7 | 35 | 107 |

Assumptions of the projection (the budget's, not measured on the board): Cortex-A7 at 1008 MHz, 1000 Mflop/s sustained for NEON float kernels, 250 Mflop/s scalar; blanker 5 and power edges 1 Mflop/s as the budget estimates them (not touched by this study); ranking periodograms counted from the run. Everything in the "NEON %" and "scalar %" columns inherits the uncertainty of those two rates; the spike replaces them.

Stage split of the two ends (Mflop/s, plain form):

| stage | base | fused+gateB |
|---|---:|---:|
| channel filter, 125 taps at 226.4 kS/s | 113.2 | (not needed while idle) |
| decimator 81 taps, 4:1 | 18.3 | - |
| decimating channel filter, 125 taps, 4:1 | - | 28.3 |
| blanker detector and band power (budget estimate) | 5.0 | 5.0 |
| power edges (budget estimate) | 1.0 | 1.0 |
| ranking periodograms, 2 x 2048 points per edge | 5.6 | 5.6 |
| coarse and fine search FFTs | 147.1 | 2.2 |
| matched filter of the search | 36.9 | 0.5 |
| gate: matched filter (367 outputs x 129 taps per hypothesis) | - | 11.6 |
| gate: 64-point FFTs (241 per hypothesis per edge) | - | 28.4 |
| **total** | **327** | **83** |

Notes on the table:
* **Python time** is a weak guide. The folded numpy loop (`sym`, 259 ms per s for the front end alone) is slower than scipy's FFT convolution because numpy makes a temporary per tap pair; that says nothing about C++. The polyphase `upfirdn` forms (`comp`, `fused`) are timed as plain code. The search part is what the gates reduce (220 -> 80 ms).
* **Counts of the search** (per second of noise): 25.1 power edges, 61.5 coarse searches, 4.31 M FFT points (base); `gateB`: 25.1 gate evaluations, 0.31 passes, 0.85 coarse searches.
* **Polyphase decimation (item 2 of the task).** The decimator of search v2 is already polyphase (`upfirdn`, only every 4th output; the 9.17 MMAC of the budget). What the study adds is to fold the channel filter into the same polyphase stage (`comp` exact, `fused` cheaper). The rate conversion 250 -> 226.4 kS/s is outside the receiver module (`docs/cpp-handoff.md`, to_baseband); as a polyphase resampler it costs about 22 taps per output sample = 10 MMAC/s = 20 Mflop/s (my estimate: the Kaiser filter of `resample_poly` with 12 501 taps divided by the up-factor 566), not changed by anything here.
* **Where the full-rate filtered stream goes.** The header and payload stages still need the filtered stream at 226.4 kS/s. In the idle receiver it is computed only for a burst that has been found, from a ring buffer of raw (blanked) samples: about 50 ms = 11 000 complex samples = 90 kB (complex float). Cost then 113 Mflop/s of burst air time (plain). At 100 % channel occupancy the idle path (28 Mflop/s) plus the burst filter (113) is 141 Mflop/s against 131 today: +10 Mflop/s, about 1 % of an A7 core with NEON. Below 90 % occupancy it is cheaper than today.

## 3. Equivalence of the filter variants

`part equal`, 5 s of white noise and one burst at 3 dB (`equal.json`).

| variant | largest difference to the receiver's z, relative to rms | candidates |
|---|---:|---|
| `sym` (folded, both filters) | 4.7e-15 | identical (n0, CFO, rho to 1e-16) |
| `comp`, `comp_sym` | 4.8e-15, 5.8e-15 | identical |
| `fused`, `fused_sym` | 3.1e-3 (rms -61.2 dB) | same cells; rho differs by 2e-5, CFO identical |

Why `fused` differs: the 81-tap decimator has a slight slope between 17 and 25 kHz, where the channel filter has its transition band. The wanted signal (flat to +-17 kHz) is untouched. On the 33-pair ladder at the threshold SNR the first cell is the same for all 660 bursts, except that in at least one burst of 660 at -2 dB the CFO cell is one 6.9 Hz bin away (5.5 Hz); `refine()` corrects this (its CFO error is 0.9 Hz rms, ADR 0025).
`fused` changes the decimated stream by about 1e-3. The search test vectors (`sim/vectors`, `docs/cpp-handoff.md`) would have to be regenerated if the owner adopts it. `sym` and `comp` leave them valid within the tolerance.

## 4. The gate (a cheaper first detector)

Idea: the search on noise is expensive and never finds anything. Before the 481-position, 128-bin coarse maps of the 2.4 hypotheses, run the same kind of coarse map on a thinned grid and look only at its peak rho.
* Grid: every 4th decimated sample (half a symbol), positions +-60 symbols (241 instead of 481).
* Bins: 64 (the preamble length, no zero padding) or 128.
* Hypotheses: those the full search would use (top 2 by band-power rise plus the band with the most power), or only the best.
* Rule: if the peak rho is below the gate threshold, the edge gets no further work; otherwise the full search of ADR 0025 runs unchanged.

Noise peak rho of the gate (about 7 300 edges): median 0.13-0.15, 99.9 % at 0.23-0.24 (depending on the gate). A true burst at the search threshold has rho 0.3. The thresholds 0.17 / 0.20 were chosen from these noise values and from my estimate of the half-symbol timing loss (a quarter symbol of timing error should cost about 1.8 dB of rho on the thinned grid, so 0.30 becomes about 0.2 in the worst case; the Pd runs are the test of it).

Because the full search runs unchanged after the gate, **the candidates of a gated variant are a subset of the baseline's**: same edges, same search, fewer calls. The false-candidate rate cannot rise. Only detections can be lost.

Other first detectors tried and dropped:
* **Raising the power-edge ratio** (`edge1.20`): 1.32 +- 0.08 dB detection loss, 2.6 x fewer edges, still 208 Mflop/s. The energy gate is already at its limit: the edge test at 1.15 is what finds the weakest bursts.
* **Gate on the ranking score** (band-power rise of the best hypothesis, free): noise edges give 1.11 / 1.21 / 1.33 / 1.45 (10 / 50 / 90 / 99 %), bursts 6 / 4 / 2 dB below threshold give 10 % points of 1.26 / 1.35 / 1.26. The two overlap too much for a gate that loses at most 0.1 dB. Not carried further (study code: `rank_thr` key of a gate, off).

## 5. Detection (Pd) and false alarms (Pfa)

### Detection, base mode QPSK 1/2 at 7.08 ksym/s, SNR in 34 kHz = threshold (-3.39 dB) + delta

200 bursts per point and variant, paired (same burst, same noise), CFO from -13 to +13 kHz half of them on the cell borders (as `sim/search_study.py`), channel filter on. The preamble is the same for all modes, so this is the case that limits detection (`pd_200.json`).

Pd per delta (dB) and the burst count that the variant lost against `base` (it never won one except `fused` once):

| variant | -7 | -6 | -5 | -4 | -3 | -2 | -1 | 0 | detection loss (dB) |
|---|---|---|---|---|---|---|---|---|---:|
| `base` | 0.300 | 0.590 | 0.765 | 0.875 | 0.955 | 0.990 | 1.000 | 1.000 | 0 |
| `fused` | same | same | same | same | same | same | same | same | 0.00 +- 0.00 |
| `gateA` | same | same | same | same | same | same | same | same | 0.00 +- 0.00 |
| `gateB` | 0.285 (-3) | 0.575 (-3) | 0.760 (-1) | 0.870 (-1) | same | same | same | same | **0.05 +- 0.02** |
| `gateD` | same | same | 0.760 (-1) | same | same | same | same | same | 0.006 +- 0.006 |
| `gateC` | 0.225 (-15) | 0.485 (-21) | 0.720 (-9) | 0.845 (-6) | same | 0.98 (-2) | same | same | **0.33 +- 0.04 (fails)** |
| `edge1.20` | 0.180 (-24) | 0.385 (-41) | 0.465 (-60) | 0.700 (-35) | 0.770 (-37) | 0.925 (-13) | 0.97 (-6) | 1.000 | **1.32 +- 0.08 (fails)** |
| `fused+gateB` | as `gateB` | | | | | | | | 0.05 +- 0.02 |

The loss in dB is the sum of the Pd differences over the transition points (Pd 0.05 to 0.995) divided by the slope of the base curve (0.133 per dB), with the standard error of the paired differences. The loss is zero from -3 dB below the threshold up; at the decode threshold itself (delta 0, where headers decode) no variant lost a burst.
The 200-burst error bars are too wide to say "0.05" more precisely than "between 0.0 and 0.1". The sim-box run (section 7) uses 4000 bursts per point.

### The 11-mode ladder (33 mode/rate pairs) at the SNR of each pair's 10 % PER threshold

20 bursts per pair = 660 bursts per variant and delta (`ladder_+0.0_20.json`, `ladder_-2.0_20.json`).

| variant | detected at threshold | detected at threshold - 2 dB | extra candidates | largest n0 / CFO difference to `base` |
|---|---:|---:|---:|---|
| all except `edge1.20` | 660 / 660 | 660 / 660 | 0 | 0 samples, 0 Hz (`fused`: 5.5 Hz once at -2 dB) |
| `edge1.20` | 660 / 660 | 658 / 660 | 0 | 4 samples, 6.9 Hz |

At the threshold of every mode the preamble is found by every variant (the preamble SNR is high enough for all modes except the base mode at the lowest rate, which is the case of the table above). The ladder therefore only shows that the gate and the shorter filter do not disturb the estimates.

### False candidates on noise

Baseline: **1 false candidate in 600 s** of white noise through the receiver's path (30 chunks of 20 s, `noise.json`; a candidate is rho >= 0.3 after the fine stage). A short check before the run (not saved) found 2 in 220 s. The earlier studies found none in 360 s per case (`search_v2_0039/false.json`; with about 0.001 per s that is expected in 70 % of such runs). That is far too few events for a statement at 1e5 s, so the rate is extrapolated from the tail of the measured peak distribution:
* The final rho of every noise edge is recorded (14 700 edges). For independent cells it would follow `P(rho >= t) = N (1-t)^63` (64-symbol preamble). The measured tail between rho 0.17 and 0.26 is fitted as `ln P = a + b u`, `u = -63 ln(1-t)` (slope b = -0.88 instead of -1), and evaluated at 0.3.
* Result: **4.0e-5 per edge, 0.00098 false candidates per second = one per 1 000 s** (`tail.json`; fit error not stated, a factor of 2 either way is possible). The observed 1 in 600 s fits. `fused` gives the same (4.0e-5).
* **Equivalent noise time:** 600 s measured directly, plus the model extrapolation; 1e5 s would be about 100 false candidates for `base`. **The direct count at 1e5 s is part of the sim-box run (section 7)**, and gives the false-candidate rates of all gated variants as counts.
* Gated variants on the same 600 s: `gateA`, `gateB`, `gateD`, `fused+gateB` 1 (the same event), `gateC` 0. By construction none can exceed `base`. The gate lets 0.31 edges per second through on noise (`gateB`), 0.58 (`gateA`), 2.6 (`gateD`), against 61 coarse searches per second today.
* Cost of a false candidate: about 10 ms of post-detect work each (ADR 0025), at 0.001 per s that is 0.001 % of a core, negligible.

## 6. Recommendation

**For the spec freeze (owner decisions marked):**
1. **Take `fused+gateB` as the idle pipeline**, with `gateD` (threshold 0.17) as the fallback if the 4000-burst run shows a gate-B loss above 0.1 dB. Idle load estimate 83 Mflop/s (8 % NEON, 33 % scalar) against 327 (33 % / 131 %). **Owner decision needed:** the gate adds a stage to the search definition (ADR 0025 addendum), and `fused` changes the decimated stream by 1e-3 (test vectors of the search must be regenerated). Neither changes the air interface or the sample rate.
2. If the owner wants no change of the definition at all: `comp` (exact, 242 Mflop/s = 24 % NEON) plus nothing else does not reach the limit with margin; the gate is what solves the problem.
3. **Goodput:** no timer, cap or protocol field changes, and the detection loss matters only for bursts 4 to 7 dB below the decode threshold of the base mode, where no header decodes anyway (Pd 0.875 -> 0.870 at -4 dB). One real effect on the exchange time, **not measured**: for a real burst the gate runs before the full search, 1.6 Mflop per edge = 1.6 ms of A7 time with NEON (6.4 ms scalar), and the full search then repeats part of that work. So the detection result comes up to 1.6 ms (NEON) to 6.4 ms (scalar) later than without the gate, on top of the 36 ms ranking window. Whether this moves the ACK turnaround depends on the processing model of the final hardware; as an upper bound it is 6.4 ms per burst, about 1 kbit/s at 2 kB bursts if it all falls into the exchange time (my estimate from the 64-QAM 5/6 case of the goodput table, not a measurement). The owner decides.
4. Do not use `gateC` (loss 0.33 dB), `edge1.20` and higher ratios (1.3 dB), or the ranking score as a gate.

**Kernels the spike should measure (`bench_fir`, `bench_fft`, `idle_second` proxy):**

| kernel | size | why |
|---|---|---|
| complex data, real taps FIR, decimate by 4, plain and folded (symmetric) | 125 taps, 56.6 k outputs/s | the winner's front end; shows whether folding helps on NEON (section 2) |
| same, 226.4 kS/s output rate | 125 taps | the burst-time filter and today's baseline |
| complex FFT, batches | **64 points** (241 per hypothesis per edge, about 15 000 per s), 128 points (481 per search, the unchanged full search) | gate and full search |
| real-tap FIR on complex data on a half-symbol grid | 129 taps, 367 outputs per hypothesis per edge | gate matched filter |
| `idle_second` of the proxy | replace the work set by the gated pipeline: 226.4 k samples through the 125-tap decimating filter, 25 edges with 2.4 gate evaluations each (367 MF outputs of 129 taps and 241 FFTs of 64 points each), 0.85 full searches | what the budget row 1 should measure after the decision |

Not tested, noted for later: a smaller gate matched filter on a 28.3 kS/s stream (about 5 Mflop/s more saving); restricting the gate bins to the hypothesis band (breaks the half-bin loss budget); pruned FFT for the 64 zeros of the 128-point maps (about 14 % of the full-search FFT cost, irrelevant after the gate).

### Int16 / fixed-point estimate (not implemented)

`int16.json`: the 125 taps in Q15 keep the 69.6 dB stopband (spec 69.5 dB; Q14 65.4 dB, Q12 55.1 dB) and 0.006 dB ripple. A Q15 filter with int32 accumulators and int16 output gives an output 63.8 dB below the signal (white noise at -26 dBFS), the same for 8-bit, 12-bit and 16-bit input. The modes need 25 dB at most, so the filter itself is no accuracy problem; blocking by a strong neighbour is not tested here. The speed is an estimate: on an A7 the 16-bit widening multiply-add (`vmlal.s16`) handles 4 products per instruction on a d register, float `vmla.f32` handles 2, and the data takes half the memory bandwidth. I expect 1.5 to 2 times for the filter kernels, so the 21-28 Mflop/s of the front end would shrink to about 12-18 Mflop-equivalent: **a saving of 10 Mflop/s out of 83 (1 % NEON)**. Not worth a fixed-point implementation for the filter. A 64-point int16 FFT for the gate (28 Mflop/s plus the matched filter 12) is the only place where it could pay off, at the price of scaling and overflow handling; decide after the float NEON figure.

## 7. What waits for the sim-box (not run on the PC)

The sim-box is busy; these commands are ready, each resumes by itself (`noise`, `pd`) and writes to `analysis/results/idle_load_0054` (keep the big `noise2_*` chunk folder out of git; commit `noise.json`, `tail.json`, `pd_*.json` and the `ladder_*.json` files).

| what | command | expected run time on 54 cores |
|---|---|---|
| detection loss with 20 x the bursts (4000 per point, 9 variants incl. `fused+gateD`), paired | `python3 -m analysis.idle_load_0054 --part pd --bursts 4000 --variants base,fused,gateA,gateB,gateC,gateD,edge1.20,fused+gateB,fused+gateD --jobs 54 --out analysis/results/idle_load_0054` | 32 000 bursts x about 0.4 s CPU = 13 000 CPU s: **about 5 to 10 minutes** |
| ladder, 200 bursts per pair, at threshold and at -2 dB | `for d in 0 -2; do python3 -m analysis.idle_load_0054 --part ladder --bursts 200 --delta $d --jobs 54 --out analysis/results/idle_load_0054; done` | 13 200 bursts: **about 3 minutes** |
| false candidates on 1e5 s of noise, counts per variant | `python3 -m analysis.idle_load_0054 --part noise --chunks 5000 --seconds 20 --variants base,fused,gateB,gateD,fused+gateB --jobs 54 --out analysis/results/idle_load_0054 && python3 -m analysis.idle_load_0054 --part tail --out analysis/results/idle_load_0054` | 75 000 CPU s: **about 25 to 35 minutes** |

What these fill in: the detection loss of `gateB` / `gateD` / `fused+gateD` to about +-0.005 dB (the 0.1 dB criterion of the task is decided there: gate B passes if the loss stays below 0.1 dB), and the measured false-candidate counts (about 100 events for `base`) instead of the extrapolation. If the noise run is started with fewer chunks it still gives a valid partial result (every chunk is written when done).

## 8. Limits of this study

* Operation counts are modelled on the budget's conventions (flop per stage), not measured on the A7. The 8 % and 33 % figures move with the 1000 / 250 Mflop/s assumptions, and with the real cost of 64-point FFTs on NEON, which the spike measures first.
* The Pd runs use the signal model of `sim/search_study.py` (white noise, no impulsive interference, no strong neighbour). The gate was not run against the 24 interference cases of ADR 0025 (v1 neighbours, FM, CW, impulses); it only removes searches, so it cannot add false candidates, but it could lose a burst that sits next to a strong interferer. That test belongs to the sim-box run if the owner wants the gate: `sim/search_study.py` (`false_one`, `FALSE_SET`) builds those inputs; they are not connected to this module yet.
* The field regression (25 recordings, payload counts) was not repeated for the gate or for `fused`. Required before adoption, as for search v2.
* The blanker and the power-edge detector are unchanged and counted with the budget's estimates.
* The false-candidate extrapolation depends on the tail fit (slope -0.88); the direct count at 1e5 s replaces it.

## Sim-box results (2026-11-05; `pd_4000.json`, `ladder_*_200.json`, `noise.json`, `tail.json`)
These replace the PC-scale numbers above where they differ.

| variant | detection loss dB (4000 bursts per point, base mode, -7..0 dB) | ladder at threshold / -2 dB (6600 bursts each) | false candidates in 1e5 s of noise | full coarse searches per s |
|---|---|---|---|---|
| base | 0 (reference) | 6600 / 6598 | 119 (0.0012 per s) | 60.0 |
| fused | 0.002 +- 0.001 | 6600 / 6598 | 120 | 60.0 |
| gateA | 0.000 | 6600 / 6598 | - | - |
| gateB | 0.064 +- 0.004 | 6600 / 6598 | 105 | 0.85 |
| gateD (thr 0.17) | 0.006 +- 0.001 | 6600 / 6598 | 116 | 6.6 |
| fused+gateB | 0.065 +- 0.005 | 6600 / 6598 | 106 | 0.85 |
| gateC | 0.32 (fails) | - | - | - |
| edge1.20 | 1.21 (fails) | - | - | - |

All gated variants detect exactly the bursts the baseline detects on the 33-pair ladder (no burst lost, n0 within 4 samples and CFO within one
bin for `fused`, corrected by `refine()`), stay within the 0.1 dB limit (gateB 0.064 dB, gateD 0.006 dB) and give no more false candidates than
the baseline. The recommendation stands: **fused + gateB**, with gateD as the fallback if the 0.064 dB is too close to the limit (gateD runs the
full search 6.6 times per second instead of 0.85: the op count of section 4 for gateD applies). Still open before adoption: the 24 interference
cases and the field regression with the gate, and the owner's decision on the ADR 0025 addendum.

## Regression of the gated search (task 0056 item 3, 2026-11-06)
The open point of sections 7 and 8 is closed in `docs/cpp-port/clock-grid-paired-0056.md` section 4 (paired tool `analysis/paired_compare_0056.py`, sim-box, 57 recordings, 81 excerpts, the 31 interference cases of `sim/search_study.py`):
* **Payload passes: 0 discordant of 32 800** for `fused`, `fused+gateB` and `fused+gateD` against the current search (the control estimator, an equally good clock estimate, changes 5 of 32 800).
* Detected bursts 44 730 (base) / 44 731 (fused, fused+gateD) / 44 722 (fused+gateB: 9 header-less candidate records dropped, one extra candidate of fused); header passes 42 726 / 42 725 (one burst at -2 dB SNR in an invalid HackRF recording).
* Excerpts: 212 / 199 / 158 (bursts / headers / payloads) identical for every variant; noise excerpts (3.5 s): 0 candidates.
* Interference set (620 chunks of 20 s): 6 false candidates and 414 detected bursts for every variant; no burst lost next to an interferer; no false candidate added.
Result: the regression asked for before adoption passes for `fused+gateB` and `fused+gateD` (both). The remaining decision is the owner's, on the board numbers (ADR 0025 addendum, proposed).
