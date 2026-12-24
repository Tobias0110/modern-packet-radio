# Streaming receiver model against the batch receiver: 10 % PER thresholds (task 0054 item 4)

Loss = Es/N0 at 10 % payload PER of the causal configuration minus batch (dB, positive = streaming worse). Same noisy samples for all receivers.

## fading

| channel | mode | bytes | ppm | batch 10 % point | loss carried | loss grow |
|---|---|---|---|---|---|---|
| ray5 | QPSK 1/2 | 1024 | +50 | 13.95 | -0.02 | +0.72 |

## Summary

| part / receiver | cells | with both thresholds | max loss dB | mean loss dB | cells over 0.1 dB |
|---|---|---|---|---|---|
| fading/carried | 1 | 1 | -0.024673671463686375 | -0.024673671463686375 | 0 |
| fading/grow | 1 | 1 | 0.7227158288850752 | 0.7227158288850752 | 1 |
