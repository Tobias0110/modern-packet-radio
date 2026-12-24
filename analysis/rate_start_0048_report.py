# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0048 item 6: tables, plots and the T_valid derivation from `analysis/results/rate_start_0048/results.json` and `field_gaps.json`.

    python3 -m analysis.rate_start_0048_report [--dir analysis/results/rate_start_0048]

Reads results_full.json (rename the output of rate_start_0048: it is bulky and stays out of the repository) or results.json; writes the compact
results.json (means over the three SNR points), first_contact.csv, age.csv, mix.csv (one row per cell), tables.md (the numbers quoted in report.md), derived.json (T_valid per profile)
and four small PNGs. T_valid derivation (docs/native-interface.md 6a): a ping costs C kbit/s on a burst whose channel did not change and gains B
kbit/s when it did (both from the `age` part: the ping variant against the stale estimate, channels awgn and stepN); it pays when
p(gap) * B > (1 - p(gap)) * C, i.e. p(gap) > C / (B + C), where p(gap) is the measured probability that the link's SNR changed by more than N dB
within the gap (field data, `field_gaps.json`). T_valid is the gap at which p(gap) reaches that break-even (log-linear interpolation of the
measured gap table).
"""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parent / "results" / "rate_start_0048"
SNRS = (10.0, 16.0, 22.0)


def mean_cells(d, fmt, field, k=0):
    v = [d[fmt.format(s=s)][field][k] for s in SNRS if fmt.format(s=s) in d]
    return float(np.nanmean(v)) if v else float("nan")


KEEP = {   # CSV columns (value and, where it matters, the 95 % half width)
    "first": ["gp10", "gp10_ci", "d_gp10", "d_gp10_ci", "t_final", "t_msg1", "err_db", "rms_err_db", "rate_rel", "rate_hi", "pings", "lost", "gave_up"],
    "age": ["abs_err_db", "err_db", "too_high", "too_low", "orc_rate"] + [f"{v}" for v in ("oracle", "stale", "grow_T10", "grow_T120", "ping_T10", "ping_T120", "cost_T10",
            "cost_T120", "always")] + [f"d_{v}" for v in ("stale", "grow_T10", "grow_T120", "ping_T10", "ping_T120", "cost_T10", "cost_T120", "always")],
    "mix": ["gp", "gp_ci", "d_gp_vs_none", "d_gp_vs_none_ci", "pings", "unreach", "gave_up", "lost_frac", "mobile_frac", "gp_<10s", "gp_10-100s", "gp_>100s"],
}


def write_csvs(res, out):
    for part, name, keys in (("first", "first_contact", ("channel", "snr34_db", "policy", "size")), ("age", "age", ("channel", "snr34_db", "gap_s", "size")),
                             ("mix", "mix", ("channel", "snr34_db", "policy"))):
        rows = []
        for key, c in sorted(res[part].items()):
            row = dict(zip(keys, key.split("|")))
            for f, v in c.items():
                if f in KEEP[part]:
                    row[f] = round(v[0], 3)
                if f.replace("_ci", "") in c and f.endswith("_ci"):
                    pass
            for f in KEEP[part]:
                if f.endswith("_ci") and f[:-3] in c and c[f[:-3]][1] == c[f[:-3]][1]:
                    row[f] = round(c[f[:-3]][1], 3)
            rows.append(row)
        with open(out / f"{name}.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]), restval="")
            w.writeheader()
            w.writerows(rows)


def compact(res, fg, derived):
    """results.json: everything the report quotes, means over the three SNR points (per-SNR cells are in the CSVs)."""
    out = {"meta": res["meta"], "derived_t_valid": derived, "field_gaps": fg, "first": {}, "age": {}, "mix": {}}
    for part, idx in (("first", (0, 2, 3)), ("age", (0, 2, 3)), ("mix", (0, 2))):
        groups = {}
        for key in res[part]:
            parts = key.split("|")
            groups.setdefault("|".join(parts[i] for i in idx), []).append(key)
        for g, keys in groups.items():
            cell = {}
            for f in res[part][keys[0]]:
                v = np.array([res[part][k][f] for k in keys], float)
                cell[f] = [round(float(np.nanmean(v[:, 0])), 3), round(float(np.sqrt(np.nanmean(v[:, 1] ** 2))) / np.sqrt(len(keys)), 3)]
            out[part][g] = cell
    return out


def md_table(head, rows, fmt="{:.1f}"):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        out.append("| " + " | ".join(x if isinstance(x, str) else fmt.format(x) for x in r) + " |")
    return "\n".join(out)


def derive(res, fg):
    """T_valid per class and burst size from the break-even probability."""
    age = res["age"]
    gaps = sorted({float(k.split("|")[2]) for k in age})
    out = {}
    for size in (2048, 7936):
        # cost of a ping when nothing changed: ping variant minus stale variant on the static channel, gap 10 s (ping happens at T = 10 s)
        cost = -(mean_cells(age, f"awgn|{{s}}|30.0|{size}", "d_ping_T10") - mean_cells(age, f"awgn|{{s}}|30.0|{size}", "d_stale"))
        for step in (3, 6, 10):
            gain = mean_cells(age, f"step{step}|{{s}}|30.0|{size}", "d_ping_T10") - mean_cells(age, f"step{step}|{{s}}|30.0|{size}", "d_stale")
            pstar = cost / (gain + cost) if gain > 0 else float("inf")
            for cls in ("fixed", "mobile"):
                pts = [(g, fg["gaps"][f"{cls}|{g:g}"][f"frac_gt{step}db"]) for g in (1.0, 3.0, 10.0, 30.0, 100.0, 300.0, 600.0) if f"{cls}|{g:g}" in fg["gaps"]]
                xs, ys = np.log([p[0] for p in pts]), np.array([p[1] for p in pts])
                above = np.nonzero(ys >= pstar)[0]
                if pstar == float("inf"):
                    tv = "never (a step of this size costs less than the ping)"
                elif not len(above):
                    tv = f">{pts[-1][0]:g}"
                elif above[0] == 0:
                    tv = f"<{pts[0][0]:g}"
                else:
                    i = above[0]
                    f = (pstar - ys[i - 1]) / max(ys[i] - ys[i - 1], 1e-9)
                    tv = f"{float(np.exp(xs[i - 1] + f * (xs[i] - xs[i - 1]))):.0f}"
                out[f"{cls}|{size}|{step}dB"] = dict(cost_kbit_s=cost, gain_kbit_s=gain, p_break_even=pstar, t_valid_s=tv,
                                                     p_at_gap={f"{g:g}": float(y) for (g, _), y in zip(pts, ys)})
    return out


def plots(res, fg, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"figure.dpi": 90, "font.size": 8})
    # 1 first contact
    pols = ["a", "b", "b2", "c0", "c2", "c4", "d"]
    fig, ax = plt.subplots(1, 3, figsize=(10, 3), sharey=False)
    for a, size in zip(ax, (256, 2048, 7936)):
        for j, ch in enumerate(("awgn", "fade5", "fade13", "drift")):
            v = [mean_cells(res["first"], f"{ch}|{{s}}|{p}|{size}", "gp10") for p in pols]
            a.bar(np.arange(len(pols)) + (j - 1.5) * 0.2, v, 0.2, label=ch)
        a.set_xticks(range(len(pols)))
        a.set_xticklabels(pols)
        a.set_title(f"{size} B x 10 messages")
        a.set_ylabel("goodput kbit/s")
    ax[0].legend()
    fig.tight_layout()
    fig.savefig(out / "first_contact.png")
    plt.close(fig)
    # 2 age
    gaps = [1.0, 3.0, 10.0, 30.0, 100.0, 300.0, 600.0]
    fig, ax = plt.subplots(1, 3, figsize=(10, 3))
    for ch in ("awgn", "fade5", "fade13", "drift", "step6", "fade5step6"):
        ax[0].plot(gaps, [mean_cells(res["age"], f"{ch}|{{s}}|{g}|7936", "abs_err_db") for g in gaps], marker="o", label=ch)
        ax[1].plot(gaps, [mean_cells(res["age"], f"{ch}|{{s}}|{g}|7936", "d_stale") for g in gaps], marker="o", label=ch)
    ax[0].set_ylabel("|estimate - channel| dB")
    ax[1].set_ylabel("goodput stale - oracle, kbit/s (7.9 kB)")
    for v, lab in (("d_stale", "stale"), ("d_grow_T10", "grow T10"), ("d_ping_T10", "ping T10"), ("d_always", "always ping")):
        ax[2].plot(gaps, [mean_cells(res["age"], f"drift|{{s}}|{g}|7936", v) for g in gaps], marker="o", label=lab)
    ax[2].set_title("drift, 7.9 kB")
    for a in ax:
        a.set_xscale("log")
        a.set_xlabel("age of the estimate, s")
    ax[0].legend(fontsize=6)
    ax[2].legend(fontsize=6)
    fig.tight_layout()
    fig.savefig(out / "age.png")
    plt.close(fig)
    # 3 field data
    fig, ax = plt.subplots(1, 2, figsize=(8, 3))
    for cls, col in (("fixed", "C0"), ("mobile", "C3")):
        pts = [fg["gaps"][f"{cls}|{g:g}"] for g in (0.25, 1.0, 3.0, 10.0, 30.0, 100.0, 300.0, 600.0) if f"{cls}|{g:g}" in fg["gaps"]]
        x = [p["gap_s"] for p in pts]
        ax[0].plot(x, [p["median_abs_db"] for p in pts], col, marker="o", label=f"{cls} median")
        ax[0].plot(x, [p["p90_abs_db"] for p in pts], col, marker="s", ls="--", label=f"{cls} p90")
        for thr, ls in (("frac_gt3db", "-"), ("frac_gt6db", "--")):
            ax[1].plot(x, [p[thr] for p in pts], col, ls=ls, marker="o", label=f"{cls} > {thr[8:-2]} dB")
    for a in ax:
        a.set_xscale("log")
        a.set_xlabel("gap between two reports of one link, s")
    ax[0].set_ylabel("|SNR difference| dB")
    ax[1].set_ylabel("fraction of pairs")
    ax[0].legend(fontsize=6)
    ax[1].legend(fontsize=6)
    fig.tight_layout()
    fig.savefig(out / "field_gaps.png")
    plt.close(fig)
    # 4 mix
    chs = ("awgn", "fade5", "fade13", "drift", "steps", "fade5steps", "walk", "fade5walk")
    pols = ["always", "cost_T10", "cost_T100", "prof_fixed", "prof_mobile", "prof_auto", "none_heard_blend", "oracle"]
    fig, ax = plt.subplots(figsize=(9, 3.2))
    for j, p in enumerate(pols):
        v = [mean_cells(res["mix"], f"{ch}|{{s}}|{p}", "d_gp_vs_none") for ch in chs]
        ax.bar(np.arange(len(chs)) + (j - len(pols) / 2) * 0.1, v, 0.1, label=p)
    ax.set_xticks(range(len(chs)))
    ax.set_xticklabels(chs)
    ax.set_ylabel("goodput minus 'none', kbit/s")
    ax.axhline(0, color="k", lw=0.5)
    ax.legend(fontsize=6, ncol=4)
    fig.tight_layout()
    fig.savefig(out / "mix.png")
    plt.close(fig)


def tables(res, fg, derived):
    t = []
    chs = ("awgn", "fade5", "fade13", "drift")
    pols = ["a", "b", "b2", "c0", "c2", "c4", "c2+3", "c2-3", "c2_old", "d", "dB", "d_nohear"]
    for size in (256, 2048, 7936):
        t.append(f"\n### (i) first 10 messages of {size} B: goodput kbit/s (mean over 3 SNR points, 200 seeds; paired difference to (a) in brackets)\n")
        rows = []
        for p in pols:
            r = [p]
            for ch in chs:
                g, dg = mean_cells(res["first"], f"{ch}|{{s}}|{p}|{size}", "gp10"), mean_cells(res["first"], f"{ch}|{{s}}|{p}|{size}", "d_gp10")
                r.append(f"{g:.1f} ({dg:+.1f})")
            r.append(f"{np.mean([mean_cells(res['first'], f'{ch}|{{s}}|{p}|{size}', 'd_gp10') for ch in chs]):+.1f}")
            r.append("{:.2f}".format(np.mean([mean_cells(res["first"], f"{ch}|{{s}}|{p}|{size}", "t_final") for ch in chs])))
            r.append(" / ".join("{:.1f}".format(np.mean([mean_cells(res["first"], f"{ch}|{{s}}|{p}|{size}", "rms_err_db")])) for ch in chs))
            r.append("{:.0f} %".format(100 * np.mean([mean_cells(res["first"], f"{ch}|{{s}}|{p}|{size}", "rate_hi") for ch in chs])))
            rows.append(r)
        t.append(md_table(["policy", *chs, "mean gain vs a", "t to final mode s", "rms est. error dB (awgn / fade5 / fade13 / drift)", "first mode too high"], rows))
    t.append("\n### (ii) goodput of one 7.9 kB burst after a gap, minus the oracle (kbit/s; oracle 44-70 kbit/s), mean over 3 SNR points\n")
    for ch in ("awgn", "fade5", "drift", "step6", "fade5step6"):
        rows = []
        for v in ("stale", "grow_T10", "ping_T10", "cost_T10", "always"):
            rows.append([v] + [f"{mean_cells(res['age'], f'{ch}|{{s}}|{g}|7936', 'd_' + v):+.1f}" for g in (1.0, 10.0, 30.0, 100.0, 300.0, 600.0)])
        t.append(f"\n{ch}: |estimate - channel| = " + ", ".join(f"{mean_cells(res['age'], f'{ch}|{{s}}|{g}|7936', 'abs_err_db'):.1f}" for g in (1.0, 10.0, 30.0, 100.0, 300.0, 600.0)) + " dB at the gaps below\n")
        t.append(md_table(["variant", "1 s", "10 s", "30 s", "100 s", "300 s", "600 s"], rows))
    t.append("\n### T_valid derivation (break-even probability of a channel change of N dB within the gap)\n")
    t.append(md_table(["class", "burst", "step", "ping cost kbit/s", "ping gain kbit/s", "break-even p", "T_valid s"],
                      [[k.split("|")[0], k.split("|")[1] + " B", k.split("|")[2], f"{v['cost_kbit_s']:.1f}", f"{v['gain_kbit_s']:.1f}", f"{v['p_break_even']:.2f}" if v["p_break_even"] != float("inf") else "-", v["t_valid_s"]]
                       for k, v in derived.items()]))
    t.append("\n### (iii)/(iv) traffic mix: goodput kbit/s, mean over 3 SNR points; in brackets the paired difference to 'none' (today)\n")
    chs2 = ("awgn", "fade5", "fade13", "drift", "steps", "fade5steps", "walk", "fade5walk")
    names = sorted({k.split("|")[2] for k in res["mix"]})
    rows = []
    for p in names:
        r = [p] + [f"{mean_cells(res['mix'], f'{ch}|{{s}}|{p}', 'gp'):.1f} ({mean_cells(res['mix'], f'{ch}|{{s}}|{p}', 'd_gp_vs_none'):+.1f})" for ch in chs2]
        r.append(f"{np.mean([mean_cells(res['mix'], f'{ch}|{{s}}|{p}', 'd_gp_vs_none') for ch in chs2]):+.2f}")
        r.append(f"{np.mean([mean_cells(res['mix'], f'{ch}|{{s}}|{p}', 'pings') for ch in chs2]):.1f}")
        r.append(f"{np.mean([mean_cells(res['mix'], f'{ch}|{{s}}|{p}', 'gave_up') for ch in chs2]):.2f}")
        rows.append(r)
    t.append(md_table(["policy", *chs2, "mean gain", "pings / 60 msg", "bursts given up"], rows))
    return "\n".join(t)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default=str(OUT))
    a = ap.parse_args(argv)
    d = Path(a.dir)
    full = d / "results_full.json"                      # the output of rate_start_0048, renamed: 2-3 MB, not committed
    res, fg = json.loads((full if full.exists() else d / "results.json").read_text()), json.loads((d / "field_gaps.json").read_text())
    write_csvs(res, d)
    derived = derive(res, fg)
    (d / "derived.json").write_text(json.dumps(derived, indent=1))
    (d / "results.json").write_text(json.dumps(compact(res, fg, derived), separators=(",", ":")))
    plots(res, fg, d)
    (d / "tables.md").write_text(tables(res, fg, derived))
    print((d / "tables.md").read_text())


if __name__ == "__main__":
    main()
