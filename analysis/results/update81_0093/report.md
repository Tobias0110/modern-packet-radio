<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Task 0093 (planning update 81): the address with the SSID, guides 3.7 / 3.5 and the rename, the `BurstTransceiver` design, the receiver's ACK decision, two leftovers

## Summary for the owner
- **A, the SSID in the on-air address: done** (Python specification, documents, `cpp/src/frame/`).
  - Destination hash = CRC-16 of the canonical full call (`callsign.address`: upper case, `-0` dropped). The sender's SSID code goes in header v1 byte 19 (`src_ssid`, 6 bits, bits 6-7 zero). A code above 41 is an invalid header: not delivered, counted (`rx_invalid_ssid`), no ACK. In C++ that is a status (`SsidStatus`), not an abort.
  - The kind-3 prefix is removed, and kind 3 stays reserved. Queues, rate book, rate start and `heard` are keyed by the full call. The ACK goes to the full sender call, and its source is the local call that was addressed.
  - ADR 0008 has a note: the SSID is not part of the identification. The update 42 / task 0051 decision is marked superseded in `frame-v1.md`, `native-interface.md` section 8, `native-protocol.md`, `tnc-design.md`, ADR 0027 and the decision sheet.
  - **Redundancy check:** written in `docs/frame-v1.md`. One source per quantity; the destination SSID is not sent (it is in the hash); no sentinel; 6 bits; no new reserved bytes. **Cost on air 0 bytes**: the 2 prefix bytes per message with SSIDs are saved (0051 estimate 0.8 % at 256 B). What is lost with SSIDs: aggregation across the SSIDs of one station, and one first-contact probe per SSID.
  - **Goodput: 0 kbit/s on the published rows** (they use no SSID). A station without an SSID sends byte-identical bursts: the Python hash proof `analysis/nossid_hash_0093.py` gives the same digest before (f22de76) and after; the 597 C++ TX burst hashes are identical; the published loop rows re-run: 59 of 60 rows +0.000, one -0.10 kbit/s inside the scatter (`verify.md`).
  - **Three-station test: on the emulator, no fallback needed.** The change is small: `RadioMedium` picks the peer by the destination hash, and the other stations hear the burst as monitor traffic. `tests/test_address_0093.py` (19 tests): OE3TEC-1 / -2 / -3; a burst for -1 is delivered and acknowledged only by -1; the ACK goes to the full sender call; three rate books; a probe to -2 is answered only by -2; a broadcast is answered by nobody.
  - The pair API and the two-station behaviour are unchanged. The existing tests that used kind 3 or the base-call key were rewritten to the new rule; 2 kind-3 codec tests were removed with the protocol item (list in the review package, section A).
  - Slow sweeps before / after: 2 passed, 23701 checks each, identical status counts. Worker-mode `a1_bench` under ASan + UBSan: every data and ACK burst decodes, 0 sanitizer lines. **Pi: A1 highest second 0.2540** (0.2532 in 0092; product configuration, `verify.md`).
- **B, Matthias's package: done.** `Modem` -> `BurstTransceiver` in every line of note 9.4 table A, plus one the grep missed (`rx/dc_remover.h`); the section 10 documents brought in line (superseded text marked); porting-guide section citations corrected; README and `PORTING_NOTES.md` entries.
  - **Two lines left on purpose:** the 9.4 list includes two lines in `docs/cpp-port/testing-framework-reference-impl/`, a folder we never edit. They are left for Matthias (our copy `cpp/test_framework/` is changed).
  - The scan of 3.7 / 3.5 against the existing code is in review package section B.3. Open for the next update, with sizes: `create()` arguments sorted into configuration / operating state (about half a day, with the layer's `Settings`); 64-bit sample time stamps in `modem_server` (with the layer); a docs grep for bare "transceiver" (30 min).
- **C, the `BurstTransceiver` design: written for Matthias** (`docs/cpp-port/burst-transceiver-design.md`, desk, no code). It proposes a facade over `SampleIo`, `RxStage`, `DecodeWorker`, `TxPath` and `EventQueue`, with the pure logic in `cpp/src/exchange/`.
  - Thread placement: as `threading-model.md` has it, nothing moved. Every queue is bounded, with one writer and one reader and counted overflows.
  - Step mode drives the same `service()` functions as the threads. Settings are an immutable snapshot published through a sequence lock, with the device sample it applies from.
  - Steps 2-4 add no class or thread.
  - **13 questions for Matthias**, each with our lean. The main one, question 1: the TX thread owns the answered table and calls the decision (a deviation from note 4.5, because a burst can cross the RX thread and the decode worker).
  - I corrected the draft's question 9 to the task's decision: Python hashes the local calls; C++ receives hashes and codes.
- **D, the receiver's ACK decision in C++: done** (`cpp/src/exchange/`: `Settings`, `AnswerTable`, `decide_ack`, `ack_header`).
  - The decision applies rules 1-7 in order, one status per cause, and nothing on the air path aborts. No thread, no setter.
  - The ACK headers equal Python's `ack_for_burst` byte for byte in all 261 answered cases, with and without SSIDs. The samples match within 4.2e-7 of the RMS (float32 against float64). The 597 TX hashes are unchanged.
  - ASan + UBSan: 366 passed, 0 failed. Two planted faults were caught.
  - **Stated numbers (product profile `pi4_batch_neon`):**
    - Late-ACK bound (end of the sender's ACK slot): **53.21 ms** (10217 samples at 192 kS/s).
    - Answered-table expiry (4 x the longest burst with its ACK time-out): **41.84 s**.
  - The worker path is not touched (no chain change).
  - Against `run_exchange`: 247 of 251 transmissions agree. In the 4 others the note's rules 5 / 7 differ from the emulator on purpose: a repeated single-codeword burst whose codeword 0 is lost again gets a time-out instead of an ACK (no data lost); one ACK goes to a burst that did not request one, and the sender ignores it. No published row changes.
  - The home (`exchange/`) and the caller wait for Matthias's answers to design questions 1, 2 and 13.
- **E.1, `RX_DC_FIT_TOL` = 0: done** (`analysis/rx_v1.py`, the generated constant). The default switch is unchanged.
  - **C++ penalty, Ct:** 0.20 -> **0.10 dB** (QPSK 1/2) and 0.15 -> **< 0.05 dB** (64-QAM 5/6). Static line and no line: < 0.05 dB.
  - **Checks:** the checker passes (3000 cases, also with a -15 dBc line, and 300 cases under ASan); `a1_bench` under ASan in worker mode: every data and ACK burst decodes.
  - **Pi:** A1 0.2545.
  - **Published rows:** no change beyond the scatter (above).
  - **Two tests adjusted:**
    - The DC-free SINR bound of `test_rx_dc_0092` went from 0.05 to 0.1 dB (measured 0.053 dB). The decode outcomes are still equal.
    - The C++ stored-burst test now turns the fit off, like the Python vectors it compares with. The regressor stays covered by the DC vectors, the checker and the loop. No assertion was removed.
- **E.2, the fixed-policy 1 kB rows (-0.78 kbit/s): the cause is a margin that became too small.** The mode is unchanged (64-QAM 3/4); every extra time-out is a late ACK, not a lost codeword. The update 80 preset moved the sender's ACK time-out 1.87 ms earlier. The ACK-ready time of this burst scatters 42-57 ms around the threshold, so more ACKs land late.
  - `ack_ready_margin_s` 10 -> 11.9 ms restores the pre-preset values exactly; **12.5 ms gives 7.4 / 7.6 kbit/s against 4.9 published (about +2.5 kbit/s)**. The auto rows keep 10.65 kbit/s but lose their 4 time-outs per transfer.
  - **Nothing changed: question 1.**
- **Your actions:** upload the sync zip, then `git tag -f claude-sync`.

## Questions for you (none blocks the next update)
1. **ACK-ready margin** (goodput rule): `ack_ready_margin_s` 10 ms (as now) or 12.5 ms? The fixed-policy 1 kB rows go **+2.5 kbit/s** (4.9 -> 7.4 / 7.6); the auto rows keep their goodput (10.65) and lose 4 time-outs per transfer. The cost: a lost ACK is detected 2.5 ms later per retry. Not measured: other sizes and the full table (one box run of 3 min).
2. **The late-ACK bound** (7c): with the Pi decode model, the receiver's own ACK legitimately starts up to 347 ms after the end of a long slow burst (45 of 165 grid cells are above 53.2 ms). A single number would count those as late. Should the bound be per burst (end of the sender's ACK slot for that burst's decode model, which puts the decode model into `Settings`), or a single number?
3. **The public spec** `docs/public/callsign-encoding.md` is frozen at v1.0 and says byte 19 = reserved flags. Publish a v1.1 with the SSID code?
4. **The product receiver profile:** `tnc/hwprofile.py` calls `pi4_hat150` "the product receiver", but the image sets `pi4_batch_neon`. Which one is the product? D gives its numbers for both (expiry 41.84 / 42.28 s).

## Open points (no decision needed now)
- **Frame and session:**
  - Frame v2 negotiation had byte 19 in reserve (checklist question 6); frame v2 now needs its own field.
  - CONNECT_REQ's `src_ssid` / `dst_ssid` now repeat the address; remove them at the next session-item change.
  - `RX_MESSAGE.dest` is now the addressed call for stations without an SSID too. A host sees a non-empty field.
- **Python receiver:**
  - `rx_v1.ack_for_burst` raises an exception on a non-ASCII source field or 17 codewords (air data). The C++ rule refuses both with a status. The Python fix is small and goes with the next receiver change.
  - `MAX_LOCAL_CALLS` is defined twice in Python (`tnc/radiolink.py`, `tnc/native_wire.py`).
- **Tests:** the stored C++ burst vectors are made with the DC fit off. Regenerating them with the fit on is Matthias's or the next update's choice.
- The xrun experiments wait for the I/O subsystem design (owner, 2026-12-15).

## Parts and files
| part | report | status |
|---|---|---|
| A | review package section A, `docs/frame-v1.md` (Redundancy check), `tests/test_address_0093.py`, `nossid_hash.txt`, `analysis/nossid_hash_0093.py` | done |
| B | review package section B | done |
| C | `docs/cpp-port/burst-transceiver-design.md` | written, for Matthias |
| D | review package section D, `cpp/src/exchange/`, `cpp/tests/vectors/exchange.json` | done |
| E | `e_dc_tol0.md` / `.json`, `checker/`, `dc_line_tol0/`, `pi93e_tol0.log` | done (question 1) |
| verification | `verify.md`, `slow_after_box.log`, `loop_rows/`, `a1_asan_worker_v.log`, `pi93v_*` | passed |

Reused: `tnc/callsign.py`, `sounder/frame_v1.py`, `tnc/aggregator.py`, `tnc/radiolink.py` (extended to n stations), `tnc/radio_ack.py` (the reference of D), the vector and constants generators, `tx_burst_hash`, `analysis/demod_port_0075.py`, the 0092 loop-row, Pi-check and `a1_bench` procedures. New: `cpp/src/exchange/`, `tools/gen_cpp_exchange_vectors.py`, `tests/test_address_0093.py`, `tests/test_cpp_exchange_vectors.py`, the design document.
