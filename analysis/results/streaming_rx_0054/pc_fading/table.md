# Streaming receiver model against the batch receiver: 10 % PER thresholds (task 0054 item 4)

Loss = Es/N0 at 10 % payload PER of the causal configuration minus batch (dB, positive = streaming worse). Same noisy samples for all receivers.

## fading

| channel | mode | bytes | ppm | batch 10 % point | loss causal | loss grow |
|---|---|---|---|---|---|---|
| ray13 | 16-QAM 3/4 | 4096 | +0 | - | - | - |
| rice13 | 16-QAM 3/4 | 4096 | +0 | 20.92 | +0.00 | +0.00 |

## Summary

| part / receiver | cells | with both thresholds | max loss dB | mean loss dB | cells over 0.1 dB |
|---|---|---|---|---|---|
| fading/causal | 2 | 1 | 0.0 | 0.0 | 0 |
| fading/grow | 2 | 1 | 0.0 | 0.0 | 0 |
