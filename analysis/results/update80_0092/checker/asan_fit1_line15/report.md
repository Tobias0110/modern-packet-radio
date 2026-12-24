# C++ demodulator core against the Python receiver (task 0075 item 3b)

Cases: 300 recordings (11,033,575 samples), 301 candidate groups compared. Wall time 3.7 s (80.808 cases/s on 54 jobs; CPU Python 57.9 s, C++ checker 8.4 s). Params {"cases": 300, "chunk": 10, "seed": 75078, "jobs": 54, "large": false, "dc_fit": true, "rx_line_dbc": "-15"}.

Result: **PASS** (failures: 0, cases with a failure: 0, checker errors: 0).

## Coverage

Kinds {"data": 212, "ack": 45, "two": 27, "noise": 16}; scenarios {"STRESS": 45, "ALPINE": 79, "clean": 176}; payload modes {"0": 23, "1": 20, "2": 25, "3": 24, "4": 20, "5": 18, "6": 23, "7": 28, "8": 21, "9": 22, "10": 26}; rates {"0": 142, "1": 66, "2": 42}; bursts above 2048 B: 4; low-SNR cases 19; |CFO| above 5 kHz: 16.
Python bursts found 299, headers accepted 283, payload stages 232, payloads with every CRC ok 198; Python errors (case not compared): 0; of their 0 groups the C++ receiver ran too: 0 ended in one of the five not-decodable causes (HEADER_EQ_NOT_TRAINABLE, HEADER_POSITIONS_OUTSIDE, PAYLOAD_EQ_NOT_TRAINABLE, PAYLOAD_CLOCK_NOT_ESTIMABLE, PAYLOAD_POSITIONS_OUTSIDE; task 0089 A.3) or an erased codeword (counted as equal, a recorded deviation), 0 in another status (listed in the checker output, not a failure). C++ status of these groups: {}.

Counts compared: {"found": 299, "header_ok": 283, "header_failed": 16, "header_only": 45, "payload_decoded": 232, "truncated": 6, "codewords": 329, "codewords_ok": 283, "user_bytes_compared": 62690, "clock_searched": 83, "no_python_burst": 1, "too_long": 0, "cw_both_fail": 46, "tie_skipped_groups": 0, "rounds_gt1": 17, "hdr_taps": [0, 111, 0, 52, 0, 23, 0, 0, 0, 113], "pay_taps": [0, 50, 0, 96, 0, 49, 0, 0, 0, 37]}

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
| decode_quant_edge | 0 | 0 | 0 |
| global_argmax | 0 | 0 | 0 |
| half_window | 0 | 0 | 0 |
| ramp_argmax | 0 | 0 | 0 |
| refine_start | 0 | 0 | 0 |
| static_local | 0 | 0 | 0 |
| tap_select | 0 | 0 | 0 |

## Largest errors (C++ float32 against Python float64)

```
{
 "cfo_hz": 2.43076e-06,
 "clock_cost_rel": 1.6955e-05,
 "hdr_sinr_db": 6.42852e-06,
 "hdr_sinr_train_db": 1.22176e-05,
 "hdr_z_rel_rms": 2.19874e-06,
 "pay_nv_rel": 3.04276e-05,
 "pay_sinr_db": 3.83766e-05,
 "pay_sinr_pilot_db": 0.000139615,
 "pay_sinr_train_db": 4.16553e-05,
 "pay_z_rel_rms": 6.08774e-06,
 "sfo_ppm": 0.00354724,
 "start_f": 4.09623e-05
}
```

