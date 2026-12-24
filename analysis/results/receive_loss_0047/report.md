# Task 0047 item 4: check of the receive-loss argument

Analysis only; nothing transmitted. Script `analysis/receive_loss_0047.py` (about 2 min on 4 cores; `--summary-only` reuses `runs.json`).
Data: the RTL-SDR recordings of 2026-10-25, 10-26 and 11-01 at the sites visited on more than one day; per-run numbers in `runs.csv`,
site summaries in `summary.json`, per-burst traces in `burst_power_traces.png`.

## Definitions
* **Receiver floor:** TUNER=49.6 from `rx_calibration_rtlsdr.json`: -116.48 dBm = -53.16 dBFS in 34 kHz (uncertainty 0.38 dB). Every run
  here used tuner 49.6 and the calibration -63.31 dB (dBm per dBFS).
* **Noise excess E:** measured noise (median of the quiet 2 ms blocks, the `field_check.noise_power` rule) over the floor, dB.
* **Loss bound:** a receive-side loss L between antenna and dongle attenuates the external noise too. If the external noise at a site is
  the same on both days (assumption), the weak day's loss relative to the good day is
  L = 10 log10[(10^(E_good/10) - 1) / (10^(E_weak/10) - 1)].
  "Upper" uses the good-day excess plus one run standard deviation and the floor uncertainty.
* Burst power: recomputed from the raw recordings (header-OK bursts, no clipped bursts); agrees with `field_check` within 0.6 dB. Times UTC.

## Noise excess (dB): dedicated noise checks (field runs in brackets)
| Site | 10-25 | 10-26 | 11-01 |
|---|---|---|---|
| Site B | 6.1 (5.0) | not visited | 5.9 (2.6-4.6) |
| In front of home | 4.2 (3.8) | not visited | 6.2 engine off / 6.8 on (5.7-6.3) |
| Site A | 1.4 (1.1) | 0.8 off / 1.2 on (0.6-2.2) | 2.2 (2.5-3.7) |

## Burst power and SNR
| Site | Burst power dBFS (10-25 / 10-26 / 11-01) | SNR dB |
|---|---|---|
| Site B (11-01: the -10 dBm run) | -37.8 / - / -34.4 | 9.4 / - / 13.4 |
| In front of home | -19.8 / - / -8.6 | 29.1 / - / 38.4 |
| Site A | -37.3 / -36.6..-37.6 / -25.1..-26.2 | 14.1 / 13.2-14.8 / 23-25 |

Engine state is not noted for the 10-25 runs (site card); time of day, noise in dBFS and dBm per run are in `runs.csv`.

## Largest receive loss the noise allows (weak day against 11-01)
| Site, day | central | upper |
|---|---|---|
| Site B 10-25 | -0.2 dB | 1.7 dB |
| In front of home 10-25 | 3.4 dB | 4.9 dB |
| Site A 10-25 | 2.5 dB | 7.6 dB |
| Site A 10-26 | 3.9 dB | 14.5 dB |

## What is excluded and what is not
* **Excluded:** a receive-side loss of 11-13 dB on 10-25 at Site B. Anything above about 2 dB is out there. For the same loss, the
  external noise on 10-25 would have had to be -99.6 dBm, 12 dB above 11-01, which would also have to be exactly the size of the
  missing signal.
* **Not excluded:** 2-5 dB at Site A, and the whole of 10-26, where Site A is the only repeated site. Site A sits close to the
  receiver floor (excess 1-2 dB, run spread about 0.5 dB), so its noise says little. The 10-25 and 10-26 Site A powers match within
  0.5 dB, so a contact fault would have had to give the same loss on two days.
* The comparison bounds **differences between days**, not a loss that was present on all three days.

## Stability within runs (24 runs)
* Per-burst standard deviation: 0.41-1.21 dB on 10-25/26 (mean 0.85), 0.54-1.33 dB on 11-01 (mean 0.87).
* **No step above 3 dB** between consecutive 10 s medians in any run. The largest is 1.7-2.0 dB in stationary runs, and 2.8 dB in the
  moving, fading Site B 10-25 run.
* The run means at Site A have a standard deviation of 0.4 dB on both days, so there is no contact-like run-to-run spread.
* A smooth droop of 1.4-5 dB over each run appears on both days, larger at higher TX power. It looks like a TX-side effect (warm-up),
  not a connector.
* The power trace tool (item 3) agrees: the 10-25/26 Site A recordings have medians of -100.7 to -101.4 dBm with no step and no flutter,
  about 11-12 dB below 11-01 (-88.6 to -89.8 dBm).

## Site B, the -20 dBm run of 11-01
* TX log: gain 40 / -13.24 dBFS, direct path, fresh start, no overload, no power step.
* Received mean -42.4 dBFS, only 2.6 dB below the -15 dBm run. The droop compresses the spacing: the starting powers follow the ladder,
  and the droop is 5.0 / 3.5 / 4.1 / 2.5 dB at -10 / -15 / -20 / -25 dBm.
* In this run the `field_check` noise estimate is about 2 dB low (quiet-block rule), so the real SNR is about 5.5-6.5 dB, not 7.5 dB.
* Header SINR falls by 7.8 dB from -15 to -20 dBm while the power falls by 2.6 dB, and the noise in the adjacent bands is 1-4.5 dB higher in
  this run only. So there is an extra impairment during the bursts (noise or interference), with no sign of a contact fault. The data do
  not tell whether it was external interference or a TX effect at gain 40.

## What this leaves for the TX side
The receive side explains at most about 2 dB on 10-25 (Site B), plus up to 2.5-4 dB at Site A that the noise cannot rule out.
At least 8-11 dB of the 11-13 dB deficit must therefore come from the transmit path, most likely the short cable pieces and adapters of
those days, which can no longer be measured. The connector test of the next field day (`docs/field-day-plan.md`, power trace running while
the car connector, whip and dongle are flexed) settles the receive side directly.
