<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Hardware profiles (`tnc/hwprofile.py` presets): what each one is

**Owner's rule (2026-12-16, task 0094): the product profile is `pi4_hat150`.** `pi4_batch_neon` is the Pi before the HAT, kept for the old
measurements (tasks 0080-0091); it is not the product. `pi4_batch_scalar` and the `h3_*` presets are a peer with a scalar build or a NanoPi,
never built now. `pi4_unknown_peer` is a peer of unknown type. The constant `tnc.hwprofile.PRODUCT_PRESET` holds the product name; the image file
`image/raspi/files/etc/default/modem` (`MODEM_HW_PROFILE`), `image/raspi/verify.sh` and this guide must agree with it
(`tests/test_hw_profiles_0094.py`; a second test checks that every preset below has a row).

A profile is the timing model of the radio chain of one station as the link layer uses it: the turn-arounds, the ACK slot, the decode model of the
**peer** (`f = c0 + c1 x info bits + c2 x symbols`, used by rule A for the ACK start and the sender's time-out) and the TX build model.

## Table of the presets

Column "decode / chain": the decode build and the I/O chain behind the coefficients. V3b = the windowed pilot-aided equaliser of the receiver.

| preset | what it models | decode / chain | device rate | V3b | who uses it |
|---|---|---|---|---|---|
| `pi4_hat150` | **the product**: the Raspberry Pi 4 with the SX1255 HAT as built | batch decoder, NEON build, V3b-on decode fit, Pi CHAIN_S with the measured hand-over at scan 10 ms / 1024-sample blocks | 150 kS/s (I2S, 32-bit slots; I2S periods of CHAIN_S at 150 kS/s) | yes | product (the image default); every published loop table since task 0091 H.4 |
| `pi4_batch_neon` | the Pi before the HAT (task 0080): a Pi 4 peer with the batch decoder | batch decoder, NEON build, 192 kS/s chain, V3b-off fit | 192 kS/s | no | the old measurements (tasks 0080-0091: `loop_0086` to `loop_0089_g5`, `harness_fix_0091/table_batch_neon`); the default of `sim/iqloop/run.py` `DEFAULTS` before task 0094 |
| `pi4_batch_scalar` | a Pi peer with a scalar (no NEON) build | batch decoder, scalar, 192 kS/s chain | 192 kS/s | no | test only (mismatch studies); never built now |
| `pi4_unknown_peer` | a peer whose type is not known: the `pi4_batch_neon` coefficients with k 1.5 | as `pi4_batch_neon` | 192 kS/s | no | `UNKNOWN_PEER_PRESET`: the decode model assumed for a peer without a configuration |
| `h3_batch_neon` | NanoPi NEO Core (H3), batch decoder, NEON | H3 fit of task 0076, CHAIN_S 4.04 ms | 192 kS/s | no | frozen reference (`image/nanopi/`); never built now |
| `h3_batch_scalar` | NanoPi, scalar build | as above, scalar | 192 kS/s | no | frozen reference; never built now |
| `h3_streaming` | NanoPi, streaming decoder (tail codeword only) | streaming fit | 192 kS/s | no | frozen reference; never built now |
| `h3_unknown_peer` | the H3 unknown peer: `h3_batch_neon` with k 1.5 | as `h3_batch_neon` | 192 kS/s | no | frozen reference (tasks 0072-0079) |
| `protocol` | the ideal chain of the protocol (ADR 0016): no decode model, no build term | none | not modelled | not modelled | **default of the PC stack** (Python, CLI, tools, tests) |
| `sdr-dev`, `sdr-dev-stream` | the development chain with an SDR and the Python host, continuous silence-filled stream (alias pair) | none | SDR | not modelled | PC bench with Lime / RTL-SDR |
| `sdr-dev-stamped`, `sdr-dev-burststart` | the same chain with TX at a hardware time stamp / stream started per burst | none | SDR | not modelled | PC bench variants (task 0053) |
| `hackrf` | the half-duplex HackRF partner: 59.5 ms minimum ACK delay, 49.5 ms blind time | none | HackRF | not modelled | PC test station (tasks 0047 / 0054) |

## TX output latency (task 0098 C.3)

`tx_output_latency_s` = the time from the decision of the TX thread to the first sample of an ACK on the air (playback buffer or the front end's PA lead, whichever is larger). `pi4_hat150`: **5.0 ms**, measured in the 1 h run with 4 periods of 128 frames (3.41 ms buffer at 150 kS/s): start minus decision min = median = max = 5.000 ms over 10 802 ACKs, i.e. the PA lead of the front end (5 ms) is larger than buffer + one period (4.27 ms). With 8 periods it was 8.53 ms (median = max); with 12 periods it would be 11.1 ms (calculated: that run predates the metric). The value is added to the ACK the sender expects (`ack_expect_s`), to the probe time-out, to the late bound of the C++ exchange (`DecodeModel.tx_output_latency`) and to the harness's decode latency. All other presets: 0 (not measured). Report: `analysis/results/update86_0098/report.md`.

## How a preset is chosen

- **Image (the product):** `MODEM_HW_PROFILE` in `/etc/default/modem` (`image/raspi/files/etc/default/modem`, applied by the owner as root, change table
  of `image/raspi/README.md`); `verify.sh` expects `pi4_hat150` and refuses any other value.
- **`tnc.server`:** `--hw-profile NAME or FILE` first, then the environment variable `MODEM_HW_PROFILE`, then `protocol`.
- **Python / PC stack:** `protocol` everywhere unless a tool takes `--hw` / `--hw-profile` (the loop tools: `tools/loop_table.py --hw`).
- **Native protocol:** the peer's decode model travels as key 10 (SETHARDWARE); `UNKNOWN_PEER_PRESET` is assumed without it.
- A custom profile is a JSON file with any of the field names.

Earlier records (task reports, review packages) that call `pi4_batch_neon` the product are records and stay as written; this guide is the answer.

**The loop tools' default** (`sim/iqloop/run.py` `DEFAULTS["hw"]`, `tools/loop_table.py --hw`) is `PRODUCT_PRESET` since task 0094 (2026-12-16). Scripts of tasks 0086-0090 that relied on the old default (`analysis/loop_grid_0089.py`, `loop_scan_0090.py`, `loop_published_0088.py`, `loop_varying_0088.py`, `late_ack_0090.py`, `lo_effect_0089.py`, `loop_summary_0087.py`) are records: they now run with the product profile; their tables say `pi4_batch_neon`, and `--hw pi4_batch_neon` (or `DEFAULTS["hw"]`) reproduces them.
