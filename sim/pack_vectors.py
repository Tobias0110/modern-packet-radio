# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Test vectors of the TNC packing layer with the kind marker (task 0048, tnc.pack) for the C++ port.
    python3 sim/pack_vectors.py      writes sim/vectors/pack/vectors.json: per case the items (kind, hex), the ACK flag, the codewords
    (user bytes incl. the 2-byte offset field, hex) that tnc.pack.pack makes, and loss patterns (codeword ok flags) with the items that
    tnc.pack.unpack delivers. Fixed seed; layout in docs/cpp-handoff.md, "Pack format"."""
import json
import random
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from tnc import pack  # noqa: E402

OUT = REPO / "sim" / "vectors" / "pack"
SEED = 20261102


def cases(rng):
    yield "one AX.25 frame", [(0, b"abc")], False
    yield "one native message", [(1, b"abc")], False
    yield "AX.25 + native + session, ACK flag", [(0, bytes(range(1, 200))), (1, bytes(300)), (2, b"\x01\x02")], True
    yield "reserved kind 5 between AX.25 frames", [(0, b"x" * 40), (5, b"future"), (0, b"y" * 40)], False
    yield "one item straddling codewords", [(1, bytes(rng.randrange(256) for _ in range(1200)))], False
    yield "largest item (7902 B, 16 codewords)", [(1, bytes(rng.randrange(256) for _ in range(7902)))], True
    for i in range(6):
        items = [(rng.choice([0, 1, 2]), bytes(rng.randrange(256) for _ in range(rng.choice([1, 16, 272, 495, rng.randint(1, 900)]))))
                 for _ in range(rng.randint(2, 8))]
        yield f"random mix {i}", items, bool(i % 2)
    # task 0051 added kind 3 (native message with SSIDs: src_ssid, dst_ssid, payload); task 0093 removed it and kind 3 is reserved for good. The
    # cases stay (same bytes, appended after the cases above so that their random draws and bytes are unchanged): the pack layer delivers any kind,
    # the TNC drops a reserved one
    k3 = lambda s, d, data: bytes([s, d]) + bytes(data)  # noqa: E731  (the former kind-3 content, kept as plain bytes)
    yield "reserved kind 3 (former SSID item): bytes 1, 15", [(3, k3(1, 15, b"abc"))], False
    yield "reserved kind 3 (former SSID item) next to kind 1 and AX.25", [(3, k3(17, 41, b"hello")), (1, b"no ssid"), (0, b"ax25 frame" * 4)], True
    yield "reserved kind 3 (former SSID item): bytes 0, 5", [(3, k3(0, 5, b"x" * 100))], False
    yield "reserved kind 3 item straddling codewords", [(3, k3(16, 3, bytes(rng.randrange(256) for _ in range(1200))))], False
    yield "reserved kind 3 with bytes 42, 0 (pack delivers it, the TNC drops it)", [(3, bytes([42, 0]) + b"bad")], False

def main():
    rng = random.Random(SEED)
    out = []
    for name, items, ack in cases(rng):
        cws = pack.pack(items, ack=ack)
        losses = [[True] * len(cws)] + [[rng.random() < 0.7 for _ in cws] for _ in range(3)]
        out.append({"name": name, "ack": ack, "items": [[k, f.hex()] for k, f in items], "codewords": [c.hex() for c in cws],
                    "losses": [{"ok": ok, "delivered": [[k, f.hex()] for k, f in pack.unpack([c if o else None for c, o in zip(cws, ok)])]}
                               for ok in losses]})
    OUT.mkdir(parents=True, exist_ok=True)
    doc = {"what": "tnc.pack layout with the kind marker (task 0048); see docs/cpp-handoff.md, Pack format", "seed": SEED,
           "header": "kind << 13 | length, big endian; kinds 0 AX.25, 1 native, 2 session, 3-7 reserved (3 was the native message with SSIDs of task 0051, removed in task 0093, never reused)", "cases": out}
    (OUT / "vectors.json").write_text(json.dumps(doc, indent=1) + "\n")
    print(f"{len(out)} cases -> {OUT / 'vectors.json'} ({(OUT / 'vectors.json').stat().st_size} bytes)")


if __name__ == "__main__":
    main()
