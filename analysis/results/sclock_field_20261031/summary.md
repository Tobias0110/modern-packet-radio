# Sample-clock grid proposal on real recordings (task 0039 item 4)

32 recordings, 448 windows of 10 s, final field path, burst search v2, `--jobs 54`, wall 471 s. Full = today (+-90 ppm step 15, search skipped below 30 pilots); proposal = no search below 1000 symbols, else +-60 ppm step 30. sfo = `sfo_ppm` of the full grid (positive: receiver clock fast). long = >= 1000 symbols, short = < 1000 symbols (both with >= 30 pilots, i.e. estimated). **OK** = payload decoded (the estimate is trustworthy); attempted-but-failed bursts give edge values (+-90) because the grid has no minimum to find, so they are listed separately.

## Per device, payload-OK bursts

| device | long n | median | p1 | p99 | min | max | >45 | >60 | short n | short median | short min / max | short >45 / >60 | all attempted long n | attempted long >45 / >60 / at edge (>=85) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| hackrf | 0 | - | - | - | - | - | 0 | 0 | 0 | - | - / - | 0 / 0 | 304 | 254 / 236 / 205 |
| rtlsdr | 9347 | +18.1 | -32.6 | +67.7 | -90.0 | +90.0 | 459 | 190 | 6997 | +17.2 | -90.0 / +90.0 | 1244 / 591 | 10677 | 1136 / 689 / 378 |

Payload bursts (paired): 24193, of which not estimated by the full grid (< 30 pilots): 2181, estimated short 11031, long 10981. Payload OK full 17193, proposal 17226; only in full 23, only in proposal 56.

## Per recording, payload-OK bursts

| recording | device | RTL ppm setting | long n | median | p1 | p99 | min | max | >45 | >60 | short n | short min / max | attempted long n / >45 / at edge | payload OK full / proposal | only full / only prop |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| rec_hackrf_20261024T201228Z | hackrf | 0.0 | 0 | - | - | - | - | - | 0 | 0 | 0 | - / - | 12 / 11 / 10 | 0 / 0 | 0 / 0 |
| rec_hackrf_20261024T201823Z | hackrf | 0.0 | 0 | - | - | - | - | - | 0 | 0 | 0 | - / - | 292 / 243 / 195 | 0 / 0 | 0 / 0 |
| rec_rtlsdr_20261023T195041Z | rtlsdr | 30.0 | 0 | - | - | - | - | - | 0 | 0 | 0 | - / - | 0 / 0 / 0 | 0 / 0 | 0 / 0 |
| rec_rtlsdr_20261023T195747Z | rtlsdr | 30.0 | 585 | +18.5 | +0.2 | +35.5 | -15.8 | +48.8 | 1 | 0 | 550 | -70.2 / +90.0 | 585 / 1 / 0 | 1245 / 1245 | 0 / 0 |
| rec_rtlsdr_20261023T201035Z | rtlsdr | 30.0 | 550 | +19.6 | -7.1 | +46.4 | -27.8 | +56.9 | 7 | 0 | 592 | -90.0 / +90.0 | 550 / 7 / 0 | 1232 / 1232 | 0 / 0 |
| rec_rtlsdr_20261023T201406Z | rtlsdr | 30.0 | 0 | - | - | - | - | - | 0 | 0 | 0 | - / - | 0 / 0 / 0 | 0 / 0 | 0 / 0 |
| rec_rtlsdr_20261024T200930Z | rtlsdr | 30.0 | 558 | +22.1 | -34.8 | +77.5 | -68.3 | +90.0 | 80 | 24 | 153 | -90.0 / +90.0 | 558 / 80 / 3 | 711 / 715 | 3 / 7 |
| rec_rtlsdr_20261025T123941Z | rtlsdr | 30.0 | 0 | - | - | - | - | - | 0 | 0 | 0 | - / - | 0 / 0 / 0 | 0 / 0 | 0 / 0 |
| rec_rtlsdr_20261025T124458Z | rtlsdr | 30.0 | 550 | +17.4 | -20.9 | +55.9 | -42.4 | +90.0 | 12 | 5 | 484 | -90.0 / +90.0 | 550 / 12 / 2 | 1092 / 1097 | 0 / 5 |
| rec_rtlsdr_20261025T132918Z | rtlsdr | 30.0 | 0 | - | - | - | - | - | 0 | 0 | 0 | - / - | 0 / 0 / 0 | 0 / 0 | 0 / 0 |
| rec_rtlsdr_20261025T133127Z | rtlsdr | 30.0 | 565 | +20.1 | +8.2 | +30.9 | +6.2 | +37.5 | 0 | 0 | 550 | -31.8 / +57.0 | 565 / 0 / 0 | 1225 / 1225 | 0 / 0 |
| rec_rtlsdr_20261025T134613Z | rtlsdr | 30.0 | 0 | - | - | - | - | - | 0 | 0 | 0 | - / - | 0 / 0 / 0 | 0 / 0 | 0 / 0 |
| rec_rtlsdr_20261025T134800Z | rtlsdr | 30.0 | 579 | +18.2 | -9.2 | +46.3 | -32.8 | +68.7 | 8 | 2 | 481 | -90.0 / +90.0 | 579 / 8 / 0 | 1112 / 1116 | 1 / 5 |
| rec_rtlsdr_20261025T140231Z | rtlsdr | 30.0 | 295 | +17.7 | -39.6 | +76.7 | -90.0 | +90.0 | 26 | 10 | 154 | -65.0 / +90.0 | 427 / 111 / 48 | 461 / 462 | 1 / 2 |
| rec_rtlsdr_20261025T143552Z | rtlsdr | 30.0 | 0 | - | - | - | - | - | 0 | 0 | 0 | - / - | 0 / 0 / 0 | 0 / 0 | 0 / 0 |
| rec_rtlsdr_20261025T143932Z | rtlsdr | 30.0 | 0 | - | - | - | - | - | 0 | 0 | 0 | - / - | 0 / 0 / 0 | 0 / 0 | 0 / 0 |
| rec_rtlsdr_20261025T144135Z | rtlsdr | 30.0 | 540 | +18.0 | -30.1 | +65.9 | -44.5 | +90.0 | 26 | 10 | 287 | -90.0 / +90.0 | 540 / 26 / 3 | 827 / 839 | 0 / 12 |
| rec_rtlsdr_20261025T145252Z | rtlsdr | 30.0 | 412 | +16.5 | -57.2 | +76.3 | -90.0 | +90.0 | 51 | 23 | 140 | -90.0 / +90.0 | 526 / 107 / 30 | 552 / 553 | 2 / 3 |
| rec_rtlsdr_20261025T150221Z | rtlsdr | 30.0 | 87 | +21.1 | -74.6 | +79.2 | -90.0 | +90.0 | 15 | 10 | 8 | -76.0 / +64.3 | 239 / 99 / 50 | 95 / 95 | 0 / 0 |
| rec_rtlsdr_20261026T085433Z | rtlsdr | 30.0 | 575 | +18.2 | -15.9 | +48.2 | -25.5 | +64.6 | 10 | 1 | 487 | -74.9 / +90.0 | 575 / 10 / 0 | 1116 / 1116 | 1 / 1 |
| rec_rtlsdr_20261026T085842Z | rtlsdr | 30.0 | 551 | +17.9 | -15.1 | +50.4 | -33.6 | +64.9 | 13 | 1 | 540 | -90.0 / +90.0 | 552 / 14 / 1 | 1149 / 1148 | 4 / 3 |
| rec_rtlsdr_20261026T090352Z | rtlsdr | 30.0 | 539 | +16.9 | -11.0 | +46.5 | -42.6 | +77.6 | 8 | 2 | 488 | -90.0 / +90.0 | 539 / 8 / 0 | 1082 / 1084 | 2 / 4 |
| rec_rtlsdr_20261026T090921Z | rtlsdr | 30.0 | 562 | +17.9 | -13.0 | +48.0 | -27.2 | +73.0 | 11 | 3 | 507 | -90.0 / +90.0 | 562 / 11 / 0 | 1133 / 1133 | 3 / 3 |
| rec_rtlsdr_20261026T091702Z | rtlsdr | 30.0 | 570 | +16.5 | -13.9 | +48.5 | -30.5 | +60.0 | 10 | 1 | 487 | -72.3 / +90.0 | 570 / 10 / 0 | 1109 / 1109 | 1 / 1 |
| rec_rtlsdr_20261026T092111Z | rtlsdr | 30.0 | 559 | +16.7 | -14.5 | +42.4 | -25.0 | +60.4 | 4 | 1 | 546 | -90.0 / +90.0 | 559 / 4 / 0 | 1166 / 1164 | 3 / 1 |
| rec_rtlsdr_20261026T092516Z | rtlsdr | 30.0 | 557 | +17.2 | -17.3 | +46.5 | -32.3 | +56.8 | 8 | 0 | 543 | -90.0 / +90.0 | 557 / 8 / 0 | 1173 / 1177 | 1 / 5 |
| rec_rtlsdr_20261026T093020Z | rtlsdr | 30.0 | 0 | - | - | - | - | - | 0 | 0 | 0 | - / - | 0 / 0 / 0 | 0 / 0 | 0 / 0 |
| rec_rtlsdr_20261026T093104Z | rtlsdr | 30.0 | 0 | - | - | - | - | - | 0 | 0 | 0 | - / - | 0 / 0 / 0 | 0 / 0 | 0 / 0 |
| rec_rtlsdr_20261026T095829Z | rtlsdr | 30.0 | 0 | - | - | - | - | - | 0 | 0 | 0 | - / - | 0 / 0 / 0 | 0 / 0 | 0 / 0 |
| rec_rtlsdr_20261026T100025Z | rtlsdr | 30.0 | 241 | +14.4 | -68.0 | +90.0 | -90.0 | +90.0 | 52 | 31 | 0 | - / - | 550 / 196 / 81 | 241 / 241 | 0 / 0 |
| rec_rtlsdr_20261026T100524Z | rtlsdr | 30.0 | 191 | +20.4 | -49.2 | +90.0 | -58.7 | +90.0 | 48 | 27 | 0 | - / - | 544 / 236 / 101 | 191 / 191 | 1 / 1 |
| rec_rtlsdr_20261026T101104Z | rtlsdr | 30.0 | 281 | +17.6 | -69.4 | +90.0 | -90.0 | +90.0 | 69 | 39 | 0 | - / - | 550 / 188 / 59 | 281 / 284 | 0 / 3 |

## By mode

| mode | payload bursts | median symbols | OK full | OK proposal | only full | only proposal |
|---|---|---|---|---|---|---|
| 16-QAM 1/2 | 2210 | 1124 | 1729 | 1730 | 0 | 1 |
| 16-QAM 2/3 | 2191 | 853 | 1648 | 1650 | 1 | 3 |
| 16-QAM 3/4 | 2205 | 763 | 1559 | 1562 | 4 | 7 |
| 16-QAM 5/6 | 2216 | 690 | 1484 | 1491 | 0 | 7 |
| 64-QAM 2/3 | 2212 | 581 | 1260 | 1270 | 13 | 23 |
| 64-QAM 3/4 | 2207 | 521 | 1046 | 1055 | 4 | 13 |
| 64-QAM 5/6 | 2181 | 473 | 849 | 849 | 0 | 0 |
| QPSK 1/2 | 2163 | 2211 | 1971 | 1972 | 0 | 1 |
| QPSK 2/3 | 2189 | 1668 | 1935 | 1934 | 1 | 0 |
| QPSK 3/4 | 2208 | 1487 | 1881 | 1881 | 0 | 0 |
| QPSK 5/6 | 2211 | 1342 | 1831 | 1832 | 0 | 1 |

## CPU (sum over all windows and workers; one box core is about half a PC core)

| grid | window decode s | payload stage s | EQ.train calls (all) |
|---|---|---|---|
| full | 13118 | 2159.4 | 1375731 |
| proposal | 11548 | 1093.5 | 611331 |
| ratio | 0.880 | 0.506 | 0.444 |

## Bursts decoded in one grid only

* rec_rtlsdr_20261024T200930Z: only in full, 16-QAM 3/4 28.3k, 763 symbols, sfo full +53.8 / proposal +0.0
* rec_rtlsdr_20261024T200930Z: only in proposal, 16-QAM 3/4 28.3k, 763 symbols, sfo full -68.3 / proposal +0.0
* rec_rtlsdr_20261024T200930Z: only in proposal, 16-QAM 2/3 28.3k, 853 symbols, sfo full +39.4 / proposal +0.0
* rec_rtlsdr_20261024T200930Z: only in proposal, 16-QAM 3/4 28.3k, 763 symbols, sfo full -55.2 / proposal +0.0
* rec_rtlsdr_20261024T200930Z: only in full, 16-QAM 3/4 28.3k, 763 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261024T200930Z: only in proposal, 16-QAM 3/4 28.3k, 763 symbols, sfo full +47.0 / proposal +0.0
* rec_rtlsdr_20261024T200930Z: only in proposal, 16-QAM 5/6 28.3k, 690 symbols, sfo full +78.4 / proposal +0.0
* rec_rtlsdr_20261024T200930Z: only in full, 16-QAM 2/3 28.3k, 853 symbols, sfo full -43.8 / proposal +0.0
* rec_rtlsdr_20261024T200930Z: only in proposal, 16-QAM 3/4 28.3k, 763 symbols, sfo full -23.1 / proposal +0.0
* rec_rtlsdr_20261024T200930Z: only in proposal, 16-QAM 3/4 28.3k, 763 symbols, sfo full -24.1 / proposal +0.0
* rec_rtlsdr_20261025T124458Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full +21.9 / proposal +0.0
* rec_rtlsdr_20261025T124458Z: only in proposal, 64-QAM 3/4 28.3k, 521 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261025T124458Z: only in proposal, 16-QAM 5/6 28.3k, 690 symbols, sfo full +52.1 / proposal +0.0
* rec_rtlsdr_20261025T124458Z: only in proposal, 16-QAM 5/6 28.3k, 690 symbols, sfo full -66.0 / proposal +0.0
* rec_rtlsdr_20261025T124458Z: only in proposal, 64-QAM 2/3 14.15k, 581 symbols, sfo full -58.3 / proposal +0.0
* rec_rtlsdr_20261025T134800Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full +32.0 / proposal +0.0
* rec_rtlsdr_20261025T134800Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full +65.5 / proposal +0.0
* rec_rtlsdr_20261025T134800Z: only in proposal, 64-QAM 3/4 28.3k, 521 symbols, sfo full +23.0 / proposal +0.0
* rec_rtlsdr_20261025T134800Z: only in proposal, 64-QAM 3/4 28.3k, 521 symbols, sfo full -68.2 / proposal +0.0
* rec_rtlsdr_20261025T134800Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full -90.0 / proposal +0.0
* rec_rtlsdr_20261025T134800Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full -51.9 / proposal +0.0
* rec_rtlsdr_20261025T140231Z: only in proposal, 64-QAM 2/3 14.15k, 581 symbols, sfo full +69.3 / proposal +0.0
* rec_rtlsdr_20261025T140231Z: only in proposal, 64-QAM 2/3 7.08k, 581 symbols, sfo full -17.6 / proposal +0.0
* rec_rtlsdr_20261025T140231Z: only in full, 64-QAM 3/4 7.08k, 521 symbols, sfo full +52.6 / proposal +0.0
* rec_rtlsdr_20261025T144135Z: only in proposal, 16-QAM 3/4 14.15k, 763 symbols, sfo full +46.3 / proposal +0.0
* rec_rtlsdr_20261025T144135Z: only in proposal, 64-QAM 2/3 7.08k, 581 symbols, sfo full -80.1 / proposal +0.0
* rec_rtlsdr_20261025T144135Z: only in proposal, 64-QAM 3/4 7.08k, 521 symbols, sfo full -90.0 / proposal +0.0
* rec_rtlsdr_20261025T144135Z: only in proposal, 64-QAM 3/4 7.08k, 521 symbols, sfo full +58.5 / proposal +0.0
* rec_rtlsdr_20261025T144135Z: only in proposal, 16-QAM 5/6 14.15k, 690 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261025T144135Z: only in proposal, 64-QAM 3/4 7.08k, 521 symbols, sfo full -90.0 / proposal +0.0
* rec_rtlsdr_20261025T144135Z: only in proposal, 16-QAM 5/6 14.15k, 690 symbols, sfo full -56.9 / proposal +0.0
* rec_rtlsdr_20261025T144135Z: only in proposal, 64-QAM 2/3 7.08k, 581 symbols, sfo full -61.6 / proposal +0.0
* rec_rtlsdr_20261025T144135Z: only in proposal, 64-QAM 2/3 7.08k, 581 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261025T144135Z: only in proposal, 64-QAM 2/3 7.08k, 581 symbols, sfo full +56.2 / proposal +0.0
* rec_rtlsdr_20261025T144135Z: only in proposal, 16-QAM 5/6 14.15k, 690 symbols, sfo full -90.0 / proposal +0.0
* rec_rtlsdr_20261025T144135Z: only in proposal, 16-QAM 5/6 14.15k, 690 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261025T145252Z: only in proposal, 16-QAM 2/3 28.3k, 853 symbols, sfo full +25.9 / proposal +0.0
* rec_rtlsdr_20261025T145252Z: only in proposal, 64-QAM 2/3 7.08k, 581 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261025T145252Z: only in full, 16-QAM 3/4 14.15k, 763 symbols, sfo full -60.6 / proposal +0.0
* rec_rtlsdr_20261025T145252Z: only in full, 16-QAM 3/4 7.08k, 763 symbols, sfo full +74.6 / proposal +0.0
* rec_rtlsdr_20261025T145252Z: only in proposal, 16-QAM 3/4 7.08k, 763 symbols, sfo full +78.8 / proposal +0.0
* rec_rtlsdr_20261026T085433Z: only in proposal, 64-QAM 3/4 14.15k, 521 symbols, sfo full -48.9 / proposal +0.0
* rec_rtlsdr_20261026T085433Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full +58.5 / proposal +0.0
* rec_rtlsdr_20261026T085842Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261026T085842Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full +13.0 / proposal +0.0
* rec_rtlsdr_20261026T085842Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full +24.5 / proposal +0.0
* rec_rtlsdr_20261026T085842Z: only in full, 64-QAM 3/4 28.3k, 521 symbols, sfo full +8.3 / proposal +0.0
* rec_rtlsdr_20261026T085842Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full -90.0 / proposal +0.0
* rec_rtlsdr_20261026T085842Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261026T085842Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full +67.5 / proposal +0.0
* rec_rtlsdr_20261026T090352Z: only in proposal, 64-QAM 2/3 14.15k, 581 symbols, sfo full +44.3 / proposal +0.0
* rec_rtlsdr_20261026T090352Z: only in proposal, 64-QAM 3/4 14.15k, 521 symbols, sfo full -37.2 / proposal +0.0
* rec_rtlsdr_20261026T090352Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full +73.0 / proposal +0.0
* rec_rtlsdr_20261026T090352Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full -90.0 / proposal +0.0
* rec_rtlsdr_20261026T090352Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full +63.2 / proposal +0.0
* rec_rtlsdr_20261026T090352Z: only in proposal, 64-QAM 2/3 14.15k, 581 symbols, sfo full +58.0 / proposal +0.0
* rec_rtlsdr_20261026T090921Z: only in proposal, 64-QAM 3/4 28.3k, 521 symbols, sfo full -28.7 / proposal +0.0
* rec_rtlsdr_20261026T090921Z: only in proposal, 64-QAM 3/4 14.15k, 521 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261026T090921Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full +73.8 / proposal +0.0
* rec_rtlsdr_20261026T090921Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full -31.2 / proposal +0.0
* rec_rtlsdr_20261026T090921Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full -12.3 / proposal +0.0
* rec_rtlsdr_20261026T090921Z: only in proposal, 64-QAM 3/4 14.15k, 521 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261026T091702Z: only in proposal, 64-QAM 3/4 14.15k, 521 symbols, sfo full +55.2 / proposal +0.0
* rec_rtlsdr_20261026T091702Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full -39.9 / proposal +0.0
* rec_rtlsdr_20261026T092111Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full +31.3 / proposal +0.0
* rec_rtlsdr_20261026T092111Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261026T092111Z: only in full, 64-QAM 3/4 28.3k, 521 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261026T092111Z: only in full, 64-QAM 2/3 28.3k, 581 symbols, sfo full +81.0 / proposal +0.0
* rec_rtlsdr_20261026T092516Z: only in full, 64-QAM 3/4 28.3k, 521 symbols, sfo full +45.0 / proposal +0.0
* rec_rtlsdr_20261026T092516Z: only in proposal, 64-QAM 3/4 28.3k, 521 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261026T092516Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261026T092516Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full +30.2 / proposal +0.0
* rec_rtlsdr_20261026T092516Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full +90.0 / proposal +0.0
* rec_rtlsdr_20261026T092516Z: only in proposal, 64-QAM 2/3 28.3k, 581 symbols, sfo full -61.4 / proposal +0.0
* rec_rtlsdr_20261026T100524Z: only in full, QPSK 2/3 14.15k, 1668 symbols, sfo full +90.0 / proposal +60.0
* rec_rtlsdr_20261026T100524Z: only in proposal, QPSK 5/6 7.08k, 1342 symbols, sfo full -57.8 / proposal -60.0
* rec_rtlsdr_20261026T101104Z: only in proposal, 16-QAM 2/3 7.08k, 853 symbols, sfo full -24.2 / proposal +0.0
* rec_rtlsdr_20261026T101104Z: only in proposal, QPSK 1/2 28.3k, 2211 symbols, sfo full +46.6 / proposal +60.0
* rec_rtlsdr_20261026T101104Z: only in proposal, 16-QAM 1/2 7.08k, 1124 symbols, sfo full +52.4 / proposal +60.0

## Judgement (added by hand after the run)

* **Recordings used:** all 32 `rec_*.cf32` (30 RTL-SDR, 2 HackRF; 7 of them are 20 s and not in the 25-recording field regression). Left out: the three `rehearsal_0017_ladder*.cf32` (Lime loopback at 226.4 kS/s, TX and RX share one clock, not air recordings) and `rtl_0016` (a script folder).
* **True offset:** the median `sfo_ppm` of payload-OK long bursts of each of the 20 recordings with enough of them lies between +14.4 and +22.1 ppm (all RTL-SDR, tuner correction setting +30 ppm in every file, TX = Lime). Median over all 9347 long OK bursts +18.1 ppm. That is 40 ppm inside the +-60 edge of the proposal and 70 ppm inside the full grid.
* **Per-burst scatter:** MAD sigma of the long OK estimates is about 9 ppm in clean runs (4 ppm in the best), 15-34 ppm in the runs with Doppler / weak bursts (24T200930, 25T1402-1502, 26T1000-1011). Beyond +-45 ppm: 4.9 % of the long OK bursts, beyond +-60 ppm 2.0 % (190), at the +-90 edge 0.4 %, all concentrated in those runs; their medians are still +14 to +22. These are estimation noise (the same run has median +17), not a different clock. Short bursts (< 1000 symbols, 30-60 pilots) scatter over the whole +-90 grid.
* **Decoding:** payload OK full 17193, proposal 17226 (+33). Only in full 23, only in proposal 56. Long bursts (>= 1000 symbols): 1 against 3 (the proposal's edge value +-60 gave the same outcome as 90 in four cases). Short bursts: 22 against 53 (sign test p = 4.5e-4): on real data the search on short bursts does harm, its estimate is noise and eps = 0 is better (the true offset is only +18 ppm, drift 0.01 symbol).
* **Limit of the evidence:** the longest real burst has 2211 symbols (250 B QPSK 1/2), drift at 50 ppm 0.11 symbol, and in the simulation `none` is loss-free there. So the field data cannot test what the search is for (bursts of 1-2 kB, 8700-17300 symbols). The HackRF runs (24T201228Z, 24T201823Z) have no payload-OK burst in either grid (known), so there is no HackRF sfo measurement; their failed attempts sit at the grid edge.
* **Criterion (addendum):** met for the clock itself (every recording's typical offset is about +18 ppm); not met literally for the per-burst tails, which are noise. Decode-neutral/positive and 49 % less payload-stage CPU.
