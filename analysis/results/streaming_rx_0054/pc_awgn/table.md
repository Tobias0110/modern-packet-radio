# Streaming receiver model against the batch receiver: 10 % PER thresholds (task 0054 item 4)

Loss = Es/N0 at 10 % payload PER of the causal configuration minus batch (dB, positive = streaming worse). Same noisy samples for all receivers.

## awgn

| channel | mode | bytes | ppm | batch 10 % point | loss causal | loss freeze128 | loss freeze32 |
|---|---|---|---|---|---|---|---|
| awgn | 16-QAM 3/4 | 1024 | +0 | 12.92 | +0.25 | +0.01 | - |
| awgn | 16-QAM 3/4 | 1024 | +50 | 12.73 | +0.06 | +0.02 | +3.17 |
| awgn | 64-QAM 5/6 | 1024 | +0 | 19.70 | +0.83 | +0.00 | +2.30 |
| awgn | 64-QAM 5/6 | 1024 | +50 | 19.72 | +0.61 | +0.00 | +2.90 |
| awgn | QPSK 1/2 | 1024 | +0 | 3.80 | +0.31 | - | - |
| awgn | QPSK 1/2 | 1024 | +50 | 3.91 | +0.26 | +1.39 | - |

## Summary

| part / receiver | cells | with both thresholds | max loss dB | mean loss dB | cells over 0.1 dB |
|---|---|---|---|---|---|
| awgn/causal | 6 | 6 | 0.8287513746630282 | 0.38556900084412904 | 5 |
| awgn/freeze128 | 6 | 5 | 1.3868528072345416 | 0.2844079794232034 | 1 |
| awgn/freeze32 | 6 | 3 | 3.16976442754164 | 2.79050065672458 | 3 |
