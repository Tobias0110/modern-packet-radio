# Field-day regression, search v1 against fast (task 0036 item 3f)

**Invalid (task 0056):** the two rows `rec_hackrf_20261024T*` rest on the HackRF recordings of 2026-10-24 with replayed buffers (see docs/hackrf-recording-gaps-0054.md); the comparison of v1 and v2 on the same samples stays valid, the HackRF counts say nothing about HackRF reception. The other rows are not affected.

25 recordings, 434 windows of 10 s, final path (blanker + channel filter + in-channel retry). Only-in columns: bursts found by one method only (same burst = start within 64 samples).

| run | hdr OK v1 | hdr OK fast | payload v1 | payload fast | bursts v1 | bursts fast | hdr only v1 / fast | pay only v1 / fast | any only v1 / fast | CPU s v1 | CPU s fast |
|---|---|---|---|---|---|---|---|---|---|---|---|
| rec_hackrf_20261024T201228Z | 20 | 19 | 0 | 0 | 1208 | 1078 | 2 / 1 | 0 / 0 | 209 / 79 | 2055 | 603 |
| rec_hackrf_20261024T201823Z | 655 | 652 | 0 | 0 | 1162 | 1149 | 5 / 2 | 0 / 0 | 40 / 27 | 1496 | 469 |
| rec_rtlsdr_20261023T195041Z | 0 | 0 | 0 | 0 | 0 | 0 | 0 / 0 | 0 / 0 | 0 / 0 | 40 | 42 |
| rec_rtlsdr_20261023T195747Z | 1245 | 1245 | 1245 | 1245 | 1245 | 1245 | 0 / 0 | 0 / 0 | 0 / 0 | 540 | 323 |
| rec_rtlsdr_20261023T201035Z | 1260 | 1260 | 1232 | 1232 | 1260 | 1260 | 0 / 0 | 0 / 0 | 0 / 0 | 490 | 325 |
| rec_rtlsdr_20261023T201406Z | 0 | 0 | 0 | 0 | 0 | 0 | 0 / 0 | 0 / 0 | 0 / 0 | 29 | 26 |
| rec_rtlsdr_20261024T200930Z | 1256 | 1256 | 708 | 711 | 1256 | 1256 | 0 / 0 | 1 / 4 | 0 / 0 | 585 | 472 |
| rec_rtlsdr_20261025T124458Z | 1216 | 1216 | 1092 | 1092 | 1216 | 1216 | 0 / 0 | 1 / 1 | 0 / 0 | 635 | 389 |
| rec_rtlsdr_20261025T133127Z | 1225 | 1225 | 1225 | 1225 | 1225 | 1225 | 0 / 0 | 0 / 0 | 0 / 0 | 875 | 658 |
| rec_rtlsdr_20261025T134800Z | 1244 | 1244 | 1112 | 1112 | 1244 | 1244 | 0 / 0 | 0 / 0 | 0 / 0 | 952 | 721 |
| rec_rtlsdr_20261025T140231Z | 898 | 898 | 460 | 461 | 1102 | 1101 | 1 / 1 | 0 / 1 | 4 / 3 | 1560 | 727 |
| rec_rtlsdr_20261025T143552Z | 0 | 0 | 0 | 0 | 1 | 0 | 0 / 0 | 0 / 0 | 1 / 0 | 1615 | 338 |
| rec_rtlsdr_20261025T144135Z | 1196 | 1196 | 826 | 827 | 1196 | 1196 | 0 / 0 | 1 / 2 | 0 / 0 | 1078 | 702 |
| rec_rtlsdr_20261025T145252Z | 1161 | 1162 | 551 | 552 | 1193 | 1193 | 0 / 1 | 1 / 2 | 0 / 0 | 1325 | 708 |
| rec_rtlsdr_20261025T150221Z | 540 | 538 | 95 | 95 | 720 | 718 | 2 / 0 | 0 / 0 | 7 / 5 | 6516 | 1515 |
| rec_rtlsdr_20261026T085433Z | 1244 | 1244 | 1115 | 1116 | 1244 | 1244 | 0 / 0 | 0 / 1 | 0 / 0 | 926 | 684 |
| rec_rtlsdr_20261026T085842Z | 1260 | 1260 | 1148 | 1149 | 1262 | 1262 | 0 / 0 | 0 / 1 | 0 / 0 | 992 | 691 |
| rec_rtlsdr_20261026T090352Z | 1196 | 1196 | 1083 | 1082 | 1196 | 1196 | 0 / 0 | 2 / 1 | 0 / 0 | 1031 | 663 |
| rec_rtlsdr_20261026T090921Z | 1224 | 1224 | 1133 | 1133 | 1224 | 1224 | 0 / 0 | 0 / 0 | 0 / 0 | 930 | 589 |
| rec_rtlsdr_20261026T091702Z | 1230 | 1230 | 1109 | 1109 | 1230 | 1230 | 0 / 0 | 1 / 1 | 0 / 0 | 681 | 406 |
| rec_rtlsdr_20261026T092111Z | 1265 | 1265 | 1165 | 1166 | 1265 | 1265 | 0 / 0 | 1 / 2 | 0 / 0 | 679 | 390 |
| rec_rtlsdr_20261026T092516Z | 1267 | 1267 | 1172 | 1173 | 1267 | 1267 | 0 / 0 | 1 / 2 | 0 / 0 | 630 | 420 |
| rec_rtlsdr_20261026T100025Z | 1192 | 1192 | 242 | 241 | 1192 | 1192 | 0 / 0 | 1 / 0 | 0 / 0 | 1066 | 350 |
| rec_rtlsdr_20261026T100524Z | 1200 | 1198 | 190 | 190 | 1213 | 1213 | 4 / 2 | 1 / 1 | 5 / 5 | 1064 | 225 |
| rec_rtlsdr_20261026T101104Z | 1212 | 1212 | 282 | 281 | 1212 | 1212 | 0 / 0 | 1 / 0 | 0 / 0 | 718 | 151 |
| **total** | 24206 | 24199 | 17185 | 17192 | 26333 | 26186 | 14 / 7 | 12 / 19 | 266 / 119 | 28507 | 12585 |

CPU time includes the shared work of each window (read, resampling, blanker detector); wall time of the run 782 s with 54 jobs. Run-level lists of start times are in field_regression.json.
