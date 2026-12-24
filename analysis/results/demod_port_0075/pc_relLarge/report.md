# C++ demodulator core against the Python receiver (task 0075 item 3b)

Cases: 30 recordings (6,808,912 samples), 29 candidate groups compared. Wall time 12.7 s (2.372 cases/s on 2 jobs; CPU Python 21.1 s, C++ checker 2.7 s). Params {"cases": 30, "chunk": 5, "seed": 75200, "jobs": 2, "large": true}.

Result: **PASS** (failures: 0, cases with a failure: 0, checker errors: 0).

## Coverage

Kinds {"data": 30}; scenarios {"clean": 19, "ALPINE": 8, "STRESS": 3}; payload modes {"0": 4, "1": 1, "2": 1, "3": 3, "4": 1, "5": 3, "6": 3, "7": 6, "8": 2, "9": 4, "10": 2}; rates {"0": 24, "1": 6}; bursts above 2048 B: 30; low-SNR cases 2; |CFO| above 5 kHz: 2.
Python bursts found 29, headers accepted 29, payload stages 29, payloads with every CRC ok 23; Python errors (case not compared): 0.

Counts compared: {"found": 29, "header_ok": 29, "header_failed": 0, "header_only": 0, "payload_decoded": 29, "truncated": 0, "codewords": 363, "codewords_ok": 305, "user_bytes_compared": 145363, "clock_searched": 29, "no_python_burst": 0, "too_long": 0, "cw_both_fail": 58, "tie_skipped_groups": 0, "rounds_gt1": 0, "hdr_taps": [0, 6, 0, 10, 0, 10, 0, 0, 0, 3], "pay_taps": [0, 0, 0, 4, 0, 13, 0, 0, 0, 12]}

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
 "cfo_hz": 1.39567e-06,
 "clock_cost_rel": 8.30481e-05,
 "hdr_sinr_db": 8.70328e-06,
 "hdr_sinr_train_db": 5.45212e-06,
 "hdr_z_rel_rms": 1.37196e-06,
 "pay_nv_rel": 3.431e-06,
 "pay_sinr_db": 1.08525e-06,
 "pay_sinr_pilot_db": 2.24812e-06,
 "pay_sinr_train_db": 1.15596e-05,
 "pay_z_rel_rms": 0.0,
 "sfo_ppm": 9.68778e-05,
 "start_f": 2.51392e-05
}
```

