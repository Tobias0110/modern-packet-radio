# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Frame v1 in simulation: header decode rate and PER versus Es/N0 through the full receiver, timing overhead (task 0010, part 2).

    python3 -m analysis.v1_sweep_sim [--frames 300] [--configs ack,base20,...] [--out DIR] [--jobs N]

Bursts (consecutive sequence numbers, test payloads) in AWGN at Es/N0 of the payload data symbols (header-only bursts:
of the header), receiver unchanged (detection, sync, header, payload, batched Viterbi). Per point: sent, found, header
CRC ok, payload CRC ok. Header decode rate = headers ok / sent; PER = 1 - payload ok / sent (a missed burst counts as
lost) and PER given header = 1 - payload ok / headers ok. The Es/N0 for PER 10 % and 1 % (log-linear interpolation) is
compared with the ideal-receiver thresholds of sim/fec_K160_thresholds.json (20-byte frames, K=160) and
sim/fec_K2000_thresholds.json (250-byte frames, K=2000): the difference is the implementation loss of the receiver
(equalizer, tracking, sync), plus the small difference in block length (K = 192 / 2032 bits here: CRC-32 added).
Base rate 7.075 ksym/s (ADR 0019): ACK and the 20-byte base mode run at 7.075 k, the 250-byte modes keep their 28.3 k payload
(header 6 dB above the payload Es). Outputs: points.csv, summary.json, per_v1.png, timing.csv in analysis/results/v1_sim_7k/ (default;
the results of the 14.15 k base rate stay in analysis/results/v1_sim/).
"""
import argparse
import csv
import json
import zlib
from pathlib import Path

import numpy as np

from modem import fec
from modem.parallel import WorkerPool, add_jobs_argument
from sounder import frame_v1 as F

from . import rx_v1, synth_v1

REPO = Path(__file__).resolve().parent.parent
TARGETS = (0.1, 0.01)
BURSTS_PER_RECORDING = 50
CONFIGS = {  # name: mode, payload rate, user bytes, reference file, Es/N0 grid (dB)
    "ack": {"mode": None, "rate": 7075, "bytes": 0, "ref": None, "grid": np.arange(-1.0, 5.1, 0.5)},
    "base20": {"mode": "QPSK 1/2", "rate": 7075, "bytes": 20, "ref": "K160", "grid": np.arange(0.0, 6.1, 0.5)},
    "qpsk12_250": {"mode": "QPSK 1/2", "rate": 28300, "bytes": 250, "ref": "K2000", "grid": np.arange(3.0, 8.1, 0.5)},
    "qam16_34_250": {"mode": "16-QAM 3/4", "rate": 28300, "bytes": 250, "ref": "K2000", "grid": np.arange(11.0, 16.1, 0.5)},
    "qam64_56_250": {"mode": "64-QAM 5/6", "rate": 28300, "bytes": 250, "ref": "K2000", "grid": np.arange(18.0, 23.1, 0.5)},
}


def run_chunk(args):
    """One recording with `n` bursts: returns (sent, found, header ok, payload ok, sinr lists)."""
    name, esn0, n, seed0, kw = args
    c = CONFIGS[name]
    bursts = []
    for i in range(n):
        seq = (seed0 + i) & 0xFFFF
        h = F.Header(source="OE3TEC", seq=seq)
        bursts.append(F.build_burst(h, None if c["mode"] is None else F.test_payload(seq, c["bytes"]), c["mode"], c["rate"]))
    y, _ = synth_v1.recording(bursts, esn0, seed=seed0, **kw)
    got = rx_v1.receive(y)
    sent = {(seed0 + i) & 0xFFFF for i in range(n)}
    ok = [b for b in got if b["hdr_ok"] and b["header"].seq in sent]
    pay = [b for b in ok if b["pay_ok"] and b.get("is_test")]
    return n, len(got), len(ok), len(pay), [b["sinr_hdr_db"] for b in ok], [b["sinr_pay_db"] for b in pay]


def point_chunks(name, esn0, frames, kw=None):
    return [(name, esn0, min(BURSTS_PER_RECORDING, frames - i), 1000 * k + zlib.crc32(name.encode()) % 997, kw or {})
            for k, i in enumerate(range(0, frames, BURSTS_PER_RECORDING))]


def points(name, grid, frames, pool, kw=None):
    """All points of a grid: the chunks of every point go to the pool together (enough tasks for all cores)."""
    per = [point_chunks(name, e, frames, kw) for e in grid]
    res = list(pool.map(run_chunk, [c for cs in per for c in cs]))
    out, i = [], 0
    for e, cs in zip(grid, per):
        out.append(point_result(name, e, res[i:i + len(cs)]))
        i += len(cs)
    return out


def point_result(name, esn0, res):
    sent, found, hdr, pay = (sum(r[i] for r in res) for i in range(4))
    return {"config": name, "esn0_db": float(esn0), "sent": sent, "found": found, "header_ok": hdr, "payload_ok": pay,
            "header_rate": hdr / sent, "per": 1 - pay / sent if CONFIGS[name]["mode"] else None,
            "per_given_header": 1 - pay / hdr if hdr and CONFIGS[name]["mode"] else None,
            "sinr_hdr_db": float(np.median(sum((r[4] for r in res), []) or [np.nan])),
            "sinr_pay_db": float(np.median(sum((r[5] for r in res), []) or [np.nan]))}


def crossing(x, p, target):
    """Interpolated x where log10(p) falls through target (from high x downwards: the first crossing), None if not crossed."""
    x, p = np.asarray(x, float), np.log10(np.clip(np.asarray(p, float), 1e-4, None))
    o = np.argsort(x)
    x, p = x[o], p[o]
    t = np.log10(target)
    for i in range(len(x) - 1, 0, -1):
        if p[i] <= t < p[i - 1]:
            return float(x[i - 1] + (t - p[i - 1]) / (p[i] - p[i - 1]) * (x[i] - x[i - 1]))
    return None


def reference(name):
    c = CONFIGS[name]
    if c["ref"] is None:
        return fec_ref("K160", "QPSK 1/2")  # header: QPSK 1/2, K=176 against the K=160 table
    return fec_ref(c["ref"], c["mode"])


def fec_ref(file, mode):
    d = json.loads((REPO / "sim" / f"fec_{file}_thresholds.json").read_text())
    r = d[mode.replace("-", "")]
    return {"PER10": r["EsN0_dB_PER10"], "PER1": r["EsN0_dB_PER1"]}


def timing_table():
    """Burst timing per mode and payload rate (250-byte payload) and the ACK: ms of preamble, header, training, payload."""
    rows = []
    h = F.Header(source="OE3TEC")
    for md in [None] + fec.MODES:
        for rate in ([F.BASE_RATE] if md is None else F.PAYLOAD_RATES):
            x, info = F.build_burst(h, None if md is None else F.test_payload(0, 250), md, rate)
            d = info["durations_ms"]
            rows.append({"mode": "ACK" if md is None else md["name"], "payload_rate": "" if md is None else rate,
                         "bytes": 0 if md is None else 250, **{k: round(v, 2) for k, v in d.items()}})
    return rows


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--frames", type=int, default=300, help="bursts per point")
    p.add_argument("--configs", default=",".join(CONFIGS))
    p.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "v1_sim_7k")
    add_jobs_argument(p)
    p.add_argument("--replot", action="store_true", help="redraw per_v1.png from points.csv and summary.json in --out")
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.replot:
        pts = [{k: (float(v) if k in ("esn0_db", "header_rate") else (None if v == "" else float(v)) if k.startswith("per") else v)
                for k, v in r.items()} for r in csv.DictReader(open(a.out / "points.csv"))]
        return plot(pts, json.loads((a.out / "summary.json").read_text()), a.out)
    pts, summary = [], {}
    with WorkerPool(a.jobs) as pool:
        for name in a.configs.split(","):
            cur = points(name, CONFIGS[name]["grid"], a.frames, pool)
            for q in cur:
                print(name, q, flush=True)
            pts += cur
            ref = reference(name)
            x = [q["esn0_db"] for q in cur]
            hdr = [1 - q["header_rate"] for q in cur]
            per = [q["per"] for q in cur] if CONFIGS[name]["mode"] else None
            s = {"ref": ref, "frames_per_point": a.frames}
            for t, key in zip(TARGETS, ("PER10", "PER1")):
                s[f"header_{key}"] = crossing(x, hdr, t)
                if per:
                    s[f"per_{key}"] = crossing(x, per, t)
                    s[f"per_given_header_{key}"] = crossing(x, [q["per_given_header"] if q["per_given_header"] is not None else 1 for q in cur], t)
                    s[f"loss_{key}_db"] = None if s[f"per_given_header_{key}"] is None else s[f"per_given_header_{key}"] - ref[key]
            summary[name] = s
    with open(a.out / "points.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(pts[0]))
        w.writeheader()
        w.writerows(pts)
    tt = timing_table()
    with open(a.out / "timing.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(tt[0]))
        w.writeheader()
        w.writerows(tt)
    summary["timing_ack_ms"] = next(r for r in tt if r["mode"] == "ACK")
    (a.out / "summary.json").write_text(json.dumps(summary, indent=1))
    plot(pts, summary, a.out)
    print(json.dumps(summary, indent=1))


def plot(pts, summary, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from bench.plot_results import MARKERS, SERIES, style
    SERIES, MARKERS = SERIES + ["#7a3db8"], MARKERS + ["v"]
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    for i, name in enumerate(dict.fromkeys(q["config"] for q in pts)):
        q = [r for r in pts if r["config"] == name]
        x = [r["esn0_db"] for r in q]
        y = [max(r["per"] if r["per"] is not None else 1 - r["header_rate"], 1e-3) for r in q]
        ax.semilogy(x, y, color=SERIES[i], marker=MARKERS[i], ms=4, lw=1.5,
                    label=("header (ACK)" if name == "ack" else name))
        ref = summary[name]["ref"]
        for key in ("PER10", "PER1"):
            ax.plot([ref[key]], [0.1 if key == "PER10" else 0.01], marker="x", color=SERIES[i], ms=8)
    ax.set_ylim(1e-3, 1.05)
    ax.legend(frameon=False, fontsize=8)
    style(ax, "Frame v1, full receiver: PER versus Es/N0 (crosses: ideal-receiver thresholds)", "Es/N0 (dB)", "Packet / header error rate")
    fig.tight_layout()
    fig.savefig(out / "per_v1.png", dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    main()
