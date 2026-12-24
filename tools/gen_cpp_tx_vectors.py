# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0072 items 5a-5c: test vectors for the C++ scrambler, header, header block, payload layout / framing and the integer TX chain,
generated ONCE from the Python reference (porting guide 9) into cpp/tests/vectors/tx_frame.json (kind "tx_frame").

    python3 tools/gen_cpp_tx_vectors.py            # writes tx_frame.json
    python3 tools/gen_cpp_tx_vectors.py --check    # exit 1 when the committed file differs from the generator output

The expected bits come from the Python functions themselves: encode_payload and the header's encode_block are called with
modem.fec.qam_map replaced by the identity, so what they return is the interleaved bit stream before the QAM map (the stage the C++ chain
ends at). Sections (all bits as 0 / 1 per byte in C++, packed MSB first here):
  prbs15 / scrambler   offset / seq, n, sha256 of the n bits (one per byte), sounder.coding.prbs15 / frame_v1.scrambler_bits
  callsign_hash        text_hex -> hash (or error: non-ASCII), strip / upper-case cases
  sinr_code / sinr_from_code / ack / bitmap_flags
  headers              fields -> packed_hex (Header.pack), block_hex (header block bits), unpacked (Header.unpack of the packed bytes
                       and of a copy with one byte flipped: crc_ok)
  codeword_sizes / payload_length / payload_layout   all 11 modes at lengths around the 496 / 500 byte steps, the 7936 / 7937 limit
  frames               header fields + has_payload + mode + rate + user (xorshift32 generator "user_gen") -> sent header fields,
                       header block bits, payload bits (hex, or sha256 for the long ones), framed / scrambled digests
  errors               what build_burst raises (and the C++ chain must reject)
  descramble           scrambled decoded bits with flipped bits -> user bytes and per-codeword CRC results
  header_decode        int8 soft values (> 0 = bit 0) with a few sign flips -> the header bytes (checked to be what fec.viterbi returns)
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from unittest import mock

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from modem import fec  # noqa: E402
from sounder import coding as C  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402

OUT = REPO / "cpp" / "tests" / "vectors" / "tx_frame.json"
SEED = 72051


def hx(bits):
    return np.packbits(np.asarray(bits, np.uint8)).tobytes().hex()


def sha(a):
    return hashlib.sha256(np.asarray(a, np.uint8).tobytes()).hexdigest()


def user_gen(seed, n):
    """xorshift32, byte = low 8 bits of the state; the C++ test regenerates the same bytes."""
    x, out = seed, bytearray()
    for _ in range(n):
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
        out.append(x & 0xFF)
    return bytes(out)


def bits_of_blocks(fn):
    """Run fn with fec.qam_map = identity: the 'symbols' returned are the interleaved bits."""
    with mock.patch.object(fec, "qam_map", lambda bits, bps: np.asarray(bits, np.uint8)):
        return fn()


def hdr_fields(h):
    return {"type": h.type, "version": h.version, "source": h.source, "dest": h.dest, "seq": h.seq, "mode": h.mode, "rate": h.rate,
            "length": h.length, "ack": h.ack, "sinr": h.sinr, "src_ssid": h.src_ssid}


def header_case(h, rng, corrupt):
    packed = h.pack()
    blk = bits_of_blocks(lambda: fec.encode_block(C.bytes_to_bits(packed), F.HEADER_MODE))
    c = {"fields": hdr_fields(h), "packed_hex": packed.hex(), "block_hex": hx(blk), "n_block": len(blk)}
    for key, data in (("unpacked", packed), ("unpacked_corrupt", None)):
        if data is None:
            if not corrupt:
                continue
            bad = bytearray(packed)
            i = int(rng.integers(0, 22))
            bad[i] ^= 1 << int(rng.integers(0, 8))
            data = bytes(bad)
            c["corrupt_hex"] = data.hex()
        u = F.Header.unpack(data)
        c[key] = hdr_fields(u) | {"crc_ok": u.crc_ok}
    return c


def headers(rng):
    out = []
    base = dict(type=0, version=1, source="OE3TEC", dest=0xFFFF, seq=0, mode=15, rate=0, length=0, ack=0, sinr=255, src_ssid=0)
    ext = [
        {}, dict(type=1, source="OE3AAA", dest=26764, seq=65535, ack=42435, sinr=109),
        dict(mode=10, rate=2, length=8000, dest=4660), dict(type=15, version=15, seq=0xFFFF, dest=0, mode=15, rate=3, length=65535,
                                                           ack=65535, sinr=254, src_ssid=41),    # task 0093: byte 19 = src_ssid, 0..41 (was flags=255)
        dict(source="oe3tec"), dict(source="AB"), dict(source="ABCDEFGH"), dict(source="ABCDEFGHIJ"), dict(source=" AB "),
        dict(source="A\tB\t"), dict(source=""), dict(source="dl1abc", type=1, ack=1, sinr=0), dict(src_ssid=1, sinr=1, mode=0, length=5),
        dict(mode=31, rate=7, version=17),          # only the low bits are packed
        dict(seq=65536 + 5, dest=65536 + 9, ack=65536 + 3),   # & 0xFFFF in pack
    ]
    for e in ext:
        kw = base | e
        h = F.Header(**kw)
        if "seq" in e and e["seq"] > 65535:
            pass
        out.append(header_case(h, rng, corrupt=True))
    for mode in range(11):
        h = F.Header(type=0, source="OE3TEC", dest=int(rng.integers(0, 65536)), seq=int(rng.integers(0, 65536)), mode=mode,
                     rate=int(rng.integers(0, 3)), length=int(rng.integers(5, 8001)), sinr=int(rng.integers(0, 256)),
                     src_ssid=int(rng.integers(0, 42)))
        out.append(header_case(h, rng, corrupt=mode % 2 == 0))
    return out


def header_decode_cases(rng):
    out = []
    for n_err in (0, 0, 2, 4, 6, 8, 8, 10):
        h = F.Header(type=int(rng.integers(0, 2)), source="OE3TEC", dest=int(rng.integers(0, 65536)), seq=int(rng.integers(0, 65536)),
                     mode=int(rng.integers(0, 11)), rate=int(rng.integers(0, 3)), length=int(rng.integers(5, 8001)),
                     sinr=int(rng.integers(0, 256)))
        packed = h.pack()
        for _ in range(100):
            blk = bits_of_blocks(lambda: fec.encode_block(C.bytes_to_bits(packed), F.HEADER_MODE))
            mag = rng.integers(20, 128, len(blk))
            soft = np.where(blk == 0, mag, -mag).astype(np.int8)
            for i in rng.choice(len(soft), n_err, replace=False):
                soft[i] = -soft[i]
            llr = soft.astype(float)
            full = fec.depuncture(fec.deinterleave(llr), "1/2", 2 * (8 * F.HEADER_BYTES + fec.TAIL))
            dec = fec.viterbi(full, 8 * F.HEADER_BYTES)
            if C.bits_to_bytes(dec) == packed:
                break
        else:
            raise RuntimeError("no decodable draw")
        out.append({"n_flipped": n_err, "soft_hex": soft.tobytes().hex(), "bytes_hex": packed.hex(), "fields": hdr_fields(h)})
    return out


def frame_case(rng, name, header_kw, mode, rate, n_user, full_hex):
    seed = int(rng.integers(1, 2 ** 32))
    user = user_gen(seed, n_user) if n_user is not None else None
    h = F.Header(**header_kw)
    if user is not None:
        h.mode, h.rate, h.length = mode, rate, F.payload_length(len(user))
    else:
        h.mode, h.rate, h.length = F.NO_PAYLOAD, 0, 0
    hdr = bits_of_blocks(lambda: fec.encode_block(C.bytes_to_bits(h.pack()), F.HEADER_MODE))
    c = {"name": name, "header": hdr_fields(F.Header(**header_kw)), "has_payload": user is not None, "mode": mode if user is not None else 0,
         "rate": rate if user is not None else 0, "sent": hdr_fields(h), "header_hex": hx(hdr)}
    if user is not None:
        c["user_gen"] = {"seed": seed, "n": n_user}
        pay = bits_of_blocks(lambda: F.encode_payload(user, h.seq, mode))
        framed = F.frame_payload(user)
        scr = C.bits_to_bytes(C.bytes_to_bits(framed) ^ F.scrambler_bits(h.seq, 8 * len(framed)))
        lay = F.payload_layout(h.length, fec.mode(mode))
        assert len(pay) == sum(fec.coded_bits(8 * b, fec.mode(mode)["rate"]) for b in lay["bytes"])
        c |= {"n_codewords": len(lay["bytes"]), "payload_bits": len(pay), "framed_sha256": hashlib.sha256(framed).hexdigest(),
              "scrambled_sha256": hashlib.sha256(scr).hexdigest(), "payload_sha256": sha(pay)}
        if full_hex:
            c["payload_hex"] = hx(pay)
    return c


def frames(rng):
    out = []
    base = dict(type=0, source="OE3TEC", dest=0xFFFF, sinr=255)
    for mode in range(11):                                 # every mode, full bits for small payloads
        for n in (1, 20, 250):
            kw = base | dict(seq=int(rng.integers(0, 65536)), dest=int(rng.integers(0, 65536)), sinr=int(rng.integers(0, 256)),
                             src_ssid=int(rng.integers(0, 42)))
            out.append(frame_case(rng, f"mode{mode}_{n}B", kw, mode, int(rng.integers(0, 3)), n, n < 250 or mode % 4 == 0))
    for n in (495, 496, 497, 992, 993, 1000, 1488, 1489, 2000, 3968, 7935, 7936):   # codeword steps: digests only
        for mode in sorted({int(rng.integers(1, 10)), 0, 10}):
            kw = base | dict(seq=int(rng.integers(0, 65536)))
            out.append(frame_case(rng, f"mode{mode}_{n}B", kw, mode, int(rng.integers(0, 3)), n, False))
    for seq in (0, 1, 65535, 8, 7):                        # scrambler offsets incl. the wrap at 32767 (4099 x 8 + 1 = 32793)
        out.append(frame_case(rng, f"seq{seq}", base | dict(seq=seq), 6, 0, 600, seq < 2))
    out.append(frame_case(rng, "ack_header_only", dict(type=1, source="OE3TEC", dest=26764, seq=65535, ack=42435, sinr=109), 0, 0, None, False))
    out.append(frame_case(rng, "data_no_payload", base | dict(seq=3), 0, 0, None, False))
    return out


def error_cases():
    base = F.Header(source="OE3TEC")
    cases = [("too_long", dict(h={}, n=7937, mode=0)), ("empty", dict(h={}, n=0, mode=0)), ("data_with_ack", dict(h={"ack": 1}, n=20, mode=0)),
             ("bad_mode", dict(h={}, n=20, mode=11))]
    out = []
    for name, c in cases:
        h = F.Header(**({"source": "OE3TEC"} | c["h"]))
        try:
            F.build_burst(h, user_gen(1, c["n"]) if c["n"] else b"", c["mode"])
        except (ValueError, KeyError, IndexError):
            out.append({"name": name, "header": hdr_fields(h), "mode": c["mode"], "n": c["n"]})
            continue
        raise RuntimeError(f"{name} did not raise")
    return out


def layout_cases():
    cw = [{"n_bytes": n, "sizes": F.codeword_sizes(n)} for n in (0, 1, 4, 5, 24, 499, 500, 501, 503, 999, 1000, 1001, 1004, 1499, 1500,
                                                                  1501, 7999, 8000, 8001, 8016, 65535)]
    pl = []
    for n in (0, 1, 4, 20, 250, 495, 496, 497, 500, 991, 992, 993, 1488, 1489, 3968, 7935, 7936):
        L = F.payload_length(n)
        pl.append({"user": n, "length": L, "user_back": F.user_length(L), "sizes": F.codeword_sizes(L)})
    lay = []
    for L in (5, 254, 505, 1005, 8000):
        for mode in range(11):
            d = F.payload_layout(L, fec.mode(mode))
            lay.append({"length": L, "mode": mode, "bytes": d["bytes"], "symbols": d["symbols"], "n_data": d["n_data"],
                        "coded": [fec.coded_bits(8 * b, fec.mode(mode)["rate"]) for b in d["bytes"]]})
    try:
        F.payload_length(7937)
        raise RuntimeError("7937 did not raise")
    except ValueError:
        pass
    return cw, pl, lay


def descramble_cases(rng):
    out = []
    for n_user, flips in ((1, 0), (20, 0), (20, 1), (250, 0), (495, 3), (496, 1), (497, 2), (993, 2), (2000, 5), (7936, 4), (7936, 0)):
        seed = int(rng.integers(1, 2 ** 32))
        seq = int(rng.integers(0, 65536))
        user = user_gen(seed, n_user)
        framed = F.frame_payload(user)
        bits = C.bytes_to_bits(framed) ^ F.scrambler_bits(seq, 8 * len(framed))
        flipped = rng.choice(len(bits), flips, replace=False)
        for pos in flipped:
            bits[pos] ^= 1
        u, ok = F.descramble(bits, seq)
        c = {"seq": seq, "n_bits": len(bits), "cw_ok": [int(x) for x in ok]}
        if n_user <= 600:
            c |= {"bits_hex": hx(bits), "user_hex": u.hex()}
        else:   # the C++ test rebuilds the scrambled bits from user_gen (framing and scrambler are tested on their own) and flips these
            c |= {"user_gen": {"seed": seed, "n": n_user}, "flips": sorted(int(x) for x in flipped), "user_sha256": hashlib.sha256(u).hexdigest()}
        out.append(c)
    return out


def doc():
    rng = np.random.default_rng(SEED)
    scr = [{"seq": s, "n": n, "sha256": sha(F.scrambler_bits(s, n))} for s in (0, 1, 2, 7, 8, 100, 8001, 65535, 4099, 12345) for n in (1, 64, 2000)]
    scr += [{"seq": int(rng.integers(0, 65536)), "n": 64000, "sha256": None} for _ in range(3)]
    for c in scr:
        c["sha256"] = sha(F.scrambler_bits(c["seq"], c["n"]))
    prbs = [{"offset": o, "n": n, "sha256": sha(C.prbs15(o, n))} for o in (0, 1, 32766, 32767, 32768, 65534, 100000, -1, -32767, -40000) for n in (1, 100, 33000)]
    names = ["OE3TEC", "oe3tec ", "  oe3tec\t", "DL1ABC", "", " ", "A", "ab1cde", "OE3AAA", "x" * 20, "\x1f\x1f", "  a b  "]
    ch = []
    for t in names:
        try:
            ch.append({"text_hex": t.encode("ascii").hex(), "hash": F.callsign_hash(t)})
        except Exception:   # noqa: BLE001
            raise
    ch.append({"text_hex": "c3a4", "error": True})
    for k in range(40):                                        # hash value collisions with 0xFFFF are rare: also random texts
        t = bytes(rng.integers(33, 127, int(rng.integers(1, 9)), dtype=np.uint8)).decode()
        ch.append({"text_hex": t.encode().hex(), "hash": F.callsign_hash(t)})
    sinr = [{"db": None, "code": 255}, {"db": float("inf"), "code": 255}, {"db": float("-inf"), "code": 255}]
    for d in [-20.0, -10.0, -9.875, -9.874, -9.876, 0.0, 0.124, 0.125, 53.5, 53.625, 53.6, 60.0, 1e300]:
        sinr.append({"db": d, "code": F.sinr_code(d)})
    for k in range(-90, 520, 3):                                # exact half steps (x.125 + k/4) and their neighbours
        d = k / 8.0
        sinr.append({"db": d, "code": F.sinr_code(d)})
    for d in rng.uniform(-15, 60, 50):
        sinr.append({"db": float(d), "code": F.sinr_code(float(d))})
    sfc = [None if F.sinr_from_code(c) is None else F.sinr_from_code(c) for c in range(256)]
    ack = []
    for n in (0, 1, 2, 5, 15, 16):
        for _ in range(3):
            ok = [int(x) for x in rng.integers(0, 2, n)]
            ack.append({"cw_ok": ok, "bitmap": F.ack_bitmap([bool(x) for x in ok])})
    ack += [{"cw_ok": [1] * 16, "bitmap": 65535}, {"cw_ok": [0] * 16, "bitmap": 0}, {"cw_ok": [1] * 17, "error": True}]
    flags = [{"bitmap": int(b), "n": n, "flags": [int(x) for x in F.bitmap_flags(int(b), n)]} for b in (0, 1, 0x8000, 0xA5C3, 65535, 0x0F0F)
             for n in (0, 1, 5, 16, 20)]
    cw, pl, lay = layout_cases()
    return {"kind": "tx_frame", "generator": "tools/gen_cpp_tx_vectors.py (task 0072 items 5a-5c)",
            "definition": "bits packed MSB first (np.packbits); block / payload bits = encode_block output before qam_map (puncture(conv_encode)) "
                          "interleaved; user_gen = xorshift32 (13, 17, 5) from `seed`, byte = state & 255, n bytes; soft values int8, > 0 = bit 0",
            "prbs15": prbs, "scrambler": scr, "callsign_hash": ch, "sinr_code": sinr, "sinr_from_code": sfc, "ack": ack, "bitmap_flags": flags,
            "headers": headers(rng), "codeword_sizes": cw, "payload_length": pl, "payload_layout": lay, "frames": frames(rng),
            "errors": error_cases(), "descramble": descramble_cases(rng), "header_decode": header_decode_cases(rng)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    text = json.dumps(doc(), indent=0) + "\n"
    if a.check:
        same = OUT.exists() and OUT.read_text() == text
        print("tx_frame.json " + ("up to date" if same else "DIFFERS: run python3 tools/gen_cpp_tx_vectors.py"))
        return 0 if same else 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(REPO)} ({OUT.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
