# Task 0094 E.2: SSID sweep (2026-12-16)

Pattern (case-insensitive): `ssid|base callsign|base call|byte 19|flags|kind 3|kind-3|hop_key|reserved` over docs/, README.md, tnc/, apps/, ROADMAP.md, tasks/ (records), ADRs. Excluded: vendor manuals, INDEX.md, the guides, the reference-impl folder, the design-study PDF, and docs/public/callsign-encoding.md (rewritten as v1.1 in E.1).

Counts: consistent 250, unrelated 142, changed 16, record kept 138, total 546. `changed` rows are the hits whose line was edited in this task (plus the ADR status lines, listed below the table; a record row inside a file I edited is still record kept).

Method: `changed` = lines edited here (marker text). `record kept` = tasks, review packages, replies, decision sheets, design notes, dated ADR bodies. `unrelated` = the line has none of ssid / base call / byte 19 / kind 3 / hop_key (OS flags, other `flags` fields, `reserved` elsewhere). `consistent` = states the new rule, is a dated / struck-through / 'superseded' paragraph that already carries its note, or is code (`tnc/`, `apps/`) and generic doc text: these rows were checked with targeted stale-phrase greps (`not carried`, `not on the air`, `hash of the base`, `base callsign`, `kind 3`, `flags byte`), not read one by one; hits in `docs/native-interface.md`, `docs/native-protocol.md`, `docs/frame-v1.md`, `docs/tnc-design.md`, `docs/cpp-handoff.md` sections 8 etc. carry their 'superseded by task 0093' marks.

## Changes outside the table rows
- ADR 0027: status line 'Superseded in part (2026-12-16)' (SSID rule) added at the top; ADR 0015: the same for the destination hash and flags byte; ADR 0008: note of 2026-12-15 already present and correct (the SSID is not part of the identification), no change.
- `docs/frame-v2-candidates.md` A1, model announcement and Decision line; `docs/protocol-change-checklist.md` question 6; `docs/protocol-audit-0072.md` A1 and A7: owner's rule 'no provisions for future versions' added; no reserved field.
- `docs/protocol-audit-0072.md` A7 and `docs/priorities.md` line 142 (leftovers from part D): updated / marked.
- Real stale rules found and fixed: `docs/ardop-profile.md` (PING target SSID 'not carried', PENDING 'base callsigns', difference (2)), `apps/filexfer/README.md` (replies matched on base callsign), `docs/tnc-design.md` (aggregator 'hash of the base callsign', frame v2 'flags byte is reserved'), `docs/cpp-handoff.md` ('source base'), `docs/native-interface.md` item 33 note, `docs/native-client-guide.md` ('kept for old programs').
- NOT changed (not mine to edit): `docs/cpp-port/design-note-receiver-ack-20261212.md` still says the receiver compares the hash of the 'base callsign' and sends the ACK from the primary base callsign (lines 149-162, 186, 230, 256): contradicts task 0093; `docs/cpp-port/modem-server-protocol.md` lines 29-30 keep `reserved (0)` bytes in TX_BURST / RX layouts (contradicts the 2026-12-16 rule if it is meant to bind interface layouts; the interface is a C++ process layout, left for the lead / Matthias).

## Unrelated hits by file
- ROADMAP.md: 1
- apps/filexfer/README.md: 2
- apps/filexfer/engine.py: 20
- apps/filexfer/protocol.py: 22
- apps/filexfer/store.py: 2
- docs/ardop-profile.md: 1
- docs/cpp-handoff.md: 3
- docs/cpp-port/modem-server-protocol.md: 1
- docs/cpp-port/module-interface.md: 3
- docs/cpp-port/performance-budget.md: 1
- docs/design-study/packet_modem_design_study.typ: 1
- docs/field-day-plan.md: 3
- docs/frame-v1-freeze-checklist.md: 1
- docs/frame-v1.md: 4
- docs/frame-v2-candidates.md: 2
- docs/hardware/h3-manual-notes.md: 1
- docs/hardware/host-candidates.md: 1
- docs/hardware/i2s-file-format.md: 1
- docs/hardware/pi-i2s-notes.md: 3
- docs/hardware/sx1255-loopback-notes.md: 1
- docs/licensing.md: 1
- docs/native-client-guide.md: 3
- docs/native-interface.md: 1
- docs/native-protocol.md: 4
- docs/onair-rtlsdr-plan.md: 2
- docs/onair-test-procedure.md: 2
- docs/priorities.md: 2
- docs/protocol-audit-0072.md: 9
- docs/protocol-inventory.json: 10
- docs/test-plan.md: 9
- docs/tnc-design.md: 3
- tnc/aggregator.py: 1
- tnc/ax25.py: 3
- tnc/native_wire.py: 3
- tnc/pack.py: 1
- tnc/pcap.py: 3
- tnc/radio_ack.py: 3
- tnc/radiolink.py: 3
- tnc/session_wire.py: 2
- tnc/synth.py: 3

## Rows (changed, record kept, consistent)
| file | line | ruling | text |
|---|---|---|---|
| ROADMAP.md | 136 | consistent | - [x] Task 0051 item 2, 2026-11-03 (simulation only): SSIDs: item kind 3 (`src_ssid`, `dst_ssid` bytes, only w |
| ROADMAP.md | 140 | consistent | - [x] Task 0049 ARDOP-style host profile with session layer, 2026-11-03 (simulation): implemented from the pub |
| ROADMAP.md | 142 | consistent | - [x] Task 0051 defaults of 2026-11-03, SSID support, exchange convention, field-day additions (planning updat |
| ROADMAP.md | 437 | consistent | - Owner: update 80 accepted; `RX_DC_FIT_TOL` 0; ARDOP 7a-7d agreed; **the SSID is part of the on-air address ( |
| ROADMAP.md | 438 | consistent | - [x] Task 0093: A the address with the SSID (Python specification, then `cpp/src/frame/`, three-station test) |
| ROADMAP.md | 439 | consistent | - Result 0093 A (the SSID in the address): destination hash over the canonical full call, sender's SSID code i |
| ROADMAP.md | 444 | consistent | - Owner: update 81 accepted; ACK margin 12.5 ms after a full-table run; per-burst late-ACK bound; public spec  |
| ROADMAP.md | 445 | consistent | - [ ] Task 0094: A the product profile (image, documents, guide `docs/hardware/hw-profiles.md`, test, publishe |
| apps/filexfer/README.md | 30 | consistent | 5. **Receiver rules:** offers need the user's accept (terminal prompt or web page) unless the sender is in `-- |
| apps/filexfer/README.md | 147 | changed | Details of the native side: control messages (OFFER, ACCEPT, REPORT, ABORT, POLL) are reliable and priority 1  |
| apps/filexfer/__main__.py | 24 | consistent | p.add_argument("--call", required=False, help="own callsign with SSID, for example OE3TEC or OE3TEC-1") |
| apps/filexfer/engine.py | 45 | consistent | auto_accept: frozenset = frozenset()   # callsigns (with or without SSID) whose offers are accepted without as |
| apps/filexfer/native.py | 99 | consistent | return j if j and cs.address(j.dest) == cs.address(src) and j.active else None       # the SSID is part of the |
| apps/filexfer/station.py | 269 | consistent | return self.c.fill_plan(dest, overhead, ssid="-" in dest, unknown=unknown) |
| docs/ardop-profile.md | 28 | consistent | / ARQCALL `<target> <count 2-15>` / caller side of the session (section 4): `NEWSTATE ISS`, CONNECT_REQ item t |
| docs/ardop-profile.md | 51 | consistent | / MYAUX `<call1,call2,...>` / up to 10 auxiliary callsigns (commas or blanks), each with an optional SSID; may |
| docs/ardop-profile.md | 53 | changed | / PING `<target> <count 2-15>` / the header-only probe (section 6): up to `count` transmissions, answered by t |
| docs/ardop-profile.md | 72 | changed | / `PENDING` / a CONNECT_REQ or a PING addressed to one of our local calls (full call, SSID included) was heard |
| docs/ardop-profile.md | 73 | consistent | / `CANCELPENDING` / that request is not for us after all (an SSID we do not have), we are not listening, in FE |
| docs/ardop-profile.md | 74 | consistent | / `TARGET <call>` / which of our calls was called (called side) / which call we dialled (caller), with SSID; a |
| docs/ardop-profile.md | 75 | consistent | / `CONNECTED <remote call> <bw>` / the session is up; the remote call with its SSID; bw = the numeric part of  |
| docs/ardop-profile.md | 85 | consistent | * **Connect.** CONNECT_REQ (kind 2, 2 bytes: type, session id; task 0094: the SSIDs are the burst's address, n |
| docs/ardop-profile.md | 102 | consistent | * **Cannot fill / differences:** (1) the quality as a constellation measure (above); (2) the **SSID of a PING  |
| docs/ardop-profile.md | 164 | consistent | 1. `d:` count includes the 3 tag bytes (confirmed by Pat, 8.1 a). 2. The `C:` prefix is optional on input; rep |
| docs/beacon.md | 15 | consistent | * **Text:** `--beacon-text` (default: the base callsign without SSID, e.g. `OE3TEC`); allowed characters A-Z,  |
| docs/cpp-handoff.md | 13 | consistent | / TNC pack format (kind marker) / `tnc/pack.py`, `sim/vectors/pack/vectors.json`, section "Pack format" below  |
| docs/cpp-handoff.md | 273 | consistent | / 3 / **retired (task 0093 A, 2026-12-15), reserved, never reused; treated as 4-7.** Old meaning, kept for the |
| docs/cpp-handoff.md | 275 | consistent | * **SSID code (`tnc/callsign.py`; since task 0093 A in frame v1 header byte 19 for the sender and inside the d |
| docs/cpp-handoff.md | 284 | consistent | / 1 / CONNECT_REQ / none (the SSIDs are the burst's address: source = frame v1 source + byte 19, destination = |
| docs/cpp-handoff.md | 290 | changed | A receiver that does not implement the profile drops kind-2 items (reserved-kind rule): nothing else in the pa |
| docs/cpp-port/README.md | 30 | consistent | / `review-package-0093.md` / Task 0093 review package for Matthias: the address with the SSID in `frame/`, the |
| docs/cpp-port/board-spike-20261108.md | 101 | record kept | ## 3. Flags and FFT library |
| docs/cpp-port/board-spike-20261108.md | 292 | record kept | - the build flags (`-mfpu=neon-vfpv4` or `-mavx2`) selected by the target. |
| docs/cpp-port/burst-transceiver-design.md | 162 | consistent | / `set_local_calls(primary, aux=[])` / 1 primary + up to 10 aux, canonical full callsigns with SSID (R8, task  |
| docs/cpp-port/burst-transceiver-design.md | 339 | consistent | / R8 / Address with the SSID: destination hash on the full call; local calls as full-call hashes; ACK to the f |
| docs/cpp-port/burst-transceiver-design.md | 376 | consistent | 9. **Hashing the callsigns.** Task 0093 (A.7, D.1) decided that the canonical address (base plus `-SSID`) is f |
| docs/cpp-port/burst-transceiver-design.md | 377 | consistent | Python and C++ receives full-call hashes and SSID codes, as the note's section 5 says; a later change of what  |
| docs/cpp-port/burst-transceiver-design.md | 380 | consistent | is formed in C++ from the received source field and byte 19 with the generated CRC, and a shared test vector s |
| docs/cpp-port/burst-transceiver-requirements.md | 20 | consistent | 8. **Address (planning update 81).** The on-air address is the canonical full callsign including the SSID: the |
| docs/cpp-port/decision-sheet-20261104.md | 144 | record kept | * **Frame v1 flags byte stays** (one byte, reserved, frame v1 frozen; +0.21 / +0.49 kbit/s at 7936 B if it wer |
| docs/cpp-port/decision-sheet-20261104.md | 302 | record kept | * **The address includes the SSID (owner: an oversight of planning update 42 / task 0051).** The SSID is part  |
| docs/cpp-port/decision-sheet-20261104.md | 310 | record kept | * **Public spec `callsign-encoding` becomes v1.1** (byte 19 = SSID code, hash over the full call); **every spe |
| docs/cpp-port/decision-sheet-20261104.md | 311 | record kept | * **CONNECT_REQ without `src_ssid` / `dst_ssid`** (they repeat the burst's address; -2 bytes per connect reque |
| docs/cpp-port/decision-sheet-20261104.md | 312 | record kept | * **No provisions for future versions (owner):** nothing is released, no backward compatibility, no reserved b |
| docs/cpp-port/design-note-receiver-ack-20261212.md | 149 | record kept | - From the operating state (section 5): ACKs enabled; the hashes of the base callsigns of the local calls and  |
| docs/cpp-port/design-note-receiver-ack-20261212.md | 150 | record kept | primary base callsign; the minimum ACK delay; whether header-only bursts are answered; the active hardware pro |
| docs/cpp-port/design-note-receiver-ack-20261212.md | 162 | record kept | 3. **Not addressed to us:** the destination hash is not the hash of the base callsign of a local call: no ACK. |
| docs/cpp-port/design-note-receiver-ack-20261212.md | 186 | record kept | `frame_v1.ack_for` with the values of `rx_v1.ack_for_burst`: type 1; source = the primary base callsign; desti |
| docs/cpp-port/design-note-receiver-ack-20261212.md | 189 | record kept | header-only burst the header SINR, 255 when none is finite; flags 0. The burst is built by the same TX code as |
| docs/cpp-port/design-note-receiver-ack-20261212.md | 230 | record kept | / Local calls / `RadioLink.set_local_calls`, ARDOP MYCALL / MYAUX, native key 7 / 1 primary + up to 10 aux; th |
| docs/cpp-port/design-note-receiver-ack-20261212.md | 256 | record kept | answer at the same time. Proposal: answer only bursts whose destination is the hash of the base callsign of a  |
| docs/cpp-port/for-matthias-20261115.md | 33 | record kept | * Flags: `-fcx-limited-range` (+47 % on complex multiply), not `-ffast-math` (it would remove the NaN / Inf ha |
| docs/cpp-port/modem-server-protocol.md | 29 | consistent | **TX_BURST request** (28 bytes + user bytes): `u8 type, has_payload, mode, rate, sinr, src_ssid (frame v1 byte |
| docs/cpp-port/modem-server-protocol.md | 40 | consistent | 11 PAYLOAD_POSITIONS_OUTSIDE; one value per cause since task 0089 A.3, the former 7 HEADER_NOT_DECODABLE and 8 |
| docs/cpp-port/precision-study-20261029.md | 108 | record kept | * Bit identity is counted on the cells at threshold and +1 dB: 33 x 2 x 400 = 26 400 bursts (the task asked fo |
| docs/cpp-port/reply-20261126.md | 23 | record kept | / 5 / float32, double only in the deciding reductions, no `-ffast-math`, FMA contraction / **Accepted.** Flags |
| docs/cpp-port/reply-20261126.md | 39 | record kept | / 0072 5a-5c / `uint8_t` flags in the ACK bitmap helpers / Fine / |
| docs/cpp-port/reply-20261126.md | 64 | record kept | / 0074 PFFFT / Its own allocation inside `create`, its `assert`s on, the aligned staging copy: accepted (style |
| docs/cpp-port/reply-20261126.md | 89 | record kept | 2. **PFFFT as our own code later** (a deliberate fork out of `third_party/`, brought up to our strict flags):  |
| docs/cpp-port/review-2-20261102.md | 19 | record kept | 6. **Warnings against third-party code.** `-Wpedantic -Wshadow -Werror` fails on Eigen, PFFFT and `Python.h`.  |
| docs/cpp-port/review-2-20261102.md | 27 | record kept | - **NEON flags:** unchanged position (open until the spike). |
| docs/cpp-port/review-2-reply-20261103.md | 50 | record kept | 6. **Warnings against third-party code.** Adopted: our code always builds with the strict flags; third-party c |
| docs/cpp-port/review-2-reply-20261103.md | 51 | record kept | compiled with the strictest flags it reasonably allows, and its headers (and `Python.h`) are included as syste |
| docs/cpp-port/review-2-reply-20261103.md | 65 | record kept | - **`-fcx-limited-range` and NEON flags:** flags that relax floating-point semantics are decided per measureme |
| docs/cpp-port/review-package-0072.md | 22 | record kept | / `src/frame/header.h/.cpp` / 84 + 172 / `Header`, pack / unpack, `callsign_hash`, `sinr_code`, `sinr_from_cod |
| docs/cpp-port/review-package-0072.md | 50 | record kept | 4. Small stack arrays: 22-byte header, 176-bit header info, 32-byte callsign text, 20 flags (guide 3.4 "no lar |
| docs/cpp-port/review-package-0072.md | 57 | record kept | 2. **Field types are exact widths** (`uint8_t type`, `uint16_t seq`, ...). Python raises `struct.error` for va |
| docs/cpp-port/review-package-0072.md | 73 | record kept | * **Generated vectors `tests/vectors/tx_frame.json`** (142 kB, `python3 tools/gen_cpp_tx_vectors.py --check` c |
| docs/cpp-port/review-package-0072.md | 80 | record kept | 4. The ACK bitmap helpers take `uint8_t` flags (0 / 1); acceptable instead of a bool array (no `std::vector<bo |
| docs/cpp-port/review-package-0073.md | 10 | record kept | / `uint8_t` flags in the ACK bitmap helpers / fine / |
| docs/cpp-port/review-package-0073.md | 14 | record kept | **Verdict: every stage can be ported as specified; there is no stop point for the owner.** Risks and the point |
| docs/cpp-port/review-package-0073.md | 32 | record kept | / 11 / fine timing and CFO / SY `refine` :129 (+ `matched_filter` :30, `derotate` :36) / `y`, candidate `(n0,  |
| docs/cpp-port/review-package-0073.md | 57 | record kept | ### Flags: nothing blocks the port, these points need a decision or a defined behaviour |
| docs/cpp-port/review-package-0081.md | 21 | record kept | 3. **Test code = `*.test.cpp`, `cpp/tests/`, `cpp/test_framework/`:** compiled without `-fno-exceptions` **and |
| docs/cpp-port/review-package-0081.md | 29 | record kept | **Codes** (`tools/cpp_error_codes.py` -> `cpp/generated/error_codes.{h,cpp,json}` by `gen_cpp_constants.py`; d |
| docs/cpp-port/review-package-0086.md | 111 | record kept | random), every mode 0..15 x rate 0..3, flags 0x00 / 0xFF, every version and type, random bits 6-7 of the mode  |
| docs/cpp-port/review-package-0086.md | 121 | record kept | with exactly the sent codeword flags and user bytes and a finite SINR. |
| docs/cpp-port/review-package-0089.md | 78 | record kept | numbers (the status byte), names and success flags, plus the abort of `status_name` for a value outside the en |
| docs/cpp-port/review-package-0089.md | 152 | record kept | 1. compile H alone (`-fsyntax-only`, the strict flags, three configurations: vext, scalar, vext + `MODULE_DEBU |
| docs/cpp-port/review-package-0093.md | 7 | record kept | ## A. The SSID in the address (frame v1 header byte 19) |
| docs/cpp-port/review-package-0093.md | 9 | record kept | Owner, 2026-12-15: the SSID is part of the address, every SSID is an individual station. The destination hash  |
| docs/cpp-port/review-package-0093.md | 10 | record kept | call; the sender's SSID code travels in frame v1 header byte 19 (the former reserved `flags` byte); item kind  |
| docs/cpp-port/review-package-0093.md | 11 | record kept | Specification: `docs/frame-v1.md` (table, section "The address with the SSID" with the **Redundancy check**).  |
| docs/cpp-port/review-package-0093.md | 15 | record kept | `tools/gen_cpp_constants.py`. New: `SsidStatus` and `header_ssid_status` in `frame/header.*`, one test in `fra |
| docs/cpp-port/review-package-0093.md | 20 | record kept | / `src/frame/header.h/.cpp` / `Header::flags` -> `Header::src_ssid` (same byte 19, same width); `header_pack`  |
| docs/cpp-port/review-package-0093.md | 21 | record kept | / `src/forward.h` / `enum class SsidStatus : uint8_t;` (alphabetical, after `Span`) / |
| docs/cpp-port/review-package-0093.md | 22 | record kept | / `src/frame/header.test.cpp` / `src_ssid` default 0; new test "byte 19 is the sender's SSID code": 41 packs a |
| docs/cpp-port/review-package-0093.md | 23 | record kept | / `src/frame/header_block.test.cpp`, `src/rx/header_sweep.test.cpp`, `tests/*vectors*.cpp`, `tests/tx_stages.t |
| docs/cpp-port/review-package-0093.md | 25 | record kept | / `generated/modem_constants.h/.json` / new `MAX_SSID_CODE` (41), and `OFFSET_BYTES` (2) and `ACK_FLAG` (0x800 |
| docs/cpp-port/review-package-0093.md | 26 | record kept | / `tests/vectors/tx_frame.json` / regenerated: the cases that had `flags` 1 / 255 / random now have `src_ssid` |
| docs/cpp-port/review-package-0093.md | 29 | record kept | 1. **The code range as a status, not an error, on receive.** Byte 19 is air data (style rule: never an abort f |
| docs/cpp-port/review-package-0093.md | 32 | record kept | 4. **No `bits 6-7` field.** The two upper bits of byte 19 are part of the code (a value above 41 is OUT_OF_RAN |
| docs/cpp-port/review-package-0093.md | 36 | record kept | - ASan + UBSan (`cpp/build.py test`, MODULE_SIMD vext): `modem_tests` 342 passed, 0 failed, 2 skipped (2,508,0 |
| docs/cpp-port/review-package-0093.md | 38 | record kept | - **The 597 TX burst hashes (`tx_burst_hash`) are identical** to the base `f22de76` (sha256 of the list `68a32 |
| docs/cpp-port/review-package-0093.md | 86 | record kept | 2. **Header field `flags` (byte 19) -> `src_ssid`** in `cpp/src/frame/header.*`: section A of this task (the a |
| docs/cpp-port/review-package-0093.md | 92 | record kept | - `docs/tnc-design.md` section 6 requirement 5 and section 11 item 3 (and `docs/native-interface.md` / `docs/n |
| docs/cpp-port/review-package-0093.md | 101 | record kept | `header_ssid_status` of part A), `frame/payload.h` (`codeword_count`, `codeword_size`), `tx/burst.h` (`BurstBu |
| docs/cpp-port/review-package-0093.md | 112 | record kept | / `src/exchange/settings.h/.cpp` / `struct LocalCall { address_hash, base[8], ssid_code }`, `struct Settings`  |
| docs/cpp-port/review-package-0093.md | 119 | record kept | / `tools/tx_burst_hash.cpp` / new option `--ack`: six ACK bursts made by `decide_ack` + `ack_header` + `build_ |
| docs/cpp-port/review-package-0093.md | 120 | record kept | / `tests/test_cpp_exchange_vectors.py` (pytest) / the file is the generator output, every status is covered wi |
| docs/cpp-port/review-package-0093.md | 123 | record kept | 1. **Rule 3 on full-call hashes (task 0093 A).** The note says "the hash of the base callsign of a local call" |
| docs/cpp-port/review-package-0093.md | 127 | record kept | say "the primary base callsign"; `Settings` therefore carries base and SSID code of **every** local call (`Loc |
| docs/cpp-port/review-package-0093.md | 129 | record kept | 3. **The ACK's destination is formed in C++** from the received source field and byte 19 (`source_address`): t |
| docs/cpp-port/review-package-0093.md | 130 | record kept | space, upper case, `-` and the SSID text when the code is not 0, hashed with the generated CRC of `callsign_ha |
| docs/cpp-port/review-package-0093.md | 135 | record kept | 4. **Rule 2 has five causes besides the CRC:** type not data; SSID code above 41 (part A: an invalid header, n |
| docs/cpp-port/review-package-0093.md | 143 | record kept | 7. **The answered table's key is the full source call as received** (the 8 bytes of the source field and byte  |
| docs/cpp-port/review-package-0093.md | 190 | record kept | answered single cases and all 202 answered exchange transmissions (with and without SSIDs, aux letter SSIDs, a |
| docs/cpp-port/review-package-0093.md | 196 | record kept | - Vector set: 241 source addresses, 127 single bursts covering all 16 statuses with both answers and SSID case |
| docs/cpp-port/review-reply-20261030.md | 32 | record kept | - **4.4 auto-vectorisation:** no SIMD code of our own; the flags are decided after the board spike. |
| docs/cpp-port/spec-readiness-20261104.md | 84 | record kept | * **Kernels.** NEON is part of the first port (DS 12): scalar kernel = specification; Viterbi bit-exact; float |
| docs/cpp-port/style-guide-draft-20261018.md | 65 | record kept | (`aarch64`) part, adjust the compiler flags; nothing else in this guide changes. |
| docs/cpp-port/style-guide-draft-20261018.md | 77 | record kept | - Flags: |
| docs/cpp-port/style-guide-draft-20261018.md | 671 | record kept | - Build: `make python` uses `python3-config --includes --ldflags` and `--extension-suffix`, and writes the ext |
| docs/cpp-port/style-guide-draft-20261018.md | 679 | record kept | non-zero on any failure. `make test` builds and runs all of them (debug flags with sanitizers). Nothing fancie |
| docs/decisions/0008-test-frequency-and-identification.md | 14 | record kept | **Note (owner, 2026-12-15, task 0093):** the SSID is not part of the identification. Frame v1 carries the base |
| docs/decisions/0015-mixed-rate-bursts-replace-announce.md | 3 | changed | Superseded in part (2026-12-16): the header's destination hash (of the callsign) and the flags byte of the pro |
| docs/decisions/0015-mixed-rate-bursts-replace-announce.md | 10 | record kept | - The header is at least as robust as the base mode and carries everything a receiver or a third station needs |
| docs/decisions/0027-native-host-interface.md | 3 | changed | Superseded in part (2026-12-16): the SSID rule of this ADR (base callsign identifies the radio partner, SSID p |
| docs/decisions/0027-native-host-interface.md | 29 | record kept | * **SSIDs are supported on the air** (`docs/native-interface.md` section 8): ~~base callsign identifies the st |
| docs/decisions/0027-native-host-interface.md | 33 | record kept | * SSIDs (kind 3, 2 bytes per message): -0.10 % at 256 B and -0.06 % at 2048 B single messages (64-QAM 5/6), -0 |
| docs/decisions/0028-amplifier-path.md | 23 | record kept | - **It is never true together with `direct_antenna_path_confirmed`.** Both paths are refused while both flags  |
| docs/decisions/0028-amplifier-path.md | 35 | record kept | - **Not checked by software:** whether the amplifier is really in the chain. The owner flags are the only guar |
| docs/frame-v1-freeze-checklist.md | 13 | consistent | / 7 / Callsign field / 8 bytes ASCII, space padded (ADR 0008) / keep; SSID allowed as part of the 8 characters |
| docs/frame-v1.md | 44 | consistent | / 1-8 / source / **base** callsign of the sending local call, ASCII upper case, space padded, clear (ADR 0008; |
| docs/frame-v1.md | 45 | consistent | / 9-10 / destination / CRC-16/CCITT-FALSE of the upper-case **canonical full callsign** of the destination wit |
| docs/frame-v1.md | 51 | consistent | / 19 / src_ssid / the sender's SSID code (task 0093; until then "flags", reserved 0): bits 0-5 = code 0 none,  |
| docs/frame-v1.md | 58 | consistent | are 0); the destination is the hash of the data burst's sender's **full** call (source field + byte 19, task 0 |
| docs/frame-v1.md | 59 | consistent | base and SSID of the **local call that was addressed** by the data burst (not necessarily the receiver's prima |
| docs/frame-v1.md | 66 | consistent | ### The address with the SSID (task 0093, owner 2026-12-15; supersedes the base-call rule of task 0051 item 1) |
| docs/frame-v1.md | 67 | consistent | Each SSID is an individual station on the air: a user with one callsign runs several modems (OE3TEC-1, -2, -3) |
| docs/frame-v1.md | 68 | consistent | several locations. The **destination hash is the CRC-16 of the canonical full callsign** (base, plus `-SSID` w |
| docs/frame-v1.md | 69 | consistent | code travels in **byte 19** (`src_ssid`), the source field keeps the base callsign in clear (ADR 0008 note of  |
| docs/frame-v1.md | 70 | consistent | identification). A station without an SSID sends exactly the bytes of before (byte 19 = 0, the hash of the bas |
| docs/frame-v1.md | 72 | consistent | them (or 0xFFFF). **Invalid header:** a received `src_ssid` above 41 (bits 6-7 included) makes the header inva |
| docs/frame-v1.md | 73 | consistent | delivered, it is counted (`rx_invalid_ssid`), and it is never acknowledged (`rx_v1.ack_for_burst` returns None |
| docs/frame-v1.md | 75 | consistent | (`Header.pack` raises, C++ `header_pack` returns `FIELD_TOO_WIDE`). The kind-3 item prefix of task 0051 (two S |
| docs/frame-v1.md | 76 | consistent | item kind 3 stays reserved and is never reused. |
| docs/frame-v1.md | 78 | consistent | **Redundancy check** (`docs/protocol-change-checklist.md`, task 0093): (1) one source per quantity: the SSID o |
| docs/frame-v1.md | 79 | consistent | i.e. the source field + byte 19 for the sender and the destination hash for the destination; the kind-3 prefix |
| docs/frame-v1.md | 80 | consistent | item CONNECT_REQ carried `src_ssid` / `dst_ssid` as a repeat of byte 19 and of the hash; closed by task 0094:  |
| docs/frame-v1.md | 81 | consistent | -2 bytes per connect request, 0 kbit/s on every data row); (2) derivable: the destination SSID is not sent (it |
| docs/frame-v1.md | 82 | consistent | hash matched); (3) no sentinel default: code 0 is "no SSID", the natural value; (4) width: 6 bits used of byte |
| docs/frame-v1.md | 83 | consistent | `docs/protocol-inventory.json` (`frame_v1:Header.src_ssid_bits_6_7`); (5) no echo; (6) no reserved byte added: |
| docs/frame-v1.md | 85 | consistent | (7) **cost on the air: 0 bytes in the header and in the ACK** (byte 19 was sent anyway); the kind-3 prefix of  |
| docs/frame-v1.md | 87 | consistent | **aggregation across the SSIDs of one station is lost** (one burst has one source call and one destination cal |
| docs/frame-v1.md | 88 | consistent | or to OE3BBB-1 and OE3BBB-2, need separate bursts, each with its own preamble, header and ACK); **the first-co |
| docs/frame-v1.md | 89 | consistent | (the rate book is per full call). **On the published loop rows (stations without an SSID) all three are 0 kbit |
| docs/frame-v1.md | 90 | consistent | (hash proof in task 0093's report); (8) removal first: kind 3, `encode_item` / `decode_item`, `rx_ssid_mismatc |
| docs/frame-v1.md | 198 | consistent | 1. Header v1 byte layout as in the table; destination hash = CRC-16 of the callsign (0xFFFF broadcast; **of th |
| docs/frame-v1.md | 216 | consistent | - Closed: SINR report range (now -10 .. +53.5 dB) and the meaning of the acknowledged field and the SINR repor |
| docs/frame-v2-candidates.md | 7 | changed | / A1 / frame v1 byte 19 (formerly the reserved `flags` byte): **used since task 0093 (owner, 2026-12-15) as `s |
| docs/frame-v2-candidates.md | 16 | consistent | Not candidates (audit): A6 (codeword offset 16 bits for 10, 12 bytes at 16 codewords, +0.16 / +0.18 kbit/s: no |
| docs/frame-v2-candidates.md | 19 | changed | * **Modem model / capability announcement** (owner idea 2026-11-17; a candidate only, **no field is reserved f |
| docs/frame-v2-candidates.md | 23 | changed | Decision: after stage C4, by the owner. If a frame v2 is made, the negotiation uses the HELLO / version mechan |
| docs/native-client-guide.md | 18 | consistent | / Per-item overhead / AX.25 header, 16 bytes or more / 4 bytes per data item / **0 bytes** (also with SSIDs, s |
| docs/native-client-guide.md | 149 | consistent | `c.recv(timeout)` returns one message or `None`; `c.messages()` iterates until the connection closes; or set ` |
| docs/native-client-guide.md | 181 | consistent | You do not have to compute this: **`c.fill_plan(peer, overhead=0, ssid=False)`** returns `(message_length, n_p |
| docs/native-client-guide.md | 255 | consistent | * Callsigns: 3-7 characters A-Z / 0-9, optional `-SSID`. Anything else is refused as a bad destination. |
| docs/native-client-guide.md | 280 | consistent | ## 7. SSIDs and local calls |
| docs/native-client-guide.md | 282 | consistent | The station has a primary callsign (`c.info.callsign`, `c.info.local_calls[0]`) and up to 10 more local calls  |
| docs/native-client-guide.md | 284 | consistent | * **Destination with SSID**: `c.send("OE3XYZ-1", data)`. The radio partner is the full call: rates, queue and  |
| docs/native-client-guide.md | 285 | consistent | * **Source with SSID**: `c.send(dest, data, source="OE3TEC-B")`; `source` must be one of your local calls, els |
| docs/native-client-guide.md | 286 | changed | * **Cost**: an SSID costs no bytes on the air (the header carries it); `fill_plan(..., ssid=True)` gives the s |
| docs/native-client-guide.md | 287 | consistent | * SSIDs are 0-15 or one letter A-Z, `-0` means none. Aliases (a digipeater call like `WIDE1-1`) are entered as |
| docs/native-client-guide.md | 294 | consistent | c = NativeClient.connect("127.0.0.1", PORT, "ssid-demo") |
| docs/native-client-guide.md | 297 | consistent | r = c.send("OE3BBB", b"from a local call with SSID", source="OE3AAA-1")   # the header carries the SSID: 0 byt |
| docs/native-client-guide.md | 299 | consistent | print("fill plan with SSIDs:", c.fill_plan("OE3BBB", ssid=True)) |
| docs/native-interface.md | 22 | consistent | * `SEND` : `msg_id` (uint32, chosen by the client), destination callsign (ASCII up to 9 characters with SSID,  |
| docs/native-interface.md | 33 | changed | 1. **Kind marker in the packing layer** (`tnc/pack.py`). The 2-byte length prefix of each item has spare bits  |
| docs/native-interface.md | 55 | consistent | **Status (task 0049, 2026-11-03): implemented** as `tnc/ardop_host.py` + `tnc/session.py` (`--ardop-port`, def |
| docs/native-interface.md | 80 | consistent | ## 8. SSIDs, local callsigns and the ARDOP callsign syntax (planning update 42, 2026-11-03; supersedes decisio |
| docs/native-interface.md | 81 | consistent | Owner: SSIDs are needed wherever ARDOP has them. **ARDOP does** (host spec Rev 0.2, entry MYCALL): a callsign  |
| docs/native-interface.md | 83 | consistent | 1. **[Superseded by task 0093 A, owner 2026-12-15: see the update at the end of this section.]** **What identi |
| docs/native-interface.md | 84 | consistent | 2. **[Superseded by task 0093 A, owner 2026-12-15: see the update at the end of this section.]** **The SSID tr |
| docs/native-interface.md | 85 | consistent | 3. **[Superseded by task 0093 A, owner 2026-12-15: see the update at the end of this section.]** **Local calls |
| docs/native-interface.md | 86 | consistent | 4. **[Partly superseded by task 0093 A: `RX_MESSAGE.dest` is the addressed local call, never empty for an own  |
| docs/native-interface.md | 87 | consistent | 5. **[Superseded by task 0093 A, owner 2026-12-15: see the update at the end of this section.]** **KISS is una |
| docs/native-interface.md | 88 | consistent | 6. **ARDOP profile (task 0049):** MYCALL (valid syntax check, FAULT otherwise) = primary local call; MYAUX = t |
| docs/native-interface.md | 89 | consistent | 7. **[Superseded by task 0093 A, owner 2026-12-15: see the update at the end of this section.]** **Goodput:**  |
| docs/native-interface.md | 91 | consistent | **Status (task 0051 item 2, 2026-11-03): implemented** (`tnc/callsign.py`, `tnc/pack.py` kind 3, `tnc/radiolin |
| docs/native-interface.md | 93 | consistent | **Update (task 0052 item 2): receive filter off by default, aliases.** (d) above changed: `RadioLink.rx_filter |
| docs/native-interface.md | 95 | consistent | **Update (task 0093 A, planning update 81; owner 2026-12-15): the SSID is part of the on-air address.** This s |
| docs/native-protocol.md | 12 | consistent | / 1-dev / 0048 (the SSID, filter and profile additions of 0051-0053 are compatible) / HELLO_REPLY with `server |
| docs/native-protocol.md | 28 | consistent | / 0x02 / SEND / `msg_id` u32 (client's choice, unique among the messages in flight), `flags` u8 (bit 0 reliabl |
| docs/native-protocol.md | 37 | consistent | Settings keys and values (as SETHARDWARE, `docs/tnc-design.md` section 2): 1 MODE = `mode` u8, `rate` u8 (0xFF |
| docs/native-protocol.md | 56 | consistent | / 0x81 / HELLO_REPLY / `version` u8 (to use: the lower of the client's byte and the server's `VERSION`; the se |
| docs/native-protocol.md | 57 | consistent | / 0x82 / RX_MESSAGE / `flags` u8 (**bit 0 foreign**, other bits 0; N5: no broadcast bit, a broadcast burst is  |
| docs/native-protocol.md | 73 | consistent | * **Next hop (task 0093 A, owner 2026-12-15)** = the full call of `dest` (canonical form `tnc.callsign.address |
| docs/native-protocol.md | 74 | consistent | * **Local callsigns (task 0051; superseded in part (task 0093 A, owner 2026-12-15): a burst is accepted when i |
| docs/native-protocol.md | 75 | consistent | * **Sending call**: SEND's `source` (default the primary) must be a local callsign (else `refused`, reason 7). |
| docs/native-protocol.md | 79 | consistent | ## 5. On the air: the kind-1 and kind-3 items |
| docs/native-protocol.md | 80 | consistent | **Kind 3 is retired (task 0093 A, owner 2026-12-15):** native items are kind 1 with or without SSIDs; the SSID |
| docs/native-protocol.md | 82 | consistent | A native message without SSIDs is one **kind 1** item of `tnc.pack` (header = `0b001` << 13 / length, 2 bytes, |
| docs/native-protocol.md | 119 | consistent | The hex examples are asserted in `tests/test_tnc_native_wire.py`, `tests/test_ssid_0051.py` and (DECODE_MODEL) |
| docs/native-protocol.md | 127 | consistent | 6. ~~**MYCALL of the ARDOP profile (task 0049)**: not decided here. The on-air source callsign is the link's c |
| docs/native-protocol.md | 129 | consistent | 8. Further: result timing uses the link clock, so tests and the goodput check run on a virtual clock; a messag |
| docs/native-protocol.md | 143 | consistent | ## 8. SSIDs (task 0051): done |
| docs/native-protocol.md | 144 | consistent | **Superseded in part by task 0093 A (owner 2026-12-15):** the SSID is part of the on-air address (`docs/native |
| docs/native-protocol.md | 145 | consistent | Implemented as described in sections 2-7 above and in `docs/native-interface.md` section 8: item kind 3 (`tnc/ |
| docs/native-protocol.md | 154 | consistent | / 1 / CONNECT_REQ / - / 2 / no SSID bytes (task 0094; the item had `src_ssid`, `dst_ssid` since task 0049, rep |
| docs/native-protocol.md | 161 | consistent | **Addressing** (task 0093: source = frame v1 source + byte 19 = the full call; a CONNECT_REQ whose destination |
| docs/priorities.md | 136 | consistent | - **SSIDs on the air are required** (ARDOP has them: 0-15 or A-Z, MYAUX up to 10 aux calls): `docs/native-inte |
| docs/priorities.md | 140 | consistent | - Done: defaults b2 / cost / auto (gain +0.0 to +6.0 kbit/s on the study mix, no cell lower; `--profile legacy |
| docs/priorities.md | 142 | changed | - Open choices of the SSID implementation (`docs/native-interface.md` section 8, status): (record, task 0051;  |
| docs/priorities.md | 143 | consistent | - Next: task 0050 (filexfer native profile), then 0049 (ARDOP profile with SSIDs / MYAUX / PING). |
| docs/protocol-audit-0072.md | 49 | changed | / A1 / `flags` byte: reserved, always 0 (Q6). `docs/frame-v1.md` names no topic for it (piggy-backed ACKs are  |
| docs/protocol-audit-0072.md | 55 | changed | / A7 / Kind-3 item: `src_ssid`, `dst_ssid` one byte each, 6 bits needed; session CONNECT_REQ repeats the pair  |
| docs/protocol-audit-0072.md | 70 | consistent | / N3 / HELLO_REPLY `callsign` = base of `local_calls[0]` (Q1, Q2); the tail is "absent from an older server" o |
| docs/protocol-audit-0072.md | 96 | consistent | / A7 SSID codes in bytes / pack, session / 0 / 0 / none / no / |
| docs/protocol-change-checklist.md | 16 | changed | 6. **Reserved bytes.** No "for the future" fields. A reserved byte is allowed only where a concrete, named top |
| docs/protocol-inventory.json | 2 | consistent | "doc": "Protocol inventory (task 0072 item 4a, rule: docs/protocol-change-checklist.md). One entry per field t |
| docs/protocol-inventory.json | 524 | consistent | "range": "str8: the full call (source field + byte 19)", |
| docs/protocol-inventory.json | 527 | consistent | "echo_reason": "the native client does not see the air header: base + SSID of the header (task 0093)" |
| docs/protocol-inventory.json | 1461 | consistent | "range": "base callsign 3..7 characters (tnc.callsign) of the sending local call; its SSID is Header.src_ssid  |
| docs/protocol-inventory.json | 1472 | consistent | "unit": "CRC-16/CCITT-FALSE of the canonical full callsign (base, plus -SSID when the SSID is not 0; task 0093 |
| docs/protocol-inventory.json | 1475 | consistent | "note": "the destination's SSID travels only here (task 0093); a station without an SSID hashes its base call  |
| docs/protocol-inventory.json | 1548 | consistent | "id": "frame_v1:Header.src_ssid", |
| docs/protocol-inventory.json | 1550 | consistent | "name": "Header.src_ssid", |
| docs/protocol-inventory.json | 1551 | consistent | "quantity": "src_ssid", |
| docs/protocol-inventory.json | 1554 | consistent | "unit": "SSID code (tnc.callsign)", |
| docs/protocol-inventory.json | 1555 | consistent | "range": "0..41: 0 none, 1-15 numeric, 16-41 = A-Z; above 41 = an invalid header (not delivered, counted rx_in |
| docs/protocol-inventory.json | 1557 | consistent | "width_note": "6 bits used; bits 6-7 always 0 (entry frame_v1:Header.src_ssid_bits_6_7)", |
| docs/protocol-inventory.json | 1558 | consistent | "note": "header byte 19, the former reserved flags byte (task 0093, owner 2026-12-15): the sender's SSID; sour |
| docs/protocol-inventory.json | 1561 | consistent | "id": "frame_v1:Header.src_ssid_bits_6_7", |
| docs/protocol-inventory.json | 1563 | consistent | "name": "Header.src_ssid_bits_6_7", |
| docs/protocol-inventory.json | 1570 | consistent | "note": "the two bits of byte 19 above the 6-bit SSID code (task 0093): always 0, no topic reserved; a receive |
| docs/protocol-inventory.json | 1592 | consistent | "range": "0..2 used; 3 retired (the kind-3 SSID item of task 0051, removed in task 0093, never reused); 4..7 r |
| docs/public/callsign-encoding.md | 27 | consistent | / **1 - 8** / **source callsign (base)** / **ASCII, upper case letters and digits, padded on the right with sp |
| docs/public/callsign-encoding.md | 34 | consistent | / 19 / src_ssid / SSID code of the sender, 6 bits (bits 0-5), bits 6-7 zero; table in section 3.2; 0 = no SSID |
| docs/public/callsign-encoding.md | 40 | consistent | Each SSID is an individual station on the air. The **canonical address text** of a station is its callsign in  |
| docs/public/callsign-encoding.md | 42 | consistent | **Acknowledgement:** the source field and byte 19 are the base callsign and SSID code of the local station tha |
| docs/public/callsign-encoding.md | 44 | consistent | ### 3.2 SSID codes (byte 19) |
| docs/public/callsign-encoding.md | 45 | consistent | / Code / SSID / Canonical suffix / |
| docs/public/callsign-encoding.md | 55 | consistent | **Retired item kind 3:** the reference software once prefixed messages inside the payload with a two-byte SSID |
| docs/public/callsign-encoding.md | 68 | consistent | ## 6.1 Test vectors with an SSID |
| docs/public/callsign-encoding.md | 69 | consistent | Data burst, source OE3TEC-B, destination OE3TEC-1, sequence 1, payload mode byte 0x20, payload length 24, no r |
| docs/public/callsign-encoding.md | 72 | consistent | Acknowledgement of that burst by OE3TEC-1 for codewords 0 and 2 received correctly, 1 not, SINR report 88 (12. |
| docs/public/callsign-encoding.md | 75 | consistent | Destination hashes (CRC-16 of the canonical text): OE3TEC = 0x2C99, OE3TEC-1 = 0x07D3, OE3TEC-B = 0x4927, OE3T |
| docs/public/callsign-encoding.md | 80 | consistent | Version history: 1.0, 2026-10-18, first publication; 1.1, 2026-12-16, SSID in the address. |
| docs/public/callsign-encoding.md | 83 | consistent | Byte 19, which version 1.0 listed as a reserved flags byte (always 0), is now `src_ssid`, the SSID code of the |
| docs/test-plan.md | 1949 | consistent | ## Task 0051: defaults, SSIDs, exchange convention, field-day additions (2026-11-03; simulation only, nothing  |
| docs/test-plan.md | 1951 | consistent | * SSIDs: `tests/test_ssid_0051.py` (syntax, kind-3 codec, round trips numeric / letter / none, letter vs numbe |
| docs/test-plan.md | 1957 | consistent | * Tests: `tests/test_session_0049.py` (session layer on two stations, virtual clock, deterministic: handshake, |
| docs/test-plan.md | 2275 | consistent | ## Task 0093: the address with the SSID, guides 3.7 / 3.5, `BurstTransceiver` design, ACK decision (2026-12-15 |
| docs/test-plan.md | 2276 | consistent | A: pure functions (canonical address, hash, `ack_for`, ownership, keys); a three-station exchange (OE3TEC-1 /  |
| docs/test-plan.md | 2277 | consistent | - Result: three-station test on the emulator (19 tests); no-SSID bytes identical (Python digest, 597 C++ TX ha |
| docs/test-plan.md | 2280 | consistent | ## Task 0094: the product profile, the ACK margin, the per-burst late-ACK bound, CONNECT_REQ, the SSID in ever |
| docs/tnc-design.md | 113 | consistent | 5. **Destination hash:** the 16-bit destination hash of the burst header is computed from the next hop CALL-SS |
| docs/tnc-design.md | 120 | consistent | Items 4 and 5 above are decided (section 11): the offset rule and the hash of the base callsign without SSID a |
| docs/tnc-design.md | 153 | consistent | 3. Destination hash with or without SSID, and the digipeater as next hop (requirement 5); partial-delivery rul |
| docs/tnc-design.md | 163 | consistent | 3. **[Superseded by task 0093 A, owner 2026-12-15: the next-hop hash is the CRC-16 of the canonical full call  |
| docs/tnc-design.md | 249 | changed | **Future work (frame v2, no design now):** modem model announcement over the air (owner idea, 2026-11-17): a m |
| tasks/0037-kiss-tnc-prototype-in-python.md | 4 | record kept | 1. **KISS and AX.25 library** (`tnc/` or similar, standard library only): robust KISS stream parser and encode |
| tasks/0040-tnc-aggregation-radio-ack-and-emulator-tables.md | 4 | record kept | 1. **Aggregator** in `tnc/` as designed: queues per next hop (hash of the base callsign without SSID; first un |
| tasks/0043-field-tx-without-switch-and-command-check.md | 3 | record kept | Owner: the RF switch is not in the setup any more. The field TX must expect exactly **Lime TX -> Homemade1 ->  |
| tasks/0043-field-tx-without-switch-and-command-check.md | 19 | record kept | - `tools/check_field_commands.py`: extracts every `python -m ...` / `python3 -m ...` command from `docs/field- |
| tasks/0043-field-tx-without-switch-and-command-check.md | 20 | record kept | - Read the ladder and `field_check` commands for **semantic** drift, not only flags: (a) decode time of `field |
| tasks/0048-native-message-interface.md | 4 | record kept | 1. **Pack kind marker** (`tnc/pack.py`): top 3 bits of the 2-byte item length = kind (000 AX.25, 001 native, 0 |
| tasks/0049-ardop-host-profile.md | 4 | record kept | 1. **Command and data ports** (`tnc/ardop_host.py`, flags `--ardop-port` (command; data = port + 1), default o |
| tasks/0049-ardop-host-profile.md | 13 | record kept | **Addition (planning update 42): SSIDs and callsigns.** Read `docs/native-interface.md` section 8 first (task  |
| tasks/0051-update42-defaults-ssid-convention.md | 1 | record kept | # Task 0051: defaults of 2026-11-03, SSID support, exchange convention, field-day additions (planning update 4 |
| tasks/0051-update42-defaults-ssid-convention.md | 4 | record kept | 2. **SSID support** as in `docs/native-interface.md` section 8: item kind 3 (`src_ssid`, `dst_ssid` bytes; 0 n |
| tasks/0052-update43-fixes-docs-pat.md | 7 | record kept | 4. **Developer guide for applications** `docs/native-client-guide.md` (new; linked from README.md, `docs/nativ |
| tasks/0054-update45-clock-grid-streaming-spike.md | 20 | record kept | 5. **Spike additions (`cpp-spike/`, no board needed to prepare).** (a) A trivial CPython extension (one functi |
| tasks/0057-update47-pa-checks-spec-decisions-group-delay.md | 8 | record kept | 1. **ENI 406L, three small conducted checks (do these first; the owner rewires on request; same safety rules a |
| tasks/0058-update48-amplifier-field-readiness.md | 12 | record kept | 4. **Field plan for the amplifier days.** The owner's text is in `docs/field-day-plan.md` (section "AMPLIFIER  |
| tasks/0058-update48-amplifier-field-readiness.md | 14 | record kept | 6. **Documents and sync.** ROADMAP, `docs/priorities.md`, `docs/test-plan.md` (the tests of items 1-2), `docs/ |
| tasks/0060-update50-nanopi-board-run.md | 16 | record kept | Cross-compile with Docker on the PC (`docker build -t nanopi-spike-cross cpp-spike/`, `build.sh cross`), recor |
| tasks/0062-update52-image-config-criteria-simd.md | 25 | record kept | (b) **Vector-extension variant:** write the **Viterbi K=7 int16 add-compare-select (8 states per vector)** and |
| tasks/0071-update59-ack-ready-rule-in-tnc.md | 4 | record kept | Not part of this task (record only, item 6): the owner's idea that **modems announce their model / type over t |
| tasks/0071-update59-ack-ready-rule-in-tnc.md | 25 | record kept | `docs/tnc-design.md` (future work) and ROADMAP "later": **modem model announcement over the air** (owner idea  |
| tasks/0072-update60-unknown-peer-neon-key10-tx-chain.md | 32 | record kept | b. **Frame header and block codec** (`frame_v1.Header`, `callsign_hash`, `sinr_code` / `sinr_from_code`, `ack_ |
| tasks/0073-update61-unknown-k15-host-cleanup-rx-front-end.md | 3 | record kept | Owner, 2026-11-17 (after the sync of update 60): (1) **k = 1.5 for the unknown-peer preset** (the scalar-peer- |
| tasks/0073-update61-unknown-k15-host-cleanup-rx-front-end.md | 6 | record kept | Existing (`tools/find_existing.py`): `tnc/hwprofile.py` (`UNKNOWN_PEER_PRESET`, presets, `ack_ready_k`), `anal |
| tasks/0073-update61-unknown-k15-host-cleanup-rx-front-end.md | 15 | record kept | Findings of `docs/protocol-audit-0072.md` section 5 that are done now: **N1** (HELLO_REPLY without the limits: |
| tasks/0073-update61-unknown-k15-host-cleanup-rx-front-end.md | 20 | record kept | e. **Frame v2 collection list** (new file `docs/frame-v2-candidates.md`, written by you from the audit section |
| tasks/0073-update61-unknown-k15-host-cleanup-rx-front-end.md | 28 | record kept | The planning chat edited `docs/protocol-change-checklist.md` (flags byte decision, accepted pattern, rare sett |
| tasks/0073-update61-unknown-k15-host-cleanup-rx-front-end.md | 37 | record kept | f. Matthias's open questions of the review package 0072 (section "Open questions"): **proposed answers of the  |
| tasks/0081-update69-scan-wait-analysis-guides-v3-build-py-errorcode-test-framework.md | 21 | record kept | 2. **`cpp/build.py` replaces `cpp/build.sh`** (style guide 9.1, porting guide 8 hint): a plain Python script t |
| tasks/0085-update73-library-side-status-codes-aborts-style-rules-and-1h-hat-run.md | 17 | record kept | 1. Equaliser `DEGENERATE` (`eq_train`, `eq_train_select`, `eq_press`) and the clock grid "no grid point could  |
| tasks/0086-update74-header-sweeps-thin-areas-two-modem-iq-loop-test-hat-group-3.md | 19 | record kept | 2. **Hostile-header sweep through `Demodulator::demodulate` (ASan + UBSan, seeded, deterministic):** bursts wh |
| tasks/0092-update80-rx-dc-removal-block-1024-test-time-memlock-calibration-notes.md | 50 | record kept | 2. **Quality is shown, not assumed:** (a) the same tests with the same assertions run (collection list before  |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 1 | record kept | # Task 0093: the on-air address with the SSID, the guides 3.7 / 3.5 and the rename to `BurstTransceiver`, the  |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 7 | record kept | - **The SSID is part of the callsign on the air (a planning oversight of 2026-11-03, task 0051 item 1, owner c |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 12 | record kept | Existing: `tnc/callsign.py`, `tnc/radiolink.py`, `tnc/aggregator.py` (`hop_key`, `hop_hash`, `RateBook`), `tnc |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 14 | record kept | **Redundancy check:** (answered with `docs/protocol-change-checklist.md`, written in the task report and in `d |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 16 | record kept | ## A. The address with the SSID (Python specification first, then `cpp/src/frame/`) |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 17 | record kept | 1. **Canonical address:** `callsign.address(text)` = upper case base, plus `-` and the SSID in the form of `ss |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 18 | record kept | 2. **Header v1:** byte 19 becomes `src_ssid` (code 0..41, bits 6-7 zero). Source field (bytes 1-8) stays the * |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 19 | record kept | 3. **ACK:** destination = the hash of the canonical full source call of the data burst (source field + byte 19 |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 20 | record kept | 4. **Receiver side (Python):** a local call is held as its full-call hash; a burst is ours when its destinatio |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 21 | record kept | 5. **Sender side (Python):** the next hop of a message is the canonical full destination call (an AX.25 item:  |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 22 | record kept | 6. **Kind 3 removed:** `pack.KIND_NATIVE_SSID`, `callsign.encode_item` / `decode_item` / `PREFIX`, the kind-3  |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 23 | record kept | 7. **C++:** `cpp/src/frame/header.*`: the field `flags` becomes `src_ssid` (validation of the code range as a  |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 24 | record kept | 8. **Tests:** pure functions (`address`, the hash, `ack_for`, the ownership test, the keys); the existing suit |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 37 | record kept | 3. **The ACK content** (4.3, with A.3): `frame_v1.ack_for` values of `rx_v1.ack_for_burst`; samples **bit-iden |
| tasks/0093-update81-address-with-ssid-guides-3-7-rename-burst-transceiver-design-ack-decision.md | 40 | record kept | 6. **Tests (note section 6):** (a) the C++ decision against `RxAssembly.ack_wanted` plus rules 1-5 on generate |
| tasks/0094-update82-cleanup-profiles-ack-margin-per-burst-late-bound-connect-req-spec-v1-1.md | 1 | record kept | # Task 0094: cleanup after update 81: the product profile, the ACK margin, the per-burst late-ACK bound, CONNE |
| tasks/0094-update82-cleanup-profiles-ack-margin-per-burst-late-bound-connect-req-spec-v1-1.md | 6 | record kept | - **The public specification `docs/public/callsign-encoding.md` becomes v1.1** (byte 19 = `src_ssid`, destinat |
| tasks/0094-update82-cleanup-profiles-ack-margin-per-burst-late-bound-connect-req-spec-v1-1.md | 7 | record kept | - **CONNECT_REQ loses its `src_ssid` / `dst_ssid`** (they repeat the burst's address since task 0093), as long |
| tasks/0094-update82-cleanup-profiles-ack-margin-per-burst-late-bound-connect-req-spec-v1-1.md | 8 | record kept | - **No provisions for future versions (owner, 2026-12-16):** nothing of our software is released, so there is  |
| tasks/0094-update82-cleanup-profiles-ack-margin-per-burst-late-bound-connect-req-spec-v1-1.md | 15 | record kept | **Redundancy check:** (1) the CONNECT_REQ item loses `src_ssid` and `dst_ssid`: both repeat the burst's addres |
| tasks/0094-update82-cleanup-profiles-ack-margin-per-burst-late-bound-connect-req-spec-v1-1.md | 37 | record kept | ## D. CONNECT_REQ without the SSID bytes |
| tasks/0094-update82-cleanup-profiles-ack-margin-per-burst-late-bound-connect-req-spec-v1-1.md | 39 | record kept | 2. `tnc/session_wire.py` (`connect_req(sid)`), `tnc/session.py` (the called local call is selected by the dest |
| tasks/0094-update82-cleanup-profiles-ack-margin-per-burst-late-bound-connect-req-spec-v1-1.md | 43 | record kept | ## E. The SSID in every specification, and the public spec v1.1 |
| tasks/0094-update82-cleanup-profiles-ack-margin-per-burst-late-bound-connect-req-spec-v1-1.md | 44 | record kept | 1. **Public:** `docs/public/callsign-encoding.md` v1.1: byte 19 = `src_ssid` (6 bits, bits 6-7 zero, codes 0-4 |
| tasks/0094-update82-cleanup-profiles-ack-margin-per-burst-late-bound-connect-req-spec-v1-1.md | 45 | record kept | 2. **The sweep:** `git grep -n -i` for `ssid`, `base callsign`, `base call`, `byte 19`, `flags`, `kind 3`, `ki |
| tasks/0094-update82-cleanup-profiles-ack-margin-per-burst-late-bound-connect-req-spec-v1-1.md | 46 | record kept | 3. `docs/frame-v2-candidates.md`: A1 says byte 19 is **used** (SSID code); the "model / capability announcemen |
| tasks/0094-update82-cleanup-profiles-ack-margin-per-burst-late-bound-connect-req-spec-v1-1.md | 58 | record kept | The layer's skeleton and step 1 end to end (after Matthias's answers to questions 1, 2 and 13), steps 2-4, the |
| tnc/aggregator.py | 5 | consistent | * Next hop: `hop_key()` = canonical full call (`tnc.callsign.address`, SSID included, task 0093) of the first  |
| tnc/aggregator.py | 6 | consistent | destination (the KISS server passes that 'CALL-SSID' text); `hop_hash()` is the 16-bit value of the burst head |
| tnc/aggregator.py | 7 | consistent | call: OE3QQQ-1 and OE3QQQ-2 are two stations with their own queue and rate book; until task 0093 the base call |
| tnc/aggregator.py | 34 | consistent | """'oe3qqq-1' -> 'OE3QQQ' (SSID removed, upper case): the legal identification only, never a key since task 00 |
| tnc/aggregator.py | 38 | consistent | def hop_key(next_hop): |
| tnc/aggregator.py | 68 | consistent | hop: str = ""             # next hop text as given (with SSID) |
| tnc/aggregator.py | 111 | consistent | src: str = ""             # full local call the burst is sent under (base: frame v1 source, SSID: byte 19; tas |
| tnc/aggregator.py | 290 | consistent | key = BCAST if bcast else hop_key(next_hop) |
| tnc/aggregator.py | 296 | consistent | key = hop_key(dest) |
| tnc/aggregator.py | 302 | consistent | sends it ('' = the link's primary; its base goes to the burst's frame v1 source, its SSID code to header byte  |
| tnc/aggregator.py | 303 | consistent | (the kind-3 SSID prefix of task 0051 is removed: the SSIDs are in the burst's address). ValueError if longer t |
| tnc/aggregator.py | 310 | consistent | key = hop_key(dest) |
| tnc/ax25.py | 7 | consistent | Address byte 6: bit 0 = end of address field, bits 1-4 SSID, bits 5-6 reserved (normally 1), bit 7 = C bit (de |
| tnc/ax25.py | 13 | consistent | next_hop(frame): the radio-level next hop = first digipeater whose H bit is not set, else the destination (tex |
| tnc/ax25.py | 23 | consistent | # destinations that mean "everybody" (no link, no acknowledgement): generic ham / BBS usage and APRS tocall cl |
| tnc/ax25.py | 32 | consistent | ssid: int = 0 |
| tnc/ax25.py | 38 | consistent | return self.call if self.ssid == 0 else f"{self.call}-{self.ssid}" |
| tnc/ax25.py | 159 | consistent | """'CALL-SSID' of the first digipeater whose has-been-repeated bit is not set, else of the destination; None i |
| tnc/ax25.py | 170 | consistent | """True for frames that have no link partner: UI frames (ui_is_broadcast), destinations in BROADCAST_DESTS (SS |
| tnc/ax25.py | 183 | consistent | """7 address bytes for 'CALL-SSID' (a trailing '*' sets the H bit).""" |
| tnc/ax25.py | 186 | consistent | call, _, ssid = text.partition("-") |
| tnc/ax25.py | 188 | consistent | b.append(int(ssid or 0) << 1 & 0x1E / reserved << 5 / (0x80 if bit7 else 0) / (1 if last else 0)) |
| tnc/callsign.py | 3 | consistent | """Callsigns with SSIDs and the on-air address (task 0051 item 2; task 0093 A: the SSID is part of the address |
| tnc/callsign.py | 6 | consistent | A callsign is a base of 3-7 characters A-Z / 0-9 with an optional `-SSID`: 0-15 numeric or one letter A-Z (`-0 |
| tnc/callsign.py | 7 | consistent | individual station on the air (owner, 2026-12-15):** the canonical full call `address(text)` (base, plus `-SSI |
| tnc/callsign.py | 8 | consistent | is hashed (frame v1 destination), keyed (rate book, aggregator queue, rate-start state, heard bursts) and comp |
| tnc/callsign.py | 9 | consistent | its code in frame v1 header byte 19; the base alone is the legal identification in the source field (ADR 0008, |
| tnc/callsign.py | 10 | consistent | SSID code, one byte: 0 none, 1-15 numeric, 16-41 = A-Z (`-1` and `-A` are different values); above 41 invalid  |
| tnc/callsign.py | 14 | consistent | The kind-3 item prefix of task 0051 (`encode_item` / `decode_item`) is removed (task 0093 A.6); item kind 3 st |
| tnc/callsign.py | 18 | consistent | MAX_SSID_CODE = 41                                   # 1-15 numeric, 16-41 = A-Z |
| tnc/callsign.py | 20 | consistent | _SSID_TAIL = re.compile(r"-(?:\d{1,2}/[A-Z])$") |
| tnc/callsign.py | 24 | consistent | def ssid_code(text): |
| tnc/callsign.py | 31 | consistent | def ssid_text(code): |
| tnc/callsign.py | 33 | consistent | if not 0 <= code <= MAX_SSID_CODE: |
| tnc/callsign.py | 34 | consistent | raise ValueError(f"SSID code {code} outside 0..{MAX_SSID_CODE}") |
| tnc/callsign.py | 39 | consistent | """'CALL' / 'CALL-SSID' -> (base, ssid code); ValueError for anything the syntax does not allow (upper case on |
| tnc/callsign.py | 43 | consistent | return m.group(1), ssid_code(m.group(2) or "") |
| tnc/callsign.py | 51 | consistent | s = ssid_text(code) |
| tnc/callsign.py | 61 | consistent | """'oe3xyz-b' -> 'OE3XYZ' (numeric or letter SSID removed, upper case; no syntax check). The legal identificat |
| tnc/callsign.py | 63 | consistent | return _SSID_TAIL.sub("", (text or "").strip().upper()) |
| tnc/callsign.py | 67 | consistent | """Canonical full call (task 0093 A.1): upper-case base, plus '-' and the SSID in the form of `ssid_text` when |
| tnc/callsign.py | 68 | consistent | '-00' are no SSID, '-05' is '-5'). Everything that hashes, keys or compares calls uses it. No syntax check (ne |
| tnc/callsign.py | 81 | consistent | """Full call -> (base for the frame v1 source field, SSID code for header byte 19). A text that is not a valid |
| tnc/callsign.py | 82 | consistent | aliases outside the syntax) is (address(text), 0): it is sent as it is with no SSID.""" |
| tnc/fillplan.py | 16 | consistent | length the message length handed to the TNC: I(n) - overhead (task 0051 subtracted 2 bytes for the kind-3 SSID |
| tnc/fillplan.py | 18 | consistent | With overhead = 0 and no SSIDs a 7936 B burst (16 codewords, 32 offset bytes) with max_frame 2414 gives n = 4  |
| tnc/fillplan.py | 32 | consistent | SSID_BYTES = 0                       # task 0093: an SSID costs no item bytes (it is in the burst's address);  |
| tnc/fillplan.py | 57 | consistent | def plan(max_frame, max_burst_bytes, max_burst_airtime_s, mode=BASE_MODE, rate=BASE_RATE, overhead=0, ssid=Fal |
| tnc/fillplan.py | 60 | consistent | `message_length`). `ssid`: kept for the callers; since task 0093 an SSID costs nothing in the item (SSID_BYTES |
| tnc/fillplan.py | 63 | consistent | extra = overhead + (SSID_BYTES if ssid else 0) |
| tnc/links.py | 5 | consistent | link.send(frame, next_hop)      queue one KISS data frame (AX.25 bytes) for transmission towards next_hop ('CA |
| tnc/native.py | 50 | consistent | rx_invalid_ssid=0, rx_filtered=0, rx_foreign=0)      # the last three are the link's counters (task 0051 / 005 |
| tnc/native.py | 197 | consistent | if len(m.data) > await self._call(lambda: self.link.max_frame):       # an SSID costs no item bytes since task |
| tnc/native.py | 336 | consistent | for k in ("rx_invalid_ssid", "rx_filtered", "rx_foreign"): |
| tnc/native_client.py | 6 | consistent | r = c.send("OE3XYZ-1", b"hello", source="OE3TEC-B")   # SSIDs (task 0051): dest / source with -SSID (0-15 or A |
| tnc/native_client.py | 262 | consistent | def fill_plan(self, peer, overhead=0, ssid=False, unknown=None): |
| tnc/native_client.py | 265 | consistent | bytes each, which are NOT in `message_length`; `ssid`: no effect since task 0093, an SSID costs no item bytes) |
| tnc/native_client.py | 279 | consistent | return fillplan.plan(lim.max_frame, lim.max_burst_bytes, lim.max_burst_airtime_ms / 1000.0, mode, rate, overhe |
| tnc/native_wire.py | 59 | consistent | """Callsign syntax of tnc.callsign (task 0051): base 3-7 characters A-Z / 0-9, optional -SSID (0-15 or A-Z), u |
| tnc/native_wire.py | 220 | consistent | """HELLO_REPLY (N1-N4, N11): the version in use (the lower of both highest versions) and the local callsigns w |
| tnc/native_wire.py | 263 | consistent | dest: str = ""             # local callsign addressed (with SSID); '' = the station as a whole (task 0051) |
| tnc/native_wire.py | 273 | consistent | """flags (bit 0 foreign), snr, mode, rate, seq, t_end, dest_hash u16 (task 0052: after t_end), source str8 (wi |
| tnc/pack.py | 8 | consistent | format before the marker, where the header was the plain length), 1 native message, 2 session item (ARDOP prof |
| tnc/pack.py | 9 | consistent | native message with SSIDs of task 0051 (two bytes src_ssid, dst_ssid before the payload); removed in task 0093 |
| tnc/pack.py | 10 | consistent | the destination hash of the full call and header byte 19) and reserved for good: never reused.** `unpack` |
| tnc/pack.py | 31 | consistent | KIND_RETIRED_SSID = 3                       # task 0051's native message with SSIDs, removed in task 0093: res |
| tnc/radiolink.py | 25 | consistent | * SSIDs and local callsigns (task 0051; the SSID is part of the address since task 0093, tnc.callsign): `local |
| tnc/radiolink.py | 26 | consistent | (canonical full calls); each SSID is an individual station. The frame v1 source of a burst is the BASE of the  |
| tnc/radiolink.py | 27 | consistent | SSID code goes to header byte 19 (one sending local call and one destination call per burst); the destination  |
| tnc/radiolink.py | 29 | consistent | is that local call (derived, not sent; '' for broadcast and foreign bursts), `meta["source"]` the sender's ful |
| tnc/radiolink.py | 31 | consistent | `meta["foreign"] = True` (`rx_counts["rx_foreign"]`). A burst whose sender SSID code is above 41 is an invalid |
| tnc/radiolink.py | 32 | consistent | (`rx_counts["rx_invalid_ssid"]`), never acknowledged. Aliases (WIDE1-1, RELAY) are ordinary aux entries of `lo |
| tnc/radiolink.py | 33 | consistent | text; they are never the primary, so never a sender by default. The kind-3 SSID item of task 0051 is removed ( |
| tnc/radiolink.py | 55 | consistent | from .aggregator import Aggregator, ItemResult, RateBook, hop_hash, hop_key |
| tnc/radiolink.py | 240 | consistent | "source": sender, "src_ssid": cs.split(sender)[1], "t": out.t_deliver} |
| tnc/radiolink.py | 249 | consistent | """One record of `log`: the data header the burst carries (frame_v1.Header: base + byte 19 + destination hash) |
| tnc/radiolink.py | 252 | consistent | data = F.Header(type=F.TYPE_DATA, source=base, src_ssid=code, dest=dest_hash, seq=burst.seq & 0xFFFF) |
| tnc/radiolink.py | 301 | consistent | self.rx_counts = dict(rx_filtered=0, rx_invalid_ssid=0, rx_foreign=0)       # task 0051 / 0052 / 0093; apart f |
| tnc/radiolink.py | 371 | consistent | `source`: the local call (one of `local_calls`, with SSID) that sends it, default the primary (task 0051); Val |
| tnc/radiolink.py | 389 | consistent | full call (task 0093): its hash with the SSID addresses the probe, only that station answers.""" |
| tnc/radiolink.py | 415 | consistent | key = hop_key(call) |
| tnc/radiolink.py | 429 | consistent | if not 0 <= meta.get("src_ssid", 0) <= cs.MAX_SSID_CODE:      # invalid header (task 0093 A.2): not delivered, |
| tnc/radiolink.py | 430 | consistent | self.rx_counts["rx_invalid_ssid"] += 1 |
| tnc/radiolink.py | 527 | consistent | self._policy(create=True).set_peer(hop_key(peer), name) |
| tnc/radiolink.py | 531 | consistent | pol, key = self._policy(), hop_key(peer) |
| tnc/radiolink.py | 563 | consistent | a.peer_key, b.peer_key = a.peer_key or hop_key(b.local_calls[0]), b.peer_key or hop_key(a.local_calls[0])      |
| tnc/session.py | 155 | consistent | base, ssid = cs.parse(target) |
| tnc/session.py | 157 | consistent | c = self.conn = Conn(self.rng.randrange(1, 256), "caller", me, cs.format_call(base, ssid), self._now()) |
| tnc/session.py | 470 | consistent | # the called local call is the one whose full-call hash is the burst's destination (task 0093); the item carri |
| tnc/session.py | 472 | consistent | if local is None:                          # not one of our calls (another SSID is another station): not ours, |
| tnc/session_wire.py | 8 | consistent | 1 CONNECT_REQ     -                                   2 bytes; the SSIDs are the burst's address (source = fra |
| tnc/session_wire.py | 17 | consistent | The source of every item is the burst's frame v1 source with its byte 19 (the full call), the destination is t |
| tnc/session_wire.py | 18 | consistent | No item carries an SSID. A receiver drops an item whose type is unknown or whose length is wrong (counted by t |
| tnc/trace.py | 17 | consistent | No payload bytes and no callsigns are ever written: callsigns (with SSID) become the first 8 hex digits of BLA |

## transceiver (F.3)
Bare "transceiver" in docs/, README.md, ROADMAP.md, tnc/, apps/, cpp/ (excluding the guides, which are Matthias's): 14 lines, all mean the RF hardware or the loop's simulated front end (explicitly allowed by style guide 7.2): `docs/hardware/sx1255-interface.md` (SX1255), `docs/onair-test-procedure.md` / `docs/onair-rtlsdr-plan.md` (the owner's 2 m radio), `docs/design-study/packet_modem_design_study.typ` (CC1407P, commercial SDR), `docs/cpp-port/decision-sheet-20261104.md`, `for-matthias-20261205.md`, `ROADMAP.md` line 329 ('simulated transceiver' of the IQ loop). **Changes: none; no bare "transceiver" meant the layer.** Code and the other docs already use `BurstTransceiver` (127 uses).
