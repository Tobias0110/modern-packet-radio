# C++ demodulator core against the Python receiver (task 0075 item 3b)

Cases: 3,000 recordings (118,599,364 samples), 3,037 candidate groups compared. Wall time 17.1 s (175.678 cases/s on 54 jobs; CPU Python 707.6 s, C++ checker 26.5 s). Params {"cases": 3000, "chunk": 20, "seed": 75077, "jobs": 54, "large": false, "dc_fit": false, "rx_line_dbc": null}.

Result: **PASS** (failures: 0, cases with a failure: 0, checker errors: 0).

## Coverage

Kinds {"data": 2144, "ack": 427, "two": 282, "noise": 147}; scenarios {"STRESS": 467, "clean": 1656, "ALPINE": 877}; payload modes {"0": 217, "1": 212, "2": 231, "3": 243, "4": 220, "5": 216, "6": 196, "7": 238, "8": 258, "9": 206, "10": 264}; rates {"0": 1466, "1": 637, "2": 398}; bursts above 2048 B: 68; low-SNR cases 243; |CFO| above 5 kHz: 128.
Python bursts found 3023, headers accepted 2910, payload stages 2359, payloads with every CRC ok 1848; Python errors (case not compared): 0; of their 0 groups the C++ receiver ran too: 0 ended in one of the five not-decodable causes (HEADER_EQ_NOT_TRAINABLE, HEADER_POSITIONS_OUTSIDE, PAYLOAD_EQ_NOT_TRAINABLE, PAYLOAD_CLOCK_NOT_ESTIMABLE, PAYLOAD_POSITIONS_OUTSIDE; task 0089 A.3) or an erased codeword (counted as equal, a recorded deviation), 0 in another status (listed in the checker output, not a failure). C++ status of these groups: {}.

Counts compared: {"found": 3023, "header_ok": 2910, "header_failed": 113, "header_only": 503, "payload_decoded": 2359, "truncated": 48, "codewords": 3720, "codewords_ok": 2889, "user_bytes_compared": 711727, "clock_searched": 940, "no_python_burst": 13, "too_long": 0, "cw_both_fail": 831, "tie_skipped_groups": 1, "rounds_gt1": 134, "hdr_taps": [0, 1173, 0, 878, 0, 737, 0, 0, 0, 235], "pay_taps": [0, 514, 0, 951, 0, 481, 0, 0, 0, 413]}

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
| tap_select | 1 | 3.74e-07 | 0 |

## Largest errors (C++ float32 against Python float64)

```
{
 "cfo_hz": 1.84497e-06,
 "clock_cost_rel": 0.000128396,
 "hdr_sinr_db": 3.38517e-05,
 "hdr_sinr_train_db": 2.90098e-05,
 "hdr_z_rel_rms": 3.22091e-06,
 "pay_nv_rel": 0.0449503,
 "pay_sinr_db": 0.000133711,
 "pay_sinr_pilot_db": 0.0680503,
 "pay_sinr_train_db": 0.000795425,
 "pay_z_rel_rms": 0.0126567,
 "sfo_ppm": 0.00426022,
 "start_f": 6.0383e-05
}
```

