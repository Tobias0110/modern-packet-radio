# C++ demodulator core against the Python receiver (task 0075 item 3b)

Cases: 1,000,000 recordings (39,493,412,970 samples), 1,021,268 candidate groups compared. Wall time 4671.9 s (214.046 cases/s on 54 jobs; CPU Python 238571.7 s, C++ checker 13212.5 s). Params {"cases": 1000000, "chunk": 10, "seed": 75031, "jobs": 54, "large": false}.

Result: **PASS** (failures: 0, cases with a failure: 0, checker errors: 0).

## Coverage

Kinds {"data": 700497, "ack": 149622, "two": 99990, "noise": 49891}; scenarios {"clean": 550791, "ALPINE": 299119, "STRESS": 150090}; payload modes {"0": 74772, "1": 74441, "2": 74779, "3": 74825, "4": 74570, "5": 74637, "6": 74558, "7": 74200, "8": 74457, "9": 74518, "10": 74945}; rates {"0": 492904, "2": 123013, "1": 204785}; bursts above 2048 B: 24378; low-SNR cases 80110; |CFO| above 5 kHz: 44240.
Python bursts found 1018347, headers accepted 970588, payload stages 772523, payloads with every CRC ok 609171; Python errors (case not compared): 0.

Counts compared: {"found": 1018347, "header_ok": 970555, "header_failed": 47757, "header_only": 182089, "payload_decoded": 772498, "truncated": 15968, "codewords": 1223341, "codewords_ok": 957580, "user_bytes_compared": 237961231, "clock_searched": 311064, "no_python_burst": 2865, "too_long": 0, "cw_both_fail": 265761, "tie_skipped_groups": 54, "rounds_gt1": 56169, "hdr_taps": [0, 425594, 0, 285903, 0, 240757, 0, 0, 0, 66058], "pay_taps": [0, 173830, 0, 315245, 0, 151158, 0, 0, 0, 132249]}

## Failures (any mismatch not explained by a float tie)

| kind | failures |
|---|---:|
| clock_argmin | 0 |
| cpp_error | 0 |
| cw_ok | 0 |
| found | 0 |
| hdr_fields | 0 |
| hdr_ok | 0 |
| hdr_sinr | 0 |
| hdr_taps | 0 |
| hdr_z | 0 |
| pay_half | 0 |
| pay_ncw | 0 |
| pay_nv | 0 |
| pay_sinr | 0 |
| pay_status | 0 |
| pay_taps | 0 |
| pay_z | 0 |
| payload_ok | 0 |
| refine_cfo | 0 |
| refine_start | 0 |
| refine_start_f | 0 |
| sfo | 0 |
| sinr_pay | 0 |
| stage_ran | 0 |
| user_bytes | 0 |

## Float ties (cpp/tools/tie_rule.h; downstream of a tie is reported, not failed)

| kind | ties | largest relative difference | FAIL |
|---|---:|---:|---:|
| clock_cost_decision | 7 | 1.58e-05 | 0 |
| clock_grid_argmin | 4 | 2.79e-08 | 0 |
| clock_parabola | 3 | 0.00548 | 0 |
| decode_quant_edge | 1 | 1.21e-05 | 0 |
| global_argmax | 11 | 1.31e-09 | 0 |
| half_window | 0 | 0 | 0 |
| ramp_argmax | 0 | 0 | 0 |
| refine_start | 21 | 8.21e-09 | 0 |
| static_local | 1 | 4.35e-07 | 0 |
| tap_select | 6 | 8.35e-06 | 0 |

## Largest errors (C++ float32 against Python float64)

```
{
 "cfo_hz": 2.96482e-05,
 "clock_cost_rel": 0.173395,
 "hdr_sinr_db": 7.70534e-05,
 "hdr_sinr_train_db": 0.039584,
 "hdr_z_rel_rms": 0.0449268,
 "pay_nv_rel": 0.0148858,
 "pay_sinr_db": 0.000762732,
 "pay_sinr_pilot_db": 0.0024397,
 "pay_sinr_train_db": 0.0197303,
 "pay_z_rel_rms": 0.00277156,
 "sfo_ppm": 0.0821696,
 "start_f": 0.000501786
}
```

