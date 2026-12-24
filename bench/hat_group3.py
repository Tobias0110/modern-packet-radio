# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Group 3 of the HAT bring-up (task 0084; task 0086 item E), the PC side: the Lime's CW tone, the FSU level calibration, the board steps.

    python3 -m bench.hat_group3 cal    --pads-db 30 --cabling lime-pads-fsu     Lime -> pads -> FSU: level, LO and image at every test frequency
    python3 -m bench.hat_group3 board  --cal <cal.json> --cabling lime-pads-j1   Lime -> pads -> J1: tone sign, image, X1 sweep (group3.sh tone)
    python3 -m bench.hat_group3 starts --cal <cal.json> --cabling lime-pads-j1 --mode plain|warmup|reinit|toggle --n 500

Conducted only (the owner cables; `--cabling` states the cabling the owner confirmed and is written into the results). The Lime runs at its
minimum TX gain (CLAUDE.md: set first thing after opening) with a CW tone OFFSET_HZ above its LO, LO = the chip's RX LO (no Lime LO offset,
docs/hardware/lime-dc-offset.md). `cal` refuses to go on, mutes the Lime and fails when the tone at the pad output is above LIMIT_DBM (-30 dBm
at J1, task 0086 E) less a 3 dB margin; `board` and `starts` refuse without a `cal` file whose maximum is below that limit. The chip's TX is
never enabled (group3.sh has no --allow-tx). Nothing radiates.
Frequencies: 430.000 MHz (inside X1's passband 428-432 MHz) and 437.700 MHz (the on-air frequency, in X1's transition band), and a sweep
424-441 MHz in 0.5 MHz steps through both. X1's response = (tone in dBFS at the chip) - (tone in dBm at the pad output, FSU), relative to
430.000 MHz; the LNA and PGA gains are not changed between the points.
Output: analysis/results/hat_bringup_0084/group3/{cal,board,starts_<mode>}.json (small summaries; the captures stay on the board and are deleted).
"""
import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "analysis" / "results" / "hat_bringup_0084" / "group3"
RASPI = REPO / "tools" / "raspi-board"
OFFSET_HZ = 10e3
RMS_DBFS = -12.0
LIN_STEP_DB = 10.0
IMG_SHIFT_HZ = 20e3        # the chip's LO above the Lime's for the image measurement
LIMIT_DBM = -30.0
MARGIN_DB = 3.0
LOW_ATT_MAX_DBM = -60.0     # a first reading at >= 20 dB FSU attenuation at or below this level allows a lower attenuation
F_PASS, F_AIR = 430.000e6, 437.700e6
BOARD_SCRIPT = "tools/raspi-board/hat0084/group3.sh"


def frequencies():
    f = np.r_[np.arange(424.0e6, 441.0e6 + 1, 0.5e6), F_PASS, F_AIR]
    return [float(x) for x in np.unique(np.round(f))]


def label(f):
    return f"f{f / 1e6:.3f}".replace(".", "p")


def check_level(rows, limit=LIMIT_DBM, margin=MARGIN_DB):
    """(ok, worst row): every tone at the pad output at least `margin` dB below `limit`."""
    worst = max(rows, key=lambda r: r["tone_dbm"])
    return worst["tone_dbm"] <= limit - margin, worst


def x1_response(cal_rows, tone_rows):
    """X1 (plus the chip's own small slope) relative to 430.000 MHz: chip dBFS minus FSU dBm, per frequency."""
    cal = {round(r["freq_hz"]): r for r in cal_rows}
    pts = []
    for t in tone_rows:
        f = round(t["freq_mhz"] * 1e6)
        if f in cal and t["metrics"]["phase"] != 0:
            pts.append({"freq_hz": f, "chip_dbfs": t["metrics"]["tone_dbfs"], "fsu_dbm": cal[f]["tone_dbm"],
                        "gain_db": t["metrics"]["tone_dbfs"] - cal[f]["tone_dbm"], "floor_dbfs_hz": t["metrics"]["floor_dbfs_hz"]})
    ref = next((p["gain_db"] for p in pts if p["freq_hz"] == round(F_PASS)), None)
    for p in pts:
        p["rel_db"] = None if ref is None else p["gain_db"] - ref
    return pts


def ssh_board(*args, timeout=120):
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "raspi", "cd work && bash " + BOARD_SCRIPT + " " + " ".join(args)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def sync_up():
    for p in ("tools/raspi-board/hat0084", "tools/sx1255_ctl.py"):
        subprocess.run([str(RASPI / "raspi-sync-up"), p], check=True, cwd=REPO)


def git_commit():
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=REPO).stdout.strip()


def open_lime(f0):
    from sounder import common as C
    from sounder.lime import LimeTx
    fs = C.SYMBOL_RATE * C.SPS
    radio = LimeTx()                      # sets the lowest TX gain before anything else
    radio.configure(fs, f0)               # gain None: the minimum of the gain range
    return radio, fs


def tone_stream(radio, fs, rms_dbfs):
    from bench.rs_measure import Streaming
    from sounder.pulse import cw_blocks
    return Streaming(radio, cw_blocks(fs, OFFSET_HZ, rms_dbfs))


def cmd_cal(a):
    from bench.fsu import FSU
    res = {"step": "cal", "start": datetime.now(timezone.utc).isoformat(), "cabling": a.cabling, "pads_db": a.pads_db, "offset_hz": OFFSET_HZ,
           "rms_dbfs": RMS_DBFS, "limit_dbm": LIMIT_DBM, "fsu_att_db": a.att, "fsu_rbw_hz": a.rbw, "fsu_ref_dbm": a.ref if a.att < 20 else 10.0, "commit": git_commit()}
    fsu = FSU(a.ip)
    res["fsu"] = fsu.idn
    rows, ok = [], False
    radio = None
    try:
        fsu.setup(F_PASS, 40e3, a.rbw, points=801, detector="POS", att=a.att, ref=a.ref if a.att < 20 else 10.0, level_offset=0.0)
        radio, fs = open_lime(F_PASS)
        res["radio"] = radio.info()
        d, tx, ch = radio.dev, radio.TX, radio.ch
        with tone_stream(radio, fs, RMS_DBFS):
            for f in [F_PASS] + [x for x in frequencies() if x != F_PASS]:
                d.setFrequency(tx, ch, f)
                lo = d.getFrequency(tx, ch)
                fsu.send(f"FREQ:CENT {lo:.0f}")
                time.sleep(0.05)
                fsu.single()
                fr, y = fsu.trace()
                at = lambda x: float(y[np.abs(fr - x) <= 1.5e3].max())
                k = int(np.argmax(y))
                rows.append({"freq_hz": f, "lo_hz": lo, "tone_dbm": at(lo + OFFSET_HZ), "image_dbm": at(lo - OFFSET_HZ), "lo_dbm": at(lo),
                             "peak_hz_from_lo": float(fr[k] - lo), "floor_dbm": float(np.median(y[np.abs(np.abs(fr - lo) - OFFSET_HZ) > 3e3])),
                             "overload": fsu.overload()["raw"]})
                ok, worst = check_level(rows)
                print(f"{f / 1e6:8.3f} MHz: tone {rows[-1]['tone_dbm']:7.1f} dBm  image {rows[-1]['image_dbm']:7.1f}  LO {rows[-1]['lo_dbm']:7.1f}"
                      f"  peak at LO{rows[-1]['peak_hz_from_lo']:+.0f} Hz", flush=True)
                if not ok:
                    print(f"STOP: {worst['tone_dbm']:.1f} dBm at {worst['freq_hz'] / 1e6:.3f} MHz is above {LIMIT_DBM - MARGIN_DB:.0f} dBm", flush=True)
                    break
            # linearity reference of the Lime itself: the same tone 10 dB lower at 430.000 MHz
        if ok:
            d.setFrequency(tx, ch, F_PASS)
            with tone_stream(radio, fs, RMS_DBFS - LIN_STEP_DB):
                fsu.send(f"FREQ:CENT {F_PASS:.0f}")
                fsu.single()
                fr, y = fsu.trace()
                res["lin_tone_dbm"] = float(y[np.abs(fr - F_PASS - OFFSET_HZ) <= 1.5e3].max())
        res["fsu_settings"] = fsu.settings()
    finally:
        if radio is not None:
            radio.mute()
            radio.close()
        fsu.continuous()
        fsu.close()
    pass_row = next((r for r in rows if r["freq_hz"] == F_PASS), None)
    res.update({"rows": rows, "level_ok": bool(ok), "max_tone_dbm": max(r["tone_dbm"] for r in rows) if rows else None,
                "lime_tone_at_plus_offset": bool(pass_row and abs(pass_row["peak_hz_from_lo"] - OFFSET_HZ) < 1.5e3),
                "lime_image_dbc_at_430": None if not pass_row else pass_row["image_dbm"] - pass_row["tone_dbm"],
                "stop": datetime.now(timezone.utc).isoformat()})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "cal.json").write_text(json.dumps(res, indent=1, default=str))
    if a.att >= 20:     # the reading at >= 20 dB is kept: it is what allows a lower attenuation for the same cabling
        (OUT / "cal_att20.json").write_text(json.dumps(res, indent=1, default=str))
    print(f"cal: level_ok {res['level_ok']}, max {res['max_tone_dbm']} dBm, Lime tone at +offset {res['lime_tone_at_plus_offset']}, "
          f"Lime image {res['lime_image_dbc_at_430']} dBc -> {OUT / 'cal.json'}")
    return 0 if ok and res["lime_tone_at_plus_offset"] else 1


def load_cal(path):
    cal = json.loads(Path(path).read_text())
    if not cal.get("level_ok") or cal.get("max_tone_dbm") is None or cal["max_tone_dbm"] > LIMIT_DBM - MARGIN_DB:
        raise SystemExit(f"{path}: the level calibration did not pass (max {cal.get('max_tone_dbm')} dBm): refusing")
    return cal


def cmd_board(a):
    cal = load_cal(a.cal)
    sync_up()
    res = {"step": "board", "start": datetime.now(timezone.utc).isoformat(), "cabling": a.cabling, "cal": str(a.cal), "commit": git_commit(),
           "offset_hz": OFFSET_HZ, "rms_dbfs": RMS_DBFS, "steps": []}
    rc, out = ssh_board("setup")
    res["steps"].append({"setup": rc, "log": out[-3000:]})
    if rc != 0:
        print(out); return 1
    radio, fs = open_lime(F_PASS)
    tones = []
    try:
        d, tx, ch = radio.dev, radio.TX, radio.ch
        with tone_stream(radio, fs, RMS_DBFS):
            for f in [F_PASS, F_AIR] + [x for x in frequencies() if x not in (F_PASS, F_AIR)]:
                d.setFrequency(tx, ch, f)
                rc, out = ssh_board("tone", "--freq", f"{f / 1e6:.6f}", "--label", label(f))
                m = re.search(r"^#tone \S+ \S+ (\{.*\})$", out, re.M)
                tones.append({"freq_mhz": f / 1e6, "rc": rc, "metrics": json.loads(m.group(1)) if m else None,
                              "placement": next((l for l in out.splitlines() if l.startswith("Placement:")), None),
                              "fails": [l for l in out.splitlines() if l.startswith("FAIL")]})
                t = tones[-1]
                print(f"{f / 1e6:8.3f} MHz: rc {rc}  " + (f"tone {t['metrics']['tone_hz']:+.0f} Hz {t['metrics']['tone_dbfs']:.1f} dBFS, "
                      f"image {t['metrics']['image_db']:.1f} dB, floor {t['metrics']['floor_dbfs_hz']:.1f} dBFS/Hz" if m else out[-400:]), flush=True)
                if rc != 0 or not m:
                    break
        lin = img = None
        if tones and tones[-1]["metrics"]:
            # the chip's image without the Lime's: chip LO IMG_SHIFT_HZ above the Lime's LO (the Lime's LO is not moved, lime-dc-offset.md). The tone
            # is then at -10 kHz in the chip, the chip's own image of it at +10 kHz, the Lime's image at -30 kHz and its LO leak at -20 kHz.
            d.setFrequency(tx, ch, F_PASS)
            with tone_stream(radio, fs, RMS_DBFS):
                rc, out = ssh_board("tone", "--freq", f"{(F_PASS + IMG_SHIFT_HZ) / 1e6:.6f}", "--label", "img")
                m = re.search(r"^#tone \S+ \S+ (\{.*\})$", out, re.M)
                img = json.loads(m.group(1)) if m else None
            d.setFrequency(tx, ch, F_PASS)
            with tone_stream(radio, fs, RMS_DBFS - LIN_STEP_DB):
                rc, out = ssh_board("tone", "--freq", f"{F_PASS / 1e6:.6f}", "--label", "lin")
                m = re.search(r"^#tone \S+ \S+ (\{.*\})$", out, re.M)
                lin = json.loads(m.group(1)) if m else None
    finally:
        radio.mute()
        radio.close()
    good = [t for t in tones if t["metrics"]]
    p430 = next((t["metrics"] for t in good if abs(t["freq_mhz"] * 1e6 - F_PASS) < 1), None)
    resp = x1_response(cal["rows"], good)
    air = next((p for p in resp if p["freq_hz"] == round(F_AIR)), None)
    res.update({"tones": tones, "x1_response": resp, "lin": lin, "img": img, "img_shift_hz": IMG_SHIFT_HZ,
                # the sign: the tone at +10 kHz when both LOs are equal, at -10 kHz with the chip's LO 20 kHz higher (both, or the slots are swapped)
                "tone_sign_ok": bool(p430 and p430["phase"] == 1 and img and img["phase"] == -1),
                "image_db_430": img["image_db"] if img else None,
                "image_db_430_same_lo": p430["image_db"] if p430 else None,     # includes the Lime's own image (<= -23 dBc, FSU floor)
                "image_ok": bool(img and img["phase"] == -1 and img["image_db"] >= 24.0),
                "lin_step_db": None if not (lin and p430) else p430["tone_dbfs"] - lin["tone_dbfs"],
                "lin_step_fsu_db": cal["rows"][0]["tone_dbm"] - cal["lin_tone_dbm"] if "lin_tone_dbm" in cal else None,
                "x1_rel_db_at_437p7": air["rel_db"] if air else None, "stop": datetime.now(timezone.utc).isoformat()})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "board.json").write_text(json.dumps(res, indent=1, default=str))
    print(f"board: tone sign ok {res['tone_sign_ok']}, image {res['image_db_430']} dB (ok {res['image_ok']}), X1 at 437.700 relative to 430.000: "
          f"{res['x1_rel_db_at_437p7']} dB, linearity step {res['lin_step_db']} dB (Lime/FSU {res['lin_step_fsu_db']}) -> {OUT / 'board.json'}")
    return 0 if res["tone_sign_ok"] and res["image_ok"] else 1


def cmd_starts(a):
    load_cal(a.cal)
    sync_up()
    name = f"hat0084_group3_starts_{a.mode}"
    radio, fs = open_lime(F_PASS)
    try:
        with tone_stream(radio, fs, RMS_DBFS):
            subprocess.run([str(RASPI / "raspi-run"), "--no-sync", name, "bash", BOARD_SCRIPT, "starts", "--mode", a.mode, "--n", str(a.n),
                            "--freq", f"{F_PASS / 1e6:.6f}"], check=True, cwd=REPO)
            deadline = time.time() + a.n * (3.0 if a.mode == "reinit" else 1.5) + 300
            while True:
                time.sleep(30)
                st = subprocess.run([str(RASPI / "raspi-run"), "--status", name], capture_output=True, text=True, cwd=REPO).stdout
                if "finished" in st.splitlines()[0] if st else False:
                    break
                if time.time() > deadline:
                    print("deadline passed; the board run is left to finish, the Lime stops now:\n" + st)
                    break
    finally:
        radio.mute()
        radio.close()
    log = subprocess.run(["ssh", "-o", "BatchMode=yes", "raspi", f"cat work/{name}.log"], capture_output=True, text=True).stdout
    res = {"step": "starts", "mode": a.mode, "n": a.n, "cabling": a.cabling, "commit": git_commit(),
           "placement": next((l for l in log.splitlines() if l.startswith("Placement:")), None),
           "result_lines": [l for l in log.splitlines() if l.startswith(("#starts", "PASS", "FAIL", "INFO", "SUMMARY", "#info", "#vcgencmd"))]}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"starts_{a.mode}.json").write_text(json.dumps(res, indent=1))
    print("\n".join(res["result_lines"]))
    return 0 if any(l.startswith("SUMMARY") and ": OK" in l for l in res["result_lines"]) else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m bench.hat_group3", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("cal", "board", "starts"))
    ap.add_argument("--cabling", required=True, choices=("lime-pads-fsu", "lime-pads-j1"), help="the cabling the owner confirmed")
    ap.add_argument("--pads-db", type=float, help="attenuation between the Lime and the FSU / J1 (information)")
    ap.add_argument("--cal", type=Path, default=OUT / "cal.json")
    ap.add_argument("--mode", default="plain", choices=("plain", "warmup", "reinit", "toggle"))
    ap.add_argument("--n", type=int, default=500)
    ap.add_argument("--att", type=float, default=20.0, help="FSU RF attenuation (>= 20 dB first, CLAUDE.md)")
    ap.add_argument("--ref", type=float, default=-50.0, help="FSU reference level with --att below 20 dB (a low level lowers the FSU's floor)")
    ap.add_argument("--rbw", type=float, default=300.0, help="FSU resolution bandwidth, Hz")
    ap.add_argument("--ip", default="192.168.10.10")
    a = ap.parse_args(argv)
    want = {"cal": "lime-pads-fsu", "board": "lime-pads-j1", "starts": "lime-pads-j1"}[a.step]
    if a.cabling != want:
        raise SystemExit(f"step {a.step} needs the cabling {want}")
    if a.step == "cal" and a.att < 20:
        # CLAUDE.md: at least 20 dB FSU attenuation at first; lower only after a reading at >= 20 dB of the same cabling showed the level is small
        first = json.loads((OUT / "cal.json").read_text()) if (OUT / "cal.json").exists() else {}
        if not (first.get("fsu_att_db", 20.0) >= 20 and first.get("cabling") == a.cabling and first.get("max_tone_dbm") is not None
                and first["max_tone_dbm"] <= LOW_ATT_MAX_DBM):
            raise SystemExit(f"FSU attenuation below 20 dB needs a first reading at >= 20 dB with every level <= {LOW_ATT_MAX_DBM} dBm")
    return {"cal": cmd_cal, "board": cmd_board, "starts": cmd_starts}[a.step](a)


if __name__ == "__main__":
    sys.exit(main())
