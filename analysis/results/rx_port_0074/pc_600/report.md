# C++ idle chain (fused filter, gates B and D, search) against the Python study code (task 0074 item 5)

Written for: the project owner and Matthias (review of the C++ port, task 0074).

Cases: 600 recordings (21,006,147 samples at 226.4 kS/s, {'noise': 172, 'two': 59, 'data': 220, 'ack': 149}), 2,131 power edges of the C++ chain (2,115 with a ranking and a gate evaluation or a let-through), 3,830 gate decisions (B and D), 1,915 full-search cells, candidates in Python (off / B / D) [411, 411, 411]. Wall time 27.1 s (22.17 cases/s on 3 jobs; CPU Python 25.8 s, C++ checker 49.4 s). Params {"cases": 600, "chunk": 20, "seed": 74005, "jobs": 3}.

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
| candidate_edge_label | 3 | 500.00 | 8.06e-08 | 0 |
| candidate_n0 | 0 | 0.00 | 0 | 0 |

Flips of kinds without a tie classification (ranking exists, gate statistic exists, cell exists): {"ranked": 0, "gate_statistic_present": 0, "cell_valid": 0}. Total flips (FAIL): 0 of 9,109 decisions (edges + gate decisions + candidates + full-search cells).

## Estimates (C++ float32 against Python float64) and the fused stream

Fused stream: largest error 2.27e-06 of the RMS per case (bound 1e-4). Gate statistic: largest relative error 8.77e-07 (bound 1e-3). Full-search rho: largest error 3.61e-07 (bound 1e-3); CFO 0 Hz (bound 6.91). Outside the bounds: {"gate_statistic": 0, "rho": 0, "cfo": 0, "fused_stream": 0}.

## Noise only: gate statistic and false-gate rate (against `docs/cpp-port/idle-load-0054.md` section 4: median 0.13-0.15, 99.9 % at 0.23-0.24)

1,203 gate evaluations in 54 s of white noise (23.44 power edges per s; the study: 25.1).

| | median | 99 % | 99.9 % | n |
|---|---:|---:|---:|---:|
| C++ (float32) | 0.144 | 0.202 | 0.216 | 1,203 |
| Python (float64) | 0.144 | 0.202 | 0.216 | 1,203 |

(0.002-wide bins: the value is the upper edge of the bin.)

| gate | false-pass rate C++ (noise edges passing) | Python | full searches per s of noise (edges that pass) | coarse maps per s (2-3 per search) |
|---|---:|---:|---:|---:|
| off | 1.0000 | 1.0000 | 23.347 | 57.291 |
| B (0.20) | 0.0108 | 0.0108 | 1.262 | 3.118 |
| D (0.17) | 0.0989 | 0.0989 | 3.229 | 8.222 |

The study (idle-load-0054.md section 1 and the sim-box table): 61 coarse searches per s without a gate, 0.85 with gate B, 6.6 with gate D (white noise through the receiver's path, 25 edges per s).

With bursts: gate pass rate of the ranked edges B 0.6657303370786517, D 0.7134831460674157 (Python B 0.6657303370786517, D 0.7134831460674157).

## Coverage

Cases: {"noise": 172, "two": 59, "data": 220, "ack": 149}; position of the burst: {"mid": 486, "end": 63, "start": 51} (start: power edge at decimated index 425-600, the gate map does not exist; end: stream cut 450-1300 samples after the first edge). Payload modes of data bursts: {"0": 16, "1": 25, "2": 25, "3": 17, "4": 27, "5": 36, "6": 25, "7": 29, "8": 28, "9": 27, "10": 20}. Bursts with |CFO| above 5 kHz: 24, Es/N0 below 3 dB: 167, edges 2131, ranked 2115.

