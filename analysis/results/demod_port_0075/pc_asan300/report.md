# C++ demodulator core against the Python receiver (task 0075 item 3b)

Cases: 300 recordings (13,041,110 samples), 301 candidate groups compared. Wall time 17.7 s (16.934 cases/s on 4 jobs; CPU Python 39.1 s, C++ checker 25.5 s). Params {"cases": 300, "chunk": 10, "seed": 75031, "jobs": 4}.

Result: **PASS** (failures: 0, cases with a failure: 0, checker errors: 0).

## Coverage

Kinds {"data": 207, "ack": 50, "two": 27, "noise": 16}; scenarios {"clean": 152, "STRESS": 43, "ALPINE": 105}; payload modes {"0": 25, "1": 23, "2": 22, "3": 29, "4": 25, "5": 16, "6": 23, "7": 25, "8": 14, "9": 12, "10": 25}; rates {"0": 140, "1": 57, "2": 42}; bursts above 2048 B: 11; low-SNR cases 19; |CFO| above 5 kHz: 12.
Python bursts found 301, headers accepted 289, payload stages 228, payloads with every CRC ok 188; Python errors (case not compared): 0.

Counts compared: {"found": 301, "header_ok": 289, "header_failed": 12, "header_only": 61, "payload_decoded": 228, "truncated": 0, "codewords": 386, "codewords_ok": 321, "user_bytes_compared": 86506, "clock_searched": 96, "no_python_burst": 0, "too_long": 0, "cw_both_fail": 65, "tie_skipped_groups": 0, "rounds_gt1": 16, "hdr_taps": [0, 134, 0, 73, 0, 68, 0, 0, 0, 26], "pay_taps": [0, 62, 0, 73, 0, 52, 0, 0, 0, 41]}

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
 "cfo_hz": 1.22952e-06,
 "clock_cost_rel": 0.000262499,
 "hdr_sinr_db": 7.77154e-06,
 "hdr_sinr_train_db": 1.84768e-05,
 "hdr_z_rel_rms": 2.10752e-06,
 "pay_nv_rel": 7.04821e-06,
 "pay_sinr_db": 5.75006e-05,
 "pay_sinr_pilot_db": 4.25741e-05,
 "pay_sinr_train_db": 3.37832e-05,
 "pay_z_rel_rms": 9.53625e-06,
 "sfo_ppm": 0.00178495,
 "start_f": 4.6573e-05
}
```

