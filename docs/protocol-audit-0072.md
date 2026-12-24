Superseded (task 0088): the exchange time counted the header twice (36.75 ms per exchange); corrected figures: analysis/results/accounting_fix_0088/report_A.md
# Protocol redundancy audit 0072: first full pass over what exists (task 0072 item 4c, findings only)

Purpose: apply the 8 questions of `docs/protocol-change-checklist.md` to the native protocol (keys 1-10, HELLO_REPLY, LIMITS, TX_RESULT, RX_MESSAGE, PEER_INFO and the rest), SETHARDWARE, the frame v1 header, the item layer and the session items, and give the owner a list of redundancy, derivable fields and over-wide fields with the cost in bytes and kbit/s. **Nothing is changed**; the owner decides.

**Reused:** `docs/protocol-inventory.json` and `tests/test_protocol_inventory.py` (written for this task, 157 entries: native 91, SETHARDWARE 34, session 14, frame v1 12, item layer 6), `tnc/native_wire.py`, `tnc/session_wire.py`, `tnc/pack.py`, `tnc/server.py` (SETHARDWARE), `sounder/frame_v1.py`, `docs/frame-v1.md`, `docs/native-protocol.md`, `tnc.airtime`, `tnc.hwprofile.PROTOCOL.goodput_kbps`, the two-column convention of `analysis/results/ack_ready_0069/report.md` and `docs/tnc-design.md` section 3. `tools/find_existing.py protocol inventory` and `... redundancy audit` found no earlier inventory or audit (only the checklist itself and `analysis/two_column_0052.py` for the column convention). **New:** `analysis/protocol_audit_0072.py` (the airtime calculation below; run `python3 -m analysis.protocol_audit_0072`).
**Redundancy check:** this task changes nothing; key 10 (item 2a, 28 bytes, `floor` gone) is the state the inventory describes.

State audited: after item 2a (K_DECODE_MODEL = 7 x u32 = 28 bytes, no `floor`, `ack_floor` an internal TA/2 constant). Native protocol version 2; the document says key 10 and the RX_MESSAGE `dest_hash` layout were never released ("no external client existed"). **Open for the owner: is any version-1 or version-2 native item, or any session item (kind 2, task 0049), in the hands of an external client? Everything marked "never released" below assumes: no.** Frame v1 is accepted and frozen (freeze checklist, C++ vectors `header`, `header_block` are being built on it in task 0072 item 5b), so every frame v1 line is a frame v2 proposal.

## 1. How the header is sent (what a saved byte is worth)
The 22-byte header is **one block**, coded QPSK 1/2 at the base rate 7.075 ksym/s: `K = 8 x bytes`, 6 tail bits, 8 coded symbols per byte, one BPSK pilot per 16 symbols (`fec.n_symbols`, `frame_v1.insert_pilots`; 182 symbols + 14 pilots = 196 = 27.7 ms). It is **not padded to a fixed block size**: a header of 21 bytes would be 187 symbols (26.4 ms), 19 bytes 170 (24.0 ms), i.e. every byte removed is 8-9 symbols = 1.13-1.27 ms. The same header is sent in **every data burst and in every header-only ACK**, so a header byte is paid twice per exchange: in the protocol column (burst + TA + ACK) the saving is about 2.3 x that of the conservative column (burst + 90 ms, where only the data burst shrinks because the 90 ms is a fixed convention). Costs that do not go away: the 64-symbol preamble, the training sequence, the pilots, the CRC-16.

## 2. What a byte is worth: calls of the code (`python3 -m analysis.protocol_audit_0072`)
Clean channel, 28.3 ksym/s (QPSK 1/2 at 7.08 ksym/s for the last case), cons. = conservative column (burst + 90 ms), prot. = protocol column (burst + 53.25 ms with the ACK shortened as well), kbit/s. Baselines: 64-QAM 5/6 7936 B 103.40 / 109.98; 64-QAM 5/6 250 B 13.72 / 18.35; 16-QAM 3/4 250 B 12.82 / 16.77; QPSK 1/2 7.08k 250 B 4.53 / 4.94.

Header bytes removed (data and ACK header alike):
| bytes | symbols | 64-QAM 5/6 7936 B cons. / prot. | 64-QAM 5/6 250 B cons. / prot. | 16-QAM 3/4 250 B cons. / prot. | QPSK 1/2 7.08k 250 B cons. / prot. |
|---|---|---|---|---|---|
| 1 | 187 | +0.21 / +0.49 | +0.12 / +0.44 | +0.11 / +0.37 | +0.01 / +0.03 |
| 2 | 179 | +0.41 / +0.92 | +0.23 / +0.85 | +0.20 / +0.70 | +0.02 / +0.06 |
| 3 | 170 | +0.62 / +1.42 | +0.35 / +1.33 | +0.31 / +1.10 | +0.04 / +0.09 |
| 4 | 161 | +0.84 / +1.92 | +0.48 / +1.83 | +0.42 / +1.52 | +0.05 / +0.12 |
| 7 | 136 | +1.45 / +3.33 | +0.85 / +3.38 | +0.74 / +2.78 | +0.09 / +0.22 |

Header layouts of section 4 (data header bytes / ACK header bytes), same cases (delta cons. / prot.):
| layout | bytes | 64-QAM 5/6 7936 B | 64-QAM 5/6 250 B | 16-QAM 3/4 250 B | QPSK 1/2 7.08k 250 B |
|---|---|---|---|---|---|
| L1 no flags byte | 21 / 21 | +0.21 / +0.49 | +0.12 / +0.44 | +0.11 / +0.37 | +0.01 / +0.03 |
| L2 L1 + ack and length share one field | 19 / 19 | +0.62 / +1.42 | +0.35 / +1.33 | +0.31 / +1.10 | +0.04 / +0.09 |
| L3 L2 + source field 7 characters | 18 / 18 | +0.84 / +1.92 | +0.48 / +1.83 | +0.42 / +1.52 | +0.05 / +0.12 |
| L4 L3 + type-dependent layout (ACK without mode byte) | 18 / 17 | +0.84 / +2.14 | +0.48 / +2.06 | +0.42 / +1.93 | +0.05 / +0.15 |
| L5 L4 + 9 spare bits repacked (about one byte) | 17 / 16 | +1.03 / +2.62 | +0.60 / +2.58 | +0.52 / +2.33 | +0.06 / +0.18 |

(L2 shows 19 / 19 because the ACK keeps its constant mode byte; L4 drops it. The helper prints the L4 / L5 rows with the ACK header shortened separately.)
Payload-layer bytes saved per burst (the same user bytes in a shorter burst; delta cons. / prot.):
| bytes | 64-QAM 5/6 7936 B | 64-QAM 5/6 250 B | 16-QAM 3/4 250 B | QPSK 1/2 7.08k 250 B |
|---|---|---|---|---|
| 1 | +0.012 / +0.013 | +0.007 / +0.012 | +0.009 / +0.015 | +0.012 / +0.014 |
| 2 | +0.024 / +0.027 | +0.013 / +0.024 | +0.020 / +0.035 | +0.025 / +0.030 |
| 12 | +0.155 / +0.175 | +0.070 / +0.126 | +0.099 / +0.171 | +0.153 / +0.182 |
| 32 | +0.406 / +0.460 | +0.185 / +0.333 | +0.273 / +0.470 | +0.434 / +0.521 |

Reading: the whole header cleanup (L5, 5 bytes in the data header, 6 in the ACK) is worth **+1.0 kbit/s conservative / +2.6 kbit/s protocol at the best point** (1.0 % / 2.4 %) and about +0.6 / +2.6 kbit/s for 250 B bursts (4 % / 14 %: the small-burst case gains most in the protocol column, because the ACK is as long as the whole header-dominated burst). A payload byte is worth about 17 times less than a header byte at 7936 B (0.012 kbit/s) because the payload is at 28.3 ksym/s and 6 bit per symbol while the header is at 7.075 ksym/s and 1 bit per symbol.

## 3. Findings: on air
| # | Finding (checklist question) | Where | Bytes | Effect | Proposal |
|---|---|---|---|---|---|
| A1 | `flags` byte: reserved, always 0 (Q6). `docs/frame-v1.md` names no topic for it (piggy-backed ACKs are tied to bytes 16-17, not to flags); the checklist's "frame v1 flags byte: frame v2 topics" has nothing behind it | frame v1 byte 19 | 1 | +0.21 / +0.49 kbit/s at 7936 B, +0.12 / +0.44 at 250 B | frame v2: drop it; add a bit where a named topic needs it. **Update 2026-12-16: byte 19 is `src_ssid` since task 0093, nothing is reserved; Owner's rule, 2026-12-16: no provisions for future versions: no backward compatibility, no reserved byte or field; a field is added when it is needed.** |
| A2 | `ack` bitmap (bytes 16-17) is 0 in every data frame, `length` (14-15) and the mode byte are 0 / 15 in every ACK: two fields of which one is always unused (Q1, Q2) | bytes 13-17 | 2 | 2 bytes: +0.41 / +0.92 (7936 B), +0.23 / +0.85 (250 B) | frame v2: one 16-bit field "length or bitmap" selected by `type` |
| A3 | `source` is 8 bytes but `tnc.callsign` allows 3-7 characters: the 8th byte is always a space (Q4); `sounder.common.CALLSIGN_LEN = 8` and HELLO_REPLY "at most 8 characters" disagree with it | bytes 1-8 | 1 | +0.22 / +0.50 at 7936 B (L3 against L2) | frame v2: 7 bytes. **Not** a 6-bit packing: ADR 0008 asks for plain ASCII in clear |
| A4 | ACK header carries `mode` 15 and `length` 0 (3 constant bytes, or 1 after A2) and `type` already says ACK (Q2) | byte 13-15 | 1 (after A2) | L4: +0.0 / +0.22 (ACK only) | frame v2: type-dependent layout; costs a second layout in every codec |
| A5 | Over-wide fields: `type` 4 bits for 1 bit of range, `length` 16 bits for 13, mode byte 6 of 8 bits, `sinr` 8 bits for a ladder that needs 21 dB (7 bits at 0.5 dB), `version` 4 bits constant (Q4): 9 spare bits besides the flags | bytes 0, 13-15, 18 | 1 | L5 against L4: +0.19 / +0.48 at 7936 B | frame v2 only with a repacking that the C++ port can afford; low priority |
| A6 | Codeword offset: 2 bytes per codeword, 9 bits + the ACK flag needed (Q4): 6 bits wasted per codeword | `tnc.pack` | 12 at 16 codewords | +0.16 / +0.18 at 7936 B | not worth a change; note only |
| A7 | Kind-3 item: `src_ssid`, `dst_ssid` one byte each, 6 bits needed; session CONNECT_REQ repeats the pair (Q4) | pack, session | 0 whole bytes (12 bits do not fit one byte) | 0 | none. **Update (tasks 0093 / 0094): kind 3 is retired, CONNECT_REQ has no SSID bytes (2 bytes: `type`, `sid`); the SSID is byte 19 plus the destination hash** |
| A8 | Session `sid` in every item (DATA header 4 bytes: type, sid, seq): at most one session with another station exists (CONNECT_REJECT busy), so `sid` only protects against stale items of an earlier session (Q2) | session items | 1 per DATA item | +0.007 / +0.012 kbit/s at 250 B, +0.012 at 7898 B | keep: the stale-item protection is worth more than 0.01 kbit/s |
| A9 | `ID` item text "CALL" or "CALL GRID": the callsign is already in the header of every burst, always in clear (ADR 0008) (Q1) | session ID | 4-8 per ID | one ID per 10 minutes: 0 | never-released item: carry only the GRID (or nothing) if the ARDOP host interface allows it; owner decision |
| A10 | `DISCONNECT.flags` is a byte for one bit; `seq` there is the sender's next sequence number (a different quantity from `DATA.seq`, fine) (Q4) | session | 1 | 0 (rare) | fold the bit into the type byte if the item is ever touched |
| A11 | Header `seq` of an ACK repeats the acknowledged burst's seq, `dest` repeats its source hash: echoes **by design** (they name the burst and the station); the check list allows them (Q5), listed for completeness | frame v1 | 0 | 0 | keep |

## 4. Header layouts behind the table of section 2
L0 frame v1: type/version 1, source 8, dest 2, seq 2, mode id 1, length 2, ack 2, sinr 1, flags 1, CRC 2 = 22. L1 without flags = 21. L2 = L1 with `length` and `ack` in one 16-bit field chosen by `type` (a data frame has no bitmap, an ACK no length) = 19. L3 = source 7 bytes = 18. L4 = ACK without the mode byte = 17 (data 18). L5 = the spare bits (type 3, mode id 2, length 3, sinr 1 = 9) repacked, about 1 byte more = 17 / 16. These are not proposals for frame v1 (frozen, owner-accepted 2026-10-17) and not a recommendation to open frame v2 for them alone: **everything together is +1.0 kbit/s (1 %) at the best point conservative, +2.6 kbit/s (2.4 %) in the protocol column**, for a break of every receiver, the C++ stage vectors and all stored recordings. The two items worth carrying along if frame v2 is ever opened for another reason are A1 and A2 (+0.62 / +1.42 together at 7936 B).

## 5. Findings: native protocol and SETHARDWARE (host link: no airtime, 0 kbit/s)
Bytes per occurrence on the TCP / KISS link; the cost of redundancy here is code in every client and states that can disagree (Q7).
| # | Finding (checklist question) | Where | Bytes | Proposal (never-released items only) |
|---|---|---|---|---|
| N1 | One quantity in up to five places (Q1, Q5): burst bytes = key 3 = HELLO_REPLY = LIMITS = SETHARDWARE 0x06/0x07 = 0x0A; airtime = key 4 = HELLO_REPLY = LIMITS = 0x08/0x09 = 0x0A; min ACK delay = key 5 = HELLO_REPLY = LIMITS = 0x0B/0x0C. The GET answers are the allowed read-back; HELLO_REPLY and LIMITS are the same snapshot twice | HELLO_REPLY, LIMITS | 12 + 6 per connect | HELLO_REPLY carries only versions (and the primary callsign); the server sends LIMITS right after it, or the client asks QUERY_LIMITS. One snapshot message |
| N2 | `queue_limit` = 4 x `max_burst_bytes`: a derivable constant sent as u32 in HELLO_REPLY **and** LIMITS (Q2, Q4: 16 bits hold 31744) | HELLO_REPLY, LIMITS | 4 + 4 | state "4 x max_burst_bytes" in the document, delete the field |
| N3 | HELLO_REPLY `callsign` = base of `local_calls[0]` (Q1, Q2); the tail is "absent from an older server" only for version 1 | HELLO_REPLY | 1 + 6 | drop `callsign` (strip the SSID of the first entry) |
| N4 | HELLO_REPLY `version` = min(client version, `server_version`): the client knows both (Q2) | HELLO_REPLY | 1 | drop it, or drop `server_version` and keep the negotiated one |
| N5 | RX_MESSAGE flag `broadcast` = (`dest_hash` == 0xFFFF): two sources in one message since task 0052 (Q1); `foreign` is computable from `dest_hash` and the local calls but needs the CRC-16 in every client (kept for that reason) | RX_MESSAGE | 0 (one bit) | drop `broadcast` (the one state that can disagree); keep `foreign` |
| N6 | RX_INFO repeats RX_MESSAGE minus the payload (snr, mode, rate, seq, t = 14 bytes) and KISS QUERY_RX repeats it again: poll against event (Q5). The reason (a client that connected after the burst, KISS-only clients) is real for KISS; native: `apps/filexfer` is the only caller found | RX_INFO | 15 | keep if a native client needs it; the owner decides |
| N7 | `SEND`: `priority` (1 bit in a byte), `max_retries` (library always sends 3) and `deadline_ms` (0 = none) are sent in every SEND: defaults sent as values (Q3, Q4) | SEND | up to 6 per message | `priority` as a flags bit; `max_retries` and `deadline_ms` optional trailing fields behind a flags bit |
| N8 | `mode` and `rate` as two bytes in K_MODE, RX_MESSAGE, TX_RESULT, RX_INFO, PEER_INFO, SETHARDWARE 0x01/0x02/0x05 (6 + 2 bits of range) | many | 1 per message | none: one byte per message is not worth a second encoding next to the air one |
| N9 | Times u64 microseconds (8 bytes; 6 bytes are 8.9 years); `TX_RESULT.air_ms`, `BUFFER`, `LIMITS.queued`, `queue_limit` u32 where u16 holds the range (max 39658) (Q4) | RX_MESSAGE, TX_RESULT, STATUS, RX_INFO, BUFFER, LIMITS | 2 per time field, 2 per u32 | leave: they are cheap and uniform, but state in the document why |
| N10 | `SUBSCRIBE.mask` u16 for 7 events (bits 1-7 fit one byte) (Q4) | SUBSCRIBE | 1 | u8 |
| N11 | `K_LOCAL_CALLS` and the HELLO_REPLY tail: the count `n` is derivable (the value runs to the end of the frame) (Q2) | key 7, HELLO_REPLY | 1 + 1 | drop `n` |
| N12 | **Key 9 sets quantities of keys 5 and 10**: SET_HW_PROFILE sets the minimum ACK delay and the decode model of the preset; key 5 and key 10 then override (last write wins). Two inputs to one quantity (Q1: the checklist's own example type); `LIMITS.hw_profile` / key 9 report `custom` after an override but custom cannot be set | keys 9, 5, 10 | 0 | keep as documented ("preset, then override"), say so in the checklist as an accepted pattern, or make presets not touch key 5 |
| N13 | Key 10 widths: `k` (12 bits) and `m` (16 bits) are u32, c0 26 bits, c1 24 bits, c2 3 x 17 bits (Q4); the checklist's worked example says "u32 kept (ns / ps resolution)", which holds for c0, c1, c2 but not for k and m | key 10 | 4 (k, m as u16 = 24 bytes) | leave at 28 bytes (a rare configuration SET); tell the checklist that rare settings may use uniform u32 |
| N14 | SETHARDWARE 0x00 HELLO: `n_modes` 11 and `n_rates` 3 are constants of the frame v1 ladder, derivable (Q2); a second version number (SETHARDWARE 2, native 2) (Q1) | SETHARDWARE | 2 | keep as capability discovery; none |
| N15 | `age`: native PEER_INFO `age_ms` u32 (sentinel 0xFFFFFFFF) and SETHARDWARE 0x10 `age_s` u16 (sentinel 0xFFFF) are one quantity in two units (Q1, Q4, Q5) | PEER_INFO, 0x10 | 2 | state the second as the echo of the first (done in the inventory); no change |
| N16 | SNR: `RX_MESSAGE.snr` (0.1 dB, i16, sentinel) from our own measurement, `TX_RESULT.snr` and `PEER_INFO.last_snr` decoded from the 0.25 dB report byte of the peer but shown in 0.1 dB steps; four more places (RX_INFO, QUERY_RX, header `sinr`, PEER_INFO `snr_est`) (Q1, Q4) | many | 0 | none: the three meanings are distinct quantities (`rx_burst_sinr`, `peer_reported_sinr`, `peer_snr_estimate`), now named in the inventory |
| N17 | `SET` of a setting answers with `SETTING` (echo of the value): allowed (Q5: the echo is the confirmation) | SETTING | 0 | keep |

## 6. Summary
| Finding | Protocol | Bytes | kbit/s (cons. / prot., 64-QAM 5/6 7936 B; 250 B) | Proposal | Owner decision needed |
|---|---|---|---|---|---|
| A1 flags byte reserved without a named topic | frame v1 | 1 | +0.21 / +0.49; +0.12 / +0.44 | frame v2 only | yes (frame v2 at all) |
| A2 ack and length never used together | frame v1 | 2 | +0.41 / +0.92; +0.23 / +0.85 | frame v2 only | yes |
| A3 source field 8th byte always a space | frame v1 | 1 | +0.22 / +0.50; +0.13 / +0.50 | frame v2 only (ASCII in clear stays) | yes |
| A4 ACK carries constant mode and length | frame v1 | 1 | ACK only: +0.0 / +0.22 | frame v2 only | yes |
| A5 over-wide type, length, mode id, sinr, version | frame v1 | about 1 | +0.19 / +0.48 | frame v2 only, low priority | yes |
| A1-A5 together (L5) | frame v1 | 5 data / 6 ACK | +1.03 / +2.62; +0.60 / +2.58 | not on its own | yes |
| A6 codeword offset 16 bits for 10 | pack | 12 at 16 cw | +0.16 / +0.18 | note only | no |
| A7 SSID codes in bytes | pack, session | 0 | 0 | none | no |
| A8 `sid` in every DATA item | session | 1 per item | +0.01 | keep | no |
| A9 ID item repeats the callsign | session | 4-8 per ID | 0 | GRID only (unreleased item) | yes (is kind 2 released?) |
| A10 DISCONNECT flags byte | session | 1 | 0 | fold into the type byte if touched | no |
| N1 limits in HELLO_REPLY and LIMITS and keys 3-5 | native | 18 per connect | 0 | HELLO_REPLY without the limits, LIMITS after it | yes (is version 1 released?) |
| N2 `queue_limit` derivable | native | 8 | 0 | delete the field | yes |
| N3 HELLO_REPLY `callsign` derivable | native | 7 | 0 | delete the field | yes |
| N4 HELLO_REPLY `version` derivable | native | 1 | 0 | delete one of the two version bytes | yes |
| N5 `broadcast` flag duplicates `dest_hash` | native | 0 | 0 | drop the flag | yes |
| N6 RX_INFO / QUERY_RX poll repeats the event | native, SETHARDWARE | 15 | 0 | keep or drop RX_INFO | yes |
| N7 SEND defaults sent as values | native | up to 6 per SEND | 0 | flags bit and optional trailing fields | yes |
| N8 mode and rate as two bytes | native, SETHARDWARE | 1 per message | 0 | none | no |
| N9 u64 times and u32 counters | native | 2 per field | 0 | leave, document | no |
| N10 `SUBSCRIBE.mask` u16 | native | 1 | 0 | u8 | no |
| N11 `n` of the callsign list derivable | native | 1 + 1 | 0 | drop `n` | no |
| N12 key 9 also sets keys 5 and 10 | native, SETHARDWARE | 0 | 0 | accept as "preset, then override" or stop key 9 touching key 5 | yes |
| N13 key 10 `k`, `m` as u32 | native | 4 | 0 | leave at 28 bytes; fix the checklist wording | no |
| N14 SETHARDWARE HELLO constants, two versions | SETHARDWARE | 2 | 0 | keep | no |
| N15 `age` in two units | native, SETHARDWARE | 2 | 0 | none | no |
| N16 SNR in five places | native, SETHARDWARE | 0 | 0 | none (named in the inventory) | no |

**Goodput effect of this audit: 0 kbit/s as long as nothing is changed.** The possible gain is entirely in frame v2 (section 4): the largest single items are A2 (+0.41 / +0.92 kbit/s) and A1 (+0.21 / +0.49 kbit/s) at the best point. Nothing on the host link costs airtime; its findings are about a clean protocol document and one place per quantity.

## 7. What the checklist and the inventory taught (proposals for `docs/protocol-change-checklist.md`, not edited)
* The worked example contradicts question 4 for `k` and `m` (N13): add "rarely sent configuration values may use a uniform width; say so" or change the example.
* Question 6 names "frame v1 flags byte: frame v2 topics" as an allowed reserved byte, but `docs/frame-v1.md` names no topic for it (A1): either write the topic down or drop the exception.
* Question 1 should name mirrors: a setting reachable through two protocols (KISS SETHARDWARE and native key) is **one** quantity; the second interface is an `echo_of` the first with the reason "second interface to the same state". 34 inventory entries of SETHARDWARE are of that kind. The checklist should also say which of the two the source is (here: the native key).
* Question 7 should say that a header byte is paid in every ACK as well, and that the header block shrinks byte by byte (no fixed block size): the cost of a frame v1 / v2 header byte is 1.27 ms in the data burst and 1.27 ms in the ACK (section 2), not "a byte at the payload rate".
* Question 8 and the "Where checked" section: the inventory test covers native keys, the native message dataclasses, the frame v1 header, the SETHARDWARE sub-commands and the session item types; the item layer (`tnc.pack`) has no introspectable list and is covered by hand.
* Question 5 needs a sentence on "event and poll": RX_MESSAGE / RX_INFO / QUERY_RX and BUFFER / LIMITS.queued are the same quantities by event and by poll (N6); the checklist asks for a reason, the inventory now records each one.
