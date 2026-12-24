# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Test vectors of the session items (kind 2 of tnc.pack, ARDOP-style host profile, task 0049) for the C++ port.
    python3 sim/session_vectors.py      writes sim/vectors/session/vectors.json: per case the item (type, hex of the item data, parsed fields), the item as the
    pack layer carries it (2-byte header with kind 2) and a burst with several items (codewords as hex), plus the ping number mapping (header Es/N0 -> S:N, quality).
    Layout in docs/native-protocol.md section 9 and docs/cpp-handoff.md "Session items". Old pack vectors (sim/vectors/pack/) are not touched."""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from tnc import pack  # noqa: E402
from tnc import session_wire as W  # noqa: E402
from tnc.session import BW_3K_DB, QUALITY_HIGH_DB, QUALITY_LOW_DB  # noqa: E402

OUT = REPO / "sim" / "vectors" / "session"


def items():
    yield "CONNECT_REQ, session id 1", W.connect_req(1)
    yield "CONNECT_REQ, session id 255", W.connect_req(255)
    yield "CONNECT_ACK", W.connect_ack(77)
    yield "CONNECT_REJECT busy", W.connect_reject(5)
    yield "DISCONNECT, orderly, next seq 300", W.disconnect(77, 300)
    yield "DISCONNECT, immediate (ABORT / link lost / idle time-out)", W.disconnect(77, 0, immediate=True)
    yield "DATA seq 0, 5 bytes", W.data(77, 0, b"hello")
    yield "DATA seq 65535 (last before the wrap)", W.data(9, 65535, b"\x00\xff" * 3)
    yield "DATA seq 1, 1 byte", W.data(9, 1, b"x")
    yield "DATA seq 2, 496 bytes (one codeword's worth)", W.data(9, 2, bytes(range(256)) + bytes(range(240)))
    yield "ID text with grid", W.ident("OE3TEC JN88")
    yield "ID text, call only", W.ident("OE3XYZ-B")


def ping_table():
    """Header Es/N0 (dB, the header at 7.075 ksym/s) -> (S:N in 3 kHz, quality); the reference is tnc.session.ping_numbers."""
    from tnc.ratestart import HEADER_OFFSET_DB
    from tnc.session import ping_numbers
    return [{"es_n0_header_db": e, "snr_3khz_db": ping_numbers(e - HEADER_OFFSET_DB)[0], "quality": ping_numbers(e - HEADER_OFFSET_DB)[1]} for e in range(-6, 26, 3)]


def build():
    out = []
    for name, it in items():
        t, sid, f = W.parse(it)
        f = {k: (v.hex() if isinstance(v, bytes) else v) for k, v in f.items()}
        out.append({"name": name, "item": it.hex(), "type": W.NAMES[t], "sid": sid, "fields": f, "pack_item": (pack.header(pack.KIND_SESSION, len(it)) + it).hex()})
    burst_items = [(pack.KIND_SESSION, it) for _, it in items()][:8]
    cws = pack.pack(burst_items, ack=True)
    bad = [{"name": n, "item": b.hex()} for n, b in (("too short", b"\x05"), ("unknown type 9", b"\x09\x01\x00"), ("sid 0", b"\x02\x00"), ("CONNECT_ACK with extra byte", b"\x02\x01\x00"), ("CONNECT_REQ with the old SSID bytes", b"\x01\x01\x00\x00"),
                                                   ("DATA without payload", b"\x05\x01\x00\x00"), ("DISCONNECT, old 4-byte form", b"\x04\x01\x00\x01"))]
    return {"what": "session items (kind 2) of the ARDOP-style profile, task 0049; see docs/native-protocol.md section 9", "types": W.NAMES,
            "cases": out, "rejected_by_parse": bad, "burst": {"items": [it.hex() for _, it in burst_items], "ack": True, "codewords": [c.hex() for c in cws]},
            "ping": {"snr_3khz_db": "round(es_n0_header + 10 log10(7075 / 3000)), at most 21", "quality": f"linear from 30 at {QUALITY_LOW_DB} dB to 100 at {QUALITY_HIGH_DB} dB, clamped",
                     "offset_db": round(BW_3K_DB, 4), "table": ping_table()}}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    doc = build()
    (OUT / "vectors.json").write_text(json.dumps(doc, indent=1) + "\n")
    print(f"{len(doc['cases'])} cases -> {OUT / 'vectors.json'} ({(OUT / 'vectors.json').stat().st_size} bytes)")


if __name__ == "__main__":
    main()
