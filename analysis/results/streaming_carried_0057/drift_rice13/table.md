# Streaming receiver model against the batch receiver: 10 % PER thresholds (task 0054 item 4)

Loss = Es/N0 at 10 % payload PER of the causal configuration minus batch (dB, positive = streaming worse). Same noisy samples for all receivers.

## fading

| channel | mode | bytes | ppm | batch 10 % point | loss carried | loss carried_d05 | loss carried_d2 | loss first | loss grow |
|---|---|---|---|---|---|---|---|---|---|
| rice13 | QPSK 1/2 | 4096 | +0 | 8.40 | -0.34 | -0.25 | -0.18 | +0.87 | +0.87 |
| rice13 | QPSK 1/2 | 4096 | +50 | 7.71 | +0.13 | +0.13 | +0.13 | +0.88 | +0.88 |

## Summary

| part / receiver | cells | with both thresholds | max loss dB | mean loss dB | cells over 0.1 dB |
|---|---|---|---|---|---|
| fading/carried | 2 | 2 | 0.1343513775709626 | -0.10431817532088994 | 1 |
| fading/carried_d05 | 2 | 2 | 0.1343513775709626 | -0.05823149131339678 | 1 |
| fading/carried_d2 | 2 | 2 | 0.1343513775709626 | -0.022000775834811304 | 1 |
| fading/first | 2 | 2 | 0.8828371225392164 | 0.8774173373347915 | 2 |
| fading/grow | 2 | 2 | 0.8828371225392164 | 0.8774173373347915 | 2 |
