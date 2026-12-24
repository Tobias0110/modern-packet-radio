# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""pmft wire protocol, version 1: message encoding and decoding, standard library only.

Carried in the info field of AX.25 UI frames with PID 0xB7 (experimental, see README). All integers big endian. First byte of
every message: high nibble protocol version (1), low nibble message type.

  OFFER  (1) tid(4) size(4) stored(4) block(2) mtime(4) flags(1) crc32(4) sha256(32) namelen(1) name callen(1) call
             size / crc32 / sha256 describe the ORIGINAL file; stored is the length of the byte stream that is cut into blocks
             (equal to size, or the zlib/deflate stream when flags bit 0 is set).
  ACCEPT (2) = REPORT body (resume state: blocks the receiver already has)
  REJECT (3) tid(4) reason(1) [text, utf-8, at most 60 bytes]
  DATA   (4) tid(4) seq(4) flags(1) poll(1) payload        flags bit 0 = POLL (answer with a REPORT now); poll = poll number 1-255
  REPORT (5) tid(4) cum(4) nbits(2) flags(1) ack_poll(1) sinr(1) mode(1) rate(1) bitmap(ceil(nbits/8))
             cum = number of leading blocks that are complete; bitmap bit i (LSB first in each byte) = block cum+i received;
             flags: bit 0 = DONE_OK (file complete and verified), bit 1 = DONE_FAIL (hash mismatch, the receiver discarded it);
             ack_poll = number of the latest POLL seen; sinr / mode / rate as of SETHARDWARE QUERY_RX (255 = unknown)
  ABORT  (6) tid(4) reason(1)
  POLL   (7) tid(4) poll(1)

decode() never raises and returns None for anything malformed; every size is bounded (MAX_* constants).
"""
import struct
from dataclasses import dataclass

PID = 0xB7
VERSION = 1
OFFER, ACCEPT, REJECT, DATA, REPORT, ABORT, POLL = range(1, 8)
TYPE_NAMES = {OFFER: "OFFER", ACCEPT: "ACCEPT", REJECT: "REJECT", DATA: "DATA", REPORT: "REPORT", ABORT: "ABORT", POLL: "POLL"}

FLAG_DEFLATE = 1                # OFFER flags
F_POLL = 1                      # DATA flags
R_DONE_OK, R_DONE_FAIL = 1, 2   # REPORT flags
UNKNOWN = 255

# reasons (REJECT / ABORT)
USER, TOO_LARGE, NO_SPACE, BUSY, BAD_OFFER, UNSUPPORTED, TIMEOUT, SENDER_ABORT, RECEIVER_ABORT = range(1, 10)
REASON_TEXT = {USER: "declined by the user", TOO_LARGE: "file too large", NO_SPACE: "no space", BUSY: "receiver busy",
               BAD_OFFER: "offer not acceptable", UNSUPPORTED: "unsupported protocol version", TIMEOUT: "timeout",
               SENDER_ABORT: "aborted by the sender", RECEIVER_ABORT: "aborted by the receiver"}

MAX_NAME = 100                  # bytes of the UTF-8 file name
MAX_CALL = 12
UI_HEADER, DATA_HEADER = 16, 11  # AX.25 UI frame without digipeaters (2 x 7 address, control, PID); DATA message header (_DATA below + type byte)
AX25_BLOCK = 256                # block of the AX.25-conforming profile: N1 = 256 information octets, the AX.25 default
FRAME_MAX = 7902                # largest frame the TNC takes: one frame in a full burst of 16 codewords (tnc.limits.ABSOLUTE_MAX_FRAME, checked by a test)
MIN_BLOCK, MAX_BLOCK = 16, FRAME_MAX - UI_HEADER - DATA_HEADER      # 7875. Was 303 (= a 330-byte frame, a TNC-design assumption, not an AX.25 limit)
NATIVE_MAX_BLOCK = FRAME_MAX - DATA_HEADER    # 7891: the native profile (task 0050) has no AX.25 header: a block fills the whole message; the decoder accepts it
MAX_BITS = 1600                 # bitmap bits in one REPORT (200 bytes)
MAX_TEXT = 60
MAX_BLOCKS = 1 << 20            # per file (bounds the receiver bitmap)

_OFFER = struct.Struct(">IIIHIBI32sB")
_DATA = struct.Struct(">IIBB")
_REPORT = struct.Struct(">IIHBBBBB")


@dataclass
class Offer:
    tid: int
    size: int
    stored: int
    block: int
    mtime: int
    flags: int
    crc32: int
    sha256: bytes
    name: str
    call: str

    @property
    def deflate(self):
        return bool(self.flags & FLAG_DEFLATE)

    @property
    def nblocks(self):
        return -(-self.stored // self.block)


@dataclass
class Data:
    tid: int
    seq: int
    flags: int
    poll: int
    payload: bytes


@dataclass
class Report:
    tid: int
    cum: int = 0
    flags: int = 0
    ack_poll: int = 0
    sinr: int = UNKNOWN
    mode: int = UNKNOWN
    rate: int = UNKNOWN
    received: frozenset = frozenset()      # block numbers > cum known to be received (from the bitmap)


@dataclass
class Reject:
    tid: int
    reason: int
    text: str = ""


@dataclass
class Abort:
    tid: int
    reason: int


@dataclass
class Poll:
    tid: int
    poll: int


def _hdr(t):
    return bytes([VERSION << 4 | t])


def encode_offer(o):
    name = o.name.encode("utf-8")[:MAX_NAME]
    call = o.call.encode("ascii", "replace")[:MAX_CALL]
    return (_hdr(OFFER) + _OFFER.pack(o.tid, o.size, o.stored, o.block, o.mtime & 0xFFFFFFFF, o.flags, o.crc32, o.sha256, len(name))
            + name + bytes([len(call)]) + call)


def _report_body(r):
    cum = r.cum
    rec = sorted(b for b in r.received if cum <= b < cum + MAX_BITS)
    top = rec[-1] - cum + 1 if rec else 0
    bm = bytearray((top + 7) // 8)
    for b in rec:
        i = b - cum
        bm[i >> 3] |= 1 << (i & 7)
    return _REPORT.pack(r.tid, cum, top, r.flags, r.ack_poll, r.sinr, r.mode, r.rate) + bytes(bm)


def encode_report(r):
    return _hdr(REPORT) + _report_body(r)


def encode_accept(r):
    return _hdr(ACCEPT) + _report_body(r)


def encode_reject(tid, reason, text=""):
    return _hdr(REJECT) + struct.pack(">IB", tid, reason) + text.encode("utf-8")[:MAX_TEXT]


def encode_data(tid, seq, payload, poll=False, poll_id=0):
    return _hdr(DATA) + _DATA.pack(tid, seq, F_POLL if poll else 0, poll_id & 0xFF) + bytes(payload)


def encode_abort(tid, reason):
    return _hdr(ABORT) + struct.pack(">IB", tid, reason)


def encode_poll(tid, poll):
    return _hdr(POLL) + struct.pack(">IB", tid, poll & 0xFF)


def _decode_report(b):
    if len(b) < _REPORT.size:
        return None
    tid, cum, nbits, flags, ack, sinr, mode, rate = _REPORT.unpack_from(b)
    bm = b[_REPORT.size:]
    if nbits > MAX_BITS or len(bm) != (nbits + 7) // 8 or cum > MAX_BLOCKS:
        return None
    rec = frozenset(cum + i for i in range(nbits) if bm[i >> 3] >> (i & 7) & 1)
    return Report(tid, cum, flags, ack, sinr, mode, rate, rec)


def decode(info):
    """(type, message) or None. message is Offer / Report (ACCEPT too) / Reject / Data / Abort / Poll."""
    try:
        b = bytes(info)
        if len(b) < 2 or b[0] >> 4 != VERSION:
            return None
        t, b = b[0] & 15, b[1:]
        if t == OFFER:
            if len(b) < _OFFER.size:
                return None
            tid, size, stored, block, mtime, flags, crc, sha, nl = _OFFER.unpack_from(b)
            i = _OFFER.size
            if nl > MAX_NAME or len(b) < i + nl + 1:
                return None
            name = b[i:i + nl].decode("utf-8")
            i += nl
            cl = b[i]
            if cl > MAX_CALL or len(b) != i + 1 + cl:
                return None
            call = b[i + 1:i + 1 + cl].decode("ascii")
            if not (MIN_BLOCK <= block <= NATIVE_MAX_BLOCK) or size == 0 or stored == 0 or flags & ~FLAG_DEFLATE:
                return None
            if not flags & FLAG_DEFLATE and stored != size:
                return None
            o = Offer(tid, size, stored, block, mtime, flags, crc, sha, name, call)
            return (OFFER, o) if o.nblocks <= MAX_BLOCKS else None
        if t in (REPORT, ACCEPT):
            r = _decode_report(b)
            return (t, r) if r else None
        if t == DATA:
            if len(b) < _DATA.size or len(b) - _DATA.size > NATIVE_MAX_BLOCK:
                return None
            tid, seq, flags, poll = _DATA.unpack_from(b)
            return DATA, Data(tid, seq, flags, poll, b[_DATA.size:])
        if t == REJECT:
            if len(b) < 5 or len(b) > 5 + MAX_TEXT:
                return None
            tid, reason = struct.unpack_from(">IB", b)
            return REJECT, Reject(tid, reason, b[5:].decode("utf-8", "replace"))
        if t == ABORT and len(b) == 5:
            return ABORT, Abort(*struct.unpack(">IB", b))
        if t == POLL and len(b) == 5:
            return POLL, Poll(*struct.unpack(">IB", b))
    except Exception:
        return None
    return None
