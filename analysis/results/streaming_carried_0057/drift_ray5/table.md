# Streaming receiver model against the batch receiver: 10 % PER thresholds (task 0054 item 4)

Loss = Es/N0 at 10 % payload PER of the causal configuration minus batch (dB, positive = streaming worse). Same noisy samples for all receivers.

## fading

| channel | mode | bytes | ppm | batch 10 % point | loss carried | loss carried_d05 | loss carried_d2 | loss first | loss grow |
|---|---|---|---|---|---|---|---|---|---|
| ray5 | QPSK 1/2 | 1024 | +50 | 13.61 | +0.19 | +0.19 | -0.16 | +0.92 | +0.92 |

## Summary

| part / receiver | cells | with both thresholds | max loss dB | mean loss dB | cells over 0.1 dB |
|---|---|---|---|---|---|
| fading/carried | 1 | 1 | 0.1934334683705785 | 0.1934334683705785 | 1 |
| fading/carried_d05 | 1 | 1 | 0.1934334683705785 | 0.1934334683705785 | 1 |
| fading/carried_d2 | 1 | 1 | -0.16191411993671956 | -0.16191411993671956 | 0 |
| fading/first | 1 | 1 | 0.9214267745804925 | 0.9214267745804925 | 1 |
| fading/grow | 1 | 1 | 0.9214267745804925 | 0.9214267745804925 | 1 |
