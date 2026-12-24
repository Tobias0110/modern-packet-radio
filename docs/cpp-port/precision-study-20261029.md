# Precision study and operation counts for the C++ port (task 0034, 2026-10-29/30)

Python only, no default changed. Inputs for the review of the colleague's guide (`review-20261029.md`), ADR 0017 and the board spike (task 0035).

**Short answer**
* **float32 is enough for the whole receiver, with one exception.** The derotation phase must not be computed in float32 from the stream index. A per-block rotator anchored in double (a handful of double operations per 1024 samples) is enough.
* **float32 throughout + block rotator + 8-bit quantised Viterbi (int16 path metrics):**
  * mean loss 0.000 dB, worst 0.018 ± 0.010 dB over the 33 mode/rate pairs;
  * 99.6 % of the decoded results are bit-identical to today's receiver.
  * Without the quantised Viterbi, 26 399 of 26 400 test bursts decode identically.
* **The guide's double list (section 8.1) is mostly not needed.**
  * Confirmed: the stream-index phase, and cumulative power sums over the whole input. Both are avoided by formulation (block rotator, window sums), not by double arithmetic.
  * Refuted for this receiver: equalizer training, phase fits, `refine`, and segment-relative positions.
* **Real-time load:** the Python receiver needs about 1.0-1.4 s of PC CPU per second of input. 50-90 % of it is the burst search (coherent preamble search with its FFTs, matched filter, derotation), not the equalizer or the Viterbi. The search runs even on noise alone, and noise is the most expensive input.

## 1 Operation counts per second of input (item 1)

**Tool and setup:**
* Tool: `analysis/rx_opcount.py`. It wraps the stage functions at run time; the receiver code is unchanged and the decoded result is identical with and without the wrappers.
* Results: `analysis/results/rx_opcount_20261029/` (`table.md` has all rows and inputs, `results.json` has matrix sizes and the cProfile tops).
* Path: the field path of `field_check` (impulse blanker, 125-tap channel filter, in-channel retry), in 10 s windows with 1 s overlap. Rates are per processed second; the overlap does not bias them, and the 1 s bins count each second once.
* Timing: process CPU time on the PC (3 workers in parallel, other work running), so it is indicative and not a clean single-core figure.

**Inputs:**
* **noise:** 60 s of white noise.
* **idle1:** Site A 2026-10-26 085433, engine idling, a ladder transmission is present.
* **rpm2300:** 090921.
* **idle_noise:** 093104, no transmission.
* **ladder:** synthetic 180 s ladder at SNR 15 dB in 34 kHz (the Site A operating point is 14.3-15.4 dB), CFO +3.2 kHz, 250-byte bursts, 3 rates. 1242 bursts were found, 1139 payloads OK.
* idle2 and idle3 are in `table.md` and lie within about 10 % of idle1.

| per second of input | noise | idle1 | rpm2300 | idle_noise | ladder |
|---|---:|---:|---:|---:|---:|
| Python CPU, ms (PC) | 1331 | 1016 | 994 | 1403 | 771 |
| blanker events | 0 | 0.7 | 2.7 | 4.0 | 0 |
| power edges | 24.9 | 15.5 | 14.7 | 26.6 | 14.3 |
| coherent searches (CFO hypotheses tried) | 224 | 78 | 72 | 239 | 77 |
| coherent-search FFTs (481 x 256 coarse, 17 x 1024 fine) | 898 | 312 | 286 | 956 | 306 |
| coherent-search FFT points (rows x nfft) | 39.4 M | 13.7 M | 12.5 M | 41.9 M | 13.4 M |
| matched-filter output samples (129-513 taps) | 1.43 M | 0.77 M | 0.73 M | 1.53 M | 0.76 M |
| candidates = header attempts = sample-clock grids | 0 | 6.9 | 6.8 | 0 | 6.9 |
| `train()` calls (n x p up to 220 x 9; 13 retrains per sample-clock grid) | 0 | 338 | 332 | 0 | 338 |
| codewords: header / payload / in-channel retry | 0 | 6.9 / 6.8 / 0.03 | 6.8 / 6.8 / 0.03 | 0 | 6.9 / 6.8 / 0.02 |
| Viterbi trellis steps (header + payload + retry) | 0 | 15.2 k | 15.0 k | 0 | 15.2 k |
| fixed per-sample load: blanker detector, channel filter, power edges | 226 kS each | same | same | same | same |

**Share of the Python time** (exclusive, % of the path):

| stage | noise | idle1 | rpm2300 | idle_noise | ladder |
|---|---:|---:|---:|---:|---:|
| coherent search (correlation arithmetic) | 49 | 21 | 20 | 48 | 27 |
| its FFTs | 30 | 14 | 13 | 30 | 17 |
| matched filter | 10 | 7 | 7 | 11 | 8.5 |
| derotation | 5.4 | 3.8 | 3.7 | 5.7 | 4.8 |
| equalizer `train` / regressors | - | 8.3 / 2.8 | 8.4 / 2.8 | - | 10.5 / 3.5 |
| pilot tracking | - | 7.8 | 7.9 | - | 9.7 |
| Viterbi | - | 5.3 | 5.3 | - | 6.8 |
| blanker + channel filter + power edges | 4.3 | 3.8 | 3.8 | 2.7 | 6.2 |
| resampling 250 to 226.4 kS/s (RTL-SDR recordings) | 0.7 | 3.2 | 3.3 | 2.3 | 0.9 |
| remainder of `receive` | 0 | 19.5 | 20.8 | 0 | 0.4 |

**Worst second, impulse case** (Site A idle / 2300 rpm, 1 s bins, mean / p99 / max):
* power edges: 15 / 35 / 36;
* coherent searches: 79 / 261 / 268;
* coherent-search FFTs: 315 / 1050 / 1072, i.e. 47 M points;
* candidates and header attempts: 7 / 13 / 14.

The 2026-10-26 recordings contain the ladder transmission, so the about 7 candidates/s come from the bursts, not from the impulses: no impulse produced a candidate that passed the coherent threshold.

**Decode time per payload burst** (ladder, PC):

| rate | payload equalisation | its share of the batched decode | total |
|---|---:|---:|---:|
| 28.3 k | 27 ms | 7.5 ms | 35 ms |
| 14.15 k | 27 ms | 7.8 ms | 35 ms |
| 7.08 k | 29 ms | 8.1 ms | 37 ms |

* The sample-clock grid (13 equalizer retrains) is about 125 of the 190-200 ms per second of input that the payload equalisation costs.
* Search, header, blanker, filter and resampling add about 79 ms per burst. Bursts of 250 bytes have about 1000 payload symbols at every rate, hence the flat times.

**What this means for task 0035:**
* The sizing driver is the **idle search**: edges on noise run all 9 CFO hypotheses, about 36 FFTs and 1.6 M FFT points per edge. That is about 40-50 M complex FFT points per second (about 1.7-1.8 Gflop/s estimated) plus about 1.5 G real MAC/s of matched filtering.
* The decoding itself (equalizer, tracking, Viterbi at about 15 k trellis steps/s for 7 bursts/s) is small next to the search.
* Algorithmic levers (not decided, no default changed):
  * a higher edge threshold, or a cheaper first stage before the 9-hypothesis search;
  * a decimated search: the matched filter of every hypothesis is computed at 226.4 kS/s over the whole search span (±60 symbols), but the search reads it only every quarter symbol (8 samples), and the preamble is only 8.5 kHz wide.

  These belong in the board numbers and the C++ architecture discussion, after task 0035 has measured the H3.

**Not counted:** file reading, the comparison decodes of `field_check` (baseline and blanker-only paths), JSON/CSV output. FLOP and MAC figures are estimates from the sizes.

## 2 float32 study (item 2)

**Switch:**
* `modem/precision.py`, study only. The default leaves the receiver bit-exact: same hash of all receiver outputs before and after; full suite 537 passed, 1 skipped.
* Stages: `mf`, `pos`, `edges`, `sync`, `eq`, `track`, `demap`, `viterbi`. Each stage computes in float32/complex64 and converts back to float64 at its boundary, so one stage can be tested alone.
* A leak counter checks that every float32 stage really returned single precision. It stayed 0.
* CFO phase variants:
  * per-sample float32 phase from the stream index `n + offset`;
  * block rotator: phase anchored in double every 1024 samples, recursive complex64 rotation inside the block.
* Integer Viterbi of item 3 through a decoder hook.
* Tests: `tests/test_precision.py`.

**Simulation:**
* Script: `sim/precision_study.py`. Sim box, 54 jobs, 3.5 h.
* Setup: AWGN, one 250-byte burst in 0.25 s with random CFO ±1-5 kHz. All 11 modes x 3 rates at the real 10 % threshold (`analysis/results/real_threshold_20261028`) −1 / −0.5 / 0 / +0.5 / +1 dB, 400 bursts per point.
* **Every burst is decoded by all 18 variants (paired).** The SNR at 10 % PER comes from a logistic fit, and its difference to float64 has a paired bootstrap standard error (`sim/acs_sim.own_loss`).
* Bit identity is counted on the cells at threshold and +1 dB: 33 x 2 x 400 = 26 400 bursts (the task asked for 3000). A burst counts as identical when the header fields, payload bits and codeword CRC flags all match float64.
* Results: `analysis/results/precision_20261029/` (`results.json`; `long.json` for the long-stream checks).

| variant | ΔSNR at 10 % PER vs float64: mean / worst (pair, ± se) | pairs > 2 se | bit-identical (26 400) | verdict |
|---|---|---:|---:|---|
| `mf` matched filters (taps stored float32, FFT convolution) | 0.000 / 0.000 | 0 | 100 % | float32 OK |
| `pos` fractional sample positions (relative to the segment) | 0.000 / +0.002 (16-QAM 2/3 28.3 k, ±0.002) | 0 | 100 % | float32 OK |
| `edges` power edges, cumulative sums (0.25 s input) | 0.000 / 0.000 | 0 | 100 % | OK here; see long stream below |
| `sync` coherent search, `refine` (parabola, unwrap, polyfit) | 0.000 / 0.000 | 0 | 100 % | float32 OK |
| `eq` Lagrange, regressors, ridge LS (normal equations, inverse, eigenvalues, PRESS), apply | 0.000 / 0.000 | 0 | 100 % | float32 OK |
| `track` pilot ramp FFT, local regression, interpolation, static-gain grid (2001 points) | 0.000 / 0.000 | 0 | 100 % | float32 OK |
| `demap` soft demapper | 0.000 / 0.000 | 0 | 100 % | float32 OK |
| `viterbi` float32 path metrics | 0.000 / 0.000 | 0 | 100 % | float32 OK |
| CFO phase float32, stream index < 0.25 s | 0.000 / +0.001 | 0 | 100 % | OK only for small indices |
| CFO phase float32, index offset 10^6 (4.4 s) | −0.001 / +0.006 | 0 | 99.91 % | marginal (16 lost, 7 won) |
| **CFO phase float32, index offset 10^8 (7.4 min)** | **+2.63 / +5.91 (64-QAM 5/6 14.15 k)** | **33** | **44 %** | **needs double** |
| CFO block rotator (double anchor / 1024 samples), offset 10^8 | 0.000 / +0.001 | 0 | 100 % | float32 OK |
| **all stages float32 + block rotator** | **0.000 / +0.002** | 0 | **26 399 of 26 400** | **float32 OK** |
| all float32 + rotator + 8-bit Viterbi | 0.000 / +0.018 (16-QAM 1/2 7.08 k, ±0.010) | 1 (+0.008 ± 0.004) | 99.59 % | OK |

* **The CFO phase at offset 10^8 is the one real failure.** Losses grow with the constellation: QPSK +0.9 to +2.1 dB, 16-QAM +1.7 to +3.0 dB, 64-QAM +3.8 to +5.9 dB.
* **Mechanism:** at index 10^8 a float32 holds the index only to 8 samples, and the phase (about 10^7 rad at 5 kHz) only to 0.5 rad. The measured phase error is 0.43 rad rms (`long.json`: at 5 kHz, 10^6 gives 0.0045 rad, 10^7 gives 0.036 rad and 10^8 gives 0.43 rad rms). The rotator stays at 1.6 µrad at 10^8 and 10^9.

**Long-stream checks** (`--part long`, 60 s of noise with 29 bursts):
* **Power edges with a float32 cumulative sum over the whole 60 s** (850 k decimated samples):
  * 105 of 909 edges disappear and 121 new ones appear, 13 of the changes near bursts;
  * every burst keeps its edge.
* **The same detector with float32 window sums** (a running sum over the 8 ms window, no growing accumulator, as a streaming detector would do it) gives **all 909 edges identical** to float64.
* So "needs double" holds only for the formulation `cumsum` over the whole input, not for the arithmetic.
* **Channel filter (125 taps) and the blanker's side-band FIR in complex64:** output error −134 dB relative to the signal. float32 OK.

**The guide's section 8.1 as hypotheses:**

| guide: double for | result |
|---|---|
| phase of `derotate` / `to_baseband` | **confirmed** for a phase computed from the stream index (fails beyond about 10^6 samples). The guide's own alternative, a block rotator re-anchored in double, works: double only for the anchor (one per block), float32 for the rest |
| fractional sample positions | **not needed** while positions are relative to the processed segment (as in `rx_v1`). Bursts in the test: up to about 30 k samples. A 2 kB QPSK 1/2 burst at 7.08 k spans about 500 k samples, where the float32 step is 0.03 samples = 0.001 symbol (not simulated, expected harmless). Absolute stream positions need double or integer + fraction |
| ridge LS training (normal equations, solve, residuals, hat diagonal, PRESS) | **refuted**: complex64 gives identical decisions. The ridge term keeps the 1-9 tap systems well conditioned |
| cumulative power sums | **confirmed for a whole-input cumsum**; window sums in float32 are exact enough. Use a running window sum, not a cumsum |
| `refine`, `track`/`track_global` phase fits, polyfit, parabolic interpolation, 2001-point ramp grid | **refuted**: float32 OK |
| `pilot_noise`, `_sinr`, `db()` | not tested: left in double (a few operations per burst, no cost reason to change) |
| tables at construction (RRC, resampler taps) | consistent with the study: computed in double, stored float32 |

## 3 Quantised Viterbi (item 3)

* **Reference:** `sim/viterbi_int.py`, the bit-exact model for a later C++ comparison. Tests: `tests/test_viterbi_int.py`.
* **LLR quantisation:** `quantise` rounds half to even and saturates at ±(2^(b−1)−1). The per-codeword adaptive scale maps the mean |LLR| of the non-zero (non-punctured) entries to a fraction `target` of full scale: one division per codeword.
* **Trellis:** branch metrics ±a±b (twice the float metric), path metrics normalised by subtracting the per-step maximum and saturated at int16. Same tie rule (`c1 > c0`) and tables as `modem.fec.viterbi`.
* **Codeword-level study** (`sim/viterbi_int_study.py`, AWGN, 400 paired codewords x 4 SNR points per mode, 2000 information bits, `analysis/results/viterbi_int_20261029/`):

| variant | loss at 10 % CER: mean / max | min. identical words |
|---|---|---:|
| 8 bit, adaptive 0.5 (**recommended**) | 0.009 / 0.028 dB | 97.9 % |
| 8 bit, adaptive 0.25 / 0.75 | 0.005 / 0.033 and 0.012 / 0.045 dB | 95.8 / 96.1 % |
| 8 bit, fixed (full scale at LLR 16 / 32) | 0.008 / 0.031 and 0.008 / 0.029 dB | 98.6 / 98.0 % |
| 6 bit, adaptive 0.75 | 0.028 / 0.047 dB | 94.5 % |
| 6 bit, adaptive 0.5 / 0.25 | 0.035 / 0.092 and 0.128 / 0.414 dB | 91.3 / 77.7 % |
| 6 bit, fixed (16 / 32) | 0.006 / 0.046 and 0.057 / 0.127 dB | 95.1 / 89.3 % |

The fit noise is about ±0.03 dB.

* **Path metrics:** no saturation in any variant. The largest spread was 2032 for 8-bit LLRs (bound about 6 x 2 x 254 ≈ 3000), so 12-bit metrics would also fit, and int16 has a factor of about 10 of margin. Branch metrics are at most 254, so int16 SIMD lanes work.
* **In the full receiver** (section 2 setup, 33 pairs, 400 bursts x 5 points, header and payload decoded by the integer decoder):

| decoder | ΔSNR at 10 % PER: mean / worst | pairs > 2 se | bit-identical (26 400) |
|---|---|---:|---:|
| 8 bit adaptive 0.5, int16 metrics | 0.000 / +0.018 ± 0.010 dB | 0 | 99.59 % (45 lost, 41 won) |
| 6 bit adaptive 0.75, int16 metrics | +0.016 / +0.067 ± 0.025 dB (64-QAM 5/6 7.08 k) | 5 (+0.025 to +0.067 dB) | 98.59 % (176 lost, 116 won) |

* **Recommendation:** 8-bit LLRs with a per-codeword scale and int16 path metrics, as proposed in ADR 0017. The loss cannot be measured. 6 bits costs a measurable but small 0.02-0.07 dB on 16/64-QAM.
* **Not tested:** behaviour at very high SNR (saturation was checked only near the operating points, where none occurred).

## What was not tested
* **Channel conditions:** AWGN and static channel only. No Doppler or fading, no sample-clock offset in the signal (the sample-clock search ran, on a signal without offset), no impulses or blanker erasures in the precision runs, 250-byte bursts only.
* **Doppler and long bursts:** the pilot tracker under Doppler and long bursts (2 kB, up to 500 k samples) are the places where float32 phase and position resolution matter most. They are expected to be harmless from the margins above (pos: 0.002 dB at 30 k samples), but this was not simulated.
* **Where the study stayed in double:** the multiplication of the signal by the derotation phasor (only the phase was float32), `np.interp` (its float32 inputs and outputs were rounded), the glue between stages (header-gain ratio, noise-variance scaling, SINR metrics), and the resampler 250 → 226.4 kS/s of the RTL-SDR path.
* **The convolution form:** the matched and channel filters were float32 FFT convolutions. A direct-form float32 FIR accumulates differently; the expected error is similar (about −130 dB), but it was not checked.
* **The board:** NumPy float32 is not ARM NEON float32. Rounding and fused multiply-add differ, but the margins (no decision changed in 26 399 of 26 400 bursts) leave room for that. Task 0035 measures speed, not accuracy; the C++ code will be compared against the Python reference with `modem.precision` vectors when it exists.
