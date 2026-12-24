<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Design note: the cut between C++ and Python, the receiver's ACK, and the name `BurstTransceiver`

From Matthias, 2026-12-12, for Tobias and the porting agent. Written against the state of task 0090. Comes with
**`porting-guide.md` version 3.5** (section 7, new) and **`cpp-style-guide.md` version 3.7** (sections 7.2 and 7.3).
The first version of this note (same day) covered the receiver's ACK only; this version adds the cut between C++ and
Python and the rename of the `Modem` class and layer to `BurstTransceiver`. The note explains the changes, specifies the
receiver's ACK, and lists every document and code comment that has to follow. Numbers and acceptance criteria stay with
Tobias; section 7 lists the decisions that are his.

## 1. The decisions in short
- **The cut between C++ and Python lies at the exchange** (porting guide 7). Python decides **what** is sent, to whom,
  at which rate, and **when** an exchange may start; the C++ `BurstTransceiver` carries out **one exchange** on the air
  to its end and reports how it went. Boundary rule: inside the radio turn-around of an exchange: C++; between
  exchanges: Python.
- **The cut is reached in steps**, each a decision of Tobias, who also sets their order (section 3.7). **Step 1, the
  receiver's ACK, is decided:** the `BurstTransceiver` decides from the decoded burst, its operating state and a small
  table of the bursts it answered whether to answer, builds the header-only ACK, schedules it on the device sample
  counter, and reports it to Python as an event. Python is not asked per burst (section 4).
- **The protocol does not change.** The `BurstTransceiver` applies the prototype's rule as it is, including the
  ACK-requested flag that sits in codeword 0 of `tnc.pack` (section 4.2).
- **Settings that change at run time** (own callsigns, minimum ACK delay, whether pings are answered, later the
  listen-before-talk parameters) are operating state, set by calls (style guide 7.2), not configuration that recreates
  the module.
- **Time inside the module is the device sample counter** (porting guide 7).
- **The `Modem` class and layer are renamed `BurstTransceiver`** (style guide 7.2, section 9): the modem as a whole is
  the C++ module together with the Python application, so calling the C++ class `Modem` was misleading.

## 2. Why
### 2.1 Why the receiver's ACK first
- **The deadline.** The receiver's ACK is due a turn-around after the end of the data burst: the floor is TA/2 =
  7.1 ms in the protocol profile (`HwProfile.ack_floor`), and the sender's time-out counts from the end of its burst.
  An ACK that ends after the time-out is a lost ACK: the sender repeats, the exchange costs a retry. Task 0086 showed
  the cost: late ACKs gave 3-10 time-outs per transfer and a goodput 3-31 kbit/s below the exchange model (the cause
  then was the 100 ms scan, not Python; the effect of any late ACK is the same).
- **Python cannot promise milliseconds.** The link layer runs on cores 0-1 with normal scheduling, beside the host
  interfaces, the service and the interrupt load, and holds the GIL while it runs. The style guide forbids calls from
  C++ threads into Python (7.2), so every per-burst decision in Python means: worker posts an event, Python wakes and
  polls, Python decides, Python requests a TX build, the TX thread builds. Its tail on the board has never been measured.
- **The measured path is the C++ path.** In the bench (`threading-model.md` 2c, task 0077) the decoding thread posts
  the ACK request straight to the TX build thread. The Pi ACK chain `CHAIN_S` (21.11 ms, task 0080) has no term for a
  Python step. Moving the decision into C++ makes the product match its own numbers.
- **The decision is mechanical.** Every field of the ACK and the decision to send it follow from the decoded burst, a
  few settings and one small table: the bursts answered recently, by source and sequence (section 4.2: a repeat does
  not carry the ACK flag). The rest of the receiver's state (`RxAssembly`: which original codewords a repeat carried,
  what is still missing) is needed for reassembly and delivery, not for the ACK: the bitmap describes the codewords of
  the burst just received, by position.
- **The prototype already expected it.** The docstring of `tnc/radio_ack.py` calls `TxExchange` and `RxAssembly` "the
  pure state machines the native module needs". Step 1 takes the ACK rule of `RxAssembly`; step 2 takes `TxExchange`.

### 2.2 Why the cut lies at the exchange
With only the receiver's ACK in C++, one exchange is split across the boundary: its receiver half in C++, its sender
half in Python. That is a deliberate first step, not a clean cut. The exchange is the unit that has hard timing on both
sides (section 3.4), and it is a unit the prototype already treats as one function: `run_exchange(burst, env)` takes a
burst and returns its outcome. Cut there, the interface speaks in bursts and outcomes (section 3.3), Python never deals
with sample-level timing, and everything above the exchange (what to send, to whom, how fast; what was received and
where it goes) stays in the language where it changes most often and is tested with the emulator.

## 3. The cut between C++ and Python
### 3.1 The boundary rule
Inside the radio turn-around of an exchange (about 14 ms): the `BurstTransceiver` layer. Between exchanges: Python.
Throughput is not the reason: a user stream of a few kB/s through KISS is no load for Python; the reason is reaction
time.

### 3.2 The target split
| Layer | What | Where (target) | Step |
|---|---|---|---|
| Host interfaces | KISS over TCP and pty, SETHARDWARE, the native message interface, the ARDOP host and sessions | Python | - |
| AX.25 handling | parse, next hop, broadcast = UI; AX.25's own acknowledgements stay in the client's stack | Python | - |
| Queues and aggregation | queues per next hop, packing into codewords (`tnc.pack`), burst limits, sequence numbers, the ACK flag of a burst | Python | - |
| Rate control | mode and rate per next hop from the SINR reports, probes on first contact | Python | - |
| Reassembly and delivery | `RxAssembly`, the offset rule, duplicates, frames to the host interfaces | Python | - |
| Exchange, receiver | decide, build and schedule the ACK | `BurstTransceiver` | 1 (decided) |
| Exchange, sender | send, ACK slot and time-out in stream time, retries of the failed codewords, a probe followed by its data burst | `BurstTransceiver` | 2 |
| TX path | TX/RX switching around each burst (`ALLOW_TX` / `ALLOW_RX`), marking of own transmissions | `BurstTransceiver` | 2 |
| Channel access | listen-before-talk right before the transmission (p-persistence and slot time as operating state), a queued next burst | `BurstTransceiver` (decision); Python (parameters) | 3 |
| Gain | the moment a gain change is applied (between bursts) | `BurstTransceiver` (timing); Python (AGC policy) | 4 |
| PHY | frame v1, FEC, interleaver, CRC, scrambler, mapping, burst build, receiver, channel power and preamble sensing | C++ (DSP instances) | exists |
| I/O | I2S stream, rate adapters, slot phase, frame counting | `BurstTransceiver` | with the layer |
| Service | calibration flow, SX1255 control, hardware profile choice, logging | Python; the TX correction is applied in C++ | - |

### 3.3 What crosses the cut (by content; the form is the layer's design)
| Direction | What |
|---|---|
| Python to C++ | bursts to send with what their exchange needs (codewords, mode and rate, destination, sequence number, ACK wanted, retry limit, probe or not); the operating state (callsigns, ACK delay, ping policy, listen-before-talk parameters, hardware profile and the peers' decode models, AGC policy, TX correction) |
| C++ to Python | the outcome of each exchange (acknowledged or given up, codewords confirmed, SINR report, airtime); received bursts (header, codewords with CRC results, SINR, time stamps); the channel state; events (ACK sent, settings applied) and counters |

Until step 2, the sender's exchange is still Python's: the interface then also carries the device-sample time stamps
(end of the own burst, arrival of an ACK) that Python's stream-time time-out needs.

### 3.4 Why each part below the cut is in C++
- **The receiver's ACK:** section 2.1.
- **The sender's retry after an ACK:** ADR 0020 sends it 14 ms after the ACK, without new sensing. The exchange holds the
  channel only because nobody else starts in that gap; a Python delay widens it until another station's
  listen-before-talk sees a free channel and starts: a collision, not only lost goodput. The same holds for a probe
  followed by its data burst (one exchange in ADR 0020).
- **The ACK time-out:** judged in stream time (decided 2026-11-26); measured in C++ it needs no conversion of device
  samples in a late thread.
- **Listen-before-talk right before the transmission:** the time from "channel free" to the first sample on the air is
  the collision window. C++ sees the channel block by block; with the parameters as operating state it transmits at
  the first permitted slot.
- **A queued next burst:** if the `BurstTransceiver` asks Python only when the channel is free, every exchange starts
  with a Python round trip. With one or two jobs queued it starts at once. Trade-off: mode and rate are chosen when the
  job is queued, not when the channel frees; how deep the queue may be is the rate controller's concern (step 3).
- **TX/RX switching:** on the HAT, `ALLOW_TX` / `ALLOW_RX` (GPIO 22 / 23) switch the chip's TX supply
  (`hat-datasheet-notes.md`); the switching must bracket every burst to the sample. Who switches in the final product
  is still open in `hat-with-pa-review.md`; whatever the hardware answer, the TX thread drives it.
- **Marking own transmissions:** the TX thread knows exactly when it transmits; `mdm_rx_note_own_tx` of
  `module-interface.md` becomes internal and leaves the Python interface.
- **The moment of a gain change:** `sx1255-interface.md` puts the AGC loop over SPI in "the adapter or link layer". A
  gain step inside a burst spoils that burst, and only the receiver knows a burst is in progress. The policy (target
  level, step) can stay in Python; the moment of applying it is C++.

### 3.5 What the cut tidies up
- **Time:** Python acts on no sample-level timing; device-sample time stamps reach it for logs and statistics only.
  The stream-time decision lives entirely in C++.
- **The hardware profile:** Python chooses it and pushes it in; the timing fields (TA, latencies, the peers' decode
  models for the time-out) are used in C++. The time-out formula of `tnc/hwprofile.py` moves with step 2.
- **Sequence numbers:** Python assigns one per burst job (the identity of its outcome); C++ reuses it for the repeats.
- **The one remaining leak:** the ACK flag inside `tnc.pack`'s format, which C++ reads (section 4.2). It stays because
  the protocol does not change; it is documented as the single place where C++ reads into Python's format.

### 3.6 What stays in Python for good
The host interfaces, AX.25, aggregation and packing, rate control, reassembly and delivery, the ARDOP sessions,
configuration and profile choice, the calibration flow, logging. None has a millisecond deadline, they change most
often, and the emulator tests them in Python. Moving them would buy nothing a measurement has shown to be needed.

### 3.7 The steps
1. The receiver's ACK (decided; specified in sections 4 to 6).
2. The sender's side of the exchange with a probe followed by its data burst, the TX/RX switching and the marking of
   own transmissions (they all live in the TX thread).
3. Listen-before-talk right before the transmission, and a queued next burst.
4. The timing of gain changes, with the design of the AGC loop.

Steps 2 to 4 each need Tobias's go; he also sets their order relative to the rest of the work (7d). Until a step is
done, its part stays in the Python prototype.

## 4. Step 1, the receiver's ACK: what the `BurstTransceiver` does
The Python code is the specification. References: `tnc/radio_ack.py` (`RxAssembly.ack_wanted`, `RxAssembly.on_attempt`,
`run_exchange`), `tnc/pack.py` (`ACK_FLAG`, `ack_requested`), `sounder/frame_v1.py` (`ack_for`, `ack_bitmap`,
`sinr_code`), `analysis/rx_v1.py` (`ack_for_burst`), `tnc/hwprofile.py` (`ack_floor`), `tnc/limits.py`
(`ACK_DELAY_RANGE_S`), `docs/frame-v1.md` (Header v1, ACK frame), `docs/ardop-profile.md` (LISTEN, ENABLEPINGACK,
section 6), ADR 0020 (no sensing for the ACK).

### 4.1 Inputs
- From the decoded burst: header valid or not; type; source callsign; destination hash; sequence; payload mode id
  (15 = no payload); the CRC result of every codeword; the user bytes of codeword 0 if its CRC was correct; the SINR
  values (payload, pilot, header); the device sample index of the burst end.
- From the operating state (section 5): ACKs enabled; the hashes of the base callsigns of the local calls and the
  primary base callsign; the minimum ACK delay; whether header-only bursts are answered; the active hardware profile's
  TA.
- **The answered table**, owned by the `BurstTransceiver`: the (source callsign, sequence) of the last burst answered
  per source, with the device sample index of its end. Capacity fixed at creation (oldest entry replaced when full); an
  entry is replaced by the next answered burst of the same source and expires after the bound of one exchange (four
  transmissions of the longest burst with their ACK slots; the porting agent derives the value from the hardware
  profile and states it).

### 4.2 Whether to answer
In this order; the first rule that applies decides:
1. ACKs disabled: no ACK.
2. Header not valid, or type is not data (an ACK is never answered): no ACK.
3. **Not addressed to us:** the destination hash is not the hash of the base callsign of a local call: no ACK. A
   broadcast (0xFFFF) is never answered. *(Proposal; decision 7a.)*
4. **Header-only data burst** (mode id 15: a probe of first contact, a re-probe, or an ARDOP PING; the three are the
   same burst on the air): answered if the operating state says header-only bursts are answered. *(Decision 7b.)*
5. **A repeat:** the (source, sequence) is in the answered table: answer. The sender repeats with the same sequence
   number (`tnc/radio_ack.py`), and only bursts that asked for an ACK are repeated.
6. **Codeword 0 decoded:** answer if its ACK flag is set: the first two user bytes, big endian, ANDed with `ACK_FLAG`
   (0x8000), non-zero (`pack.ack_requested`). The constant comes from the generated protocol constants (porting guide
   3), not by hand.
7. **Codeword 0 not decoded:** answer if the burst has more than one codeword (`RxAssembly.ack_wanted`).

Every burst answered under rules 4-7 enters the answered table.

**Why rule 5 is needed.** `tnc.pack` sets the ACK flag only in codeword 0 of the original burst. A repeat that carries
only the failed codewords starts with another codeword, whose flag is 0, so rules 6 and 7 alone would refuse most
repeats. The emulator does not meet this: it applies the flag rule only on the first transmission and answers every
repeat whose header was seen (`run_exchange`), because it knows which transmission it is. A real receiver knows it only
from source and sequence; the answered table is that knowledge, reduced to what the ACK needs. Cases it covers: the
first transmission answered (flag set, or codeword 0 lost in a multi-codeword burst), the ACK lost and the burst
repeated, any later repeat. A first transmission whose header was lost is repeated whole, so codeword 0 and its flag
arrive with the repeat (rule 6). If the porting agent finds an exchange where rules 1-7 and `run_exchange` answer
differently, it reports it.

### 4.3 What the ACK contains
`frame_v1.ack_for` with the values of `rx_v1.ack_for_burst`: type 1; source = the primary base callsign; destination =
hash of the data burst's source; sequence = the data burst's sequence; bitmap = CRC results, bit j = codeword j of
this burst (all zero when the payload was not decoded); SINR report = payload SINR, else the pilot SINR, for a
header-only burst the header SINR, 255 when none is finite; flags 0. The burst is built by the same TX code as every
header-only burst; its samples are bit-identical to the Python reference (the existing TX hash tests extend to it).

### 4.4 When it is sent
- Earliest start: burst end + max(TA/2, minimum ACK delay), in device samples (`HwProfile.ack_delay_extra_s`). The ACK
  goes out **as soon as the decision is ready** and that time has passed (the owner's rule of 2026-11-15).
- The ACK does no listen-before-talk (ADR 0020: it belongs to the exchange the sender won).
- No upper cut-off: as in the prototype, a late ACK is still sent; the `BurstTransceiver` counts ACKs that start later
  than a stated bound after the burst end (the bound is Tobias's number, 7c) so that late ACKs are visible.
- *Proposal for the design of the layer:* an ACK has priority over a data burst of ours that has not started; a data
  burst already on the air is not cut, the ACK is then dropped and counted.

### 4.5 Threads
- Who decides: the thread that has the burst's final result. Header-only bursts and bursts decoded whole by the probe
  instance are final on the RX thread (core 3); bursts with a payload are final on the decode worker (core 2)
  (`threading-model.md` 2c).
- The decision is a plain function of the burst result, the answered table and a settings snapshot (no thread
  dependency, unit-testable, style guide 7.1); the thread posts an ACK request to the TX build thread through a bounded
  queue; the TX thread builds the ACK and places it in the TX ring at its device sample index. The request queue
  follows the rules of style guide 7.2 (bounded, a full queue is counted and reported). The answered table is written
  by the deciding threads only; its design (one table per deciding thread, or one owner) is part of the layer's design.
- The ACK path keeps its priority under overload (`threading-model.md` 5).

### 4.6 Step mode
The same decision function runs in the threadless step mode; the ACK appears in the TX output at its sample index. The
two-modem IQ loop can then check the C++ decision and the ACK samples end to end. The verification of a chain change
includes the worker path (`reply-20261212.md` point 4); the same holds for this decision, which runs on both threads.

### 4.7 What Python sees
- An event per ACK sent: burst id, sequence, destination hash, bitmap, SINR code, device sample index of the data
  burst's end and of the ACK's start.
- Counters: ACKs sent, not wanted (flag), not addressed to us, header-only not answered, late (4.4), dropped (4.4),
  request queue full.
- The codewords of every burst reach Python as before (`RxAssembly` keeps reassembly and delivery). The
  `decode_ready` event of `module-interface.md` 3.0 becomes information only; the per-peer decode model of
  `tnc/hwprofile.py` stays (the sender's time-out uses it until step 2).

## 5. Operating state for the ACK
| Setting | Python source today | Range |
|---|---|---|
| ACKs enabled | (implicit: always) | on / off |
| Local calls | `RadioLink.set_local_calls`, ARDOP MYCALL / MYAUX, native key 7 | 1 primary + up to 10 aux; the module receives base-callsign hashes and the primary base callsign |
| Minimum ACK delay | `set_min_ack_delay`, SETHARDWARE 0x0B, native key 5 | 0 .. 500 ms (`ACK_DELAY_RANGE_S`), converted to device samples |
| Header-only bursts answered | ARDOP LISTEN, ENABLEPINGACK and the ARDOP state (decision 7b) | on / off |
| TA of the active hardware profile | native key 9 / profile switch | as `HwProfile` checks it |

- Python sets them through methods of the `BurstTransceiver`'s Python type; the binding checks every value first
  (style guide 7.3).
- The `BurstTransceiver` publishes a new snapshot without a lock in the real-time threads; the deciding thread takes
  the newest snapshot when it starts on a burst, so one burst is judged under one set. A change applies from the next
  burst; an event reports the device sample index from which it applies.
- Recreating the `BurstTransceiver` for such a change is not acceptable: it stops the threads and the I2S stream
  (warm-up, slot-phase check, lost reception). Style guide 7.2 and 7.3 draw the line between configuration and
  operating state.

## 6. Python side
- The link layer no longer decides or sends the receiver's ACK on the board; it receives the ACK events.
- `run_exchange` and the emulator stay the reference for the rule; the emulator keeps deciding in Python. Two tests:
  the C++ decision function against `RxAssembly.ack_wanted` plus rules 1-5 on generated single bursts (all branches,
  both answers); and whole exchanges (first transmission, header or ACK lost, repeats of subsets, retries to the limit,
  interleaved sources) where the C++ answers must equal the answers of `run_exchange`.
- The sender's side is unchanged until step 2: `TxExchange`, the time-out from the decode model, the retries.

## 7. Decisions for Tobias
- **7a. Addressing (rule 3).** The prototype never had to define it: the emulator has exactly one peer
  (`radiolink.py`, `peer = next(...)`), and `_is_ours` counts a broadcast as ours. With `ack_policy = "all"` a broadcast
  burst carries the ACK flag (`aggregator._wants_ack` tests "all" before broadcast), so every station that hears it would
  answer at the same time. Proposal: answer only bursts whose destination is the hash of the base callsign of a local
  call; never answer a broadcast. This is receiver behaviour, not a frame change; the frame stays as it is.
- **7b. Header-only bursts (rule 4).** A rate-start probe, a re-probe of a running link and an ARDOP PING are the same
  burst on the air (type 0, mode id 15). In the emulator only a PING is subject to the ping policy, because the emulator
  knows the burst's purpose; a real receiver does not. ENABLEPINGACK applies only in state DISC (`ardop-profile.md`).
  Proposal: header-only bursts are answered unless the ARDOP profile is active, in state DISC, and LISTEN or
  ENABLEPINGACK is false; Python updates the setting when the ARDOP state or these two values change. Consequence: a
  station that refuses pings also does not answer a first-contact probe while disconnected.
- **7c. The bound for "late" ACKs** (4.4), a number for the counter only.
- **7d. Steps 2 to 4 of the cut** (section 3.7): whether and when, and their order relative to V3b, the trigger research
  and the build of the `BurstTransceiver` layer itself.

## 8. Not decided here
- **The form of the interface:** functions, types, call order, queues and the split into subsystem classes are the
  design of the `BurstTransceiver` layer (style guide 7.2 and 7.3, porting guide 7). This note fixes what crosses the
  cut by content (section 3.3), not how.
- The depth of the queued next burst (step 3) and the AGC policy (step 4).

## 9. The rename to `BurstTransceiver`
### 9.1 Why
The modem is implemented in two languages: the C++ module and the Python application. A C++ class called `Modem`
claimed the whole. The name was also the fourth "modem" in the repository: the Python package `modem/`
(`modem/fec.py`, `modem/olla.py`), the C++ namespace `modem`, and `ModemLink`, the Python interface the TNC server sees
(which includes the emulator). `BurstTransceiver` says what the part does: it transmits and receives bursts and
carries out their exchanges. Names considered and not taken: `AirInterface` (task texts use "air interface" for the
protocol, "Do not: change the air interface"), `Baseband` (in this repository "baseband" is the signal domain,
"complex baseband"), `Radio` (the Python link layer's `RadioLink`, "radio ACK"), `Phy` (too narrow from step 2),
`Station` (the emulator's stations), `BurstEngine` and `BurstProcessor` (style; "processing" is the DSP layer's word).

### 9.2 The naming rule (style guide 7.2)
"Transceiver" alone always means the RF hardware: the SX1255, a radio (the owner's 2 m transceiver), the simulated
front end of the IQ loop ("simulated transceiver"). The class is always called `BurstTransceiver`, never shortened.
"The `BurstTransceiver` layer" is the class with its subsystem classes.

### 9.3 What keeps its name
- The C++ namespace `modem`: it names the module as a whole.
- The Python package `modem/` and `ModemLink` (`tnc/links.py`).
- The tool `modem_server` and `docs/cpp-port/modem-server-protocol.md` (tool code, deleted when the
  `BurstTransceiver` layer replaces it).
- "Modem" for the device as a whole: the native protocol's "Modem to client", the TNC server's docstring, the index
  heading "Modem / sounder", "modem model" in the frame v2 candidates.

### 9.4 Every occurrence (grep of 2026-12-12)
Command: `grep -rnw Modem --include=*.md --include=*.py --include=*.h --include=*.cpp .` (149 lines, of which 43 in the
three documents changed with this note). No lowercase "modem layer" exists.

**A. To change** (living documents and code comments; the porting agent):

| File | Lines | Change |
|---|---|---|
| `docs/cpp-port/porting-guide.md`, `docs/cpp-port/cpp-style-guide.md`, this note | - | done (3.5, 3.7, this version); the change-log rows of earlier versions keep the old name |
| `docs/cpp-port/threading-model.md` | 10, 84, 88 | "`Modem` layer" -> "`BurstTransceiver` layer" (content changes: section 10) |
| `docs/cpp-port/modem-server-protocol.md` | 9, 10 | "no `Modem` layer", "the later `Modem` layer replaces the server" -> `BurstTransceiver`; the file name stays |
| `docs/hardware/sx1255-tx-calibration.md` | 4, 12, 39, 58 | "the `Modem` layer" -> "the `BurstTransceiver` layer" |
| `docs/cpp-port/testing-framework-reference-impl/README.md` | 125 | "inside a running `Modem`" -> `BurstTransceiver` |
| `docs/cpp-port/testing-framework-reference-impl/test_framework.cpp` | 73 | comment "Modem test" -> "`BurstTransceiver` test" |
| `cpp/test_framework/test_framework.cpp` | 73 | the same comment |
| `cpp/src/tx/burst.cpp` | 139 | "requirement on the Modem and the binding" -> "on the `BurstTransceiver` and the binding" |
| `cpp/src/rx/fused_filter.cpp` | 71 | "requirement on the Modem" -> "on the `BurstTransceiver`" |
| `cpp/src/rx/blanker.cpp` | 313, 320, 337, 341 | the same |
| `cpp/src/dsp/rate_adapter.cpp` | 123 | the same |
| `cpp/tools/rx_chain.h` | 4, 53 | "the later Modem layer", "a Modem setting" -> `BurstTransceiver` |
| `cpp/tools/modem_server.h` | 4 | "the Modem layer and its Python binding replace it later" -> `BurstTransceiver` |
| `ROADMAP.md` | 414 | the current "Next after 0090" line; the earlier "Next after" lines are history |
| `docs/cpp-port/decision-sheet-20261104.md` | new entry | records the rename (with the answers to section 7); the entries at lines 209 and 214 stay as written |

**B. Records, left as they are** (they cite the name valid at the time): the tasks 0081, 0082, 0083, 0085, 0086, 0087,
0088, 0089, 0090; the review packages 0085, 0086, 0087, 0088, 0090; `reply-20261126.md`, `reply-20261205b.md`,
`for-matthias-20261205.md`; the existing entries of the decision sheet (lines 207-273); `ROADMAP.md` lines 329, 340,
375, 386, 399; `style-guide-draft-20261018.md` (15 lines).

**C. Not the class, left as they are:** `tnc/server.py` 10 ("Modem -> clients"); `docs/native-protocol.md` 53, 100 and
`docs/native-interface.md` 24 ("Modem to client"); `docs/product-kiss-tnc.md` 12 ("Modem research"); `docs/INDEX.md`
11 and `tools/make_index.py` 22 ("Modem / sounder"); `docs/frame-v2-candidates.md` 19 ("Modem model");

## 10. Documents to bring in line (content; for the porting agent)
Each change marks superseded text rather than deleting it where the document is a record (decision sheet, ADRs,
review packages). The rename of section 9.4 A is done in the same pass.

| Document | Change |
|---|---|
| `docs/cpp-port/threading-model.md` §2 | Row "link layer": "ACK decision and timer" becomes "the sender's ACK time-out (until step 2)"; the receiver's ACK in the `BurstTransceiver` (RX thread or decode worker -> TX build thread); rules line: the ACK request queue. A short paragraph on the cut (porting guide 7) marking which rows move in which step (sender's exchange, TX/RX switching and own-transmission marking: step 2; listen-before-talk: step 3; the moment of gain changes, now under "service": step 4) |
| `threading-model.md` §2c "ACK build" | From bench behaviour to the product path: the decision function, the answered table, the settings snapshot, the request queue; the bench's own data bursts unchanged |
| `threading-model.md` §3 | "the ACK is a TX waveform scheduled at `t_end + 14 ms`" becomes the floor rule of 4.4; `mdm_rx_note_own_tx` in device samples, internal from step 2 |
| `docs/cpp-port/module-interface.md` | Mark §3.0 rule 4 (push / process on the RX thread) and Q4 as superseded by the decode worker and the `BurstTransceiver` layer; `decode_ready` informational; the ACK event and the operating-state setters added as draft; time stamps (`t0_s`, `t_start_s`, `t_end_s`) as 64-bit device sample indices; `mdm_rx_note_own_tx` internal from step 2; `mdm_status` marked as pre-version-3 (the layer uses `ErrorOr`); a note at the top that the interface's form is redesigned with the layer and its content follows porting guide 7 |
| `docs/cpp-port/decision-sheet-20261104.md` | A new section recording the cut, step 1, the rename and the answers to 7a-7d; Q4 row marked superseded |
| `docs/tnc-design.md` §1, §6, §6a | The architecture sketch: the cut at the exchange (step 1 done, steps 2-4 planned); requirement 2 (a push callback) contradicts style guide 7.2: events are polled; requirement 3 (events and timers from the burst end) in device samples |
| `docs/product-kiss-tnc.md` | "Everything around the modem can stay in Python" gets the exception of porting guide 7 |
| `docs/decisions/0017-cpp-implementation-language-and-rules.md` | An update line: control logic in Python except the work inside an exchange's turn-around (porting guide 7) |
| `docs/hardware/sx1255-interface.md` §6 | "RX headroom": the AGC policy in Python, the moment of a gain change in the `BurstTransceiver` (step 4) |
| `docs/hardware/hat-with-pa-review.md` (open question "who switches the PA / the TX path") | A line: whatever the hardware answer, the switching is driven by the `BurstTransceiver`'s TX thread (step 2) |
| `tnc/radio_ack.py` docstring | `RxAssembly.ack_wanted` is the specification of the receiver's ACK rule (step 1); `TxExchange` is the specification of step 2 |
| Code comments citing the porting guide by section | Sections 7, 8, 9 became 8, 9, 10: "porting guide 8" -> 9 in `cpp/build.py` 28, `cpp/tools/i2s_file.h` 31, `tools/gen_cpp_tx_vectors.py` 4, `tools/gen_cpp_rx_vectors.py` 3, `tools/gen_cpp_tx_shape_vectors.py` 4, `tools/gen_cpp_viterbi_vectors.py` 3, `tools/gen_cpp_fec_vectors.py` 4; "porting guide 7.4" in `cpp/src/rx/search.test.cpp` 78 -> "porting guide 8, item 5" (hardening) |
| `docs/cpp-port/README.md`, `docs/INDEX.md` | This note listed |
| `cpp/PORTING_NOTES.md` | A log entry with a link to this note |

Unchanged: ADR 0020 (the ACK still does no sensing), the frame definition, `performance-budget.md` (the measured ACK path
is the product path again).
