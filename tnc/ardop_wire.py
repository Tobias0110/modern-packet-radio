# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Framing of the ARDOP host interface over TCP (task 0049), implemented from the public host interface spec only (Rev 0.2, 2017-10-15,
Appendix E "TCPIP interface", section 7.0), no ARDOP code. Which variant is implemented and why: docs/ardop-profile.md section 1.

Command port (the spec's TCP interface has no CRC and no "RDY"):
    host -> TNC   `C:` + text + CR           (the prefix is optional here, see parse_command; names are case-insensitive)
    TNC -> host   `c:` + text + CR           reply to every command and every notification (NEWSTATE, BUFFER, CONNECTED, ...)
Data port (= command port + 1), binary:
    host -> TNC   `D:` + count (2 bytes, big endian, 1 .. 65535) + data               no reply (flow control is the BUFFER notification)
    TNC -> host   `d:` + count (2 bytes, big endian) + tag (`ARQ` / `FEC` / `ERR` / `IDF`) + data
The spec does not say whether the count of a `d:` frame includes the 3 tag bytes. COUNT_INCLUDES_TAG = True: count = 3 + len(data), i.e. the number of bytes after the
count field (the reading that lets a client skip a frame without knowing the tag). One constant to change after a trace of a real client (docs/ardop-profile.md section 6).
"""
COUNT_INCLUDES_TAG = True
MAX_LINE = 4096                                      # longer command lines are refused (FAULT) and dropped
MAX_COUNT = 0xFFFF
TAGS = ("ARQ", "FEC", "ERR", "IDF")


def encode_reply(text, prefix=True):
    """Text of a reply or notification -> bytes on the wire ('c:' + text + CR; without the prefix for the plain dialect, see is_plain)."""
    return (b"c:" if prefix else b"") + text.encode("ascii", "replace") + b"\r"


def is_plain(line):
    """The dialect of a host program, decided by its first command line: the spec's TCP variant (Appendix E) has `C:` in front of every command and `c:` in
    front of every reply; Pat v1.0.1 (and, going by its code path, other programs written against the original ARDOP TNCs) sends and expects the bare text.
    A first line without the `C:` prefix = plain dialect (docs/ardop-profile.md section 8)."""
    return line[:2] not in (b"C:", b"c:")


def encode_data(tag, data, plain=False):
    """d: frame (plain dialect: without the `d:`); ValueError if tag unknown or the payload does not fit the 16-bit count (callers cut at 65000)."""
    if tag not in TAGS:
        raise ValueError(f"unknown tag {tag!r}")
    n = len(data) + (len(tag) if COUNT_INCLUDES_TAG else 0)
    if not 1 <= n <= MAX_COUNT:
        raise ValueError("data frame length out of range")
    return (b"" if plain else b"d:") + n.to_bytes(2, "big") + tag.encode("ascii") + bytes(data)


class LineReader:
    """Splits the command port's byte stream into lines at CR; an LF directly after a CR (CRLF) or at the start of a line is dropped. A line longer than
    MAX_LINE is dropped up to the next CR and reported as None (the caller answers FAULT)."""

    def __init__(self):
        self.buf, self.skipping = bytearray(), False

    def feed(self, data):
        out = []
        for b in data:
            if b == 0x0D:
                line, self.buf = bytes(self.buf), bytearray()
                out.append(None if self.skipping else line)
                self.skipping = False
            elif b == 0x0A and not self.buf:
                continue
            elif not self.skipping:
                self.buf.append(b)
                if len(self.buf) > MAX_LINE:
                    self.buf, self.skipping = bytearray(), True
        return out


def parse_command(line):
    """Raw line -> (NAME upper case, argument string stripped, original text) or None for an empty line. `C:` / `c:` in front is accepted and removed, so is
    its absence (the spec's examples have it; a client that leaves it out is answered the same way). Raises ValueError for non-ASCII text."""
    text = line.decode("ascii").strip()
    if text[:2] in ("C:", "c:"):
        text = text[2:].strip()
    if not text:
        return None
    name, _, arg = text.partition(" ")
    return name.upper(), arg.strip(), text


class DataReader:
    """Frames of the data port, host to TNC: `D:` + 2-byte count + data. Bytes that do not start a frame are skipped (resync on the next `D:`) and counted
    in `skipped`; the caller reports it."""

    def __init__(self):
        self.buf, self.skipped, self.plain = bytearray(), 0, False

    def feed(self, data):
        self.buf += data
        out = []
        while self.plain:                                  # plain dialect: 2-byte count + data, no `D:` (nothing to resync on)
            if len(self.buf) < 2:
                return out
            n = int.from_bytes(self.buf[:2], "big")
            if n == 0:
                del self.buf[:2]
                out.append(None)
                continue
            if len(self.buf) < 2 + n:
                return out
            out.append(bytes(self.buf[2:2 + n]))
            del self.buf[:2 + n]
        while True:
            i = self.buf.find(b"D:")
            if i < 0:
                keep = 1 if self.buf.endswith(b"D") else 0
                self.skipped += len(self.buf) - keep
                del self.buf[:len(self.buf) - keep]
                return out
            if i:
                self.skipped += i
                del self.buf[:i]
            if len(self.buf) < 4:
                return out
            n = int.from_bytes(self.buf[2:4], "big")
            if n == 0:
                self.skipped += 4
                del self.buf[:4]
                out.append(None)                     # a zero count: reported, no data
                continue
            if len(self.buf) < 4 + n:
                return out
            out.append(bytes(self.buf[4:4 + n]))
            del self.buf[:4 + n]
