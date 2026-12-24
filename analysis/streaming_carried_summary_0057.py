# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0057 item 4: summary of the carried-offset check (reads analysis/results/streaming_carried_0057/*/results.json, writes summary.md).

Per part: max / mean loss of carried against batch and against grow (dB at the 10 % payload PER point), cells over 0.25 dB, and for AWGN the cells where
carried is worse than grow by more than 0.1 dB (threshold noise at 150 frames). Cells where batch never reaches 10 % PER inside the grid have no
threshold; for them the mean PER excess over the grid points is listed instead.
"""
import json
import sys
from pathlib import Path

import numpy as np

R = Path(__file__).resolve().parent / "results" / "streaming_carried_0057"


def cells(d):
    return json.load(open(R / d / "results.json"))["cells"]


def stats(v):
    return (f"{max(v):+.2f} / {np.mean(v):+.3f} ({len(v)})") if v else "- (0)"


def main():
    L = ["# Carried offset check (task 0057 item 4), summary", ""]
    L += ["| part | receiver | max / mean loss vs batch dB (cells) | cells over 0.25 dB | max / mean carried minus grow dB |", "|---|---|---|---|---|"]
    alll = cells("main")
    for part in ("awgn", "fading"):
        cs = [c for c in alll if c["part"] == part]
        for g in ("grow", "carried"):
            v = [c[f"loss_{g}"] for c in cs if c.get(f"loss_{g}") is not None]
            both = [c["loss_carried"] - c["loss_grow"] for c in cs if c.get("loss_carried") is not None and c.get("loss_grow") is not None]
            L.append(f"| {part} | {g} | {stats(v)} | {sum(x > 0.25 for x in v)} | {stats(both) if g == 'carried' else ''} |")
    L += ["", "## Cells with carried over 0.25 dB against batch, or worse than grow by more than 0.1 dB (AWGN)", "",
          "| part | channel | mode | bytes | ppm | batch 10 % point | grow | carried | max PER excess carried-batch |", "|---|---|---|---|---|---|---|---|---|"]
    for c in alll:
        lc, lg = c.get("loss_carried"), c.get("loss_grow")
        if lc is not None and (lc > 0.25 or (c["part"] == "awgn" and lg is not None and lc > lg + 0.1)):
            ex = max(np.array(c["per_carried"]) - np.array(c["per_batch"]))
            f = lambda x: "-" if x is None else f"{x:+.2f}"  # noqa: E731
            L.append(f"| {c['part']} | {c['channel']} | {c['mode']} | {c['bytes']} | {c['sfo_ppm']:+.0f} | {c['thr_batch']:.2f} | {f(lg)} | {f(lc)} | {ex:.3f} |")
    nt = [c for c in alll if c["part"] == "fading" and c.get("thr_batch") is None]
    L += ["", f"## Fading cells without a batch threshold in the grid ({len(nt)}): mean PER over the grid points", "",
          "| channel | mode | bytes | ppm | batch | grow | carried |", "|---|---|---|---|---|---|---|"]
    for c in nt:
        L.append(f"| {c['channel']} | {c['mode']} | {c['bytes']} | {c['sfo_ppm']:+.0f} | " + " | ".join(f"{np.mean(c['per_' + g]):.3f}" for g in ("batch", "grow", "carried")) + " |")
    for d in sorted(p.name for p in R.glob("drift_*") if (p / "results.json").exists()):
        L += ["", f"## {d} (batch / grow / first / carried / carried_d05 / carried_d2)", "",
              "| channel | mode | bytes | ppm | batch 10 % point | " + " | ".join(f"loss {g}" for g in ("grow", "first", "carried", "carried_d05", "carried_d2")) + " |", "|---|---|---|---|---|---|---|---|---|---|"]
        for c in cells(d):
            f = lambda x: "-" if x is None else f"{x:+.2f}"  # noqa: E731
            L.append(f"| {c['channel']} | {c['mode']} | {c['bytes']} | {c['sfo_ppm']:+.0f} | {c['thr_batch'] and round(c['thr_batch'], 2)} | "
                     + " | ".join(f(c.get(f"loss_{g}")) for g in ("grow", "first", "carried", "carried_d05", "carried_d2")) + " |")
    (R / "summary.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    sys.exit(main())
