<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0089 A.2: the rebuilt I2S tools (i2s_file.h on Span) on the Pi, before group 5

Builds: old = `cpp-spike/build-a64/bin` of 2026-11-27 (i2s_play 6693fff4..., i2s_rec e926b1c2...); new = commit 68ac863 (i2s_play 9fc14cd5..., i2s_rec 749d1455...). Board `raspi`, 2026-12-09, idle, fan on, cabling J2 -> 40 dB -> J1.

1. **File devices** (5000 random frames, 150 kS/s, cores 0-1): the recorded `.i2sf` of old and new differ only in header bytes 32-34 (`start_time_ns`, by design); the played raw output of old and new is identical and equals the input.
2. **Live loop capture** (`txcal.sh setup --tx-offset-hz 20000 --rx-lna 6 --rx-pga 8`, `burst --zeros --rfloop --rec --seconds 4`, lowest TX gain, MODE 0x0F, J2 predicted -3.1 dBm, J1 -43 dBm), once per build:

| build | LO line at +20 kHz, dBFS | mirror dBFS | bin noise dBFS | floor dBFS/Hz | underruns | end |
|---|---|---|---|---|---|---|
| old | -62.79 | -116.63 | -138.23 | -140.22 | 0 | row 1, TX bits off |
| new | -62.81 | -116.27 | -138.27 | -140.12 | 0 | row 1, TX bits off |

(0088 C.1, the same state: -62.6 dBFS.) The new build is the default on the board from now (`bin/`); the old one is kept in `bin-pre0089/`.

Placement: i2s_play on core 2 SCHED_FIFO 80, i2s_rec on core 3 SCHED_FIFO 80, scripts and analysis on cores 0-1 SCHED_OTHER, kernel arguments isolcpus=2-3 irqaffinity=0-1, no neighbours (idle board). Not a timing number.
