# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Goodput of Pat v1.0.1 over the emulated ARDOP profile (task 0052 item 6) from the proxy traces of tools/tcp_trace.py.

    python3 analysis/pat_goodput_0052.py TRACE_OF_THE_CONNECTING_STATION [more traces ...]

Pat's P2P exchange sends one message each way, one after the other (the connecting station's proposal first). For the trace of the connecting station:
  phase 1 = first data frame of the message blocks Pat wrote (127-byte blocks, the first frame >= 100 bytes) to the BUFFER 0 that follows the last of them
            (the radio ACK of the last burst, i.e. everything delivered); bytes = the data bytes of the frames in between.
  phase 2 = BUFFER 0 of phase 1 to the last ARQ frame received (includes the partner's FS answer, its proposal and its turn-arounds); bytes = the ARQ frames >= 100 bytes.
Both are Pat-level user bytes (B2F headers and the gzip-compressed message included), per direction, with Pat's own protocol turn-arounds inside. Run on the
traces in analysis/results/pat_0052/ (writes results.md there).
"""
import re
import sys


def parse(path):
    frames, buf0 = [], []
    for ln in open(path):
        m = re.match(r"\s*([\d.]+) frame ([<>]) +(\d+) (\w*)", ln)
        if m:
            frames.append((float(m.group(1)), m.group(2), int(m.group(3))))
        m = re.match(r"\s*([\d.]+) cmd  <.*\| BUFFER 0<CR>", ln)
        if m:
            buf0.append(float(m.group(1)))
    return frames, buf0


def goodput(path):
    frames, buf0 = parse(path)
    out = [f for f in frames if f[1] == ">" and f[2] >= 100]
    t1, last_out = out[0][0], out[-1][0]
    t1e = next(t for t in buf0 if t >= last_out)
    b1 = sum(f[2] for f in out)
    inn = [f for f in frames if f[1] == "<" and f[2] >= 100 and f[0] > t1e]
    t2e, b2 = inn[-1][0], sum(f[2] for f in inn)
    return {"phase1_bytes": b1, "phase1_s": t1e - t1, "phase1_kbps": b1 * 8 / (t1e - t1) / 1e3, "phase2_bytes": b2, "phase2_s": t2e - t1e,
            "phase2_kbps": b2 * 8 / (t2e - t1e) / 1e3, "total_kbps": (b1 + b2) * 8 / (t2e - t1) / 1e3}


if __name__ == "__main__":
    for p in sys.argv[1:]:
        r = goodput(p)
        print(p.split("/")[-2] if "/" in p else p, {k: round(v, 2) for k, v in r.items()})
