# Wrapping Viterbi metrics: bound and extreme-input test (task 0068 item 1)

Codewords: 11,000,000 (K = 4000 info bits + 6 tail, 4006 steps), wall time 1382.3 s, params {"codewords_per_cell": 100000, "chunk": 5000, "seed": 68001, "jobs": 54, "init_pen": 16384}.

Result: **PASS**. Mismatch counts (sum of decision words, bits from state 0, bits from best state, final metrics): WRAP16 0, NORM every step 0, NORM every 32 steps 0. Saturation events of the normalising variants: 0 / 0 codewords.

## Bound per mode (soft values int8 +-127, branch metric = 2 x float metric)

Spread (max - min path metric, t >= 6) <= sum over 6 = K-1 consecutive steps of the branch-metric range (2 (|a|+|b|) <= 508 unpunctured, 254 per kept value); the wrapping compare needs |c1 - c0| < 2^15, c1 - c0 <= spread + one branch range (+ 16384 start penalty of the unreachable states in the first 6 steps).

| mode | kept values / 6 steps | spread bound | compare bound (late / early) | signed bits needed (late / incl. start penalty) | headroom vs 2^15 | max spread seen | seen / bound | max compare seen |
|---|---|---|---|---|---|---|---|---|
| QPSK 1/2 | 12 | 3048 | 3556 / 19940 | 13 / 16 | x1.64 | 2802 | 0.919 | 2550 (all steps 17408) |
| QPSK 2/3 | 9 | 2286 | 2794 / 19178 | 13 / 16 | x1.71 | 2048 | 0.896 | 2048 (all steps 17152) |
| QPSK 3/4 | 8 | 2032 | 2540 / 18924 | 13 / 16 | x1.73 | 1792 | 0.882 | 1792 (all steps 17150) |
| QPSK 5/6 | 8 | 2032 | 2540 / 18924 | 13 / 16 | x1.73 | 1792 | 0.882 | 1536 (all steps 17152) |
| 16-QAM 1/2 | 12 | 3048 | 3556 / 19940 | 13 / 16 | x1.64 | 2808 | 0.921 | 2554 (all steps 17408) |
| 16-QAM 2/3 | 9 | 2286 | 2794 / 19178 | 13 / 16 | x1.71 | 2048 | 0.896 | 2048 (all steps 17152) |
| 16-QAM 3/4 | 8 | 2032 | 2540 / 18924 | 13 / 16 | x1.73 | 1792 | 0.882 | 1792 (all steps 17150) |
| 16-QAM 5/6 | 8 | 2032 | 2540 / 18924 | 13 / 16 | x1.73 | 1792 | 0.882 | 1536 (all steps 17152) |
| 64-QAM 2/3 | 9 | 2286 | 2794 / 19178 | 13 / 16 | x1.71 | 2048 | 0.896 | 2048 (all steps 17152) |
| 64-QAM 3/4 | 8 | 2032 | 2540 / 18924 | 13 / 16 | x1.73 | 1792 | 0.882 | 1792 (all steps 17150) |
| 64-QAM 5/6 | 8 | 2032 | 2540 / 18924 | 13 / 16 | x1.73 | 1792 | 0.882 | 1536 (all steps 17152) |

## Per class (all modes together)

| class | codewords | WRAP mismatches | NORM1 | NORM32 | REF decode errors |
|---|---|---|---|---|---|
| alt | 1,100,000 | 0 | 0 | 0 | 1,100,000 |
| zero | 1,100,000 | 0 | 0 | 0 | 1,100,000 |
| wrong | 1,100,000 | 0 | 0 | 0 | 1,100,000 |
| right | 1,100,000 | 0 | 0 | 0 | 0 |
| erase | 1,100,000 | 0 | 0 | 0 | 1,100,000 |
| segment | 1,100,000 | 0 | 0 | 0 | 1,100,000 |
| uniform | 1,100,000 | 0 | 0 | 0 | 1,100,000 |
| randsign | 1,100,000 | 0 | 0 | 0 | 1,100,000 |
| noise | 1,100,000 | 0 | 0 | 0 | 439,383 |
| extra | 1,100,000 | 0 | 0 | 0 | 1,100,000 |
