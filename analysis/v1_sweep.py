# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Coded loopback sweep: packet error rate of frame v1 versus the equalizer SINR (task 0010 part 3).

    python3 -m analysis.v1_sweep                                   default modes, 250 and 20 bytes, 28.3 ksym/s
    python3 -m analysis.v1_sweep --modes "QPSK 1/2" --sizes 20 --rate 7075 --offsets -2:4      base mode (7.075 ksym/s)
    python3 -m analysis.v1_sweep --cfo 3000 --modes "16-QAM 3/4" --sizes 250 --offsets 0:2      +-3 kHz points

Cabled loopback (switch path `loopback`, RX gain 20) as in task 0007. Each point is a sounder.loopback recording of
frame v1 test bursts (--bursts per point) at a target Es/N0 = design threshold of the mode (ADR 0014) + offset;
TX gain and digital level come from a level model fitted to task 0007 (Es/N0 at 28.3 ksym/s = 15 dB at gain 0,
-12 dBFS, plus the output change of bench/operating_point.json, plus the level change; +3 dB per halving of the
payload symbol rate). The x axis is the measured equalizer SINR of the payload (analysis.rx_v1, pilot based), not
the model. PER = payload CRC-32 failures among bursts whose header decoded; the header decode rate is reported
against the number of bursts sent. Implementation loss = SINR for PER 10 % / 1 % minus the ideal-receiver Es/N0
of sim/fec_K2000_thresholds.json (250 bytes) or sim/fec_K160_thresholds.json (20 bytes).
Outputs in analysis/results/v1_sweep_<UTC>/: points.csv, summary.json, per_<mode>.png. Raw recordings are deleted
after each point unless --keep-raw.
"""
import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from modem import fec
from sounder import frame_v1 as V1

from . import rx_v1
from .snr_sweep import measured_threshold

REPO = Path(__file__).resolve().parent.parent
DESIGN_DB = {"QPSK 1/2": 4.6, "QPSK 2/3": 6.4, "QPSK 3/4": 7.2, "QPSK 5/6": 8.2, "16-QAM 1/2": 10.6, "16-QAM 2/3": 12.6,
             "16-QAM 3/4": 13.7, "16-QAM 5/6": 14.9, "64-QAM 2/3": 18.2, "64-QAM 3/4": 19.5, "64-QAM 5/6": 20.8}
DEFAULT_MODES = ("QPSK 1/2", "QPSK 3/4", "16-QAM 1/2", "16-QAM 3/4", "64-QAM 2/3", "64-QAM 5/6")
ESN0_AT_G0 = 15.0  # task 0007: Es/N0 at TX gain 0, -12 dBFS, 28.3 ksym/s, RX gain 20
MIN_DBFS, MAX_DBFS = -40.0, -12.0


def sim_threshold(name, size):
    f = REPO / "sim" / ("fec_K2000_thresholds.json" if size >= 100 else "fec_K160_thresholds.json")
    t = json.loads(f.read_text())
    return t[name.replace("-QAM", "QAM")]


def settings(target_esn0, rate):
    """(TX gain, digital level dBFS) for a target payload Es/N0 on the loopback."""
    from bench.operating_point import load_table
    rows = sorted((r for r in load_table()["rows"] if r["modulation"] == "qpsk"), key=lambda r: r["gain_set"])
    p0 = rows[0]["lime_dbm"]
    need = target_esn0 - ESN0_AT_G0 - 10 * np.log10(V1.PAYLOAD_RATES[0] / rate)  # dB above gain 0, -12 dBFS
    # lowest gain whose output reaches the target at -12 dBFS; the digital level then trims down to the target
    best = next((r for r in rows if r["lime_dbm"] - p0 >= need), rows[-1])
    level = MAX_DBFS + need - (best["lime_dbm"] - p0)
    return best["gain_set"], float(np.clip(level, MIN_DBFS, MAX_DBFS))


def burst_seconds(name, size, rate, gap_s, ack=False):
    _, info = V1.build_burst(V1.Header(), None if ack else V1.test_payload(0, size), name, rate)
    return info["length"] / V1.FS + gap_s


def point(name, size, rate, target, a, raw_dir, cfo=0.0, ack=False):
    from sounder import loopback
    gain, level = settings(target, rate)
    dur = a.bursts * burst_seconds(name, size, rate, a.gap_ms / 1e3, ack) + 1.0
    tag = f"{'ack' if ack else name.replace(' ', '').replace('/', '')}_{size}_{int(rate)}_t{target:+.1f}_cfo{cfo:+g}"
    # the CLI labels 7.075 ksym/s as 7080
    argv = ["--conducted", "--frame", "v1", "--payload-rate", str(V1.CLI_RATES[V1.rate_index(rate)]), "--tx-gain", str(gain),
            "--rx-gain", str(a.rx_gain), "--rms-dbfs", f"{level:.2f}", "--duration", f"{dur:.1f}", "--gap-ms", str(a.gap_ms),
            "--cfo", str(cfo), "--out", str(raw_dir / tag)]
    argv += ["--ack"] if ack else ["--payload-mode", name, "--payload-bytes", str(size)]
    base = loopback.main(argv)
    rec = base.with_suffix(".cf32")
    y, _ = rx_v1.load(rec)
    bursts = rx_v1.receive(y)
    s = rx_v1.summarize(bursts)
    # bursts on air during the recording: from the decoded sequence numbers (consecutive), else the duration
    sent = (s["seq_last"] - s["seq_first"] + 1 if s["seq_first"] is not None and s["seq_missing_in_range"] is not None
            else int(dur / burst_seconds(name, size, rate, a.gap_ms / 1e3, ack)))
    pay = [b for b in bursts if b["hdr_ok"] and b["pay_ok"] is not None]
    row = {"mode": "ACK" if ack else name, "size": 0 if ack else size, "rate": rate, "cfo_set_hz": cfo,
           "target_esn0_db": target, "tx_gain": gain, "rms_dbfs": level, "bursts_sent": sent, **{k: s[k] for k in (
               "bursts_found", "header_ok", "payload_bursts", "payload_ok", "per", "median_sinr_hdr_db",
               "median_sinr_pay_db", "median_sinr_pay_pilot_db", "median_cfo_hz", "bit_errors")},
           "header_rate_vs_sent": s["header_ok"] / sent if sent else None,
           "sinr_pay_mean_db": 10 * np.log10(np.mean([10 ** (b["sinr_pay_db"] / 10) for b in pay
                                                        if np.isfinite(b["sinr_pay_db"])])) if pay else None,
           "recording": rec.name}
    if not a.keep_raw:
        rec.unlink()
    print(f"{row['mode']:10s} {row['size']:3d} B {int(rate)} target {target:+5.1f} dB (gain {gain:g}, {level:.1f} dBFS): "
          f"headers {s['header_ok']}/{sent}, PER {s['per']}, SINR pay {s['median_sinr_pay_db']:.2f} hdr "
          f"{s['median_sinr_hdr_db']:.2f}", flush=True)
    return row


def summarize(rows):
    out = {}
    for key in dict.fromkeys((r["mode"], r["size"], r["rate"], r["cfo_set_hz"]) for r in rows):
        rr = [r for r in rows if (r["mode"], r["size"], r["rate"], r["cfo_set_hz"]) == key and r["per"] is not None]
        name, size, rate, cfo = key
        if not rr or name == "ACK":
            continue
        ideal = sim_threshold(name, size)
        x = [r["median_sinr_pay_db"] for r in rr]
        per = [max(r["per"], 1e-4) for r in rr]
        m = {"points": len(rr), "ideal_per10_db": ideal["EsN0_dB_PER10"], "ideal_per1_db": ideal["EsN0_dB_PER1"],
             "design_db": DESIGN_DB[name]}
        for t, k in ((0.1, "per10"), (0.01, "per1")):
            v = measured_threshold(x, per, t)
            m[f"sinr_{k}_db"] = v
            m[f"loss_{k}_db"] = None if v is None else v - ideal[f"EsN0_dB_{k.upper()}"]
        out[f"{name} {size} B {int(rate)} cfo {cfo:+g}"] = m
    return out


def plot(rows, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from bench.plot_results import SERIES, style
    for name in dict.fromkeys(r["mode"] for r in rows):
        fig, ax = plt.subplots(figsize=(7, 4.5))
        for i, key in enumerate(dict.fromkeys((r["size"], r["rate"], r["cfo_set_hz"]) for r in rows if r["mode"] == name)):
            rr = sorted((r for r in rows if (r["mode"], r["size"], r["rate"], r["cfo_set_hz"]) == (name, *key)),
                        key=lambda r: r["median_sinr_pay_db"] if name != "ACK" else r["median_sinr_hdr_db"])
            if name == "ACK":
                xs = [r["median_sinr_hdr_db"] for r in rr]
                ys = [max(1 - r["header_rate_vs_sent"], 1e-4) for r in rr]
            else:
                rr = [r for r in rr if r["per"] is not None]
                xs = [r["median_sinr_pay_db"] for r in rr]
                ys = [max(r["per"], 1e-4) for r in rr]
            ax.semilogy(xs, ys, color=SERIES[i % 4], lw=2, marker="o", ms=4,
                        label=f"{key[0]} B, {key[1] / 1e3:.2f} ksym/s" + (f", CFO {key[2]:+g} Hz" if key[2] else ""))
            if name != "ACK":
                th = sim_threshold(name, key[0])
                ax.axvline(th["EsN0_dB_PER10"], color=SERIES[i % 4], lw=0.8, ls="--")
        for t in (0.1, 0.01):
            ax.axhline(t, color="#bdbdbd", lw=0.8)
        ax.set_ylim(1e-3, 1.05)
        ax.legend(frameon=False, fontsize=8)
        style(ax, f"{name}: {'header loss' if name == 'ACK' else 'PER'} on the cabled loopback (dashed: ideal PER 10 %)",
              "Equalizer SINR (dB)", "Header loss" if name == "ACK" else "Packet error rate")
        fig.tight_layout()
        fig.savefig(out / f"per_{name.replace(' ', '_').replace('/', '')}.png", dpi=130)
        plt.close(fig)


def write(rows, out):
    with open(out / "points.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m analysis.v1_sweep", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--modes", default=",".join(DEFAULT_MODES))
    p.add_argument("--sizes", default="250,20")
    p.add_argument("--rate", type=float, default=28300.0)
    p.add_argument("--offsets", default="-3:4", help="target Es/N0 relative to the design threshold, from:to in 1 dB")
    p.add_argument("--bursts", type=int, default=500)
    p.add_argument("--gap-ms", type=float, default=10.0)
    p.add_argument("--rx-gain", type=float, default=20.0)
    p.add_argument("--cfo", type=float, default=0.0, help="also run each point at +cfo and -cfo")
    p.add_argument("--ack", action="store_true", help="header-only ACK bursts at the base rate (targets: QPSK 1/2 design)")
    p.add_argument("--keep-raw", action="store_true")
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    lo, hi = (float(v) for v in a.offsets.split(":"))
    offs = np.arange(lo, hi + 0.5, 1.0)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = a.out or REPO / "analysis" / "results" / f"v1_sweep_{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    raw_dir = REPO / "recordings" / f"v1_sweep_{stamp}"
    raw_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    cfos = (a.cfo, -a.cfo) if a.cfo else (0.0,)
    if a.ack:
        for o in offs:  # ACK header at 7.075 ksym/s (ADR 0019): its Es/N0 is 6 dB above a 28.3 k payload at the same level
            rows.append(point("QPSK 1/2", 0, V1.BASE_RATE, DESIGN_DB["QPSK 1/2"] + o, a, raw_dir, ack=True))
            write(rows, out)
    else:
        for name in a.modes.split(","):
            name = fec.mode(name)["name"]
            for size in (int(s) for s in a.sizes.split(",")):
                for cfo in cfos:
                    for o in offs:
                        rows.append(point(name, size, a.rate, DESIGN_DB[name] + o, a, raw_dir, cfo))
                        write(rows, out)
    summary = {"rx_gain": a.rx_gain, "bursts_per_point": a.bursts, "rate": a.rate, "results": summarize(rows)}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    plot(rows, out)
    print(json.dumps(summary["results"], indent=1))
    print("results in", out)
    return rows


if __name__ == "__main__":
    main()
