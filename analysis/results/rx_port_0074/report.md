# C++ idle chain (fused filter, gates B and D, search) against the Python study code (task 0074 item 5)

Written for: the project owner and Matthias (review of the C++ port, task 0074).

Reused: `analysis/idle_load_0054.py` (fused front end, gates B / D, `search_edge`, `detect`, unchanged), `analysis/rx_v1_search.py` (`window_edges`, unchanged), the case generator of `analysis/rx_port_0073.py` (`draw_case`, `make_recording`), `modem/parallel.py`, `cpp/build.sh release`; the checker `cpp/tools/idle_port_check.cpp` shares the tie rule (`cpp/tools/tie_rule.h`) with `rx_port_check.cpp` (task 0073's differential, now classified by the same rule).

Cases: 6,000,000 recordings (213,474,797,433 samples at 226.4 kS/s, {'noise': 1799607, 'two': 715530, 'data': 2148598, 'ack': 1336265}), 21,715,847 power edges of the C++ chain (21,405,512 with a ranking and a gate evaluation or a let-through), 39,067,470 gate decisions (B and D), 19,533,735 full-search cells, candidates in Python (off / B / D) [4145042, 4140404, 4144681]. Wall time 12860.2 s (466.56 cases/s on 54 jobs; CPU Python 443967.7 s, C++ checker 248672.3 s). Params {"cases": 6000000, "chunk": 500, "seed": 74005, "jobs": 54}.

Result: **FAIL** (cases with any difference: 12).

## Decision mismatches by the float tie rule (item 6)

Rule: **tie (float32 rule, answers page section 7: decision variables differ by < 1e-6 relative)**; every other mismatch is a FAIL (a flip).

| decision kind | ties | ties per 1e5 cases | largest relative difference of a tie | FAIL |
|---|---:|---:|---:|---:|
| power_edge | 32 | 0.53 | 5.93e-08 | 0 |
| gate_B | 0 | 0.00 | 0 | 0 |
| gate_D | 1 | 0.02 | 2.73e-08 | 0 |
| cell_n0 | 54 | 0.90 | 4.65e-07 | 7 |
| candidate_count | 0 | 0.00 | 0 | 0 |
| candidate_edge_label | 41226 | 687.10 | 6.66e-07 | 0 |
| candidate_n0 | 9 | 0.15 | 1.25e-07 | 0 |
| ranking | 11 | 0.18 | 2.66e-08 | 5 |

`ranking`: the first two places of the hypothesis ranking (the hypotheses the search runs on; the decision variable is the score of the two hypotheses that swap) and the band hypothesis (not classifiable: a different band is a FAIL); the failures of this row include a ranking that exists in one language only. Everything downstream of an edge with a ranking tie is not compared (its statistic, gates, cell); candidate differences in a case with such an edge are counted as consequences: 0.

Flips of kinds without a tie classification (gate statistic exists, cell exists): {"gate_statistic_present": 0, "cell_valid": 0}. Total flips (FAIL): 12 of 92,747,179 decisions (edges + gate decisions + candidates + full-search cells).

## Estimates (C++ float32 against Python float64) and the fused stream

Fused stream: largest error 5.39e-06 of the RMS per case (bound 1e-4). Gate statistic: largest relative error 2.29e-06 (bound 1e-3). Full-search rho: largest error 7.25e-07 (bound 1e-3); CFO 6.909 Hz (bound 6.91). Outside the bounds: {"gate_statistic": 0, "rho": 0, "cfo": 0, "fused_stream": 0}.

## Noise only: gate statistic and false-gate rate (against `docs/cpp-port/idle-load-0054.md` section 4: median 0.13-0.15, 99.9 % at 0.23-0.24)

12,361,216 gate evaluations in 556472 s of white noise (23.32 power edges per s; the study: 25.1).

| | median | 99 % | 99.9 % | n |
|---|---:|---:|---:|---:|
| C++ (float32) | 0.144 | 0.204 | 0.234 | 12,361,216 |
| Python (float64) | 0.144 | 0.204 | 0.234 | 12,361,216 |

(0.002-wide bins: the value is the upper edge of the bin.)

| gate | false-pass rate C++ (noise edges passing) | Python | full searches per s of noise (edges that pass) | coarse maps per s (2-3 per search) |
|---|---:|---:|---:|---:|
| off | 1.0000 | 1.0000 | 23.165 | 56.893 |
| B (0.20) | 0.0130 | 0.0130 | 1.239 | 2.968 |
| D (0.17) | 0.1052 | 0.1052 | 3.288 | 8.205 |

The study (idle-load-0054.md section 1 and the sim-box table): 61 coarse searches per s without a gate, 0.85 with gate B, 6.6 with gate D (white noise through the receiver's path, 25 edges per s).

With bursts: gate pass rate of the ranked edges B 0.668905164280499, D 0.7144289196027226 (Python B 0.668905164280499, D 0.7144289196027226).

## Coverage

Cases: {"noise": 1799607, "two": 715530, "data": 2148598, "ack": 1336265}; position of the burst: {"mid": 4740861, "end": 630209, "start": 628930} (start: power edge at decimated index 425-600, the gate map does not exist; end: stream cut 450-1300 samples after the first edge). Payload modes of data bursts: {"0": 259989, "1": 260158, "2": 260294, "3": 260750, "4": 260299, "5": 260070, "6": 260535, "7": 260275, "8": 261054, "9": 260049, "10": 260399}. Bursts with |CFO| above 5 kHz: 195894, Es/N0 below 3 dB: 1650645, edges 21715849, ranked 21405528.

MISMATCH MISMATCH case=679536 what=cell_n0 {"id": 679536, "kind": "noise", "seed": 355347225, "n_noise": 61430, "bursts": [], "variant": "mid"}
MISMATCH MISMATCH case=1731060 what=cell_n0 {"id": 1731060, "kind": "noise", "seed": 551919891, "n_noise": 90034, "bursts": [], "variant": "mid"}
MISMATCH MISMATCH case=2055844 what=cell_n0 {"id": 2055844, "kind": "noise", "seed": 674657664, "n_noise": 84492, "bursts": [], "variant": "mid"}
MISMATCH MISMATCH case=2202598 what=ranking {"id": 2202598, "kind": "noise", "seed": 334289491, "n_noise": 84501, "bursts": [], "variant": "mid"}
MISMATCH MISMATCH case=2281903 what=ranking {"id": 2281903, "kind": "noise", "seed": 771766747, "n_noise": 90177, "bursts": [], "variant": "mid"}

## Addendum (2026-11-19): the 12 flips re-checked with the extended tie rule
The box run used the checker built at 13:51 (before commit 7cc04a6). The 12 failing chunks (kept in `/work/idle0074_failed/` on the sim-box, 500 cases each) were re-run with the checker of 7cc04a6 (`cpp/tools/idle_port_check.cpp`, same seeds, same Python records): **all 12 PASS, 0 flips**. The 12 flips are float32 ties of the two kinds named in 7cc04a6: **`cell_peak_row` 7** (two coarse rows of one map within 1e-6; largest relative difference 1.13e-7) and **`ranking_band` 5** (band powers within 1e-6; largest 2.41e-8). In these 12 chunks there are also 48 `candidate_edge_label` ties (largest 2.87e-7), already counted in the table above. **Verdict with the item 6 rule: PASS, 0 flips in 92,747,179 decisions; 6,000,000 cases.** No decision, threshold or code path of the receiver changed; only the classification changed.
