<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Two-modem IQ loop: goodput table (task 0086 D.6 / F.2)

Made by `tools/loop_table.py` (commit aafe391+dirty, 2026-12-20 14:03, 24 transfers + their model runs, 40.3 s wall with --jobs 2). Seeds [1, 2, 3] (one transfer per row and seed; the run is deterministic per seed). Nothing transmitted.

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
| ALPINE | 20 | auto | 100000 | 1 | yes | 36.36 | 87.01 | -50.65 | - | 24 / 0 | 44 | 8 (0) | 0 / 3 (0) | 15.8 | 88.1 | 144.3 | 44.0 |  |
| ALPINE | 20 | auto | 100000 | 2 | yes | 48.16 | 90.26 | -42.10 | - | 19 / 0 | 28 | 3 (0) | 0 / 0 (0) | 11.3 | 82.9 | 134.6 | 44.1 |  |
| ALPINE | 20 | auto | 100000 | 3 | yes | 49.05 | 84.52 | -35.47 | - | 19 / 0 | 33 | 3 (0) | 0 / 0 (0) | 12.0 | 81.3 | 133.8 | 44.7 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 1000 | 1 | yes | 6.61 | 14.97 | -8.36 | - | 8 / 0 | 0 | 4 (0) | 0 / 5 (0) | 39.8 | 6.8 | 86.9 | 45.8 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 1000 | 2 | yes | 9.29 | 14.97 | -5.69 | - | 5 / 0 | 0 | 1 (0) | 0 / 1 (0) | 34.2 | 7.8 | 82.4 | 43.0 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 1000 | 3 | yes | 7.14 | 14.97 | -7.84 | - | 7 / 0 | 1 | 3 (0) | 0 / 2 (0) | 36.8 | 7.1 | 83.7 | 43.0 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 1 | yes | 50.44 | 60.50 | -10.06 | - | 22 / 0 | 20 | 6 (0) | 0 / 5 (0) | 19.1 | 67.3 | 127.1 | 45.9 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 2 | yes | 54.86 | 60.50 | -5.64 | - | 21 / 0 | 5 | 5 (0) | 1 / 4 (0) | 21.9 | 68.9 | 131.4 | 45.5 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 3 | yes | 52.22 | 60.50 | -8.28 | - | 21 / 0 | 12 | 5 (0) | 0 / 2 (0) | 20.0 | 67.7 | 130.4 | 45.5 |  |
| ALPINE | 30 | auto | 1000 | 1 | yes | 10.65 | 13.02 | -2.37 | - | 4 / 0 | 0 | 0 (0) | 0 / 0 (0) | 17.2 | 8.1 | 65.6 | 44.5 |  |
| ALPINE | 30 | auto | 1000 | 2 | yes | 10.65 | 13.02 | -2.37 | - | 4 / 0 | 0 | 0 (0) | 0 / 0 (0) | 17.2 | 8.1 | 65.6 | 44.5 |  |
| ALPINE | 30 | auto | 1000 | 3 | yes | 8.25 | 13.02 | -4.77 | - | 5 / 0 | 3 | 1 (0) | 0 / 0 (0) | 15.6 | 9.1 | 65.1 | 44.9 |  |
| ALPINE | 30 | auto | 100000 | 1 | yes | 78.49 | 90.88 | -12.39 | - | 18 / 0 | 16 | 2 (0) | 0 / 1 (0) | 14.3 | 52.9 | 107.4 | 44.7 |  |
| ALPINE | 30 | auto | 100000 | 2 | yes | 84.36 | 90.88 | -6.52 | - | 16 / 0 | 0 | 0 (0) | 0 / 0 (0) | 12.1 | 54.9 | 107.3 | 43.8 |  |
| ALPINE | 30 | auto | 100000 | 3 | yes | 72.87 | 90.88 | -18.01 | - | 21 / 0 | 32 | 5 (0) | 0 / 4 (0) | 17.8 | 49.6 | 107.6 | 43.2 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 1000 | 1 | yes | 7.41 | 16.30 | -8.89 | - | 7 / 0 | 0 | 3 (0) | 0 / 3 (0) | 40.1 | 6.4 | 86.8 | 44.1 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 1000 | 2 | yes | 9.76 | 16.30 | -6.54 | - | 5 / 0 | 0 | 1 (0) | 0 / 1 (0) | 36.4 | 6.9 | 83.7 | 44.0 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 1000 | 3 | yes | 7.41 | 16.30 | -8.89 | - | 7 / 0 | 1 | 3 (0) | 0 / 2 (0) | 40.1 | 6.4 | 85.5 | 44.0 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 1 | yes | 70.81 | 85.10 | -14.30 | - | 20 / 0 | 16 | 4 (0) | 0 / 3 (0) | 21.2 | 51.8 | 113.4 | 44.0 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 2 | yes | 77.76 | 85.10 | -7.35 | - | 20 / 0 | 0 | 4 (0) | 0 / 5 (0) | 23.1 | 48.4 | 112.0 | 44.1 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 3 | yes | 74.07 | 85.10 | -11.03 | - | 20 / 0 | 4 | 4 (0) | 0 / 2 (0) | 21.1 | 49.0 | 111.4 | 43.4 |  |
