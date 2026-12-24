# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Tables and plot of the task 0013 results (long bursts under fast fading) from analysis/results/long_burst_0013/.

    python3 -m analysis.long_burst_report [--dir analysis/results/long_burst_0013]

Reads study_*/raw.json (analysis.long_burst_study) and link_<variant>/*/summary.json (analysis.link_test --fake with --compare-sim) and
writes study_tables.md, link_tables.md, summary.json and per_codeword.png (codeword failure rate versus codeword index, before / after).
"""
import argparse
import json
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
LABEL = {"before": "before (phase wrap)", "after": "after (unwrapped)", "oracle": "oracle (true gain)", "simrx3": "sim receiver (W=3)",
         "simrx5": "sim receiver (W=5)", "nosfo": "after, no clock search", "sfo50": "after, +50 ppm clock", "sfom50": "after, -50 ppm clock",
         "sfo50_nosfo": "+50 ppm, no clock search"}
ORDER = list(LABEL)


def db(x):
    return float(10 * np.log10(x)) if x > 1e-30 else float("nan")


def load_studies(d, names=("study_fd13", "study_fd5")):
    out = []
    for n in names:
        if (d / n / "raw.json").exists():
            out += json.loads((d / n / "raw.json").read_text())
    return out


def clock_table(d):
    """Sample-clock search: PER of 2048-byte bursts at fd 13.4 Hz, 30 dB, estimate statistics (true offset 0 / +-50 ppm, resampled recording)."""
    res = {}
    for n in ("study_sfo", "study_sfo2"):
        if (d / n / "raw.json").exists():
            for r in json.loads((d / n / "raw.json").read_text()):
                res[r["variant"]] = r
    if not res:
        return ""
    names = {"after": ("search, 12-pilot tracker (default)", 0), "sfoh3": ("search, 3-pilot tracker", 0), "sfoh5": ("search, 5-pilot tracker", 0),
             "nosfo": ("no search", 0), "sfo50": ("+50 ppm, search, 12-pilot tracker (default)", 50), "sfo50_h3": ("+50 ppm, search, 3-pilot tracker", 50),
             "sfo50_h5": ("+50 ppm, search, 5-pilot tracker", 50), "sfo50_nosfo": ("+50 ppm, no search", 50), "sfom50": ("-50 ppm, search (default)", -50)}
    out = ["\n## Sample-clock search over long bursts (2048 bytes, fd 13.4 Hz, 30 dB, 16-QAM 1/2)\n",
           "True clock offset of the emulated recording: 0 or +-50 ppm (recording resampled by cubic interpolation, the sign convention of the "
           "estimate is the opposite of the injected one). Estimate = `sfo_ppm` of the receiver; std over bursts.\n",
           "| Variant | PER all | cw 0 | cw 1 | cw 2 | cw 3 | cw 4 | estimate mean (ppm) | estimate std (ppm) | bursts |", "|---|---|---|---|---|---|---|---|---|---|"]
    for v, (label, _) in names.items():
        if v not in res:
            continue
        r = res[v]
        p, _n = per_cw(r)
        rows = [x for x in r["rows"] if "cw" in x]
        e = np.array([i["eps_ppm"] for i in r["info"]])
        out.append(f"| {label} | {1 - np.mean([x['ok'] for x in rows]):.3f} | " + " | ".join(f"{x:.3f}" for x in p) + f" | {e.mean():.1f} | {e.std():.1f} | {r['bursts']} |")
    return "\n".join(out) + "\n"


def per_cw(r):
    rows = [x for x in r["rows"] if "cw" in x]
    return [1 - float(np.mean([x["ok"] for x in rows if x["cw"] == k])) for k in range(r["ncw"])], [sum(1 for x in rows if x["cw"] == k) for k in range(r["ncw"])]


def study_tables(res):
    keys = sorted({(r["fd"], r["bytes"], r["snr34"]) for r in res}, key=lambda k: (-k[0], -k[1], -k[2]))
    out = ["# Long bursts, 16-QAM 1/2 at 28.3 ksym/s, flat Rayleigh emulator + AWGN (task 0013)\n"]
    out.append("Codeword failure rate (CRC-32) per codeword index of the burst; SNR = average-power SNR in 34 kHz; the last column is the "
               "number of bursts. `before` = repository receiver, `after` = with the phase unwrapping fix, `oracle` = true emulator gain "
               "(times one fitted complex constant and a phase ramp), `simrx` = receiver of sim/fading_coded.py (W 3 / 5 pilots, as sim/fading_run.py) "
               "on the same equalizer outputs.\n")
    for fd, nb, snr in keys:
        sel = {r["variant"]: r for r in res if (r["fd"], r["bytes"], r["snr34"]) == (fd, nb, snr)}
        ncw = next(iter(sel.values()))["ncw"]
        out.append(f"\n## fd {fd:g} Hz, {nb} bytes ({ncw} codewords), {snr:g} dB\n")
        out.append("| Receiver | PER all | " + " | ".join(f"cw {k}" for k in range(ncw)) + " | headers lost | bursts |")
        out.append("|---|---|" + "---|" * ncw + "---|---|")
        for v in ORDER:
            if v not in sel:
                continue
            r = sel[v]
            p, n = per_cw(r)
            rows = [x for x in r["rows"] if "cw" in x]
            allp = 1 - float(np.mean([x["ok"] for x in rows]))
            lost = sum(1 for x in r["rows"] if x.get("lost"))
            out.append(f"| {LABEL[v]} | {allp:.3f} | " + " | ".join(f"{x:.3f}" for x in p) + f" | {lost} | {r['bursts']} |")
    # channel estimate / noise estimate tables
    out.append("\n## Channel-estimate error and noise-variance estimate (receiver `before` and `after`, 2048 bytes, 30 dB)\n")
    out.append("Gain error = mean |g_est - g_true|^2 over the symbols of a codeword divided by the mean |g_true|^2 (g_true: emulator gain times the fitted "
               "equalizer constant and ramp). Noise ratio = noise variance used by the receiver (one value per burst) over the actual "
               "error power of the codeword against the true transmitted symbols and the true gain (median over codewords, dB).\n")
    out.append("| fd (Hz) | Receiver | median gain error (dB) | mean gain error (dB) | 99th percentile (dB) | noise est/true median (dB) | by codeword (dB) | SINR est - true (dB) |")
    out.append("|---|---|---|---|---|---|---|---|")
    for fd, nb, snr in keys:
        if nb != 2048 or snr != 30:
            continue
        for v in ("before", "after", "oracle"):
            r = next((x for x in res if x["variant"] == v and (x["fd"], x["bytes"], x["snr34"]) == (fd, nb, snr)), None)
            if r is None:
                continue
            rows = [x for x in r["rows"] if "cw" in x]
            g = np.array([x["gerr"] for x in rows])
            nvr = [db(float(np.median([x["nv_est"] / x["nv_true"] for x in rows if x["cw"] == k]))) for k in range(r["ncw"])]
            sb = float(np.median([x["sinr_est_db"] - x["sinr_true_db"] for x in rows]))
            out.append(f"| {fd:g} | {LABEL[v]} | {db(np.median(g)):.1f} | {db(g.mean()):.1f} | {db(np.percentile(g, 99)):.1f} | "
                       f"{db(float(np.median([x['nv_est'] / x['nv_true'] for x in rows]))):.2f} | " + " ".join(f"{x:.2f}" for x in nvr) + f" | {sb:.2f} |")
    out.append("\nGain error in 8 time bins along the payload (median over bursts of the per-bin error, dB), 2048 bytes, 30 dB:\n")
    out.append("| fd (Hz) | Receiver | bin 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |")
    out.append("|---|---|---|---|---|---|---|---|---|---|")
    for fd, nb, snr in keys:
        if nb != 2048 or snr != 30:
            continue
        for v in ("before", "after"):
            r = next((x for x in res if x["variant"] == v and (x["fd"], x["bytes"], x["snr34"]) == (fd, nb, snr)), None)
            if r is None or not r["bins"]:
                continue
            b = np.array(r["bins"])
            out.append(f"| {fd:g} | {LABEL[v]} | " + " | ".join(f"{db(float(np.median(b[:, k]))):.1f}" for k in range(b.shape[1])) + " |")
    # failure rate versus SINR
    out.append("\n## Codeword failure rate versus the pilot-derived SINR of the codeword (2048 bytes, 30 and 25 dB pooled)\n")
    out.append("SINR = mean |g_est|^2 of the codeword over the burst noise variance estimate; the last rows give the failure rate versus the "
               "EESM (beta 8) of the TRUE per-symbol SNR, i.e. what a perfectly tracked receiver sees.\n")
    edges = [-99, 14, 18, 22, 26, 30, 99]
    out.append("| fd | Receiver | key | " + " | ".join(f"{lo}..{hi}" for lo, hi in zip(edges[:-1], edges[1:])) + " |")
    out.append("|---|---|---|" + "---|" * (len(edges) - 1))
    for fd in sorted({r["fd"] for r in res}, reverse=True):
        for v in ("before", "after", "oracle"):
            rs = [r for r in res if r["variant"] == v and r["fd"] == fd and r["bytes"] == 2048]
            rows = [x for r in rs for x in r["rows"] if "cw" in x]
            if not rows:
                continue
            for key, name in (("sinr_est_db", "pilot SINR"), ("eesm_db", "true EESM")):
                a = np.array([x[key] for x in rows])
                ok = np.array([x["ok"] for x in rows])
                cells = []
                for lo, hi in zip(edges[:-1], edges[1:]):
                    s = (a >= lo) & (a < hi)
                    cells.append(f"{1 - ok[s].mean():.3f} ({s.sum()})" if s.sum() >= 5 else f"- ({s.sum()})")
                out.append(f"| {fd:g} | {LABEL[v]} | {name} | " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"


def plot(res, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    combos = [(13.4, 2048, 30.0), (13.4, 2048, 25.0), (5.0, 2048, 30.0), (13.4, 512, 30.0)]
    combos = [c for c in combos if any((r["fd"], r["bytes"], r["snr34"]) == c for r in res)]
    fig, axes = plt.subplots(1, len(combos), figsize=(4.2 * len(combos), 3.6), squeeze=False)
    style = {"before": ("#c0392b", "o-"), "after": ("#1f77b4", "s-"), "oracle": ("#2c3e50", "^--"), "simrx3": ("#7f8c8d", "d:"), "simrx5": ("#7f8c8d", "d:")}
    for ax, (fd, nb, snr) in zip(axes[0], combos):
        for r in res:
            if (r["fd"], r["bytes"], r["snr34"]) != (fd, nb, snr) or r["variant"] not in style:
                continue
            p, n = per_cw(r)
            ax.plot(range(len(p)), 100 * np.array(p), style[r["variant"]][1], color=style[r["variant"]][0], label=LABEL[r["variant"]])
        ax.set_title(f"fd {fd:g} Hz, {nb} B, {snr:g} dB")
        ax.set_xlabel("codeword index in the burst")
        ax.set_ylabel("codeword failure rate (%)")
        ax.set_xticks(range(max(2, int(np.ceil(nb / 496)))))
        ax.set_ylim(bottom=0)
        ax.grid(alpha=0.3)
    axes[0][0].legend(fontsize=7)
    fig.suptitle("16-QAM 1/2, 28.3 ksym/s, flat Rayleigh + AWGN: codeword failure rate versus codeword index", fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def link_tables(d):
    rows = {}
    for v in ("before", "after"):
        for f in sorted((d / f"link_{v}").glob("*/summary.json")):
            for s in json.loads(f.read_text()):
                rows[(v, s["snr34_db"], s["fd_hz"], s["burst_bytes"])] = s
    if not rows:
        return "", {}
    out = ["# Closed-loop link test, fake radio, 60 s protocol time per run (task 0013)\n",
           "Goodput in protocol time (kbps); simulation = sim/ratecontrol.py with the same SNR convention (three seeds of 300 s); ratio = measured / simulation; "
           "cw PER = codeword failure rate of the run; nofb = exchanges without feedback (lost data header or ACK).\n",
           "| SNR (dB) | fd (Hz) | burst (B) | sim kbps | before kbps (ratio) | before cw PER / nofb | after kbps (ratio) | after cw PER / nofb |", "|---|---|---|---|---|---|---|---|"]
    keys = sorted({k[1:] for k in rows}, key=lambda k: (-k[1], -k[2], -k[0]))
    summ = {}
    for snr, fd, b in keys:
        cells, sim = [], None
        for v in ("before", "after"):
            s = rows.get((v, snr, fd, b))
            if s is None:
                cells += ["", ""]
                continue
            sim = s["sim"]["goodput_kbps"]
            cells += [f"{s['goodput_protocol_kbps']:.1f} ({s['sim']['goodput_ratio']:.2f})", f"{s['codeword_per']:.3f} / {s['no_feedback_fraction']:.3f}"]
            summ[f"{v}_snr{snr:g}_fd{fd:g}_b{b}"] = {"goodput_kbps": s["goodput_protocol_kbps"], "sim_kbps": sim, "ratio": s["sim"]["goodput_ratio"],
                                                       "cw_per": s["codeword_per"], "no_feedback": s["no_feedback_fraction"], "sim_cw_per": s["sim"]["cw_per"]}
        out.append(f"| {snr:g} | {fd:g} | {b} | {sim:.1f} | " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n", summ


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", type=Path, default=REPO / "analysis" / "results" / "long_burst_0013")
    a = p.parse_args(argv)
    res = load_studies(a.dir)
    summary = {}
    if res:
        (a.dir / "study_tables.md").write_text(study_tables(res) + clock_table(a.dir))
        plot(res, a.dir / "per_codeword.png")
        summary["study"] = [{k: v for k, v in r.items() if k in ("variant", "fd", "bytes", "snr34", "bursts")} | {"per_by_cw": per_cw(r)[0], "n_by_cw": per_cw(r)[1]} for r in res]
    txt, ls = link_tables(a.dir)
    if txt:
        (a.dir / "link_tables.md").write_text(txt)
        summary["link"] = ls
    (a.dir / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
    print(f"results in {a.dir}")


if __name__ == "__main__":
    main()
