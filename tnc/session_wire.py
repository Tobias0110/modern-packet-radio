# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""On-air layout of the session items (kind 2 of tnc.pack) of the ARDOP-style host profile (task 0049; docs/native-protocol.md section 9,
docs/cpp-handoff.md "Session items"; vectors sim/vectors/session/vectors.json).

Item data = `type` (1 byte), `sid` (1 byte, session id 1..255 chosen by the caller, in every item of the session), then:

    1 CONNECT_REQ     -                                   2 bytes; the SSIDs are the burst's address (source = frame v1 source + byte 19, destination = the hash), task 0094
    2 CONNECT_ACK     -                                   2 bytes
    3 CONNECT_REJECT  reason (1 busy)                     3 bytes
    4 DISCONNECT      seq (u16), flags (u8)               5 bytes; seq = the sequence number the sender would use next, so the receiver
                                                          delivers every DATA below it first, then disconnects; flags bit 0 = immediate
                                                          (ABORT, link lost, idle time-out: the receiver does not wait for missing data)
    5 DATA            seq (u16), payload                  4 bytes + 1 .. max_frame - 4; seq counts the DATA items of one direction from 0 (mod 65536)
    6 ID              ASCII text "CALL" or "CALL GRID"    no sid (byte 1 is the first text byte); broadcast (FEC ID, SENDID)

The source of every item is the burst's frame v1 source with its byte 19 (the full call), the destination is the burst's destination hash.
No item carries an SSID. A receiver drops an item whose type is unknown or whose length is wrong (counted by the caller).
"""
import struct

CONNECT_REQ, CONNECT_ACK, CONNECT_REJECT, DISCONNECT, DATA, ID = 1, 2, 3, 4, 5, 6
NAMES = {CONNECT_REQ: "CONNECT_REQ", CONNECT_ACK: "CONNECT_ACK", CONNECT_REJECT: "CONNECT_REJECT", DISCONNECT: "DISCONNECT", DATA: "DATA", ID: "ID"}
REJECT_BUSY = 1
DATA_HEADER = 4                                      # bytes of a DATA item before the payload
SEQ_MOD = 1 << 16


def connect_req(sid):
    return bytes([CONNECT_REQ, sid])


def connect_ack(sid):
    return bytes([CONNECT_ACK, sid])


def connect_reject(sid, reason=REJECT_BUSY):
    return bytes([CONNECT_REJECT, sid, reason])


def disconnect(sid, seq, immediate=False):
    return struct.pack(">BBHB", DISCONNECT, sid, seq % SEQ_MOD, 1 if immediate else 0)


def data(sid, seq, payload):
    return struct.pack(">BBH", DATA, sid, seq % SEQ_MOD) + bytes(payload)


def ident(text):
    return bytes([ID]) + text.encode("ascii")


def parse(item):
    """Item data -> (type, sid, fields dict); ValueError for an unknown type or a wrong length. ID: sid is None, fields {"text"}."""
    if len(item) < 2:
        raise ValueError("session item too short")
    t = item[0]
    if t == ID:
        return t, None, {"text": bytes(item[1:]).decode("ascii", "replace")}
    sid = item[1]
    if sid == 0:
        raise ValueError("session id 0")
    if t in (CONNECT_REQ, CONNECT_ACK) and len(item) == 2:
        return t, sid, {}
    if t == CONNECT_REJECT and len(item) == 3:
        return t, sid, {"reason": item[2]}
    if t == DISCONNECT and len(item) == 5:
        return t, sid, {"seq": int.from_bytes(item[2:4], "big"), "immediate": bool(item[4] & 1)}
    if t == DATA and len(item) > DATA_HEADER:
        return t, sid, {"seq": int.from_bytes(item[2:4], "big"), "payload": bytes(item[DATA_HEADER:])}
    raise ValueError(f"bad session item type {t} length {len(item)}")
