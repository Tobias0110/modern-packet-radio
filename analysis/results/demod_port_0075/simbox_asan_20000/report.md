# C++ demodulator core against the Python receiver (task 0075 item 3b)

Cases: 20,000 recordings (799,450,884 samples), 20,507 candidate groups compared. Wall time 111.1 s (180.014 cases/s on 54 jobs; CPU Python 4828.9 s, C++ checker 1033.1 s). Params {"cases": 20000, "chunk": 10, "seed": 75031, "jobs": 54, "large": false}.

Result: **PASS** (failures: 0, cases with a failure: 0, checker errors: 0).

## Coverage

Kinds {"data": 13925, "ack": 3021, "two": 2061, "noise": 993}; scenarios {"clean": 11032, "ALPINE": 5915, "STRESS": 3053}; payload modes {"0": 1484, "1": 1434, "2": 1507, "3": 1541, "4": 1488, "5": 1518, "6": 1482, "7": 1466, "8": 1518, "9": 1532, "10": 1477}; rates {"0": 9831, "2": 2497, "1": 4119}; bursts above 2048 B: 510; low-SNR cases 1529; |CFO| above 5 kHz: 906.
Python bursts found 20450, headers accepted 19469, payload stages 15491, payloads with every CRC ok 12199; Python errors (case not compared): 0.

Counts compared: {"found": 20450, "header_ok": 19467, "header_failed": 981, "header_only": 3680, "payload_decoded": 15489, "truncated": 298, "codewords": 24860, "codewords_ok": 19549, "user_bytes_compared": 4952676, "clock_searched": 6223, "no_python_burst": 56, "too_long": 0, "cw_both_fail": 5311, "tie_skipped_groups": 3, "rounds_gt1": 1163, "hdr_taps": [0, 8505, 0, 5793, 0, 4855, 0, 0, 0, 1295], "pay_taps": [0, 3478, 0, 6293, 0, 3031, 0, 0, 0, 2687]}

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
| clock_cost_decision | 0 | 0 | 0 |
| clock_grid_argmin | 0 | 0 | 0 |
| clock_parabola | 0 | 0 | 0 |
| decode_quant_edge | 1 | 1.21e-05 | 0 |
| global_argmax | 1 | 3.54e-11 | 0 |
| half_window | 0 | 0 | 0 |
| ramp_argmax | 0 | 0 | 0 |
| refine_start | 1 | 1.86e-09 | 0 |
| static_local | 0 | 0 | 0 |
| tap_select | 0 | 0 | 0 |

## Largest errors (C++ float32 against Python float64)

```
{
 "cfo_hz": 4.9218e-06,
 "clock_cost_rel": 0.000534091,
 "hdr_sinr_db": 5.40146e-05,
 "hdr_sinr_train_db": 4.64757e-05,
 "hdr_z_rel_rms": 0.0120988,
 "pay_nv_rel": 4.95544e-05,
 "pay_sinr_db": 0.000234014,
 "pay_sinr_pilot_db": 0.000392062,
 "pay_sinr_train_db": 0.000143541,
 "pay_z_rel_rms": 4.08337e-05,
 "sfo_ppm": 0.00779602,
 "start_f": 0.000190008
}
```

