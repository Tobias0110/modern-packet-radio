# Clock grid: paired comparison (task 0056 item 2) and idle-gate regression (item 3)

**Owner decision 2026-11-06 (task 0057 item 2): `full` is the C++ specification; "rec" is a Python option (`--clock-grid rec`) and a possible later optimisation only, not part of the port.** Equivalence criterion: payload passes within 0.05 %, burst counts within 0.1 %.

Tool: `analysis/paired_compare_0056.py` (tests `tests/test_paired_compare_0056.py`); results `analysis/results/paired_compare_0056/` (per-burst file `bursts_field.csv.gz`, 4 MB, not in git: `python3 -m analysis.paired_compare_0056 --part field`) and `analysis/results/clock_grid_0056/` (sweeps). Run on the sim-box (2026-11-05, 54 cores: field 21 min, scan 5 min, sweeps 2 x 20 min).
**`full` stays the default; nothing in the receiver, the search or the air interface was changed.** The variants are patched in per task inside the worker.

Data: the 57 field recordings (field path of `analysis.field_check`: blanker + channel filter, as task 0054; this includes the HackRF recordings of 2026-10-24, which are invalid for absolute statements, `docs/hackrf-recording-gaps-0054.md`, but are fine for a paired comparison: they hold no payload passes) with 44 730 detected bursts, 42 726 header passes, 32 800 payload passes (full); and the 81 excerpts (206 bursts, 158 payload passes). The counts reproduce task 0054 (32 797 rec against 32 800 full).

## 1. Paired comparison: rec, control, full (57 recordings)

The control is the full grid shifted by +7.5 ppm: an equally good, different estimator. Pairing by start sample (tolerance 200 samples); a burst seen by one variant only counts as failed in the other. Sign test: exact two-sided (McNemar).

| A vs B | detected | payload ok A / B | A ok, B fail | B ok, A fail | discordant | % of detected | % of payload passes | p (sign) |
|---|---|---|---|---|---|---|---|---|
| rec vs full | 44 730 | 32 797 / 32 800 | 3 | 6 | 9 | 0.020 | 0.027 | 0.51 |
| **control vs full** | 44 730 | 32 797 / 32 800 | 1 | 4 | **5** | 0.011 | 0.015 | 0.38 |
| rec vs control | 44 730 | 32 797 / 32 797 | 4 | 4 | 8 | 0.018 | 0.024 | 1.0 |

Header passes: identical in all three (42 726; 0 discordant). Excerpts: rec and control agree with full on every burst (0 discordant of 206).
**Noise floor:** an equally good estimator changes 5 of 32 800 payload passes (0.015 %); the 0.1 % equivalence criterion of the decision sheet is 6.5 times that floor; rec (0.027 %) is inside it. This is the measured basis for the number that goes to Matthias.

### Discordant bursts rec / full (item 2a), with the offset scan (item 2b)

All 9 are 254 B bursts (long-burst cases: none; none below 7.6 dB burst SNR except one at -1.95 dB). "Estimate" = sample-clock estimate of the payload stage (ppm). Scan: payload CRC with the full-grid estimate plus -10 ... +10 ppm (`+` pass); `analysis/results/paired_compare_0056/scan.md`.

| recording @ start sample | mode, rate | SNR dB | passed in | est. rec / full | bit errors (failed one) | pass region of the scan (of 21 offsets) |
|---|---|---|---|---|---|---|
| 20261025T134800Z @ 34857412 | 64-QAM 2/3 28.3k | 13.7 | rec | 75.0 / 90.0 | 17 | -10 .. -9 (2): marginal, at the scan edge |
| 20261025T144135Z @ 1734114 | 16-QAM 3/4 14.15k | 12.1 | rec | -14.7 / 46.3 | 7 | -10 .. -8 (3): marginal; control also picks -14.6 and passes |
| 20261101T145906Z @ 27909922 | 16-QAM 5/6 14.15k | 7.6 | rec | 75.0 / 90.0 | 5 | none |
| 20261024T200930Z @ 9299410 | 16-QAM 3/4 28.3k | 9.4 | full | 75.0 / 90.0 | 6 | all 21: wide |
| 20261026T085842Z @ 3457326 | 64-QAM 2/3 28.3k | 15.7 | full | 12.95 / 13.02 | 16 | +0 .. +10 (11): rec sits 0.07 ppm below the region's edge |
| 20261026T085842Z @ 25500207 | 64-QAM 3/4 28.3k | 14.4 | full | -75 / -90 | 6 | -10 .. +6 (17) |
| 20261026T092111Z @ 4617562 | 64-QAM 3/4 28.3k | 15.8 | full | 75.0 / 90.0 | 13 | all 21: wide |
| 20261026T100524Z @ 20393642 | QPSK 2/3 14.15k | -2.0 | full | 75.0 / 90.0 | 19 | -9 .. 0 (10): marginal |
| 20261101T150330Z @ 39510453 | QPSK 2/3 28.3k | 5.1 | full | 75.0 / 90.0 | 11 | -9 .. +10 (20) |

Reading: 7 of the 9 bursts have an estimate on the search edge (rec +-75, full +-90 ppm), far outside the real offset of the RTL-SDR (+14 .. +22 ppm): the leave-one-out cost curve of these bursts is flat or has its minimum at the edge, so the estimate is not a measurement of the clock but of noise. For the `full ok / rec fail` bursts the full estimate (+-90) lies in a pass region of 10 to 21 of 21 offsets (wide for four bursts, narrower for 20393642) that rec's edge value (+-75) misses; the `rec ok / full fail` bursts have narrow pass regions (0 to 3 of 21 offsets) that the rec point happens to hit. Both directions are the same effect (a coin flip on a degenerate estimate); the one non-edge case (3457326, 0.07 ppm) shows how thin the margin is. None of the 9 is a systematic loss of rec. The 5 control discordances (`analysis/results/paired_compare_0056/tables_field.md`) are of the same kind (estimates 82.5 / 97.5 ppm).

## 2. Sweeps (item 2d, resumed on the sim-box, reduced cells)

`analysis/clock_grid_0054.py --sfos ...` (new option; the cells of the task-0054 driver restricted to the given offsets); 100 frames per point (task 0054: 300). AWGN: 11 modes x 5 sizes (the cells where rec differs from full) x offsets -90, -50, 0, +50, +90 ppm: 198 cells with both 10 % points. Fading (ray5 / ray13 / rice5 / rice13, QPSK 1/2, 16-QAM 3/4, 64-QAM 5/6, 1024 and 4096 B, offsets 0, +-50 ppm): 36 cells with both points.

| set | cells | max loss dB | mean loss dB | cells over 0.1 dB |
|---|---|---|---|---|
| AWGN, offsets within +-50 ppm (design range) | 126 | **0.06** | 0.000 | 0 |
| AWGN, with +-90 ppm | 198 | 2.54 (64-QAM 2/3 4096 B +90) | 0.094 | 32 (all at +-90, mostly 2048 / 4096 B) |
| fading | 36 | 1.36 (Rayleigh 5 Hz QPSK 1/2 1024 B +50 ppm) | 0.019 | 2 |

The AWGN loss beyond +-60 ppm is the search range of rec (+-75 against +-90 for full); within the CLAUDE.md design range (+-50 ppm) rec is within 0.06 dB. Fading: the one large cell is surrounded by cells of -0.47 and -0.26 dB (same channel, other offsets): with 100 frames per point in Rayleigh fading the 10 % crossing has an uncertainty of about 0.5 dB, so the cell is not resolved; the fading criterion is **inconclusive**, not passed (300 frames per point as in task 0054 would be needed; about 3 times the run time).
CPU (grid search, ms per burst on the box; a box core is about half a PC core): 256 B (532 .. 2263 symbols) 27 -> 15 .. 35 -> 19; 1024 B 34 -> 18 .. 70 -> 39; 2048 B 42 -> 23 .. 123 -> 67; whole receive 1024 B 125-285 -> 108-253 ms, i.e. 12 to 18 ms saved per burst on the box (about 10 ms of 77 ms on the PC as in the task text: 12 %). No saving from 20 000 symbols (rec runs the full grid).

## 3. Verdict (rule of the task)

| criterion | result | met |
|---|---|---|
| (1) discordance(rec, full) not larger than discordance(control, full) | 9 against 5 (0.027 % against 0.015 % of payload passes) | **no** by the letter; the two are not distinguishable (rec against control 4 / 4) |
| (2) net difference not significant (sign test) | p = 0.51 (3 against 6) | yes |
| (3) sweeps at most 0.1 dB | AWGN within +-50 ppm 0.06 dB (yes), at +-90 ppm up to 2.5 dB (no); fading inconclusive at 100 frames | partly |

**Verdict: `rec` is not adopted; `full` stays the default.** CPU saving of rec: 12-18 ms of 125-285 ms per burst (about 10 %), nothing above 20 000 symbols. The decision is the owner's; the numbers: if the design range is +-50 ppm only (as in CLAUDE.md) and the owner accepts the 0.1 % equivalence criterion instead of "not larger than the control", rec would pass (1) at 0.027 % and (3) within +-50 ppm for AWGN; fading would need the 300-frame run first (about 1 h on the box).

## 4. Idle gate and fused filter against the current search (item 3)

Variants (`fused` = every 4th sample of the channel-filtered signal as the search stream, `gateB` / `gateD` = the coherent pre-gate of `analysis/idle_load_0054.py`, thresholds 0.20 / 0.17), the gate in front of the search of every power edge, everything else unchanged; paired with the same code and samples as above.

| | full (reference) | fused | fused+gateB | fused+gateD |
|---|---|---|---|---|
| 57 recordings: detected bursts | 44 730 | 44 731 | 44 722 | 44 731 |
| header passes | 42 726 | 42 725 | 42 725 | 42 725 |
| payload passes | 32 800 | 32 800 | 32 800 | 32 800 |
| payload discordant bursts against full | - | 0 | 0 | 0 |
| 81 excerpts (against `fullcf` = channel filter + full search): bursts / header / payload | 212 / 199 / 158 | 212 / 199 / 158 | 212 / 199 / 158 | 212 / 199 / 158 |
| noise excerpts (7, 3.5 s): candidates | 0 | 0 | 0 | 0 |
| interference set (31 cases x 20 chunks x 20 s, plus one burst at 0 dB SNR34 per chunk): false candidates / detected bursts / extra candidates with burst | 6 / 414 / 6 | 6 / 414 / 6 | 6 / 414 / 6 | 6 / 414 / 6 |

* No payload pass is lost or gained by any variant (0 of 32 800); the header counts differ by one burst (a header lost in the HackRF recording 20261024T201823Z, burst at -2 dB, payload failed in both) and the detected-burst counts by one (fused finds one extra candidate, HackRF 20261024T201228Z).
* `gateB` removes 9 records of full that have no valid header (4 in the HackRF recording 20261024T201228Z, 2 in rtlsdr 20261025T140231Z, 3 in 20261025T150221Z): false candidates, 0.02 % of the detected bursts; `gateD` removes none.
* Interference set (the 31 cases of `sim/search_study.py` `FALSE_SET`: neighbour v1 channels, FM, AFSK, CW, impulse trains with and without the blanker): the six variants agree case by case: 6 false candidates in 620 chunks (12 400 s), the same 6 for every variant; the wanted burst is found in 414 of 620 chunks by every variant (the others are masked by the interferer, also in the reference). The gate does not lose a burst next to an interferer in this set.
* The false-candidate counts on 1e5 s of white noise are those of `idle-load-0054.md` ("Sim-box results"): base 119, fused 120, gateB 105, gateD 116.
* Limit of the evidence: 3.5 s of noise excerpts say little about false candidates; the paired recordings contain about 2 h of real band noise and interference with the 44 730 detections above. The streaming (idle) receiver itself (ring buffer, on-demand full-rate stream) is not simulated here: the front end `fused` is the same samples as the channel-filtered stream at every 4th index.
