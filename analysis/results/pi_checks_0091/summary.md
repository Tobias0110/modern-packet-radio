# Task 0091: Pi checks (V.4 V3b cost, H.3 block 1024, H.4 hand-over and decode fit)

| variant | highest RT second (A1 0.95) | case | core 2 max | core 3 max | decode fraction max | data ok / sent | hand-over ms (air >= 100 ms) |
|---|---|---|---|---|---|---|---|
| v3b_on | 0.321 | 0:1:0 | 0.129 | 0.263 | 0.143 | 1098 / 1098 | 8.34 (1.6 .. 15.0, n 24) |
| v3b_off | 0.318 | 0:1:0 | 0.116 | 0.264 | 0.141 | 1098 / 1098 | 8.35 (1.7 .. 15.1, n 24) |
| blk1024 | 0.251 | 10:1:0 | 0.129 | 0.227 | 0.143 | 1098 / 1098 | 7.41 (6.3 .. 10.2, n 24) |

| decode fit | c0 fit ms | c1 ns per info bit | c2 us per symbol (rate 0 / 1 / 2) | rms | worst |
|---|---|---|---|---|---|
| v3b_on | 4.054 | 133.9 | 3.947 / 4.360 / 5.544 | 3.5 % | +11.2 % |
| v3b_off | 4.558 | 132.5 | 3.183 / 3.678 / 4.694 | 2.2 % | -9.1 % |

Hand-over term at scan 10 ms / 4096 (V3b on): 8.34 ms against 18.31 ms of task 0080 (-9.97 ms).
