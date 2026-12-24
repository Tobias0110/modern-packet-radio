<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Review package: task 0096 (planning update 84)

For Matthias. The `BurstTransceiver` skeleton in step mode with step 1 (the receiver's ACK) end to end. Sections follow the task's lettering; every
interpretation, deviation and deletion is listed.

## A. Subsystem classes in `cpp/src/transceiver/`

Moved from `rx_chain.h` (deleted): `RxStage`, `DecodeQueue`, `DecodeWorker`, `ResultSlots`, `burst_report.*` (shared by stage and worker, so their records are identical).
New: `FrontEnd`, `SampleIo`, `TxPath`, `BurstTransceiver`, `EventQueue`, `AckRequestQueue`, `TxJobQueue`, `RxRing` / `TxRing`, `SpscIndex` (in `base/`), `TxRateAdapter` (in `dsp/`).

1. **`SampleIo` holds the rings and the counter; the RX rate adapter stays inside `RxStage`, the TX rate adapter lives in `TxPath`** (the task text puts both on `SampleIo`). Reason: the stage needs the adapter for position conversion and the TX path for each burst (each burst is resampled alone from phase 0, as the old server did). `SampleIo` has only the IoBackend `NONE`; no ALSA back end.
2. **`FrontEnd`** is one class with the enum `FrontEndBackend { RECORDING }` and the actions `TX_DRIVER_ON, PA_ON, PA_OFF, TX_DRIVER_OFF`; the recording log is bounded (first records kept, later ones counted).
3. **`RxStage::create` takes `Nullable<DecodeQueue>`** (null in single-thread mode: a bench or test that decodes in the stage does not allocate 17 MB). The layer always runs worker decode.
4. **Clock injection:** `RxClock` alias in `rx_stage.h`; a null clock leaves the timing categories 0. `a1_bench` injects thread CPU time and the monotonic clock; the layer injects none. `a1_bench` keeps its own threads and its timing host.
5. **AckRequests are posted for every final result with a valid DATA header** (payload failures with `payload_demodulated=false`), none for a failed header or an ACK burst. The decision (`decide_ack`) is in `TxPath`, not in the stage or worker (reply answer 1: the TX thread decides and owns the answered table).
6. **`DecodeServiceStatus` has a third value `FAILED`** for a `demodulate()` Error (an ERROR event); the stage and worker post STATUS events (`BURST_DROPPED_BUSY`, `ACK_REQUEST_QUEUE_FULL`, `RESULT_SLOTS_FULL`) as bulk events.
7. **`TxPath::service(counter)`** serves, in this order, the RX queue's ACK requests, the decode queue's, then the TX jobs. ACK start = `max(ack_timing().earliest_start, request.ready + decode latency)`; the latency is set per burst by `step_set_decode_latency` (the decode time depends on the burst: `timing.DecodeTime`). `ready` is the counter at the end of the block that finished the decode.
8. **The own-transmission interval list of design part 4 is NOT built.** In step 1 nothing transmits while the receiver listens; the harness blinds the stream as before. Needed from step 2.
9. **`SYSTEM_CALL_FAILED = 0x000B`** added to `tools/cpp_error_codes.py` (regenerated `cpp/generated/error_codes.*`) for a failed OS call in the event queue's wake file descriptor.
10. **Hand-written set-up-only move constructors** for classes that hold atomics (`SpscIndex`, the queues, `BurstTransceiver`): an atomic cannot be moved, so the constructor copies the (set-up time, single-threaded) state. `BurstTransceiver` has an out-of-line destructor (the parts are complete types only in the .cpp). `SettingsHolder` (a `SeqlockCell` cannot move) is moved by publishing its value into a new cell, held in an `OwnPtr`.
11. **Integer widths (2.8):** positions inside the RX chain's own buffers are plain `int64_t` stream indices (`y_count`, `scan_a`, `Pending::need`, `DecodeJob::first / count`, `RxStats` counters); the closed types are used at every interface (`DeviceSample` in `process_block`, `Event`, `AckRequest`; `CoreSample` in the burst event). `uint64_t` nanosecond clocks and `double` seconds in `RxStats` stay as in `a1_bench`. OS-boundary casts in `EventQueue` (eventfd, poll).
12. **Step mode `step_push_rx`:** blocks are processed in order; after each block `DecodeWorker::service()` runs until idle, then `TxPath::service()`. A block's time stamp is the counter at its end. With nothing placed ahead, the TX read position follows the RX counter (a duplex stream); a placed burst is never skipped.
13. **`submit_burst` services the job at once in step mode** (nothing runs in the background), so `QUEUE_FULL` cannot occur in step mode; it is implemented and tested at the queue level. **A job the TX path refuses (behind the read position, overlapping) still returns `QUEUED`**; the refusal shows only as `counters().tx.jobs_refused` and an ERROR event. Say if the status should change.
14. **Large feeds:** a single `step_push_rx` of several seconds can finish more bursts than there are result slots (8 per producer) before the next poll; the user bytes of the later ones are then lost and a `RESULT_SLOTS_FULL` status counts it (a1_bench's bounded design). The Python `LayerServer.rx_feed` pushes 16 blocks at a time and polls after each.

## B. The Python type `modem_native.BurstTransceiver` (`cpp/python/modem_native.cpp`)

Raw CPython C API, no binding library. Built by `python3 cpp/build.py release` into `build/native-release-vext/lib/` (`-fPIC`; the binding is compiled with `-Wno-missing-field-initializers -Wno-cast-function-type`, the rest of the tree with the usual flags). **Native builds only: the cross builds have no Python headers.**

- One poll call (`poll_events`, user bytes copied into the event, slots released inside) and one wait call (`wait_events`, GIL released; in step mode it returns at once). Time stamps are plain Python ints (64-bit device sample positions).
- Every value from Python is checked before C++ is called (`ValueError`): configuration, settings (the calls, SSID codes, duplicate hashes, negative times), burst fields, payload mode 0..10 / rate 0..2, buffers (complex64, one-dimensional, C-contiguous), counts. A C++ `Error` is a `RuntimeError` with its text and code. A busy flag refuses a second concurrent call on one object.
- Operating state is set by `set_local_calls`, `set_acks_enabled`, `set_min_ack_delay`, `set_answer_header_only`, `set_hardware_profile`; each publishes a new `Settings` (generation returned) and posts a critical SETTINGS_APPLIED event with the sample from which it applies.
- `PY_SSIZE_T_CLEAN` is defined (Python 3.12 on the box needs it; the PC runs 3.14).
- **No environment variables are read by the library or the binding.** `sim/iqloop/layer.py` reads `MODEM_V3B / MODEM_DC / MODEM_DC_STAGE / MODEM_DC_FIT` as the old server did and passes the values in.

## C. Event rings and the full-critical-ring rule (proposal for C.1)

Ring per producer, critical and bulk class (`EventQueue`). **Critical ring capacity 256, from a bound:** at most 27 bursts per second at the shortest burst (`RX_HDR_SAMPLES` = 260 symbols x 32 = 8320 core samples = 36.7 ms), at most 2 critical events per burst (BURST_RECEIVED, ACK_SENT or one ERROR / STATUS), a consumer that polls at least every 2 s: 27 x 2 x 2 = 108, plus a reserve of 148 for settings events = 256. The bound is written in `TransceiverConfig`.
If a critical ring is full anyway: the event is counted (`critical_lost(producer)`), never an abort, never a block; the **sticky EVENTS_LOST record** (producer, count, first and last sample) is delivered at the head of the first poll after the loss, ahead of the surviving events; a further overflow gives a new record that counts only the new loss. Tested at the queue level (ring of 4, 20 events) and through the facade and Python (`event_critical_capacity` 4, 10 settings changes: 4 events and one record with count 6).

## D. The loop on the layer; modem_server deleted

- `sim/iqloop/layer.py::LayerServer` drives one step-mode object per station; `sim/iqloop/medium.py` takes the receiver's ACK decision, timing and samples from the layer (`ack_layer`). The chip model's 128-frame period alignment (`tx_start`), the blinding of the own stream and the sender's late-ACK rule stay in Python.
- **The ACK is matched to the burst under test** by destination, sequence and burst end (the layer also answers an earlier attempt that the harness had given up on, with the same sequence number; the old harness never saw those; counted as `layer_acks_other_burst`).
- **Interpretation of "identical seed by seed":** the acceptance run (`--phantom-acks`, the 0086-0095 behaviour where the layer does not answer) gives all 480 transfers identical in every compared result field; the only differences are the new counter `finding_layer_no_ack` in 22 transfers (`analysis/results/update84_0096/loop_rows/compare.md`).
- **Finding (harness bug of 0086-0095):** for a one-codeword burst whose only codeword was lost the old harness put an ACK on the air; `RxAssembly.ack_wanted` and the layer's rule 7 (`NO_SINGLE_CODEWORD_LOST`) do not answer. The loop now follows the layer by default. Effect (`loop_rows_strict`): 22 of 480 transfers differ, 3 of 60 row medians change, all upward (+0.18, +1.475, +0.015 kbit/s), mean goodput over all transfers 33.289 -> 33.322 kbit/s. No goodput reduction.
- The ACK start is integer device samples; `t_req` differs from the Python reference by under one device sample (at most 6 us), which the 128-frame alignment absorbs in every golden case and every table transfer.
- Deleted: `cpp/tools/modem_server.{h,cpp}`, `cpp/tests/modem_server.test.cpp`, `docs/cpp-port/modem-server-protocol.md`; `sim/iqloop/server.py` keeps only `Event` and `STATUS_NAMES`. Historical `analysis/*` scripts that import the old client are not migrated (they document their runs); `analysis/exchange_accounting_0087.py` (imported by a test) is.

## E. Verification

See `analysis/results/update84_0096/report.md`. Memory: one default object holds about 166 MiB (finding; section 5 of the report), above the 128 MiB memlock limit.

## What was not done (not in this task)

Worker mode, the ALSA `IoBackend`, the hardware `FrontEnd`, the service unit (requirement 11), step 2-4, the clock decision, on-air tests, test cuts.
