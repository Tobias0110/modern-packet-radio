| input | samples | bursts | codewords | ref = batch (all blocks) | events same for all blocks (ref / causal) | causal: codewords differing from batch | stream64 (first checkpoint at 64 pilots): differing |

**Note (task 0056):** this table predates the removal of the 10 HackRF excerpts of 2026-10-24 (replayed buffers, `docs/hackrf-recording-gaps-0054.md`); their rows and the two `rec_hackrf_20261024T*` recordings are invalid for absolute statements. The paired re-run is `analysis/results/paired_compare_0056/`.

|---|---|---|---|---|---|---|---|
| ladder/QPSK 1/2 | 74539 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| ladder/QPSK 2/3 | 64144 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| ladder/QPSK 3/4 | 60688 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| ladder/QPSK 5/6 | 57899 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| ladder/16-QAM 1/2 | 53744 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| ladder/16-QAM 2/3 | 48543 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| ladder/16-QAM 3/4 | 46812 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| ladder/16-QAM 5/6 | 45424 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| ladder/64-QAM 2/3 | 43343 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| ladder/64-QAM 3/4 | 42188 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| ladder/64-QAM 5/6 | 41264 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| search/clean | 18000 | 1 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| search/two_bursts | 27000 | 1 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| search/cfo_pos13k | 18000 | 1 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| search/low_snr | 18000 | 1 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| search/noise_only | 12000 | 0 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| stages/burst_rx_ack_cfo3k | 14832 | 1 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| stages/burst_rx_d16qam56_300B_cfo-4k2_sfo35 | 21182 | 1 | 1 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| stages/burst_rx_d64qam34_40B_14k_cfo1k5 | 16669 | 1 | 1 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| excerpt/fading_rtlsdr_261025_1244_00737 | 56377 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/fading_rtlsdr_261025_1244_01064 | 56563 | 3 | 3 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/fading_rtlsdr_261025_1402_06331 | 58309 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/fading_rtlsdr_261025_1402_07501 | 61406 | 1 | 1 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/fading_rtlsdr_261025_1452_04769 | 66126 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/fading_rtlsdr_261025_1452_04988 | 47931 | 2 | 2 | True | True / True | 0 (stream ok 1, batch ok 1) | 1 (ok 2) |
| excerpt/fading_rtlsdr_261025_1502_09575 | 61879 | 2 | 2 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/fading_rtlsdr_261025_1502_09817 | 60976 | 1 | 1 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| excerpt/grid_rtlsdr_261025_1331_00400 | 56180 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/grid_rtlsdr_261025_1331_00723 | 57983 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/grid_rtlsdr_261025_1331_00875 | 62633 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/grid_rtlsdr_261025_1331_01372 | 60211 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/grid_rtlsdr_261025_1348_00326 | 48778 | 1 | 1 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| excerpt/grid_rtlsdr_261025_1348_00336 | 61992 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261025_1348_00560 | 67253 | 1 | 1 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| excerpt/grid_rtlsdr_261025_1441_00475 | 69923 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261026_0917_15090 | 61081 | 1 | 1 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| excerpt/grid_rtlsdr_261026_0917_15100 | 56310 | 1 | 1 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| excerpt/grid_rtlsdr_261026_0917_15825 | 60536 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261026_0921_16999 | 52436 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261026_0925_18495 | 53336 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261026_0925_18658 | 51081 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261101_1256_00745 | 53624 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/grid_rtlsdr_261101_1256_00751 | 52194 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/grid_rtlsdr_261101_1256_01758 | 82938 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/grid_rtlsdr_261101_1344_03343 | 66719 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/grid_rtlsdr_261101_1344_03508 | 63937 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/grid_rtlsdr_261101_1358_08933 | 50429 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261101_1358_08947 | 47895 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261101_1358_09421 | 48778 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261101_1358_09505 | 49540 | 1 | 1 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| excerpt/grid_rtlsdr_261101_1358_09849 | 78991 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261101_1402_11082 | 68122 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/grid_rtlsdr_261101_1453_01299 | 62414 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261101_1453_01476 | 62740 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261101_1453_01878 | 84207 | 1 | 1 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| excerpt/grid_rtlsdr_261101_1459_00461 | 74102 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261101_1459_00614 | 76023 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261101_1459_00954 | 70967 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/grid_rtlsdr_261101_1503_00445 | 49039 | 1 | 1 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| excerpt/grid_rtlsdr_261101_1503_01113 | 80148 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/hackrf_hackrf_261024_2012_02121 | 50461 | 2 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/hackrf_hackrf_261024_2012_02899 | 47762 | 2 | 1 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/hackrf_hackrf_261024_2018_00172 | 46808 | 2 | 2 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/hackrf_hackrf_261024_2018_00798 | 82909 | 1 | 1 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/hdrfail_hackrf_261024_2012_00211 | 51833 | 0 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/hdrfail_hackrf_261024_2012_00526 | 50269 | 0 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/hdrfail_hackrf_261024_2018_00220 | 78215 | 2 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/hdrfail_hackrf_261024_2018_00536 | 47930 | 2 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/hdrfail_rtlsdr_261025_1402_00857 | 101622 | 2 | 1 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/high_rtlsdr_261025_1331_00261 | 49376 | 1 | 1 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| excerpt/high_rtlsdr_261025_1331_00270 | 81579 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/high_rtlsdr_261025_1331_00280 | 76000 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/ignition_rtlsdr_261026_0854_06784 | 48832 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/ignition_rtlsdr_261026_0854_06791 | 67932 | 3 | 3 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/ignition_rtlsdr_261026_0858_08223 | 64360 | 2 | 2 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/ignition_rtlsdr_261026_0858_08230 | 60619 | 2 | 2 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| excerpt/ignition_rtlsdr_261026_0903_10298 | 57727 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/ignition_rtlsdr_261026_0903_10305 | 56101 | 3 | 3 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/long_rtlsdr_261101_1410_00312 | 84089 | 2 | 10 | True | True / True | 0 (stream ok 10, batch ok 10) | 0 (ok 10) |
| excerpt/long_rtlsdr_261101_1414_00285 | 70299 | 1 | 9 | True | True / True | 0 (stream ok 9, batch ok 9) | 5 (ok 4) |
| excerpt/long_rtlsdr_261101_1418_00124 | 123492 | 1 | 16 | True | True / True | 0 (stream ok 16, batch ok 16) | 6 (ok 10) |
| excerpt/long_rtlsdr_261101_1421_00231 | 70444 | 1 | 9 | True | True / True | 0 (stream ok 9, batch ok 9) | 0 (ok 9) |
| excerpt/near_rtlsdr_261026_0854_07021 | 52507 | 3 | 3 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/near_rtlsdr_261026_0909_12592 | 60467 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/near_rtlsdr_261026_0909_12608 | 57710 | 3 | 3 | True | True / True | 0 (stream ok 2, batch ok 2) | 0 (ok 2) |
| excerpt/near_rtlsdr_261026_0917_15397 | 62561 | 3 | 3 | True | True / True | 0 (stream ok 1, batch ok 1) | 0 (ok 1) |
| excerpt/near_rtlsdr_261026_0921_16906 | 56188 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/near_rtlsdr_261026_0921_18023 | 76410 | 3 | 3 | True | True / True | 0 (stream ok 3, batch ok 3) | 0 (ok 3) |
| excerpt/near_rtlsdr_261026_0925_18581 | 51077 | 3 | 3 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/near_rtlsdr_261101_1453_02066 | 53641 | 3 | 3 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/noise_rtlsdr_261101_1121 | 113579 | 0 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/noise_rtlsdr_261101_1125_0 | 113604 | 0 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/noise_rtlsdr_261101_1125_1 | 113748 | 0 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/noise_rtlsdr_261101_1125_2 | 113700 | 0 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/noise_rtlsdr_261101_1306 | 113579 | 0 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/noise_rtlsdr_261101_1335 | 113579 | 0 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/noise_rtlsdr_261101_1449 | 113579 | 0 | 0 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/weak_hackrf_261024_2012_03099 | 66026 | 1 | 1 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/weak_hackrf_261024_2018_01119 | 75763 | 2 | 2 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
| excerpt/weak_rtlsdr_261025_1502_10098 | 65492 | 2 | 2 | True | True / True | 0 (stream ok 0, batch ok 0) | 0 (ok 0) |
