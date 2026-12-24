<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0080 (Pi TX build model, Pi ACK chain, pi4_* presets and defaults)
For Matthias (and the owner). **No C++ source changed in this task** (`cpp/src`, `cpp/tools` unchanged; the 0078 AArch64 binaries were run). What changed: Python presets and their tests, the Pi image tree (a new `/etc/default/modem` and its `verify.sh` check), analysis scripts and documents. Your review of 0072 modules 5d-5e is still open (veto date 2026-12-04).
Reused: `cpp/tools/run_board_tx.sh`, `cpp/tools/run_board_a1.sh`, `tx_bench`, `a1_bench` (unchanged), `analysis/tx_build_model_0075.py`, `analysis/decode_model_0076.py`, `analysis/decode_model_pi_0079.py`.

## Points for you
1. **The ACK chain outside `demodulate()` on the Pi is 21.11 ms, not 4.04** (`analysis/results/pi_profile_0080/report.md` fact 3). The difference is the **hand-over to the decode worker** (18.3 ms mean, 15.5 - 23.0): `a1_bench` queues a burst when burst end + `RX_PAD` + 2048 samples are in the stream, checked once per RX block (4096 device samples). The H3 chain predates the worker and has no such term. Streaming removes it (`threading-model.md` 2c); a finer hand-over check (per I/O period instead of per block) would take back up to about 21 ms of it. Nothing changed.
2. **The H3 CHAIN_S subtracts the ACK build (1.14 ms)** because the spike-proxy model of task 0069 contained it; the 0076 fit (`demodulate()` alone) does not, so the H3 c0 lacks about 1.1 - 1.5 ms. The `h3_*` presets are frozen; reported only.
3. **The 100 ms scan of the idle chain delays short bursts and every ACK** (report fact 10): an ACK is decoded 63 - 114 ms after its end on the bench (up to 169 ms); with `--scan-ms 20` 61 - 63 ms at no visible idle-chain cost. Not in any preset; a receiver decision for you and the owner.
4. `a1_bench`'s TX adapter is still the proxy (226.4 -> 192, scalar): the ACK term 0.80 ms uses it.

## Deviations from the guides
None (no C++ change).
