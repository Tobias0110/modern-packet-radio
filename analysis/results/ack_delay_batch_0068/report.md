Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# ACK delay for batch decode, and the cost of fixed delays (task 0068 item 5)
Script `analysis/ack_delay_batch_0068.py` (extends `analysis/ack_delay_cost_0047.py`; model `tnc.hwprofile.PROTOCOL.goodput_kbps`: burst + 90 ms + max(0, delay - 7.1 ms), PER 0, conservative column), numbers `results.json`, test `tests/test_ack_delay_batch_0068.py`. **Reused:** the 0047 model, `tnc.airtime`, the decode model of task 0069 (`analysis/decode_model_0069.py`). No change of `tnc/`.

## 1. The table of the answers page, reproduced (64-QAM 5/6, 28.3 ksym/s, kbit/s)
Delay = decode time proportional to the user bytes (83.3 ms NEON / 151.1 ms scalar for 7936 B, board-spike A3) + ACK build 1.14 ms.
| user bytes | streaming | batch NEON, hold = decode | batch scalar | fixed 90 ms |
|---|---|---|---|---|
| 250 | 13.72 | 13.72 (0) | 13.72 (0) | 8.75 (-4.97) |
| 1024 | 42.44 | 41.41 (-1.03) | 39.66 (-2.78) | 29.69 (-12.75) |
| 2048 | 64.16 | 60.48 (-3.68) | 56.81 (-7.35) | 48.43 (-15.72) |
| 4096 | 86.21 | 78.55 (-7.65) | 72.47 (-13.73) | 70.77 (-15.43) |
| 7936 | 103.40 | 91.83 (-11.57) | 83.63 (-19.77) | 91.10 (-12.30) |
Identical to the answers page within 0.01 kbit/s (rounding).

## 2. How far the proportional assumption holds
Against the per-component model (matched filter, trainings, equaliser, demap, Viterbi per codeword; calibrated to the same two board numbers): **from 1 kB up within 0.5 ms** (1024 B: 10.7 vs 11.2 ms NEON; 2048 B: 21.5 vs 21.8), at 250 B 2.6 vs 3.1 ms (both below the 7.1 ms already inside the 90 ms: no cost either way). **Per codeword it does not hold:** proportional gives 5.2 ms (NEON) / 9.5 ms (scalar) for 500 B, the board's tail codeword is 2.1 / 6.9 ms (the batch figure carries the whole matched filter and three equaliser passes, the tail codeword one training and one pass). So the assumption is fine for whole-burst batch decode at 64-QAM 5/6, not for streaming, and not for other modes (section 3).

## 3. Delay needed per burst size, all modes (decode model, NEON / scalar, ms after the end of the burst incl. ACK build) and the cost of fixed values
Goodput kbit/s, conservative column; "hold" = the receiver holds the ACK exactly for the decode time (ideal hold). A fixed delay shorter than the need is **not** a cost-free option: the ACK is late and the sender times out (`fixed` columns assume the ACK is in time and are only valid where the delay covers the need; the full table with a flag per cell is in `results.json`).
| mode @ rate | bytes | need NEON / scalar | streaming | hold NEON / scalar | fixed 22 | fixed 45 | fixed 90 |
|---|---|---|---|---|---|---|---|
| QPSK 1/2 @28.3k | 2048 | 84.3 / 101.9 | 21.70 | 19.69 / 19.28 | (late) | (late) | 19.55 (NEON only) |
| QPSK 1/2 @28.3k | 7936 | 320.3 / 387.8 | 24.93 | 22.20 / 21.69 | (late) | (late) | (late) |
| 16-QAM 3/4 @28.3k | 2048 | 33.5 / 51.2 | 48.38 | 44.88 / 42.81 | (late) | 43.51 (NEON) | 38.87 |
| 16-QAM 3/4 @28.3k | 7936 | 123.9 / 191.5 | 67.82 | 60.30 / 56.66 | (late) | (late) | (late) |
| 64-QAM 5/6 @28.3k | 2048 | 23.3 / 40.9 | 64.16 | 60.34 / 56.65 | (late) | 55.87 | 48.43 |
| 64-QAM 5/6 @28.3k | 7936 | 84.7 / 152.3 | 103.40 | 91.79 / 83.62 | (late) | (late) | 91.10 (NEON) |
| 64-QAM 5/6 @14.15k | 7936 | 123.1 / 190.7 | 57.77 | 52.25 / 49.50 | (late) | (late) | (late) |
| 64-QAM 5/6 @7.08k | 7936 | 199.9 / 267.4 | 30.69 | 28.07 / 27.26 | (late) | (late) | (late) |
| QPSK 1/2 @7.08k | 2426 (3 s cap) | 274.9 / 295.7 | 6.28 | 5.78 / 5.75 | (late) | (late) | (late) |
All 11 modes x 2 sizes plus the fallback rates are in `results.json`. **Reading:** the decode time per user byte grows as the mode gets slower (more symbols and matched-filter samples per bit): a 7936 B burst needs 85 ms at 64-QAM 5/6 but 320 ms at QPSK 1/2 (NEON). **No single fixed delay works across the ladder:** 90 ms is too short for every 7936 B burst below 64-QAM 3/4 and costs 5-16 kbit/s on small bursts. This is why the owner's rule (ACK as soon as ready, sender time-out from a decode-time model, task 0069) is needed; its cost is in `analysis/results/ack_ready_0069/report.md`.

## 4. Does `min_ack_delay_s` reach the receiver's hold and the sender's time-out?
Yes, as the 0047 report says, through one setting used on both sides:
* KISS `SETHARDWARE` 0x0B / 0x0C (`tnc/server.py`, 0 to 500 ms) -> `links.set_min_ack_delay` / `radiolink.RadioLink.set_min_ack_delay` (`limits.check_ack_delay`); native protocol key 5 (`tnc/native.py`, `K_*` limits); hardware-profile default `HwProfile.min_ack_delay_s` (`set_hw_profile`, `hackrf` preset 59.5 ms).
* `tnc.radio_ack.run_exchange(min_ack_delay_s=...)`: the ACK slot moves by `hw.ack_delay_extra_s(d)` and the time-out grows by the same extra; in the emulator one value stands for both stations (the model assumes the peer has the same setting). On the real radios `analysis.two_station_loop.run_turnaround(min_ack_delay_s=...)` holds the receiver's ACK.
* Existing tests: `tests/test_tnc_radio_ack.py::test_min_ack_delay_default_is_the_old_timing_and_a_delay_adds_delay_minus_half_ta`, `tests/test_tnc_radiolink.py::test_radio_link_min_ack_delay_lengthens_the_exchange_by_delay_minus_half_ta`, `tests/test_tnc_server.py::test_sethardware_min_ack_delay_round_trip_and_range` and `::test_min_ack_delay_flag_of_the_server_command_line`, `tests/test_tnc_limits.py::test_min_ack_delay_setting_range_default_and_extra_time`, `tests/test_two_station.py::test_min_ack_delay_protects_the_hackrf_sender`, `tests/test_hwprofile_0053.py` / `_0054.py` (profile default). No new test needed; no change of `tnc/`.
