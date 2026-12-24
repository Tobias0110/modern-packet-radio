# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0025 item 2: the impulse blanker at the device rate, synthetic check of the side-band layouts and the in-channel detector.
    python3 sim/impulse_sim_layouts.py [--bursts 20] [--jobs N] [--out analysis/results/blanker_20261026/sim_layouts.json]
Signal model as sim/impulse_sim.py (wanted v1 burst at threshold + 3 dB, real impulse waveforms, synthetic interferers), built at
226.4 kS/s with the channel at 0 Hz. Per burst one composite is decoded with none, with the in-channel retry (rx_v1 inchannel=
"retry", no side bands) and, per layout of analysis.impulse_blanker.LAYOUTS, after moving the channel to the layout's offset and
applying the device's anti-alias filter (|f| < 0.45 fs, so interferers beyond the band are gone as in the receiver): detect with
the layout's bands, blank + erase, move back, decode. Scenarios: impulses at 22, 75, 150 /s (part 5); v1 neighbour at -50/+50 kHz
(0 and 30 dB), -40/+40 kHz (30 dB), neighbours on both sides (30 dB), FM voice and AFSK at 25 kHz (20 dB), CW at 30 kHz (30 dB),
own signal at 39 dB (part 5b, no impulses); impulses at 75 /s with a neighbour at +50 kHz and with neighbours on both sides (0 dB).
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy import signal

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "sim"))

from analysis import impulse_blanker as B, rx_v1  # noqa: E402
from modem.parallel import add_jobs_argument, pmap, spawn_seeds  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
import impulse_sim as S  # noqa: E402

LAYS = ("full_sym", "r226_o-75", "r226_o-50", "r226_o-50_n12", "r226_o-75_n12", "r226_o-75_n12_b80")
AA = signal.firwin(129, 0.45 * F.FS, fs=F.FS)


def composite(cell, seed, lib):
    """(x at F.FS with the channel at 0, seq, impulse centres)"""
    rng = np.random.default_rng(seed)
    seq = int(rng.integers(0, 0x10000))
    s = S.wanted(cell["mode"], cell["rate"], seq)
    pad = int(S.PAD_S * F.FS)
    n = max(len(s) + 2 * pad, int(S.CTX_S * F.FS))
    p_sig = 10 ** (cell["snr_db"] / 10) * S.NOISE34
    x = (rng.standard_normal(n) + 1j * rng.standard_normal(n)) / np.sqrt(2)
    x[pad:pad + len(s)] += np.sqrt(p_sig) * s
    x += S.interferer(cell.get("interf", ()), n, rng, p_sig)
    centres = []
    if cell.get("imp_rate", 0) > 0:
        per = F.FS / cell["imp_rate"]
        t = rng.uniform(0, per)
        while t < n:
            c = int(t)
            snip = lib[int(rng.integers(len(lib)))]
            h = len(snip) // 2
            if h <= c < n - h:
                x[c - h:c + h] += snip
                centres.append(c)
            t += per * (1 + rng.uniform(-0.05, 0.05))
    return x, seq, centres


def ok(x, seq, erase=None, inchannel=None):
    bs = [b for b in rx_v1.receive(x, erase=erase, inchannel=inchannel) if b["hdr_ok"] and b["header"].seq == seq]
    return bool(bs and bs[0]["pay_ok"])


def one(task):
    cell, seed, lib = task
    x, seq, centres = composite(cell, seed, lib)
    res = {"none": ok(x, seq), "ic_retry": ok(x, seq, inchannel="retry")}
    det = {}
    n = np.arange(len(x))
    for lay in LAYS:
        if lay == "full_sym":   # task 0024 synthetic layout: channel at 0, side bands +-25..100 kHz
            off, p, xs = 0.0, B.Params(), x
        else:
            off = B.LAYOUTS[lay]["offset"]
            p = B.layout_params(B.Params(), lay)
            xs = signal.oaconvolve(x * np.exp(2j * np.pi * off * n / F.FS), AA, mode="same")
        ev, _ = B.detect(xs, F.FS, off, p)
        xb, m = B.apply(xs, ev, "erase")
        if m is None:
            res[lay] = res["none"]
        else:
            res[lay] = ok(xb * np.exp(-2j * np.pi * off * n / F.FS), seq, erase=m)
        mk = B.mask_of(ev, len(x))
        det[lay] = (float(mk.mean()), int(sum(mk[c] for c in centres)))
    return res, det, len(centres)


def cells(thr):
    sc = [("5", (), r) for r in (22, 75, 150)]
    sc += [("5ba", (("v1", f, lv),), 0) for f, lv in ((-50e3, 0), (50e3, 0), (-50e3, 30), (50e3, 30), (-40e3, 30), (40e3, 30))]
    sc += [("5bb", (("v1", -50e3, 30), ("v1", 50e3, 30)), 0), ("5bc", (("fm", 25e3, 20),), 0), ("5bc", (("afsk", 25e3, 20),), 0),
           ("5bd", (("cw", 30e3, 30),), 0)]
    sc += [("5bf", (("v1", 50e3, 0),), 75), ("5bf", (("v1", -50e3, 0), ("v1", 50e3, 0)), 75)]
    out = [{"part": p, "mode": m, "rate": r, "snr_db": thr[(m, r)] + 3, "interf": i, "imp_rate": ir} for p, i, ir in sc for m, r in S.COMBOS]
    out += [{"part": "5be", "mode": m, "rate": r, "snr_db": 39.0, "imp_rate": 0} for m, r in S.COMBOS]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bursts", type=int, default=20)
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "blanker_20261026" / "sim_layouts.json")
    add_jobs_argument(ap)
    a = ap.parse_args(argv)
    lib = S.library()
    thr = {c: S.threshold_db(*c) for c in S.COMBOS}
    cs = cells(thr)
    tasks = [(c, s, lib) for k, c in enumerate(cs) for s in spawn_seeds(25 + k, a.bursts)]
    out = pmap(one, tasks, jobs=a.jobs)
    rows = []
    acts = ("none", "ic_retry") + LAYS
    for k, c in enumerate(cs):
        rs = out[k * a.bursts:(k + 1) * a.bursts]
        row = {kk: v for kk, v in c.items() if kk != "interf"} | {"interf": [list(i) for i in c.get("interf", ())], "bursts": a.bursts}
        for act in acts:
            row[f"per_{act}"] = 1 - sum(r[0][act] for r in rs) / a.bursts
            row[f"worse_{act}"] = sum(r[0]["none"] and not r[0][act] for r in rs)
        ins = sum(r[2] for r in rs)
        for lay in LAYS:
            row[f"blanked_{lay}"] = float(np.mean([r[1][lay][0] for r in rs]))
            row[f"pd_{lay}"] = sum(r[1][lay][1] for r in rs) / ins if ins else None
        rows.append(row)
    a.out.write_text(json.dumps({"layouts": LAYS, "rows": rows}, indent=1))
    print("wrote", a.out)


if __name__ == "__main__":
    main()
