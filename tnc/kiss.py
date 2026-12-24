# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""KISS framing (task 0037): streaming decoder and encoder, standard library only.

A KISS frame is FEND | byte0 | data (escaped) | FEND. byte0 = port (high nibble) and command (low nibble); the single
byte 0xFF is the command RETURN. Escapes: FEND in the data -> FESC TFEND, FESC -> FESC TFESC.

Decoder rules (all bounded: memory and work per input byte are constant, one frame buffer of at most `max_len` bytes):
- bytes before the first FEND and bytes after an error up to the next FEND are garbage and ignored;
- consecutive FENDs (empty frames) are ignored;
- an invalid escape (FESC followed by anything but TFEND / TFESC) or an FESC directly before FEND drops that frame;
- a frame longer than `max_len` (data bytes after unescaping, byte0 included) is dropped as a whole;
- a frame with an unknown command (not 0-6, 0xFF) is delivered (cmd kept, `known` False): policy is the caller's;
- partial reads: any split of the stream gives the same frames.
Counters in `Decoder.stats`: frames, empty, bad_escape, too_long, garbage_bytes.
"""
from collections import namedtuple

FEND, FESC, TFEND, TFESC = 0xC0, 0xDB, 0xDC, 0xDD
CMD_DATA, CMD_TXDELAY, CMD_PERSIST, CMD_SLOTTIME, CMD_TXTAIL, CMD_FULLDUPLEX, CMD_SETHARDWARE, CMD_RETURN = 0, 1, 2, 3, 4, 5, 6, 0xFF
KNOWN_COMMANDS = (0, 1, 2, 3, 4, 5, 6, 0xFF)
MAX_LEN = 8192          # default maximum of a decoded frame including byte0: the largest frame the TNC can take is 7902 bytes (tnc.limits.ABSOLUTE_MAX_FRAME)

Frame = namedtuple("Frame", "port cmd data")


def known(frame):
    return frame.cmd in KNOWN_COMMANDS


def escape(data):
    """Escaped data bytes (no FEND delimiters)."""
    return bytes(data).replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc")


def encode(data=b"", port=0, cmd=CMD_DATA):
    """One complete KISS frame (FEND ... FEND). cmd 0xFF (RETURN) is the single byte 0xFF. Raises ValueError for port > 15 or cmd not in 0-15/0xFF."""
    if cmd == CMD_RETURN:
        return bytes([FEND, 0xFF, FEND])
    if not 0 <= port <= 15 or not 0 <= cmd <= 15:
        raise ValueError("port and command are 4-bit values")
    return bytes([FEND, port << 4 | cmd]) + escape(data) + bytes([FEND])


def unescape(body):
    """Inverse of escape(); None on an invalid escape."""
    out, i, n = bytearray(), 0, len(body)
    while i < n:
        b = body[i]
        if b == FESC:
            i += 1
            if i >= n or body[i] not in (TFEND, TFESC):
                return None
            out.append(FEND if body[i] == TFEND else FESC)
        elif b == FEND:
            return None
        else:
            out.append(b)
        i += 1
    return bytes(out)


class Decoder:
    """Streaming KISS decoder: feed(bytes) -> list of Frame (port, cmd, data)."""

    def __init__(self, max_len=MAX_LEN):
        self.max_len = int(max_len)
        self.buf = bytearray()
        self.in_frame = False      # after a FEND, collecting
        self.esc = False
        self.bad = False           # current frame is broken: skip to the next FEND
        self.stats = dict(frames=0, empty=0, bad_escape=0, too_long=0, garbage_bytes=0)

    def _end(self, out):
        if self.bad:
            pass
        elif self.esc:
            self.stats["bad_escape"] += 1       # FESC directly before FEND
        elif not self.buf:
            if self.in_frame:
                self.stats["empty"] += 1
        else:
            b0 = self.buf[0]
            if b0 == 0xFF:
                out.append(Frame(0, CMD_RETURN, bytes(self.buf[1:])))
            else:
                out.append(Frame(b0 >> 4, b0 & 15, bytes(self.buf[1:])))
            self.stats["frames"] += 1
        self.buf.clear()
        self.esc = self.bad = False
        self.in_frame = True

    def feed(self, chunk):
        out = []
        for b in bytes(chunk):
            if b == FEND:
                self._end(out)
            elif not self.in_frame or self.bad:
                self.stats["garbage_bytes"] += 1
            elif self.esc:
                self.esc = False
                if b == TFEND:
                    self._put(FEND)
                elif b == TFESC:
                    self._put(FESC)
                else:
                    self.stats["bad_escape"] += 1
                    self.bad = True
                    self.buf.clear()
            elif b == FESC:
                self.esc = True
            else:
                self._put(b)
        return out

    def _put(self, b):
        if len(self.buf) >= self.max_len:
            self.stats["too_long"] += 1
            self.bad = True
            self.buf.clear()
        else:
            self.buf.append(b)
