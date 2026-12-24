<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Two-modem IQ loop: goodput table (task 0086 D.6 / F.2)

Made by `tools/loop_table.py` (commit aafe391+dirty, 2026-12-20 14:04, 24 transfers + their model runs, 40.0 s wall with --jobs 2). Seeds [1, 2, 3] (one transfer per row and seed; the run is deterministic per seed). Nothing transmitted.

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
| ALPINE | 20 | auto | 1000 | 1 | yes | 10.55 | 12.65 | -2.10 | - | 7 / 0 | 0 | 3 (0) | 0 / 4 (0) | 31.3 | 6.9 | 78.5 | 45.5 |  |
| ALPINE | 20 | auto | 1000 | 2 | yes | 6.07 | 12.85 | -6.78 | - | 9 / 0 | 7 | 5 (0) | 0 / 3 (0) | 27.0 | 8.1 | 73.2 | 45.9 |  |
| ALPINE | 20 | auto | 1000 | 3 | yes | 6.77 | 12.30 | -5.53 | - | 6 / 0 | 4 | 2 (0) | 0 / 0 (0) | 17.3 | 9.1 | 66.8 | 46.0 |  |
| ALPINE | 20 | auto | 100000 | 1 | yes | 42.88 | 87.01 | -44.13 | - | 23 / 0 | 34 | 7 (0) | 0 / 4 (0) | 16.6 | 77.5 | 134.5 | 45.3 |  |
| ALPINE | 20 | auto | 100000 | 2 | yes | 50.86 | 90.26 | -39.40 | - | 18 / 0 | 26 | 2 (0) | 0 / 0 (0) | 11.2 | 82.9 | 134.7 | 45.7 |  |
| ALPINE | 20 | auto | 100000 | 3 | yes | 48.48 | 84.52 | -36.04 | - | 18 / 0 | 32 | 2 (0) | 0 / 0 (0) | 11.9 | 87.6 | 139.9 | 43.0 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 1000 | 1 | yes | 9.29 | 14.97 | -5.69 | - | 5 / 0 | 0 | 1 (0) | 0 / 1 (0) | 34.2 | 7.8 | 82.4 | 43.0 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 1000 | 2 | yes | 9.21 | 14.97 | -5.76 | - | 8 / 0 | 1 | 4 (0) | 0 / 5 (0) | 39.5 | 6.8 | 86.6 | 45.8 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 1000 | 3 | yes | 5.97 | 14.97 | -9.01 | - | 11 / 0 | 3 | 7 (0) | 0 / 7 (0) | 40.9 | 6.3 | 87.7 | 44.7 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 1 | yes | 51.94 | 60.50 | -8.56 | - | 19 / 0 | 18 | 3 (0) | 0 / 1 (0) | 14.6 | 76.5 | 131.8 | 45.2 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 2 | yes | 54.86 | 60.50 | -5.64 | - | 20 / 0 | 5 | 4 (0) | 0 / 3 (0) | 21.2 | 68.9 | 130.8 | 45.2 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 3 | yes | 52.38 | 60.50 | -8.12 | - | 22 / 0 | 10 | 6 (0) | 0 / 4 (0) | 20.9 | 64.2 | 127.6 | 44.8 |  |
| ALPINE | 30 | auto | 1000 | 1 | yes | 10.65 | 13.02 | -2.37 | - | 4 / 0 | 0 | 0 (0) | 0 / 0 (0) | 17.2 | 8.1 | 65.6 | 44.5 |  |
| ALPINE | 30 | auto | 1000 | 2 | yes | 10.65 | 13.02 | -2.37 | - | 4 / 0 | 0 | 0 (0) | 0 / 0 (0) | 17.2 | 8.1 | 65.6 | 44.5 |  |
| ALPINE | 30 | auto | 1000 | 3 | yes | 8.25 | 13.02 | -4.77 | - | 5 / 0 | 3 | 1 (0) | 0 / 0 (0) | 15.6 | 9.1 | 65.1 | 44.9 |  |
| ALPINE | 30 | auto | 100000 | 1 | yes | 78.49 | 90.88 | -12.39 | - | 17 / 0 | 16 | 1 (0) | 0 / 0 (0) | 12.2 | 55.7 | 108.2 | 44.7 |  |
| ALPINE | 30 | auto | 100000 | 2 | yes | 84.36 | 90.88 | -6.52 | - | 16 / 0 | 0 | 0 (0) | 0 / 0 (0) | 12.1 | 54.9 | 107.3 | 43.8 |  |
| ALPINE | 30 | auto | 100000 | 3 | yes | 72.65 | 90.88 | -18.23 | - | 18 / 0 | 32 | 2 (0) | 0 / 0 (0) | 12.1 | 57.0 | 109.4 | 45.0 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 1000 | 1 | yes | 6.62 | 16.30 | -9.69 | - | 8 / 0 | 0 | 4 (0) | 0 / 4 (0) | 40.4 | 6.2 | 86.9 | 45.8 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 1000 | 2 | yes | 6.85 | 16.30 | -9.45 | - | 11 / 0 | 0 | 7 (0) | 0 / 9 (0) | 44.8 | 5.9 | 90.8 | 46.8 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 1000 | 3 | yes | 9.76 | 16.30 | -6.54 | - | 5 / 0 | 0 | 1 (0) | 0 / 1 (0) | 36.4 | 6.9 | 83.7 | 44.0 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 1 | yes | 70.00 | 85.10 | -15.10 | - | 24 / 0 | 16 | 8 (0) | 0 / 8 (0) | 25.9 | 44.0 | 110.2 | 44.1 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 2 | yes | 75.16 | 85.10 | -9.94 | - | 23 / 0 | 0 | 7 (0) | 0 / 9 (0) | 26.9 | 42.7 | 110.0 | 45.3 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 3 | yes | 72.33 | 85.10 | -12.77 | - | 18 / 0 | 16 | 2 (0) | 0 / 1 (0) | 18.0 | 57.0 | 115.4 | 45.3 |  |
