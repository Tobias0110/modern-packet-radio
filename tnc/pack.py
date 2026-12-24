# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Packing of items (AX.25 frames, native messages, session items) into the user bytes of one burst and back (task 0040,
docs/tnc-design.md section 11 item 4; kind marker: task 0048, ADR 0027; the layout for the C++ port is in docs/cpp-handoff.md, "Pack format").

Stream of a burst: for every item a 2-byte big-endian header, then the item. **Header = kind (top 3 bits) | length (low 13 bits, 1 .. 8191;
the TNC accepts at most 7902 = `tnc.limits.ABSOLUTE_MAX_FRAME`)**. Kinds: 0 AX.25 frame (so a burst of AX.25 frames is byte-identical to the
format before the marker, where the header was the plain length), 1 native message, 2 session item (ARDOP profile), 3-7 reserved. **Kind 3 was the
native message with SSIDs of task 0051 (two bytes src_ssid, dst_ssid before the payload); removed in task 0093 (the SSIDs are in the burst's address:
the destination hash of the full call and header byte 19) and reserved for good: never reused.** `unpack`
returns every complete item with its kind, unknown kinds included; the TNC drops (and counts) the kinds it does not handle. A header with
length 0 is padding and ends the codeword.

The stream is cut into the codewords that frame v1 makes of the user bytes (`airtime.codeword_user_sizes`, equal split, at most 496 user bytes
each). **Every codeword starts with a 2-byte offset of the first item start inside this codeword's stream bytes** (0x7FFF: no item starts
here, the codeword is pure continuation). Items may therefore straddle codewords, and the items that lie wholly in good codewords are
delivered when other codewords fail (partial delivery); the price is 2 bytes per codeword (about 0.5 %). Frame v1 itself is not touched.

The offset field has 15 bits (0 .. 0x7FFE, 0x7FFF = no start; items never start beyond byte 495 of a codeword). **Bit 15 of the offset field of
codeword 0 is the "ACK requested" flag** of the burst: frame v1 has no such field (flags byte reserved), and a receiver that has decoded
codeword 0 knows from it that the sender wants the radio ACK (single-item bursts get none, the rate-controller probe sets it). A receiver
that could not decode codeword 0 acknowledges every burst of more than one codeword (payload length in the header) and no single-codeword burst.
"""
from . import airtime

OFFSET_BYTES = 2
NO_START = 0x7FFF
ACK_FLAG = 0x8000

KIND_AX25, KIND_NATIVE, KIND_SESSION = 0, 1, 2
KIND_RETIRED_SSID = 3                       # task 0051's native message with SSIDs, removed in task 0093: reserved, never reused (a receiver drops it)
NATIVE_KINDS = (KIND_NATIVE,)
RELIABLE_KINDS = NATIVE_KINDS + (KIND_SESSION,)          # items whose delivery result the sender wants (radio ACK requested unless sent unreliably; task 0049)
KIND_SHIFT, LEN_MASK = 13, 0x1FFF
MAX_ITEM = LEN_MASK                         # 8191: what the header can carry


def n_user_for(lens):
    """User bytes of a burst that carries items of the given lengths: the stream plus one offset field per codeword (fixed point,
    the offsets may add a codeword)."""
    body = sum(n + 2 for n in lens)
    n_user = body
    while True:
        nxt = body + OFFSET_BYTES * len(airtime.codeword_user_sizes(n_user))
        if nxt == n_user:
            return n_user
        n_user = nxt


def header(kind, n):
    """2-byte item header: kind in the top 3 bits, length in the low 13 bits."""
    if not 0 <= kind <= 7 or not 1 <= n <= MAX_ITEM:
        raise ValueError(f"item kind must be 0..7 and length 1..{MAX_ITEM}, got kind {kind}, length {n}")
    return ((kind << KIND_SHIFT) | n).to_bytes(2, "big")


def pack(items, ack=False):
    """list of (kind, bytes) items -> list of codeword user-byte strings (offset field included; `ack` sets the ACK-requested flag in
    codeword 0). Raises ValueError for more than 16 codewords, an empty or too long item, or a kind outside 0..7."""
    heads = [header(k, len(f)) for k, f in items]
    n_user = n_user_for([len(f) for _, f in items])
    sizes = airtime.codeword_user_sizes(n_user)
    stream = b"".join(h + bytes(f) for h, (_, f) in zip(heads, items))
    starts, pos = [], 0
    for _, f in items:
        starts.append(pos)
        pos += 2 + len(f)
    out, pos, si = [], 0, 0
    for s in sizes:
        take = s - OFFSET_BYTES
        first = NO_START
        while si < len(starts) and starts[si] < pos + take:
            if starts[si] >= pos:
                first = starts[si] - pos
                break
            si += 1
        out.append((first | (ACK_FLAG if ack and not out else 0)).to_bytes(2, "big") + stream[pos:pos + take])
        pos += take
    assert pos == len(stream) and sum(len(c) for c in out) == n_user
    return out


def unpack(parts):
    """list of codeword user-byte strings, None for a codeword that failed its CRC -> items (kind, bytes), in order, that lie wholly in
    good codewords. Never raises on garbage that passed the CRC (a damaged length simply ends the codeword)."""
    items, carry, prev_ok = [], None, False
    for part in parts:
        if part is None or len(part) < OFFSET_BYTES:
            carry, prev_ok = None, False
            continue
        off, chunk, pos = int.from_bytes(part[:OFFSET_BYTES], "big") & ~ACK_FLAG, part[OFFSET_BYTES:], 0
        if carry is not None and prev_ok:                     # an item runs in from the previous codeword
            need = _need(carry)
            while need is None and pos < len(chunk):           # the 2-byte header itself straddles
                carry += chunk[pos:pos + 1]
                pos += 1
                need = _need(carry)
            if need is None or need == 2:                      # no length yet / zero length = padding
                carry, pos = None, len(chunk)
            else:
                take = need - len(carry)
                carry += chunk[pos:pos + take]
                pos += min(take, len(chunk) - pos)
                if len(carry) == need:
                    items.append((carry[0] >> (KIND_SHIFT - 8), carry[2:]))
                    carry = None
                else:
                    prev_ok = True
                    continue
        else:
            carry = None
            if off == NO_START or off > len(chunk):
                prev_ok = True                                 # nothing usable starts here
                continue
            pos = off
        while pos < len(chunk):
            if len(chunk) - pos < 2:
                carry = chunk[pos:]
                break
            h = int.from_bytes(chunk[pos:pos + 2], "big")
            n = h & LEN_MASK
            if n == 0:                                         # padding
                break
            if pos + 2 + n <= len(chunk):
                items.append((h >> KIND_SHIFT, chunk[pos + 2:pos + 2 + n]))
                pos += 2 + n
            else:
                carry = chunk[pos:]
                break
        prev_ok = True
    return items


def item_codewords(lens):
    """For items of the given lengths packed in one burst: [(first, last)] indices of the codewords each item touches (length prefix
    included). An item counts as delivered by the radio ACK when all of these codewords were acknowledged (same rule as `unpack`)."""
    sizes = airtime.codeword_user_sizes(n_user_for(lens))
    ends, tot = [], 0
    for s in sizes:                                        # stream bytes up to the end of each codeword (offset fields excluded)
        tot += s - OFFSET_BYTES
        ends.append(tot)
    out, pos = [], 0
    for n in lens:
        a, b = pos, pos + 2 + n - 1
        out.append((next(i for i, e in enumerate(ends) if e > a), next(i for i, e in enumerate(ends) if e > b)))
        pos += 2 + n
    return out


def ack_requested(codeword0):
    """The ACK-requested flag of a burst from its codeword 0 (user bytes), False if the codeword is missing."""
    return codeword0 is not None and len(codeword0) >= OFFSET_BYTES and bool(codeword0[0] & 0x80)


def _need(carry):
    """Total bytes (header included) of the item in progress, None while the header is incomplete."""
    return None if len(carry) < 2 else 2 + (int.from_bytes(carry[:2], "big") & LEN_MASK)


def split(user, sizes):
    """Cut user bytes into codewords of the given sizes (helper for tests and the link)."""
    out, pos = [], 0
    for s in sizes:
        out.append(bytes(user[pos:pos + s]))
        pos += s
    return out
