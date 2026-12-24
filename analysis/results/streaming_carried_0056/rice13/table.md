# Streaming receiver model against the batch receiver: 10 % PER thresholds (task 0054 item 4)

Loss = Es/N0 at 10 % payload PER of the causal configuration minus batch (dB, positive = streaming worse). Same noisy samples for all receivers.

## fading

| channel | mode | bytes | ppm | batch 10 % point | loss carried | loss grow |
|---|---|---|---|---|---|---|
| rice13 | QPSK 1/2 | 4096 | +0 | 8.11 | -0.16 | +1.05 |
| rice13 | QPSK 1/2 | 4096 | +50 | 7.59 | +0.23 | +1.11 |

## Summary

| part / receiver | cells | with both thresholds | max loss dB | mean loss dB | cells over 0.1 dB |
|---|---|---|---|---|---|
| fading/carried | 2 | 2 | 0.2335061628209374 | 0.035475886965166126 | 1 |
| fading/grow | 2 | 2 | 1.1078920731973216 | 1.0777812756971779 | 2 |
