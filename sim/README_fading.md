# Fading and rate-control simulations (2026-10-16)

| File | Purpose |
|---|---|
| `fading_coded.py` | coded link (K=7 BCC, ladder modes) over flat Rayleigh fading with Doppler (Jakes), pilots every 16 symbols, noisy pilot channel estimation (smoothing over W pilots, linear interpolation), CSI-weighted soft demapping |
| `fading_run.py` | PER curves and 10 %/1 % thresholds (average Es/N0) for fd = 0.5, 5, 13.4 Hz -> `fading_<mod>_<rate>_K2000_Rs28300.json` |
| `fading_abstraction.py` | fits an EESM link abstraction (beta, delta per constellation) to the detailed results -> `abstraction_params.json` |
| `ratecontrol.py` | closed-loop mode selection on a time-varying channel: bursts with base-mode header, header-only ACK, OLLA controller, genie reference, base-only reference |
| `rc_sweep.py` | goodput versus peak-power SNR and burst size for one Doppler frequency -> `rc_fd<fd>.json` |
| `rc_tune2.py` | the tuning run for the OLLA step sizes and the report filter |

Run order: `fading_run.py QPSK 1/2 7`, `fading_run.py 16QAM 3/4 16`, `fading_run.py 64QAM 5/6 24` (about 3-4 minutes each), `fading_abstraction.py`, then `rc_sweep.py 13.4`, `5`, `0.5` (about 4-5 minutes each).

## Results of the detailed fading simulation (250-byte codewords, 28.3 ksym/s, average Es/N0 for the packet error rate)
| Mode | AWGN 10 % | fd 0.5 Hz | fd 5 Hz | fd 13.4 Hz | frame time |
|---|---|---|---|---|---|
| QPSK 1/2 | 3.0 dB | 12.3 | 11.1 | 10.4 | 76 ms |
| 16-QAM 3/4 | 11.9 dB | 21.2 | 20.9 | 21.6 | 25 ms |
| 64-QAM 5/6 | 18.8 dB | 27.7 | 28.5 | 28.3 | 16 ms |
For the PER of 1 %: QPSK 1/2 21.8 / 18.1 / 14.1 dB, 16-QAM 3/4 29.6 / 28.7 / 28.5 dB, 64-QAM 5/6 36.9 / 38.8 / 37.2 dB. A quasi-static Rayleigh channel costs about 9-10 dB at 10 % PER (the outage law); only the long low-rate frames gain time diversity at higher Doppler.
Abstraction fit: EESM beta 2 (QPSK), 8 (16-QAM), 40 (64-QAM), extra loss delta 1.0 / 0.5 / 1.0 dB, remaining PER error about 30 % (rms of log10 PER 0.12-0.13).

## Closed-loop goodput (kbps, OLLA controller, burst 2048 bytes; peak-power SNR in 34 kHz; genie in brackets)
| Peak SNR | fd 0.5 Hz | fd 5 Hz | fd 13.4 Hz | base mode only |
|---|---|---|---|---|
| 10 dB | 7.1 (11.7) | 6.5 (7.1) | 7.3 (6.8) | 7.0 |
| 15 dB | 9.1 (26.1) | 10.3 (19.6) | 9.5 (20.0) | 11.4 |
| 20 dB | 17.2 (44.8) | 22.8 (33.8) | 25.3 (33.4) | 12.5 |
| 25 dB | 38.4 (64.2) | 33.4 (51.6) | 36.7 (49.5) | 12.7 |
| 30 dB | 59.4 (79.6) | 52.2 (69.2) | 54.0 (64.7) | 12.8 |
| 35 dB | 78.9 (87.8) | 70.7 (82.1) | 67.8 (80.3) | 12.8 |
Burst size (OLLA, fd 13.4 Hz): 512 / 1024 / 2048 / 4096 bytes give 39 / 56 / 68 / 76 kbps at 35 dB and 27 / 31 / 37 / 38 kbps at 25 dB. The values at 0.5 Hz scatter by about +-15 % (few independent fades in 400 s).

## Base rate 14.15 versus 7.075 ksym/s (`rc_base_compare.py`, `rc_base_compare.json`, 2026-10-17)
Header block counted as built (preamble 64 + header block 196 = 260 symbols: 18.4 ms at 14.15 k, 36.7 ms at 7.075 k). Goodput in kbps (OLLA controller) at peak-power SNR 5 / 10 / 15 / 20 / 25 / 30 / 35 dB:
| fd | base | burst | 5 | 10 | 15 | 20 | 25 | 30 | 35 |
|---|---|---|---|---|---|---|---|---|---|
| 13.4 Hz | 14.15 k | 2048 | 0.2 | 6.7 | 9.0 | 25.3 | 35.3 | 53.6 | 66.2 |
| 13.4 Hz | 7.075 k | 2048 | 1.8 | 5.5 | 12.9 | 24.4 | 31.1 | 46.2 | 58.0 |
| 13.4 Hz | 14.15 k | 4096 | 0.2 | 6.5 | 11.0 | 27.2 | 36.7 | 59.0 | 76.5 |
| 13.4 Hz | 7.075 k | 4096 | 1.7 | 5.6 | 12.7 | 26.2 | 33.7 | 54.1 | 68.5 |
| 5 Hz | 14.15 k | 2048 | 0.8 | 6.4 | 10.5 | 20.5 | 34.8 | 51.9 | 69.8 |
| 5 Hz | 7.075 k | 2048 | 1.6 | 5.7 | 8.7 | 23.0 | 31.5 | 45.4 | 59.3 |
| 0.5 Hz | 14.15 k | 2048 | 2.6 | 7.2 | 9.3 | 18.5 | 37.6 | 57.8 | 78.3 |
| 0.5 Hz | 7.075 k | 2048 | 2.8 | 5.0 | 7.0 | 18.4 | 33.4 | 49.1 | 64.8 |
Base-mode-only goodput at 25 dB: 12.7 kbps (14.15 k) against 6.4 kbps (7.075 k). The earlier tables in this file used a header of 246 symbols; the corrected 260 symbols change them by at most 2 kbps.
