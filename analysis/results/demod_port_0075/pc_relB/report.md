# C++ demodulator core against the Python receiver (task 0075 item 3b)

Cases: 2,500 recordings (98,459,196 samples), 2,565 candidate groups compared. Wall time 159.9 s (15.63 cases/s on 2 jobs; CPU Python 279.1 s, C++ checker 38.2 s). Params {"cases": 2500, "chunk": 20, "seed": 75123, "jobs": 2, "large": false}.

Result: **PASS** (failures: 0, cases with a failure: 0, checker errors: 0).

## Coverage

Kinds {"two": 269, "data": 1718, "ack": 383, "noise": 130}; scenarios {"ALPINE": 764, "clean": 1343, "STRESS": 393}; payload modes {"0": 192, "1": 187, "2": 193, "3": 197, "4": 194, "5": 189, "6": 170, "7": 170, "8": 184, "9": 169, "10": 188}; rates {"0": 1229, "1": 506, "2": 298}; bursts above 2048 B: 56; low-SNR cases 211; |CFO| above 5 kHz: 106.
Python bursts found 2559, headers accepted 2439, payload stages 1904, payloads with every CRC ok 1497; Python errors (case not compared): 0.

Counts compared: {"found": 2559, "header_ok": 2439, "header_failed": 120, "header_only": 492, "payload_decoded": 1904, "truncated": 43, "codewords": 2974, "codewords_ok": 2359, "user_bytes_compared": 585478, "clock_searched": 771, "no_python_burst": 6, "too_long": 0, "cw_both_fail": 615, "tie_skipped_groups": 0, "rounds_gt1": 149, "hdr_taps": [0, 1086, 0, 729, 0, 592, 0, 0, 0, 152], "pay_taps": [0, 434, 0, 759, 0, 368, 0, 0, 0, 343]}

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
| clock_grid_argmin | 0 | 0 | 0 |
| decode_quant_edge | 0 | 0 | 0 |
| half_window | 0 | 0 | 0 |
| refine_start | 0 | 0 | 0 |
| static_local | 0 | 0 | 0 |
| tap_select | 0 | 0 | 0 |

## Largest errors (C++ float32 against Python float64)

```
{
 "cfo_hz": 2.22808e-06,
 "clock_cost_rel": 0.000819432,
 "hdr_sinr_db": 2.08625e-05,
 "hdr_sinr_train_db": 4.43863e-05,
 "hdr_z_rel_rms": 1.12533e-05,
 "pay_nv_rel": 2.67837e-05,
 "pay_sinr_db": 0.000264828,
 "pay_sinr_pilot_db": 0.000262357,
 "pay_sinr_train_db": 7.08148e-05,
 "pay_z_rel_rms": 0.000101128,
 "sfo_ppm": 0.00276395,
 "start_f": 0.000180216
}
```

