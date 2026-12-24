# Streaming receiver model against the batch receiver: 10 % PER thresholds (task 0054 item 4)

Loss = Es/N0 at 10 % payload PER of the causal configuration minus batch (dB, positive = streaming worse). Same noisy samples for all receivers.

## awgn

| channel | mode | bytes | ppm | batch 10 % point | loss causal | loss early |
|---|---|---|---|---|---|---|
| awgn | 16-QAM 3/4 | 4096 | +50 | 13.22 | +0.30 | +0.30 |
| awgn | 64-QAM 5/6 | 4096 | +50 | - | - | - |

## Summary

| part / receiver | cells | with both thresholds | max loss dB | mean loss dB | cells over 0.1 dB |
|---|---|---|---|---|---|
| awgn/causal | 2 | 1 | 0.3022781067853426 | 0.3022781067853426 | 1 |
| awgn/early | 2 | 1 | 0.3022781067853426 | 0.3022781067853426 | 1 |
