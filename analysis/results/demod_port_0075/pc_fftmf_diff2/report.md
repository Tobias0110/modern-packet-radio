# C++ demodulator core against the Python receiver (task 0075 item 3b)

Cases: 500 recordings (128,832,034 samples), 495 candidate groups compared. Wall time 258.7 s (1.933 cases/s on 2 jobs; CPU Python 477.3 s, C++ checker 31.7 s). Params {"cases": 500, "chunk": 10, "seed": 75031, "jobs": 2, "large": true}.

Result: **PASS** (failures: 0, cases with a failure: 0, checker errors: 0).

## Coverage

Kinds {"data": 500}; scenarios {"clean": 289, "ALPINE": 142, "STRESS": 69}; payload modes {"0": 44, "1": 44, "2": 41, "3": 46, "4": 52, "5": 50, "6": 44, "7": 59, "8": 37, "9": 43, "10": 40}; rates {"0": 351, "1": 149}; bursts above 2048 B: 500; low-SNR cases 42; |CFO| above 5 kHz: 17.
Python bursts found 495, headers accepted 490, payload stages 490, payloads with every CRC ok 358; Python errors (case not compared): 0.

Counts compared: {"found": 495, "header_ok": 490, "header_failed": 5, "header_only": 0, "payload_decoded": 490, "truncated": 0, "codewords": 5971, "codewords_ok": 4737, "user_bytes_compared": 2253488, "clock_searched": 490, "no_python_burst": 0, "too_long": 0, "cw_both_fail": 1234, "tie_skipped_groups": 0, "rounds_gt1": 7, "hdr_taps": [0, 143, 0, 161, 0, 152, 0, 0, 0, 39], "pay_taps": [0, 17, 0, 73, 0, 202, 0, 0, 0, 198]}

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
 "cfo_hz": 1.56839e-06,
 "clock_cost_rel": 0.000701066,
 "hdr_sinr_db": 1.62638e-05,
 "hdr_sinr_train_db": 1.78386e-05,
 "hdr_z_rel_rms": 1.66653e-06,
 "pay_nv_rel": 4.24512e-06,
 "pay_sinr_db": 1.52915e-05,
 "pay_sinr_pilot_db": 1.63484e-05,
 "pay_sinr_train_db": 6.30486e-05,
 "pay_z_rel_rms": 0.0,
 "sfo_ppm": 0.000274816,
 "start_f": 5.06836e-05
}
```

