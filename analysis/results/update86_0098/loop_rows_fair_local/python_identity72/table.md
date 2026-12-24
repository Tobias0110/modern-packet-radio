<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Two-modem IQ loop: goodput table (task 0086 D.6 / F.2)

Made by `tools/loop_table.py` (commit aafe391+dirty, 2026-12-20 14:01, 72 transfers + their model runs, 98.1 s wall with --jobs 2). Seeds [1, 2, 3] (one transfer per row and seed; the run is deterministic per seed). Nothing transmitted.

**Assumptions** (defaults; none tuned):
- Hardware profile of both stations `pi4_hat150` (time-outs, ACK slot, decode model of the link layer); decode time of the loop `pi_v3b`: the Pi NEON fit of task 0079 (`pi_v3b`: the V3b-on fit of task 0091) plus the I/O parts of pi_profile_0080; header-only bursts (ACK, probe) decode in c0 (assumption).
- Chip: device rate 150000 S/s, I2S period 128 frames.
- Chip: RX filter delay 0.031 ms (H3-era assumption of tnc/hwprofile.py, until HAT group 5 measures it).
- Chip: TX filter delay 0 ms, chip turn-around 0 ms (not known: parameters, 0 by default).
- Chip: per station carrier offset uniform +-2500 Hz, sample clock +-25 ppm, fixed per run.
- TX rate adapter: the tools' resampler proxy (the library has none); RX: the library adapter of the chain.
- Sender time-out in stream time (`ack_rule` stream): an ACK whose end lies in the sender's stream before the time-out counts; the sender's next step waits for its detection (column ACK detect). One exchange at a time, no third station, the channel idle for listen-before-talk.
- Channel per attempt (`sim/cmp.py` draw_channel / apply_channel, the same draw for the data and its ACK), AWGN at the stated Es/N0 of a 28.3 ksym/s payload at constant TX power. The model column runs the same transfer on ChannelEnv (AWGN PER tables at the same SNR, no multipath): for ALPINE / STRESS the model has no fading, so its goodput is an upper reference there.
- 'fixed' policy modes by Es/N0: {'15': 'QPSK 3/4', '30': '64-QAM 3/4', '20': '16-QAM 3/4', '25': '16-QAM 3/4', '35': '64-QAM 3/4'}. 'auto' = the link's rate controller (the native profile's default).
- Late decodes (after the sender's time-out) are not handed to the link layer (the receiver would hold a duplicate).

Columns: wait = burst end in the receive stream -> chain result (scan wait, look-ahead, hand-over, block); decode = decode-time model; ACK end = data burst end -> ACK end in the sender's stream; ACK detect = the sender's ACK detection beyond run_exchange's slot (stream reading). Time-outs: data not decoded before the sender's time-out / ACK ended after the time-out (of them probes).

## Table 1: receiver at scan 10 ms, 1024-sample blocks

| scenario | Es/N0 dB | policy | size B | seed | ok | goodput kbit/s | model kbit/s | diff kbit/s | prev diff | data bursts / probes | cw lost | retries (model) | time-outs: RX late / ACK late (probe) | wait ms | decode ms | ACK end ms | ACK detect ms | conflicts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ALPINE | 20 | auto | 1000 | 1 | yes | 10.54 | 12.65 | -2.11 | - | 7 / 0 | 0 | 3 (0) | 0 / 4 (0) | 30.8 | 6.9 | 77.9 | 45.5 |  |
| ALPINE | 20 | auto | 1000 | 2 | yes | 6.33 | 12.85 | -6.52 | - | 7 / 0 | 5 | 3 (0) | 0 / 0 (0) | 18.6 | 8.3 | 63.7 | 45.1 |  |
| ALPINE | 20 | auto | 1000 | 3 | yes | 8.13 | 12.30 | -4.17 | - | 8 / 0 | 3 | 4 (0) | 0 / 3 (0) | 26.8 | 7.8 | 74.8 | 44.9 |  |
| ALPINE | 20 | auto | 10000 | 1 | yes | 42.28 | 52.52 | -10.24 | - | 6 / 0 | 3 | 1 (0) | 0 / 0 (0) | 15.6 | 22.8 | 78.7 | 43.7 |  |
| ALPINE | 20 | auto | 10000 | 2 | yes | 29.07 | 56.72 | -27.64 | - | 8 / 0 | 19 | 3 (0) | 0 / 0 (0) | 13.9 | 26.3 | 80.5 | 44.5 |  |
| ALPINE | 20 | auto | 10000 | 3 | yes | 32.81 | 48.22 | -15.41 | - | 9 / 0 | 16 | 4 (0) | 0 / 4 (0) | 26.3 | 23.7 | 90.4 | 42.8 |  |
| ALPINE | 20 | auto | 100000 | 1 | yes | 36.36 | 87.01 | -50.65 | - | 24 / 0 | 44 | 8 (0) | 0 / 3 (0) | 15.8 | 88.1 | 144.3 | 44.0 |  |
| ALPINE | 20 | auto | 100000 | 2 | yes | 48.16 | 90.26 | -42.10 | - | 19 / 0 | 28 | 3 (0) | 0 / 0 (0) | 11.3 | 82.9 | 134.6 | 44.1 |  |
| ALPINE | 20 | auto | 100000 | 3 | yes | 49.05 | 84.52 | -35.47 | - | 19 / 0 | 33 | 3 (0) | 0 / 0 (0) | 12.0 | 81.3 | 133.8 | 44.7 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 1000 | 1 | yes | 6.61 | 14.97 | -8.36 | - | 8 / 0 | 0 | 4 (0) | 0 / 5 (0) | 39.8 | 6.8 | 86.9 | 45.8 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 1000 | 2 | yes | 9.29 | 14.97 | -5.69 | - | 5 / 0 | 0 | 1 (0) | 0 / 1 (0) | 34.2 | 7.8 | 82.4 | 43.0 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 1000 | 3 | yes | 7.14 | 14.97 | -7.84 | - | 7 / 0 | 1 | 3 (0) | 0 / 2 (0) | 36.8 | 7.1 | 83.7 | 43.0 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 10000 | 1 | yes | 33.27 | 47.66 | -14.39 | - | 12 / 0 | 1 | 7 (0) | 0 / 9 (0) | 39.2 | 15.6 | 95.2 | 46.9 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 10000 | 2 | yes | 36.47 | 47.66 | -11.20 | - | 9 / 0 | 1 | 4 (0) | 1 / 3 (0) | 35.6 | 20.8 | 98.3 | 45.6 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 10000 | 3 | yes | 34.45 | 47.66 | -13.22 | - | 8 / 0 | 1 | 3 (0) | 0 / 2 (0) | 33.9 | 20.8 | 96.3 | 44.7 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 1 | yes | 50.44 | 60.50 | -10.06 | - | 22 / 0 | 20 | 6 (0) | 0 / 5 (0) | 19.1 | 67.3 | 127.1 | 45.9 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 2 | yes | 54.86 | 60.50 | -5.64 | - | 21 / 0 | 5 | 5 (0) | 1 / 4 (0) | 21.9 | 68.9 | 131.4 | 45.5 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 3 | yes | 52.22 | 60.50 | -8.28 | - | 21 / 0 | 12 | 5 (0) | 0 / 2 (0) | 20.0 | 67.7 | 130.4 | 45.5 |  |
| ALPINE | 30 | auto | 1000 | 1 | yes | 10.65 | 13.02 | -2.37 | - | 4 / 0 | 0 | 0 (0) | 0 / 0 (0) | 17.2 | 8.1 | 65.6 | 44.5 |  |
| ALPINE | 30 | auto | 1000 | 2 | yes | 10.65 | 13.02 | -2.37 | - | 4 / 0 | 0 | 0 (0) | 0 / 0 (0) | 17.2 | 8.1 | 65.6 | 44.5 |  |
| ALPINE | 30 | auto | 1000 | 3 | yes | 8.25 | 13.02 | -4.77 | - | 5 / 0 | 3 | 1 (0) | 0 / 0 (0) | 15.6 | 9.1 | 65.1 | 44.9 |  |
| ALPINE | 30 | auto | 10000 | 1 | yes | 52.30 | 59.25 | -6.95 | - | 5 / 0 | 0 | 0 (0) | 0 / 0 (0) | 16.3 | 21.8 | 78.4 | 44.7 |  |
| ALPINE | 30 | auto | 10000 | 2 | yes | 52.30 | 59.25 | -6.95 | - | 5 / 0 | 0 | 0 (0) | 0 / 0 (0) | 16.3 | 21.8 | 78.4 | 44.7 |  |
| ALPINE | 30 | auto | 10000 | 3 | yes | 36.05 | 59.25 | -23.20 | - | 6 / 0 | 16 | 1 (0) | 0 / 0 (0) | 15.5 | 29.4 | 85.1 | 44.0 |  |
| ALPINE | 30 | auto | 100000 | 1 | yes | 78.49 | 90.88 | -12.39 | - | 18 / 0 | 16 | 2 (0) | 0 / 1 (0) | 14.3 | 52.9 | 107.4 | 44.7 |  |
| ALPINE | 30 | auto | 100000 | 2 | yes | 84.36 | 90.88 | -6.52 | - | 16 / 0 | 0 | 0 (0) | 0 / 0 (0) | 12.1 | 54.9 | 107.3 | 43.8 |  |
| ALPINE | 30 | auto | 100000 | 3 | yes | 72.87 | 90.88 | -18.01 | - | 21 / 0 | 32 | 5 (0) | 0 / 4 (0) | 17.8 | 49.6 | 107.6 | 43.2 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 1000 | 1 | yes | 7.41 | 16.30 | -8.89 | - | 7 / 0 | 0 | 3 (0) | 0 / 3 (0) | 40.1 | 6.4 | 86.8 | 44.1 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 1000 | 2 | yes | 9.76 | 16.30 | -6.54 | - | 5 / 0 | 0 | 1 (0) | 0 / 1 (0) | 36.4 | 6.9 | 83.7 | 44.0 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 1000 | 3 | yes | 7.41 | 16.30 | -8.89 | - | 7 / 0 | 1 | 3 (0) | 0 / 2 (0) | 40.1 | 6.4 | 85.5 | 44.0 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 10000 | 1 | yes | 41.40 | 61.95 | -20.56 | - | 8 / 0 | 0 | 3 (0) | 0 / 3 (0) | 36.3 | 15.9 | 92.6 | 44.2 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 10000 | 2 | yes | 47.81 | 61.95 | -14.14 | - | 6 / 0 | 0 | 1 (0) | 0 / 1 (0) | 31.9 | 19.6 | 92.0 | 44.2 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 10000 | 3 | yes | 41.40 | 61.95 | -20.56 | - | 11 / 0 | 1 | 6 (0) | 0 / 6 (0) | 41.1 | 13.0 | 94.3 | 44.9 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 1 | yes | 70.81 | 85.10 | -14.30 | - | 20 / 0 | 16 | 4 (0) | 0 / 3 (0) | 21.2 | 51.8 | 113.4 | 44.0 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 2 | yes | 77.76 | 85.10 | -7.35 | - | 20 / 0 | 0 | 4 (0) | 0 / 5 (0) | 23.1 | 48.4 | 112.0 | 44.1 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 3 | yes | 74.07 | 85.10 | -11.03 | - | 20 / 0 | 4 | 4 (0) | 0 / 2 (0) | 21.1 | 49.0 | 111.4 | 43.4 |  |
| STRESS | 25 | auto | 1000 | 1 | yes | 10.37 | 13.02 | -2.65 | - | 4 / 0 | 0 | 0 (0) | 0 / 0 (0) | 18.2 | 8.6 | 67.2 | 44.0 |  |
| STRESS | 25 | auto | 1000 | 2 | yes | 10.65 | 13.02 | -2.37 | - | 4 / 0 | 0 | 0 (0) | 0 / 0 (0) | 17.2 | 8.1 | 65.6 | 44.5 |  |
| STRESS | 25 | auto | 1000 | 3 | yes | 9.08 | 13.02 | -3.94 | - | 5 / 0 | 1 | 1 (0) | 0 / 0 (0) | 22.3 | 7.5 | 65.6 | 44.5 |  |
| STRESS | 25 | auto | 10000 | 1 | yes | 47.24 | 59.25 | -12.01 | - | 8 / 0 | 1 | 3 (0) | 0 / 4 (0) | 29.6 | 17.4 | 87.3 | 46.8 |  |
| STRESS | 25 | auto | 10000 | 2 | yes | 52.30 | 59.25 | -6.95 | - | 5 / 0 | 0 | 0 (0) | 0 / 0 (0) | 16.3 | 21.8 | 78.4 | 44.7 |  |
| STRESS | 25 | auto | 10000 | 3 | yes | 33.00 | 59.25 | -26.25 | - | 8 / 0 | 15 | 3 (0) | 0 / 0 (0) | 12.7 | 21.9 | 74.9 | 46.4 |  |
| STRESS | 25 | auto | 100000 | 1 | yes | 54.92 | 90.88 | -35.96 | - | 21 / 0 | 35 | 5 (0) | 0 / 0 (0) | 14.4 | 64.6 | 122.7 | 45.1 |  |
| STRESS | 25 | auto | 100000 | 2 | yes | 40.52 | 90.88 | -50.36 | - | 20 / 0 | 44 | 4 (0) | 0 / 0 (0) | 12.0 | 94.0 | 146.4 | 45.3 |  |
| STRESS | 25 | auto | 100000 | 3 | yes | 37.50 | 90.88 | -53.38 | - | 24 / 0 | 61 | 8 (0) | 0 / 4 (0) | 15.9 | 85.7 | 142.0 | 44.4 |  |
| STRESS | 25 | fixed 16-QAM 3/4 | 1000 | 1 | yes | 6.61 | 14.97 | -8.36 | - | 8 / 0 | 1 | 4 (0) | 0 / 5 (0) | 39.8 | 6.8 | 86.9 | 45.8 |  |
| STRESS | 25 | fixed 16-QAM 3/4 | 1000 | 2 | yes | 6.61 | 14.97 | -8.36 | - | 8 / 0 | 0 | 4 (0) | 0 / 5 (0) | 39.8 | 6.8 | 86.9 | 45.8 |  |
| STRESS | 25 | fixed 16-QAM 3/4 | 1000 | 3 | yes | 5.80 | 14.97 | -9.18 | - | 8 / 0 | 3 | 4 (0) | 0 / 3 (0) | 34.1 | 8.4 | 82.8 | 44.2 |  |
| STRESS | 25 | fixed 16-QAM 3/4 | 10000 | 1 | yes | 33.27 | 47.66 | -14.39 | - | 9 / 0 | 1 | 4 (0) | 0 / 5 (0) | 36.1 | 19.1 | 95.6 | 45.5 |  |
| STRESS | 25 | fixed 16-QAM 3/4 | 10000 | 2 | yes | 33.27 | 47.66 | -14.39 | - | 9 / 0 | 0 | 4 (0) | 0 / 5 (0) | 36.2 | 19.1 | 95.6 | 45.5 |  |
| STRESS | 25 | fixed 16-QAM 3/4 | 10000 | 3 | yes | 22.78 | 47.66 | -24.88 | - | 10 / 0 | 17 | 5 (0) | 0 / 3 (0) | 32.8 | 27.5 | 102.4 | 47.0 |  |
| STRESS | 25 | fixed 16-QAM 3/4 | 100000 | 1 | yes | 50.16 | 60.50 | -10.34 | - | 25 / 0 | 24 | 9 (0) | 0 / 9 (0) | 22.5 | 60.2 | 123.4 | 46.0 |  |
| STRESS | 25 | fixed 16-QAM 3/4 | 100000 | 2 | yes | 43.85 | 60.50 | -16.65 | - | 28 / 0 | 51 | 12 (0) | 1 / 6 (0) | 20.9 | 62.8 | 124.4 | 45.0 |  |
| STRESS | 25 | fixed 16-QAM 3/4 | 100000 | 3 | yes | 43.79 | 60.50 | -16.71 | - | 23 / 0 | 58 | 7 (0) | 0 / 3 (0) | 18.7 | 74.8 | 134.1 | 46.2 |  |
| STRESS | 35 | auto | 1000 | 1 | yes | 10.65 | 13.02 | -2.37 | - | 4 / 0 | 0 | 0 (0) | 0 / 0 (0) | 17.2 | 8.1 | 65.6 | 44.5 |  |
| STRESS | 35 | auto | 1000 | 2 | yes | 10.65 | 13.02 | -2.37 | - | 4 / 0 | 0 | 0 (0) | 0 / 0 (0) | 17.2 | 8.1 | 65.6 | 44.5 |  |
| STRESS | 35 | auto | 1000 | 3 | yes | 9.08 | 13.02 | -3.93 | - | 5 / 0 | 1 | 1 (0) | 0 / 0 (0) | 25.0 | 7.5 | 65.6 | 44.5 |  |
| STRESS | 35 | auto | 10000 | 1 | yes | 52.30 | 59.25 | -6.95 | - | 5 / 0 | 0 | 0 (0) | 0 / 0 (0) | 16.3 | 21.8 | 78.4 | 44.7 |  |
| STRESS | 35 | auto | 10000 | 2 | yes | 52.30 | 59.25 | -6.95 | - | 5 / 0 | 0 | 0 (0) | 0 / 0 (0) | 16.3 | 21.8 | 78.4 | 44.7 |  |
| STRESS | 35 | auto | 10000 | 3 | yes | 33.19 | 59.25 | -26.06 | - | 8 / 0 | 15 | 3 (0) | 0 / 0 (0) | 12.7 | 21.9 | 74.9 | 43.8 |  |
| STRESS | 35 | auto | 100000 | 1 | yes | 73.06 | 90.88 | -17.82 | - | 18 / 0 | 32 | 2 (0) | 0 / 0 (0) | 12.2 | 56.7 | 109.1 | 44.8 |  |
| STRESS | 35 | auto | 100000 | 2 | yes | 49.87 | 90.88 | -41.01 | - | 20 / 0 | 64 | 4 (0) | 0 / 0 (0) | 12.0 | 76.1 | 128.6 | 45.5 |  |
| STRESS | 35 | auto | 100000 | 3 | yes | 43.97 | 90.88 | -46.91 | - | 23 / 0 | 86 | 7 (0) | 0 / 0 (0) | 11.2 | 74.9 | 126.5 | 44.7 |  |
| STRESS | 35 | fixed 64-QAM 3/4 | 1000 | 1 | yes | 6.17 | 16.30 | -10.14 | - | 11 / 0 | 3 | 7 (0) | 0 / 7 (0) | 40.5 | 6.7 | 87.3 | 41.9 |  |
| STRESS | 35 | fixed 64-QAM 3/4 | 1000 | 2 | yes | 6.16 | 16.30 | -10.14 | - | 11 / 0 | 1 | 7 (0) | 0 / 8 (0) | 44.8 | 5.9 | 90.4 | 46.8 |  |
| STRESS | 35 | fixed 64-QAM 3/4 | 1000 | 3 | yes | 6.73 | 16.30 | -9.57 | - | 9 / 0 | 5 | 5 (0) | 0 / 4 (0) | 37.7 | 7.0 | 84.7 | 47.0 |  |
| STRESS | 35 | fixed 64-QAM 3/4 | 10000 | 1 | yes | 29.81 | 61.95 | -32.14 | - | 9 / 0 | 16 | 4 (0) | 0 / 3 (0) | 33.6 | 22.3 | 96.3 | 43.7 |  |
| STRESS | 35 | fixed 64-QAM 3/4 | 10000 | 2 | yes | 30.43 | 61.95 | -31.52 | - | 11 / 0 | 10 | 6 (0) | 0 / 5 (0) | 33.1 | 16.3 | 89.8 | 45.4 |  |
| STRESS | 35 | fixed 64-QAM 3/4 | 10000 | 3 | yes | 20.63 | 61.95 | -41.33 | - | 12 / 0 | 42 | 7 (0) | 0 / 3 (0) | 31.0 | 26.5 | 99.2 | 43.3 |  |
| STRESS | 35 | fixed 64-QAM 3/4 | 100000 | 1 | yes | 58.36 | 85.10 | -26.75 | - | 26 / 0 | 65 | 10 (0) | 0 / 6 (0) | 23.4 | 48.9 | 113.7 | 44.7 |  |
| STRESS | 35 | fixed 64-QAM 3/4 | 100000 | 2 | yes | 50.51 | 85.10 | -34.60 | - | 32 / 0 | 103 | 16 (0) | 1 / 8 (0) | 22.0 | 47.0 | 109.4 | 45.1 |  |
| STRESS | 35 | fixed 64-QAM 3/4 | 100000 | 3 | yes | 55.09 | 85.10 | -30.01 | - | 23 / 0 | 88 | 7 (0) | 0 / 1 (0) | 16.5 | 59.1 | 116.0 | 44.7 |  |
