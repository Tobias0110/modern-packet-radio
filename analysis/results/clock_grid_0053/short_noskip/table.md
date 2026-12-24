# Task 0053 item 8: clock grid study

150 bursts per cell and variant, AWGN, CFO 0, Kaiser TX pulse, search v2, sample-clock offsets 0, +18, +50, -50 ppm (loss table). Loss = Es/N0 at 10 % payload PER of the variant minus that of `oracle` (true offset known); positive = worse. `bylen` = none below 1000 symbols, 5 points below 4000, full grid from 4000 (derived).

## Loss and CPU per burst length (pooled over the three modes)

| user bytes | symbols | loss full mean / max dB | loss refine7ns mean / max dB | evals full | evals proposal | evals refine7 | grid ms/burst full / proposal / refine7 |
|---|---|---|---|---|---|---|---|
| 256 | 631 | +0.02 / +0.15 | +0.02 / +0.15 | 6.5 | nan | nan | 7 / nan / nan |
| 512 | 1225 | +0.01 / +0.18 | +0.01 / +0.18 | 13.0 | nan | nan | 16 / nan / nan |

## Loss at +-50 ppm and at +18 ppm (mean over modes; dB against oracle)

| user bytes | full +-50 | refine7ns +-50 | full +18 | refine7ns +18 |
|---|---|---|---|---|
| 256 | +0.05 | +0.04 | +0.01 | +0.00 |
| 512 | -0.00 | -0.01 | +0.09 | +0.09 |

## Per mode

| mode | bytes | full mean / max | refine7ns mean / max |
|---|---|---|---|
| qam16_34_28k | 256 | +0.04 / +0.15 | +0.04 / +0.15 |
| qam64_56_28k | 256 | +0.00 / +0.00 | +0.00 / +0.00 |
| qam16_34_28k | 512 | -0.00 / +0.07 | -0.00 / +0.07 |
| qam64_56_28k | 512 | +0.02 / +0.18 | +0.02 / +0.18 |

## Per cell (loss against oracle, dB; threshold of the oracle, dB)

| mode | bytes | symbols | sfo ppm | drift sym | thr oracle | loss full | loss refine7ns |
|---|---|---|---|---|---|---|---|
| qam16_34_28k | 256 | 780 | -50 | 0.04 | 12.20 | +0.15 | +0.15 |
| qam16_34_28k | 256 | 780 | +0 | 0.00 | 12.33 | -0.05 | -0.03 |
| qam16_34_28k | 256 | 780 | +18 | 0.01 | 12.28 | +0.01 | +0.00 |
| qam16_34_28k | 256 | 780 | +50 | 0.04 | 12.30 | +0.06 | +0.02 |
| qam16_34_28k | 512 | 1522 | -50 | 0.08 | 12.50 | -0.00 | -0.02 |
| qam16_34_28k | 512 | 1522 | +0 | 0.00 | 12.40 | +0.07 | +0.07 |
| qam16_34_28k | 512 | 1522 | +18 | 0.03 | 12.53 | +0.01 | +0.01 |
| qam16_34_28k | 512 | 1522 | +50 | 0.08 | 12.45 | -0.08 | -0.08 |
| qam64_56_28k | 256 | 483 | -50 | 0.02 | 19.39 | +0.00 | +0.00 |
| qam64_56_28k | 256 | 483 | +0 | 0.00 | 19.15 | +0.00 | +0.00 |
| qam64_56_28k | 256 | 483 | +18 | 0.01 | 19.30 | +0.00 | +0.00 |
| qam64_56_28k | 256 | 483 | +50 | 0.02 | 19.23 | +0.00 | +0.00 |
| qam64_56_28k | 512 | 929 | -50 | 0.05 | 19.30 | +0.00 | +0.00 |
| qam64_56_28k | 512 | 929 | +0 | 0.00 | 19.60 | -0.17 | -0.17 |
| qam64_56_28k | 512 | 929 | +18 | 0.02 | 19.45 | +0.18 | +0.18 |
| qam64_56_28k | 512 | 929 | +50 | 0.05 | 19.40 | +0.06 | +0.06 |

## Estimate error (estimated minus true ppm; all SNR points, all modes of a size pooled by rows below)

| mode | bytes | sfo | variant | calls | bias | std | rms | max abs |
|---|---|---|---|---|---|---|---|---|
| qam16_34_28k | 256 | -50 | full | 1350 | -1.9 | 35.7 | 35.8 | 140 |
| qam16_34_28k | 256 | -50 | refine7ns | 1350 | +2.4 | 31.5 | 31.6 | 125 |
| qam16_34_28k | 256 | +0 | full | 1350 | -4.4 | 42.2 | 42.4 | 90 |
| qam16_34_28k | 256 | +0 | refine7ns | 1350 | -4.1 | 40.0 | 40.2 | 75 |
| qam16_34_28k | 256 | +18 | full | 1350 | -4.3 | 40.2 | 40.5 | 108 |
| qam16_34_28k | 256 | +18 | refine7ns | 1350 | -5.0 | 38.2 | 38.6 | 93 |
| qam16_34_28k | 256 | +50 | full | 1350 | -6.0 | 38.0 | 38.4 | 140 |
| qam16_34_28k | 256 | +50 | refine7ns | 1350 | -9.1 | 33.9 | 35.1 | 125 |
| qam16_34_28k | 512 | -50 | full | 1350 | -3.9 | 16.9 | 17.3 | 46 |
| qam16_34_28k | 512 | -50 | refine7ns | 1350 | -3.0 | 15.2 | 15.5 | 46 |
| qam16_34_28k | 512 | +0 | full | 1350 | -1.5 | 17.6 | 17.7 | 78 |
| qam16_34_28k | 512 | +0 | refine7ns | 1350 | -1.5 | 17.6 | 17.7 | 75 |
| qam16_34_28k | 512 | +18 | full | 1350 | -1.2 | 16.5 | 16.5 | 72 |
| qam16_34_28k | 512 | +18 | refine7ns | 1350 | -1.3 | 16.4 | 16.5 | 65 |
| qam16_34_28k | 512 | +50 | full | 1350 | +0.6 | 17.1 | 17.2 | 53 |
| qam16_34_28k | 512 | +50 | refine7ns | 1350 | -0.0 | 15.9 | 15.9 | 53 |
| qam64_56_28k | 512 | -50 | full | 1350 | -4.2 | 15.8 | 16.3 | 54 |
| qam64_56_28k | 512 | -50 | refine7ns | 1350 | -3.4 | 14.4 | 14.7 | 54 |
| qam64_56_28k | 512 | +0 | full | 1350 | -2.4 | 15.6 | 15.7 | 58 |
| qam64_56_28k | 512 | +0 | refine7ns | 1350 | -2.4 | 15.6 | 15.7 | 58 |
| qam64_56_28k | 512 | +18 | full | 1350 | -2.5 | 15.5 | 15.7 | 58 |
| qam64_56_28k | 512 | +18 | refine7ns | 1350 | -2.5 | 15.5 | 15.7 | 58 |
| qam64_56_28k | 512 | +50 | full | 1350 | -1.0 | 16.1 | 16.1 | 66 |
| qam64_56_28k | 512 | +50 | refine7ns | 1350 | -1.5 | 15.1 | 15.2 | 66 |
