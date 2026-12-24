# C++ Viterbi port against the int32 reference (task 0070 item 5a)

Codewords: 20,020,000 (11 modes x 10 classes of task 0068, K = 4000 + 6 tail), wall time 1634.4 s, params {"codewords_per_cell": 182000, "chunk": 5000, "seed": 70005, "jobs": 54, "init_pen": 4096}. Production kernel of the build: vext.

Result: **PASS**: codewords with any mismatch 0.

| variant | decision words | decoded bits | final metrics (mod 2^16) |
|---|---|---|---|
| scalar | 0 | 0 | 0 |
| vext | 0 | 0 | 0 |
| decode_codeword | 0 | 0 | 0 |

## Per class (all modes)

| class | codewords | mismatching codewords | REF decode errors | max compare operand |
|---|---|---|---|---|
| alt | 2,002,000 | 0 | 2,002,000 | 4604 |
| zero | 2,002,000 | 0 | 2,002,000 | 4096 |
| wrong | 2,002,000 | 0 | 2,002,000 | 4858 |
| right | 2,002,000 | 0 | 0 | 5112 |
| erase | 2,002,000 | 0 | 2,002,000 | 5112 |
| segment | 2,002,000 | 0 | 2,002,000 | 5112 |
| uniform | 2,002,000 | 0 | 2,002,000 | 5040 |
| randsign | 2,002,000 | 0 | 2,002,000 | 5112 |
| noise | 2,002,000 | 0 | 800,422 | 5090 |
| extra | 2,002,000 | 0 | 2,002,000 | 5120 |
