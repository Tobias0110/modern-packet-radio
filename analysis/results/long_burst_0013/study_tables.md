# Long bursts, 16-QAM 1/2 at 28.3 ksym/s, flat Rayleigh emulator + AWGN (task 0013)

Codeword failure rate (CRC-32) per codeword index of the burst; SNR = average-power SNR in 34 kHz; the last column is the number of bursts. `before` = repository receiver, `after` = with the phase unwrapping fix, `oracle` = true emulator gain (times one fitted complex constant and a phase ramp), `simrx` = receiver of sim/fading_coded.py (W 3 / 5 pilots, as sim/fading_run.py) on the same equalizer outputs.


## fd 13.4 Hz, 2048 bytes (5 codewords), 30 dB

| Receiver | PER all | cw 0 | cw 1 | cw 2 | cw 3 | cw 4 | headers lost | bursts |
|---|---|---|---|---|---|---|---|---|
| before (phase wrap) | 0.138 | 0.123 | 0.146 | 0.166 | 0.128 | 0.128 | 2 | 400 |
| after (unwrapped) | 0.012 | 0.020 | 0.010 | 0.005 | 0.005 | 0.020 | 2 | 400 |
| oracle (true gain) | 0.010 | 0.020 | 0.003 | 0.003 | 0.003 | 0.020 | 2 | 400 |
| sim receiver (W=3) | 0.016 | 0.023 | 0.010 | 0.005 | 0.005 | 0.035 | 2 | 400 |

## fd 13.4 Hz, 2048 bytes (5 codewords), 25 dB

| Receiver | PER all | cw 0 | cw 1 | cw 2 | cw 3 | cw 4 | headers lost | bursts |
|---|---|---|---|---|---|---|---|---|
| before (phase wrap) | 0.125 | 0.127 | 0.130 | 0.118 | 0.125 | 0.127 | 0 | 400 |
| after (unwrapped) | 0.017 | 0.022 | 0.005 | 0.000 | 0.010 | 0.047 | 0 | 400 |
| oracle (true gain) | 0.010 | 0.017 | 0.002 | 0.002 | 0.002 | 0.027 | 0 | 400 |
| sim receiver (W=3) | 0.022 | 0.032 | 0.007 | 0.005 | 0.010 | 0.055 | 0 | 400 |

## fd 13.4 Hz, 512 bytes (2 codewords), 30 dB

| Receiver | PER all | cw 0 | cw 1 | headers lost | bursts |
|---|---|---|---|---|---|
| before (phase wrap) | 0.017 | 0.020 | 0.015 | 0 | 400 |
| after (unwrapped) | 0.009 | 0.007 | 0.010 | 0 | 400 |
| oracle (true gain) | 0.005 | 0.005 | 0.005 | 0 | 400 |
| sim receiver (W=3) | 0.009 | 0.007 | 0.010 | 0 | 400 |

## fd 13.4 Hz, 512 bytes (2 codewords), 25 dB

| Receiver | PER all | cw 0 | cw 1 | headers lost | bursts |
|---|---|---|---|---|---|
| before (phase wrap) | 0.026 | 0.033 | 0.020 | 3 | 400 |
| after (unwrapped) | 0.005 | 0.005 | 0.005 | 3 | 400 |
| oracle (true gain) | 0.008 | 0.008 | 0.008 | 3 | 400 |
| sim receiver (W=3) | 0.005 | 0.005 | 0.005 | 3 | 400 |

## fd 5 Hz, 2048 bytes (5 codewords), 30 dB

| Receiver | PER all | cw 0 | cw 1 | cw 2 | cw 3 | cw 4 | headers lost | bursts |
|---|---|---|---|---|---|---|---|---|
| before (phase wrap) | 0.018 | 0.027 | 0.022 | 0.012 | 0.015 | 0.015 | 0 | 400 |
| after (unwrapped) | 0.001 | 0.002 | 0.002 | 0.000 | 0.000 | 0.000 | 0 | 400 |
| oracle (true gain) | 0.001 | 0.002 | 0.002 | 0.000 | 0.000 | 0.000 | 0 | 400 |
| sim receiver (W=5) | 0.001 | 0.002 | 0.002 | 0.000 | 0.002 | 0.000 | 0 | 400 |

## fd 5 Hz, 2048 bytes (5 codewords), 25 dB

| Receiver | PER all | cw 0 | cw 1 | cw 2 | cw 3 | cw 4 | headers lost | bursts |
|---|---|---|---|---|---|---|---|---|
| before (phase wrap) | 0.026 | 0.038 | 0.025 | 0.015 | 0.018 | 0.033 | 2 | 400 |
| after (unwrapped) | 0.009 | 0.008 | 0.005 | 0.005 | 0.010 | 0.018 | 2 | 400 |
| oracle (true gain) | 0.010 | 0.013 | 0.008 | 0.005 | 0.013 | 0.013 | 2 | 400 |
| sim receiver (W=5) | 0.010 | 0.008 | 0.008 | 0.005 | 0.008 | 0.020 | 2 | 400 |

## fd 5 Hz, 512 bytes (2 codewords), 30 dB

| Receiver | PER all | cw 0 | cw 1 | headers lost | bursts |
|---|---|---|---|---|---|
| before (phase wrap) | 0.001 | 0.002 | 0.000 | 0 | 400 |
| after (unwrapped) | 0.000 | 0.000 | 0.000 | 0 | 400 |
| oracle (true gain) | 0.001 | 0.000 | 0.002 | 0 | 400 |
| sim receiver (W=5) | 0.000 | 0.000 | 0.000 | 0 | 400 |

## fd 5 Hz, 512 bytes (2 codewords), 25 dB

| Receiver | PER all | cw 0 | cw 1 | headers lost | bursts |
|---|---|---|---|---|---|
| before (phase wrap) | 0.011 | 0.007 | 0.015 | 0 | 400 |
| after (unwrapped) | 0.011 | 0.007 | 0.015 | 0 | 400 |
| oracle (true gain) | 0.011 | 0.007 | 0.015 | 0 | 400 |
| sim receiver (W=5) | 0.011 | 0.007 | 0.015 | 0 | 400 |

## Channel-estimate error and noise-variance estimate (receiver `before` and `after`, 2048 bytes, 30 dB)

Gain error = mean |g_est - g_true|^2 over the symbols of a codeword divided by the mean |g_true|^2 (g_true: emulator gain times the fitted equalizer constant and ramp). Noise ratio = noise variance used by the receiver (one value per burst) over the actual error power of the codeword against the true transmitted symbols and the true gain (median over codewords, dB).

| fd (Hz) | Receiver | median gain error (dB) | mean gain error (dB) | 99th percentile (dB) | noise est/true median (dB) | by codeword (dB) | SINR est - true (dB) |
|---|---|---|---|---|---|---|---|
| 13.4 | before (phase wrap) | -35.0 | -22.5 | -12.1 | 0.37 | 0.17 0.66 0.66 0.45 -0.11 | -0.42 |
| 13.4 | after (unwrapped) | -38.4 | -32.1 | -20.9 | 0.37 | 0.17 0.66 0.66 0.45 -0.11 | -0.42 |
| 13.4 | oracle (true gain) | nan | nan | nan | 0.01 | -0.28 0.23 0.33 0.12 -0.43 | -0.01 |
| 5 | before (phase wrap) | -41.9 | -30.8 | -16.6 | 0.22 | 0.20 0.19 0.24 0.24 0.22 | -0.25 |
| 5 | after (unwrapped) | -42.2 | -40.8 | -33.8 | 0.22 | 0.20 0.19 0.24 0.24 0.22 | -0.25 |
| 5 | oracle (true gain) | nan | nan | nan | -0.05 | -0.04 -0.08 -0.03 -0.03 -0.08 | 0.05 |

Gain error in 8 time bins along the payload (median over bursts of the per-bin error, dB), 2048 bytes, 30 dB:

| fd (Hz) | Receiver | bin 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|---|---|
| 13.4 | before (phase wrap) | -37.1 | -37.1 | -37.2 | -37.0 | -37.5 | -37.2 | -36.6 | -36.4 |
| 13.4 | after (unwrapped) | -38.2 | -38.5 | -38.7 | -38.6 | -38.8 | -38.7 | -38.5 | -37.8 |
| 5 | before (phase wrap) | -41.3 | -41.7 | -42.0 | -42.1 | -42.2 | -42.3 | -42.5 | -41.9 |
| 5 | after (unwrapped) | -41.5 | -41.9 | -42.2 | -42.5 | -42.5 | -42.6 | -42.6 | -42.2 |

## Codeword failure rate versus the pilot-derived SINR of the codeword (2048 bytes, 30 and 25 dB pooled)

SINR = mean |g_est|^2 of the codeword over the burst noise variance estimate; the last rows give the failure rate versus the EESM (beta 8) of the TRUE per-symbol SNR, i.e. what a perfectly tracked receiver sees.

| fd | Receiver | key | -99..14 | 14..18 | 18..22 | 22..26 | 26..30 | 30..99 |
|---|---|---|---|---|---|---|---|---|
| 13.4 | before (phase wrap) | pilot SINR | 0.385 (234) | 0.114 (289) | 0.144 (644) | 0.117 (1210) | 0.110 (1204) | 0.086 (409) |
| 13.4 | before (phase wrap) | true EESM | 0.205 (906) | 0.128 (1427) | 0.099 (978) | 0.095 (526) | 0.070 (143) | 0.000 (10) |
| 13.4 | after (unwrapped) | pilot SINR | 0.231 (234) | 0.014 (289) | 0.000 (644) | 0.000 (1210) | 0.000 (1204) | 0.000 (409) |
| 13.4 | after (unwrapped) | true EESM | 0.064 (906) | 0.000 (1427) | 0.000 (978) | 0.000 (526) | 0.000 (143) | 0.000 (10) |
| 13.4 | oracle (true gain) | pilot SINR | 0.199 (181) | 0.016 (256) | 0.000 (587) | 0.000 (1185) | 0.000 (1256) | 0.000 (525) |
| 13.4 | oracle (true gain) | true EESM | 0.046 (865) | 0.000 (1446) | 0.000 (995) | 0.000 (530) | 0.000 (143) | 0.000 (11) |
| 5 | before (phase wrap) | pilot SINR | 0.232 (95) | 0.031 (196) | 0.023 (652) | 0.023 (1145) | 0.012 (1195) | 0.007 (707) |
| 5 | before (phase wrap) | true EESM | 0.076 (472) | 0.022 (717) | 0.019 (935) | 0.014 (976) | 0.006 (699) | 0.000 (191) |
| 5 | after (unwrapped) | pilot SINR | 0.200 (95) | 0.005 (196) | 0.000 (652) | 0.000 (1145) | 0.000 (1195) | 0.000 (707) |
| 5 | after (unwrapped) | true EESM | 0.042 (472) | 0.000 (717) | 0.000 (935) | 0.000 (976) | 0.000 (699) | 0.000 (191) |
| 5 | oracle (true gain) | pilot SINR | 0.223 (94) | 0.005 (196) | 0.000 (610) | 0.000 (1095) | 0.000 (1213) | 0.000 (782) |
| 5 | oracle (true gain) | true EESM | 0.046 (479) | 0.000 (719) | 0.000 (921) | 0.000 (983) | 0.000 (696) | 0.000 (192) |

## Sample-clock search over long bursts (2048 bytes, fd 13.4 Hz, 30 dB, 16-QAM 1/2)

True clock offset of the emulated recording: 0 or +-50 ppm (recording resampled by cubic interpolation, the sign convention of the estimate is the opposite of the injected one). Estimate = `sfo_ppm` of the receiver; std over bursts.

| Variant | PER all | cw 0 | cw 1 | cw 2 | cw 3 | cw 4 | estimate mean (ppm) | estimate std (ppm) | bursts |
|---|---|---|---|---|---|---|---|---|---|
| search, 12-pilot tracker (default) | 0.007 | 0.010 | 0.003 | 0.003 | 0.003 | 0.013 | 0.7 | 12.4 | 300 |
| search, 3-pilot tracker | 0.005 | 0.007 | 0.003 | 0.003 | 0.003 | 0.007 | 0.2 | 4.9 | 300 |
| search, 5-pilot tracker | 0.005 | 0.003 | 0.003 | 0.003 | 0.003 | 0.010 | 0.0 | 6.1 | 300 |
| no search | 0.003 | 0.003 | 0.003 | 0.003 | 0.003 | 0.003 | 0.0 | 0.0 | 300 |
| +50 ppm, search, 12-pilot tracker (default) | 0.005 | 0.010 | 0.003 | 0.003 | 0.003 | 0.007 | -49.2 | 12.3 | 300 |
| +50 ppm, search, 3-pilot tracker | 0.005 | 0.007 | 0.003 | 0.003 | 0.003 | 0.007 | -50.0 | 5.0 | 300 |
| +50 ppm, search, 5-pilot tracker | 0.005 | 0.003 | 0.003 | 0.003 | 0.003 | 0.010 | -49.9 | 9.7 | 300 |
| +50 ppm, no search | 0.185 | 0.182 | 0.013 | 0.017 | 0.064 | 0.646 | 0.0 | 0.0 | 300 |
| -50 ppm, search (default) | 0.008 | 0.010 | 0.003 | 0.003 | 0.003 | 0.020 | 50.4 | 12.6 | 300 |
