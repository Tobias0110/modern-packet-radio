# C++ burst search v2 and fine timing against the Python receiver (task 0073 item 5d)

Cases: 500,000 recordings (11,850,139,194 samples, 226.4 kS/s), 934,504 power edges, 484,537 candidates compared, 484,537 refines. Wall time 603.6 s (828.34 cases/s on 54 jobs; CPU Python 23695.1 s, C++ checker 8787.6 s). Params {"cases": 500000, "chunk": 20, "seed": 73005, "jobs": 54}.

Result: **FAIL** (cases with any difference: 1).

## Decision flips (integer decisions, must be 0)

| decision | cases with a difference |
|---|---|
| edges | 1 |
| candidate_count | 0 |
| candidate_edge | 0 |
| cell_count | 0 |
| cell_n0 | 0 |
| refine_start | 0 |
| refine_valid | 0 |

Documented near-ties (not flips): 1147 candidates whose best cell is identical but whose surviving power edge (and secondary cells) differ: the same cell was found from two edges and the merge rule compares two rho values that differ by rounding noise (1e-16 in Python, 1e-7 in float32); the edge is only a stored metric. Other float32 ties (not flips): 4 cells whose n0 differs from Python's but whose rho is equal within 1e-6 (two cells swap places, e.g. fine timing n-1 / n / n+1), 13 refines whose integer start differs by one sample with the same fractional start within 1e-3 (the correlation peak lies exactly between two samples, start_f = k + 0.5). Flip rate: 1 of 1,903,578 decisions (edges + candidates + refines) = 5.253265166964526e-07.

## Estimates (C++ float32 against Python float64)

Search CFO error (Hz, bound 6.91): max 6.909; rho error (bound 1e-3): max 8.45e-07; refine start_f error (bound 0.01 sample): max 0.000306, mean 1.1550338836945768e-05; refined CFO error (bound 0.5 Hz): max 4e-05.
Estimates outside the bound: {"cfo_estimate": 0, "rho_estimate": 0, "refine_start_f": 0, "refine_cfo": 0}.

| CFO error (Hz) | 0 | <1e-4 | <1e-3 | <1e-2 | <1e-1 | <1 | <6.91 | >=6.91 |
|---|---|---|---|---|---|---|---|---|
| search cells | 1450152 | 0 | 0 | 0 | 0 | 0 | 0 | 11 |
| refine | 0 | 484519 | 0 | 0 | 0 | 0 | 0 | 0 |

## Coverage

Kinds: {"ack": 140037, "data": 224999, "two": 74690, "noise": 60274}. Payload modes of data bursts: {"0": 27134, "1": 27541, "2": 27291, "3": 27048, "4": 27459, "5": 27250, "6": 27369, "7": 27095, "8": 26982, "9": 27387, "10": 27425}. Bursts with |CFO| above 5 kHz: 20796, Es/N0 below 3 dB: 172699, candidates: 484537.

MISMATCH MISMATCH case=193239 what=edges {"id": 193239, "kind": "ack", "seed": 1129867701, "lead": 2339, "cfo": -1455.411569067755, "sfo": -7.624609779130651, "esn0": 4.281227431532955, "gap_ms": 25.86710534258756, "n_noise": 24770, "bursts": [{"data": false, "mode": 6, "rate": 2, "n_user": 8, "src": "U", "dest": 54511, "seq": 18011, "user_seed": 4047713537}]}
