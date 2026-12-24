# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Plots for one bench/rs_measure.py run: python3 -m bench.plot_results bench/results/<UTC>/

cw_output_power.png  tone level versus gain setting
cw_lo_leakage.png    LO leakage (dBc) versus gain, one line per calibration mode
wave_spectrum_g*.png RMS spectra of the three constellations per gain, with the 40 kHz allowance
wave_regrowth_qpsk.png  QPSK spectrum normalised to the in-band level for each gain (spectral regrowth)
spur_100M_1G.png     peak trace 100 MHz - 1 GHz with the harmonics marked
coupling.png         loopback runs (folder loopback_coupling_*): RX level versus TX gain
The CSV files in the same folder are the table view of every plot.
"""
import csv
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]  # categorical slots 1-4, validated (dataviz palette)
MARKERS = ["o", "s", "^", "D"]
INK, MUTED, GRID = "#1f1f1e", "#6b6a63", "#e4e3de"


def style(ax, title, xlabel, ylabel):
    ax.set_title(title, loc="left", color=INK, fontsize=11)
    ax.set_xlabel(xlabel, color=MUTED)
    ax.set_ylabel(ylabel, color=MUTED)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.tick_params(colors=MUTED)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)


def read_csv(path):
    with open(path) as fh:
        return list(csv.DictReader(fh))


def plot_cw(d):
    rows = read_csv(d / "cw_gain_sweep.csv")
    modes = list(dict.fromkeys(r["variant"] for r in rows))
    fig, ax = plt.subplots(figsize=(7, 4))
    off = [r for r in rows if r["variant"] == modes[0]]
    ax.plot([float(r["gain_set"]) for r in off], [float(r["tone_dbm"]) for r in off], color=SERIES[0], lw=2,
            marker="o", ms=5)
    style(ax, "Lime CW output at 144.935 MHz, -12 dBFS", "TX gain setting (dB)", "Tone level (dBm)")
    fig.tight_layout()
    fig.savefig(d / "cw_output_power.png", dpi=130)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 4))
    for i, m in enumerate(modes):
        sel = [r for r in rows if r["variant"] == m]
        ax.plot([float(r["gain_set"]) for r in sel], [float(r["lo_dbc"]) for r in sel], color=SERIES[i], lw=2,
                marker=MARKERS[i], ms=5, label=m)
    ax.legend(frameon=False, labelcolor=INK, title="calibration mode", title_fontsize=9)
    style(ax, "LO leakage at 144.925 MHz relative to the tone", "TX gain setting (dB)", "LO leakage (dBc)")
    fig.tight_layout()
    fig.savefig(d / "cw_lo_leakage.png", dpi=130)
    plt.close(fig)


def plot_wave(d, fc):
    """One figure per gain (the three constellations) plus QPSK across gains (spectral regrowth)."""
    files = sorted(d.glob("wave_g*_*.csv"))
    gains = sorted({float(p.stem.split("_")[1][1:]) for p in files})

    def trace(p):
        r = read_csv(p)
        return (np.array([float(x["freq_hz"]) for x in r]) - fc) / 1e3, np.array([float(x["dbm"]) for x in r])

    def finish(ax, fig, title, name, ylabel="Level (dBm)"):
        for x in (-20, 20):
            ax.axvline(x, color=MUTED, lw=1, ls="--")
        ax.text(20.5, ax.get_ylim()[1] - 3, "40 kHz allowance", color=MUTED, fontsize=8, va="top")
        ax.legend(frameon=False, labelcolor=INK)
        style(ax, title, "Offset from 144.925 MHz (kHz)", ylabel)
        fig.tight_layout()
        fig.savefig(d / name, dpi=130)
        plt.close(fig)

    for g in gains:
        fig, ax = plt.subplots(figsize=(7, 4))
        for i, m in enumerate(("qpsk", "16qam", "64qam")):
            p = d / f"wave_g{g:g}_{m}.csv"
            if p.exists():
                ax.plot(*trace(p), color=SERIES[i], lw=1.5, label=m.upper())
        finish(ax, fig, f"Sounder waveform at gain {g:g}, RBW 300 Hz, RMS, 20 averages", f"wave_spectrum_g{g:g}.png")
    if len(gains) > 1:
        fig, ax = plt.subplots(figsize=(7, 4))
        for i, g in enumerate(gains[:4]):
            f, y = trace(d / f"wave_g{g:g}_qpsk.csv")
            ax.plot(f, y - y[np.abs(f) < 15].mean(), color=SERIES[i], lw=1.5, label=f"gain {g:g}")
        finish(ax, fig, "QPSK spectrum relative to the in-band level, by gain", "wave_regrowth_qpsk.png",
               "Level relative to in-band (dB)")


def plot_spur(d, res):
    p = d / "spur_100M_1G.csv"
    if not p.exists():
        return
    r = read_csv(p)
    f = np.array([float(x["freq_hz"]) for x in r]) / 1e6
    y = np.array([float(x["dbm"]) for x in r])
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot(f, y, color=SERIES[0], lw=1)
    tone = res["fc"] / 1e6  # products sit at n * f_LO -+ f_bb
    for n in range(1, 7):
        if n * tone < 1000:
            ax.annotate(f"{n}·fLO", (n * tone, y[np.argmin(np.abs(f - n * tone))]), textcoords="offset points",
                        xytext=(0, 6), ha="center", color=MUTED, fontsize=8)
    style(ax, f"Spurious and harmonics, CW at gain {res['spur']['gain']:.0f}, RBW 100 kHz, peak",
          "Frequency (MHz)", "Level (dBm)")
    fig.tight_layout()
    fig.savefig(d / "spur_100M_1G.png", dpi=130)
    plt.close(fig)


def plot_coupling(d):
    """Lime loopback (task 0004): RX level versus TX gain, CW tone and waveform channel power, with the RX noise."""
    rows = read_csv(d / "coupling.csv")
    fig, ax = plt.subplots(figsize=(7, 4))
    for i, (mode, label) in enumerate((("cw", "CW tone"), ("sounder", "waveform, power in 34 kHz"))):
        sel = [r for r in rows if r["mode"] == mode]
        ax.plot([float(r["tx_gain"]) for r in sel], [float(r["rx_level_dbfs"]) for r in sel], color=SERIES[i], lw=2,
                marker=MARKERS[i], ms=5, label=label)
    noise = np.median([float(r["noise_34k_dbfs"]) for r in rows])
    ax.axhline(noise, color=MUTED, lw=1, ls="--")
    ax.text(28, noise + 1, "RX noise in 34 kHz", color=MUTED, fontsize=8)
    ax.legend(frameon=False, labelcolor=INK)
    style(ax, f"Lime loopback, on-board coupling, RX gain {rows[0]['rx_gain']}", "TX gain setting (dB)", "RX level (dBFS)")
    fig.tight_layout()
    fig.savefig(d / "coupling.png", dpi=130)
    plt.close(fig)


def main(d):
    d = Path(d)
    if (d / "coupling.csv").exists():
        plot_coupling(d)
        print("plots in", d)
        return
    res = json.loads((d / "results.json").read_text())
    if (d / "cw_gain_sweep.csv").exists():
        plot_cw(d)
    plot_wave(d, res["fc"])
    if "spur" in res:
        plot_spur(d, res)
    print("plots in", d)


if __name__ == "__main__":
    main(sys.argv[1])
