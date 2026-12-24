<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Design of the `BurstTransceiver` layer: a proposal for Matthias's review

From the porting agent (Claude Code), 2026-12-15, task 0093 part C. Desk document: no code was written for it. It is the
design the design note (`design-note-receiver-ack-20261212.md`, below "the note") leaves open in its section 8: functions,
types, call order, queues and the split into subsystem classes. Matthias's answers to part 10 decide the next update's
work. Where the note leaves the form open, this document proposes one form and says why. Where it is unsure, it asks.
Nothing here moves a thread of `threading-model.md` section 2, and nothing here is a new requirement: the inputs are the
note, the guides (style 3.7, porting 3.5) and `burst-transceiver-requirements.md` (items 1-10, "R1".."R10" below).

**Conventions.** "Style 5.6" means `cpp-style-guide.md` section 5.6, "porting 7" means `porting-guide.md` section 7,
"note 4.5" means section 4.5 of the note, "TM 2c" means `threading-model.md` section 2c. Time is the 64-bit device sample
counter everywhere in the layer (porting 7).

## 0. Summary of the form
- One facade class `modem::BurstTransceiver`, composed of six subsystem classes, each with one owner thread (part 1).
- **Pure logic is separate from threads.** A new module `exchange/` holds the pure decision code (the ACK decision, the
  answered table, the settings value type; later the sender's exchange of step 2). It has no thread, no lock, no
  allocation after creation. The module `transceiver/` holds the subsystem classes that own threads, rings and queues.
- **Threads and cores exactly as `threading-model.md` section 2 and 2c.** The facade does not decide anything on the air.
- **Threads are drivers, not logic.** Every subsystem has a `service()` function that does one bounded unit of work. In
  worker mode a thread calls it in a loop; in step mode the test calls it (part 4). One code path, two drivers.
- **One answered table, owned by the TX thread** (part 8). This differs from note 4.5 in who decides; the reason is given.
- Operating state is one immutable `Settings` value published as a whole; each deciding thread takes the newest one when
  it starts on a burst (part 5).
- Three kinds of things that go wrong (style 4): a start or OS refusal is an `Error`; a burst outcome, an ACK decision or
  a queue-full condition is a status or a counter; a call-order mistake aborts and never can come from Python (binding
  checks first, style 7.3) and never from air data (style 4.6).

## 1. The subsystem classes and what each owns
Names follow style 7.2 (namespace `modem`; class names are nouns; no class is called `Modem`).

| Class | Owns | Owner thread | Notes |
|---|---|---|---|
| `BurstTransceiver` | the five classes below, the thread handles, the shutdown order, the `Settings` publisher, the counters block, lifetime state (`created`, `running`, `stopped`) | the caller (Python) for calls; owns no loop | The facade. Holds no DSP and no samples. Its methods are the Python type's methods (part 5). Style 7.2 "no god class": it only composes and forwards |
| `SampleIo` | the device back end behind a small interface (`IoBackend`: ALSA I2S in the product, a file or none in tests), the RX ring and the TX ring, the RX rate adapter (192 or 150 kS/s to 226.4), the TX proxy adapter, the device sample counter, slot-phase check, frame counting against time (TM 6, 6a), underrun and xrun handling | I/O thread (core 2, highest FIFO) | Only copies and counts. Never blocks. Writes the RX ring, reads the TX ring. Keeps the counter as an atomic 64-bit value the other threads read |
| `RxStage` | the streaming RX chain of today's `rx_chain.h` (rate adapter output -> `DcRemover` -> `Blanker` -> `FusedFilter` -> scan, edges, ranking, gate, burst search, **probe instance**, copy into a decode slot), the DC estimator state, the list of own-transmission intervals, the channel-state atomics | RX thread (core 3, FIFO 70) | Final results of header-only bursts and of small bursts stay here (TM 2c). Reads the RX ring |
| `DecodeWorker` | the `BurstQueue` with its slot pool (2 slots by default, `rx/burst_queue.h`), the full `Demodulator` instance, the result slots for received bursts | decode thread (core 2, SCHED_OTHER, resident) | TM 2c and 2d: no process start on core 2. The priority-inheritance mutex of the queue is the one lock (question 3) |
| `TxPath` | the TX build instance(s), the TX job queue, the ACK candidate queues, the **answered table**, the schedule of the next burst(s), the `FrontEnd` interface (SX1255 driver bit, PA control, gain writes), the own-transmission marker, the late-ACK bound | TX thread (core 2, FIFO 70, below I/O) | The single place where the TX driver and the PA are switched (R2). Writes the TX ring |
| `EventQueue` | the per-producer event rings, the result slots' hand-out, the counters (relaxed atomics, one writer per counter), the wake-up (one `eventfd`) | none (passive); producers write, Python polls | Python never blocks a real-time thread; real-time threads never wait for Python (style 7.2) |

Pure logic in `exchange/` (no thread, style 7.1; each one has its own unit tests, as the note asks in section 4.5):

| Type | What | Step |
|---|---|---|
| `Settings` | plain value (part 5): ACKs on/off, local call hashes (full-call hashes, up to 1 + 10) and the primary, minimum ACK delay in device samples, header-only answered, the profile's TA and latencies, later LBT parameters, AGC parameters, TX correction | 1 |
| `AckCandidate` | the inputs of note 4.1 from a decoded burst, one fixed-size record (no pointer, no payload): header valid, type, source hash, destination hash, sequence, mode id, codeword CRC bitmap, flag of codeword 0 (decoded or not), codeword count, the three SINRs, burst end sample | 1 |
| `AnswerTable` | capacity fixed at creation, oldest replaced when full, replacement by the next answered burst of the same source (key: full source call hash), expiry after the bound of one exchange | 1 |
| `AckDecision` | a status enum with one value per outcome (ANSWER_FLAG, ANSWER_REPEAT, ANSWER_HEADER_ONLY, ANSWER_CODEWORD0_LOST, and one NO_* value per refusal of rules 1-4, 6); `status_name`, `status_succeeded` (style 4.4) | 1 |
| `decide_ack(candidate, table, settings) -> AckDecision` | rules 1-7 of note 4.2, in order; pure but for the table update | 1 |
| `AckFrame` (builder input) | the fields of note 4.3 derived from candidate and settings | 1 |
| `ExchangeSender` | the C++ form of `TxExchange`: job, ACK slot, time-out in stream time, retries, outcome status | 2 |

The ACK samples are built by the existing TX code (`tx/burst.h`) from `AckFrame`; they must be bit-identical to the
Python reference (note 4.3).

## 2. The threads and their placement
Nothing moves. This is the table of `threading-model.md` section 2 / 2c / 2d with the layer's classes added.

| Thread | Core | Class / priority | Runs | Source |
|---|---|---|---|---|
| I/O | 2 | SCHED_FIFO 80 | `SampleIo::service()` | TM 2, 2d |
| TX | 2 | SCHED_FIFO 70 | `TxPath::service()` (build, schedule, front-end switching, ACK decision) | TM 2, 2c |
| decode worker | 2 | SCHED_OTHER, resident, never started per burst | `DecodeWorker::service()` | TM 2c, 2d |
| RX core | 3, alone | SCHED_FIFO 70 | `RxStage::service()` | TM 2, 2c |
| Python (link layer, host interfaces, service) | 0-1 | normal | calls into the Python type; not created by the layer | TM 2 |

- **Placement is configuration** passed in from Python (core, class, priority per thread). An OS refusal is an `Error`
  from `start()`; nothing falls back silently (style 7.2). The layer does not check that the placement equals the product
  placement; the board reports carry the `Placement:` line as before. It does check that the values are in range.
- **RT load rule of TM 2** stays: the I/O thread only copies; cores 2 and 3 stay below 0.95 RT load per second.
- **Start order:** memory (allocate everything once; lock it, R5) -> `EventQueue` -> `DecodeWorker` -> `RxStage` ->
  `TxPath` -> `SampleIo` last (the stream starts only when every consumer is ready: warm-up, start, slot-phase check,
  TM 6). **Shutdown order (defined, style 7.2):** (1) refuse new calls and jobs; (2) `TxPath`: cancel the burst not yet
  started, let a burst on the air end or mute it, drive silence, driver and PA off; (3) `SampleIo` stops the stream; (4)
  `RxStage`, then `DecodeWorker` stop and join (the queue is emptied, results not delivered are counted); (5) free. The
  stream stops only here (R10).
- **A thread error is an event, not an exception** (style 4.5): an underrun, a clock loss, a refused SPI write become an
  `EventKind::ERROR` record carrying the `ErrorCode` and the sample index.

## 3. The queues
All queues are bounded; capacity is configuration, fixed at creation. A full queue is **counted and reported**, never a
silent drop, and never a block of a real-time thread (TM 2 rules, TM 5; style 7.2).

| Queue | Writer | Reader | Kind | Capacity (default) | When full |
|---|---|---|---|---|---|
| RX ring | I/O thread | RX thread | lock-free SPSC, samples | at least 0.5 s of device samples (the cap of TM 5) | The **reader** enforces the cap: when the backlog exceeds 0.5 s it skips the oldest whole blocks, counts them (`rx_blocks_dropped`), and sets the `discontinuity` flag on the next block (TM 5, module interface Q7). The writer never waits |
| TX ring | TX thread | I/O thread | lock-free SPSC, samples | 0.5 s (proposal) | The TX thread schedules only what fits ahead of the counter; a burst that cannot be placed is refused with a status (`TX_NO_ROOM`) and counted. The I/O thread on an empty ring drives silence (R3) |
| Decode queue | RX thread | decode worker | `BurstQueue`, slot pool, PI mutex | 1 waiting + 1 in decode | Oldest burst that has not started is dropped, counted (`burst_dropped_busy`), reported as a status event (TM 2c; owner 2026-11-26 watch) |
| ACK candidate queues | RX thread; decode worker (**one queue each**) | TX thread | lock-free SPSC, `AckCandidate` records | 8 each | Candidate dropped and counted (`ack_request_queue_full`). Two SPSC queues instead of one MPSC: no lock and no CAS loop in a real-time thread |
| TX job queue | Python (serialised by the binding's busy flag) | TX thread | lock-free SPSC, `TxJob` records (copy of the user bytes into a slot) | 4 (step 3 will use more) | `submit_burst` returns a status `QUEUE_FULL`; the burst is not accepted. Python decides what to do |
| Event rings | one ring per producing thread (RX, decode, TX, I/O) | Python (poll) | lock-free SPSC, fixed-size records | 256 each | Per ring two classes: **critical** (ACK sent, exchange outcome, errors, settings applied) and **bulk** (received-burst records, status). Bulk is dropped when full and counted; critical has its own small reserve (64) so that a flood of bulk cannot hide an ACK event. Deviation from TM 5 "oldest of the lowest kind dropped": an SPSC writer cannot remove the oldest. See question 5 |
| Result slots | decode worker, RX thread | Python (poll, then release) | pool of fixed slots (codewords, CRC results, user bytes up to the largest burst) | 8 (configuration) | Burst record dropped and counted (`result_slots_full`); the ACK path does not use these slots |
| Settings | Python | each deciding thread | published value, part 5 | 1 current value | Not a queue |

Writer / reader summary: every queue has exactly one writer thread and one reader thread, so every one can be lock-free,
except the decode queue, which keeps the PI mutex of the existing code (question 3).

**Memory.** All slots, rings and tables are allocated at creation (style 3). Decode path 24.7 MB (TM 2c) plus the TX
instance, rings and the 8 result slots. The total is stated in the first implementation's report; the `mlock` limit of
R5 is 128 MiB.

## 4. Step mode (threadless)
Style 7.2 requires it: the caller pushes samples and drives the stages itself, deterministic, no real time.

**Construction:** `Mode::STEP` in the configuration creates the same objects but **no thread**, and `SampleIo` gets an
`IoBackend` that does nothing. The rings, queues, the answered table and the settings publisher exist exactly as in
worker mode. This keeps one data path: a bug in a ring shows in step mode too.

**The calls** (the Python type has the same names, with buffer-protocol arguments):

| Call | Does | Corresponds to |
|---|---|---|
| `step_push_rx(samples)` | feeds device-rate samples into the RX ring and runs `RxStage::service()` to the end of the new data; then `DecodeWorker::service()` until no burst is waiting; then `TxPath::service()` for the ACK candidates produced | I/O thread (RX side), RX thread, decode thread, TX thread's ACK path |
| `step_pull_tx(count)` | runs `TxPath::service()` up to the sample index `counter + count`, then reads `count` device-rate samples from the TX ring (silence where nothing is scheduled) | TX thread, I/O thread (TX side) |
| `device_counter()` | the 64-bit counter of the step clock | the I/O thread's counter |

- **The clock is the caller's.** In step mode the counter advances by `step_push_rx` count and by `step_pull_tx` count
  (a duplex test calls both with equal counts per block, as the loop harness does today).
- **When is a decision "ready"?** The decision sees the burst when `service()` of the stage that owns the final result
  returns, at the end of the push call. The ACK's start is then `max(burst end + max(TA/2, min delay), counter at the
  end of that call)`. This is the block granularity `modem_server.h` documents. A configurable `decode_latency_model`
  (device samples added to "ready") lets the loop harness model the worker's CPU time without timing anything (question 8).
- **Order is fixed and documented**: RX stage, then decode worker, then TX path, within one call. Worker mode has no such
  order; what both modes share is that the result of each stage is the same function of the same input.
- **What step mode does not prove.** It does not exercise the hand-over between the RX thread's copy and the worker
  (`reply-20261212.md` point 4: single-thread mode retries a truncated decode one block later). Every change of the RX
  chain or the demodulator therefore still runs `a1_bench` in worker mode under ASan on the PC before the Pi check; step
  mode adds the end-to-end ACK test on top (note 4.6, note section 6: the two-modem IQ loop checks the C++ decision and the
  ACK samples).
- **Uses.** (1) The two tests of note section 6 (decision against `RxAssembly.ack_wanted` plus rules 1-5; whole exchanges
  against `run_exchange`). (2) Several `BurstTransceiver` objects in one process for emulator-style tests (style 7.2).
  (3) The replacement for `modem_server` (part 6).
- A step-mode object refuses `start()` (a status), and a worker-mode object refuses `step_*` (binding check, style 7.3;
  in C++ a `MODULE_ASSERT`, style 4.6, since Python cannot reach it).

## 5. The Python type
`modem_native.BurstTransceiver` wraps one object (style 7.3). Raw CPython C API; outputs are copied; the GIL is released
around waits; one instance refuses a second concurrent synchronous call (busy flag). The binding validates before any
call into C++, and all rejections below are `ValueError`; an OS refusal at `start()` is `RuntimeError` with the
`ErrorCode` text (style 7.3). Ranges marked "proposal" are numbers the first implementation confirms from the bench.

### 5.1 Construction and configuration (changing any of it means a new object)
| Field | Meaning | Rejected when |
|---|---|---|
| `mode` | `"threads"` or `"step"` | any other string |
| `device_rate` | I2S rate in S/s | not in {150000, 192000, 200000} (as `ServerConfig` accepts today) |
| `scan_ms`, `block` | the RX chain's scan period and block size (R4; defaults 10 ms and 1024 per owner 2026-12-13) | `scan_ms` not in (0, 100], `block` not in [64, 16384] (proposal), or the pair that violates the chain's look-ahead rule |
| `rx_ring_seconds` | RX ring length | below 0.5 (the decided cap) |
| `tx_ring_seconds` | TX ring length | below the longest burst + 2 turn-arounds |
| `decode_queue_wait` | bursts waiting | not in 1..6 (the class limit) |
| `answer_table_capacity` | entries | below 4 or above 256 (proposal) |
| `ack_queue_depth`, `event_ring_depth`, `result_slots`, `tx_job_depth` | queue capacities of part 3 | zero, or above the limit of the memory budget |
| `placement` | per thread: core, scheduling class, priority | core out of range; class unknown; priority outside the class range; two threads on the same core where the layer was told they must not share (RX thread alone on core 3 is a rule of the product, not of the layer: not checked, see 2) |
| `lock_memory` | `mlock` at start (R5) | not a bool |
| `backend` | `"i2s"` (device name and slot width), `"none"` | missing device name for `"i2s"` |
| `max_burst_samples` etc. | the derived sizes | computed, not set |

### 5.2 Operating state (set by calls; never recreates the object)
| Setter | Range | Rejected when |
|---|---|---|
| `set_local_calls(primary, aux=[])` | 1 primary + up to 10 aux, canonical full callsigns with SSID (R8, task 0093 A) | not a valid canonical call, an SSID out of range, more than 10 aux, duplicates |
| `set_acks_enabled(on)` | bool | not a bool |
| `set_min_ack_delay(seconds)` | 0 .. 0.5 (`ACK_DELAY_RANGE_S`) | outside the range, not finite |
| `set_answer_header_only(on)` | bool (R9; Python derives it from the ARDOP state) | not a bool |
| `set_hardware_profile(...)` | TA, latencies, peers' decode models as `HwProfile` checks them | any field `HwProfile` refuses |
| later: `set_lbt(...)`, `set_agc_policy(...)`, `set_tx_correction(...)` | steps 3 and 4 and the calibration | by their own checks |

The setter returns the **generation** (an integer) of the new `Settings`. The binding checks every value; the C++ does
not re-validate what air data cannot reach and Python cannot send wrongly.

**How a setting reaches the threads.** `Settings` is a plain value (a few hundred bytes). The facade keeps the
authoritative copy; a setter copies it, changes one field and **publishes** the whole value through a sequence-lock
cell: the writer increments the sequence (odd), stores, increments (even); a reader copies the value and repeats if the
sequence changed or was odd. The writer is only the Python caller (serialised by the busy flag), so there is one writer.
The writer never waits; a reader retries at most as often as settings change (rarely). No lock, no allocation in a
real-time thread (style 7.2: "a published copy"). The alternative (a pool of immutable snapshots and an atomic index)
needs a retire rule for old slots; the sequence lock needs none for a value this small (question 4).
- **Consistency.** A deciding thread (RX thread, decode worker, TX thread) takes the newest `Settings` **once, when it
  starts on a burst or a candidate**, and uses that copy to the end. One burst is judged under one set (note 5).
- **"Applies from the next burst; the event says from which sample."** At publication the facade reads the device counter
  `s` and posts a critical event `SETTINGS_APPLIED(generation, valid_from = s)`. Guarantee: a burst whose decision starts
  after the event is judged under the new set; a decision that started before it uses the old one. `valid_from` is the
  counter at publication, which is an upper bound on the sample at which the first new-set decision can start. The note's
  wording "the device sample index from which it applies" is read that way (question 4).
- A **retune** or change of the TX/RX path is not a setter: it is a `FrontEnd` action (part 7) because it needs timing.

### 5.3 Calls, polled events and counters
| Call | Does |
|---|---|
| `start()` / `stop()` | worker mode: create threads in the start order of part 2 / the shutdown order. `start()` returns after the stream runs and the slot phase is verified, or raises |
| `submit_burst(job)` | step 1: a data burst for the TX thread with what its exchange needs (note 3.3); returns an id or `QUEUE_FULL` |
| `poll_events(max)` | up to `max` events, oldest first by (device sample, producer); never blocks |
| `wait_events(timeout_s)` | releases the GIL; returns when an event is pending or on timeout (waits on the `eventfd`) |
| `counters()` | a dict copy of every counter below |
| `step_push_rx`, `step_pull_tx`, `device_counter` | step mode only (part 4) |

**Events** (each carries the 64-bit device sample index): `ACK_SENT` (note 4.7: burst id, sequence, destination hash,
bitmap, SINR code, the data burst's end, the ACK's start); `BURST_RECEIVED` (header, codewords with CRC results, SINRs,
time stamps; bulk); `SETTINGS_APPLIED`; `EXCHANGE_OUTCOME` (step 2); `ERROR` (code, thread, sample); `STATUS` (burst
dropped busy, discontinuity, underrun, clock loss). A later decoded event of a burst **supersedes** an earlier
`HEADER_FAILED` of the same burst (R1): the reporter in `RxStage` holds a header failure until the burst resolves or the
burst's search position is past, and emits only the final one.

**Counters** (note 4.7 and TM): ACKs sent; not wanted (flag); not addressed to us; header-only not answered; late; dropped
(an ACK dropped because a data burst of ours was already on the air, note 4.4); `ack_request_queue_full`;
`burst_dropped_busy`; `rx_blocks_dropped`; `result_slots_full`; `event_dropped_bulk`; underruns; xruns; clock losses;
`settings_generation`. Counters are 64-bit relaxed atomics, one writer each; `counters()` reads them without a lock.
Python never needs a second snapshot, so values may be read at slightly different moments (stated in the docstring).

## 6. Where the tool code goes and what is deleted when
Rule of guides 3.4 / porting 8: temporary code (spikes, benches, loop tools) must not hold the module back; it is
deleted when its job is done, otherwise kept working and using the module's code directly. This is a plan, not a request
for an immediate change: nothing in `cpp/` changes before Matthias answers (no new features until then).

| Today | Goes to | When | What is deleted |
|---|---|---|---|
| `cpp/tools/rx_chain.h`: `RxChain`, `process_block`, `scan_service`, `decode_service`, `Pending`, `Stats` | `RxStage` (chain, scan, probe, copy) and `DecodeWorker` (decode of a slot) in `cpp/src/transceiver/`. The `Host` template argument becomes a small result sink (question 7) | The first code update after Matthias's answers. **Moved, not copied**: a1_bench and modem_server switch to the new classes in the same update, so there is never a second chain | `rx_chain.h` itself, as soon as a1_bench and `modem_server` build without it |
| `rx_chain.h`: `Resampler` (core -> device, "proxy of the TX rate adapter") | The TX rate adapter in `dsp/` (the library has none yet) used by `SampleIo` | With `SampleIo` | The proxy |
| `rx_chain.h` knobs `RX_BLOCK_DEFAULT`, `RX_SCAN_MS_DEFAULT` | Defaults of the `RxConfig` of the layer (R4; `reply-20261212.md` answer 1). Nothing in `rx/` uses them | With `RxStage` | The two constants in `tools/` |
| `rx/burst_queue.h` | stays in `rx/` (pure logic, no thread dependency); the mutex and condition variable live in `DecodeWorker` (question 10) | - | - |
| `cpp/tools/modem_server.h/.cpp`, `docs/cpp-port/modem-server-protocol.md`, `cpp/tests/modem_server.test.cpp` | The two-modem IQ loop's C++ side becomes `BurstTransceiver` in step mode behind the Python type | After the Python type works in step mode and the loop test (`tools/loop_table.py`) runs on it, with the same published tables as acceptance | The server, its protocol document (marked deleted in the index), its test. Its message format is not kept |
| `a1_bench` worker path (`pthread` queue code in the tool) | `DecodeWorker` | With `DecodeWorker` | The tool's own queue and mutex code. **Stays**: `a1_bench` as a bench, in its own timing build family, calling `RxStage` and `DecodeWorker` directly with a timing host (porting 8) |
| the other `*_bench`, `*_port_check` tools | unchanged: they call library classes, not the tool chain | - | - |

**Directory proposal** (Matthias owns the layout; question 2): `cpp/src/exchange/` (pure logic: `settings.h`,
`ack_candidate.h`, `answer_table.h`, `ack_decision.h`, each with `*.test.cpp`, and an `edges.test.cpp` as the other
directories have) and `cpp/src/transceiver/` (`burst_transceiver.h`, `sample_io.h`, `rx_stage.h`, `decode_worker.h`,
`tx_path.h`, `event_queue.h`, `front_end.h`, `settings_cell.h`). `forward.h` gets every new type (style 6.1). The step-1
code of part D of task 0093 goes into `exchange/` now, because it does not depend on the answers to part 10 except for
question 1 (who calls it), which only changes the caller.

## 7. How steps 2-4 plug in without a redesign
Every item below uses a place that part 1 already has. None adds a thread or a class that is not in part 1.

**Time base of the TX side (task 0097):** the TX ring's read position is `counter + tx_lead` (`SampleIo::tx_lead()`: the playback frames queued ahead of the capture), so a ring position, a front-end due sample, an own-transmission mark and an ACK start all mean the instant at which the sample is at the device's output. Without the lead the stream reached the antenna one playback buffer late and the driver was switched off before the burst had been played (E.3 run 2).

| Item (note section) | Where it lives | How it plugs in |
|---|---|---|
| **TX/RX switching, driver on/off sequencing (R2)** | `TxPath` + the `FrontEnd` interface. **One place: the TX thread.** | See below |
| **Own-transmission marking** (note 3.4; TM 3) | `TxPath` writes, `RxStage` reads | See below |
| **Listen-before-talk slot** (step 3) | `TxPath` decides, `RxStage` publishes the channel state | See below |
| **Queue of next bursts** (step 3) | `TxJob` queue (part 3) | Capacity raised; jobs carry mode and rate chosen at queue time |
| **AGC moment** (step 4) | `FrontEnd` actions, gated by `RxStage`'s burst-in-progress flag | See below |
| **Sender's exchange** (step 2) | `exchange/ExchangeSender` called from `TxPath::service()`; RX results enter through the ACK candidate path | The ACK arriving for our burst is just another received header-only burst; `RxStage` posts it to the TX thread (a second record type in the same queues) |

**TX/RX switching (R2).** The TX thread holds a small schedule of at most one burst on the air and one waiting. For a
burst starting at device sample `t0` and ending (tail included) at `t1`, the `TxPath` does, in this order, and nowhere
else in the code:
1. `FrontEnd::tx_driver_on` at `t0 - lead_driver` (lead = SPI write + 0.2 ms settling + margin, a hardware-profile field;
   it must lie inside the 7.1 ms turn-around budget, R2); `FrontEnd::pa_on` at `t0 - lead_pa` where a PA is fitted. The
   `tx_enable` bit stays on (R2).
2. Writes the own-transmission interval to the RX side (next row), **before** the samples are placed in the TX ring.
3. Builds the burst and places the samples at index `t0` in the TX ring.
4. After `t1` (burst end plus the tail): `pa_off`, then `tx_driver_off`.
`FrontEnd` is an interface with a hardware implementation (SPI to the SX1255, GPIO 22 / 23 through the state-machine
driver that never releases both inputs together) and a recording implementation for step mode and tests (it logs
(action, due sample) so tests check the sequence and the lead times). The TX thread has to act at a sample time: it
converts a device sample to a `CLOCK_MONOTONIC` time with the mapping the I/O thread refreshes every period (the counter
and the time of the last period boundary, published as a seqlock pair) and sleeps with `clock_nanosleep(TIMER_ABSTIME)`.
The error of the mapping is at most one period (64-128 frames, about 0.4-0.85 ms at 150 kS/s) and is part of the lead
time. Alternative (the I/O thread executes the actions at the period that contains the sample): more exact, but the I/O
thread must only copy (TM 2, 2d), and an SPI write can take longer than that rule allows. We propose the TX thread
(question 6).

**Own-transmission marking.** `TxPath` pushes `(t0, t1, tag)` into a bounded SPSC queue read by `RxStage` (tag:
`NORMAL`, `CALIBRATION`). `RxStage` consumes all marks before it processes the samples whose index is at or after `t0`
(the RX thread lags the counter, so the mark is always there first; a mark that arrives late is counted as
`own_mark_late` and is a bug report, not a recovery). Effect: no candidate search inside the interval, a gap in the idle
gate statistics, no burst-heard event unless `CALIBRATION`, and the DC estimator treats the interval like a blanked one
(R6). `mdm_rx_note_own_tx` of `module-interface.md` thus becomes an internal call and leaves the Python interface
(note 3.4).

**Listen-before-talk slot (step 3).** `RxStage` already knows the channel block by block. It publishes `ChannelState`
(busy flag, sample index of the last busy block) in atomics (single writer). At each slot boundary the `TxPath` reads it
and applies p-persistence and the slot time from the `Settings` copy it took at the start of the decision; the
pseudo-random draw uses a generator seeded from the configuration (deterministic in step mode). A positive decision
places the burst at the **first sample** of the slot. LBT applies to the first burst of an exchange only: the ACK, the
retry 14 ms after an ACK and the data burst after a probe never sense (ADR 0020; note 3.4).

**The ACK priority and the next burst.** An ACK candidate that becomes an ACK replaces a data job that has not started;
a data burst on the air is never cut, the ACK is then dropped and counted (note 4.4). The same rule holds with a queue of
next bursts: the ACK goes before the first job that has not started.

**The AGC moment (step 4).** Python owns the policy (target level, step). A gain request is a `FrontEnd` action queued to
the TX thread, which owns every SPI write (one writer: no concurrent SPI access). The TX thread applies it only when
`RxStage`'s atomic `burst_in_progress` is clear and no own burst is due within the settling time, and reports the sample
index of the change in an event. `RxStage` receives a mark for it (like an own transmission, tag `GAIN`) so that the
blanker and the DC estimator do not read the step as a signal. (Question 6 asks whether gain writes should be done by the
TX thread or by the service thread under a rule from the RX side.)

**Time-out in stream time (R7).** `ExchangeSender` counts the ACK slot and the time-out in device samples from the end of
our burst (known exactly to the TX thread); the result that ends a time-out is evaluated by `TxPath` against the counter,
and a received ACK enters with its device sample index. No conversion of host time is needed.

## 8. The answered table: one per deciding thread, or one owner?
**Proposal: one owner, the TX thread.** This is a deviation from note 4.5 ("the thread that has the final result decides")
and it needs Matthias's agreement (question 1).

**The problem.** The decision has two deciding threads (RX thread for header-only and small bursts, decode worker for
bursts with a payload, TM 2c). A source and sequence can cross the threads: the first burst of a sequence may be small
and decided on core 3 (payload segment at most 4096 samples), its repeat may carry other codewords and be larger, so it is
decided on core 2. Rule 5 (a repeat is answered) then needs the entry written by the other thread. Two tables lose
exactly the case rule 5 exists for. One table shared by two writer threads needs a lock or an atomic multi-field update,
both against the rules of style 7.2 for real-time threads.

**Why the TX thread.** It is the one thread that sends ACKs, so every table write belongs to a transmission it makes:
(1) the table has one writer and one reader, no lock, no atomic. (2) The decision can still use the pure function of
the note: the deciding threads do not decide; they post an `AckCandidate` (part 1) and the TX thread calls
`decide_ack(candidate, table, settings)`. (3) It adds no latency to what the note specifies: the deciding thread already
wakes the TX thread for the request (note 4.5, TM 2c "ACK build"); the call costs microseconds, and the table update and
the build then happen in the same wake-up. (4) All the ACK counters of note 4.7 have one writer. (5) The rule "an ACK
has priority over a data burst of ours that has not started" (note 4.4) needs the schedule and the table together; both
are the TX thread's.

**The costs.** One record per valid-header data burst crosses a queue even when the answer is "no" (rules 1-4, 6, 7).
The rate is bounded by the bursts on the air (at most about 100 per second in the flood case the TM watches). The two
candidate queues are bounded (8); a flood of candidates that all answer "no" could push an ACK candidate out. To keep the
ACK path ahead, the deciding thread does not post candidates for invalid headers and for ACKs (rule 2: nothing to decide,
only a counter), and the TX thread reads the older queue first; whether this is enough is measured in the flood case of
the first implementation. **Rejected alternatives:** (a) one table per deciding thread with the cross-case lost (wrong
answers to repeats); (b) one shared table under the PI mutex of the decode queue (a lock on the RX thread, which TM 2c
avoids for everything else); (c) a lock-free table with atomic entries (an entry is more than one word; a torn read would
give a wrong answer to a repeat). **The pure function does not change with the answer:** if Matthias prefers deciding on
the deciding thread, only the caller and the table's home change.

**Expiry** (the bound of one exchange, note 4.1) is evaluated by the TX thread at each insert and lookup (an entry older
than the bound counts as absent). The porting agent derives the number from the hardware profile and states it in the
package of the implementing update.

## 9. Requirements 1-10 placed
| # | Requirement (short) | Subsystem that meets it | How |
|---|---|---|---|
| R1 | A later decoded event of a burst supersedes an earlier `HEADER_FAILED` | `RxStage` (result reporter) | Hold a header failure until the burst resolves; one final event per burst. The ACK path never sees a header failure (no candidate) |
| R2 | TX driver on/off with lead times inside 7.1 ms; PA only for the transmission | `TxPath` + `FrontEnd` | Part 7: one place, the TX thread; the lead times are profile fields in `Settings` |
| R3 | Underrun drives silence, is counted and logged with the thread states; the burst is reported failed | `SampleIo` (silence, count, thread states) and `TxPath` (burst status) | The I/O thread drives zeros on an empty ring, raises `ERROR`/`STATUS` with the last states of the four threads (heartbeat counters); `TxPath` marks the burst on the air `FAILED_UNDERRUN` |
| R4 | Scan interval and block size are RX configuration of the layer | the Python type's configuration, `RxStage` | Part 5.1; nothing in `rx/` uses them |
| R5 | Memory locked; `LimitMEMLOCK=128M`; the Demodulator is 18.7 MB | `BurstTransceiver::start()` | `mlockall` or `mlock` of the arena when `lock_memory`; a refusal is an `Error` from `start()`. The systemd unit and the `limits.d` file stay outside the C++ (image tree) |
| R6 | DC estimator state with the RX chain, reset on retune; calibration state per board loaded at start, written by the calibration only | `RxStage` (estimator); Python loads and writes the file | The calibration file is Python's (service); its values enter as operating state. The open points of `product-calibration-open-points.md` are not decided here. A retune is a `FrontEnd` action that also resets the estimator (question 11) |
| R7 | ACK time-out and turn-around in stream time; the next step after a time-out is part of the requirement | `TxPath` + `exchange/ExchangeSender` (step 2); until then the Python time stamps | Part 7 "time-out". In step 1 the layer reports end-of-burst and ACK-arrival sample indices that Python's time-out needs |
| R8 | Address with the SSID: destination hash on the full call; local calls as full-call hashes; ACK to the full source call | `Settings`, `decide_ack`, `AckFrame` | `set_local_calls` takes the full-call hashes computed by Python (task 0093 A.7: the canonicalisation is Python's; C++ receives hashes and codes; question 9); the answered-table key is the full source call hash |
| R9 | Header-only bursts answered unless ARDOP is active, DISC, and LISTEN or ENABLEPINGACK false | `Settings` (`answer_header_only`), `decide_ack` rule 4 | Python computes the bool from the ARDOP state and calls the setter when it changes |
| R10 | The stream is continuous; a change of state never recreates the layer; playback buffer depth in the I/O design | `SampleIo`; the operating-state mechanism | The stream starts in `start()` and stops in `stop()` only; every setter is a call. Playback buffer depth and the xrun-experiment results are `SampleIo` configuration (`tx_ring_seconds` and the device period fields); they are not decided here |

## 10. Questions for Matthias
Each with our lean. The lean is what the next update does unless he answers otherwise.

1. **Who decides, and who owns the answered table?** Note 4.5 has the thread with the final result decide and write the
   table. Because a (source, sequence) can cross the RX thread and the decode worker, we propose that both post an
   `AckCandidate` and the **TX thread** calls `decide_ack` and owns the table (part 8). *Lean: TX thread owns table and
   decision; the pure function is unchanged.*
2. **Directory layout.** `cpp/src/exchange/` for the pure logic and `cpp/src/transceiver/` for the threaded classes, or
   one directory? *Lean: two; the pure logic is testable in the same way as `fec/` or `frame/`, and step 2's
   `ExchangeSender` joins it.*
3. **The one lock.** The decode queue keeps the priority-inheritance mutex and condition variable of TM 2c (4 operations
   per burst, never held during a copy or decode). Style 7.2 says rings are lock-free; are the PI mutex and the condition
   variable acceptable as the single exception, or do you want the lock-free two-atomic-index form that TM 2c mentions?
   *Lean: keep the mutex, as measured; revisit only if a trace shows it.*
4. **Publishing settings.** A sequence-lock cell with a plain `Settings` value, or a pool of immutable snapshots with an
   atomic index? And is `valid_from` = the device counter at publication, with the guarantee of part 5.2, what the note
   means by "the sample index from which it applies"? *Lean: sequence lock; `valid_from` at publication.*
5. **Events and overload.** Per-producer SPSC rings with a critical and a bulk class (bulk dropped and counted when full)
   instead of "drop the oldest event of the lowest kind" (TM 5), which an SPSC writer cannot do. Python waits on one
   `eventfd`. *Lean: as proposed; the drop policy changes in TM 5 in one line.*
6. **Who switches the front end, and how does the TX thread wait for a sample time?** All SPI and GPIO writes (driver,
   PA, later gain) by the TX thread, timed by a counter-to-`CLOCK_MONOTONIC` mapping the I/O thread publishes each period;
   the alternative is the I/O thread executing sample-indexed actions. Also: gain writes by the TX thread under the RX
   thread's `burst_in_progress` flag, or by the service thread? *Lean: TX thread for all three; the mapping error (one
   period) goes into the lead time.*
7. **The `Host` of the chain.** `rx_chain.h` takes a host as a template argument (clock, worker, result sink). In
   `RxStage` we propose a small result-sink interface with `FuncPointer` callbacks (style 5.7), and the CPU clock of the
   timing categories stays in the bench only. Or keep a template for the benches' sake? *Lean: `FuncPointer` sink;
   benches pass a timing sink.*
8. **Step mode's notion of decode time.** The decision becomes ready at the end of the push call that produced the final
   result, plus an optional `decode_latency_model` in samples. Is that the right deterministic model, or should the
   step mode process the decode only when the caller says so (an explicit `step_decode()`)? *Lean: as proposed; one call
   order, documented; the worker path is covered separately by the ASan `a1_bench` run.*
9. **Hashing the callsigns.** Task 0093 (A.7, D.1) decided that the canonical address (base plus `-SSID`) is formed in
   Python and C++ receives full-call hashes and SSID codes, as the note's section 5 says; a later change of what is
   hashed then needs no C++ change. The alternative, strings hashed in C++, would need the canonicalisation of
   `tnc/callsign.py` a second time. Any objection? *Lean: hashes from Python, as decided; the ACK's destination hash
   is formed in C++ from the received source field and byte 19 with the generated CRC, and a shared test vector set
   pins both sides to the same hash.*
10. **`BurstQueue` stays in `rx/`.** It is pure slot logic with no thread dependency; the mutex and condition variable move
    into `DecodeWorker`. Or move it to `transceiver/`? *Lean: stay in `rx/`.*
11. **Retune and the DC estimator (R6).** A retune is a `FrontEnd` action that resets the estimator and blanks a stated
    interval; the calibration state stays Python's file whose values are operating state. Is "the layer holds values,
    Python holds the file" the line you want, given the open points of `product-calibration-open-points.md` are not
    decided? *Lean: yes, and no more until the owner decides those.*
12. **Time stamps in Python.** 64-bit device sample indices as Python `int`, no conversion to seconds in the layer; the
    profile's `rx_latency_s` and `tx_latency_s` are applied in Python for logs. Agreed? *Lean: yes (porting 7: "time
    stamps reach it for logs and statistics").*
13. **Step 1 before the layer.** Part D of task 0093 puts the decision function, the table and `Settings` into
    `exchange/` without threads. If you prefer another home before the layer exists, say so; moving them later is a
    rename. *Lean: `exchange/` now.*

## 11. Answers of 2026-12-17
Matthias's reply (`reply-20261217.md`, answers to part 10; the text above is kept as written on 2026-12-15 and is not edited). One line per question:

1. Who decides the ACK and owns the table: **agreed, the TX thread**; the RX thread and the decode worker post `AckCandidate` records.
2. Directory layout: **agreed, two**: `exchange/` (pure logic) and `transceiver/` (threaded classes).
3. The one lock: **agreed**, the decode queue keeps its priority-inheritance mutex and condition variable (porting guide 7); a second lock or a longer hold needs Tobias's and Matthias's agreement with a trace.
4. Publishing `Settings`: **agreed, as the new base type `SeqlockCell<T>`** (style 5.10), `valid_from` = the counter at publication; one writer; the cell holds the value as atomic words (TSan-clean, no explicit fences).
5. Events and overload: **agreed**, rings per producing thread, critical and bulk class, bulk dropped and counted; none of it reaches Python (one poll call, one wait call, style 7.3); `threading-model.md` 5 changed.
6. Who switches the front end: **Tobias's decision** (hardware timing); Matthias's condition: measure on the board the worst case of an SPI write against the lead time and the 7.1 ms turn-around; the I/O thread stays copy-only.
7. The `Host` of the chain: **neither a template nor a `FuncPointer` sink**: the subsystems are coupled through the layer's queues (style 7.2); the timing categories' CPU clock stays the stage timers' injected clock in the timing build only.
8. Step mode's decode time: **agreed** (ready at the end of the push call plus the optional `decode_latency_model`); the worker path stays covered by the worker-mode `a1_bench` run under ASan.
9. Hashing the callsigns: **agreed**, the canonical address and its hash are Python's; a shared JSON vector set (callsigns and hashes) pinned by a Python and a C++ test.
10. `BurstQueue`: **move it to `transceiver/`** (`rx/` is the DSP layer).
11. Retune and the DC estimator: **agreed**, the layer holds the values, Python holds the file; nothing more until the calibration points are decided.
12. Time stamps in Python: **agreed**, plain 64-bit device sample positions, converted in Python.
13. Step 1 before the layer: **agreed**, `exchange/` now.

**The three changes to this document that follow from the reply (the text above is not rewritten; read it with these):**
- **`FrontEnd` and `IoBackend` are not interfaces** (parts 1, 6, 7): each is one class with a closed `enum class` of back ends (hardware / recording; ALSA / none) and a `switch` where they differ, as the SIMD kernel selection (style 7.2); `FrontEnd` always records its actions (action, due sample) in a log that tests read, and with the hardware back end it also performs them.
- **No `Host` template and no result-sink interface** (part 6, question 7): `RxStage::service()` writes its results into the decode queue, the ACK candidate queues and the event ring; the next stage, a bench or a test reads the same queues.
- **`BurstQueue` moves to `cpp/src/transceiver/burst_queue.*`** (part 6, question 10); the mutex and condition variable stay in `DecodeWorker`.

**Owner's decision on question 6 (2026-12-18):** the TX thread switches the front end for now (SX1255 driver bit, PA control, later gain writes; the I/O thread stays copy-only). The SPI write time is measured on the board in update 85 against the 7.1 ms turn-around, as Matthias asks. Recorded in `threading-model.md` section 5.

Not changed by the reply: the block default of part 5.1 is 1024 (owner, 2026-12-13); the 4096 of `reply-20261212.md` stays replaced.
