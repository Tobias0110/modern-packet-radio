# Review package 0098 (planning update 86, step 2 on hardware)

Sections A to G, then the "Questions for Matthias".

## A. Small fixes
`test_find_existing::test_fast` measures CPU time (`time.process_time()`, child processes excluded: asserts non-empty hits, below 2 s CPU) and so no longer fails under load; the qemu build test limit 900 -> 2400 s; `python3-dev` in `image/raspi/packages.txt`; "Questions for Matthias" appended to review package 0097. No C++.

## B. An ACK is never dropped for its position
* `TxPath::ack_floor(counter)`: the earliest start that can still be written = the ring's read position (counter + `tx_lead`, the playback buffer) and, only when `tx_lead` > 0 (worker mode, ALSA), also counter + `lead_max()` (the front end's lead). A planned start below the floor moves to the floor (`acks_moved_late` counted, `AckSentEvent::moved_late`, `planned_start`); a retry loop with a doubling guard (`ACK_PLACE_GUARD_SAMPLES` 128, `ACK_PLACE_TRIES` 8) covers a read position that runs past while the TX thread places. Step mode (`tx_lead` 0) keeps the old behaviour so the loop tables and vectors stay bit-identical.
* **Test change (a deviation):** the worker-vs-step equivalence test compares `rx_edges` strictly when the worker moved no ACK; when it did (under TSan the TX thread lags the I/O thread) it allows a difference of at most one edge per moved ACK, because the own-TX mark of a moved ACK covers another part of the stream. Release and ASan runs move none and stay strict.
* A moved ACK is judged against the late bound as any other (counted `acks_late` when beyond).
* **Not changed:** data bursts and exchange jobs that start before the read position are still refused with `BEFORE_READ_POSITION` (event `ERROR`/`CALL_ORDER`, the exchange is cancelled with a cause, the next cycle starts as usual). In the 1 h runs this is about 0.1 % of the exchanges (12 periods 28 of 10 291, 8 periods 10 of 10 459, 4 periods 8 of 10 799): the test tool's start margin of 30 ms was missed by a few hundred samples. Product code that submits bursts has to give its own margin; the layer does not move data bursts (it would break the sender's time-out base).
* **A capacity drop has its own counter** (`acks_dropped_capacity`); the "busy" drop (an ACK already queued) is unchanged.
* `AckSentEvent` gained `planned_start`, `moved_late`, `ready` and `decided` (the TX thread's counter when it handled the request: `ack_start - decided` = TX output latency). The Python binding's ack tuple has 15 fields.

## C. Playback buffer, 1 h runs, tx_output_latency
Tool `cpp/tools/worker_duplex_run` (self-answering duplex load through the cable, primary OE3TEC + aux OE3TEC-1, mode 10, 2048 B, ACK flag set) and `bench/hat_0098_duplex.sh`. The criterion was committed before the runs (`docs/cpp-port/playback-buffer-criterion-0098.md`). Results (Placement: product, cores per `threading-model.md`, `isolcpus=2-3 irqaffinity=0-1`, governor performance):

| periods of 128 frames | buffer at 150 kS/s | 1 h | xruns | exchanges ok / done | ACK start - decision | A1 |
|---|---|---|---|---|---|---|
| 12 | 10.24 ms | pass | 0 | 10 263 / 10 291 | not measured with the final metric (first run; buffer + period = 11.1 ms by calculation) | - |
| 8 | 6.83 ms | pass | 0 | 10 449 / 10 459 | 8.53 ms | - |
| 4 | 3.41 ms | pass | 0 | 10 791 / 10 799 | **5.000 ms** (min = median = max) | highest RT second 0.255 (limit 0.95), 72 PASS |

The smallest passing buffer is 4 periods. The output latency is the larger of buffer + one period (4.27 ms) and the front end's PA lead (5 ms): the PA lead decides, so `tx_output_latency_s` of `pi4_hat150` is 5.0 ms (measured, not computed). A smaller buffer than 4 periods would not shorten it. The front end's maximum lateness was 1.52 ms in the 4-period run once (0.29 ms in the others); no action failed.

## D. G.4 and the spike duplex tool
The 1 h runs of C are the G.4 run. `cpp-spike/src/i2s_duplex.cpp` is **not deleted yet**: `tests/test_i2s_duplex.py`, a part of `tests/test_hat_group5.py` and ten bench / board scripts (`bench/hat_*`, `tools/raspi-board/hat0084/group4.sh`, `hat0088/txcal.sh`, `g5_delay.py`) use it, and removing it means cutting tests, which needs the owner's go (listed in the report).

## E. modem_native on the Pi and the product process
Built natively on the Pi (`python3 cpp/build.py release --simd neon --jobs 2`, g++ 14, Python 3.13.5, 649 s, 95 module sources, 30 programs). `modem-service` (`image/raspi/files/usr/local/bin/modem-service`) is the Python entry point of `modem.service`; measurement in the report (VmLck / VmSize / VmRSS under the 512 MiB memlock).

## F. The C++ sender measured fairly
`TxPath::next_event` / `BurstTransceiver::next_tx_event()` (feeds split at the next TX event), counter-based noise per absolute sample (`--noise per_sample`, an option: the published table was made with per-feed draws and cannot be reproduced with per-sample noise, so python_ps is a new reference). 480 transfers on the sim-box with the new latency: C++ sender 33.036 against Python sender 33.174 kbit/s (-0.14, -0.4 %), 112 of 480 identical, rows: 20 medians down, 16 up (worst -6.3, best +5.1 kbit/s). **Premise correction:** the ~52 ms per time-out repeat of the C++ frontier is not a feed artefact: it is the layer's own time-out criterion (stream time). Not identical or better: the Python sender stays the default.

## G. One fixed TX scale
* **Done:** `TxPath::scale_to_headroom` (per-burst normalisation to a peak limit) and the `tx_peak_limit` option (config, binding, three tools) are removed; `TxPathConfig::scale` is one constant applied by `TxPath::apply_scale` to every burst (ACK, job, exchange); `tx_level.h` has `tx_fixed_scale(c_I, c_Q) = (0.98 - max|c|)(1 - 1e-6) / TX_WORST_PEAK_UNIT` (0.48; measured worst peak 0.4699, mode 9, 2 % margin); `BurstTransceiverConfig::tx_scale` (0 = derived; a positive value overrides; binding kwarg `tx_scale`). Off (0, bit-identical) without an offset: the loop tables and step-mode vectors are unchanged.
* **Premise that does not hold:** the builder output does NOT have equal mean power per mode within 0.1 dB (`analysis/results/update86_0098/g_tx_scale.md`): 4-QAM -12.05 dB, 16-QAM +0.15..0.21 dB, 64-QAM +0.20..0.34 dB, header-only -0.24 dB (1500-byte payloads; shorter bursts weigh the header segment more). One constant scale cannot give 0.1 dB: the tests assert payload modes within 0.4 dB and header-only within 0.6 dB of the 64-QAM mean; no compensation was invented (the owner's decision was "one fixed scale").
* **Level change** against the per-burst normalisation, worst burst: modes 0-3 -2.8 dB, modes 4-7 -1.0 dB, modes 8-10 0 to -0.14 dB, header-only / ACK -3.0 dB.
* The constant is a measurement of the builder: `cpp/tools/tx_scale_levels` re-measures it (to be repeated when the builder or the TX rate adapter changes; a test asserts that no built burst of the test set exceeds it).

## Questions for Matthias

1. The mean power of the built bursts differs by about 0.35 dB between 4-QAM and 64-QAM payloads and by 0.5 dB for header-only bursts (`g_tx_scale.md` section 3). Where does the
   builder's "equal mean power per segment" normalisation (`segment_amplitude`) leave this difference (pilot / training share, constellation mean)? Should the builder
   be corrected (changes every burst and every shared test vector) or is the 0.4 dB tolerance acceptable for "equal mean" in the test? Our lean: fix nothing in the builder,
   test equality of the payload modes within 0.4 dB and the segment mean separately, and let the owner confirm that wording.
2. The scale as a `TxPathConfig` value derived in one place from the measured worst peak (a constant of `tx_level.h` re-measured per device rate with `tx_scale_levels`):
   acceptable, or should the worst peak be computed at start-up from the builder? Our lean: constant plus a test that re-measures it (fails when the builder changes).
3. The worker-vs-step equivalence test now allows one `rx_edges` difference per ACK that the TX thread moved late (found under TSan; the own-TX mark of a moved ACK covers another stretch of the RX stream). Is a statement "equal unless an ACK was moved, then at most one edge per moved ACK" acceptable, or should the test assert that the differing edge lies inside the moved ACK's mark window? Our lean: the stronger window assertion in the next update; the weak form meanwhile.
4. `TxPath::ack_floor` is the ring's read position always, plus counter + the front end's lead only when `tx_lead` > 0 (worker mode with a playback buffer). Step mode must not use the lead because the loop tables and vectors depend on the exact start. Is a rule that depends on `tx_lead` > 0 acceptable, or should step mode get an explicit "front-end lead off" flag? Our lean: keep as is, document it in the design note.
5. Data bursts and exchange jobs that start behind the read position are still refused (`BEFORE_READ_POSITION`, `ERROR`/`CALL_ORDER`, the exchange is cancelled with a cause); only ACKs are moved. In the 1 h runs 0.1 % of the exchanges hit this with a 30 ms start margin. Should the layer expose the earliest startable sample (`counter + tx_lead + lead_max`) so Python can place a burst without a margin guess? Our lean: yes, as a read-only query in the next layer update, no automatic moving of data bursts (it would break the sender's time-out base).
6. `AckSentEvent` has the new fields `planned_start`, `moved_late`, `ready`, `decided`. The Python tuple grows to 15 fields (positional). Our lean: acceptable for now, switch to a named structure with the poll's next rewrite.
7. `tx_output_latency` is a profile constant (5.0 ms for `pi4_hat150`, measured) and not computed at start-up from `max(buffer + period, lead_max)`. Our lean: constant, because the measured value is the product's truth and the sender's time-out in the peer's profile must agree; a start-up check that warns when the configured buffer and leads give a different value would be cheap.
