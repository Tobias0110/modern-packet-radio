<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Two-modem IQ loop: goodput table (task 0086 D.6 / F.2)

Made by `tools/loop_table.py` (commit 2e6baf1, 2026-12-06 19:05, 36 transfers + their model runs, 60.0 s wall with --jobs 2). Seeds [1] (one transfer per row and seed; the run is deterministic per seed). Nothing transmitted.

**Assumptions** (defaults; none tuned):
- Hardware profile of both stations `pi4_batch_neon` (time-outs, ACK slot, decode model of the link layer); decode time of the loop: the Pi NEON fit of task 0079 plus the I/O parts of pi_profile_0080; header-only bursts (ACK, probe) decode in c0 (assumption).
- Chip: device rate 150000 S/s, I2S period 128 frames.
- Chip: RX filter delay 7 ms (H3-era assumption of tnc/hwprofile.py, until HAT group 5 measures it).
- Chip: TX filter delay 0 ms, chip turn-around 0 ms (not known: parameters, 0 by default).
- Chip: per station carrier offset uniform +-2500 Hz, sample clock +-25 ppm, fixed per run.
- TX rate adapter: the tools' resampler proxy (the library has none); RX: the library adapter of the chain.
- Sender time-out in stream time (`ack_rule` stream): an ACK whose end lies in the sender's stream before the time-out counts; the sender's next step waits for its detection (column ACK detect). One exchange at a time, no third station, the channel idle for listen-before-talk.
- Channel per attempt (`sim/cmp.py` draw_channel / apply_channel, the same draw for the data and its ACK), AWGN at the stated Es/N0 of a 28.3 ksym/s payload at constant TX power. The model column runs the same transfer on ChannelEnv (AWGN PER tables at the same SNR, no multipath): for ALPINE / STRESS the model has no fading, so its goodput is an upper reference there.
- 'fixed' policy modes by Es/N0: {'15': 'QPSK 3/4', '30': '64-QAM 3/4', '20': '16-QAM 3/4', '25': '16-QAM 3/4', '35': '64-QAM 3/4'}. 'auto' = the link's rate controller (the native profile's default).
- Late decodes (after the sender's time-out) are not handed to the link layer (the receiver would hold a duplicate).

Columns: wait = burst end in the receive stream -> chain result (scan wait, look-ahead, hand-over, block); decode = decode-time model; ACK end = data burst end -> ACK end in the sender's stream; ACK detect = the sender's ACK detection beyond run_exchange's slot (stream reading). Time-outs: data not decoded before the sender's time-out / ACK ended after the time-out (of them probes).

## Table 1: present receiver (scan 100 ms, 4096-sample blocks)

| scenario | Es/N0 dB | policy | size B | seed | ok | goodput kbit/s | model kbit/s | diff kbit/s | prev diff | data bursts / probes | cw lost | retries (model) | time-outs: RX late / ACK late (probe) | wait ms | decode ms | ACK end ms | ACK detect ms | conflicts |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| AWGN | 15 | auto | 10000 | 1 | yes | 27.09 | 43.55 | -16.46 | +0.00 | 9 / 0 | 0 | 4 (0) | 2 / 3 (0) | 51.4 | 23.0 | 128.3 | 120.2 |  |
| AWGN | 15 | auto | 100000 | 1 | yes | 53.02 | 63.97 | -10.96 | +0.00 | 20 / 0 | 0 | 4 (0) | 1 / 4 (0) | 41.5 | 58.1 | 153.4 | 108.0 |  |
| AWGN | 15 | fixed QPSK 3/4 | 10000 | 1 | yes | 18.74 | 28.12 | -9.38 | +0.00 | 14 / 0 | 0 | 9 (0) | 6 / 6 (0) | 61.4 | 30.4 | 145.2 | 93.2 |  |
| AWGN | 15 | fixed QPSK 3/4 | 100000 | 1 | yes | 29.67 | 32.73 | -3.06 | +0.00 | 25 / 0 | 0 | 9 (0) | 6 / 6 (0) | 47.7 | 108.5 | 209.9 | 71.5 |  |
| AWGN | 30 | auto | 10000 | 1 | yes | 30.18 | 57.81 | -27.63 | +0.00 | 11 / 0 | 0 | 6 (0) | 3 / 4 (0) | 60.9 | 14.8 | 129.4 | 98.2 |  |
| AWGN | 30 | auto | 100000 | 1 | yes | 62.53 | 90.36 | -27.83 | +0.00 | 24 / 0 | 0 | 8 (0) | 2 / 5 (0) | 42.9 | 39.3 | 135.8 | 109.9 |  |
| AWGN | 30 | fixed 64-QAM 3/4 | 10000 | 1 | yes | 28.99 | 60.34 | -31.36 | +0.00 | 14 / 0 | 0 | 9 (0) | 6 / 6 (0) | 68.9 | 14.7 | 137.2 | 127.4 |  |
| AWGN | 30 | fixed 64-QAM 3/4 | 100000 | 1 | yes | 66.88 | 84.75 | -17.87 | +0.00 | 25 / 0 | 0 | 9 (0) | 6 / 6 (0) | 46.9 | 43.7 | 144.0 | 82.6 |  |
| ALPINE | 20 | auto | 10000 | 1 | yes | 19.08 | 51.49 | -32.41 | +0.00 | 13 / 0 | 17 | 8 (0) | 2 / 5 (0) | 50.8 | 23.1 | 127.7 | 86.6 |  |
| ALPINE | 20 | auto | 100000 | 1 | yes | 31.81 | 86.60 | -54.79 | +0.00 | 28 / 0 | 61 | 12 (0) | 3 / 4 (0) | 40.6 | 71.8 | 166.1 | 105.8 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 10000 | 1 | yes | 26.73 | 46.91 | -20.18 | +0.00 | 14 / 0 | 0 | 9 (0) | 5 / 7 (0) | 70.3 | 17.1 | 140.9 | 126.1 |  |
| ALPINE | 20 | fixed 16-QAM 3/4 | 100000 | 1 | yes | 48.02 | 60.65 | -12.64 | +0.00 | 26 / 0 | 16 | 10 (0) | 6 / 6 (0) | 47.3 | 61.3 | 162.2 | 70.6 |  |
| ALPINE | 30 | auto | 10000 | 1 | yes | 26.14 | 57.81 | -31.67 | +0.00 | 12 / 0 | 6 | 7 (0) | 3 / 4 (0) | 58.5 | 16.0 | 128.2 | 91.0 |  |
| ALPINE | 30 | auto | 100000 | 1 | yes | 58.12 | 90.36 | -32.24 | +0.00 | 25 / 0 | 37 | 9 (0) | 3 / 4 (0) | 41.7 | 42.6 | 138.0 | 103.4 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 10000 | 1 | yes | 28.99 | 60.34 | -31.36 | +0.00 | 14 / 0 | 0 | 9 (0) | 6 / 6 (0) | 68.9 | 14.7 | 137.2 | 127.4 |  |
| ALPINE | 30 | fixed 64-QAM 3/4 | 100000 | 1 | yes | 60.77 | 84.75 | -23.98 | +0.00 | 26 / 0 | 16 | 10 (0) | 6 / 6 (0) | 46.4 | 44.7 | 144.6 | 109.6 |  |
| STRESS | 25 | auto | 10000 | 1 | yes | 17.54 | 57.81 | -40.27 | +0.00 | 15 / 0 | 19 | 10 (0) | 4 / 5 (0) | 56.1 | 18.3 | 128.1 | 118.8 |  |
| STRESS | 25 | auto | 100000 | 1 | yes | 26.98 | 90.36 | -63.38 | +0.00 | 25 / 0 | 48 | 9 (0) | 3 / 4 (0) | 40.3 | 102.9 | 196.9 | 94.6 |  |
| STRESS | 25 | fixed 16-QAM 3/4 | 10000 | 1 | yes | 16.82 | 46.91 | -30.08 | +0.00 | 16 / 0 | 21 | 11 (0) | 6 / 6 (0) | 62.5 | 26.3 | 142.3 | 119.2 |  |
| STRESS | 25 | fixed 16-QAM 3/4 | 100000 | 1 | yes | 34.87 | 60.65 | -25.78 | +0.00 | 32 / 0 | 97 | 16 (0) | 5 / 6 (0) | 41.3 | 64.1 | 160.8 | 75.0 |  |
| STRESS | 35 | auto | 10000 | 1 | yes | 20.20 | 57.81 | -37.62 | +0.00 | 14 / 0 | 19 | 9 (0) | 3 / 4 (0) | 50.6 | 17.6 | 122.0 | 102.3 |  |
| STRESS | 35 | auto | 100000 | 1 | yes | 29.89 | 90.36 | -60.46 | +0.00 | 29 / 0 | 100 | 13 (0) | 3 / 4 (0) | 40.9 | 75.0 | 169.7 | 105.0 |  |
| STRESS | 35 | fixed 64-QAM 3/4 | 10000 | 1 | yes | 7.23 | 60.34 | -53.11 | +0.00 | 23 / 0 | 5 | 16 (0) | 9 / 9 (0) | 74.5 | 11.2 | 137.2 | 99.8 |  |
| STRESS | 35 | fixed 64-QAM 3/4 | 100000 | 1 | yes | 34.65 | 84.75 | -50.10 | +0.00 | 38 / 0 | 59 | 20 (0) | 8 / 10 (0) | 51.2 | 36.1 | 140.0 | 91.2 |  |

## Table 2: scan 100 / 4096 against scan 10 / 1024 (policy auto)

Model of analysis/results/scan_wait_0081 (option A): +0.4 to +8.7 kbit/s per cell (conservative, stream reading). Option C (no hand-over margin) is not run.

| scenario | Es/N0 dB | size B | seed | 100 / 4096 kbit/s | 10 / 1024 kbit/s | gain kbit/s | retries 100 -> 10 | time-outs 100 -> 10 | wait ms 100 -> 10 |
|---|---|---|---|---|---|---|---|---|---|
| AWGN | 15 | 10000 | 1 | 27.09 | 38.62 | +11.53 | 4 -> 0 | 5 -> 0 | 51.4 -> 22.5 |
| AWGN | 15 | 100000 | 1 | 53.02 | 51.55 | -1.47 | 4 -> 3 | 5 -> 0 | 41.5 -> 19.4 |
| AWGN | 30 | 10000 | 1 | 30.18 | 49.60 | +19.42 | 6 -> 0 | 7 -> 0 | 60.9 -> 22.7 |
| AWGN | 30 | 100000 | 1 | 62.53 | 76.83 | +14.30 | 8 -> 1 | 7 -> 0 | 42.9 -> 18.3 |
| ALPINE | 20 | 10000 | 1 | 19.08 | 23.23 | +4.15 | 8 -> 4 | 7 -> 0 | 50.8 -> 19.4 |
| ALPINE | 20 | 100000 | 1 | 31.81 | 26.63 | -5.18 | 12 -> 6 | 8 -> 0 | 40.6 -> 17.8 |
| ALPINE | 30 | 10000 | 1 | 26.14 | 49.60 | +23.46 | 7 -> 0 | 7 -> 0 | 58.5 -> 22.7 |
| ALPINE | 30 | 100000 | 1 | 58.12 | 67.50 | +9.38 | 9 -> 3 | 7 -> 0 | 41.7 -> 18.3 |
| STRESS | 25 | 10000 | 1 | 17.54 | 38.01 | +20.47 | 10 -> 1 | 9 -> 0 | 56.1 -> 21.2 |
| STRESS | 25 | 100000 | 1 | 26.98 | 47.25 | +20.27 | 9 -> 4 | 7 -> 0 | 40.3 -> 19.4 |
| STRESS | 35 | 10000 | 1 | 20.20 | 49.60 | +29.40 | 9 -> 0 | 7 -> 0 | 50.6 -> 22.7 |
| STRESS | 35 | 100000 | 1 | 29.89 | 39.90 | +10.01 | 13 -> 7 | 7 -> 0 | 40.9 -> 18.7 |

Measured gain: min -5.18, median +12.91, max +29.40 kbit/s.

Against the previous table (36 common rows): goodput difference min +0.00, max +0.00 kbit/s.
