# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Hash of what stations without an SSID put on the air (task 0093 A proof). Run with the repo root as cwd / sys.path."""
import hashlib, sys, dataclasses
sys.path.insert(0, ".")
import numpy as np
from sounder import frame_v1 as F
from tnc import aggregator as A, pack, radiolink

H = hashlib.sha256()
def add(tag, b):
    H.update(tag.encode()); H.update(b)
    parts.setdefault(tag.split(":")[0], hashlib.sha256()).update(b)
parts = {}
fields = {f.name for f in dataclasses.fields(F.Header)}
SS = "src_ssid" if "src_ssid" in fields else "flags"

def hdr(**kw):
    kw.setdefault(SS, 0)
    return F.Header(**kw)

# A: headers and bursts
cases = [dict(type=0, source="OE3TEC", dest="OE3BBB", seq=7), dict(type=0, source="OE3AAA", dest=0xFFFF, seq=65535),
         dict(type=1, source="OE3BBB", dest="OE3AAA", seq=12, ack=0x5)]
for i, c in enumerate(cases):
    h = hdr(**c)
    add("hdr:%d" % i, h.pack())
    pay = None if c["type"] == 1 else F.test_payload(c["seq"], 300)
    x, _ = F.build_burst(h, pay, None if pay is None else 6, F.PAYLOAD_RATES[0] if pay else F.BASE_RATE)
    add("burst:%d" % i, np.round(np.c_[x.real, x.imag] * 2**20).astype(np.int64).tobytes())
d = hdr(type=0, source="OE3AAA", dest="OE3BBB", seq=99)
for ok in ([True, False, True], []):
    a = F.ack_for(d, ok, "OE3BBB", sinr_db=12.25)
    add("ack:%d" % len(ok), a.pack())
    x, _ = F.build_burst(a)
    add("ackburst:%d" % len(ok), np.round(np.c_[x.real, x.imag] * 2**20).astype(np.int64).tobytes())
# B: aggregator bursts
ag = A.Aggregator()
ag.add_native(b"n" * 300, "OE3BBB", 0.0, source="OE3AAA")
ag.add_native(b"m" * 40, "OE3BBB", 0.0)
ag.add_native(b"b" * 10, "", 0.0)
ag.add(bytes(range(60)), "OE3BBB", 0.1)
ag.add(bytes(range(80)), "OE3CCC-2", 0.2)
while True:
    b = ag.build(1.0)
    if b is None:
        break
    add("agg", repr((b.seq, b.dest_hash, b.src, b.opt.mode, b.opt.rate, b.ack_requested)).encode() + b"".join(b.codewords))
# C: emulator exchanges (seeded fading, virtual clock)
t = [0.0]
a, bb = radiolink.radio_pair(snr_db=14.0, fd_hz=5.0, seed=3, clock=lambda: t[0])
res = []
for k in range(30):
    a.send_native("OE3BBB", bytes([k]) * (50 + 37 * k), done=res.append)
    bb.send_native("OE3AAA", bytes([k]) * 20, done=res.append)
got = []
for step in range(4000):
    t[0] += 0.05
    got += a.poll() + bb.poll()
add("emu", repr(sorted(a.stats.items())).encode() + repr(sorted(bb.stats.items())).encode())
add("emu", repr([(r.status, r.retries, None if r.snr34_db is None else round(r.snr34_db, 9), r.mode, r.rate, round(r.t_end, 9)) for r in res]).encode())
add("emu", repr([(d, m["source"], m["dest_hash"], m["kind"], m["seq"], round(m["t"], 9)) for d, m in got]).encode())
for k, v in sorted(parts.items()):
    print(k, v.hexdigest()[:16])
print("ALL", H.hexdigest())
