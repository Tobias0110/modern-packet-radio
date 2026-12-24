# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Turn the small result folders of the latency tools (bench/latency_*.py, task 0053 item 2) into ONE table: median, p90, max (min, n, missed) per
path, as markdown and JSON. Reads every `results.json` under the given folders (default: bench/results/latency_*_*/); no raw recordings needed.

    python3 -m bench.latency_analyze bench/results/latency_lime_tx_20261105 bench/results/latency_echo_20261105 --out bench/results/latency_summary_20261105
    python3 -m bench.latency_analyze                      all bench/results/latency_* folders

Values are shown in ms (count metrics as they are). The ladder rows (step `ladder`) go into a second table: Lime gain, level at the HackRF input,
HackRF RX gain pair, expected and measured burst level, SNR, bursts found against bursts sent.
"""
import argparse
import json
import sys
from pathlib import Path

from . import latency_common as LC

REPO = LC.REPO


def load(paths):
    res = []
    for p in paths:
        p = Path(p)
        files = [p] if p.is_file() else sorted(p.glob("**/results.json"))
        for f in files:
            try:
                r = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if str(r.get("tool", "")).startswith("bench.latency_"):
                r["_file"] = str(f)
                res.append(r)
    return res


def table_rows(results):
    rows = []
    for r in results:
        for name, m in r.get("metrics", {}).items():
            vals = m.get("values", [])
            st = LC.stats(vals)
            scale = 1e3 if m.get("unit", "s") == "s" else 1.0
            row = {"step": r["step"], "path": name, "unit": "ms" if scale == 1e3 else m.get("unit", ""), "n": st["n"], "reps": len(vals),
                   "missed": len(vals) - st["n"], "description": m.get("description", ""), "folder": Path(r["_file"]).parent.name}
            for k in ("median", "p90", "max", "min"):
                row[k] = None if st["n"] == 0 else st[k] * scale
            rows.append(row)
    return rows


def ladder_rows(results):
    out = []
    for r in results:
        for row in r.get("ladder", {}).get("rows", []):
            c = row.get("check", {})
            out.append({"lime_gain": row["lime_gain"], "lime_dbm": row["lime_dbm"], "at_hackrf_dbm": row["at_hackrf_dbm"], "hackrf_rx": row.get("hackrf_rx"),
                        "expected_rms_dbfs": row.get("expected_rms_dbfs"), "measured_rms_dbfs": c.get("level_dbfs_median"),
                        "measured_dbm": c.get("level_dbm_median"), "expected_snr_db": row.get("expected_snr_34k_db"), "measured_snr_db": c.get("snr_34k_db_est"),
                        "found": c.get("n_bursts_found"), "sent_min": c.get("n_bursts_expected_min"), "clipped": c.get("clipped"),
                        "refused": row.get("refused")})
    return out


def notes(results):
    out = []
    for r in results:
        info = r.get("info") or {}
        if info.get("fallback"):
            out.append(f"{r['step']}: {info['fallback']}")
        if info.get("stamp_ignored"):
            out.append(f"{r['step']}: the driver ignored the time stamp for lead(s) {info['stamp_ignored']} ms (bursts left before the stamp)")
        if info.get("method"):
            out.append(f"{r['step']}: method {info['method']}")
        for k, v in (info.get("missing") or {}).items():
            if v:
                out.append(f"{r['step']}: {v} repetitions of {k} without a burst found")
    return out


def f(v, d=1):
    return "-" if v is None else f"{v:.{d}f}"


def markdown(rows, lrows, nts, results):
    s = ["# Latency summary (task 0053 item 2)", "", "Sources: " + ", ".join(sorted({Path(r['_file']).parent.name for r in results})), "",
         "| step | path / metric | unit | n | missed | median | p90 | max | min |", "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        s.append(f"| {r['step']} | {r['path']} | {r['unit']} | {r['n']} | {r['missed']} | {f(r['median'])} | {f(r['p90'])} | {f(r['max'])} | {f(r['min'])} |")
    if lrows:
        s += ["", "## Known-level ladder", "", "| Lime gain | Lime dBm | at HackRF dBm | HackRF RX | expected dBFS | measured dBFS | measured dBm | SNR exp. | SNR meas. | found / one cycle (TX repeats until its duration ends) | clipped |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in lrows:
            s.append(f"| {r['lime_gain']:g} | {f(r['lime_dbm'])} | {f(r['at_hackrf_dbm'])} | {r['hackrf_rx'] or r['refused']} | {f(r['expected_rms_dbfs'])} | "
                     f"{f(r['measured_rms_dbfs'])} | {f(r['measured_dbm'])} | {f(r['expected_snr_db'])} | {f(r['measured_snr_db'])} | "
                     f"{r['found']} / {r['sent_min']} | {r['clipped']} |")
    if nts:
        s += ["", "## Notes", ""] + [f"- {n}" for n in nts]
    return "\n".join(s) + "\n"


def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folders", nargs="*", type=Path, help="result folders (default bench/results/latency_*)")
    p.add_argument("--out", type=Path, help="folder for summary.md / summary.json (default: print only)")
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    folders = a.folders or sorted((REPO / "bench" / "results").glob("latency_*"))
    results = load(folders)
    if not results:
        print("no latency results found", file=sys.stderr)
        return 1
    rows, lrows, nts = table_rows(results), ladder_rows(results), notes(results)
    md = markdown(rows, lrows, nts, results)
    print(md)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "summary.md").write_text(md)
        (a.out / "summary.json").write_text(json.dumps({"table": rows, "ladder": lrows, "notes": nts, "sources": [r["_file"] for r in results]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
