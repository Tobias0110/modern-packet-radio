# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""I2S frame file of the stage-B bench (task 0075 item 4): reader and writer in Python, the same layout as cpp/tools/i2s_file.h (specification:
docs/hardware/i2s-file-format.md). A 64-byte little-endian header, then frames of two 32-bit words (slot 0, slot 1), as ALSA S32_LE delivers them.

    write_frames(path, iq, rate_hz, order="iq", fmt="s32msb", flags=0, first_frame=0)   complex array in [-1, 1) -> file
    read_file(path) -> (header dict, int32 array of shape (frames, 2), the words as stored)
    to_complex(words, hdr, order=None, conj=False) -> complex128 in [-1, 1) (the same conversion as cpp/tools/stageb_convert.cpp)
"""
import struct

import numpy as np

MAGIC = b"I2SF"
VERSION = 1
HEADER_BYTES = 64
ORDERS = {"iq": 0, "qi": 1}
FORMATS = {"s32msb": 0, "s24low": 1}
FLAG_SLAVE, FLAG_GAPS = 1, 2
_LAYOUT = "<4sHHIBBBBQQQII16x"   # magic, version, header_bytes, rate, slot_bits, order, format, flags, first_frame, frame_count, start_ns, overruns, period
assert struct.calcsize(_LAYOUT) == HEADER_BYTES


def encode_header(rate_hz, order="iq", fmt="s32msb", flags=0, first_frame=0, frame_count=0, start_time_ns=0, overruns=0, period_frames=0, slot_bits=32):
    return struct.pack(_LAYOUT, MAGIC, VERSION, HEADER_BYTES, rate_hz, slot_bits, ORDERS[order], FORMATS[fmt], flags, first_frame, frame_count,
                       start_time_ns, overruns, period_frames)


def decode_header(b):
    (magic, ver, hdr_bytes, rate, slot_bits, order, fmt, flags, first, count, start_ns, overruns, period) = struct.unpack(_LAYOUT, b[:HEADER_BYTES])
    if magic != MAGIC:
        raise ValueError("not an I2S frame file (magic)")
    if ver != VERSION:
        raise ValueError(f"unsupported version {ver}")
    if hdr_bytes < HEADER_BYTES:
        raise ValueError("header_bytes below 64")
    if slot_bits != 32 or order > 1 or fmt > 1 or rate == 0:
        raise ValueError("unsupported header field")
    return dict(rate_hz=rate, slot_bits=slot_bits, order="iq" if order == 0 else "qi", fmt="s32msb" if fmt == 0 else "s24low", flags=flags, first_frame=first,
                frame_count=count, start_time_ns=start_ns, overruns=overruns, period_frames=period, header_bytes=hdr_bytes)


def to_words(iq, order="iq", fmt="s32msb"):
    """Complex samples in [-1, 1) -> int32 words, shape (n, 2), in the slot order."""
    scale = 2147483648.0 if fmt == "s32msb" else 8388608.0
    lim = scale - 1
    i = np.clip(np.round(np.real(iq) * scale), -scale, lim).astype(np.int64)
    q = np.clip(np.round(np.imag(iq) * scale), -scale, lim).astype(np.int64)
    a, b = (i, q) if order == "iq" else (q, i)
    return np.stack([a, b], axis=1).astype("<i4")


def write_words(path, words, rate_hz, order="iq", fmt="s32msb", flags=0, first_frame=0, **kw):
    words = np.ascontiguousarray(words, dtype="<i4")
    with open(path, "wb") as f:
        f.write(encode_header(rate_hz, order, fmt, flags, first_frame, len(words), **kw))
        f.write(words.tobytes())


def write_frames(path, iq, rate_hz, order="iq", fmt="s32msb", flags=0, first_frame=0, **kw):
    write_words(path, to_words(iq, order, fmt), rate_hz, order, fmt, flags, first_frame, **kw)


def read_file(path):
    data = open(path, "rb").read()
    hdr = decode_header(data)
    body = data[hdr["header_bytes"]:]
    n = len(body) // 8
    if hdr["frame_count"] and hdr["frame_count"] < n:
        n = hdr["frame_count"]
    return hdr, np.frombuffer(body, dtype="<i4", count=2 * n).reshape(n, 2)


def to_complex(words, hdr, order=None, conj=False):
    order = order or hdr["order"]
    if hdr["fmt"] == "s32msb":
        f = words.astype(np.float64) / 2147483648.0
    else:
        s = ((words.astype(np.int64) & 0xFFFFFF) ^ 0x800000) - 0x800000
        f = s / 8388608.0
    a, b = (f[:, 0], f[:, 1]) if order == "iq" else (f[:, 1], f[:, 0])
    return a + 1j * (-b if conj else b)
