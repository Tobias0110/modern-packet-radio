# Test excerpts (task 0053 item 7)

Short excerpts of our own transmissions (a burst, neighbours as needed for 0.2 - 1 s, noise lead-in and tail) cut from the local field and bench recordings by `tools/make_excerpts.py`; the inputs of the Python receiver test (`tests/test_excerpts.py`) and of the C++ equivalence test. Complete recordings stay out of git (owner exception, CLAUDE.md 2026-11-04). Only our own transmissions and noise: `content_check.md`.

Sample format: **cs16** (ci16_le; `excerpt:scale` and `excerpt:offset` in the metadata: x = q * scale + offset). Format test (cf32 / cs16 / ci8, identical decoding and SNR within 0.05 dB on the whole set): `format_test.json`. Each `<name>.sigmf-meta` holds the true payload (SHA-256 + length; the content is `sounder.frame_v1.test_payload(seq, n)`), the SNR in 34 kHz and the SINR per burst, site, receiver, clock offset, source recording and the expected receiver result (`excerpt:expected`: burst list of the plain Python receiver `analysis.rx_v1.receive`, no blanker, no channel filter).

Regenerate: `python3 -m tools.make_excerpts build` (needs the local recordings; it deletes every excerpt here, so run `add-ladder` again afterwards). The excerpt files are listed in `pending_samples.txt` until the owner has read `content_check.md`; see `.gitignore` of this folder.

## Coverage

Mode x rate cells (header-decoded bursts of that cell over all excerpts, target and neighbours, payload decoded or not):

| mode | 28.3k | 14.15k | 7.08k |
|---|---|---|---|
| QPSK 1/2 | 4 | 2 | 1 |
| QPSK 2/3 | 4 | 2 | 1 |
| QPSK 3/4 | 3 | 2 | 3 |
| QPSK 5/6 | 5 | 3 | 1 |
| 16-QAM 1/2 | 4 | 3 | 2 |
| 16-QAM 2/3 | 6 | 1 | 4 |
| 16-QAM 3/4 | 12 | 3 | 5 |
| 16-QAM 5/6 | 17 | 4 | 2 |
| 64-QAM 2/3 | 6 | 8 | 3 |
| 64-QAM 3/4 | 6 | 5 | 5 |
| 64-QAM 5/6 | 10 | 7 | 1 |

## Excerpt list

| name | category | target | seq | SNR 34 kHz dB | margin over 10 % point dB | bursts | s | site | clock ppm |
|---|---|---|---|---|---|---|---|---|---|
| fading_rtlsdr_261025_1244_00737 | fading | 16-QAM 5/6 28.3k | 737 | 16.0 | +3.6 | 3 | 0.25 | indoor test at home, TX power 0dBm | 17.4 |
| fading_rtlsdr_261025_1244_01064 | fading | 16-QAM 5/6 28.3k | 1064 | 11.0 | -1.4 | 3 | 0.25 | indoor test at home, TX power 0dBm | 17.4 |
| fading_rtlsdr_261025_1402_06331 | fading | 16-QAM 3/4 28.3k | 6331 | 19.9 | +8.6 | 3 | 0.26 | Site A to Site G | 17.6 |
| fading_rtlsdr_261025_1402_07501 | fading | QPSK 3/4 7.08k | 7501 | 2.3 | +3.0 | 1 | 0.27 | Site A to Site G | 17.6 |
| fading_rtlsdr_261025_1452_04769 | fading | QPSK 5/6 14.15k | 4769 | 11.9 | +8.9 | 2 | 0.29 | Site B | 16.5 |
| fading_rtlsdr_261025_1452_04988 | fading | QPSK 5/6 28.3k | 4988 | 5.2 | -0.8 | 2 | 0.21 | Site B | 16.5 |
| fading_rtlsdr_261025_1502_09575 | fading | QPSK 1/2 28.3k | 9575 | 3.1 | +0.6 | 2 | 0.27 | Site B-Site C | 25.7 |
| fading_rtlsdr_261025_1502_09817 | fading | QPSK 3/4 7.08k | 9817 | 9.2 | +9.9 | 1 | 0.27 | Site B-Site C | 25.7 |
| grid_rtlsdr_261025_1331_00400 | grid | 16-QAM 5/6 28.3k | 400 | 30.7 | +18.3 | 3 | 0.25 | in front of home | 20.1 |
| grid_rtlsdr_261025_1331_00723 | grid | 16-QAM 3/4 28.3k | 723 | 29.2 | +17.9 | 3 | 0.26 | in front of home | 20.1 |
| grid_rtlsdr_261025_1331_00875 | grid | 64-QAM 5/6 14.15k | 875 | 29.3 | +13.8 | 3 | 0.28 | in front of home | 20.1 |
| grid_rtlsdr_261025_1331_01372 | grid | 16-QAM 2/3 28.3k | 1372 | 26.8 | +16.4 | 3 | 0.27 | in front of home | 20.1 |
| grid_rtlsdr_261025_1348_00326 | grid | 64-QAM 5/6 7.08k | 326 | 20.5 | +7.9 | 1 | 0.22 | Site A | 18.2 |
| grid_rtlsdr_261025_1348_00336 | grid | QPSK 1/2 28.3k | 336 | 19.0 | +16.4 | 2 | 0.27 | Site A | 18.2 |
| grid_rtlsdr_261025_1348_00560 | grid | QPSK 2/3 7.08k | 560 | 15.0 | +16.6 | 1 | 0.30 | Site A | 18.2 |
| grid_rtlsdr_261025_1441_00475 | grid | QPSK 5/6 14.15k | 475 | 9.7 | +6.7 | 2 | 0.31 | Site B | 18.0 |
| grid_rtlsdr_261026_0917_15090 | grid | QPSK 3/4 7.08k | 15090 | 16.9 | +17.6 | 1 | 0.27 | Site A | 16.5 |
| grid_rtlsdr_261026_0917_15100 | grid | QPSK 5/6 7.08k | 15100 | 15.9 | +15.6 | 1 | 0.25 | Site A | 16.5 |
| grid_rtlsdr_261026_0917_15825 | grid | 64-QAM 3/4 7.08k | 15825 | 14.3 | +3.0 | 2 | 0.27 | Site A | 16.5 |
| grid_rtlsdr_261026_0921_16999 | grid | 16-QAM 2/3 14.15k | 16999 | 15.4 | +8.0 | 2 | 0.23 | Site A | 16.7 |
| grid_rtlsdr_261026_0925_18495 | grid | QPSK 2/3 28.3k | 18495 | 16.5 | +12.5 | 2 | 0.24 | Site A | 17.2 |
| grid_rtlsdr_261026_0925_18658 | grid | 16-QAM 3/4 14.15k | 18658 | 15.5 | +7.0 | 2 | 0.23 | Site A | 17.2 |
| grid_rtlsdr_261101_1256_00745 | grid | 64-QAM 2/3 28.3k | 745 | 39.5 | +23.6 | 3 | 0.24 | in front of homr | None |
| grid_rtlsdr_261101_1256_00751 | grid | 64-QAM 3/4 28.3k | 751 | 39.5 | +22.5 | 3 | 0.23 | in front of homr | None |
| grid_rtlsdr_261101_1256_01758 | grid | 64-QAM 5/6 28.3k | 1758 | 38.3 | +19.9 | 3 | 0.37 | in front of homr | None |
| grid_rtlsdr_261101_1344_03343 | grid | 16-QAM 1/2 28.3k | 3343 | 24.8 | +16.7 | 3 | 0.29 | Site A | None |
| grid_rtlsdr_261101_1344_03508 | grid | 64-QAM 3/4 14.15k | 3508 | 24.6 | +10.2 | 3 | 0.28 | Site A | None |
| grid_rtlsdr_261101_1358_08933 | grid | QPSK 3/4 28.3k | 8933 | 23.2 | +18.2 | 2 | 0.22 | Site A | None |
| grid_rtlsdr_261101_1358_08947 | grid | QPSK 5/6 28.3k | 8947 | 23.2 | +17.2 | 2 | 0.21 | Site A | None |
| grid_rtlsdr_261101_1358_09421 | grid | 16-QAM 5/6 14.15k | 9421 | 23.1 | +13.5 | 2 | 0.22 | Site A | None |
| grid_rtlsdr_261101_1358_09505 | grid | 16-QAM 1/2 7.08k | 9505 | 23.0 | +20.2 | 1 | 0.22 | Site A | None |
| grid_rtlsdr_261101_1358_09849 | grid | 16-QAM 2/3 7.08k | 9849 | 22.9 | +18.5 | 2 | 0.35 | Site A | None |
| grid_rtlsdr_261101_1402_11082 | grid | 64-QAM 2/3 14.15k | 11082 | 23.2 | +10.5 | 3 | 0.30 | Site A | None |
| grid_rtlsdr_261101_1453_01299 | grid | 64-QAM 2/3 7.08k | 1299 | 15.1 | +5.1 | 2 | 0.28 | Site B | None |
| grid_rtlsdr_261101_1453_01476 | grid | 16-QAM 1/2 14.15k | 1476 | 13.4 | +8.0 | 2 | 0.28 | Site B | None |
| grid_rtlsdr_261101_1453_01878 | grid | QPSK 1/2 7.08k | 1878 | 12.8 | +16.1 | 1 | 0.37 | Site B | None |
| grid_rtlsdr_261101_1459_00461 | grid | QPSK 3/4 14.15k | 461 | 9.4 | +7.4 | 2 | 0.33 | Site B | None |
| grid_rtlsdr_261101_1459_00614 | grid | 16-QAM 3/4 7.08k | 614 | 8.6 | +2.9 | 2 | 0.34 | Site B | None |
| grid_rtlsdr_261101_1459_00954 | grid | 16-QAM 5/6 7.08k | 954 | 7.8 | +1.0 | 2 | 0.31 | Site B | None |
| grid_rtlsdr_261101_1503_00445 | grid | QPSK 1/2 14.15k | 445 | 8.2 | +8.7 | 1 | 0.22 | Site B | None |
| grid_rtlsdr_261101_1503_01113 | grid | QPSK 2/3 14.15k | 1113 | 5.5 | +4.2 | 2 | 0.35 | Site B | None |
| hdrfail_rtlsdr_261025_1402_00857 | hdrfail | -  | - | - | - | 2 | 0.45 | Site A to Site G | 17.6 |
| high_rtlsdr_261025_1331_00261 | high | 16-QAM 1/2 7.08k | 261 | 31.9 | +29.1 | 1 | 0.22 | in front of home | 20.1 |
| high_rtlsdr_261025_1331_00270 | high | 16-QAM 2/3 7.08k | 270 | 32.0 | +27.6 | 2 | 0.36 | in front of home | 20.1 |
| high_rtlsdr_261025_1331_00280 | high | 16-QAM 3/4 7.08k | 280 | 31.8 | +26.1 | 2 | 0.34 | in front of home | 20.1 |
| ignition_rtlsdr_261026_0854_06784 | ignition | 16-QAM 5/6 14.15k | 6784 | 13.9 | +4.3 | 2 | 0.22 | Site A | 18.2 |
| ignition_rtlsdr_261026_0854_06791 | ignition | 64-QAM 2/3 14.15k | 6791 | 14.0 | +1.2 | 3 | 0.30 | Site A | 18.2 |
| ignition_rtlsdr_261026_0858_08223 | ignition | 64-QAM 2/3 7.08k | 8223 | 14.4 | +4.4 | 2 | 0.28 | Site A | 17.9 |
| ignition_rtlsdr_261026_0858_08230 | ignition | 64-QAM 3/4 7.08k | 8230 | 14.5 | +3.2 | 2 | 0.27 | Site A | 17.9 |
| ignition_rtlsdr_261026_0903_10298 | ignition | 16-QAM 3/4 28.3k | 10298 | 13.2 | +1.9 | 3 | 0.25 | Site A | 16.9 |
| ignition_rtlsdr_261026_0903_10305 | ignition | 16-QAM 5/6 28.3k | 10305 | 13.2 | +0.9 | 3 | 0.25 | Site A | 16.9 |
| long_rtlsdr_261101_1410_00312 | long | 64-QAM 5/6 28.3k | 312 | 23.3 | +4.9 | 2 | 0.37 | Site A | None |
| long_rtlsdr_261101_1414_00285 | long | 64-QAM 5/6 28.3k | 285 | 25.1 | +6.7 | 1 | 0.31 | Site A | None |
| long_rtlsdr_261101_1418_00124 | long | 64-QAM 5/6 28.3k | 124 | 25.0 | +6.6 | 1 | 0.55 | Site A | None |
| long_rtlsdr_261101_1421_00231 | long | 64-QAM 5/6 28.3k | 231 | 24.9 | +6.4 | 1 | 0.31 | Site A | None |
| near_rtlsdr_261026_0854_07021 | near | 64-QAM 3/4 28.3k | 7021 | 13.6 | -3.4 | 3 | 0.23 | Site A | 18.2 |
| near_rtlsdr_261026_0909_12592 | near | 16-QAM 2/3 28.3k | 12592 | 14.1 | +3.8 | 3 | 0.27 | Site A | 17.9 |
| near_rtlsdr_261026_0909_12608 | near | 16-QAM 3/4 28.3k | 12608 | 14.2 | +2.9 | 3 | 0.25 | Site A | 17.9 |
| near_rtlsdr_261026_0917_15397 | near | 64-QAM 5/6 14.15k | 15397 | 14.6 | -0.9 | 3 | 0.28 | Site A | 16.5 |
| near_rtlsdr_261026_0921_16906 | near | 16-QAM 5/6 28.3k | 16906 | 15.9 | +3.5 | 3 | 0.25 | Site A | 16.7 |
| near_rtlsdr_261026_0921_18023 | near | 64-QAM 3/4 14.15k | 18023 | 14.6 | +0.3 | 3 | 0.34 | Site A | 16.7 |
| near_rtlsdr_261026_0925_18581 | near | 64-QAM 5/6 28.3k | 18581 | 15.9 | -2.5 | 3 | 0.23 | Site A | 17.2 |
| near_rtlsdr_261101_1453_02066 | near | 64-QAM 2/3 28.3k | 2066 | 12.9 | -3.0 | 3 | 0.24 | Site B | None |
| noise_rtlsdr_261101_1121 | noise | -  | - | - | - | 0 | 0.50 |  | None |
| noise_rtlsdr_261101_1125_0 | noise | -  | - | - | - | 0 | 0.50 | home next room | None |
| noise_rtlsdr_261101_1125_1 | noise | -  | - | - | - | 0 | 0.50 | home next room | None |
| noise_rtlsdr_261101_1125_2 | noise | -  | - | - | - | 0 | 0.50 | home next room | None |
| noise_rtlsdr_261101_1306 | noise | -  | - | - | - | 0 | 0.50 |  | None |
| noise_rtlsdr_261101_1335 | noise | -  | - | - | - | 0 | 0.50 |  | None |
| noise_rtlsdr_261101_1449 | noise | -  | - | - | - | 0 | 0.50 |  | None |
| weak_rtlsdr_261025_1502_10098 | weak | 64-QAM 2/3 14.15k | 10098 | -0.2 | -13.0 | 2 | 0.29 | Site B-Site C | 25.7 |

## HackRF ladder excerpts (task 0054 item 10)

22 excerpts (a 23rd, the gain-50 copy of the QPSK 2/3 28.3k burst seq 102, was dropped for the 30 MB budget) (`ladder_hackrf_g<gain step>_<mode>_<rate>_<seq>`, category `ladder_hackrf`) cut by `python3 -m tools.make_excerpts add-ladder` from the clean HackRF recordings of the bench run of 2026-11-04 (`recordings/latency_20261104/ladder_g*_hackrf.cf32`, kept outside git; recorded at the device rate and decimated afterwards, no sample loss, 127 bursts per step, frame v1 ladder, callsign OE3TEC, conducted: Lime TX -> attenuators -> HackRF, signal at -75 kHz). They fill the cell "HackRF with decoded payloads at known levels" that was missing before; still missing: a large clock offset (HackRF TCXO offset -0.25 ppm). The command only adds files: the other excerpts, `format_test.json` and the old `pending_samples.txt` entries stay; its own format test is `format_test_ladder.json`. Format: cs16, the smallest that leaves the decoding unchanged for these excerpts (cf32 11.28 MB; cs16 5.64 MB with identical counts / payload hashes and SNR deviation 0.0005 dB; ci8 2.82 MB rejected: 12 of 23 excerpts deviate, up to 0.44 dB in SINR). Extra metadata: `excerpt:known_level` (`gain_step`, `lime_tx_dbm`, `at_input_dbm`, `hackrf_rx_gain`, expected / measured SNR in 34 kHz from `bench/results/latency_ladder_20261104/results.json`) and `excerpt:receiver` with the HackRF gain elements. The noise power behind the SNR value is the median power in the gaps between the bursts of the whole step. Expected results: decode of the excerpt itself (`excerpt:clock_grid` as written by the tool, receiver default "full").

Gain step 0 (-91.5 dBm at the HackRF input, SNR about 15 dB in 34 kHz): the high modes are near threshold; 3 excerpts with a failing 64-QAM payload (2/3, 3/4, 5/6 at 28.3k), 3 with a decoded 64-QAM 2/3 payload (28.3k, 14.15k, 7.08k) and 2 low-mode ones (QPSK 1/2, decoded). The other steps: 2 to 3 excerpts each, modes rotated over the steps, 28.3k mostly with 14.15k / 7.08k for the longer bursts.

| name | target | seq | gain step | Lime dBm | at HackRF input dBm | HackRF LNA/VGA | SNR 34 kHz dB | payload | bursts | s |
|---|---|---|---|---|---|---|---|---|---|---|
| ladder_hackrf_g00_64-qam2-3_14.15k_00057 | 64-QAM 2/3 14.15k | 57 | 0 | -58.83 | -91.55 | 40/30 | 15.5 | decoded | 3 | 0.30 |
| ladder_hackrf_g00_64-qam2-3_28.3k_00024 | 64-QAM 2/3 28.3k | 24 | 0 | -58.83 | -91.55 | 40/30 | 15.4 | fails | 3 | 0.24 |
| ladder_hackrf_g00_64-qam2-3_28.3k_00026 | 64-QAM 2/3 28.3k | 26 | 0 | -58.83 | -91.55 | 40/30 | 15.5 | decoded | 3 | 0.23 |
| ladder_hackrf_g00_64-qam2-3_7.08k_00090 | 64-QAM 2/3 7.08k | 90 | 0 | -58.83 | -91.55 | 40/30 | 15.5 | decoded | 2 | 0.28 |
| ladder_hackrf_g00_64-qam3-4_28.3k_00027 | 64-QAM 3/4 28.3k | 27 | 0 | -58.83 | -91.55 | 40/30 | 15.4 | fails | 3 | 0.23 |
| ladder_hackrf_g00_64-qam5-6_28.3k_00030 | 64-QAM 5/6 28.3k | 30 | 0 | -58.83 | -91.55 | 40/30 | 15.4 | fails | 3 | 0.22 |
| ladder_hackrf_g00_qpsk1-2_28.3k_00001 | QPSK 1/2 28.3k | 1 | 0 | -58.83 | -91.55 | 40/30 | 15.3 | decoded | 2 | 0.27 |
| ladder_hackrf_g00_qpsk1-2_7.08k_00066 | QPSK 1/2 7.08k | 66 | 0 | -58.83 | -91.55 | 40/30 | 15.5 | decoded | 1 | 0.37 |
| ladder_hackrf_g10_16-qam5-6_7.08k_00088 | 16-QAM 5/6 7.08k | 88 | 10 | -49.89 | -82.61 | 40/30 | 24.2 | decoded | 2 | 0.31 |
| ladder_hackrf_g10_qpsk1-2_28.3k_00099 | QPSK 1/2 28.3k | 99 | 10 | -49.89 | -82.61 | 40/30 | 23.9 | decoded | 2 | 0.27 |
| ladder_hackrf_g10_qpsk5-6_28.3k_00108 | QPSK 5/6 28.3k | 108 | 10 | -49.89 | -82.61 | 40/30 | 24.0 | decoded | 2 | 0.21 |
| ladder_hackrf_g20_16-qam3-4_28.3k_00117 | 16-QAM 3/4 28.3k | 117 | 20 | -40.67 | -73.39 | 40/30 | 33.8 | decoded | 3 | 0.26 |
| ladder_hackrf_g20_64-qam5-6_14.15k_00064 | 64-QAM 5/6 14.15k | 64 | 20 | -40.67 | -73.39 | 40/30 | 34.0 | decoded | 3 | 0.55 |
| ladder_hackrf_g20_qpsk5-6_28.3k_00108 | QPSK 5/6 28.3k | 108 | 20 | -40.67 | -73.39 | 40/30 | 33.7 | decoded | 2 | 0.21 |
| ladder_hackrf_g30_16-qam3-4_28.3k_00117 | 16-QAM 3/4 28.3k | 117 | 30 | -30.14 | -62.86 | 32/20 | 37.6 | decoded | 3 | 0.26 |
| ladder_hackrf_g30_64-qam3-4_28.3k_00028 | 64-QAM 3/4 28.3k | 28 | 30 | -30.14 | -62.86 | 32/20 | 37.7 | decoded | 3 | 0.23 |
| ladder_hackrf_g30_qpsk3-4_7.08k_00073 | QPSK 3/4 7.08k | 73 | 30 | -30.14 | -62.86 | 32/20 | 37.8 | decoded | 1 | 0.27 |
| ladder_hackrf_g40_16-qam2-3_14.15k_00049 | 16-QAM 2/3 14.15k | 49 | 40 | -20.01 | -52.73 | 32/20 | 45.9 | decoded | 2 | 0.24 |
| ladder_hackrf_g40_64-qam3-4_28.3k_00028 | 64-QAM 3/4 28.3k | 28 | 40 | -20.01 | -52.73 | 32/20 | 45.8 | decoded | 3 | 0.23 |
| ladder_hackrf_g40_qpsk2-3_28.3k_00102 | QPSK 2/3 28.3k | 102 | 40 | -20.01 | -52.73 | 32/20 | 45.6 | decoded | 2 | 0.23 |
| ladder_hackrf_g50_16-qam1-2_28.3k_00111 | 16-QAM 1/2 28.3k | 111 | 50 | -10.08 | -42.8 | 16/16 | 37.8 | decoded | 3 | 0.29 |
| ladder_hackrf_g50_64-qam2-3_7.08k_00091 | 64-QAM 2/3 7.08k | 91 | 50 | -10.08 | -42.8 | 16/16 | 38.1 | decoded | 2 | 0.28 |

**Older HackRF excerpts (removed, task 0056 item 5):** the 10 excerpts `*hackrf_261024*` (categories hackrf / weak / hdrfail) came from the 2026-10-24 recordings, which contain replayed driver buffers (`docs/hackrf-recording-gaps-0054.md`); they were removed with their metadata, list rows, content-check rows and `pending_samples.txt` entries. 93 excerpts remain (71 field / bench RTL-SDR and noise, 22 HackRF ladder); folder size 27.23 MB (cs16 samples 26.88 MB; was 29.90 MB). The mode x rate table above and `format_test.json` were generated before the removal and still count / name the 10 removed excerpts.
