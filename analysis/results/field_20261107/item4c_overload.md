# Item 4(c): ADC-overloaded bursts (clip fraction > 1 %), decoded anyway (task 0059)

**Verdict.** At tuner 49.6 on 2026-11-07 our own signal overloaded the dongle near the transmitter (134912Z: 157 bursts over 1 % clipped,
mostly while the car stood near the TX; 140214Z: 5 bursts at about 105 km/h). **QPSK and 16-QAM bursts decode even when heavily
clipped** (PER 0 % in every clipped-fraction bin up to above 20 %, against 0-15 % for clean bursts at lower SINR). **64-QAM fails once
clipping exceeds about 2 %** (2-5 %: PER 25 %; above 20 %: 100 %; 22 overloaded 64-QAM bursts at header SINR above 30 dB: PER 45 % against
1 % for clean bursts at the same SINR). **The best mode and the goodput do not change** with the overloaded bursts excluded (field_check) or
included, on every run (134912Z 16-QAM 2/3 @28.3k 26.9 kbit/s; 140214Z QPSK 1/2 @14.15k 9.8 kbit/s). So the owner's way of working (no
tuner table on mobile runs) cost nothing on this day; it would cost the 64-QAM rung near the transmitter. **field_check should keep
excluding overloaded bursts from the PER table** (they fail for a receiver-gain reason, not the channel: including them would understate
64-QAM in a run that passes near the TX) and keep reporting them on the `overload:` line, as today.

## 20261107T134912Z: 1907 bursts, 157 overloaded (header OK 157; header rate overloaded 100 %, clean 99 %); speed of the overloaded bursts p10/p50/p90 [0, 0, 71] km/h

Best mode excluded (field_check): 16-QAM 2/3 @28.3k 26.9 kbit/s; all bursts: 16-QAM 2/3 @28.3k 26.9 kbit/s

| modulation | header SINR bin dB | overloaded: bursts, PER | clean: bursts, PER |
|---|---|---|---|
| QPSK | 10-20 | 3, 0 % | 295, 3 % |
| QPSK | 25-30 | 1, 0 % | 72, 3 % |
| QPSK | 30-99 | 59, 0 % | 161, 0 % |
| 16-QAM | 10-20 | 14, 0 % | 264, 15 % |
| 16-QAM | 20-25 | 3, 0 % | 105, 9 % |
| 16-QAM | 25-30 | 2, 0 % | 77, 4 % |
| 16-QAM | 30-99 | 53, 0 % | 148, 0 % |
| 64-QAM | 30-99 | 22, 45 % | 127, 1 % |

| clip fraction | modulation | bursts | PER |
|---|---|---|---|
| 0 (none) | QPSK | 638 | 3 % |
| 0 (none) | 16-QAM | 581 | 10 % |
| 0 (none) | 64-QAM | 466 | 36 % |
| >0-1 % | QPSK | 4 | 0 % |
| >0-1 % | 16-QAM | 25 | 0 % |
| >0-1 % | 64-QAM | 27 | 0 % |
| 1-2 % | QPSK | 3 | 0 % |
| 1-2 % | 16-QAM | 3 | 0 % |
| 1-2 % | 64-QAM | 3 | 0 % |
| 2-5 % | QPSK | 15 | 0 % |
| 2-5 % | 16-QAM | 21 | 0 % |
| 2-5 % | 64-QAM | 12 | 25 % |
| 5-10 % | QPSK | 16 | 0 % |
| 5-10 % | 16-QAM | 29 | 0 % |
| 10-20 % | QPSK | 16 | 0 % |
| 10-20 % | 16-QAM | 8 | 0 % |
| 20-100 % | QPSK | 13 | 0 % |
| 20-100 % | 16-QAM | 11 | 0 % |
| 20-100 % | 64-QAM | 7 | 100 % |

## 20261107T140214Z: 4106 bursts, 5 overloaded (header OK 5; header rate overloaded 100 %, clean 90 %); speed of the overloaded bursts p10/p50/p90 [104, 105, 105] km/h

Best mode excluded (field_check): QPSK 1/2 @14.15k 9.8 kbit/s; all bursts: QPSK 1/2 @14.15k 9.8 kbit/s

| modulation | header SINR bin dB | overloaded: bursts, PER | clean: bursts, PER |
|---|---|---|---|
| QPSK | 25-30 | 1, 0 % | 147, 1 % |
| QPSK | 30-99 | 2, 0 % | 139, 0 % |
| 16-QAM | 30-99 | 2, 0 % | 153, 0 % |

| clip fraction | modulation | bursts | PER |
|---|---|---|---|
| 0 (none) | QPSK | 1305 | 19 % |
| 0 (none) | 16-QAM | 1328 | 42 % |
| 0 (none) | 64-QAM | 1023 | 66 % |
| >0-1 % | QPSK | 7 | 0 % |
| >0-1 % | 16-QAM | 14 | 0 % |
| >0-1 % | 64-QAM | 5 | 0 % |
| 1-2 % | QPSK | 1 | 0 % |
| 1-2 % | 16-QAM | 1 | 0 % |
| 2-5 % | QPSK | 1 | 0 % |
| 2-5 % | 16-QAM | 1 | 0 % |
| 5-10 % | QPSK | 1 | 0 % |

## 20261107T150357Z: 1202 bursts, 0 overloaded (header OK 0; header rate overloaded - %, clean 100 %); speed of the overloaded bursts p10/p50/p90 None km/h

Best mode excluded (field_check): 16-QAM 1/2 @28.3k 26.2 kbit/s; all bursts: 16-QAM 1/2 @28.3k 26.2 kbit/s

| modulation | header SINR bin dB | overloaded: bursts, PER | clean: bursts, PER |
|---|---|---|---|

| clip fraction | modulation | bursts | PER |
|---|---|---|---|
| 0 (none) | QPSK | 433 | 0 % |
| 0 (none) | 16-QAM | 438 | 24 % |
| 0 (none) | 64-QAM | 329 | 88 % |

## 20261101T143335Z: 1188 bursts, 0 overloaded (header OK 0; header rate overloaded - %, clean 99 %); speed of the overloaded bursts p10/p50/p90 None km/h

Best mode excluded (field_check): 16-QAM 2/3 @28.3k 26.9 kbit/s; all bursts: 16-QAM 2/3 @28.3k 26.9 kbit/s

| modulation | header SINR bin dB | overloaded: bursts, PER | clean: bursts, PER |
|---|---|---|---|

| clip fraction | modulation | bursts | PER |
|---|---|---|---|
| 0 (none) | QPSK | 428 | 3 % |
| 0 (none) | 16-QAM | 438 | 10 % |
| 0 (none) | 64-QAM | 316 | 26 % |

