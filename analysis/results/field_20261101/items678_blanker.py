# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Item 6 (task 0046): where the impulse blanker's detector fires (same detector, layout and parameters as analysis.field_check:
resample to 226.4 kS/s, r226_o-75_n12, 10 s windows). Per recording: events, per second, inside / outside the ADC clip events,
inter-event interval histogram (ignition at idle: 21.7 Hz = 46 ms). Writes items678_blanker.json. Analysis only."""
import json, sys
from fractions import Fraction
from pathlib import Path
import numpy as np
from scipy import signal
REPO = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(REPO)); HERE = Path(__file__).parent
from modem import parallel
from analysis import impulse_blanker as IB, field_check as FC
S = {s["rec"]: s for s in json.load(open(HERE / "items678_survey.json"))}
RECS = ["rec_rtlsdr_20261101T125642Z", "rec_rtlsdr_20261101T130703Z", "rec_rtlsdr_20261101T132657Z", "rec_rtlsdr_20261101T133839Z",
        "rec_rtlsdr_20261101T135851Z", "rec_rtlsdr_20261101T143335Z"]


def one(rec):
    s = S[rec]; fs = s["fs"]; off = s["own_hz"] - s["f0"]
    n = int(s["dur_s"] * fs); mm = np.memmap(REPO / "recordings" / f"{rec}.cf32", np.complex64, "r", shape=(n,))
    r = Fraction(FC.F.FS / fs).limit_denominator(5000); p, q = r.numerator, r.denominator
    P = IB.layout_params(IB.Params(), FC.BLANKER_LAYOUT)
    w = int(10 * fs) // q * q; ev = []
    for lo in range(0, n, w):
        x = np.asarray(mm[lo:lo + w]); y = signal.resample_poly(x, p, q)
        e, _ = IB.detect(y, FC.F.FS, off, P)
        ev += [(lo / fs + a / FC.F.FS, lo / fs + b / FC.F.FS) for a, b in e]
    t = np.array([a for a, _ in ev]); clip = [(e["start_s"] - 0.1, e["start_s"] + e["dur_s"] + 0.1) for e in s["clip_events"]]
    inside = np.array([any(a <= x <= b for a, b in clip) for x in t]) if len(t) else np.zeros(0, bool)
    d = np.diff(t[~inside]) if len(t) else np.zeros(0)
    h, _ = np.histogram(d, bins=[0, 0.001, 0.005, 0.02, 0.04, 0.05, 0.1, 0.5, 2, 1e9])
    return {"rec": rec, "events": len(t), "per_s": len(t) / s["dur_s"], "in_clip_events": int(inside.sum()), "outside": int((~inside).sum()),
            "outside_per_s": float((~inside).sum() / (s["dur_s"] - s["clip_event_s"] - 0.2 * len(clip))),
            "interval_hist_outside": {"bins_s": [0, 0.001, 0.005, 0.02, 0.04, 0.05, 0.1, 0.5, 2, "inf"], "n": h.tolist()}}


if __name__ == "__main__":
    out = parallel.pmap(one, RECS)
    (HERE / "items678_blanker.json").write_text(json.dumps(out, indent=1))
    for o in out: print(o["rec"][4:], o["events"], round(o["per_s"], 2), "in clip", o["in_clip_events"], "outside", o["outside"], round(o["outside_per_s"], 2), o["interval_hist_outside"]["n"])
