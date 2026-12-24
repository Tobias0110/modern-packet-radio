# Filter "Homemade1" (owner's home-built 2 m filter), measured 2026-10-15

Setup: Lime TX (BAND2, gain 52, CW at f_LO + 50 kHz, -12 dBFS) -> bench switch RF2 -> **Homemade1 with the owner's adapter(s)** -> existing
cable -> FSU (20 dB RF attenuation, RBW 1 kHz, positive peak). Response = run with the filter minus the through run with the same cable
(`through_20261015T192625Z`), so the adapters count as part of the filter. Data: `Homemade1_20261015T192950Z/` (response.csv, sweep.csv,
results.json, response.png); command `python3 -m bench.filter_sweep --label Homemade1 --reference <through>/sweep.csv`.

| Item | Result | Requirement (`docs/hardware/tx-output-filter.md`) |
|---|---|---|
| Insertion loss at 144.925 MHz | 0.17 dB | not critical |
| Ripple 144.90-144.95 MHz | 0.02 dB | flat |
| Flatness over the 34 kHz channel (amplitude; proxy for group delay) | 0.01 dB | flat |
| Attenuation at 3 f_LO = 434.8 MHz (min within +-10 MHz) | **52.7 dB** (50.6) | legal 8.3, target 30, final 60 |
| Attenuation at 5 f_LO = 724.6 MHz (min within +-10 MHz) | **15.7 dB** (12.7) | legal 3.9, target 30, final 60 |
| Attenuation at 7 f_LO = 1014.5 MHz (min within +-10 MHz) | **60.6 dB** (60.1) | target 30, final 60 |
| Measurement limit (this run's floor relative to the reference tone) | 84-92 dB at the harmonics | |

Shape: low loss up to 150 MHz (0-4 dB ripple from 100 to 150 MHz), 30 dB at 205 MHz, 45-62 dB from 250 to 650 MHz, a **spurious passband
at 690-730 MHz (peak -13 dB at 720 MHz, right on 5 f_LO)**, again 50-65 dB from 800 MHz to 1.1 GHz, rising to -37 dB at 1.2 GHz.

**Conclusion:** meets the legal minimum for low-power on-air tests at both 3 f_LO and 5 f_LO and the 30 dB target at 3 f_LO and 7 f_LO,
but **misses the 30 dB target at 5 f_LO (15.7 dB) because of the re-entrant passband near 720 MHz**, and misses the 60 dB final-system
requirement at 3 f_LO and 5 f_LO (ADR 0011 amendment 2). Usable for first low-power tests only with that caveat; a second section (for
example a low-pass with its first spurious response well above 1 GHz) would fix 5 f_LO.

Conducted spurious emissions with this filter (task 0005 part 2): `bench/results/spurious/Homemade1_20261015T193501Z/`, summary in
`docs/test-plan.md`.
