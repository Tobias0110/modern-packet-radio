Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Items 1-3 of task 0046: run map, Kaiser pulse on air, thresholds (analysis only; nothing transmitted)

Files (all in `analysis/results/field_20261101/`, names `items123_*`): `items123_runs.md` / `.csv` / `.json` (item 1), `items123_persnr/` (per-burst SNR lists), `items123_split_*` and `items123_kaiser_*` (item 2), `items123_thr_*`, `items123_thresholds.*`, `items123_goodput.*` (item 3). Code: `analysis/items123_runs.py`, `items123_persnr.py`, `items123_kaiser.py`, `items123_thresholds.py`, `items123_goodput.py` (no existing module changed). No recording is committed.

## Headline
1. **Item 1:** every card label (rows 31-55) equals the log's nominal power; the Site B -10/-15/-20/-25 dBm are four separate TX runs with constant power (gain 50/44/40/34), not the `--power-schedule`. The six Site A ladder recordings are six pieces of ONE TX run (13:37:47, no restart). Table: `items123_runs.md`.
2. **Item 2 (Kaiser):** no own-PER difference is measurable. Site A (23-25 dB): 0 failures in 3648 default and 3771 Kaiser bursts (upper 95 % bound 0.1 % each, pooled), so Site A carries no information about a difference. Site B (13 / 8 / 0 / -2 dB): difference Kaiser minus default **-0.4 dB [-1.6, +0.4]** (95 %, bootstrap over 18 ladder cycles). The ADR criterion (0.1 dB) cannot be shown on air with 9 cycles per shaping. Input: the penalty is below about 1.5 dB with certainty and probably below 0.5 dB; the simulation says 0.01-0.07 dB. Decision options in the Kaiser section.
3. **Item 3 (thresholds):** after one correction (see the warning below) the pooled old + new data give **mean delta against the real thresholds +0.1 dB (30 of 33 groups within 1 dB), against the abstraction -1.9 dB**; the real thresholds hold. The rate controller's design thresholds (ADR 0014) lie **1.0-1.7 dB (mean 1.35 dB) above the field 10 % point**; lowering them by 1.0-1.3 dB changes the static goodput by +0.5 kbit/s (+4 %) on average at 254 B, up to +1.5 kbit/s (+28 %) at single switching points, with PER at the chosen mode at most 0.5 %. The OLLA margin (start 1 dB, floor -2 dB) absorbs this offset in a long run, which is why task 0032 found the candidate neutral. **Recommendation: no change of the defaults needed; if the owner wants one, `lower_db` = 1.0.**
4. **Warning (new finding): the per-burst SNR estimate of the Site B -20 dBm run (line 54) is about 7 dB too high.** The recording says 7.5 dB, but QPSK 1/2 @ 28.3 k (needs about 2.6 dB, passes 40/40 at 7.2-11 dB in the -15 dBm run) fails 40/40 at 7.5-8.6 dB in this run, and the decoder's own header SINR (6.7 dB, against 15.0 dB in the -15 dBm run and 5.4 dB at -25 dBm) puts the SNR at about -0.5 dB. Burst power drops only 2 dB from -15 to -20 dBm (-103.7 -> -105.7 dBm) and 4.9 dB from -20 to -25 (-110.6), the noise estimate of that run is 1.7 dB lower than in the neighbours. Cause unknown (not analysed further: an interferer present in the bursts but not in the noise estimate, or the TX at gain 40 radiating spurious power into the band). It is another reason not to use nominal power or the power-based SNR blindly. The pooled analysis below uses SNR = header SINR - 7.3 dB for this run (7.3 dB = offset of the three consistent low-SNR runs 7.2, 7.2, 7.7 dB; the table also gives the result without the correction).
5. `field_check` stores no per-burst SNR (bursts.csv has no `snr_db`), so `threshold_check` silently uses the run median for field_check lists. I re-decoded the 18 field_check recordings with the same receiver path (blanker, channel filter, search v2, 10 s windows) and wrote `snr_db` and the overload flag (`items123_persnr.py`). The re-decode gives identical bursts and payload results (checked on line 53: 1260 of 1260 equal).

## Where it ran
| step | where | jobs | time |
|---|---|---|---|
| re-decode of 18 recordings (6.2 GB of cf32, one run, `sim-start items123 ... --jobs 54`, started 16:44:01Z after the job of items 4-5 had finished) | sim-box | 54 | **3 min 02 s** (7-13 s per recording) |
| the same on this PC, one recording (line 53, 4 cores) | PC | 4 | 41 s per recording, about 12 min for all: above the 10 min limit, so the box |
| threshold_check (3 variants), split-by-shaping, run map, goodput | PC | 1 | 1-3 s each |
| Kaiser stratified fit with cycle bootstrap (200 resamples), twice | PC | 1 | 99 s each |

## Item 1: run map
Table in `items123_runs.md` (25 rows, TX run list, label check). Points: the TX log is in the repo copy (587 lines, 2026-11-01 from line 317). All 25 recordings map to TX runs by time and burst counter (no clock offset). Differences between labels and log: none for the power; wording of the card: Site B runs have no `--power-dbm` in the note (inferred; the log has no argv); the Site A recordings "no1-no6" are NOT separate TX runs. Nominal power per row is only the label; the real received level differs by +12 dB from the earlier days (item 0), and between the Site B -15 and -20 dBm runs the received power fell by only 2 dB (see warning 4).

## Item 2: ADR 0024 Kaiser pulse on air
Command (as in `docs/field-day-plan.md`): `python3 -m analysis.threshold_check LABEL=<dir> ... --split-by-shaping logs/onair.jsonl --out DIR`; outputs `items123_split_site_a.txt` (+ `/split_by_shaping.json`), `items123_split_site_b.txt`. 135 ladder cycles in the log, every burst assigned (0 unassigned). Cycle = 330 bursts (33 modes x 10), 48.3 s, alternating default / kaiser6 (6 s window option), cycle 0 default.

**Site A** (lines 40-45, six recordings, SNR 23.1-25.0 dB): 33 groups (mode x rate); n default 100-120 (two groups under 100 on the Kaiser side: 16-QAM 5/6 and 64-QAM 2/3 at 7.08 k, 95 and 94 bursts: too small), n Kaiser 94-120; **0 payload failures in 3648 default and 3771 Kaiser bursts, in every group**; Wilson upper bounds 3.1-3.9 % per group. 64-QAM 5/6 at 28.3 k, the mode with the highest threshold (real 10 % point 18.4 dB SNR34), passes 120/120 in both. So at this SNR the Kaiser pulse costs nothing visible, but at 5-7 dB above the highest threshold nothing could be seen either way.

**Site B** (lines 52-55, SNR about 13.4 / 7.8 / -0.5 (corrected) / -2.2 dB): the four runs are pooled in the table, so the PER per group mixes SNRs (the mix is the same for both shapings within about 10 % of the burst counts); every group has under 100 bursts per shaping (60-80), so every group is **too small** by the tool's rule (the four runs together would give about 80 per group at best). PER per mode and rate, default vs kaiser6, 95 % Wilson intervals, difference in percentage points (Newcombe), ML shift difference in dB:

```
mode        rate     n def  n kai       PER def % [95 %]    PER kaiser % [95 %]         diff pp [95 %]        shift diff dB
QPSK 1/2    28.3k       80     80      45.0 [34.6, 55.9]      50.0 [39.3, 60.7]     +5.0 [-10.3,+19.9]  +1.18 [-2.01,+3.70]  too small
QPSK 2/3    28.3k       78     80      47.4 [36.7, 58.4]      50.0 [39.3, 60.7]     +2.6 [-12.7,+17.7]  +1.68 [-1.42,+4.03]  too small
QPSK 3/4    28.3k       80     80      47.5 [36.9, 58.3]      50.0 [39.3, 60.7]     +2.5 [-12.7,+17.5]  +0.40 [-1.87,+2.59]  too small
QPSK 5/6    28.3k       80     79      50.0 [39.3, 60.7]      50.6 [39.8, 61.4]     +0.6 [-14.6,+15.8]  -0.05 [-2.98,+2.43]  too small
16-QAM 1/2  28.3k       80     69      52.5 [41.7, 63.1]      62.3 [50.5, 72.8]     +9.8 [ -6.0,+24.9]  -2.30 [-5.02,+0.40]  too small
16-QAM 2/3  28.3k       80     70      73.8 [63.2, 82.1]      84.3 [74.0, 91.0]    +10.5 [ -2.7,+23.1]  +2.75 [+1.16,+3.98]  too small
16-QAM 3/4  28.3k       80     70      76.2 [65.9, 84.2]      85.7 [75.7, 92.1]     +9.5 [ -3.4,+21.6]  +0.10 [-1.16,+1.77]  too small
16-QAM 5/6  28.3k       70     70      71.4 [59.9, 80.7]      85.7 [75.7, 92.1]    +14.3 [ +0.6,+27.4]  +1.30 [-0.67,+3.27]  too small
64-QAM 2/3  28.3k       70     69      88.6 [79.0, 94.1]      92.8 [84.1, 96.9]     +4.2 [ -6.1,+14.6]  -0.70 [-1.48,+0.01]  too small
64-QAM 3/4  28.3k       70     70      98.6 [92.3, 99.7]     100.0 [94.8,100.0]     +1.4 [ -3.9, +7.7]                    -  too small
64-QAM 5/6  28.3k       70     70     100.0 [94.8,100.0]     100.0 [94.8,100.0]     +0.0 [ -5.2, +5.2]                    -  too small
QPSK 1/2    14.15k      70     70      27.1 [18.1, 38.5]      28.6 [19.3, 40.1]     +1.4 [-13.3,+16.0]  +0.30 [-0.30,+0.83]  too small
QPSK 2/3    14.15k      67     69      40.3 [29.4, 52.3]      52.2 [40.6, 63.5]    +11.9 [ -4.8,+27.6]  -1.90 [-5.37,+2.09]  too small
QPSK 3/4    14.15k      60     70      33.3 [22.7, 45.9]      57.1 [45.5, 68.1]    +23.8 [ +6.6,+39.0]  +1.38 [-3.20,+5.71]  too small
QPSK 5/6    14.15k      60     70      33.3 [22.7, 45.9]      54.3 [42.7, 65.4]    +21.0 [ +3.8,+36.3]  -0.83 [-3.29,+2.55]  too small
16-QAM 1/2  14.15k      60     78      33.3 [22.7, 45.9]      47.4 [36.7, 58.4]    +14.1 [ -2.4,+29.3]  +0.60 [-2.11,+4.46]  too small
16-QAM 2/3  14.15k      60     80      35.0 [24.2, 47.6]      51.2 [40.5, 61.9]    +16.2 [ -0.3,+31.4]  +0.25 [-1.07,+1.61]  too small
16-QAM 3/4  14.15k      66     80      47.0 [35.4, 58.8]      50.0 [39.3, 60.7]     +3.0 [-13.0,+18.8]  -1.85 [-3.61,-0.24]  too small
16-QAM 5/6  14.15k      70     80      64.3 [52.6, 74.5]      68.8 [57.9, 77.8]     +4.5 [-10.4,+19.3]  +1.00 [+0.36,+1.57]  too small
64-QAM 2/3  14.15k      70     80      71.4 [59.9, 80.7]      75.0 [64.5, 83.2]     +3.6 [-10.4,+17.7]  +0.75 [-1.38,+2.95]  too small
64-QAM 3/4  14.15k      70     80      80.0 [69.2, 87.7]      77.5 [67.2, 85.3]     -2.5 [-15.3,+10.8]  +0.35 [-1.03,+1.22]  too small
64-QAM 5/6  14.15k      70     80      97.1 [90.2, 99.2]      87.5 [78.5, 93.1]     -9.6 [-18.9, -0.7]  +2.35 [-0.41,+2.99]  too small
QPSK 1/2    7.08k       73     80       0.0 [ 0.0,  5.0]       0.0 [ 0.0,  4.6]     +0.0 [ -5.0, +4.6]                    -  too small
QPSK 2/3    7.08k       72     80       4.2 [ 1.4, 11.5]       2.5 [ 0.7,  8.7]     -1.7 [ -9.3, +5.1]  -0.50 [-1.35,+0.53]  too small
QPSK 3/4    7.08k       70     80      20.0 [12.3, 30.8]      18.8 [11.7, 28.7]     -1.3 [-14.2,+11.3]  -0.85 [-1.42,-0.22]  too small
QPSK 5/6    7.08k       69     80      43.5 [32.4, 55.2]      30.0 [21.1, 40.8]    -13.5 [-28.2, +1.9]  -2.35 [-2.81,-1.77]  too small
16-QAM 1/2  7.08k       70     80      55.7 [44.1, 66.8]      38.8 [28.8, 49.7]    -17.0 [-31.8, -1.0]  -0.35 [-4.67,+1.01]  too small
16-QAM 2/3  7.08k       70     80      57.1 [45.5, 68.1]      42.5 [32.3, 53.4]    -14.6 [-29.6, +1.3]  -1.35 [-3.74,+1.51]  too small
16-QAM 3/4  7.08k       70     80      57.1 [45.5, 68.1]      48.8 [38.1, 59.5]     -8.4 [-23.6, +7.5]  -0.53 [-3.18,+2.68]  too small
16-QAM 5/6  7.08k       77     80      51.9 [41.0, 62.7]      50.0 [39.3, 60.7]     -1.9 [-17.2,+13.4]  +1.23 [-2.04,+4.68]  too small
64-QAM 2/3  7.08k       80     80      67.5 [56.6, 76.8]      67.5 [56.6, 76.8]     +0.0 [-14.3,+14.3]  -4.05 [-4.62,-3.45]  too small
64-QAM 3/4  7.08k       80     80      75.0 [64.5, 83.2]      75.0 [64.5, 83.2]     +0.0 [-13.3,+13.3]  -1.70 [-3.19,-0.13]  too small
64-QAM 5/6  7.08k       79     80      74.7 [64.1, 83.0]      75.0 [64.5, 83.2]     +0.3 [-13.0,+13.7]  -1.45 [-3.13,+0.25]  too small
```
Per-group differences are +-10-20 points with overlapping intervals and both signs (14.15 k QPSK 3/4 and 5/6: Kaiser worse by 21-24 points, 7.08 k QPSK 5/6 and 16-QAM 1/2: Kaiser better by 13-17 points), the pattern of noise, not of a systematic effect. A more powerful test pools all groups and removes the run-to-run SNR error: one threshold shift per run (nuisance) and one Kaiser-minus-default offset k common to the groups; bursts with an expected PER of 0.3-99.7 % at the real thresholds only; 95 % interval of k from a bootstrap over ladder cycles (blocks of 330 bursts; the profile interval treating bursts as independent is much narrower and not credible):

| subset | bursts | cycles | Kaiser - default, dB | bootstrap 95 % | burst-independent 95 % |
|---|---|---|---|---|---|
| all four Site B runs | 879 | 18 | **-0.4** | **[-1.6, +0.4]** | [-0.5, -0.3] |
| 28.3 k | 217 | 12 | +0.4 | [-1.0, +4.0] | [-0.1, +0.8] |
| 14.15 k | 300 | 14 | +0.1 | [-0.6, +1.0] | [-0.1, +0.4] |
| 7.08 k | 362 | 15 | -1.3 | [-2.8, -0.3] | [-1.5, -1.0] |
| QPSK | 295 | 10 | -0.7 | [-2.5, +0.2] | [-0.9, -0.5] |
| 16-QAM | 339 | 11 | +0.6 | [-4.0, +1.5] | [+0.4, +0.9] |
| 64-QAM | 245 | 7 | -0.9 | [-4.0, +0.6] | [-1.2, -0.5] |
(-4.0 = edge of the search range; the data are consistent with every value there). Per run (difference of the run-wise ML shifts): -10 dBm +0.1, -15 dBm +0.35, -20 dBm (corrected) -0.5, -25 dBm -0.35 dB; the sign changes between runs. Only 7.08 k stands out (Kaiser better by 1.3 dB, bootstrap interval excludes 0); six subsets were tested, so one in six excluding 0 at 95 % is not surprising, and there is no mechanism that makes the pulse help the own link; treat as unconfirmed. Without the SNR correction of the -20 dBm run the pooled result is -0.3 dB [-1.7, +0.7] (the nuisance shift per run removes most of the SNR error).

**SNR dependence:** at 23-25 dB nothing visible (zero failures); at 13.4 dB (-10 dBm run) only 65 default and 28 Kaiser informative bursts, too few to say anything; between 8 and -2 dB difference within -0.5..+0.35 dB per run. No trend with SNR.

**Decision input (owner decides; ADR 0024 criterion: same PER per mode and rate with and without the window):**
* *Switch on by default:* supported by the simulation (0.01-0.07 dB own loss), by the on-air data that exclude a penalty above about 1.5 dB (and, if the burst-independent interval is believed, above 0.5 dB), and by the zero-failure Site A result. It cannot be shown on air that the cost is below 0.1 dB with the present amount of data.
* *Keep off:* only if the 0.1 dB criterion must be proven on air.
* *Repeat:* what is missing is statistical power near the 10 % points. Site A was 5-7 dB too strong and gave nothing. The uncertainty scales with 1/sqrt(cycles): 9 cycles per shaping give about +-1 dB; +-0.3 dB needs about 100 cycles per shaping, i.e. 100 x 2 x 48 s = 2.7 h with the full 33-mode ladder, or about 40 min if the ladder is cut to the 8-10 modes whose 10 % points lie within +-3 dB of the receiver SNR (needs a TX option for a mode subset, not present), at a site/power where the SNR is 8-14 dB (Site B -10 / -15 dBm settings) and with the SNR estimate checked per run (warning 4). The neighbour benefit (the point of the ADR) is not testable with this data at all (needs a strong adjacent-channel signal).

## Item 3: thresholds
Pooled: the 10 stationary runs of `--preset 0032` (2026-10-23/25/26, per-burst SNR except D1) + the new runs: home (line 33) and home with engine on (36), Site A engine-on with the unknown station (37), Site A six runs (40-45), Site B four runs (52-55, the -20 dBm run with SNR corrected). Excluded: long bursts (lines 46-49; 2-8 kB, the curves are for 254 B), the moving run (50), sounder and noise rows. The bursts.csv of the new runs has the overload flag (overloaded bursts excluded: line 36, 35 events); the impulse flag of the old drive_test lists is applied to the old runs only (new lists were decoded with the blanker). Commands: `python3 -m analysis.threshold_check --preset 0032 <new runs> --out items123_thr_all_corr` (also `..._all` without the correction, `..._new_corr` new runs only, `..._old` the old runs reproduced: identical to `threshold_check_20261028`, mean +0.65 / -1.36 dB).

Overall (33 groups): old only +0.65 dB vs real / -1.36 dB vs abstraction; new only (corrected) +0.18 / -1.82; **old + new (corrected) +0.09 / -1.92, 30 of 33 groups within 1 dB of the real threshold, 20 groups with 0 inside the 95 % interval, largest well-determined deviation 1.3 dB**; old + new with the -20 dBm run as measured: +1.19 / -0.82 and several QPSK groups at +3 to +8 dB (the wrong SNR).

| mode | rate | n old | n new | n all | SNR mean all | PER meas % | PER real % | delta vs real, old only | **old + new** | new only | old+new, -20 dBm run as measured |
|---|---|---|---|---|---|---|---|---|---|---|---|
| QPSK 1/2 | 28.3k | 495 | 480 | 975 | 19.2 | 17.6 | 16.3 | +0.4 [+0.2, +0.7] | **+0.5 [+0.3, +0.8]** | +1.7 [+0.9, +2.8] | +6.0 [+5.8, +6.2] |
| QPSK 2/3 | 28.3k | 496 | 478 | 974 | 19.3 | 19.1 | 19.0 | +3.1 [-0.2, +6.0] | **+0.3 [-0.3, +1.3]** | -0.0 [-0.9, +1.1] | +4.2 [+4.1, +4.4] |
| QPSK 3/4 | 28.3k | 494 | 482 | 976 | 19.3 | 19.2 | 19.2 | +2.1 [-1.1, +5.0] | **+1.1 [-0.1, +2.3]** | +1.1 [-0.2, +2.3] | +3.3 [+3.1, +3.5] |
| QPSK 5/6 | 28.3k | 500 | 489 | 989 | 19.3 | 19.0 | 19.0 | +0.8 [-2.5, +4.0] | **-0.0 [-1.6, +1.3]** | -0.0 [-1.7, +1.3] | +2.1 [+2.0, +2.3] |
| 16-QAM 1/2 | 28.3k | 491 | 482 | 973 | 19.2 | 20.0 | 20.2 | -0.8 [-3.6, +2.0] | **-0.7 [-1.6, -0.1]** | -0.7 [-1.6, -0.1] | +0.8 [+0.5, +1.0] |
| 16-QAM 2/3 | 28.3k | 497 | 490 | 987 | 19.3 | 23.2 | 22.3 | +0.3 [-0.2, +0.7] | **+0.7 [+0.4, +0.9]** | +2.0 [+1.1, +2.7] | +0.7 [+0.4, +0.9] |
| 16-QAM 3/4 | 28.3k | 494 | 490 | 984 | 19.4 | 24.5 | 23.3 | +0.7 [+0.3, +1.3] | **+1.0 [+0.5, +1.5]** | +1.4 [+0.6, +2.0] | +1.0 [+0.5, +1.5] |
| 16-QAM 5/6 | 28.3k | 496 | 478 | 974 | 19.6 | 23.9 | 23.9 | +0.6 [-0.3, +1.4] | **+0.1 [-0.4, +0.7]** | -0.2 [-1.0, +0.6] | +0.1 [-0.4, +0.7] |
| 64-QAM 2/3 | 28.3k | 485 | 485 | 970 | 19.7 | 30.1 | 32.3 | -0.2 [-0.4, -0.1] | **-0.3 [-0.5, -0.2]** | -1.2 [-1.6, -0.9] | -0.3 [-0.5, -0.2] |
| 64-QAM 3/4 | 28.3k | 489 | 490 | 979 | 19.7 | 39.4 | 38.4 | +0.4 [+0.1, +0.6] | **+0.3 [+0.1, +0.6]** | -0.5 [-1.2, +0.8] | +0.3 [+0.1, +0.6] |
| 64-QAM 5/6 | 28.3k | 490 | 490 | 980 | 19.6 | 43.9 | 42.5 | +0.3 [+0.2, +0.4] | **+0.3 [+0.2, +0.4]** | +0.9 [-3.0, +4.3] | +0.3 [+0.2, +0.4] |
| QPSK 1/2 | 14.15k | 245 | 490 | 735 | 16.9 | 5.9 | 6.3 | +0.5 [-0.0, +0.9] | **-0.2 [-0.4, +0.1]** | -0.2 [-0.6, -0.0] | -0.7 [-1.1, -0.3] |
| QPSK 2/3 | 14.15k | 252 | 486 | 738 | 16.9 | 12.6 | 13.0 | -0.1 [-0.3, +0.0] | **-0.1 [-0.3, +0.1]** | +0.9 [+0.0, +2.0] | -0.1 [-0.3, +0.0] |
| QPSK 3/4 | 14.15k | 260 | 474 | 734 | 16.9 | 16.9 | 16.4 | +0.1 [-0.1, +0.3] | **+0.1 [-0.1, +0.3]** | +3.4 [+0.3, +5.2] | +0.1 [-0.1, +0.3] |
| QPSK 5/6 | 14.15k | 250 | 471 | 721 | 16.7 | 20.7 | 20.3 | -0.0 [-0.3, +0.2] | **+0.1 [-0.1, +0.4]** | +1.2 [+0.6, +2.0] | +5.2 [+5.0, +5.3] |
| 16-QAM 1/2 | 14.15k | 247 | 478 | 725 | 16.7 | 21.7 | 21.5 | +1.3 [-0.9, +3.9] | **+0.2 [-0.5, +1.0]** | +0.1 [-0.7, +0.9] | +3.0 [+2.7, +3.3] |
| 16-QAM 2/3 | 14.15k | 259 | 480 | 739 | 16.6 | 22.7 | 22.6 | +1.4 [+0.2, +2.1] | **+0.2 [-0.4, +0.6]** | +0.0 [-0.7, +0.5] | +1.2 [+0.9, +1.4] |
| 16-QAM 3/4 | 14.15k | 258 | 486 | 744 | 16.4 | 25.0 | 25.4 | +1.5 [+1.0, +1.9] | **-0.2 [-0.5, +0.1]** | -0.7 [-1.1, -0.3] | +0.2 [+0.0, +0.5] |
| 16-QAM 5/6 | 14.15k | 286 | 485 | 771 | 16.0 | 30.1 | 29.4 | +0.9 [+0.5, +1.2] | **+0.3 [+0.1, +0.6]** | -0.2 [-0.5, +0.2] | +1.0 [+0.7, +1.3] |
| 64-QAM 2/3 | 14.15k | 286 | 480 | 766 | 15.9 | 34.7 | 34.6 | +1.3 [+0.6, +1.8] | **+0.2 [-0.5, +0.7]** | -0.9 [-2.0, +0.2] | +0.3 [-0.4, +0.7] |
| 64-QAM 3/4 | 14.15k | 276 | 480 | 756 | 15.9 | 37.3 | 37.4 | +0.5 [+0.2, +0.7] | **-0.1 [-0.4, +0.2]** | -0.7 [-1.2, -0.3] | -0.1 [-0.4, +0.2] |
| 64-QAM 5/6 | 14.15k | 268 | 484 | 752 | 16.0 | 44.5 | 45.1 | -0.0 [-0.2, +0.1] | **-0.1 [-0.2, +0.0]** | -0.8 [-1.2, -0.4] | -0.1 [-0.2, +0.0] |
| QPSK 1/2 | 7.08k | 235 | 488 | 723 | 16.3 | 0.0 | 0.1 | <= +2.7 | **<= +0.6** | <= +0.6 | <= +0.6 |
| QPSK 2/3 | 7.08k | 231 | 490 | 721 | 16.6 | 1.1 | 2.4 | +1.2 [+0.6, +1.6] | **-0.9 [-1.5, -0.6]** | -0.9 [-1.5, -0.6] | -1.1 [-1.7, -0.7] |
| QPSK 3/4 | 7.08k | 238 | 476 | 714 | 16.3 | 5.3 | 5.1 | +1.0 [+0.6, +1.3] | **-0.3 [-0.6, +0.0]** | -0.7 [-1.0, -0.5] | -0.4 [-0.7, -0.1] |
| QPSK 5/6 | 7.08k | 237 | 487 | 724 | 16.5 | 9.4 | 7.9 | +0.2 [+0.1, +0.5] | **+0.5 [+0.3, +0.6]** | +0.8 [+0.6, +1.1] | +0.5 [+0.4, +0.7] |
| 16-QAM 1/2 | 7.08k | 255 | 486 | 741 | 16.5 | 20.9 | 20.4 | +0.0 [-0.2, +0.3] | **+0.1 [-0.1, +0.3]** | +0.4 [-0.2, +1.2] | +0.2 [-0.1, +0.4] |
| 16-QAM 2/3 | 7.08k | 269 | 480 | 749 | 16.3 | 25.8 | 25.7 | +0.2 [-0.3, +1.4] | **+0.1 [-0.3, +0.6]** | -0.0 [-0.8, +0.6] | +4.2 [+4.0, +4.4] |
| 16-QAM 3/4 | 7.08k | 270 | 480 | 750 | 16.3 | 26.5 | 26.6 | +1.2 [-1.4, +4.2] | **-0.6 [-1.3, +1.0]** | -0.7 [-1.7, +0.5] | +3.0 [+2.8, +3.2] |
| 16-QAM 5/6 | 7.08k | 284 | 476 | 760 | 16.1 | 26.3 | 26.4 | +0.0 [-2.7, +3.1] | **-0.6 [-1.9, +0.7]** | -0.6 [-2.0, +0.7] | +1.9 [+1.7, +2.1] |
| 64-QAM 2/3 | 7.08k | 261 | 474 | 735 | 16.2 | 30.2 | 30.2 | -0.1 [-0.9, +0.4] | **-0.8 [-1.1, -0.5]** | -0.9 [-1.3, -0.6] | -0.3 [-0.5, +0.0] |
| 64-QAM 3/4 | 7.08k | 257 | 480 | 737 | 16.5 | 33.1 | 31.1 | +0.5 [+0.1, +0.9] | **+1.3 [+1.0, +1.7]** | +1.8 [+1.4, +2.1] | +1.3 [+1.0, +1.7] |
| 64-QAM 5/6 | 7.08k | 271 | 479 | 750 | 16.3 | 34.3 | 34.0 | +1.4 [+0.6, +1.9] | **+0.1 [-0.2, +0.4]** | +0.0 [-0.3, +0.4] | +0.1 [-0.2, +0.4] |

Reading: most deltas are within +-1 dB. Groups above +1 dB with a two-sided interval: QPSK 3/4 @ 28.3 k +1.1, 16-QAM 2/3 and 3/4 @ 28.3 k (+2.0 / +1.4 in the new data; pooled see the column), QPSK 3/4 @ 14.15 k +3.4 [+0.3, +5.2] (few bursts near the threshold) and 64-QAM 3/4 @ 7.08 k +1.8. 64-QAM at 28.3 k and 14.15 k are at -0.5..-1.2 dB (field slightly better than the real threshold). No sign of an impulse or multipath penalty at Site B (NLOS, engine off). The new data have almost no bursts near the 10 % points of the higher modes (the SNR was 23-25 dB at Site A): their delta values come from the old runs.

### Coverage near the 10 % points
"Near" = measured SNR within +-2 dB of the mode's 10 % point (real threshold curve). Count = bursts of that mode and rate in the pooled old + new data; ok = at least 100.

```
mode       rate      s10    slot  old  new  near fail
QPSK 1/2   28.3k     2.6    0..4   73   11    84   66
QPSK 2/3   28.3k     4.1    4..8   13    3    16   15
QPSK 3/4   28.3k     5.1    4..8    0    4     4    4
QPSK 5/6   28.3k     6.1    4..8    0   21    21    1
16-QAM 1/2 28.3k     8.1   8..12    1   30    31    2
16-QAM 2/3 28.3k    10.4   8..12   21   10    31   15
16-QAM 3/4 28.3k    11.3   8..12   23   20    43   31
16-QAM 5/6 28.3k    12.4  12..16   23   27    50    1
64-QAM 2/3 28.3k    15.9  12..16  134   10   144   49  ok
64-QAM 3/4 28.3k    17.0  16..20  191    0   191   59  ok
64-QAM 5/6 28.3k    18.4  16..20  117    0   117   27  ok
QPSK 1/2   14.15k   -0.5   -4..0   67   45   112   33  ok
QPSK 2/3   14.15k    1.3    0..4   92    6    98   29
QPSK 3/4   14.15k    2.1    0..4   90    2    92   56
QPSK 5/6   14.15k    3.0    0..4   37    7    44   33
16-QAM 1/2 14.15k    5.4    4..8    0   14    14    4
16-QAM 2/3 14.15k    7.3    4..8    8   40    48    3
16-QAM 3/4 14.15k    8.5   8..12   27   40    67   11
16-QAM 5/6 14.15k    9.6   8..12   34   20    54   23
64-QAM 2/3 14.15k   12.8  12..16   24   30    54    1
64-QAM 3/4 14.15k   14.4  12..16  122   30   152   17  ok
64-QAM 5/6 14.15k   15.5  12..16  111   11   122   42  ok
QPSK 1/2   7.08k    -3.4   -4..0    1   35    36    0
QPSK 2/3   7.08k    -1.6   -4..0   23   47    70    6
QPSK 3/4   7.08k    -0.7   -4..0   91   51   142   27  ok
QPSK 5/6   7.08k     0.4    0..4  106   39   145   34  ok
16-QAM 1/2 7.08k     2.8    0..4   76   23    99   61
16-QAM 2/3 7.08k     4.4    4..8    9    8    17   10
16-QAM 3/4 7.08k     5.7    4..8    0   13    13    1
16-QAM 5/6 7.08k     6.8    4..8    0   30    30    0
64-QAM 2/3 7.08k    10.1   8..12   23   10    33    7
64-QAM 3/4 7.08k    11.3   8..12   22   30    52   27
64-QAM 5/6 7.08k    12.7  12..16   10   40    50   11
```
Slots (modes with a 10 % point in the slot; how many have >= 100 near bursts; the shortfalls with their counts):
```
-4..0 {'modes_with_10pct_point_here': 4, 'covered_ge100': 2, 'uncovered': ['QPSK 1/2 7.08k (36)', 'QPSK 2/3 7.08k (70)']}
0..4 {'modes_with_10pct_point_here': 6, 'covered_ge100': 1, 'uncovered': ['QPSK 1/2 28.3k (84)', 'QPSK 2/3 14.15k (98)', 'QPSK 3/4 14.15k (92)', 'QPSK 5/6 14.15k (44)', '16-QAM 1/2 7.08k (99)']}
4..8 {'modes_with_10pct_point_here': 8, 'covered_ge100': 0, 'uncovered': ['QPSK 2/3 28.3k (16)', 'QPSK 3/4 28.3k (4)', 'QPSK 5/6 28.3k (21)', '16-QAM 1/2 14.15k (14)', '16-QAM 2/3 14.15k (48)', '16-QAM 2/3 7.08k (17)', '16-QAM 3/4 7.08k (13)', '16-QAM 5/6 7.08k (30)']}
8..12 {'modes_with_10pct_point_here': 7, 'covered_ge100': 0, 'uncovered': ['16-QAM 1/2 28.3k (31)', '16-QAM 2/3 28.3k (31)', '16-QAM 3/4 28.3k (43)', '16-QAM 3/4 14.15k (67)', '16-QAM 5/6 14.15k (54)', '64-QAM 2/3 7.08k (33)', '64-QAM 3/4 7.08k (52)']}
12..16 {'modes_with_10pct_point_here': 6, 'covered_ge100': 3, 'uncovered': ['16-QAM 5/6 28.3k (50)', '64-QAM 2/3 14.15k (54)', '64-QAM 5/6 7.08k (50)']}
16..20 {'modes_with_10pct_point_here': 2, 'covered_ge100': 2, 'uncovered': []}
20..24 {'modes_with_10pct_point_here': 0, 'covered_ge100': 0, 'uncovered': []}
24..28 {'modes_with_10pct_point_here': 0, 'covered_ge100': 0, 'uncovered': []}
```
**Summary by slot:** 16-20 dB covered (2 of 2 modes, 64-QAM 3/4 and 5/6 @ 28.3 k); 12-16 dB 3 of 6; 8-12 dB **0 of 7** (the 16-QAM family at 28.3 k and 14.15 k, 64-QAM at 7.08 k: 31-67 bursts each); 4-8 dB **0 of 8** (13-48 bursts; the data of the day are at 7.8 dB only for one run); 0-4 dB 1 of 6; below 0 dB 2 of 4. Empty slots in the sense of no burst at all: none, but 4-8 and 8-12 dB have 14-67 near bursts per mode, i.e. a third at best. 20-28 dB: no mode has its 10 % point there (so the 23-25 dB of Site A is useless for thresholds, only a proof that nothing fails there). What is missing: a site or power giving a stationary 4-12 dB SNR for at least 15 min each (two runs, e.g. 6 and 10 dB; the Site B -15 dBm run gave 7.8 dB for three minutes), and one at 12-16 dB.

### Rate-controller thresholds (`modem/olla.py` `DESIGN_DB`, used by the TNC; defaults NOT changed)
Design threshold (ADR 0014, Es/N0) minus the field 10 % point (real threshold curve, in Es/N0 at the same symbol rate; field shift +0.1 dB not added): 28.3 k 1.23-1.74 dB (mean 1.5), 14.15 k 1.25-1.63 (mean 1.4), 7.08 k 0.98-1.37 (mean 1.2); all 33 options: 1.0-1.7 dB, mean 1.35. So the controller needs about 1.35 dB more SNR than the link needs for 10 % PER (this is the 1.5 dB of the abstraction; the controller table is the pessimistic abstraction number). With the start margin of 1 dB the first selection is about 2.3 dB above the 10 % point.

Goodput of a static channel with fixed margin 1.0 dB, truth = real curve + 0.1 dB, 254 B payload, 90 ms exchange (`items123_goodput.txt`; ideal static, no fading, a steady state of a fixed margin, not of the adaptive controller):
| SNR34 dB | unchanged kbit/s (mode) | lowered 1.0-1.3 dB kbit/s (mode, PER) |
|---|---|---|
| 0 | 4.59 (QPSK 1/2 @7.08k) | 5.57 (QPSK 2/3 @7.08k, 0.1 %) |
| 1 | 5.58 | 7.14 (QPSK 1/2 @14.15k, 0.4 %) |
| 4 | 8.31 | 9.91 (QPSK 1/2 @28.3k, 0.4 %) |
| 6 | 9.95 | 10.99 (QPSK 2/3 @28.3k, 0.0 %) |
| 10 | 11.74 | 12.27 (16-QAM 1/2 @28.3k, 0.3 %) |
| 14 | 13.34 | 13.34 (1.0) / 13.55 (1.3 dB) |
| 18 | 13.58 | 13.93 (64-QAM 2/3, 0.1 %) |
| 21 | 14.15 | 14.33 (64-QAM 5/6, 0.0 %) |
Mean over -2..26 dB: 11.11 kbit/s unchanged, 11.59 (lowered 1.0 dB), 11.61 (1.3 dB), 11.66 (1.5 dB): **+0.5 kbit/s, +4.3-4.9 %**; at the switching points up to +1.6 kbit/s (+28 % at 1 dB SNR where it jumps a rate step), PER of the chosen option <= 0.5 % up to 1.3 dB and <= 2 % at 1.5 dB. 254 B is short; at 2-8 kB bursts the absolute gain per switching point is larger in kbit/s (the 64-QAM 5/6 figure is 64-103 kbit/s), the relative one is the same.
The adaptive controller (OLLA) drives the margin to 10 % codeword error: with design thresholds 1.35 dB too high, its margin settles at about -0.3 dB instead of +1.0 (the floor is -2 dB), so in a long static run the same mode is reached; the lowering only helps in the first seconds, after a dropout recovery (margin pushed up, -0.033 dB per good codeword) and at the very start. This agrees with task 0032: neutral on average, worst -7 % on static channels, +7 % with highway dropouts. **No change needed. If the owner wants the 1.3 dB back: `lower_db = 1.0` (a rounding that leaves 0.35 dB conservative); not more than 1.3 because the field curves of the data are spread +-1 dB (largest group +1.3 dB) and the field data cannot see impulse or fading penalties (stationary only).** Not covered by this data: fading channels, moving runs (line 50 not analysed here), and the SNR range 4-12 dB (above).

## Caveats
* Per-burst SNR = (P - noise)/noise with the run noise of `field_check`; the -20 dBm run shows that it can be wrong by 7 dB, the other 17 runs agree with the decoder's SINR to within the offset 7.2-7.7 dB (low SNR runs) or saturate (the header SINR flattens at about 30 dB above 23 dB SNR, home 9 m is lower at 30.7 dB because of the ADC and phase noise).
* The old runs are not re-decoded (their lists are the ones of `threshold_check_20261028`); the blanker and the channel filter were off there (negligible, `filter_regression_20261028`).
* The Kaiser bootstrap treats cycles as independent blocks; in the Site B runs there are only 3-5 cycles per run.
* Nothing was changed in `docs/`, ROADMAP, ADRs or any default; no hardware used.
