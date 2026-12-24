# C++ demodulator core against the Python receiver (task 0075 item 3b)

Cases: 2,000 recordings (80,019,854 samples), 2,040 candidate groups compared. Wall time 135.6 s (14.754 cases/s on 2 jobs; CPU Python 253.6 s, C++ checker 15.8 s). Params {"cases": 2000, "chunk": 10, "seed": 75031, "jobs": 2, "large": false}.

Result: **PASS** (failures: 0, cases with a failure: 0, checker errors: 0).

## Coverage

Kinds {"data": 1377, "ack": 322, "two": 200, "noise": 101}; scenarios {"clean": 1098, "ALPINE": 589, "STRESS": 313}; payload modes {"0": 127, "1": 149, "2": 137, "3": 149, "4": 161, "5": 124, "6": 152, "7": 167, "8": 170, "9": 152, "10": 134}; rates {"0": 941, "2": 270, "1": 411}; bursts above 2048 B: 50; low-SNR cases 166; |CFO| above 5 kHz: 86.
Python bursts found 2032, headers accepted 1914, payload stages 1528, payloads with every CRC ok 1194; Python errors (case not compared): 0.

Counts compared: {"found": 2032, "header_ok": 1914, "header_failed": 118, "header_only": 358, "payload_decoded": 1528, "truncated": 28, "codewords": 2429, "codewords_ok": 1930, "user_bytes_compared": 488301, "clock_searched": 617, "no_python_burst": 8, "too_long": 0, "cw_both_fail": 499, "tie_skipped_groups": 0, "rounds_gt1": 130, "hdr_taps": [0, 838, 0, 589, 0, 481, 0, 0, 0, 124], "pay_taps": [0, 346, 0, 633, 0, 273, 0, 0, 0, 276]}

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
 "cfo_hz": 1.67669e-06,
 "clock_cost_rel": 9.0809e-05,
 "hdr_sinr_db": 2.52791e-05,
 "hdr_sinr_train_db": 2.22198e-05,
 "hdr_z_rel_rms": 4.8384e-06,
 "pay_nv_rel": 2.17521e-05,
 "pay_sinr_db": 9.19806e-05,
 "pay_sinr_pilot_db": 9.47632e-05,
 "pay_sinr_train_db": 0.000137249,
 "pay_z_rel_rms": 1.36266e-05,
 "sfo_ppm": 0.00398421,
 "start_f": 8.84923e-05
}
```

