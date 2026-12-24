# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""fec_plot.py : PER versus Es/N0 curves of the 12 coded modes from fec_K2000.csv -> fec_per_K2000.png"""
import csv, collections, numpy as np, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
d = collections.defaultdict(list)
for r in csv.DictReader(open("fec_K2000.csv")): d[(r["mod"], r["rate"])].append((float(r["esn0_db"]), max(float(r["per"]), 1e-3)))
col = {"QPSK": "#1f6fb2", "16QAM": "#2e8b57", "64QAM": "#c0392b"}; ls = {"1/2": "-", "2/3": "--", "3/4": "-.", "5/6": ":"}
fig, a = plt.subplots(figsize=(7, 4.2))
for (m, r), v in d.items():
    v.sort(); a.semilogy([x for x, _ in v], [y for _, y in v], color=col[m], ls=ls[r], label=f"{m} {r}")
a.axhline(0.1, color="gray", lw=0.6); a.axhline(0.01, color="gray", lw=0.6)
a.set_xlabel("Es/N0 (dB), AWGN"); a.set_ylabel("packet error rate (250 byte)"); a.set_ylim(1e-3, 1); a.grid(True, which="both", alpha=0.3)
a.legend(fontsize=6.5, ncol=3, frameon=False); plt.tight_layout(); plt.savefig("fec_per_K2000.png", dpi=170)
