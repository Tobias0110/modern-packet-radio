# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""AX.25 frame header parser and builder (task 0037), standard library only. Never raises on input bytes: parse() returns None
(check() says why) for anything malformed. Work is bounded by the 7-byte address fields (at most 10) and the input length.

Frame (no flags / FCS, as in KISS): destination(7) source(7) [digipeaters(7) ... up to 8] control(1 or 2) [PID(1)] [info].
Address byte 6: bit 0 = end of address field, bits 1-4 SSID, bits 5-6 reserved (normally 1), bit 7 = C bit (destination and
source) or H "has been repeated" bit (digipeaters). Bytes 0-5: callsign characters shifted left by one.
Control classes: I (bit 0 = 0), S (bits 1-0 = 01: RR, RNR, REJ, SREJ), U (bits 1-0 = 11). Modulo 8: one control byte;
modulo 128 (the caller says so, it cannot be seen in the frame): I and S have two control bytes.
PID follows control in I and UI frames only (a missing PID is an error); everything after is info (`info_len`).

next_hop(frame): the radio-level next hop = first digipeater whose H bit is not set, else the destination (text 'CALL-SSID').
is_broadcast(frame): UI frames, plus frames to the typical broadcast destinations in BROADCAST_DESTS / APRS tocalls (AP*, GPS...).
"""
from dataclasses import dataclass, field

MAX_DIGIS = 8
U_TYPES = {0x2F: "SABM", 0x6F: "SABME", 0x43: "DISC", 0x0F: "DM", 0x63: "UA", 0x87: "FRMR", 0x03: "UI", 0xAF: "XID", 0xE3: "TEST"}
U_CODES = {v: k for k, v in U_TYPES.items()}
S_TYPES = {0: "RR", 1: "RNR", 2: "REJ", 3: "SREJ"}
S_CODES = {v: k for k, v in S_TYPES.items()}
# destinations that mean "everybody" (no link, no acknowledgement): generic ham / BBS usage and APRS tocall classes. Callsign without SSID.
BROADCAST_DESTS = frozenset({"CQ", "QST", "BEACON", "ID", "ALL", "MAIL", "NODES", "TEST", "RELAY", "GPS", "DGPS", "SPC", "SYM",
                             "BLN", "NTS", "ARES", "SKYWRN", "DX", "DXALERT", "WX", "WIDE"})
# APRS tocalls: "APRS" and AP + 4 characters whose third character is not a digit (APDW17, APT314; a real call like AP2ABC is not matched)


@dataclass
class Address:
    call: str
    ssid: int = 0
    bit7: bool = False        # C bit (destination / source) or H bit (digipeater)
    reserved: int = 3         # bits 5-6

    @property
    def text(self):
        return self.call if self.ssid == 0 else f"{self.call}-{self.ssid}"


@dataclass
class Frame:
    dest: Address
    src: Address
    digis: list = field(default_factory=list)
    modulo: int = 8
    kind: str = ""            # 'I', 'S', 'U'
    subtype: str = ""         # I: 'I'; S: RR/RNR/REJ/SREJ; U: SABM ... or '?' for an unknown U control byte
    control: int = 0          # first control byte (second one in control2)
    control2: int = 0
    ns: int = None
    nr: int = None
    pf: bool = False
    pid: int = None
    info_len: int = 0
    header_len: int = 0       # bytes before the info field
    length: int = 0
    command: bool = None      # True command, False response, None for AX.25 v1 (C bits equal)

    @property
    def n_digis_unused(self):
        return sum(not d.bit7 for d in self.digis)

    @property
    def path(self):
        return [d.text + ("*" if d.bit7 else "") for d in self.digis]


def _address(b):
    chars = bytes(c >> 1 for c in b[:6])
    if any(c < 0x20 or c > 0x7E for c in chars):
        return None
    call = chars.decode("ascii").rstrip(" ")
    if not call or not call.isalnum():
        return None
    return Address(call, b[6] >> 1 & 15, bool(b[6] & 0x80), b[6] >> 5 & 3)


def _parse(frame, modulo):
    f = bytes(frame)
    if modulo not in (8, 128):
        return None, "modulo must be 8 or 128"
    n = len(f)
    if n < 15:
        return None, "shorter than two address fields and a control byte"
    addrs, i = [], 0
    while True:
        if i + 7 > n:
            return None, "address field truncated or end bit missing"
        a = _address(f[i:i + 7])
        if a is None:
            return None, "invalid callsign character"
        addrs.append(a)
        end = f[i + 6] & 1
        i += 7
        if end:
            break
        if len(addrs) >= 2 + MAX_DIGIS:
            return None, "more than 8 digipeaters or end bit missing"
    if len(addrs) < 2:
        return None, "fewer than two address fields"
    if i >= n:
        return None, "no control field"
    c = f[i]
    fr = Frame(addrs[0], addrs[1], addrs[2:], modulo, control=c, length=n)
    d, s = addrs[0].bit7, addrs[1].bit7
    fr.command = True if d and not s else False if s and not d else None
    i += 1
    two = modulo == 128 and (c & 1) == 0 or modulo == 128 and (c & 3) == 1
    if two:
        if i >= n:
            return None, "control field truncated (modulo 128)"
        fr.control2 = f[i]
        i += 1
    if c & 1 == 0:
        fr.kind, fr.subtype = "I", "I"
        if two:
            fr.ns, fr.nr, fr.pf = c >> 1, fr.control2 >> 1, bool(fr.control2 & 1)
        else:
            fr.ns, fr.nr, fr.pf = c >> 1 & 7, c >> 5, bool(c & 0x10)
    elif c & 3 == 1:
        fr.kind, fr.subtype = "S", S_TYPES[c >> 2 & 3]
        if two:
            fr.nr, fr.pf = fr.control2 >> 1, bool(fr.control2 & 1)
        else:
            fr.nr, fr.pf = c >> 5, bool(c & 0x10)
    else:
        fr.kind, fr.subtype, fr.pf = "U", U_TYPES.get(c & 0xEF, "?"), bool(c & 0x10)
    if fr.kind == "I" or fr.subtype == "UI":
        if i >= n:
            return None, "PID missing"
        fr.pid = f[i]
        i += 1
    fr.header_len, fr.info_len = i, n - i
    return fr, None


def parse(frame, modulo=8):
    """Frame (see module docstring) or None if malformed."""
    try:
        return _parse(frame, modulo)[0]
    except Exception:           # defensive: never crash on input
        return None


def check(frame, modulo=8):
    """None if the frame parses, else a short reason."""
    try:
        return _parse(frame, modulo)[1]
    except Exception as e:      # pragma: no cover
        return f"internal error {e!r}"


def _as_frame(frame, modulo=8):
    return frame if isinstance(frame, Frame) else parse(frame, modulo)


def next_hop(frame, modulo=8):
    """'CALL-SSID' of the first digipeater whose has-been-repeated bit is not set, else of the destination; None if malformed."""
    fr = _as_frame(frame, modulo)
    if fr is None:
        return None
    for d in fr.digis:
        if not d.bit7:
            return d.text
    return fr.dest.text


def is_broadcast(frame, modulo=8, ui_is_broadcast=True):
    """True for frames that have no link partner: UI frames (ui_is_broadcast), destinations in BROADCAST_DESTS (SSID ignored)
    and APRS tocalls (APRS, APxxxx). False for malformed frames."""
    fr = _as_frame(frame, modulo)
    if fr is None:
        return False
    if ui_is_broadcast and fr.subtype == "UI":
        return True
    c = fr.dest.call
    return c in BROADCAST_DESTS or c == "APRS" or c.startswith(("GPS", "SPC", "SYM")) or (len(c) == 6 and c.startswith("AP") and not c[2].isdigit())


# ---------------------------------------------------------------- builder (tests, synthetic traffic)
def addr_bytes(text, bit7=False, last=False, reserved=3):
    """7 address bytes for 'CALL-SSID' (a trailing '*' sets the H bit)."""
    if text.endswith("*"):
        text, bit7 = text[:-1], True
    call, _, ssid = text.partition("-")
    b = bytearray((ord(ch) << 1) for ch in call.upper().ljust(6)[:6])
    b.append(int(ssid or 0) << 1 & 0x1E | reserved << 5 | (0x80 if bit7 else 0) | (1 if last else 0))
    return bytes(b)


def build(dest, src, digis=(), control=0x03, control2=None, pid=None, info=b"", command=True):
    """Raw frame: addresses, control byte(s), optional PID, info. command=True sets the C bit on the destination, False on the source, None neither."""
    adr = [addr_bytes(dest, bit7=command is True), addr_bytes(src, bit7=command is False)] + [addr_bytes(d) for d in digis]
    adr[-1] = adr[-1][:6] + bytes([adr[-1][6] | 1])
    out = b"".join(adr) + bytes([control])
    if control2 is not None:
        out += bytes([control2])
    if pid is not None:
        out += bytes([pid])
    return out + bytes(info)


def ui(dest, src, info=b"", digis=(), pid=0xF0, pf=False, command=True):
    return build(dest, src, digis, 0x03 | 0x10 * pf, None, pid, info, command)


def i_frame(dest, src, ns, nr, info=b"", digis=(), pf=False, pid=0xF0, modulo=8, command=True):
    if modulo == 8:
        return build(dest, src, digis, ns << 1 & 0x0E | nr << 5 & 0xE0 | 0x10 * pf, None, pid, info, command)
    return build(dest, src, digis, ns << 1 & 0xFE, nr << 1 & 0xFE | pf, pid, info, command)


def s_frame(dest, src, subtype, nr, digis=(), pf=False, modulo=8, command=True):
    code = S_CODES[subtype] << 2 | 1
    if modulo == 8:
        return build(dest, src, digis, code | nr << 5 & 0xE0 | 0x10 * pf, None, None, b"", command)
    return build(dest, src, digis, code, nr << 1 & 0xFE | pf, None, b"", command)


def u_frame(dest, src, subtype, digis=(), pf=False, info=b"", command=True):
    pid = 0xF0 if subtype == "UI" else None
    return build(dest, src, digis, U_CODES[subtype] | 0x10 * pf, None, pid, info, command)
