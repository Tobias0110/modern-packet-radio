# Task 0059 item 4(b): Doppler / fading check of the moving runs

Script `item4b_doppler.py` (numpy only, 25 s, one process), data `item4b_doppler.json`, plot `item4b_power_cdf.png`. Runs 20261107T134912Z, 20261107T140214Z (power_db) and 20261101T143335Z (its `bursts.csv` has no `power_db`, so only the header SINR is available). Valid burst: header ok, clip_frac < 1 %, GPS speed present; time = burst centre (start + airtime / 2); speed from the GPS log with the 4a mapping (`onair_report._gps_of_run`, `gps.at_times`), bins of 4a (0-5 km/h left out).

## 1. Doppler against GPS speed
`analysis.doppler_check` cannot run: it needs `frames.csv` with the main-tap series of sounder v0 frames, and frame-v1 runs have only one value per burst (a tap series per burst would need a receiver change, not allowed here). Substitute: per-burst CFO (`cfo_hz`) against the GPS radial Doppler (speed x cos(heading - bearing to TX) / lambda), both high-passed with a running median of +-20 s. Result: **not resolvable.** Correlation 0.21 (134912Z), 0.11 (140214Z), 0.22 (143335Z). The burst-to-burst CFO scatter is 1.3-2.7 Hz robust std and the drift of the RTL-SDR dominates the high-passed CFO (5-13 Hz std) against 1.0-1.6 Hz of expected radial Doppler change. The GPS maximum Doppler fd = v/lambda is 0-13.6 Hz (134912Z, median 6.7 Hz), 3.2-14.0 Hz (140214Z, median 11.9 Hz), 0.5-8.1 Hz (143335Z, median 2.8 Hz). So the GPS value is the only fd used below; a Doppler measurement needs a channel-tap series per burst (a receiver output, task for the owner to decide).

## 2. Power and SINR change between bursts (structure function)
D(tau) = mean of (dP_dB)^2 over pairs of valid bursts (all pairs, not only consecutive, centre lag 50-500 ms; lag 0-50 ms does not exist: burst spacing is 77 ms and more). rho = 1 - D / (2 var) with var the variance of the dB residual (power minus running median of +-1.5 s). Models are simulated pair by pair with the actual burst times, durations (15-85 ms averaging) and the GPS fd of the pair (sum of 32 sinusoids). 11-07 runs pooled; D in dB^2:

| speed bin (median fd) | lag ms | pairs | measured D | rho | Rayleigh | Rician K 6 dB | Rayleigh fd x0.25 |
|---|---|---|---|---|---|---|---|
| 5-30 km/h (2.2 Hz) | 50-100 | 124 | 5.1 | 0.69 | 17.6 | 5.9 | 5.1 |
| | 100-150 | 153 | 13.1 | 0.21 | 19.7 | 10.7 | 10.1 |
| | 150-250 | 392 | 13.5 | 0.19 | 29.3 | 13.7 | 15.7 |
| | 250-500 | 891 | 16.9 | -0.02 | 31.1 | 15.9 | 34.4 |
| 30-60 km/h (6.2 Hz) | 50-100 | 227 | 5.1 | 0.40 | 18.9 | 11.9 | 18.5 |
| | 100-150 | 235 | 6.3 | 0.26 | 15.7 | 8.1 | 21.4 |
| | 150-250 | 582 | 6.6 | 0.22 | 18.0 | 8.2 | 34.8 |
| | 250-500 | 1395 | 7.9 | 0.08 | 18.9 | 8.6 | 38.4 |
| 60-90 km/h (11.2 Hz) | 50-100 | 292 | 4.0 | 0.51 | 14.4 | 6.0 | 22.6 |
| | 100-150 | 485 | 4.2 | 0.48 | 10.3 | 3.9 | 21.8 |
| | 150-250 | 917 | 6.0 | 0.25 | 11.8 | 3.9 | 26.3 |
| | 250-500 | 2312 | 8.0 | 0.01 | 12.2 | 4.1 | 29.7 |
| >90 km/h (13.6 Hz) | 50-100 | 739 | 9.4 | 0.25 | 12.7 | 4.5 | 23.8 |
| | 100-150 | 833 | 9.1 | 0.28 | 9.4 | 3.4 | 20.7 |
| | 150-250 | 1980 | 10.7 | 0.15 | 11.7 | 3.7 | 26.5 |
| | 250-500 | 4582 | 12.4 | 0.01 | 11.8 | 3.5 | 28.4 |

More models (Rician K 10 dB, Rayleigh fd x0.5 / x0.1, static) are in the json. Closed form for the instantaneous Rayleigh power correlation, rho_P = J0(2 pi fd tau)^2, at tau = 75 / 125 / 200 / 375 ms: 0.06 / 0.05 / 0.03 / 0.02 at fd = 13.6 Hz and 0.01 / 0.00 / 0.03 / 0.02 at 11.2 Hz, i.e. the power is already decorrelated at the shortest possible lag above 60 km/h (coherence time about 0.4 / fd = 30 ms); the measured rho of 0.25-0.5 at 50-150 ms in the highway bins is therefore not Rayleigh with isotropic scattering at the full fd, it is a partly deterministic (Rician-like) or a lower effective Doppler. The SINR changes between bursts are larger than the power changes (D_sinr 38-43 dB^2 above 90 km/h against 9-12 for power) because the equalizer SINR is also limited by the burst's own estimation error and modulation; SINR is therefore a poor fading probe. 143335Z (SINR only, so not comparable with the models): D 16-48 dB^2, rho 0.3-0.4 at 50-100 ms falling to 0 at 250 ms, the same shape.

## 3. Marginal power distribution per stretch (dB residual, median removed)
| bin | bursts | std dB (measured) | std Rayleigh / K 6 dB (model with burst averaging) | 1 % fade vs median (measured) | Rayleigh / K 6 dB | moment K (linear) |
|---|---|---|---|---|---|---|
| 5-30 km/h | 530 | 2.9 | 4.1 / 2.8 | -8.9 dB | -12.2 / -9.2 | 3.1 (4.9 dB) |
| 30-60 km/h | 801 | 2.1 | 3.0 / 1.9 | -6.2 dB | -8.9 / -6.2 | 5.8 (7.6 dB) |
| 60-90 km/h | 1293 | 2.0 | 2.5 / 1.3 | -6.4 dB | -7.0 / -3.9 | 8.5 (9.3 dB) |
| >90 km/h | 2272 | 2.5 | 2.4 / 1.3 | -7.1 dB | -6.8 / -3.8 | 3.5 (5.5 dB) |
The moment K is biased high (burst averaging reduces the variance of a Rayleigh power already at 13 Hz: 2.4 dB std instead of 5.6 dB for the instantaneous value); matching the simulated std with averaging gives K of 6 dB at 5-60 km/h, about 0-3 dB at 60-90 km/h and Rayleigh at >90 km/h. 143335Z (header SINR): residual std 3.6-4.8 dB, 1 % fade -10 to -15 dB, but SINR-based.

## 4. Verdict
Closest to the sim-box assumptions: **at 5-60 km/h Rician with K about 6 dB (std 2.1-2.9 dB against 1.9-2.8 dB; 1 % fade -6.2 / -8.9 dB against -6.2 / -9.2 dB; Rayleigh would give 3.0-4.1 dB and -8.9 / -12.2 dB), at 60-90 km/h between K 6 dB and Rayleigh (K about 3 dB), above 90 km/h Rayleigh-like (std 2.5 against 2.4 dB, 1 % fade -7.1 against -6.8 dB, D 9-12 against 9-13 dB^2 for lags above 100 ms) with a slightly higher correlation at 50-150 ms than isotropic Rayleigh gives (D 9.4 against 12.7 dB^2 at 50-100 ms).** A uniformly slower channel does not fit: Rayleigh at fd x0.25 matches only the 5-30 km/h short lag (D 5.1) and is 3-6 times too large in the speed bins above. So the studies of tasks 0013, 0054 and 0057 (Rayleigh and Rician K = 6 dB at 5 and 13.4 Hz, `analysis/streaming_study_0054.py`, `analysis/clock_grid_0054.py`, `docs/cpp-port/streaming-rx-0054.md`) bracket the measured channel: Rician K = 6 dB 13.4 Hz is the typical highway-and-country case, Rayleigh 13.4 Hz the worst measured stretch (>90 km/h).
Limits: one power value per burst (15-85 ms of averaging) and spacing of at least 77 ms mean that fading above about 5-10 Hz is averaged and aliased: at 13 Hz the coherence time (about 30 ms) is shorter than the shortest lag, so for >60 km/h the structure function is saturated and only the marginal distribution (std, 1 % fade) and the amount of residual correlation distinguish K from Rayleigh, which is a weak discrimination (K 6 dB against Rayleigh is 1.3 against 2.4 dB std there, but the measured values depend on the 1.5 s running median and on shadowing by terrain, which the model does not contain). The fd of the models is the isotropic maximum v / lambda; real scattering concentrated ahead or behind lowers the effective Doppler, which can mimic a higher K. Power and SINR are also biased by the CFO and gain drift of the RTL-SDR (gain fixed; no AGC), by noise at deep fades (power includes the noise, SNR about 30 dB) and by the exclusion of clipped bursts (up to 157 on 134912Z, the strongest-signal stretches). No statement about frequency-selective fading is possible from burst power.
