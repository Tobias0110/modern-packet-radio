# Wrapping Viterbi metrics: bound and extreme-input test (task 0068 item 1)

Codewords: 1,100,000 (K = 4000 info bits + 6 tail, 4006 steps), wall time 138.7 s, params {"codewords_per_cell": 10000, "chunk": 1000, "seed": 68002, "jobs": 54, "init_pen": 4096}.

Result: **PASS**. Mismatch counts (sum of decision words, bits from state 0, bits from best state, final metrics): WRAP16 0, NORM every step 0, NORM every 32 steps 0. Saturation events of the normalising variants: 0 / 0 codewords.

## Bound per mode (soft values int8 +-127, branch metric = 2 x float metric)

Spread (max - min path metric, t >= 6) <= sum over 6 = K-1 consecutive steps of the branch-metric range (2 (|a|+|b|) <= 508 unpunctured, 254 per kept value); the wrapping compare needs |c1 - c0| < 2^15, c1 - c0 <= spread + one branch range (+ 16384 start penalty of the unreachable states in the first 6 steps).

| mode | kept values / 6 steps | spread bound | compare bound (late / early) | signed bits needed (late / incl. start penalty) | headroom vs 2^15 | max spread seen | seen / bound | max compare seen |
|---|---|---|---|---|---|---|---|---|
| QPSK 1/2 | 12 | 3048 | 3556 / 7652 | 13 / 14 | x4.28 | 2804 | 0.92 | 2556 (all steps 5120) |
| QPSK 2/3 | 9 | 2286 | 2794 / 6890 | 13 / 14 | x4.76 | 2044 | 0.894 | 2046 (all steps 4864) |
| QPSK 3/4 | 8 | 2032 | 2540 / 6636 | 13 / 14 | x4.94 | 1792 | 0.882 | 1792 (all steps 4862) |
| QPSK 5/6 | 8 | 2032 | 2540 / 6636 | 13 / 14 | x4.94 | 1792 | 0.882 | 1536 (all steps 4864) |
| 16-QAM 1/2 | 12 | 3048 | 3556 / 7652 | 13 / 14 | x4.28 | 2794 | 0.917 | 2540 (all steps 5118) |
| 16-QAM 2/3 | 9 | 2286 | 2794 / 6890 | 13 / 14 | x4.76 | 2046 | 0.895 | 2044 (all steps 4864) |
| 16-QAM 3/4 | 8 | 2032 | 2540 / 6636 | 13 / 14 | x4.94 | 1792 | 0.882 | 1792 (all steps 4862) |
| 16-QAM 5/6 | 8 | 2032 | 2540 / 6636 | 13 / 14 | x4.94 | 1792 | 0.882 | 1536 (all steps 4862) |
| 64-QAM 2/3 | 9 | 2286 | 2794 / 6890 | 13 / 14 | x4.76 | 2044 | 0.894 | 2044 (all steps 4864) |
| 64-QAM 3/4 | 8 | 2032 | 2540 / 6636 | 13 / 14 | x4.94 | 1790 | 0.881 | 1790 (all steps 4862) |
| 64-QAM 5/6 | 8 | 2032 | 2540 / 6636 | 13 / 14 | x4.94 | 1792 | 0.882 | 1536 (all steps 4862) |

## Per class (all modes together)

| class | codewords | WRAP mismatches | NORM1 | NORM32 | REF decode errors |
|---|---|---|---|---|---|
| alt | 110,000 | 0 | 0 | 0 | 110,000 |
| zero | 110,000 | 0 | 0 | 0 | 110,000 |
| wrong | 110,000 | 0 | 0 | 0 | 110,000 |
| right | 110,000 | 0 | 0 | 0 | 0 |
| erase | 110,000 | 0 | 0 | 0 | 110,000 |
| segment | 110,000 | 0 | 0 | 0 | 110,000 |
| uniform | 110,000 | 0 | 0 | 0 | 110,000 |
| randsign | 110,000 | 0 | 0 | 0 | 110,000 |
| noise | 110,000 | 0 | 0 | 0 | 44,001 |
| extra | 110,000 | 0 | 0 | 0 | 110,000 |
