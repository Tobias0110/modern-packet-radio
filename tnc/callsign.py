# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Callsigns with SSIDs and the on-air address (task 0051 item 2; task 0093 A: the SSID is part of the address, docs/native-interface.md section 8;
ARDOP host spec Rev 0.2, MYCALL).

A callsign is a base of 3-7 characters A-Z / 0-9 with an optional `-SSID`: 0-15 numeric or one letter A-Z (`-0` = no SSID). **Each SSID is an
individual station on the air (owner, 2026-12-15):** the canonical full call `address(text)` (base, plus `-SSID` when the SSID is not 0) is what
is hashed (frame v1 destination), keyed (rate book, aggregator queue, rate-start state, heard bursts) and compared. The sender's SSID travels as
its code in frame v1 header byte 19; the base alone is the legal identification in the source field (ADR 0008, `base_call`).
SSID code, one byte: 0 none, 1-15 numeric, 16-41 = A-Z (`-1` and `-A` are different values); above 41 invalid (bits 6-7 are always 0).

    parse("OE3XYZ-B") -> ("OE3XYZ", 17);  format_call("OE3XYZ", 17) -> "OE3XYZ-B";  base_call("oe3xyz-b") -> "OE3XYZ"
    address("oe3xyz-0") -> "OE3XYZ";  address("oe3xyz-b") -> "OE3XYZ-B";  split("OE3XYZ-B") -> ("OE3XYZ", 17)
The kind-3 item prefix of task 0051 (`encode_item` / `decode_item`) is removed (task 0093 A.6); item kind 3 stays reserved.
"""
import re

MAX_SSID_CODE = 41                                   # 1-15 numeric, 16-41 = A-Z
CALL_RE = re.compile(r"^([A-Z0-9]{3,7})(?:-(0|[1-9]|1[0-5]|[A-Z]))?$")
_SSID_TAIL = re.compile(r"-(?:\d{1,2}|[A-Z])$")
_NUM_TAIL = re.compile(r"^(.+)-(\d{1,2})$")


def ssid_code(text):
    """'' / '0' -> 0, '1'..'15' -> 1..15, 'A'..'Z' -> 16..41."""
    if text in ("", "0"):
        return 0
    return int(text) if text.isdigit() else 16 + ord(text) - ord("A")


def ssid_text(code):
    """code -> '' (none), '1'..'15' or 'A'..'Z'; ValueError above 41."""
    if not 0 <= code <= MAX_SSID_CODE:
        raise ValueError(f"SSID code {code} outside 0..{MAX_SSID_CODE}")
    return "" if code == 0 else str(code) if code <= 15 else chr(ord("A") + code - 16)


def parse(text):
    """'CALL' / 'CALL-SSID' -> (base, ssid code); ValueError for anything the syntax does not allow (upper case only)."""
    m = CALL_RE.fullmatch(text or "")
    if not m:
        raise ValueError(f"not a valid callsign: {text!r}")
    return m.group(1), ssid_code(m.group(2) or "")


def valid(text):
    return CALL_RE.fullmatch(text or "") is not None


def format_call(base, code=0):
    s = ssid_text(code)
    return f"{base}-{s}" if s else base


def normalize(text):
    """Canonical text of a valid callsign (`-0` removed)."""
    return format_call(*parse(text))


def base_call(text):
    """'oe3xyz-b' -> 'OE3XYZ' (numeric or letter SSID removed, upper case; no syntax check). The legal identification (frame v1 source
    field, ADR 0008); never a key or a hash since task 0093 (use `address`)."""
    return _SSID_TAIL.sub("", (text or "").strip().upper())


def address(text):
    """Canonical full call (task 0093 A.1): upper-case base, plus '-' and the SSID in the form of `ssid_text` when its code is not 0 ('-0' and
    '-00' are no SSID, '-05' is '-5'). Everything that hashes, keys or compares calls uses it. No syntax check (next hops of AX.25 frames and
    aliases are any text): text that is not a valid callsign is only stripped, upper-cased and has a numeric '-0' tail removed."""
    t = (text or "").strip().upper()
    if valid(t):
        return normalize(t)
    m = _NUM_TAIL.fullmatch(t)
    if m:
        n = int(m.group(2))
        return m.group(1) if n == 0 else f"{m.group(1)}-{n}"
    return t


def split(text):
    """Full call -> (base for the frame v1 source field, SSID code for header byte 19). A text that is not a valid callsign (test names,
    aliases outside the syntax) is (address(text), 0): it is sent as it is with no SSID."""
    a = address(text)
    return parse(a) if valid(a) else (a, 0)
