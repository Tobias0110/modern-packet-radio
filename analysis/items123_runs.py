# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0046 item 1: map the card rows 31-55 (2026-11-01) to the TX log (logs/onair.jsonl). Writes items123_runs.csv / .md."""
import csv, json, re, datetime as dt, collections
from pathlib import Path
import numpy as np

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "analysis/results/field_20261101"
U = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
F = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%H:%M:%S")

card = list(csv.DictReader(open(REPO / "docs/onair-site-card.csv")))
rows = [(i + 2, r) for i, r in enumerate(card)]            # file line number (header = line 1)
rows = [(n, r) for n, r in rows if 31 <= n <= 55]

log = [json.loads(l) for l in open(REPO / "logs/onair.jsonl")]
runs = {}
for d in log:
    if "status" in d and "start_utc" in d and "event" not in d and "heartbeat_utc" not in d and d["start_utc"].startswith("2026-11-01"):
        runs[d["start_utc"]] = d
steps = collections.defaultdict(list); cycles = collections.defaultdict(list)
for d in log:
    if d.get("event") == "power_step" and d["start_utc"] in runs: steps[d["start_utc"]].append(d)
    if d.get("event") == "ladder_cycle" and d["start_utc"] in runs: cycles[d["start_utc"]].append(d)
for k in runs:
    r = runs[k]; r["_t0"] = U(r["tx_start_utc"]); r["_t1"] = U(r["stop_utc"])

def seqrange(seqs):
    s = sorted(set(seqs))
    if not s: return ""
    if s[-1] - s[0] > 40000:                     # 16 bit wrap
        s = sorted(x if x > 32768 else x + 65536 for x in s)
    return f"{s[0] % 65536}-{s[-1] % 65536}"

out = []
for n, r in rows:
    rid, run_dir = r["run_id"], REPO / r["utc_start"][:0] / r["run_dir"]
    stem = re.search(r"rec_[a-z0-9]+_\d{8}T\d{6}Z", r["run_dir"]).group(0)
    meta = json.load(open(REPO / "recordings" / f"{stem}.sigmf-meta"))
    fs = meta["global"]["core:sample_rate"]
    t0 = U(meta["captures"][0]["core:datetime"])
    size = (REPO / "recordings" / f"{stem}.cf32").stat().st_size
    t1 = t0 + size / 8 / fs
    note = r["notes"].split("; field_check")[0].split("; noise-only")[0]
    m = re.search(r"(-?\d+)\s*dBm", note)
    note_p = float(m.group(1)) if m and "noise-only" not in r["notes"][:30] else None
    cover = [k for k, d in runs.items() if d["_t0"] < t1 and d["_t1"] > t0]
    bs = []
    bp = run_dir / "bursts.csv"
    if bp.exists():
        bs = [x for x in csv.DictReader(open(bp)) if x["hdr_ok"] == "True"]
    modes = collections.Counter((x["mode_name"] or "-") + " @" + x["rate"] if x["mode_name"] else "header-only" for x in bs)
    lens = collections.Counter(x["length"] for x in bs if x["mode_name"])
    seqs = [int(float(x["seq"])) for x in bs if x["seq"]]
    tx_txt, pw_txt, sh_txt, cnt_txt, freq, path, cyc_n, status = [], [], [], [], set(), set(), "", []
    pw_set = set()
    for k in cover:
        d = runs[k]
        tx_txt.append(f"{d['start_utc'][11:19]}Z ({d['mode']}, {d['modulation']}, {d['status']}, {F(d['_t0'])}-{F(d['_t1'])})")
        freq.add(d["freq_hz"] / 1e6); path.add(d.get("path", "")); status.append(d["status"])
        sched = d.get("power_schedule")
        st = steps[k]
        if sched:
            # which steps overlap the recording: steps start at tx_start + t_s
            ss = sorted(st, key=lambda e: e["t_s"])
            ov = []
            for j, e in enumerate(ss):
                a = d["_t0"] + e["t_s"]; b = d["_t0"] + ss[j + 1]["t_s"] if j + 1 < len(ss) else d["_t1"]
                if a < t1 and b > t0: ov.append(e)
            pw_txt.append("schedule " + "/".join(f"{x[0]:g}" for x in sched) + f" dBm x {sched[0][1]:g} s; steps in log: " +
                          ", ".join(f"{e['power_target_dbm']:g} dBm (gain {d['gain']:g} if first) at t={e['t_s']:g}s" for e in ss))
            pw_set |= {e["power_target_dbm"] for e in ov}
        else:
            pw_txt.append(f"{d['power_target_dbm']:g} dBm (gain {d['gain']:g}, {d['rms_dbfs']:g} dBFS)")
            pw_set.add(d["power_target_dbm"])
        if d.get("alternate_rrc_window"):
            cs = sorted(cycles[k], key=lambda e: e["t_s"])
            ov = [e for j, e in enumerate(cs) if d["_t0"] + e["t_s"] < t1 and (d["_t0"] + (cs[j + 1]["t_s"] if j + 1 < len(cs) else 1e9)) > t0]
            c = collections.Counter(e["shaping"] for e in ov)
            sh_txt.append(f"window {d['alternate_rrc_window']:g} s: " + ", ".join(f"{k2} {v}" for k2, v in sorted(c.items())) +
                          (f" (cycles {ov[0]['cycle']}-{ov[-1]['cycle']})" if ov else ""))
        else:
            sh_txt.append("default (no alternation)")
        cnt_txt.append(f"TX {d['first_counter']}-{d['last_counter']} ({d['frames_sent']} frames)")
    out.append({
        "card_line": n, "run_id": rid, "site": r["site_name"], "utc_start_card": r["utc_start"],
        "rec_start_utc": F(t0) + "Z", "rec_end_utc": F(t1) + "Z", "rec_s": round(t1 - t0, 1),
        "tx_runs": " | ".join(tx_txt) or "none (no TX in log)",
        "tx_freq_mhz": "/".join(f"{x:.3f}" for x in sorted(freq)), "path": "/".join(sorted(path)),
        "nominal_power_log": " | ".join(pw_txt) or "-",
        "nominal_in_recording": "/".join(f"{x:g}" for x in sorted(pw_set)) if pw_set else "-",
        "shaping": " | ".join(sh_txt) or "-",
        "tx_counters": " | ".join(cnt_txt) or "-",
        "rx_seq_range": seqrange(seqs), "rx_hdr_ok": len(bs),
        "payload_modes": "; ".join(f"{k} x{v}" for k, v in modes.most_common(4)) + (" ..." if len(modes) > 4 else ""),
        "n_modes": len(modes), "payload_length_field": "/".join(f"{k}x{v}" for k, v in lens.most_common(3)),
        "note_label_dbm": "" if note_p is None else f"{note_p:g}",
        "owner_note": note,
    })
cols = list(out[0].keys())
with open(OUT / "items123_runs.csv", "w", newline="") as fh:
    w = csv.DictWriter(fh, cols); w.writeheader(); w.writerows(out)
json.dump(out, open(OUT / "items123_runs.json", "w"), indent=1)
for o in out:
    print(o["card_line"], o["run_id"][:30], o["rec_start_utc"], o["rec_end_utc"], "|", o["tx_runs"][:100], "|", o["nominal_in_recording"], "|", o["note_label_dbm"], "|", o["rx_seq_range"], o["rx_hdr_ok"], "|", o["payload_length_field"])
