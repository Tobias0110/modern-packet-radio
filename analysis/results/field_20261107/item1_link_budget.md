# Item 1: link budget of 2026-11-07 (task 0059; analysis only)

Transmitter: `--path amplifier --power-dbm 22.8` in every run (TX log: gain 44, -12.26 dBFS, 144.850 MHz): +22.8 dBm mean at the amplifier output
after the low-pass (true scale, +-0.5 dB; the antenna cable loss is unknown and stays inside the excess). Receiver: RTL-SDR, tuner 49.6 in every run,
calibration of task 0016 (dBm = dBFS + k, the same k as in 11-01). Distances, free-space loss and excess loss are not published. Script
`item1_link_budget.py`, numbers `item1_link_budget.json`.

| recording | site | speed median / max km/h | P_rx dBm | noise dBm | SNR dB | header | burst power p50 / p99 / max dBm | margin to clip (64-QAM) at max | clipped bursts / overload events (s) |
|---|---|---|---|---|---|---|---|---|---|
| 20261107T131010Z | next room | 0 / 0 | -84.9 | -116.5 | 31.6 | 100 % | -84.9 / -79.2 / -78.1 | +9.7 | 0 / 0 (0.0) |
| 20261107T134912Z | Site G to Site B | 45 / 105 | -94.4 | -114.3 | 19.9 | 100 % | -94.4 / -64.0 / -63.3 | -5.1 | 213 / 59 (27.1) |
| 20261107T140214Z | Site B to Site E | 83 / 106 | -100.7 | -113.1 | 12.2 | 90 % | -100.7 / -69.9 / -65.1 | -3.3 | 31 / 27 (2.0) |
| 20261107T144947Z | Site F | 0 / 1 | -107.9 | -109.4 | -3.8 | 24 % | -107.9 / -105.7 / -104.6 | +36.2 | 0 / 0 (0.0) |
| 20261107T150357Z | Site E | 0 / 1 | -102.8 | -112.9 | 9.7 | 100 % | -102.8 / -99.1 / -98.1 | +29.7 | 1 / 2 (0.0) |
| 20261107T151937Z | Site D | 0 / 1 | -91.0 | -112.0 | 21.0 | 100 % | -91.0 / -87.3 / -85.6 | +17.2 | 0 / 0 (0.0) |
| 20261107T152340Z | Site D | 0 / 1 | -91.5 | -113.7 | 22.2 | 100 % | -91.5 / -87.4 / -86.4 | +18.0 | 0 / 0 (0.0) |

**Excess loss:** the NLOS sites and moving runs lost about 25-36 dB against free space (0 dBi antennas), the line-of-sight sites of 11-01 0 to 4 dB.

**ADC overload at tuner 49.6** (clip point -66.3 dBm with the QPSK sounder, about -68.4 dBm for 64-QAM bursts):
* **Moving runs: our own signal clipped at the strong spots.** 134912Z: strongest bursts -63.3 dBm (5.1 dB over the 64-QAM clip point; 99th percentile -64.0 dBm), 213 bursts with clipped samples, 59 overload events, 27.1 s. 140214Z: strongest -65.1 dBm (3.3 dB over), 31 bursts with clipped samples, 27 events, 2.0 s. Both pass near the transmitter, where the runbook table expects up to -53 to -59 dBm at +22.8 dBm.
* **Stationary NLOS sites: no clipping by our signal** (margins 17-36 dB). The 2 overload events of 150357Z (Site E) came while our bursts were 30 dB below the clip point: **another station** (item 3 looks at them).
* Next room at home (131010Z, the RTL-SDR without antenna): -84.9 dBm, margin 9.7 dB, no clipping.

**Site A check (open, prepared):** this day has no LOS run, so whether the +10 dB of 2026-11-01 holds with the amplifier path cannot be answered here. The stationary run is written into `docs/field-day-plan.md` ("Site A LOS check"): `--power-dbm 0`, tuner 49.6, expected -79 dBm if the 11-01 level is real, about -90 dBm if not; threshold -87 dBm.
