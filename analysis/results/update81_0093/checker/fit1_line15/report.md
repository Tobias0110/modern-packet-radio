# C++ demodulator core against the Python receiver (task 0075 item 3b)

Cases: 3,000 recordings (118,599,364 samples), 3,033 candidate groups compared. Wall time 17.7 s (169.029 cases/s on 54 jobs; CPU Python 735.9 s, C++ checker 28.2 s). Params {"cases": 3000, "chunk": 20, "seed": 75077, "jobs": 54, "large": false, "dc_fit": true, "rx_line_dbc": "-15"}.

Result: **PASS** (failures: 0, cases with a failure: 0, checker errors: 0).

## Coverage

Kinds {"data": 2144, "ack": 427, "two": 282, "noise": 147}; scenarios {"STRESS": 467, "clean": 1656, "ALPINE": 877}; payload modes {"0": 217, "1": 212, "2": 231, "3": 243, "4": 220, "5": 216, "6": 196, "7": 238, "8": 258, "9": 206, "10": 264}; rates {"0": 1466, "1": 637, "2": 398}; bursts above 2048 B: 68; low-SNR cases 243; |CFO| above 5 kHz: 128.
Python bursts found 3019, headers accepted 2885, payload stages 2349, payloads with every CRC ok 1828; Python errors (case not compared): 0; of their 0 groups the C++ receiver ran too: 0 ended in one of the five not-decodable causes (HEADER_EQ_NOT_TRAINABLE, HEADER_POSITIONS_OUTSIDE, PAYLOAD_EQ_NOT_TRAINABLE, PAYLOAD_CLOCK_NOT_ESTIMABLE, PAYLOAD_POSITIONS_OUTSIDE; task 0089 A.3) or an erased codeword (counted as equal, a recorded deviation), 0 in another status (listed in the checker output, not a failure). C++ status of these groups: {}.

Counts compared: {"found": 3019, "header_ok": 2885, "header_failed": 134, "header_only": 489, "payload_decoded": 2349, "truncated": 47, "codewords": 3701, "codewords_ok": 2867, "user_bytes_compared": 707694, "clock_searched": 937, "no_python_burst": 13, "too_long": 0, "cw_both_fail": 834, "tie_skipped_groups": 0, "rounds_gt1": 157, "hdr_taps": [0, 1096, 0, 541, 0, 307, 0, 0, 0, 1075], "pay_taps": [0, 530, 0, 977, 0, 462, 0, 0, 0, 380]}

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
 "cfo_hz": 2.05536e-06,
 "clock_cost_rel": 0.000672371,
 "hdr_sinr_db": 2.04049e-05,
 "hdr_sinr_train_db": 2.31978e-05,
 "hdr_z_rel_rms": 3.23049e-06,
 "pay_nv_rel": 2.95127e-05,
 "pay_sinr_db": 0.000118125,
 "pay_sinr_pilot_db": 0.000124783,
 "pay_sinr_train_db": 4.78597e-05,
 "pay_z_rel_rms": 1.30633e-05,
 "sfo_ppm": 0.0061012,
 "start_f": 8.73326e-05
}
```

