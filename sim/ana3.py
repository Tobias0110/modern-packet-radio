# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""ana3.py : coded mode ladder (K=7 BCC, results of fec_sweep.py) and throughput on the ALPINE / STRESS channels.
Thresholds: SINR measured by the receiver model (post-equalizer, includes its own loss) must exceed Es/N0(PER 10 %, 250 byte) + 1.0 dB margin."""
import json, numpy as np
GRID = np.array(range(-5, 36, 5)); RS = [28.3e3, 14.15e3, 7.08e3]; MAC = 0.75; PIL = 16 / 17; MARG = 1.0
PAPR = {"QPSK": 5.41, "16QAM": 7.12, "64QAM": 7.22}      # measured sounder values (task 0001)
LOSS = {"QPSK": 0.6, "16QAM": 0.75, "64QAM": 1.05}        # equalizer loss measured in task 0007
thr = json.load(open("fec_K2000_thresholds.json"))
BITS = {"QPSK": 2, "16QAM": 4, "64QAM": 6}; RT = {"1/2": .5, "2/3": 2/3, "3/4": .75, "5/6": 5/6}
modes = []
for k, v in thr.items():
    mod, r = k.split(); r = r[1:] if r.startswith("r") else r
    modes.append(dict(name=k, mod=mod, rate=r, bps=BITS[mod] * RT[r], t10=v["EsN0_dB_PER10"], t1=v["EsN0_dB_PER1"]))
# drop dominated modes (higher threshold but not higher rate than a cheaper mode)
modes.sort(key=lambda m: m["t10"]); ladder = []; best = 0
for m in modes:
    if m["bps"] > best + 1e-9: ladder.append(m); best = m["bps"]
if __name__ == "__main__":
    print("ladder (true Es/N0 design threshold = PER10 + equalizer loss + 1 dB):")
    for m in ladder:
        d = m["t10"] + LOSS[m["mod"]] + 1.0
        print(f"  {m['name']:12s} bits/sym {m['bps']:.2f}  PER10 {m['t10']:.2f}  PER1 {m['t1']:.2f}  design {d:.2f} dB   info rate @28.3k {RS[0]*m['bps']*PIL/1e3:.1f} kbps")
    print("dropped:", [m["name"] for m in modes if m not in ladder])
    def interp(row, x): return np.interp(x, GRID, row)
    def rate(sfn, pep):
        best = 0
        for m in ladder:
            s = sfn(pep - PAPR[m["mod"]])
            if s >= m["t10"] + MARG: best = max(best, m["bps"])
        return best
    for prof in ("ALPINE", "STRESS"):
        P = np.stack([np.load(f"p2_{prof}_{g}.npy") for g in GRID], axis=-1)
        out = {}
        for pep in (10, 15, 20, 25, 30, 35):
            eq = []; ne = []
            for r in range(P.shape[1]):
                eq.append(max(RS[i] * rate(lambda x, i=i: interp(P[i, r], x), pep) for i in range(3)) * PIL * MAC)
                ne.append(RS[0] * rate(lambda x: interp(P[3, r], x), pep) * PIL * MAC)
            out[pep] = (np.mean(eq) / 1e3, np.mean(ne) / 1e3, np.mean(np.array(eq) == 0))
        print(prof, "net kbps (QAM+EQ / QAM no EQ / outage QAM+EQ):", {k: (round(a, 1), round(b, 1), round(c, 2)) for k, (a, b, c) in out.items()})
