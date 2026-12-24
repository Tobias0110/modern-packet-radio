# 0025 Burst search v2 (a change of the rx_v1 definition before the C++ freeze)
Status: **accepted, default switches to v2 (owner, 2026-10-30, planning update 34; conditions of task 0039 met); v1 stays selectable.** Earlier: accepted with conditions, 2026-10-30 (owner)**: top-2 ranking; the default switches from v1 to v2 only after task 0039 has (1) explained the 23 missing headers of the field-day regression (14 on the HackRF run 201823Z) and (2) tested a shorter or progressive ranking window and the latency to the ACK header. Until then `analysis.rx_v1_sync.METHOD = "v1"` (`detect(method="fast")`, `field_check --search fast`, `rx_opcount --search fast`). Proposed 2026-10-30 (task 0036).
Conditions met 2026-10-30 (task 0039, `docs/test-plan.md` section "Task 0039 items 1-3"): (1) the missing headers were an edge-rule difference
(v2 now uses v1's `find_peaks` rule) and a hypothesis decided before the fine stage (now every hypothesis within 0.85 of the best coarse peak
is refined); field days now headers 24 202 against 24 206, payloads 17 193 against 17 185; (2) 18 ms and progressive ranking windows tested:
no gain in header latency (41.0 ms after the burst start for all, set by refine), 18 ms loses detection below threshold, progressive costs
38 % more FFT work, so the 36 ms window stays. Specification and test vectors: `docs/cpp-handoff.md`. **The default is still v1, until the owner decides to switch.**

## Context
Task 0034 measured the Python receiver at 1.0-1.4 s of PC CPU per second of input, 50-90 % of it in the burst search: about 25 power edges/s
on noise, each running the coherent preamble search for all 9 CFO hypotheses (about 224 searches/s, 40-50 M FFT points/s, about 1.5 G real
MAC/s of matched filtering at 226.4 kS/s). A faithful C++ port of this search is probably too expensive for the H3, and the C++ port
follows the Python definition, so the search has to be changed before the freeze. Owner's rules: 226.4 kS/s stays; no loss of sensitivity.

## Decision (proposal)
The burst search of the frame v1 receiver becomes `analysis/rx_v1_search.py` (same output as `rx_v1_sync.detect`; refine, header and
payload stages unchanged), formulated for a continuous stream:
1. One decimation by 4 shared by edges and search (the 81-tap FIR of `resample_poly(., 1, 4)`, 56.6 kS/s, 8 samples per base symbol).
2. Power edges as today but with exact window sums (no cumulative sum) and a local peak rule (r >= 1.15 and the largest r within +-(W-1)).
3. Per edge: CFO hypotheses ranked by the rise of the |RRC|^2-weighted band power, 36 ms after the edge against 18 ms before. The coherent
   search runs for the two best hypotheses and for the band with the most power after the edge (2.4 hypotheses per edge on noise,
   instead of 9). The long window after the edge matters: the Frank preamble is a stepped-frequency sequence, and a 9 ms window that sees
   only part of it ranks the wrong band first in 18 % of the bursts near threshold. The absolute-power band covers a burst that follows
   another one at the same CFO (seen on the HackRF recordings of 2026-10-24, two bursts 21 ms apart). [Task 0056: the 21 ms pair was seen on the 2026-10-24 HackRF recording with replayed buffers, see docs/hackrf-recording-gaps-0054.md; the rule itself is also tested on RTL-SDR data.]
4. Coherent search on the decimated stream: block rotator (phase anchored exactly at the int64 stream position every 1024 samples), matched
   filter at 8 sps evaluated only on the quarter-symbol grid, +-60 symbols, 128 bins over +-Rs/2. The hypothesis with the largest coarse
   peak wins; the fine stage (decimated samples -1, 0, +1, 1024 bins) runs only for its cells (at most 3, >= 0.6 of the best, different timing).
5. Candidate threshold (rho >= 0.3), merging and the ambiguity cells as today.

## Evidence (`docs/test-plan.md`, section "Task 0036"; `analysis/results/search_v2_20261030/`)
* Operation counts on noise (`rx_opcount`): FFT points 39.4 -> 4.09 M/s (9.6x; target 10x just missed), matched-filter MACs 1470 -> 15 M/s
  (97x), coherent searches 224 -> 61/s, total Python CPU 1361 -> 278 ms per s of input (4.9x; target 5x just missed). With bursts the total
  falls less (ladder 808 -> 473 ms/s, Site A 0.64-0.71x) because decoding then dominates (target 5x not met there; decoding is unchanged).
  Worst second of the impulse inputs 47 M -> 6.2 M FFT points.
* Sensitivity (paired, 33 mode/rate pairs, 400 bursts per point, CFO -13..+13 kHz with half the bursts on the cell borders): SNR at 10 %
  PER mean -0.005 dB, worst +0.032 +- 0.017 dB (16-QAM 1/2 at 14.15k), no pair above 2 standard errors (criterion 0.1 dB).
* Estimate errors after refine unchanged (start 0.61 / 0.61 samples std, CFO 0.93 / 0.99 Hz std).
* Base mode QPSK 1/2 at 7.08k: detection at the threshold equal (99.75 %), headers and payloads 0-2 dB below equal within 1-5 of 400
  bursts in both directions; 4-8 dB below the threshold, where no header decodes, the detection probability is 0.5-2.5 points lower
  (shortfall against criterion 3c; top-3 ranking halves it at 25 % more FFT work).
* False candidates: none on noise and on 24 interference cases (v1 neighbours, FM, AFSK, CW, impulses with and without the blanker),
  today up to 0.025/s; none on the Site A recordings either way.
* Back-to-back ladder bursts (20 ms gaps) and overlapping bursts decode as today.
* Field days (25 recordings, 434 windows, final field path): payloads 17191 against 17185 (+6; per run at most -1, criterion 3f met in
  total, not in every run), headers 24183 against 24206 (-23, of which -14 on the HackRF run 201823Z that has no payloads either way; [**Invalid (task 0056):** rests on the HackRF recordings of 2026-10-24 with replayed buffers; see docs/hackrf-recording-gaps-0054.md. The -14 headers on that run are not meaningful.]
  not explained yet), CPU 2.2x lower.

## Consequences
* The C++ port specifies this search (`docs/cpp-handoff.md`, with test vectors) once the owner accepts it; the present search stays the
  Python reference until then.
* Latency of the search grows to about 36 ms after the edge (ranking window); bursts are at least 37 ms long.
* Open: top-2 or top-3 ranking (owner); the detection 4-8 dB below the decode threshold is slightly lower.

## Addendum 2026-10-30 (update 34)
* Default method is v2 (`METHOD = "v2"`); v1 remains an option (`--search fast`) and both sets of test vectors stay in the repository.
* Sample-clock grid proposal of task 0039 item 4 (skip below 1000 symbols, 5-point grid): **not yet the default.** First run it on all real recordings (RTL-SDR, FSU/HackRF runs) and compare the measured `sfo_ppm` distribution with the range of the grid; adopt only if every real recording lies well inside. Until then an option, default off.
* 2026-10-31 (task 0039 item 4 on 32 real recordings, `docs/test-plan.md` section "Task 0039 item 4, real recordings"): the RTL-SDR clock offset against the Lime is +14 to +22 ppm (median of long bursts per recording, with the +30 ppm tuner correction of the recordings), well inside +-60 ppm. The proposal decodes 33 more payloads (mostly short bursts) at half the payload-stage CPU. The HackRF recordings have no payloads, so no value. No real burst is longer than 2211 symbols, so the case where the grid matters most (1-2 kB bursts) is untested. `SFO_GRID = "full"` stays the default until the on-air check with long bursts (RTL-SDR and HackRF receiving).

## Addendum 2026-11-01 (update 39), corrected the same evening (owner, task 0047)
**The 5-point sample-clock grid stays an option; `SFO_GRID = "full"` stays the default.** Update 39 had made the 5-point grid (`SFO_GRID = "proposal"`: +-60 ppm, 5 points, no search below 1000 symbols) the default, on the evidence of the field day 2026-11-01 (8784 of 8786 bursts decoded with both grids, 26 % less window-decode CPU; RTL-SDR offsets +16..+19 ppm). The regression of task 0047 (`analysis/defaults_regression_0047.py`, `analysis/results/defaults_regression_0047/summary.md`; AWGN, paired seeds, 200 bursts per cell, sim box) found its limit, which the field day could not show because every real offset was near +18 ppm:
* **4096 B bursts at +-50 ppm lose 0.6-1.2 dB** at PER 10 % (64-QAM 5/6 +0.91 / +0.61 dB, 16-QAM 3/4 +0.35 / +0.22 dB, QPSK 1/2 @28.3k +0.83 / +0.86 dB, QPSK 1/2 @7.08k +0.87 / +1.20 dB); burst-only goodput near the threshold falls by up to 34 kbit/s (64-QAM 5/6), 15 kbit/s (16-QAM 3/4), 12 kbit/s (QPSK 1/2 @28.3k), 3 kbit/s (@7.08k).
* **At +18 ppm it is fine:** 0.00-0.12 dB at 28.3k (at most -1.1 kbit/s); QPSK 1/2 @7.08k 4096 B +0.28 dB (-0.8 kbit/s). 250 and 1024 B bursts: within about +-0.15 dB at every offset (one cell 0.24 dB), the resolution of the run.
* The loss is the grid's, not the Kaiser pulse's (local check at +50 ppm: Kaiser with the full grid = old; plain with the 5-point grid = new).
The CLAUDE.md design range is +-50 ppm (RTL-SDR without TCXO), so the full grid stays. Options: `field_check --sfo-grid proposal`, `rx_opcount --sfo-grid proposal`, `rx_v1.SFO_GRID = "proposal"`. Open (low priority, sim box, before the C++ spec freeze; ROADMAP): a grid by burst length, or 5 points plus a 2-point refinement around the minimum, and why +50 ppm is worse than +18 ppm at similar residual offsets. The HackRF (TCXO) recording remains wanted. The C++ hand-over (`docs/cpp-handoff.md`, search spec section 11) describes the full grid as the default and the proposal as the option; the test vectors use the full grid.

## Addendum 2026-11-06 (task 0056 item 3): idle gate and fused front end (status: ACCEPTED by the owner 2026-11-06 for the C++ idle receiver; the Python v2 stays the reference and default)
Proposal for the C++ idle receiver: decimate the channel-filtered stream by taking the 125-tap channel filter as the decimating filter (`fused`: search stream = every 4th filtered sample) and run the coherent pre-gate B (`analysis/idle_load_0054.py` `GATES["B"]`, 64 bins, threshold 0.20; fallback gate D, threshold 0.17) in front of the full coarse search of each power edge; the search, the fine stage, the thresholds of rx_v1_search and the air interface are unchanged, v2 without gate remains the reference and the default of the Python receiver.
Evidence: detection loss 0.065 dB (gate B, limit 0.1 dB), full coarse searches 60 per s -> 0.85 per s (`idle-load-0054.md`); field regression of task 0056: 0 of 32 800 payload passes differ on 57 recordings, 81 excerpts identical, 31 interference cases identical (`docs/cpp-port/clock-grid-paired-0056.md` section 4).
Decision: **accepted (owner, 2026-11-06)** for the C++ idle receiver (fused decimating filter plus gate B, gate D as fallback), with the gate switchable so that the spike measures both; the NEON estimate without the gate (33 % of an A7 core) misses the 25 % limit. The Python reference, the test vectors and the air interface do not change; the C++ result must match v2 on the paired comparison (payload passes within 0.05 %, interference set identical).

