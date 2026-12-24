<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0096 (planning update 84): the `BurstTransceiver` skeleton in step mode with step 1 end to end

## Summary for the owner
- **Done.** The receiver's ACK (step 1) now runs through a step-mode `BurstTransceiver` (C++ classes in `cpp/src/transceiver/`, Python type `modem_native.BurstTransceiver`). The two-modem loop drives two such objects; `modem_server`, its test and its protocol document are deleted. Worker mode, ALSA, the hardware front end and the service unit are not in this task (update 85).
- **Acceptance (D): identical.** The published table (60 rows x 8 seeds = 480 transfers, `pi4_hat150`, scan 10 / 1024, margin 12.5 ms) on the layer, compared seed by seed with the 0095 table in every result field: **0 differences** (`--phantom-acks`, see next point); ACK samples bit-identical to the TX path of the same header (and the C++ ACK hash tests unchanged); golden records of four cases (1607 values) identical but for `t_req` (under one device sample, absorbed by the 128-frame alignment).
- **Finding: the old harness (0086-0095) put an ACK on the air that no rule allows.** For a one-codeword burst whose only codeword was lost, `RxAssembly.ack_wanted` and the layer's rule 7 do not answer; the old harness built an ACK anyway (22 of 480 transfers). **The loop now follows the layer** (default; `--phantom-acks` reproduces the old table). Effect: 22 of 480 transfers differ, 3 of 60 row medians change, **all upward (+0.18, +1.475 and +0.015 kbit/s)**, mean goodput over all transfers 33.289 -> 33.322 kbit/s. **No goodput reduction.** Both tables: `loop_rows/` (acceptance) and `loop_rows_strict/` (new default). The published table should be re-made from the strict run when you want the new default published; I did not replace it.
- **Finding: memory.** One default `BurstTransceiver` holds **about 166 MiB** (RSS in Python 166.5 MiB, C++ test 165.7 MiB heap), more than the 128 MiB memlock limit. `y_cap` (core-rate stream ring, 2^23 samples = 64 MiB + related) is the driver: `y_cap` 2^22 -> 126.5 MiB, 2^21 -> 106.6 MiB, 2^20 -> 96.6 MiB (the longest burst needs 226400 core samples; the ring only has to hold a burst plus the scan lead). The rest is the decode queue slots and the 18.7 MB demodulator arena. **I did not shrink it**: it is your and Matthias's decision (proposal: `y_cap` 2^21 as the layer's default, 107 MiB, leaves 21 MiB for the rest of the process).
- **Premise corrections:** `modem_native` did not exist (new work, with its build step); the loop did not use the C++ ACK decision before (it built the ACK in Python: moving it is a real timing change, measured above).
- **Verification:** all green (section 3). Pi: highest real-time second 0.2553 (reference 0.2545, limit 0.95).
- **For Matthias:** `docs/cpp-port/review-package-0096.md`.
- **For you:** (1) upload `sync/sync-*.zip` and `git tag -f claude-sync`; (2) the first real `sim-start` now deletes 25 stale files from the box (four `docs/cpp-port` files, `tests/test_prep_s_0074.py`, 20 old `tests/data/excerpts/*`; checked by `sim-sync-up --check`); (3) the edited `tools/remote-sim/client/sim-sync-up` and `sim-start` are git-ignored, so they are not in the repository; (4) decide `y_cap` and whether the published table is re-made on the strict default.

## 1. What was built
- `cpp/src/transceiver/`: `rx_stage`, `decode_queue`, `decode_worker`, `result_slots`, `burst_report` (moved from `rx_chain.h`, which is deleted; `a1_bench` keeps its own threads and timing host), `front_end` (recording back end), `sample_io` (IoBackend NONE), `tx_path`, `event_queue`, `ack_request_queue`, `tx_job_queue`, `sample_ring`, `burst_transceiver` (the facade), contract headers `event.h`, `ack_request.h`, `tx_job.h`; `base/spsc_index`; `dsp/tx_rate_adapter`.
- `cpp/python/modem_native.cpp` (raw CPython C API): one poll, one wait, plain 64-bit sample positions, every value checked (`ValueError`) before C++; native builds only.
- `sim/iqloop/layer.py` (the station), `medium.py` (ACK from the layer), `tools/loop_table.py --phantom-acks`.
- Critical ring bound and the `EVENTS_LOST` rule: review package section C (capacity 256 = 27 bursts/s x 2 events x 2 s poll + 148 reserve; sticky record, never an abort or a block; planted over-fill tested at queue, facade and Python level).
- F: `tools/sync_manifest.py` (the sim-box sync deletes exactly the files it once sent and git no longer tracks; `sim-sync-up --check`), `tools/memlimit.py` (every test program under a cgroup memory limit, 4 GiB default; a planted 200 MiB allocation under a 64 MiB limit is killed).

## 2. Existing / New
Existing: `cpp-spike/pyext/spikeext.cpp` (pattern), `sim/iqloop/*`, `tools/loop_table.py`, `analysis/loop_rows_0095.py` (compare), `analysis/golden_loop_0096.py` (new baseline, same task). New: everything under section 1.

## 3. Verification
| Check | Result |
|---|---|
| Golden loop records (4 cases, 1607 values) before / after the move of RX and TX | 0 differ |
| Loop table, layer, `--phantom-acks`, 480 transfers vs 0095 | 0 differing result fields; 22 `finding_layer_no_ack` counters (explained above) |
| Loop table, layer, default (follow the layer) | 22 transfers differ, 3 row medians up (+0.18 / +1.475 / +0.015 kbit/s) |
| Slow sweeps `LayoutSweep`, `HeaderSweep` on the box after the change | 2 passed, 0 failed (`slow_after_box.log`; 0095 'after' unchanged: `rx/` and `frame/` untouched) |
| C++ tests under ASan + UBSan (PC) | 0 failed (484 + 1 memory test fixed for the sanitizer) |
| `a1_bench` worker mode under ASan + UBSan (PC) | 3 cases PASS, 0 sanitizer lines (`a1_asan_worker.log`); not product configuration |
| TSan, 12 suites with two-thread tests (SpscIndex, AckRequestQueue, TxJobQueue, SampleRing, EventQueue, ResultSlots, DecodeQueue, DecodeWorker, SampleIo, TxPath, BurstTransceiver, RxStage), 3 runs | 0 ThreadSanitizer warnings |
| armhf NEON under qemu (`cross-test`) | 470 passed, 0 failed, 15 skipped; self-test 12 / 0 |
| AArch64 NEON under qemu (`cross-a64-test`) | 470 passed, 0 failed, 15 skipped; self-test 12 / 0 |
| Python tests `tests/test_layer_0096.py` | 6 passed: value errors, step 1 end to end (fields of `frame_v1.ack_for`, samples bit-identical), three stations (-1 answers, -3 does not), critical ring over-fill, decode latency, the decision vs `RxAssembly.ack_wanted` and rules 1-5 |
| Pi (`a1_bench`, 18 cases, two passes, product configuration) | **highest RT second 0.2553** (limit 0.95; 0095: 0.2545), decode fraction mean 0.117 / max 0.147, data 1098 / 1098, ACK 988 / 988, bad 0; core 3 load max 0.231, core 2 0.136 |

Placement (Pi): Raspberry Pi 4 Model B Rev 1.1, `run_board_a1.sh`: RX thread alone on core 3 at SCHED_FIFO 70, TX thread core 2 FIFO 70, I/O proxy FIFO 80, decode worker core 2 SCHED_OTHER, load 50 % on cores 0-1, monitor core 1; kernel arguments read from the board `isolcpus=2-3 irqaffinity=0-1`; governor performance, 1500 MHz at start and after both passes, throttled flags 0x0, temperature 37.0 -> 42.8 / 41.9 degC (`pi96v.log`). The binary is the AArch64 static NEON build of the layer tree.
Full suite: `tools/sync-report.sh` (result in the sync report).

## 4. Notes found on the way
- **Large single feeds lose user bytes:** more than 8 bursts finished in one `step_push_rx` (more than the result slots) lose the later bursts' user bytes (counted as `RESULT_SLOTS_FULL`); `LayerServer.rx_feed` feeds 16 blocks at a time.
- **`QUEUE_FULL` cannot occur in step mode; a refused job still returns `QUEUED`** (review package 13).
- **Four historical analysis scripts** (`late_ack_0090`, `lo_effect_0089`, `rx_dc_line_0091`, `v3b_loop_0091`) and the old `*_run.sh` scripts name the deleted client; they record past runs and are not migrated. The 0095 `loop_rows_0095_run.sh` reproduces nothing any more (use `loop_rows_0096_phantom_run.sh`).
- `bench/hat_0091_weak.py::build_mode` built core-rate bursts through the old server; it now resamples the device-rate burst to 226.4 kS/s (not bit-identical to before; its test passes).
- The cross builds have no Python headers: the extension is built natively only.

## 5. Goodput statement
Reductions: none. The strict default raises 3 row medians (+0.18, +1.475, +0.015 kbit/s) and the all-transfer mean by 0.033 kbit/s because the old harness sent ACKs that the receiver rules forbid.

## Next
Update 85: step 2 (sender's side with TX/RX switching), worker mode, ALSA back end, hardware front end, service unit.
