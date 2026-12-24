# C++ demodulator core against the Python receiver (task 0075 item 3b)

Cases: 3,000 recordings (124,305,522 samples), 3,090 candidate groups compared. Wall time 199.9 s (15.007 cases/s on 2 jobs; CPU Python 349.8 s, C++ checker 48.6 s). Params {"cases": 3000, "chunk": 20, "seed": 75077, "jobs": 2}.

Result: **PASS** (failures: 0, cases with a failure: 0, checker errors: 0).

## Coverage

Kinds {"data": 2145, "ack": 418, "noise": 139, "two": 298}; scenarios {"STRESS": 423, "clean": 1642, "ALPINE": 935}; payload modes {"0": 256, "1": 213, "2": 232, "3": 239, "4": 232, "5": 220, "6": 178, "7": 229, "8": 246, "9": 232, "10": 238}; rates {"0": 1493, "1": 655, "2": 367}; bursts above 2048 B: 92; low-SNR cases 251; |CFO| above 5 kHz: 141.
Python bursts found 3090, headers accepted 2919, payload stages 2415, payloads with every CRC ok 1869; Python errors (case not compared): 0.

Counts compared: {"found": 3090, "header_ok": 2919, "header_failed": 171, "header_only": 504, "payload_decoded": 2415, "truncated": 0, "codewords": 3959, "codewords_ok": 3075, "user_bytes_compared": 802769, "clock_searched": 971, "no_python_burst": 0, "too_long": 0, "cw_both_fail": 884, "tie_skipped_groups": 0, "rounds_gt1": 187, "hdr_taps": [0, 1319, 0, 850, 0, 709, 0, 0, 0, 212], "pay_taps": [0, 569, 0, 972, 0, 463, 0, 0, 0, 411]}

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
 "cfo_hz": 2.41825e-06,
 "clock_cost_rel": 0.000452309,
 "hdr_sinr_db": 2.42204e-05,
 "hdr_sinr_train_db": 1.72879e-05,
 "hdr_z_rel_rms": 3.7219e-06,
 "pay_nv_rel": 4.36165e-05,
 "pay_sinr_db": 0.000173748,
 "pay_sinr_pilot_db": 0.000228776,
 "pay_sinr_train_db": 8.60024e-05,
 "pay_z_rel_rms": 1.28811e-05,
 "sfo_ppm": 0.00809082,
 "start_f": 7.08616e-05
}
```

