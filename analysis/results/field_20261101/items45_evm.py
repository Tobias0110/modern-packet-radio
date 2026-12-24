# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Item 4 extra: error-vector power by position inside long bursts (16 equal segments of the payload symbols, data + pilots, against the re-encoded
known symbols of payload-OK bursts) - a tracking indicator that needs no codeword failure.  python3 items45_evm.py REC_STEM [...] --jobs N"""
import argparse, json, sys, time
from pathlib import Path
REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
import numpy as np
from modem import fec
from modem.parallel import add_jobs_argument, pmap
from sounder import frame_v1 as F
from analysis import field_check as FC, rx_v1
NSEG = 16
_P = []

def _patch():
    if _P: return
    orig = rx_v1._finish
    def fin(rec, bits, test_payload):
        orig(rec, bits, test_payload)
        if rec["pay_ok"]:
            md = fec.mode(rec["header"].mode); lay = rec["pay"]["layout"]
            data = np.concatenate([fec.encode_block(b, md) for b in np.split(bits, np.cumsum([8 * s for s in lay["bytes"]])[:-1])])
            known = F.insert_pilots(data, md["bits_per_symbol"]); z = rec["pay"]["z"]
            g = np.vdot(known, z) / np.vdot(known, known)
            e = np.abs(z - g * known) ** 2 / np.mean(np.abs(g * known) ** 2)
            rec["evm_seg"] = [float(np.mean(s)) for s in np.array_split(e, NSEG)]
            rec["gabs_seg"] = [float(np.mean(np.abs(s))) for s in np.array_split(rec["pay"]["g"], NSEG)]
    rx_v1._finish = fin; _P.append(1)

def work(task):
    _patch(); info, i, k, w = task
    r = FC.decode_window_m(("v2", (info, i, k, w, True, True, False)))
    return r[0], [{"start": b["start"], "evm": b["evm_seg"], "g": b["gabs_seg"]} for b in r[4] if "evm_seg" in b]

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("stems", nargs="+"); ap.add_argument("--out", type=Path, required=True); add_jobs_argument(ap)
    a = ap.parse_args(); out = {}; t0 = time.time()
    for s in a.stems:
        r = REPO / "recordings" / f"rec_rtlsdr_{s}.cf32"; g = FC.meta_global(r)["global"]
        info = FC.file_info(r, g, g.get("sounder:nominal_offset_hz", g.get("sounder:signal_offset_hz", 0.0)))
        w = int(10.0 * F.FS); nout = int(np.ceil(info["n"] * info["p"] / info["q"]))
        tasks = [(info, i, k, w) for i, k in enumerate(range(0, nout, w))]
        parts = pmap(work, tasks, jobs=a.jobs)
        bs = FC.merge_bursts([(p[0], p[1], None) for p in parts])
        out[s] = {"evm": [b["evm"] for b in bs], "g": [b["g"] for b in bs]}
        print(s, len(bs), time.time() - t0, flush=True)
    a.out.write_text(json.dumps(out)); print("wall", time.time() - t0)
