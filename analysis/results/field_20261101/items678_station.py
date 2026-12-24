# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Item 6 (task 0046): the strong 144.962 MHz station: events in all recordings (from items678_survey.json), UTC times, period,
and level at the predicted time in recordings that did not clip. Writes items678_station.json. Analysis only."""
import json, sys
from datetime import datetime
from pathlib import Path
import numpy as np
REPO = Path(__file__).resolve().parents[3]; HERE = Path(__file__).parent
S = json.load(open(HERE / "items678_survey.json"))
def t0(rec):
    m = json.load(open(REPO / "recordings" / f"{rec}.sigmf-meta"))
    return datetime.fromisoformat(m["captures"][0]["core:datetime"].replace("Z", "+00:00")).timestamp(), m["global"]
ev = []
for s in S:
    T0, _ = t0(s["rec"])
    for e in s["clip_events"]:
        if "peak_mhz" in e and 144.95 < e["peak_mhz"] < 144.975 and e.get("w20_khz", 99) < 20:
            ev.append({"rec": s["rec"], "utc": T0 + e["start_s"], "dur_s": e["dur_s"], "peak_mhz": e["peak_mhz"], "w10": e["w10_khz"], "w20": e["w20_khz"], "tot_dbm": e["total_dbm"], "clip": e["clip_frac"]})
ev.sort(key=lambda e: e["utc"])
for e in ev:
    u = e["utc"]; e["iso"] = datetime.utcfromtimestamp(u).strftime("%Y-%m-%d %H:%M:%S.%f")[:-5]; e["mod900"] = u % 900
    print(e["iso"], "mod900 %.1f dur %.2f pk %.4f w10 %.1f w20 %.1f tot %.1f clip %.2f %s" % (e["mod900"], e["dur_s"], e["peak_mhz"], e["w10"], e["w20"], e["tot_dbm"], e["clip"], e["rec"][4:]))
tot_h = sum(s["dur_s"] for s in S) / 3600
print("recorded %.2f h in %d recordings, events %d" % (tot_h, len(S), len(ev)))
# coverage of the predicted slots: day-phase from the events of that day
days = {}
for e in ev: days.setdefault(e["iso"][:10], []).append(e)
cov = []
for day, es in days.items():
    ph = np.median([e["mod900"] for e in es]); print(day, "events", len(es), "phase mod 900 s: median %.1f, range %.1f-%.1f" % (ph, min(e["mod900"] for e in es), max(e["mod900"] for e in es)))
    for s in S:
        T0, _ = t0(s["rec"])
        if datetime.utcfromtimestamp(T0).strftime("%Y-%m-%d") != day: continue
        k0 = int(np.ceil((T0 - ph) / 900)); k1 = int(np.floor((T0 + s["dur_s"] - ph) / 900))
        for k in range(k0, k1 + 1):
            tp = ph + 900 * k - T0
            seen = any(abs(e["utc"] - (T0 + tp)) < 3 for e in es if e["rec"] == s["rec"])
            cov.append({"rec": s["rec"], "t_rec_s": float(tp), "seen_clipped": seen})
(HERE / "items678_station.json").write_text(json.dumps({"events": ev, "coverage": cov, "recorded_h": tot_h}, indent=1))
for c in cov: print(c)
