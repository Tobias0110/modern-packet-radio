# C++ idle chain (fused filter, gates B and D, search) against the Python study code (task 0074 item 5)

the project owner and Matthias

Reused: `analysis/idle_load_0054.py` (fused front end, gates B / D, `search_edge`, `detect`, unchanged), `analysis/rx_v1_search.py` (`window_edges`, unchanged), the case generator of `analysis/rx_port_0073.py` (`draw_case`, `make_recording`), `modem/parallel.py`, `cpp/build.sh release`; the checker `cpp/tools/idle_port_check.cpp` shares the tie rule (`cpp/tools/tie_rule.h`) with `rx_port_check.cpp` (task 0073's differential, now classified by the same rule).

Cases: 5,000 recordings (177,855,879 samples at 226.4 kS/s, {'data': 1764, 'ack': 1158, 'noise': 1498, 'two': 580}), 18,072 power edges of the C++ chain (17,813 with a ranking and a gate evaluation or a let-through), 32,498 gate decisions (B and D), 16,249 full-search cells, candidates in Python (off / B / D) [3422, 3420, 3422]. Wall time 1572.6 s (3.18 cases/s on 2 jobs; CPU Python 205.9 s, C++ checker 2905.3 s). Params {"cases": 5000, "chunk": 250, "seed": 74099, "jobs": 2}.

Result: **PASS** (cases with any difference: 0).

## Decision mismatches by the float tie rule (item 6)

Rule: **tie (float32 rule, answers page section 7: decision variables differ by < 1e-6 relative)**; every other mismatch is a FAIL (a flip).

| decision kind | ties | ties per 1e5 cases | largest relative difference of a tie | FAIL |
|---|---:|---:|---:|---:|
| power_edge | 0 | 0.00 | 0 | 0 |
| gate_B | 0 | 0.00 | 0 | 0 |
| gate_D | 0 | 0.00 | 0 | 0 |
| cell_n0 | 0 | 0.00 | 0 | 0 |
| candidate_count | 0 | 0.00 | 0 | 0 |
| candidate_edge_label | 39 | 780.00 | 2.54e-07 | 0 |
| candidate_n0 | 0 | 0.00 | 0 | 0 |
| ranking | 0 | 0.00 | 0 | 0 |

`ranking`: the first two places of the hypothesis ranking (the hypotheses the search runs on; the decision variable is the score of the two hypotheses that swap) and the band hypothesis (not classifiable: a different band is a FAIL); the failures of this row include a ranking that exists in one language only. Everything downstream of an edge with a ranking tie is not compared (its statistic, gates, cell); candidate differences in a case with such an edge are counted as consequences: 0.

Flips of kinds without a tie classification (gate statistic exists, cell exists): {"gate_statistic_present": 0, "cell_valid": 0}. Total flips (FAIL): 0 of 77,083 decisions (edges + gate decisions + candidates + full-search cells).

## Estimates (C++ float32 against Python float64) and the fused stream

Fused stream: largest error 1.52e-06 of the RMS per case (bound 1e-4). Gate statistic: largest relative error 6.8e-07 (bound 1e-3). Full-search rho: largest error 4.36e-07 (bound 1e-3); CFO 0 Hz (bound 6.91). Outside the bounds: {"gate_statistic": 0, "rho": 0, "cfo": 0, "fused_stream": 0}.

## Noise only: gate statistic and false-gate rate (against `docs/cpp-port/idle-load-0054.md` section 4: median 0.13-0.15, 99.9 % at 0.23-0.24)

10,309 gate evaluations in 464 s of white noise (23.35 power edges per s; the study: 25.1).

| | median | 99 % | 99.9 % | n |
|---|---:|---:|---:|---:|
| C++ (float32) | 0.144 | 0.208 | 0.238 | 10,309 |
| Python (float64) | 0.144 | 0.208 | 0.238 | 10,309 |

(0.002-wide bins: the value is the upper edge of the bin.)

| gate | false-pass rate C++ (noise edges passing) | Python | full searches per s of noise (edges that pass) | coarse maps per s (2-3 per search) |
|---|---:|---:|---:|---:|
| off | 1.0000 | 1.0000 | 23.214 | 56.936 |
| B (0.20) | 0.0155 | 0.0155 | 1.345 | 3.232 |
| D (0.17) | 0.1109 | 0.1109 | 3.463 | 8.66 |

The study (idle-load-0054.md section 1 and the sim-box table): 61 coarse searches per s without a gate, 0.85 with gate B, 6.6 with gate D (white noise through the receiver's path, 25 edges per s).

With bursts: gate pass rate of the ranked edges B 0.6705387205387205, D 0.7151515151515152 (Python B 0.6705387205387205, D 0.7151515151515152).

## Coverage

Cases: {"data": 1764, "ack": 1158, "noise": 1498, "two": 580}; position of the burst: {"mid": 3962, "start": 501, "end": 537} (start: power edge at decimated index 425-600, the gate map does not exist; end: stream cut 450-1300 samples after the first edge). Payload modes of data bursts: {"0": 216, "1": 218, "2": 215, "3": 214, "4": 208, "5": 230, "6": 219, "7": 219, "8": 162, "9": 212, "10": 224}. Bursts with |CFO| above 5 kHz: 152, Es/N0 below 3 dB: 1368, edges 18072, ranked 17813.

