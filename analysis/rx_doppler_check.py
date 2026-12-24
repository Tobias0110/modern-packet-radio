# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Receiver check under Doppler and in AWGN (task 0011): frame v1 bursts through the channel emulator + AWGN into rx_v1.receive,
header loss and PER given header, for receiver variants (flags of analysis.rx_v1) before / after the Doppler changes.

    python3 -m analysis.rx_doppler_check [--bursts 300] [--variants before,after] [--jobs N] [--out DIR]

Fading points: QPSK 1/2, 16-QAM 3/4, 64-QAM 5/6 (250 B, 28.3 ksym/s) at fd 0.5 / 5 / 13.4 Hz and the average Es/N0 of the simulated
10 % point of sim/fading_*.json (chunks of 50 bursts with their own emulator seed, as tests/test_fading_synth.py). Static points:
analysis.v1_sweep_sim.run_chunk (AWGN, no emulator) at the 10 % thresholds of task 0012 and the ACK header at 3 dB.
Output: results.json and table.md in analysis/results/rx_doppler_check/.
"""
import argparse
import json
import zlib
from pathlib import Path

import numpy as np

from modem.parallel import WorkerPool, add_jobs_argument
from sounder import frame_v1 as V1
from sounder.channel_emu import Emulator
from sounder.emu_radio import FakeLoop

from . import fading_sweep as FS
from . import rx_v1, v1_sweep_sim

REPO = Path(__file__).resolve().parent.parent
CHUNK = 50
VARIANTS = {   # flags of analysis.rx_v1
    "before": {"HDR_DOPPLER": False, "ADAPT_TRACK": False, "NV_RAW": False},
    "header": {"HDR_DOPPLER": True, "ADAPT_TRACK": False, "NV_RAW": False},
    "nv": {"HDR_DOPPLER": True, "ADAPT_TRACK": False, "NV_RAW": True},
    "adapt": {"NV_RAW": False},
    "h1": {"HDR_HALF": 1}, "h3": {"HDR_HALF": 3}, "r8": {"HDR_LOCAL_RATIO": 0.8}, "r10": {"HDR_LOCAL_RATIO": 1.0},
    "nounwrap": {"EQ.PHASE_UNWRAP": False},   # receiver before task 0013 (phase of the tracked gain not unwrapped)
    "after": {},
}
STATIC = [("qpsk12_250", 3.2), ("qam16_34_250", 12.1), ("qam64_56_250", 19.2), ("ack", 3.0), ("ack", 1.5)]
STATIC_NAMES = {"qpsk12_250": "QPSK 1/2", "qam16_34_250": "16-QAM 3/4", "qam64_56_250": "64-QAM 5/6", "ack": "ACK header"}


DEFAULTS = {k: getattr(rx_v1, k) for k in ("HDR_DOPPLER", "ADAPT_TRACK", "NV_RAW", "ADAPT_TOL", "TRACK_HALVES", "HDR_HALF", "HDR_LOCAL_RATIO")}
DEFAULTS["EQ.PHASE_UNWRAP"] = rx_v1.EQ.PHASE_UNWRAP


def _flags(flags):
    for k, v in (DEFAULTS | flags).items():
        if k.startswith("EQ."):
            setattr(rx_v1.EQ, k[3:], v)
        else:
            setattr(rx_v1, k, v)


def fading_chunk(args):
    name, fd, esn0, n, seed, flags = args
    _flags(flags)
    emu = Emulator(V1.FS, fd, seed)
    loop = FakeLoop(-20.0, esn0 - 10 * np.log10(34e3 / 28300.0), emu, seed=seed, skip_s=0.1 if fd > 1 else 1.5)
    y = loop.record(FS.source(-20.0, 0.01, name, 250, 28300.0, "OE3TEC"), n * FS.burst_seconds(name, 250, 28300.0, 0.01))
    got = [b for b in rx_v1.receive(y) if b["hdr_ok"] and b["header"].seq < n]
    pay = [b for b in got if b["pay_ok"] is not None]
    return n, len(got), len(pay), sum(1 for b in pay if b["pay_ok"] and b.get("is_test"))


def static_chunk(args):
    cfg, esn0, n, seed, flags = args
    _flags(flags)
    sent, found, hdr, pay, _, _ = v1_sweep_sim.run_chunk((cfg, esn0, n, seed, {}))
    return sent, hdr, hdr, pay


def run(points, variant, pool):
    """points: list of (kind, key..., esn0). Returns a row per point."""
    flags = VARIANTS[variant]
    rows = []
    for p in points:
        kind, bursts = p["kind"], p["bursts"]
        chunks = []
        for k, i in enumerate(range(0, bursts, CHUNK)):
            n = min(CHUNK, bursts - i)
            seed = 1 + k + zlib.crc32(f"{p['name']}|{p.get('fd')}|{p['esn0']}".encode()) % 100000
            chunks.append((p["name"], p["fd"], p["esn0"], n, seed, flags) if kind == "fading" else (p["cfg"], p["esn0"], n, seed, flags))
        res = list(pool.map(fading_chunk if kind == "fading" else static_chunk, chunks))
        sent, hdr, pay, ok = (sum(r[i] for r in res) for i in range(4))
        row = {k: v for k, v in p.items() if k != "bursts"} | {"variant": variant, "sent": sent, "header_ok": hdr, "header_loss": 1 - hdr / sent}
        if not (kind == "static" and p["cfg"] == "ack"):
            row |= {"payload_bursts": pay, "payload_ok": ok, "per_given_header": 1 - ok / pay if pay else None}
        rows.append(row)
        print(variant, p["name"], p.get("fd", "static"), f"{p['esn0']:.1f} dB: headers {hdr}/{sent}",
              "" if "per_given_header" not in row else f"PER|hdr {row['per_given_header']:.3f}", flush=True)
    return rows


def points(bursts, fds, modes, do_static=True):
    pts = [{"kind": "fading", "name": m, "fd": fd, "esn0": round(FS.sim_curve(m, fd)[0], 2), "bursts": bursts, "sim_per": 0.1}
           for fd in fds for m in modes]
    if do_static:
        pts += [{"kind": "static", "name": STATIC_NAMES[c], "cfg": c, "fd": None, "esn0": e, "bursts": bursts} for c, e in STATIC]
    return pts


def table(rows, variants):
    def cell(r):
        s = f"{100 * r['header_loss']:.1f} %"
        return s if "per_given_header" not in r or r["per_given_header"] is None else f"{r['per_given_header']:.3f} / {s}"
    keys = list(dict.fromkeys((r["name"], r["fd"], r["esn0"]) for r in rows))
    out = ["| Mode | fd (Hz) | Es/N0 (dB) | " + " | ".join(variants) + " |", "|---|---|---|" + "---|" * len(variants)]
    for key in keys:
        by = {r["variant"]: r for r in rows if (r["name"], r["fd"], r["esn0"]) == key}
        out.append(f"| {key[0]} | {'static' if key[1] is None else key[1]} | {key[2]:.1f} | "
                   + " | ".join(cell(by[v]) if v in by else "" for v in variants) + " |")
    return ("Cells: PER given header / header loss (ACK header: header loss only). Fading: Es/N0 = simulated 10 % point (average); "
            "static: AWGN at the 10 % thresholds of task 0012.\n\n" + "\n".join(out) + "\n")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--bursts", type=int, default=300)
    p.add_argument("--variants", default="before,header,after")
    p.add_argument("--fds", default="0.5,5,13.4")
    p.add_argument("--modes", default=",".join(FS.MODES))
    p.add_argument("--no-static", action="store_true")
    add_jobs_argument(p)
    p.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "rx_doppler_check")
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    variants = a.variants.split(",")
    pts = points(a.bursts, [float(f) for f in a.fds.split(",") if f], a.modes.split(","), not a.no_static)
    rows = []
    with WorkerPool(a.jobs) as pool:
        for v in variants:
            rows += run(pts, v, pool)
    (a.out / "results.json").write_text(json.dumps({"bursts_per_point": a.bursts, "variants": {v: VARIANTS[v] for v in variants},
                                                    "rows": rows}, indent=1, default=float))
    (a.out / "table.md").write_text(table(rows, variants))
    print(table(rows, variants))
    return rows


if __name__ == "__main__":
    main()
