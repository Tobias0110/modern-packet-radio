# Field-day regression, search v1 against fast (task 0036 item 3f)

**Invalid (task 0056):** the two rows `rec_hackrf_20261024T*` rest on the HackRF recordings of 2026-10-24 with replayed buffers (see docs/hackrf-recording-gaps-0054.md); the comparison of v1 and v2 on the same samples stays valid, the HackRF counts say nothing about HackRF reception. The other rows are not affected.

25 recordings, 434 windows of 10 s, final path (blanker + channel filter + in-channel retry). Only-in columns: bursts found by one method only (same burst = start within 64 samples).

| run | hdr OK v1 | hdr OK fast | payload v1 | payload fast | bursts v1 | bursts fast | hdr only v1 / fast | pay only v1 / fast | any only v1 / fast | CPU s v1 | CPU s fast |
|---|---|---|---|---|---|---|---|---|---|---|---|
| rec_hackrf_20261024T201228Z | 20 | 19 | 0 | 0 | 1208 | 1078 | 2 / 1 | 0 / 0 | 208 / 78 | 1491 | 311 |
| rec_hackrf_20261024T201823Z | 655 | 652 | 0 | 0 | 1162 | 1149 | 5 / 2 | 0 / 0 | 39 / 26 | 1123 | 300 |
| rec_rtlsdr_20261023T195041Z | 0 | 0 | 0 | 0 | 0 | 0 | 0 / 0 | 0 / 0 | 0 / 0 | 30 | 25 |
| rec_rtlsdr_20261023T195747Z | 1245 | 1245 | 1245 | 1245 | 1245 | 1245 | 0 / 0 | 0 / 0 | 0 / 0 | 334 | 243 |
| rec_rtlsdr_20261023T201035Z | 1260 | 1260 | 1232 | 1232 | 1260 | 1260 | 0 / 0 | 0 / 0 | 0 / 0 | 251 | 219 |
| rec_rtlsdr_20261023T201406Z | 0 | 0 | 0 | 0 | 0 | 0 | 0 / 0 | 0 / 0 | 0 / 0 | 15 | 16 |
| rec_rtlsdr_20261024T200930Z | 1256 | 1256 | 708 | 711 | 1256 | 1256 | 0 / 0 | 1 / 4 | 0 / 0 | 378 | 332 |
| rec_rtlsdr_20261025T124458Z | 1216 | 1216 | 1092 | 1092 | 1216 | 1216 | 0 / 0 | 1 / 1 | 0 / 0 | 430 | 297 |
| rec_rtlsdr_20261025T133127Z | 1225 | 1225 | 1225 | 1225 | 1225 | 1225 | 0 / 0 | 0 / 0 | 0 / 0 | 596 | 451 |
| rec_rtlsdr_20261025T134800Z | 1244 | 1244 | 1112 | 1112 | 1244 | 1244 | 0 / 0 | 0 / 0 | 0 / 0 | 632 | 444 |
| rec_rtlsdr_20261025T140231Z | 898 | 898 | 460 | 461 | 1102 | 1101 | 1 / 1 | 0 / 1 | 4 / 3 | 965 | 482 |
| rec_rtlsdr_20261025T143552Z | 0 | 0 | 0 | 0 | 1 | 0 | 0 / 0 | 0 / 0 | 1 / 0 | 1019 | 252 |
| rec_rtlsdr_20261025T144135Z | 1196 | 1196 | 826 | 827 | 1196 | 1196 | 0 / 0 | 1 / 2 | 0 / 0 | 701 | 463 |
| rec_rtlsdr_20261025T145252Z | 1161 | 1162 | 551 | 552 | 1193 | 1193 | 0 / 1 | 1 / 2 | 0 / 0 | 863 | 469 |
| rec_rtlsdr_20261025T150221Z | 540 | 538 | 95 | 95 | 720 | 718 | 2 / 0 | 0 / 0 | 6 / 4 | 3769 | 964 |
| rec_rtlsdr_20261026T085433Z | 1244 | 1244 | 1115 | 1116 | 1244 | 1244 | 0 / 0 | 0 / 1 | 0 / 0 | 539 | 377 |
| rec_rtlsdr_20261026T085842Z | 1260 | 1260 | 1148 | 1149 | 1262 | 1262 | 0 / 0 | 0 / 1 | 0 / 0 | 546 | 387 |
| rec_rtlsdr_20261026T090352Z | 1196 | 1196 | 1083 | 1082 | 1196 | 1196 | 0 / 0 | 2 / 1 | 0 / 0 | 559 | 380 |
| rec_rtlsdr_20261026T090921Z | 1224 | 1224 | 1133 | 1133 | 1224 | 1224 | 0 / 0 | 0 / 0 | 0 / 0 | 531 | 388 |
| rec_rtlsdr_20261026T091702Z | 1230 | 1230 | 1109 | 1109 | 1230 | 1230 | 0 / 0 | 1 / 1 | 0 / 0 | 478 | 288 |
| rec_rtlsdr_20261026T092111Z | 1265 | 1265 | 1165 | 1166 | 1265 | 1265 | 0 / 0 | 1 / 2 | 0 / 0 | 442 | 283 |
| rec_rtlsdr_20261026T092516Z | 1267 | 1267 | 1172 | 1173 | 1267 | 1267 | 0 / 0 | 1 / 2 | 0 / 0 | 438 | 314 |
| rec_rtlsdr_20261026T100025Z | 1192 | 1192 | 242 | 241 | 1192 | 1192 | 0 / 0 | 1 / 0 | 0 / 0 | 795 | 338 |
| rec_rtlsdr_20261026T100524Z | 1200 | 1201 | 190 | 191 | 1213 | 1213 | 1 / 2 | 0 / 1 | 1 / 1 | 827 | 334 |
| rec_rtlsdr_20261026T101104Z | 1212 | 1212 | 282 | 281 | 1212 | 1212 | 0 / 0 | 1 / 0 | 0 / 0 | 713 | 231 |
| **total** | 24206 | 24202 | 17185 | 17193 | 26333 | 26186 | 11 / 7 | 11 / 19 | 259 / 112 | 18467 | 8587 |

CPU time includes the shared work of each window (read, resampling, blanker detector); wall time of the run 1022 s with 27 jobs. Run-level lists of start times are in field_regression.json.
