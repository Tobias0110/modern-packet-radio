# Carried offset check (task 0057 item 4), summary

| part | receiver | max / mean loss vs batch dB (cells) | cells over 0.25 dB | max / mean carried minus grow dB |
|---|---|---|---|---|
| awgn | grow | +0.20 / +0.063 (66) | 0 |  |
| awgn | carried | +0.15 / +0.020 (66) | 0 | +0.04 / -0.043 (66) |
| fading | grow | +1.00 / +0.170 (25) | 6 |  |
| fading | carried | +1.17 / +0.022 (29) | 2 | +0.17 / -0.142 (25) |

## Cells with carried over 0.25 dB against batch, or worse than grow by more than 0.1 dB (AWGN)

| part | channel | mode | bytes | ppm | batch 10 % point | grow | carried | max PER excess carried-batch |
|---|---|---|---|---|---|---|---|---|
| fading | ray13 | QPSK 1/2 | 4096 | +50 | 13.91 | - | +0.56 | 0.120 |
| fading | rice13 | 16-QAM 3/4 | 4096 | +0 | 21.50 | +1.00 | +1.17 | 0.013 |

## Fading cells without a batch threshold in the grid (19): mean PER over the grid points

| channel | mode | bytes | ppm | batch | grow | carried |
|---|---|---|---|---|---|---|
| ray13 | 16-QAM 3/4 | 1024 | +0 | 0.563 | 0.563 | 0.563 |
| ray13 | 16-QAM 3/4 | 1024 | +50 | 0.563 | 0.563 | 0.563 |
| ray13 | 16-QAM 3/4 | 4096 | +0 | 0.761 | 0.799 | 0.782 |
| ray13 | 16-QAM 3/4 | 4096 | +50 | 0.774 | 0.805 | 0.797 |
| ray13 | 64-QAM 5/6 | 1024 | +0 | 0.564 | 0.564 | 0.564 |
| ray13 | 64-QAM 5/6 | 1024 | +50 | 0.553 | 0.553 | 0.553 |
| ray13 | 64-QAM 5/6 | 4096 | +0 | 0.819 | 0.831 | 0.831 |
| ray13 | 64-QAM 5/6 | 4096 | +50 | 0.820 | 0.830 | 0.830 |
| ray5 | 16-QAM 3/4 | 1024 | +0 | 0.486 | 0.486 | 0.486 |
| ray5 | 16-QAM 3/4 | 1024 | +50 | 0.497 | 0.497 | 0.497 |
| ray5 | 16-QAM 3/4 | 4096 | +0 | 0.783 | 0.781 | 0.785 |
| ray5 | 16-QAM 3/4 | 4096 | +50 | 0.765 | 0.767 | 0.770 |
| ray5 | 64-QAM 5/6 | 1024 | +0 | 0.379 | 0.379 | 0.379 |
| ray5 | 64-QAM 5/6 | 1024 | +50 | 0.387 | 0.387 | 0.387 |
| ray5 | 64-QAM 5/6 | 4096 | +0 | 0.717 | 0.724 | 0.724 |
| ray5 | 64-QAM 5/6 | 4096 | +50 | 0.724 | 0.724 | 0.724 |
| ray5 | QPSK 1/2 | 1024 | +0 | 0.455 | 0.497 | 0.452 |
| ray5 | QPSK 1/2 | 4096 | +0 | 0.626 | 0.711 | 0.644 |
| ray5 | QPSK 1/2 | 4096 | +50 | 0.619 | 0.703 | 0.633 |

## drift_awgn (batch / grow / first / carried / carried_d05 / carried_d2)

| channel | mode | bytes | ppm | batch 10 % point | loss grow | loss first | loss carried | loss carried_d05 | loss carried_d2 |
|---|---|---|---|---|---|---|---|---|---|
| awgn | 64-QAM 5/6 | 7936 | +50 | 20.27 | +0.12 | +0.12 | +0.09 | +0.09 | +0.47 |
| awgn | QPSK 1/2 | 7936 | +50 | 4.56 | +0.07 | +0.07 | -0.01 | -0.01 | +0.04 |

## drift_ray5 (batch / grow / first / carried / carried_d05 / carried_d2)

| channel | mode | bytes | ppm | batch 10 % point | loss grow | loss first | loss carried | loss carried_d05 | loss carried_d2 |
|---|---|---|---|---|---|---|---|---|---|
| ray5 | QPSK 1/2 | 1024 | +50 | 13.61 | +0.92 | +0.92 | +0.19 | +0.19 | -0.16 |

## drift_rice13 (batch / grow / first / carried / carried_d05 / carried_d2)

| channel | mode | bytes | ppm | batch 10 % point | loss grow | loss first | loss carried | loss carried_d05 | loss carried_d2 |
|---|---|---|---|---|---|---|---|---|---|
| rice13 | QPSK 1/2 | 4096 | +0 | 8.4 | +0.87 | +0.87 | -0.34 | -0.25 | -0.18 |
| rice13 | QPSK 1/2 | 4096 | +50 | 7.71 | +0.88 | +0.88 | +0.13 | +0.13 | +0.13 |
