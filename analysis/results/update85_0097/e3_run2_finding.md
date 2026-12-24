<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0097 E.3, runs 1-2: why the own burst was not decoded

Run 2 had the RX / TX sample tap on (`/home/klaus/work/tap_e3b_{rx,tx}.cf32`, 115968 samples, 150 kS/s; not committed).

* TX burst in the tap (ring positions): 75252 .. 81963 (6689 samples, RMS 0.374 FS, peak magnitude 0.624, per-component peak 0.5 as set), correction c = (0.08177, 0.07675) present in the idle samples.
* RX floor with the driver off at RXFE1 0x70 (LNA 3, PGA 8): -64.9 dBFS; the corrected LO line is not visible at DC (mean (0.0005, -0.0003)).
* RX power above -55 dBFS only from 79050 to 82800 (3750 samples = 56 % of the burst), burst about 30 dB above the floor.
* Cross-correlation of the received signal with the sent burst: peak at lag 79097 - 75252 = **3845 samples** with normalised correlation 0.737 for the plain orientation (conjugate and I/Q-swapped orientations: 0.145). So I / Q order and sign are right.
* The driver-OFF action was due at ring position 82750 (burst end + tail); the burst's last sample reaches the RF output at ring position + 3845. So the driver switched off while the last 44 % of the burst had not been played yet.

Cause: the playback stream holds 3840 frames (`alsa_buffer`, 20 ms at the dummy 192 kS/s but 25.6 ms at the true 150 kS/s clock) ahead; the I/O thread wrote ring position == RX counter, so ring position q sounds at counter q + 3840 (+ 5 samples chip delay, the 0.031 ms of group 5). Front-end actions, own-transmission marks and ACK timing are all in the counter time base. Fix: the TX read position of the I/O thread leads the counter by the playback latency (`tx_lead`), see the review package.
