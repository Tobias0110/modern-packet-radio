# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Wire format of the native message protocol (task 0048, ADR 0027; field tables and examples: docs/native-protocol.md). Standard library only.

Frame on the socket: 1 byte type, 3 bytes payload length (big endian), payload. `Reader` cuts a byte stream into frames, `frame()` builds one;
every message has a `pack_*` / `unpack_*` pair (unpack raises `ProtocolError` for a short or inconsistent payload).
All integers big endian. Callsign / name / token fields: 1 length byte + bytes. SNR: int16 in tenths of dB, 0x8000 = unknown. Times: uint64
microseconds on the link clock (since the link was created). Unknown frame types are ignored by both sides (version rule).

Versions (task 0073, owner 2026-11-17): the cleaned protocol of this file is the first released one, **native protocol version 1**, wire byte 1.
The two protocols that existed before are "version 1-dev" (task 0048 layout) and "version 2-dev" (task 0071); both are development versions, retired,
never released, not supported (last state in git: commit 28cb892; table in docs/native-protocol.md). A 1-dev HELLO carries the same byte 1 as the
released protocol and cannot be told apart; a 2-dev HELLO carries byte 2 and is refused (DEV_WIRE_VERSIONS).
"""
import struct
from dataclasses import dataclass

from . import callsign

VERSION = 1                                    # the released native protocol version (wire byte 1); "1-dev" / "2-dev" are the retired development versions, see the module docstring
DEV_WIRE_VERSIONS = (2,)                       # a HELLO with this byte is a retired development protocol (2-dev): ERROR E_VERSION "development protocol, retired" (when a released version 2 is defined, pick another byte or lift this)
MAX_INBOUND = 16384                            # longest frame payload the server accepts (a SEND carries at most 7902 + 12 + 10 bytes)

# client -> modem
HELLO, SEND, CANCEL, SET, GET, QUERY_LIMITS, QUERY_RX, QUERY_PEER, SUBSCRIBE = range(1, 10)
# modem -> client
HELLO_REPLY, RX_MESSAGE, TX_RESULT, STATUS, BUFFER, SETTING, LIMITS, RX_INFO, PEER_INFO = range(0x81, 0x8A)
ERROR = 0xFF

# ERROR codes
E_BAD_FRAME, E_NO_HELLO, E_VERSION, E_AUTH, E_BUSY, E_TOO_LONG, E_HELLO_TIMEOUT = range(1, 8)
# TX_RESULT result codes and reasons
DELIVERED, SENT, FAILED, EXPIRED, CANCELLED, REFUSED = range(6)
RESULT_NAMES = ("delivered", "sent", "failed", "expired", "cancelled", "refused")
R_NONE, R_TOO_LONG, R_QUEUE_FULL, R_BAD_DEST, R_EMPTY, R_DUPLICATE, R_UNREACHABLE, R_BAD_SOURCE = range(8)    # refused reasons; for 'failed' R_NONE = retries exhausted, R_UNREACHABLE = a ping found the station silent (task 0048 item 6)
# SEND flags: bit 2 a `source` str8 follows `dest` (task 0051); bit 3 urgent (priority 1); bit 4 `max_retries` u8 follows, bit 5 `deadline_ms` u32 follows (N7: defaults 3 / 0 are not sent)
F_RELIABLE, F_NO_AGGREGATE, F_SOURCE, F_URGENT, F_RETRIES, F_DEADLINE = 1, 2, 4, 8, 16, 32
DEFAULT_MAX_RETRIES = 3
# RX_MESSAGE flags (N5: no broadcast bit: broadcast = dest_hash 0xFFFF)
RXF_FOREIGN = 1                              # FOREIGN (task 0052): the burst was addressed to another station (receive filter off = monitor)
BROADCAST_HASH = 0xFFFF
QUEUE_FACTOR = 4                               # back-pressure: the server stops reading above QUEUE_FACTOR x max_burst_bytes queued (N2: stated here, not sent)
# STATUS events (SUBSCRIBE mask: bit = event code)
EV_TX_START, EV_TX_END, EV_CHANNEL_BUSY, EV_CHANNEL_FREE, EV_OVERLOAD, EV_PEER_RATE, EV_SETTING_CHANGED = range(1, 8)
# settings keys (SET / GET); SETTING status codes
K_MODE, K_POWER, K_BURST_BYTES, K_BURST_AIRTIME, K_MIN_ACK_DELAY, K_PROFILE, K_LOCAL_CALLS, K_RX_FILTER, K_HW_PROFILE, K_DECODE_MODEL = range(1, 11)     # K_LOCAL_CALLS (task 0051): n x str8 to the end of the value (no count, N11), 1..11 callsigns, the first is the primary; K_RX_FILTER (task 0052): u8 0 off = monitor (default), 1 on
PROFILES = ("fixed", "mobile", "auto")        # K_PROFILE value: index (0 fixed, 1 mobile, 2 auto = the default since task 0051); PROFILE_LEGACY = behaviour before task 0048
PROFILE_LEGACY = 0xFF
S_OK, S_BAD_ARGS, S_UNSUPPORTED, S_NO_DATA = 0, 1, 2, 3
AUTO, POWER_DEFAULT, NO_SNR, NO_AGE = 0xFF, 0x7F, -0x8000, 0xFFFFFFFF
MAX_LOCAL_CALLS = 11                           # primary + 10 aux


class ProtocolError(ValueError):
    pass


def valid_call(text):
    """Callsign syntax of tnc.callsign (task 0051): base 3-7 characters A-Z / 0-9, optional -SSID (0-15 or A-Z), upper case."""
    return callsign.valid(text)


def frame(t, payload=b""):
    if len(payload) >= 1 << 24:
        raise ProtocolError("payload too long")
    return bytes([t]) + len(payload).to_bytes(3, "big") + bytes(payload)


class Reader:
    """Byte stream -> frames. `feed(data)` buffers, `next()` returns one (type, payload) or None; raises ProtocolError when a frame
    announces more than `max_len` bytes (the stream cannot be trusted any more)."""

    def __init__(self, max_len=1 << 24):
        self.buf, self.max_len = bytearray(), max_len

    def feed(self, data):
        self.buf += data

    def next(self):
        if len(self.buf) < 4:
            return None
        n = int.from_bytes(self.buf[1:4], "big")
        if n > self.max_len:
            raise ProtocolError(f"frame of {n} bytes")
        if len(self.buf) < 4 + n:
            return None
        t, p = self.buf[0], bytes(self.buf[4:4 + n])
        del self.buf[:4 + n]
        return t, p


def _take(p, fmt):
    n = struct.calcsize(fmt)
    if len(p) < n:
        raise ProtocolError("short payload")
    return struct.unpack(fmt, p[:n]), p[n:]


def _s(b):
    """length-prefixed bytes field"""
    if len(b) > 255:
        raise ProtocolError("field too long")
    return bytes([len(b)]) + bytes(b)


def _unS(p):
    if not p or len(p) < 1 + p[0]:
        raise ProtocolError("short field")
    return bytes(p[1:1 + p[0]]), p[1 + p[0]:]


def snr_code(db):
    return NO_SNR if db is None or db != db else max(-32767, min(32767, round(db * 10)))


def snr_db(code):
    return None if code == NO_SNR else code / 10.0


def us(t):
    return 0 if t is None else max(0, int(round(t * 1e6)))


# ---------------------------------------------------------------- K_DECODE_MODEL (task 0071)
def pack_decode_model(c0_s, c1_s_per_bit, c2_s_per_symbol, k, m_s):
    """Value of K_DECODE_MODEL: 7 x u32 = 28 bytes = c0 in ns, c1 in ps per bit, c2 in ns per symbol for 28.3 / 14.15 / 7.08 ksym/s, k in 1/1000, m in us.
    No floor field since task 0072 (the ACK start floor is TA/2; the user-visible floor is key 5). Ranges: tnc.limits (the server validates)."""
    c2 = tuple(c2_s_per_symbol)
    if len(c2) != 3:
        raise ProtocolError("c2 needs three values")
    q = lambda v, f: min(0xFFFFFFFE, max(0, int(round(v * f))))      # noqa: E731
    return struct.pack(">IIIIIII", q(c0_s, 1e9), q(c1_s_per_bit, 1e12), *(q(v, 1e9) for v in c2), q(k, 1e3), q(m_s, 1e6))


def unpack_decode_model(p):
    """-> (c0_s, c1_s_per_bit, (c2 x 3 in s per symbol), k, m_s)."""
    if len(p) != 28:
        raise ProtocolError("K_DECODE_MODEL value is 28 bytes")
    v = struct.unpack(">IIIIIII", p)
    return (v[0] / 1e9, v[1] / 1e12, tuple(x / 1e9 for x in v[2:5]), v[5] / 1e3, v[6] / 1e6)


# ---------------------------------------------------------------- client -> modem
def pack_hello(name, token="", version=VERSION):
    """`version` = the highest protocol version the client speaks (wire byte)."""
    return frame(HELLO, bytes([version]) + _s(name.encode()) + _s(token.encode() if isinstance(token, str) else token))


def unpack_hello(p):
    (ver,), p = _take(p, ">B")
    name, p = _unS(p)
    token, p = _unS(p)
    return ver, name.decode("utf-8", "replace"), token


def pack_send(msg_id, dest, data, reliable=True, priority=0, deadline_ms=0, no_aggregate=False, max_retries=DEFAULT_MAX_RETRIES, source=""):
    """msg_id u32, flags u8, dest str8, [source str8], [max_retries u8], [deadline_ms u32], payload. The optional fields are present only when their flag bit
    is set: `source` when given, `max_retries` when not the default 3, `deadline_ms` when not 0, urgent (priority > 0) is a flag bit (N7)."""
    fl = ((F_RELIABLE if reliable else 0) | (F_NO_AGGREGATE if no_aggregate else 0) | (F_SOURCE if source else 0) | (F_URGENT if priority else 0) |
          (F_RETRIES if max_retries != DEFAULT_MAX_RETRIES else 0) | (F_DEADLINE if deadline_ms else 0))
    return frame(SEND, struct.pack(">IB", msg_id, fl) + _s(dest.encode("ascii")) + (_s(source.encode("ascii")) if source else b"") +
                 (bytes([max_retries]) if fl & F_RETRIES else b"") + (struct.pack(">I", deadline_ms) if fl & F_DEADLINE else b"") + bytes(data))


@dataclass
class Send:
    msg_id: int
    dest: str
    data: bytes
    reliable: bool
    no_aggregate: bool
    priority: int              # 0 normal, 1 urgent
    max_retries: int
    deadline_ms: int
    source: str = ""           # local callsign that sends it, '' = the primary


def unpack_send(p):
    (mid, fl), p = _take(p, ">IB")
    d, p = _unS(p)
    src = b""
    if fl & F_SOURCE:
        src, p = _unS(p)
    retries, dl = DEFAULT_MAX_RETRIES, 0
    if fl & F_RETRIES:
        (retries,), p = _take(p, ">B")
    if fl & F_DEADLINE:
        (dl,), p = _take(p, ">I")
    return Send(mid, d.decode("ascii", "replace"), bytes(p), bool(fl & F_RELIABLE), bool(fl & F_NO_AGGREGATE), 1 if fl & F_URGENT else 0, retries, dl,
                src.decode("ascii", "replace"))


def pack_cancel(msg_id):
    return frame(CANCEL, struct.pack(">I", msg_id))


def unpack_cancel(p):
    return _take(p, ">I")[0][0]


def pack_set(key, value):
    return frame(SET, bytes([key]) + bytes(value))


def pack_get(key):
    return frame(GET, bytes([key]))


def pack_query_peer(call):
    return frame(QUERY_PEER, _s(call.encode("ascii")))


def pack_subscribe(mask):
    return frame(SUBSCRIBE, bytes([mask & 0xFF]))      # u8: events 1..7 (N10)


# ---------------------------------------------------------------- modem -> client
@dataclass
class Hello:
    """HELLO_REPLY (N1-N4, N11): the version in use (the lower of both highest versions) and the local callsigns with SSID, primary first, to the end of
    the frame. The limits come in LIMITS, sent by the server right after HELLO_REPLY. The server's own highest version is not sent: a client has no use
    for it (it speaks the negotiated one)."""
    version: int
    local_calls: tuple = ()

    @property
    def callsign(self):
        """The station's source callsign on the air = the base of the primary (N3)."""
        return self.local_calls[0].split("-")[0] if self.local_calls else ""


def pack_calls(calls):
    """LOCAL_CALLS value / HELLO_REPLY body: n x str8 to the end (no count, N11)."""
    return b"".join(_s(c.encode("ascii")) for c in calls)


def unpack_calls(p):
    out = []
    while p:
        c, p = _unS(p)
        out.append(c.decode("ascii", "replace"))
    return tuple(out)


def pack_hello_reply(h):
    return frame(HELLO_REPLY, bytes([h.version]) + pack_calls(h.local_calls))


def unpack_hello_reply(p):
    (v,), p = _take(p, ">B")
    return Hello(v, unpack_calls(p))


@dataclass
class RxMessage:
    source: str
    data: bytes
    snr_db: float
    mode: int
    rate: int
    seq: int
    t: float                   # end of the burst, seconds on the link clock
    dest: str = ""             # local callsign addressed (with SSID); '' = the station as a whole (task 0051)
    foreign: bool = False      # task 0052: addressed to another station (only with the receive filter off); `dest` is then empty, `dest_hash` tells whom
    dest_hash: int = 0         # task 0052: destination hash of the burst (frame v1 bytes 9-10; 0xFFFF broadcast), always present

    @property
    def broadcast(self):
        return self.dest_hash == BROADCAST_HASH


def pack_rx_message(source, data, snr, mode, rate, seq, t, dest="", foreign=False, dest_hash=0):
    """flags (bit 0 foreign), snr, mode, rate, seq, t_end, dest_hash u16 (task 0052: after t_end), source str8 (with SSID when the sender used one),
    dest str8 (task 0051), payload."""
    return frame(RX_MESSAGE, struct.pack(">BhBBHQH", (RXF_FOREIGN if foreign else 0), snr_code(snr), mode, rate,
                                         seq & 0xFFFF, us(t), dest_hash & 0xFFFF) +
                 _s(source.encode()) + _s(dest.encode()) + bytes(data))


def unpack_rx_message(p):
    (fl, snr, mode, rate, seq, t, dh), p = _take(p, ">BhBBHQH")
    src, p = _unS(p)
    dest, p = _unS(p)
    return RxMessage(src.decode(), bytes(p), snr_db(snr), mode, rate, seq, t / 1e6, dest.decode(), bool(fl & RXF_FOREIGN), dh)


@dataclass
class TxResult:
    msg_id: int
    result: int                # DELIVERED .. REFUSED
    reason: int
    retries: int
    snr_db: float              # last SNR report of the receiver, None if none
    mode: int
    rate: int
    air_s: float               # air time of the exchange(s) the message rode in
    t: float                   # time the result was known (link clock)

    @property
    def name(self):
        return RESULT_NAMES[self.result] if self.result < len(RESULT_NAMES) else f"result{self.result}"


def pack_tx_result(msg_id, result, reason=0, retries=0, snr=None, mode=AUTO, rate=AUTO, air_s=0.0, t=0.0):
    return frame(TX_RESULT, struct.pack(">IBBBhBBIQ", msg_id, result, reason, min(255, retries), snr_code(snr), mode, rate, round(air_s * 1000), us(t)))


def unpack_tx_result(p):
    (mid, res, reason, retries, snr, mode, rate, air, t), _ = _take(p, ">IBBBhBBIQ")
    return TxResult(mid, res, reason, retries, snr_db(snr), mode, rate, air / 1000.0, t / 1e6)


def pack_status(event, arg=0, t=0.0):
    return frame(STATUS, struct.pack(">BBQ", event, arg, us(t)))


def unpack_status(p):
    (ev, arg, t), _ = _take(p, ">BBQ")
    return ev, arg, t / 1e6


def pack_buffer(n):
    return frame(BUFFER, struct.pack(">I", n))


def unpack_buffer(p):
    return _take(p, ">I")[0][0]


def pack_setting(key, status, value=b""):
    return frame(SETTING, bytes([key, status]) + bytes(value))


def unpack_setting(p):
    (k, st), p = _take(p, ">BB")
    return k, st, bytes(p)


@dataclass
class Limits:
    max_frame: int
    max_burst_bytes: int
    max_burst_airtime_ms: int
    min_ack_delay_ms: int
    queued: int
    hw_profile: str = "protocol"     # str8 (task 0053 item 3); the back-pressure limit is 4 x max_burst_bytes (N2), not sent


def pack_limits(lim):
    return frame(LIMITS, struct.pack(">HHHHI", lim.max_frame, lim.max_burst_bytes, lim.max_burst_airtime_ms, lim.min_ack_delay_ms,
                                     lim.queued) + _s(lim.hw_profile.encode()))


def unpack_limits(p):
    v, rest = _take(p, ">HHHHI")
    return Limits(*v, _unS(rest)[0].decode("ascii", "replace"))


def pack_rx_info(status, snr=None, mode=AUTO, rate=AUTO, seq=0, t=0.0):
    return frame(RX_INFO, struct.pack(">BhBBHQ", status, snr_code(snr), mode, rate, seq & 0xFFFF, us(t)))


def unpack_rx_info(p):
    (st, snr, mode, rate, seq, t), _ = _take(p, ">BhBBHQ")
    return None if st != S_OK else {"snr_db": snr_db(snr), "mode": mode, "rate": rate, "seq": seq, "t": t / 1e6}


def pack_peer_info(status, mode=AUTO, rate=AUTO, snr_est=None, last_snr=None, age_ms=NO_AGE):
    return frame(PEER_INFO, struct.pack(">BBBhhI", status, mode, rate, snr_code(snr_est), snr_code(last_snr), age_ms))


def unpack_peer_info(p):
    (st, mode, rate, est, last, age), _ = _take(p, ">BBBhhI")
    return None if st != S_OK else {"mode": mode, "rate": rate, "snr_est_db": snr_db(est), "last_snr_db": snr_db(last),
                                    "age_s": None if age == NO_AGE else age / 1000.0}


def pack_error(code, text=""):
    return frame(ERROR, bytes([code]) + text.encode()[:200])


def unpack_error(p):
    (c,), p = _take(p, ">B")
    return c, p.decode("utf-8", "replace")
