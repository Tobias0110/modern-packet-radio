# Streaming receiver model against the batch receiver: 10 % PER thresholds (task 0054 item 4)

Loss = Es/N0 at 10 % payload PER of the causal configuration minus batch (dB, positive = streaming worse). Same noisy samples for all receivers.

## awgn

| channel | mode | bytes | ppm | batch 10 % point | loss carried | loss carried_d05 | loss carried_d2 | loss first | loss grow |
|---|---|---|---|---|---|---|---|---|---|
| awgn | 64-QAM 5/6 | 7936 | +50 | 20.27 | +0.09 | +0.09 | +0.47 | +0.12 | +0.12 |
| awgn | QPSK 1/2 | 7936 | +50 | 4.56 | -0.01 | -0.01 | +0.04 | +0.07 | +0.07 |

## Summary

| part / receiver | cells | with both thresholds | max loss dB | mean loss dB | cells over 0.1 dB |
|---|---|---|---|---|---|
| awgn/carried | 2 | 2 | 0.08646895766419505 | 0.036792898978248445 | 0 |
| awgn/carried_d05 | 2 | 2 | 0.08712739243688716 | 0.037122116364594504 | 0 |
| awgn/carried_d2 | 2 | 2 | 0.465857438863452 | 0.25292418452569265 | 1 |
| awgn/first | 2 | 2 | 0.11786896665671875 | 0.09602352229196986 | 1 |
| awgn/grow | 2 | 2 | 0.11786896665671875 | 0.09602352229196986 | 1 |
