# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Tables (tables.md) and plots of analysis/followups_0051.py: python3 -m analysis.followups_0051_report [DIR]"""
import json
import sys
from pathlib import Path

import numpy as np

from analysis import followups_0051 as F
from analysis import rate_start_0048 as R

D = Path(sys.argv[1]) if len(sys.argv) > 1 else F.OUT


def mean_over(cells, key_fmt, chs, snrs, field="gp", idx=0):
    return float(np.mean([cells[key_fmt.format(k=k, s=s)][field][idx] for k in chs for s in snrs]))


def bias_tables(res):
    out = ["### (a) hdr_bias_db = (-0.7, -0.7, 0.0) per rate: change against the same policy without bias (kbit/s, mean of SNR 10 / 16 / 22; +- = 95 % half width of the paired mean over seeds)\n"]
    snrs = ("10.0", "16.0", "22.0")
    for part, chs, label in (("mix", R.MIX_CH, "Study mix (60 messages of 256 B .. 7.9 kB, gaps 1 s .. 10 min)"), ("first", R.FIRST_CH, None)):
        if part == "mix":
            out += [f"**{label}**\n", "| emulator header | " + " | ".join(chs) + " | mean |", "|---|" + "---|" * (len(chs) + 1)]
            for emu, nm in (("emu07", "header reads 0.7 dB low (as the field)"), ("emu0", "unchanged emulator (no header bias)")):
                row = [mean_over(res["mix"], "{k}|{s}|bias_" + emu, [k], snrs, "d_gp") for k in chs]
                hw = [np.mean([res["mix"][f"{k}|{s}|bias_{emu}"]["d_gp"][1] for s in snrs]) for k in chs]
                out.append(f"| {nm} | " + " | ".join(f"{v:+.2f} ({h:.2f})" for v, h in zip(row, hw)) + f" | {np.mean(row):+.2f} |")
            out.append("\nAbsolute, no bias, emulator 0.7 dB low: " + ", ".join(f"{k} {mean_over(res['mix'], '{k}|{s}|nobias_emu07', [k], snrs):.1f}" for k in chs) + "\n")
        else:
            out += ["**First contact (10 messages after b2, per size, mean of 4 channels and 3 SNRs; goodput of the 10 messages, kbit/s)**\n",
                    "| emulator header | 256 B | 2 kB | 7.9 kB | first mode above oracle (no bias -> bias) |", "|---|---|---|---|---|"]
            for emu, nm in (("emu07", "0.7 dB low"), ("emu0", "unchanged")):
                row = [np.mean([res["first"][f"{k}|{s}|{z}|bias_{emu}"]["d_gp"][0] for k in chs for s in snrs]) for z in R.SIZES3]
                hi0 = np.mean([res["first"][f"{k}|{s}|2048|nobias_{emu}"]["hi"][0] for k in chs for s in snrs])
                hi1 = np.mean([res["first"][f"{k}|{s}|2048|bias_{emu}"]["hi"][0] for k in chs for s in snrs])
                out.append(f"| {nm} | " + " | ".join(f"{v:+.2f}" for v in row) + f" | {hi0 * 100:.0f} % -> {hi1 * 100:.0f} % |")
            out.append("")
    return out


def gap_tables(res):
    g = res["gap"]
    snrs = ("10.0", "16.0", "22.0")
    chs = ("awgn", "fade5", "drift", "steps", "walk")
    out = []
    for tf in ("mix", "dense"):
        out += [f"### (b) Oracle gap and its parts, traffic `{tf}` (kbit/s, mean of SNR 10 / 16 / 22)\n",
                "| channel | base | frozen margin | oracle estimate | oracle + frozen margin | gap base -> oracle = | margin loop under a lagging estimate (base -> frozen) + | estimate lag at fixed margin (frozen -> oracle+frozen) + | what a perfect estimate gains from the adaptive margin (oracle+frozen -> oracle) |",
                "|---|---|---|---|---|---|---|---|---|"]
        for k in chs:
            v = {n: mean_over(g, f"{k}|{{s}}|{tf}|{n}", [None], snrs) if False else float(np.mean([g[f"{k}|{s}|{tf}|{n}"]["gp"][0] for s in snrs])) for n in F.VARIANTS}
            out.append(f"| {k} | {v['base']:.1f} | {v['m_frozen']:.1f} ({v['m_frozen'] - v['base']:+.1f}) | {v['orc']:.1f} ({v['orc'] - v['base']:+.1f}) | {v['orc_frozen']:.1f} | "
                       f"{v['orc'] - v['base']:+.1f} | {v['m_frozen'] - v['base']:+.1f} | {v['orc_frozen'] - v['m_frozen']:+.1f} | {v['orc'] - v['orc_frozen']:+.1f} |")
        out += ["", f"Per-burst classes (base controller, time share of the data exchanges and mean info-rate deficit in kbit/s over the run), traffic `{tf}`:\n",
                "| channel | equal | chosen above oracle (attack) | below, margin raised (slow decay) | below, margin normal (estimate lag) | exchanges with retries | mean |est - truth| dB | mean margin dB / time with margin > 3 dB |",
                "|---|---|---|---|---|---|---|---|"]
        for k in chs:
            def m(f):
                return float(np.mean([g[f"{k}|{s}|{tf}|base"][f][0] for s in snrs]))
            out.append(f"| {k} | {m('equal_share') * 100:.0f} % | {m('high_share') * 100:.0f} % / {m('high_deficit_kbps'):.1f} | {m('low_margin_share') * 100:.0f} % / "
                       f"{m('low_margin_deficit_kbps'):.1f} | {m('low_est_share') * 100:.0f} % / {m('low_est_deficit_kbps'):.1f} | {m('retry_share') * 100:.0f} % | {m('abs_err_db'):.1f} | {m('mean_margin_db'):.1f} / {m('margin_over3_share') * 100:.0f} % |")
        out.append("")
    out += ["### Sweep of the controller constants (ANALYSIS ONLY, nothing adopted): change against the new-defaults controller, kbit/s, mean of SNR 10 / 16 / 22\n",
            "| variant | " + " | ".join(f"{k} {tf}" for k in ("drift", "steps", "walk") for tf in ("mix", "dense")) + " | fade5 mix | fade5 dense | awgn mix | awgn dense |", "|---|" + "---|" * 10]
    cols = [(k, tf) for k in ("drift", "steps", "walk") for tf in ("mix", "dense")] + [("fade5", "mix"), ("fade5", "dense"), ("awgn", "mix"), ("awgn", "dense")]
    for n in list(F.SWEEP):
        row = [float(np.mean([g[f"{k}|{s}|{tf}|{n}"]["d_gp_vs_base"][0] for s in snrs])) for k, tf in cols]
        out.append(f"| {n} | " + " | ".join(f"{x:+.2f}" for x in row) + " |")
    return out


def plots(res, ser):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    g = res["gap"]
    chs = ("drift", "steps", "walk")
    fig, axs = plt.subplots(2, 3, figsize=(15, 7))
    for ax, k in zip(axs[0], chs):
        keys = sorted(x for x in ser if x.startswith(f"{k}|16.0|dense|"))
        if not keys:
            continue
        s = np.array(ser[keys[0]], dtype=float)
        ax.plot(s[:, 0] / 60, s[:, 5], color="0.6", label="channel local mean snr34 (dB)")
        ax.plot(s[:, 0] / 60, s[:, 4], ".", ms=3, color="C0", label="controller estimate (dB)")
        ax.plot(s[:, 0] / 60, s[:, 6] + 10, "-", color="C3", lw=1, label="margin + 10 dB")
        ax.set_title(f"{k}, 16 dB, dense traffic, one seed")
        ax.set_xlabel("min")
        ax.legend(fontsize=7)
        ax2 = axs[1][chs.index(k)]
        ax2.step(s[:, 0] / 60, s[:, 2] / 1e3, where="post", label="chosen info rate (kbit/s)")
        ax2.step(s[:, 0] / 60, s[:, 3] / 1e3, where="post", label="oracle info rate", color="C1")
        ax2.set_xlabel("min")
        ax2.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(D / "timeseries.png", dpi=110)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    snrs = ("10.0", "16.0", "22.0")
    names = list(F.SWEEP)
    for k, c in (("drift", "C0"), ("steps", "C1"), ("walk", "C2"), ("fade5", "C3"), ("awgn", "C4")):
        ax.plot(range(len(names)), [np.mean([g[f"{k}|{s}|dense|{n}"]["d_gp_vs_base"][0] for s in snrs]) for n in names], "o-", ms=3, label=k, color=c)
    ax.set_xticks(range(len(names)))
    ax.set_xticklabels(names, rotation=70, fontsize=7)
    ax.axhline(0, color="k", lw=0.5)
    ax.set_ylabel("kbit/s against the new-defaults controller")
    ax.set_title("Sweep of controller constants, dense traffic (analysis only)")
    ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(D / "sweep.png", dpi=110)


if __name__ == "__main__":
    res = json.loads((D / "results.json").read_text())
    ser = json.loads((D / "series.json").read_text())
    txt = ["# Tables of task 0051 item 5 (generated by analysis/followups_0051_report.py; seeds: %d)\n" % res["meta"]["seeds"]] + bias_tables(res["bias"]) + gap_tables(res)
    (D / "tables.md").write_text("\n".join(txt) + "\n")
    plots(res, ser)
    print("\n".join(txt))
