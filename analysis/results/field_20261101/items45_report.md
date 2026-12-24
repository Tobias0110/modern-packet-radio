Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Items 4 and 5 of task 0046: long bursts and real sample-clock offsets (Site A, 2026-11-01)

Analysis only. Scripts `items45_item4.py`, `items45_evm.py`, `items45_sfo.py`, `items45_analyse.py` (this folder); tables `items45_item4.json`, `items45_item4_long.csv`, `items45_tables.txt`, `items45_evm*.json`, `items45_remote/items45_sfo_bursts.json` (one row per burst, 1.3 MB), plot `items45_evm_sfo.png`. Raw recordings not committed. Link quality is the measured SNR; nominal power is not used (item 0 is unresolved: about +12 dB over the earlier days).

**Verdicts.**
1. Long bursts: 0 failed bursts in 1365 (2048 B: 0/541; 4096 B: 0/641 in two runs; 7936 B: 0/183), 0 failed codewords in 11 402. PER does **not** rise with burst length at the same SNR (about 25 dB); the data only bound it (95 % upper limit 0.7 / 0.6 / 2.1 %). End-to-end goodput with the 90 ms exchange: **65.2 / 87.2 / 104.1 kbit/s** against the study 64.4 / 87 / 103: confirmed. The error power is flat from the first to the last 1/16 of a 7936 B burst (+0.02 +- 0.02 dB): no tracking loss over 0.52 s. The data support 7936 B / 3 s for static, high-margin links (about 4 dB over the 64-QAM 5/6 threshold); they say nothing about low margin or fading, because the SNR is 25 dB in all runs. Defaults unchanged.
2. Sample clock: the RTL-SDR sits at **+16.6 ... +18.9 ppm** (median per run) in all 10 runs, same as the +14...+22 ppm of earlier days. The 5-point "proposal" grid decoded exactly the same bursts as the full grid (8784 / 8784, no burst only in one grid) with 0.55 of the payload-stage CPU and 0.44 of the trainings. Data favour adopting it; one condition of test-plan (HackRF in parallel) is still not met (no HackRF recording of these runs).

## Item 4: long bursts at Site A (engine off, 64-QAM 5/6 at 28.3k, TX -10 dBm nominal)

Counting rules: a burst counts when the header decoded and the recording did not end inside it; **excluded by ADC overload** (`clip_frac` > 1 %, analysis.overload) are counted separately; `status = truncated` (last burst at the end of the file) and header failures are listed. Payload sizes checked in `bursts.csv` (frame length 2068 / 4132 / 8000 B including 20 / 36 / 64 bytes of codeword overhead) and the TX log (`first_counter`, 64-QAM 5/6, -10 dBm, gain 50 / -13.58 dBFS, `status: interrupted` by the owner; the log frame counts are TX-side and run longer than the 100 s recordings).

| run (UTC) | user payload | bursts decoded | valid | failed | PER (95 % Wilson) | excluded by overload | truncated at file end / header fail | SNR 34 kHz median (field_check) | payload SINR median (p10) | air time | burst-only goodput | end-to-end goodput (90 ms) | e2e lower 95 % bound |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 14:10:21 | 2048 B (5 cw) | 542 | 541 | 0 | 0 (0-0.7 %) | 0 | 1 / 0 | 23.3 dB | 25.4 (25.2) dB | 161.2 ms | 101.6 kbit/s | 65.2 kbit/s | 64.8 |
| 14:14:31 | 4096 B (9 cw) | 322 | 319 | 0 | 0 (0-1.2 %) | 2 (1 payload failed with 67 % clipped, 1 header lost with 98 % clipped; one event 0.7 s) | 1 / 1 (the clipped one) | 25.1 dB | 25.3 (25.1) dB | 286.0 ms | 114.6 kbit/s | 87.2 kbit/s | 86.1 |
| 14:18:26 | 7936 B (16 cw) | 184 | 183 | 0 | 0 (0-2.1 %) | 0 | 1 / 0 | 25.0 dB | 25.3 (25.1) dB | 519.9 ms | 122.1 kbit/s | 104.1 kbit/s | 102.0 |
| 14:21:43 | 4096 B (9 cw) | 323 | 322 | 0 | 0 (0-1.2 %) | 0 | 1 / 0 | 24.9 dB | 25.1 (24.7) dB | 286.0 ms | 114.6 kbit/s | 87.2 kbit/s | 86.1 |
| 4096 B pooled | | | 641 | 0 | 0 (0-0.6 %) | | | | | | | | |

Air time `tnc.links.burst_airtime_s(n, "64-QAM 5/6", 0)`; goodput = (1 - PER) x user bytes x 8 / (air time [+ 0.090 s]). With PER 0 the point estimates equal the clean values; the bound column uses the upper PER limit. The "SNR" column is the run SNR from `field_check.json` (noise estimated by the fixed median-of-quiet-blocks rule); the payload SINR is the receiver's equalised SINR (the SINR of 7936 B bursts is not lower than that of 2048 B: 25.3 against 25.4 dB). The ADC overload event of the 4096 B run (1 event, 0.7 s) cost 2 bursts; nothing else was overloaded (the card says the same).

Study comparison (clean AWGN, 90 ms, `burst_size_0044`): 64.4 / 87 / 103 kbit/s; measured 65.2 / 87.2 / 104.1. Dry-run burst-only values of task 0044 (100.5 / 113.9 / 121.7) lie 1 % below the air-time formula used here (101.6 / 114.6 / 122.1), as the dry run counted the whole frame. In the field no burst was lost, so the field goodput equals the clean model; the owner's ADR 0026 table (82 kbit/s at 64-QAM 5/6 as a mean over fading and SNR) is a different quantity.

### Does PER rise with burst length?
No failures at any length, so there is no rise to measure. At the SNR of these runs (23-25 dB, 4 dB over the 64-QAM 5/6 threshold of about 21 dB) the 95 % upper limit of the burst loss is 2.1 % for 7936 B, 0.6 % pooled for 4096 B and 0.7 % for 2048 B; these intervals overlap completely (0 against 0). Per codeword: 0 of 11 402 failed (upper limit 0.03 %), against the 10 % design point of the ladder; an untracked receiver would show a rising error floor in the late codewords, none is visible.

### Errors by codeword index
There are no failures to place in the 5 / 9 / 16 codewords (`cw_bitmap` of every valid burst is full; counts by index are all zero, `items45_item4.json`). As a more sensitive substitute, re-decoding the four recordings (`items45_evm.py`, `rx_v1` on the final field path) gives the error-vector power against the known symbols in 16 equal slices of each burst:

| run | bursts | slice 1 | slice 8 | slice 16 | last 4 minus first 4 slices (mean, 95 %) |
|---|---|---|---|---|---|
| 2048 B | 541 | -25.34 dB | -25.42 | -25.37 | +0.01 +- 0.03 dB |
| 4096 B (14:14) | 319 | -25.35 | -25.37 | -25.34 | +0.00 +- 0.03 |
| 7936 B | 183 | -25.27 | -25.33 | -25.25 | +0.02 +- 0.02 |
| 4096 B (14:21) | 322 | -25.10 | -25.17 | -25.12 | -0.02 +- 0.03 |

The error power does not grow along the burst (the pilot-tracked gain and the sample-clock estimate keep up for 0.52 s): neither early (acquisition: the training SINR of 19.6-21.4 dB is lower than the payload SINR, as designed, and the first slice is not worse) nor late (tracking) degradation. Plot: left panel of `items45_evm_sfo.png`.

**Six ladder runs (13:38-14:06, Site A):** all frames are 254 B = 1 codeword in every mode, so a codeword-index analysis is not possible (no multi-codeword bursts in the ladder). 7419 of 7420 valid bursts passed (one burst, in the 13:38 run); run SNR 24.3 / 24.5 / 25.0 / 24.3 / 23.1 / 23.3 dB; ADC overload only in the 13:58 run (1 event 0.7 s, 6 bursts excluded, as on the card). Per mode every cell had 30-40 bursts and no failure at 64-QAM 5/6 28.3k (40/40 in each run), 64-QAM 2/3 and 3/4 at all rates included; so the ladder at this site is saturated and says nothing about thresholds.

### Comparison with the conducted result
The 400/400 conducted result (`docs/test-plan.md`, task 0013/phase 0, 64-QAM 5/6 28.3k, header SINR 35 dB) used short frames, so it has no length information; the task 0044 dry run (7936 B at 25 dB: PER 0, SNR 25.1 dB) is the right reference: the field result at 25 dB payload SINR (header 29.7-30.0 dB) is the same, PER 0 up to 7936 B. The earlier "error floor of long bursts" (test-plan, task 0013 section; 2 kB at fd 13.4 Hz) is a fading effect that this static LOS site does not probe.

### What limit the data support (feeds ADR 0026; defaults unchanged)
* Static or slowly changing LOS link at >= 24 dB SNR: 7936 B (0.52 s) at 64-QAM 5/6 shows no loss relative to 2048 B (bound 2.1 % per burst). Nothing here supports lowering the 7936 B / 3 s default, and nothing contradicts the simulated optimum 6144-7936 B.
* Not covered: SNR near the mode threshold (the run SNR was 25 dB for every run, margin 4 dB; the long-burst tests were not repeated at Site B), fading (fd above 5 Hz; test-plan: fall-short for 2 kB at 13.4 Hz), QPSK/16-QAM at long air times (3 s = 7936 B only at 7.08k QPSK), Doppler. A repeat at lower SNR (for example at Site B, 0 dBm limit, once item 0 is settled) would be needed to bound the loss near the threshold: roughly 100 bursts of 7936 B at about 21-22 dB would give the PER difference with a +-5 % interval.

## Item 5: sample-clock offset (`sfo_ppm`) of the real chain

Method: `analysis.sclock_field.work` (final field path, search v2, both grids in the same worker) on the 10 Site A recordings (6 ladder, 4 long), 148 windows of 10 s, `items45_sfo.py`. **Run on the sim box** (`sim-start items45sfo ... --jobs 54`, 90 s wall, started 16:42:18Z, exit 0; one 54-job run at a time, no other 54-job run was active at the start; the local estimate was over 10 minutes; the 6.3 GB sync of the repo took the rest of the minute). The local runs of `items45_evm.py` (4 recordings, 64 + 43 s) and the table scripts took 2-3 min on the PC. Positive sfo = receiver clock fast. Statistics over payload-OK bursts with at least 30 pilots (estimated); n | median | p5 | p95 | min | max | robust sigma (ppm).

| run (UTC start) | long (>= 1000 symbols) | short (< 1000) |
|---|---|---|
| ladder 13:38 | 568 / +16.8 / +10.3 / +23.9 / -3.6 / +27.2 / 3.6 | 550 / +17.0 / -1.1 / +37.7 / -20.4 / +70.2 / 10.2 |
| ladder 13:44 | 568 / +17.8 / +11.0 / +24.5 / +2.1 / +38.1 / 3.7 | 575 / +17.2 / -3.9 / +36.5 / -24.1 / +50.4 / 10.7 |
| ladder 13:50 | 570 / +17.9 / +11.0 / +23.9 / +2.9 / +31.2 / 3.3 | 564 / +18.1 / -2.9 / +38.1 / -28.8 / +67.4 / 10.3 |
| ladder 13:55 | 553 / +17.6 / +11.4 / +24.4 / +1.4 / +33.3 / 3.2 | 556 / +17.5 / -1.9 / +34.8 / -15.5 / +67.8 / 11.6 |
| ladder 13:58 | 544 / +16.6 / +10.0 / +24.0 / -2.1 / +33.9 / 3.6 | 542 / +16.2 / -8.2 / +37.9 / -68.4 / +76.7 / 11.4 |
| ladder 14:02 | 555 / +16.6 / +9.3 / +23.8 / -2.2 / +37.9 / 3.9 | 594 / +16.4 / -7.4 / +37.3 / -36.9 / +76.9 / 12.2 |
| 2048 B 14:10 | 541 / +18.1 / +15.1 / +20.9 / +12.8 / +22.4 / 1.7 | none (all long) |
| 4096 B 14:14 | 319 / +18.3 / +17.1 / +19.3 / +16.0 / +20.4 / 0.7 | |
| 7936 B 14:18 | 183 / +18.9 / +18.0 / +19.9 / +17.9 / +20.3 / 0.6 | |
| 4096 B 14:21 | 322 / +18.4 / +17.1 / +19.7 / +15.9 / +20.4 / 0.9 | |

By rate (ladder runs, robust sigma of single estimates): 7.08k 3.9-4.9 ppm, 14.15k 5.2-6.7, 28.3k 7.5-9.5 (shorter in time at higher rate for the same pilot count). Medians by rate are equal within 1 ppm (7.08k: +16.4 ... +17.9; 14.15k: +16.3 ... +18.1; 28.3k: +16.4 ... +17.7). Bursts of 7.08k have a median of 853 symbols, so they are short bursts for the proposal grid (search skipped).

* **Distribution and range.** Median over all runs +17.4 ppm (range of the run medians +16.2 ... +18.9); long bursts of 4096 / 7936 B have a robust sigma of only 0.6-0.9 ppm (long, strong bursts are almost noise free). Single estimates beyond +-45 ppm exist only for short bursts (65 of 3381 OK short ladder bursts; 12 beyond +-60); none for long bursts (0 of 3358 + 1365), none at the grid edge (>= 85). These tails are estimation noise of 30-60 pilots, as on earlier days (sclock_field_20261031).
* **Against earlier days.** +14.4 ... +22.1 ppm per recording (24-26 Oct) and +17 to +20 ppm constant; today +16.2 ... +18.9 (long bursts +16.6 ... +18.9, same device, tuner correction setting +30 ppm in all recordings): unchanged within 1-2 ppm. No dependence on the day or the temperature is visible in the 36 minutes.
* **Drift during a run / warm-up.** Within every run the long-burst sfo falls slowly: slope -0.13 ... -1.06 ppm/min (ladder runs, 180 s), -0.64 ... -0.94 ppm/min (long-burst runs, 100 s); first quarter minus last quarter 0.3-2.6 ppm (the 7936 B run: +19.6 to +18.3). The offset resets upward at the start of each new recording (the stream is restarted), so the change is a restart / tuner settling transient of about 1-2 ppm over the first 2 minutes, not an accumulating drift (run medians are flat from 13:38 to 14:23: +16.8, +17.8, +17.9, +17.6, +16.6, +16.6, +18.1, +18.3, +18.9, +18.4). The largest change within 180 s is 2.6 ppm; over one 0.5 s burst it is below 0.01 ppm, and even a 2 ppm error over 14.7k symbols is only 0.03 symbol. Plot: right panel of `items45_evm_sfo.png`.
* **Warm-up:** the first run (13:38) is no different from later ones (+16.8 against +17-18); no warm-up beyond the 1-2 ppm per recording.

### Decision input for `SFO_GRID` ("full" today)
| | full | proposal (5 points, +-60 step 30, none below 1000 symbols) |
|---|---|---|
| payload bursts (paired) | 8786 | 8786 |
| payload OK | 8784 | 8784 |
| OK only in this grid (ladder / long) | 0 / 0 | 0 / 0 |
| payload-stage CPU (box core s) | 595.6 | 325.4 (**0.55**) |
| equalizer trainings | 483 190 | 213 466 (**0.44**) |
| whole window decode CPU (box core s) | 2500 | 1855 (0.74) |

The proposal's sfo for long OK bursts differs from the full grid's by a median 0.05 ppm (p95 0.7, max 2.2; n 4723). The payload gain is zero on these data (a single failed burst fails in both grids), as expected for a clock at +17 ppm well inside the grid: all of the 33 extra bursts of the old comparison came from weak short bursts at lower SNR, and these runs are at 23-25 dB. The saving is the CPU (the whole window decode 26 % less, more than the 12 % of the old comparison because 7.08k bursts are skipped), which matters for the final modem hardware. **Verdict for the owner:** the field offset is a constant +17 to +19 ppm (40 ppm inside the +-60 grid) on 10 further runs, the criterion of the ADR 0025 addendum is met for the RTL-SDR, and the proposal loses nothing on these data. What is still not covered: a second receiver (HackRF with TCXO, expected to be a few ppm; no HackRF recording exists for this field day), and bursts longer than 2211 symbols against an offset large enough to matter (this data has bursts up to 14 700 symbols, 7936 B: the clock error 17 ppm x 14.7k symbols = 0.25 symbol of total drift, handled by the pilots in both grids, which also shows that long bursts do not need the search at +17 ppm). If the owner wants the default changed now: adopt "proposal" for the RTL-SDR path; the HackRF comparison stays as an open check. Nothing was changed in the code.

### Where each run went and how long
* `items45_item4.py`, `items45_analyse.py`: PC, seconds (no decoding; `bursts.csv` of the field_check runs has `cw_bitmap`, no re-decode needed).
* `items45_evm.py`: PC, 4 recordings, 64 s (7936 B + 2048 B) and 43 s (two 4096 B runs), default jobs 4.
* `items45_sfo.py`: **sim box**, `--jobs 54`, 148 windows, 90 s wall (10 recordings x two grids; the same on the PC would be about 15-20 minutes at 4 cores by the box ratio of 6); results synced down with `sim-sync-down`; repo sync up 6.3 GB (all recordings).
