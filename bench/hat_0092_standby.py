# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0092 H.3 (FSU at J2, the chip's TX driver off): the residual LO line and the stand-by level at J2 with MODE 0x07 (tx_enable on, driver off)
against 0x0F (driver on), with the idle stream (zeros uncorrected, constant c(3,4) corrected) and state A (TX bits off) as the reference.

    python3 -m bench.hat_0092_standby plan --pads-db 20 --pads-watt 1 [--states A,Bt,B,Ct,C]      limits, states, readings, time (touches nothing)
    python3 -m bench.hat_0092_standby run  --pads-db 20 --pads-watt 1 --cabling-confirmed [--label L]

Why a module of its own: bench/hat_0090_fsu.py is the task 0090 step list (1000 lines, its `plan` and result paths are those of H2); this one is
a single step for 0092 that only reuses its refusals (check_cabling, limit_refusal, checked, StopRun), the FSU frame and the readings helpers, and the
state table, idle files and J2 predictions of bench/hat_0091_lo.py (STATES A, Bt, B, Ct, C; `python3 -m bench.hat_0091_lo build` makes the idle files).

States (default order, lowest expected level first): A = chip TX bits 0, GPIO22 low (after `txcal.sh setup`; no play); Bt = (3,4) MODE 0x07 (driver off)
zeros; B = (3,4) MODE 0x0F zeros; Ct = (3,4) MODE 0x07 + constant c(3,4); C = (3,4) MODE 0x0F + constant c(3,4). A TX state is one `txcal.sh play --file idle
--fsu-cabling --j2-limit-dbm` burst of 10 s per reading group (two groups: the LO line; the channel and stand-by readings).
Readings at J2 (the pads offset is the FSU level offset; every number is the level AT J2, not at the antenna port: the PA stage adds gain later):
  1  LO line: 430.000 MHz, span 50 kHz, RBW 300 Hz, POS detector, N sweeps, linear-power mean of the line window +-1.5 kHz (as `lo` of hat_0090_fsu)
  2  channel: same span / RBW, RMS detector, N sweeps averaged in linear power: power in 34 kHz around the carrier without +-1 kHz around the line,
     and the noise density in dBm/Hz (mean bin power / RBW, same exclusion)
  3  stand-by check: span 2 MHz, RBW 100 kHz, RMS detector: maximum of the sweeps and the value at 430 MHz against -57 dBm (EN 301 783 Table 7,
     conducted, mean power, 0.15 MHz - 1 GHz, RBW 100 kHz)
Stop rules: the prediction of a TX state above the J2 limit of hat_0090_fsu (+22 dBm) is refused before the TX bits are set; an FSU overload flag, a
trace above the limit (state A: above -30 dBm) stop the run; any exception or SIGTERM runs the board `end` (MODE 0x01, TX bits and GPIO22 / 23 low).
Result: analysis/results/update80_0092/standby_<label>.json.
"""
import argparse
import json
import math
import signal
import sys
import time
from datetime import datetime, timezone

import numpy as np

from bench import hat_0089 as H89
from bench import hat_0090_fsu as H
from bench import hat_0091_lo as L
from bench import hat_group4 as G4
from bench import hat_txcal as B

T = H.T
REPO = B.REPO
OUT = REPO / "analysis" / "results" / "update80_0092"
STANDBY_LIMIT_DBM = -57.0
STANDBY_NOTE = "at J2, not the antenna port; the PA stage later adds gain"
DEFAULT_STATES = ("A", "Bt", "B", "Ct", "C")
PAIRS = {"B_minus_Bt": ("B", "Bt"), "C_minus_Ct": ("C", "Ct")}       # driver on (0x0F) minus driver off (0x07)
SPAN, RBW = 50e3, 300.0
POINTS = 1001
CH_BW, CH_EXCL = 34e3, 1e3
SB_SPAN, SB_RBW, SB_POINTS = 2e6, 100e3, 401
SB_SWEEP_S = 0.4
SETUP_S = 1.5
FILE_S = L.FILE_S
GROUPS = ("lo", "channel_standby")


class StopRun(H.StopRun):
    pass


# ---- pure ------------------------------------------------------------------------------------------------------------------------------------
def channel_reading(f, y_list, center, rbw=RBW, bw=CH_BW, excl=CH_EXCL):
    """From RMS traces (list of dBm-per-bin arrays, one per sweep, averaged in linear power): the power in `bw` around the carrier without +-excl around
    the line (dBm) and the noise density there (dBm/Hz = mean bin power / rbw)."""
    f = np.asarray(f, float)
    p = np.mean([10 ** (np.asarray(y, float) / 10) for y in y_list], axis=0)
    sel = (np.abs(f - center) <= bw / 2) & (np.abs(f - center) > excl)
    if not sel.any():
        return None
    df = f[1] - f[0]
    return {"channel_dbm": 10 * math.log10(float(p[sel].sum() * df / rbw)), "density_dbm_hz": 10 * math.log10(float(p[sel].mean() / rbw)),
            "bins": int(sel.sum()), "excluded_hz": excl, "bandwidth_hz": bw, "sweeps": len(y_list)}


def standby_reading(f, y_list, center, limit=STANDBY_LIMIT_DBM):
    """Maximum over all sweeps and bins, the linear-mean value at the bin nearest to the centre, and the margin to the limit (dB, positive = below)."""
    f = np.asarray(f, float)
    ys = [np.asarray(y, float) for y in y_list]
    mx = max(float(y.max()) for y in ys)
    k = int(np.argmin(np.abs(f - center)))
    mean_c = H.lin_mean_dbm([float(y[k]) for y in ys])
    ymax = np.max(np.vstack(ys), axis=0)
    order = np.argsort(ymax)[::-1]
    peaks = []                                                 # the five highest bins at least 150 kHz apart (where a stand-by maximum sits)
    for i in order:
        if all(abs(f[i] - q[0]) >= 150e3 for q in peaks):
            peaks.append((float(f[i]), float(ymax[i])))
        if len(peaks) == 5:
            break
    return {"max_dbm": mx, "max_freq_hz": float(f[int(np.argmax(ymax))]), "peaks": [{"freq_hz": q[0], "dbm": q[1]} for q in peaks], "at_center_dbm": mean_c, "limit_dbm": limit, "margin_db": limit - mx, "below_limit": bool(mx <= limit), "sweeps": len(ys),
            "rbw_hz": SB_RBW, "span_hz": SB_SPAN, "detector": "RMS", "note": STANDBY_NOTE}


def differences(states):
    """Driver on minus driver off for the numbers that both states hold: B - Bt (zeros), C - Ct (corrected)."""
    out = {}
    for name, (on, off) in PAIRS.items():
        a, b = states.get(on), states.get(off)
        if not a or not b:
            continue
        d = {}
        for grp, key, label in (("lo", "lo_dbm", "lo"), ("channel", "channel_dbm", "channel"), ("channel", "density_dbm_hz", "density"),
                                ("standby", "max_dbm", "standby_max"), ("standby", "at_center_dbm", "standby_at_center")):
            if a.get(grp) and b.get(grp) and a[grp].get(key) is not None and b[grp].get(key) is not None:
                d[label + "_db"] = round(a[grp][key] - b[grp][key], 2)
        out[name] = d
    return out


def state_pred(name, c0):
    st = L.STATES[name]
    return None if st["kind"] == "floor" else L.pred_j2(st, c0)


def estimate_s(names, a):
    tot = 0.0
    for n in names:
        if L.STATES[n]["kind"] == "floor":
            tot += 3 * SETUP_S + (2 * a.sweeps) * H.SWEEP_S + a.standby_sweeps * SB_SWEEP_S
        else:
            tot += 2 * H.READING_S + H.FILE_SYNC_S
    return round(tot + 60.0)                                  # + board setup and end


def build_plan(a):
    cab = H.check_cabling(a.pads_db, a.pads_watt, a.att)
    c0 = H89.stored_c0(a.board_id, a.freq_mhz)
    rows = []
    for n in a.states:
        st = L.STATES[n]
        p = state_pred(n, c0)
        why = None if p is None else H.limit_refusal(p)
        if why:
            raise SystemExit("state %s refused: %s" % (n, why))
        rows.append({"state": n, "what": st["what"], "mode_bits": st.get("mode"), "gain": list(st["gain"]) if "gain" in st else None,
                     "idle_file": None if st["kind"] == "floor" else L.idle_file(st, c0).name,
                     "pred_j2_dbm": None if p is None else round(p, 2),
                     "fsu_mixer_dbm": None if p is None else round(H.fsu_mixer_dbm(p, a.pads_db, a.att), 1),
                     "board": "txcal.sh setup only (TX bits 0, GPIO22 low)" if p is None else "txcal.sh play --file --fsu-cabling --j2-limit-dbm %g, two bursts of %g s" % (H.J2_LIMIT_DBM, FILE_S)})
    return {"task": "0092 H.3", "cabling": cabling_text(a), "board_id": a.board_id, "order": list(a.states), "states": rows,
            "limits": {"j2_limit_play_dbm": H.J2_LIMIT_DBM, "state_a_limit_dbm": G4.IDLE_LIMIT_DBM, "standby_limit_dbm": STANDBY_LIMIT_DBM, "standby_note": STANDBY_NOTE,
                       "fsu_mixer_at_limit_dbm": cab["fsu_mixer_at_limit_dbm"], "pads_db": a.pads_db, "pads_watt": a.pads_watt, "fsu_att_db": a.att,
                       "min_pads_db": 20.0, "min_pads_watt": G4.MIN_PADS_WATT, "min_fsu_att_db": G4.MIN_ATT_DB, "temp_stop_mc": T.TEMP_STOP_MC},
            "readings": [
                {"name": "lo", "setup": "%.3f MHz, span %.0f kHz, RBW %.0f Hz, POS, %d points, %d sweeps (linear-power mean of the line window +-%.1f kHz)" % (a.freq_mhz, SPAN / 1e3, RBW, POINTS, a.sweeps, H.LO_WINDOW / 1e3)},
                {"name": "channel", "setup": "same span / RBW, RMS, %d sweeps linear mean: power in %.0f kHz without +-%.0f kHz around the line, density dBm/Hz" % (a.sweeps, CH_BW / 1e3, CH_EXCL / 1e3)},
                {"name": "standby", "setup": "span %.0f MHz, RBW %.0f kHz, RMS, %d points, %d sweeps: max and value at %.0f MHz against %.0f dBm (%s)" % (
                    SB_SPAN / 1e6, SB_RBW / 1e3, SB_POINTS, a.standby_sweeps, a.freq_mhz, STANDBY_LIMIT_DBM, STANDBY_NOTE)}],
            "differences": "B-Bt and C-Ct (driver on minus driver off), in dB, from the states' own readings", "estimate_s": estimate_s(a.states, a)}


def cabling_text(a):
    return ("Lime TX -> 40 dB -> J1 (Lime idle, muted); J2 -> pads %g dB (>= %g W) -> FSU RF input (input attenuation %g dB, level offset = pads); %.3f MHz; fan on"
            % (a.pads_db, a.pads_watt, a.att, a.freq_mhz))


def print_plan(plan):
    print(plan["cabling"])
    for k, v in plan["limits"].items():
        print("  limit %-24s %s" % (k, v))
    for r in plan["states"]:
        print("  state %-3s %-52s pred J2 %6s dBm  FSU mixer %6s dBm  %s" % (r["state"], r["what"], r["pred_j2_dbm"], r["fsu_mixer_dbm"], r["board"]))
    for r in plan["readings"]:
        print("  reading %-9s %s" % (r["name"], r["setup"]))
    print("  differences: %s" % plan["differences"])
    print("  time estimate about %.1f min" % (plan["estimate_s"] / 60))


# ---- FSU readings (one function per group; deadline = time after which no new sweep starts, None = no limit) -----------------------------------
def sweeps_until(fsu, a, n, deadline, limit, secs_each, collect):
    k = 0
    while k < n and (deadline is None or time.time() + secs_each + 0.5 < deadline):
        fsu.single()
        fr, y = fsu.trace()
        H.checked(fsu, a, y, limit=limit)
        collect(fr, y)
        k += 1
    return k


def read_lo(fsu, a, limit, deadline):
    f0 = a.freq_mhz * 1e6
    fsu.setup(f0, SPAN, RBW, points=POINTS, detector="POS", att=a.att, ref=limit, level_offset=a.pads_db)
    lines, floors = [], []

    def col(fr, y):
        win = np.abs(fr - f0) <= H.LO_WINDOW
        lines.append(float(y[win].max()))
        floors.append(float(np.median(y[~win])))
    k = sweeps_until(fsu, a, a.sweeps, deadline, limit, H.SWEEP_S, col)
    if deadline is not None and k < min(3, a.sweeps):
        raise StopRun("only %d LO sweeps fitted into the burst" % k)
    return {"lo_dbm": H.lin_mean_dbm(lines) if lines else None, "sweeps_dbm": [round(v, 2) for v in lines], "n_sweeps": k, "floor_dbm": float(np.mean(floors)) if floors else None,
            "sweep_std_db": float(np.std(lines, ddof=1)) if len(lines) > 1 else None, "span_hz": SPAN, "rbw_hz": RBW, "detector": "POS"}


def read_channel(fsu, a, limit, deadline):
    f0 = a.freq_mhz * 1e6
    fsu.setup(f0, SPAN, RBW, points=POINTS, detector="RMS", att=a.att, ref=limit, level_offset=a.pads_db)
    ys, fr0 = [], [None]

    def col(fr, y):
        ys.append(np.asarray(y, float))
        fr0[0] = fr
    k = sweeps_until(fsu, a, a.sweeps, deadline, limit, H.SWEEP_S, col)
    if deadline is not None and k < min(3, a.sweeps):
        raise StopRun("only %d channel sweeps fitted into the burst" % k)
    r = channel_reading(fr0[0], ys, f0) if ys else None
    return dict(r or {}, span_hz=SPAN, rbw_hz=RBW, detector="RMS", n_sweeps=k)


def read_standby(fsu, a, limit, deadline):
    f0 = a.freq_mhz * 1e6
    fsu.setup(f0, SB_SPAN, SB_RBW, points=SB_POINTS, detector="RMS", att=a.att, ref=limit, level_offset=a.pads_db)
    ys, fr0 = [], [None]

    def col(fr, y):
        ys.append(np.asarray(y, float))
        fr0[0] = fr
    k = sweeps_until(fsu, a, a.standby_sweeps, deadline, limit, SB_SWEEP_S, col)
    if deadline is not None and k < 1:
        raise StopRun("no stand-by sweep fitted into the burst")
    return standby_reading(fr0[0], ys, f0) if ys else {}


def play_args(rel, st, pred, a):
    args = ["play", "--file", rel, "--dac-gain", str(st["gain"][0]), "--mixer-gain", str(st["gain"][1]), "--mode-bits", st["mode"], "--pred-dbm", "%.2f" % pred,
            "--fsu-cabling", "--j2-limit-dbm", "%g" % H.J2_LIMIT_DBM]
    if a.swap_slots:
        args.append("--swap-slots")
    return args


def rel_of(fp):
    try:
        return str(fp.relative_to(REPO))
    except ValueError:
        return str(fp)


def burst(fsu, a, st, rel, pred, groups, secs):
    """One `txcal.sh play` burst of an idle file; the FSU groups run while it plays (the same frame as hat_0090_fsu.play_burst)."""
    why = H.limit_refusal(pred)
    if why:
        raise StopRun("not started: " + why)
    args = play_args(rel, st, pred, a)
    b = B.TxBurst(*args)
    r = {}
    try:
        if not b.wait("play", 60):
            raise StopRun("the burst did not start: " + b.text()[-800:])
        t_play = b.t.get("play", time.time())
        deadline = t_play + secs - 0.3
        for g in groups:
            r[g] = GROUP_FN[g](fsu, a, H.J2_LIMIT_DBM if getattr(a, "driver_off_ref_dbm", None) is None else a.driver_off_ref_dbm, deadline)
        meta = r["burst"] = {"overran_burst": bool(time.time() > deadline + 0.3), "rc": b.finish(secs + 60), "temp_end_mc": b.temp_end, "placement": b.placement(),
                             "args": args}
        if meta["rc"] != 0:
            raise StopRun("board burst exit %s: %s" % (r["rc"], b.text()[-800:]))
        t = G4.temp_reason(b.temp_end)
        if t:
            raise StopRun(t)
        return r
    except StopRun as e:
        e.reading = r
        b.stop()
        raise
    except BaseException:
        b.stop()
        raise


GROUP_FN = {"lo": read_lo, "channel": read_channel, "standby": read_standby}


def body_standby(a, res, fsu):
    plan = build_plan(a)                                           # refusals before the first TX bit
    res["plan"] = plan
    res["cabling_text"] = cabling_text(a)
    c0 = H89.stored_c0(a.board_id, a.freq_mhz)
    for n in a.states:
        st = L.STATES[n]
        if st["kind"] != "floor" and not L.idle_file(st, c0).exists():
            raise StopRun("idle file %s missing: run `python3 -m bench.hat_0091_lo build`" % L.idle_file(st, c0).name)
    B.board_setup(res, a)
    states = res["states"] = {}
    for n in a.states:
        st = L.STATES[n]
        e = states[n] = {"what": st["what"], "mode_bits": st.get("mode"), "t0": datetime.now(timezone.utc).isoformat()}
        if st["kind"] == "floor":
            pred = None
            e["lo"] = read_lo(fsu, a, G4.IDLE_LIMIT_DBM, None)
            e["channel"] = read_channel(fsu, a, G4.IDLE_LIMIT_DBM, None)
            e["standby"] = read_standby(fsu, a, G4.IDLE_LIMIT_DBM, None)
            why = G4.idle_reason(max(e["standby"]["max_dbm"], e["lo"]["lo_dbm"]))
            if why:
                raise StopRun(why)
        else:
            pred = state_pred(n, c0)
            why = H.limit_refusal(pred)
            if why:
                raise StopRun("%s not started: %s" % (n, why))
            fp = L.idle_file(st, c0)
            rel = rel_of(fp)
            H.sync_file(fp)
            e["pred_j2_dbm"] = round(pred, 2)
            e["gain"], e["file"] = list(st["gain"]), fp.name
            b1 = burst(fsu, a, st, rel, pred, ("lo",), FILE_S)
            b2 = burst(fsu, a, st, rel, pred, ("channel", "standby"), FILE_S)
            e["bursts"] = [b1.pop("burst"), b2.pop("burst")]
            e.update(b1)
            e.update(b2)
        s = e.get("standby", {})
        print("  %-3s %-52s LO %7.1f dBm  channel %7.1f dBm (%7.1f dBm/Hz)  stand-by max %7.1f dBm (%s %.1f dB, at J2)" % (
            n, st["what"], e["lo"]["lo_dbm"], e["channel"].get("channel_dbm", float("nan")), e["channel"].get("density_dbm_hz", float("nan")), s.get("max_dbm", float("nan")),
            "below the limit by" if s.get("below_limit") else "ABOVE the limit by", abs(s.get("margin_db", float("nan")))), flush=True)
    res["differences"] = differences(states)
    res["standby_limit"] = {"value_dbm": STANDBY_LIMIT_DBM, "source": "docs/regulation/etsi-en-301-783.md Table 7", "note": STANDBY_NOTE}
    for k, v in res["differences"].items():
        print("  %s: %s" % (k, v), flush=True)


def write_result(label, res):
    OUT.mkdir(parents=True, exist_ok=True)
    res.pop("_synced", None)
    p = OUT / ("standby_%s.json" % label)
    p.write_text(json.dumps(res, indent=1, default=str) + "\n")
    print("->", p)
    return p


def run_cmd(a, body):
    """The frame of hat_0090_fsu.run_cmd with this step's result path: FSU open, StopRun, the board `end` on every way out, the result file."""
    res = H.common_result(a, "standby")
    fsu, stop = None, None
    try:
        fsu = G4.open_fsu(a)
        res["fsu"] = fsu.idn
        body(a, res, fsu)
    except G4.StopRun as e:
        stop = str(e)
        res["stop_reading"] = getattr(e, "reading", None)
        print("STOP:", stop, flush=True)
    except BaseException as e:  # noqa: BLE001
        stop = "%s: %s" % (type(e).__name__, e)
        res["exception"] = stop
        raise
    finally:
        if fsu:
            try:
                fsu.continuous()
                fsu.close()
            except Exception as e:  # noqa: BLE001
                res["fsu_close_error"] = repr(e)
        ok_end = B.board_end(res)
        res["stop"], res["end_ok"] = stop, ok_end
        write_result(a.label, res)
    return 0 if stop is None and ok_end else 1


def build_parser():
    ap = argparse.ArgumentParser(prog="python3 -m bench.hat_0092_standby", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("plan", "run"))
    ap.add_argument("--pads-db", type=float, required=True)
    ap.add_argument("--pads-watt", type=float, required=True)
    ap.add_argument("--fsu-att-db", "--att", dest="att", type=float, default=20.0)
    ap.add_argument("--ip", default="192.168.10.10")
    ap.add_argument("--board-id", default=H.BOARD_ID)
    ap.add_argument("--label", default="run")
    ap.add_argument("--freq-mhz", type=float, default=H.F_MHZ)
    ap.add_argument("--states", default=",".join(DEFAULT_STATES), help="order of the states, from A, Bt, B, Ct, C")
    ap.add_argument("--sweeps", type=int, default=5, help="LO and channel sweeps per burst (3..6 fit into a 10 s burst)")
    ap.add_argument("--standby-sweeps", type=int, default=3)
    ap.add_argument("--swap-slots", action="store_true")
    ap.add_argument("--cabling-confirmed", action="store_true")
    ap.add_argument("--driver-off-ref-dbm", type=float, default=None,
                    help="task 0092 H.3 second pass: only the states A, Bt, Ct; the FSU reference level (and the trace stop) of the TX states at this J2 "
                         "level instead of +22 dBm, for a lower floor (the first pass measured them at or below -51 dBm; a trace above the reference stops)")
    return ap


def parse(argv=None):
    a = build_parser().parse_args(argv)
    a.states = [s for s in a.states.split(",") if s]
    bad = [s for s in a.states if s not in DEFAULT_STATES]
    if bad or len(set(a.states)) != len(a.states) or not a.states:
        raise SystemExit("--states: a list without repeats from %s (got %s)" % (",".join(DEFAULT_STATES), a.states))
    if not 3 <= a.sweeps <= 6:
        raise SystemExit("--sweeps 3..6 (the 10 s burst holds the LO and the channel group in separate bursts)")
    if not 1 <= a.standby_sweeps <= 6:
        raise SystemExit("--standby-sweeps 1..6")
    H.check_cabling(a.pads_db, a.pads_watt, a.att)
    if a.driver_off_ref_dbm is not None:
        if any(s not in ("A", "Bt", "Ct") for s in a.states):
            raise SystemExit("--driver-off-ref-dbm: only the states A, Bt, Ct (driver off or TX off)")
        if not -60.0 <= a.driver_off_ref_dbm <= -20.0:
            raise SystemExit("--driver-off-ref-dbm: between -60 and -20 dBm at J2")
    if a.step != "plan" and not a.cabling_confirmed:
        raise SystemExit("--cabling-confirmed is required: the owner confirms J2 -> pads (>= 20 dB, >= 1 W) -> FSU, Lime TX -> 40 dB -> J1")
    return a


def main(argv=None):
    a = parse(argv)
    plan = build_plan(a)                                           # the refusals before anything else
    if a.step == "plan":
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / ("standby_plan_%s.json" % a.label)).write_text(json.dumps(plan, indent=1, default=str) + "\n")
        print_plan(plan)
        return 0
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt("SIGTERM")))
    return run_cmd(a, body_standby)


if __name__ == "__main__":
    sys.exit(main())
