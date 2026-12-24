# C++ idle chain (fused filter, gates B and D, search) against the Python study code (task 0074 item 5)

Written for: the project owner and Matthias (review of the C++ port, task 0074).

Reused: `analysis/idle_load_0054.py` (fused front end, gates B / D, `search_edge`, `detect`, unchanged), `analysis/rx_v1_search.py` (`window_edges`, unchanged), the case generator of `analysis/rx_port_0073.py` (`draw_case`, `make_recording`), `modem/parallel.py`, `cpp/build.sh release`; the checker `cpp/tools/idle_port_check.cpp` shares the tie rule (`cpp/tools/tie_rule.h`) with `rx_port_check.cpp` (task 0073's differential, now classified by the same rule).

Cases: 12,000 recordings (427,303,032 samples at 226.4 kS/s, {'noise': 3627, 'two': 1439, 'data': 4244, 'ack': 2690}), 43,531 power edges of the C++ chain (42,946 with a ranking and a gate evaluation or a let-through), 78,412 gate decisions (B and D), 39,206 full-search cells, candidates in Python (off / B / D) [8243, 8234, 8243]. Wall time 509.6 s (23.55 cases/s on 3 jobs; CPU Python 511.2 s, C++ checker 1011.1 s). Params {"cases": 12000, "chunk": 25, "seed": 74005, "jobs": 3}.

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
| candidate_edge_label | 102 | 850.00 | 2.94e-07 | 0 |
| candidate_n0 | 0 | 0.00 | 0 | 0 |
| ranking | 0 | 0.00 | 0 | 0 |

`ranking`: the first two places of the hypothesis ranking (the hypotheses the search runs on; the decision variable is the score of the two hypotheses that swap) and the band hypothesis (not classifiable: a different band is a FAIL); the failures of this row include a ranking that exists in one language only. Everything downstream of an edge with a ranking tie is not compared (its statistic, gates, cell); candidate differences in a case with such an edge are counted as consequences: 0.

Flips of kinds without a tie classification (gate statistic exists, cell exists): {"gate_statistic_present": 0, "cell_valid": 0}. Total flips (FAIL): 0 of 185,869 decisions (edges + gate decisions + candidates + full-search cells).

## Estimates (C++ float32 against Python float64) and the fused stream

Fused stream: largest error 4.26e-06 of the RMS per case (bound 1e-4). Gate statistic: largest relative error 9.28e-07 (bound 1e-3). Full-search rho: largest error 5.23e-07 (bound 1e-3); CFO 0 Hz (bound 6.91). Outside the bounds: {"gate_statistic": 0, "rho": 0, "cfo": 0, "fused_stream": 0}.

## Noise only: gate statistic and false-gate rate (against `docs/cpp-port/idle-load-0054.md` section 4: median 0.13-0.15, 99.9 % at 0.23-0.24)

24,911 gate evaluations in 1119 s of white noise (23.37 power edges per s; the study: 25.1).

| | median | 99 % | 99.9 % | n |
|---|---:|---:|---:|---:|
| C++ (float32) | 0.144 | 0.204 | 0.234 | 24,911 |
| Python (float64) | 0.144 | 0.204 | 0.234 | 24,911 |

(0.002-wide bins: the value is the upper edge of the bin.)

| gate | false-pass rate C++ (noise edges passing) | Python | full searches per s of noise (edges that pass) | coarse maps per s (2-3 per search) |
|---|---:|---:|---:|---:|
| off | 1.0000 | 1.0000 | 23.226 | 57.021 |
| B (0.20) | 0.0129 | 0.0129 | 1.246 | 3.008 |
| D (0.17) | 0.1011 | 0.1011 | 3.211 | 8.035 |

The study (idle-load-0054.md section 1 and the sim-box table): 61 coarse searches per s without a gate, 0.85 with gate B, 6.6 with gate D (white noise through the receiver's path, 25 edges per s).

With bursts: gate pass rate of the ranked edges B 0.6714935292060161, D 0.7190626093039524 (Python B 0.6714935292060161, D 0.7190626093039524).

## Coverage

Cases: {"noise": 3627, "two": 1439, "data": 4244, "ack": 2690}; position of the burst: {"mid": 9442, "end": 1308, "start": 1250} (start: power edge at decimated index 425-600, the gate map does not exist; end: stream cut 450-1300 samples after the first edge). Payload modes of data bursts: {"0": 521, "1": 507, "2": 529, "3": 544, "4": 506, "5": 540, "6": 518, "7": 515, "8": 495, "9": 524, "10": 456}. Bursts with |CFO| above 5 kHz: 415, Es/N0 below 3 dB: 3294, edges 43531, ranked 42946.

