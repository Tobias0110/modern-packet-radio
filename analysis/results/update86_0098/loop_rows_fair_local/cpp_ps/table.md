<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Two-modem IQ loop: goodput table (task 0086 D.6 / F.2)

Made by `tools/loop_table.py` (commit aafe391+dirty, 2026-12-20 14:04, 24 transfers + their model runs, 43.5 s wall with --jobs 2). Seeds [1, 2, 3] (one transfer per row and seed; the run is deterministic per seed). Nothing transmitted.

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
| ALPINE | 20 | auto | 1000 | 1 | yes | 10.55 | 12.65 | -2.10 | - | 5 / 0 | 0 | 1 (0) | 0 / 1 (0) | 23.0 | 7.7 | 70.8 | 44.5 |  |
| ALPINE | 20 | auto | 1000 | 2 | yes | 5.91 | 12.85 | -6.94 | - | 9 / 0 | 7 | 5 (0) | 0 / 3 (0) | 26.1 | 8.1 | 71.9 | 44.5 |  |
| ALPINE | 20 | auto | 1000 | 3 | yes | 8.24 | 12.30 | -4.06 | - | 5 / 0 | 3 | 1 (0) | 0 / 0 (0) | 14.8 | 9.4 | 64.4 | 43.5 |  |
| ALPINE | 20 | auto | 100000 | 1 | yes | 35.22 | 87.01 | -51.79 | - | 25 / 0 | 42 | 9 (0) | 0 / 4 (0) | 16.2 | 87.0 | 143.6 | 44.2 |  |
| ALPINE | 20 | auto | 100000 | 2 | yes | 50.86 | 90.26 | -39.40 | - | 18 / 0 | 26 | 2 (0) | 0 / 0 (0) | 11.8 | 82.9 | 135.2 | 45.7 |  |
| ALPINE | 20 | auto | 100000 | 3 | yes | 48.48 | 84.52 | -36.04 | - | 18 / 0 | 32 | 2 (0) | 0 / 0 (0) | 11.7 | 87.6 | 139.6 | 43.7 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 1000 | 1 | yes | 8.80 | 14.97 | -6.18 | - | 8 / 0 | 1 | 4 (0) | 0 / 5 (0) | 41.1 | 6.7 | 87.9 | 43.5 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 1000 | 2 | yes | 7.27 | 14.97 | -7.70 | - | 6 / 0 | 0 | 2 (0) | 0 / 3 (0) | 40.4 | 7.3 | 87.7 | 45.8 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 1000 | 3 | yes | 7.41 | 14.97 | -7.57 | - | 6 / 0 | 1 | 2 (0) | 0 / 1 (0) | 37.0 | 7.3 | 84.3 | 44.0 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 1 | yes | 51.21 | 60.50 | -9.28 | - | 19 / 0 | 21 | 3 (0) | 0 / 1 (0) | 15.3 | 77.4 | 133.4 | 45.7 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 2 | yes | 53.75 | 60.50 | -6.75 | - | 19 / 0 | 6 | 3 (0) | 0 / 3 (0) | 20.9 | 72.6 | 134.0 | 46.4 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 3 | yes | 48.72 | 60.50 | -11.78 | - | 20 / 0 | 33 | 4 (0) | 0 / 1 (0) | 18.4 | 77.2 | 136.2 | 44.1 |  |
| ALPINE | 30 | auto | 1000 | 1 | yes | 10.65 | 13.02 | -2.37 | - | 4 / 0 | 0 | 0 (0) | 0 / 0 (0) | 17.2 | 8.1 | 65.6 | 44.5 |  |
| ALPINE | 30 | auto | 1000 | 2 | yes | 10.65 | 13.02 | -2.37 | - | 4 / 0 | 0 | 0 (0) | 0 / 0 (0) | 17.2 | 8.1 | 65.6 | 44.5 |  |
| ALPINE | 30 | auto | 1000 | 3 | yes | 8.31 | 13.02 | -4.71 | - | 6 / 0 | 3 | 2 (0) | 0 / 1 (0) | 20.7 | 8.4 | 69.3 | 44.9 |  |
| ALPINE | 30 | auto | 100000 | 1 | yes | 78.49 | 90.88 | -12.39 | - | 17 / 0 | 16 | 1 (0) | 0 / 0 (0) | 12.1 | 55.7 | 108.0 | 45.1 |  |
| ALPINE | 30 | auto | 100000 | 2 | yes | 84.36 | 90.88 | -6.52 | - | 16 / 0 | 0 | 0 (0) | 0 / 0 (0) | 12.1 | 54.9 | 107.3 | 43.8 |  |
| ALPINE | 30 | auto | 100000 | 3 | yes | 72.78 | 90.88 | -18.10 | - | 18 / 0 | 32 | 2 (0) | 0 / 0 (0) | 11.9 | 57.0 | 109.1 | 44.6 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 1000 | 1 | yes | 9.22 | 16.30 | -7.08 | - | 6 / 0 | 0 | 2 (0) | 0 / 2 (0) | 38.6 | 6.6 | 85.4 | 40.6 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 1000 | 2 | yes | 5.58 | 16.30 | -10.73 | - | 10 / 0 | 0 | 6 (0) | 0 / 8 (0) | 44.8 | 6.0 | 90.8 | 46.8 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 1000 | 3 | yes | 5.58 | 16.30 | -10.73 | - | 9 / 0 | 0 | 5 (0) | 0 / 6 (0) | 43.0 | 6.1 | 89.1 | 45.0 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 1 | yes | 72.02 | 85.10 | -13.08 | - | 19 / 0 | 16 | 3 (0) | 0 / 2 (0) | 19.6 | 54.3 | 114.2 | 44.8 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 2 | yes | 73.51 | 85.10 | -11.59 | - | 20 / 0 | 0 | 4 (0) | 0 / 5 (0) | 23.0 | 48.4 | 111.7 | 43.7 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 3 | yes | 68.73 | 85.10 | -16.38 | - | 21 / 0 | 16 | 5 (0) | 0 / 5 (0) | 22.5 | 49.6 | 112.3 | 44.3 |  |
