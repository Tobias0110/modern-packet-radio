# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0059 item 3: Site F (144947Z, header 24 %) against Site E (150357Z, header 100 %). Analysis only, no TX.

    python3 analysis/results/field_20261107/item3_site_e.py [--jobs 2] [--skip-decode]

Parts (recordings/ is read, not copied; nothing is written except item3_site_e.json / .png):
 A  noise and level over time from the raw recording: 2 ms blocks, power in 34 kHz at the channel and in two reference bands
    (off-channel), 10th / 50th / 90th percentile per 10 s; median spectrum of the quiet blocks (spurs); level of every detected burst
    over its header length against the local noise (failed bursts included); decoded fraction per transmitted burst from the seq numbers.
 B  per burst from bursts.csv: rho, header training SINR, cfo over time (30 s bins).
 C  header re-decode with analysis.rx_v1 (the module is not changed: NT_HDR and rx_v1_eq.TAP_COUNTS are overridden in the scratch process):
    V0 = defaults (9 T/2 taps), V1 = up to 33 T/2 taps (+-8 T). Per burst the selected tap count, the equalizer weights and the
    preamble cross-correlation delay profile |sum conj(b_n) R_nj|^2 over +-8 T (energy at the edge of the 9-tap span?). Payload skipped.
 D  the overload events of 150357Z through items678_survey.survey (spectrum of every event, background, carriers) and the bursts around.
"""
import argparse
import csv
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
from scipy import signal

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
from modem import parallel  # noqa: E402
from sounder import frame_v1 as F  # noqa: E402
from analysis import field_check as FC, rx_v1, rx_v1_eq as EQ, rx_v1_sync as SY1  # noqa: E402

OUT = Path(__file__).resolve().parent
RUNS = {"A": "20261107T144947Z", "B": "20261107T150357Z"}   # A = Site F (24 %), B = Site E (100 %)
FS = 250000.0
K_DBM = -63.31421  # dBm = dBFS + k (task 0016, tuner 49.6)
BLK = 500          # 2 ms
NV = ((0, "channel"), (-22e3, "ref -22k"), (50e3, "ref +50k"))   # offsets of the 34 kHz bands from the recording centre (the channel is at nominal_offset)
V_NT = {"V0": (9, (1, 3, 5, 9)), "V1": (33, (1, 3, 5, 9, 13, 17, 25, 33))}


def rec_path(r):
    return REPO / "recordings" / f"rec_rtlsdr_{r}.cf32"


def offset_of(r):
    m = json.loads(rec_path(r).with_suffix(".sigmf-meta").read_text())["global"]
    return float(m.get("sounder:nominal_offset_hz", -75000.0))


def load_csv(r):
    rows = list(csv.DictReader(open(REPO / "analysis/results" / f"field_rec_rtlsdr_{r}" / "bursts.csv")))
    g = lambda k: np.array([float(x[k]) if x[k] not in ("", "nan") else np.nan for x in rows])  # noqa: E731
    return {"t": g("t_s"), "start": g("start"), "ok": np.array([x["hdr_ok"] == "True" for x in rows]), "rho": g("rho"), "cfo": g("cfo_hz"),
            "sinr_tr": g("sinr_hdr_train_db"), "seq": g("seq"), "snr": g("snr_db"), "clip": g("clip_frac"), "status": [x["status"] for x in rows]}


def pct(v, q=(10, 50, 90)):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    return [float(x) for x in np.percentile(v, q)] if len(v) else [None] * len(q)


def r1(v):
    return None if v is None else round(float(v), 2)


# ---------------------------------------------------------------- A: noise and level from the raw recording
def noise_level(r):
    path = rec_path(r)
    off = offset_of(r)
    n = path.stat().st_size // 8
    mm = np.memmap(path, np.complex64, "r", shape=(n,))
    f = np.fft.fftfreq(BLK, 1 / FS)
    w = np.hanning(BLK)
    norm = BLK * np.sum(w ** 2)
    sel = []
    for o, _ in NV:
        c = off + o if o == 0 else o     # channel at nominal offset; reference bands at fixed offsets from the centre
        sel.append(np.abs(f - c) <= 17e3)
    chunk = int(FS * 10)
    bands = [[] for _ in NV]
    spec = []          # per 10 s: median PSD of the quiet blocks (500 bins, dBFS per bin)
    for lo in range(0, n - BLK, chunk):
        x = np.asarray(mm[lo:lo + chunk])
        nb = len(x) // BLK
        X = np.fft.fft(x[:nb * BLK].reshape(nb, BLK) * w, axis=1)
        P = np.abs(X) ** 2 / norm
        pb = [P[:, s].sum(1) for s in sel]
        for i in range(len(NV)):
            bands[i].append(pb[i])
        quiet = pb[0] <= np.percentile(pb[0], 10) * 10 ** 0.3
        spec.append(np.median(P[quiet], axis=0) if quiet.sum() > 5 else np.full(BLK, np.nan))
    bands = [np.concatenate(b) for b in bands]
    d = lambda v: 10 * np.log10(np.maximum(v, 1e-30))  # noqa: E731
    per10 = []
    nb10 = int(10 * FS / BLK)
    for k in range(0, len(bands[0]) // nb10):
        row = {"t0": 10 * k}
        for i, (_, nm) in enumerate(NV):
            seg = bands[i][k * nb10:(k + 1) * nb10]
            row[nm] = [r1(d(np.percentile(seg, q)) + K_DBM) for q in (10, 50, 90)]
        per10.append(row)
    # quiet-block spectrum over the whole recording and spurs
    sp = np.nanmedian(np.array(spec), axis=0)
    fr = np.fft.fftshift(f)
    spd = d(np.fft.fftshift(sp)) + K_DBM
    from scipy import ndimage
    fl = ndimage.median_filter(spd, 25, mode="nearest")
    ok = (np.abs(fr) > 4e3) & (np.abs(fr) < 112e3) & (np.abs(fr - off) > 22e3)
    spurs = [{"f_khz_from_centre": float(fr[i] / 1e3), "dB_over_floor": r1(spd[i] - fl[i])} for i in np.flatnonzero(ok & (spd - fl > 4))]
    floor_in = float(np.median(spd[(np.abs(fr - off) < 15e3)]))
    floor_out = float(np.median(spd[ok]))
    # level of each detected burst over its header length, against the 10th percentile of the surrounding 10 s (channel band)
    c = load_csv(r)
    nh = SY1.HEADER_TOTAL * F.BASE_SPS   # preamble + header block at 226.4 kS/s
    n_in = int(round(nh * FS / F.FS))
    fsel = np.abs(np.fft.fftfreq(n_in, 1 / FS) - off) <= 17e3
    hw = np.hanning(n_in)
    lvl = np.full(len(c["t"]), np.nan)
    for j, s in enumerate(c["start"]):
        i0 = int(round(s * FS / F.FS))
        if i0 < 0 or i0 + n_in > n:
            continue
        X = np.fft.fft(np.asarray(mm[i0:i0 + n_in]) * hw)
        lvl[j] = np.sum(np.abs(X[fsel]) ** 2) / (n_in * np.sum(hw ** 2))
    nz = np.array([10 ** ((row["channel"][0] - K_DBM) / 10) for row in per10])   # 10th pct noise per 10 s (linear), 2 ms blocks, noise-bias not corrected
    tb = np.minimum((c["t"] // 10).astype(int), len(nz) - 1)
    ex = d(np.maximum(lvl - nz[tb], 1e-30)) - d(nz[tb])     # (P - N) / N in dB per detection (header window)
    return {"rec": r, "per10": per10, "spur": spurs, "floor_dbm_per_bin_channel": r1(floor_in), "floor_dbm_per_bin_outside": r1(floor_out),
            "level_excess_db": ex.tolist(), "level_dbm": (d(lvl) + K_DBM).tolist()}


# ---------------------------------------------------------------- C: header re-decode with variants
_HOOK = {"on": False, "R": None, "w": None, "taps": None}
_INIT = False


def _install():
    global _INIT
    if _INIT:
        return
    _INIT = True
    reg0, ts0, hs0 = EQ.regressors, EQ.train_select, rx_v1.header_stage

    def reg(m, pos, step, nt):
        R = reg0(m, pos, step, nt)
        if _HOOK["on"] and len(pos) == SY1.HEADER_TOTAL:
            _HOOK["R"] = R
        return R

    def ts(R, b, counts=None, const=None):
        w, nv, c = ts0(R, b, counts, const)
        if _HOOK["on"]:
            _HOOK["w"], _HOOK["taps"] = w, c
        return w, nv, c

    def hs(y, start_f, cfo):
        _HOOK["on"], _HOOK["R"], _HOOK["w"] = True, None, None
        try:
            out = hs0(y, start_f, cfo)
        finally:
            _HOOK["on"] = False
        if out is not None and _HOOK["R"] is not None:
            R = _HOOK["R"]
            n0 = F.PREAMBLE_LEN
            cc = np.conj(F.PREAMBLE)[:, None] * R[:n0]
            prof = np.abs(cc.mean(0)) ** 2
            out["_prof"] = prof
            out["_w"] = np.abs(_HOOK["w"][:R.shape[1]]) ** 2
            out["_taps"] = _HOOK["taps"]
            _REC.append((start_f + _BASE0[0], out))
        return out

    EQ.regressors, EQ.train_select, rx_v1.header_stage = reg, ts, hs
    rx_v1.payload_stage = lambda *a, **k: None   # header statistics only


_REC, _BASE0 = [], [0]


def decode_task(task):
    var, rec, i, k, w = task
    _install()
    nt, counts = V_NT[var]
    rx_v1.NT_HDR, EQ.TAP_COUNTS = nt, counts
    SY1.METHOD = "v2"
    info = FC.file_info(rec_path(rec), json.loads(rec_path(rec).with_suffix(".sigmf-meta").read_text())["global"], offset_of(rec))
    lo_in, hi_in, base0 = FC.window_bounds(info, k, w)
    _BASE0[0] = base0
    del _REC[:]
    x_in = FC.read_window(info, lo_in, hi_in)
    bs, *_ = FC.blanked_window(x_in, info, lo_in, k, w, base0, cfilter=True)
    outs = []
    for b in bs:
        key = b["start_f"]
        m = [o for s, o in _REC if abs(s - key) < 1.0]
        o = m[-1] if m else None
        outs.append({"t": b["t_s"], "ok": bool(b["hdr_ok"]), "rho": float(b["rho"]), "sinr_tr": float(b["sinr_hdr_train_db"]), "cfo": float(b["cfo_hz"]),
                     "taps": None if o is None else int(o["_taps"]), "prof": None if o is None else o["_prof"].tolist(),
                     "w": None if o is None else o["_w"].tolist()})
    return outs


def decode_variant(rec, var, jobs):
    n = rec_path(rec).stat().st_size // 8
    w = int(10 * F.FS)
    nout = int(np.ceil(n * F.FS / FS))
    tasks = [(var, rec, i, k, w) for i, k in enumerate(range(0, nout, w))]
    res = parallel.pmap(decode_task, tasks, jobs=jobs)
    allb = sorted((b for r in res for b in r), key=lambda b: b["t"])
    dd = []
    for b in allb:    # one record per burst start (windows overlap 1 s)
        if dd and b["t"] - dd[-1]["t"] < 64 / F.FS:
            if b["ok"] and not dd[-1]["ok"]:
                dd[-1] = b
        else:
            dd.append(b)
    return dd


def summarize_variant(dd):
    ok = np.array([b["ok"] for b in dd])
    t = np.array([b["t"] for b in dd])
    taps = np.array([b["taps"] if b["taps"] is not None else -1 for b in dd])
    prof = np.array([b["prof"] for b in dd if b["prof"] is not None and b["ok"]]) if any(b["ok"] and b["prof"] for b in dd) else None
    profall = np.array([b["prof"] for b in dd if b["prof"] is not None])
    wt = np.array([b["w"] for b in dd if b["w"] is not None and b["ok"]]) if any(b["ok"] and b["w"] for b in dd) else None
    out = {"bursts": len(dd), "hdr_ok": int(ok.sum()), "hdr_rate": float(ok.mean()),
           "per30s_rate": [r1(ok[(t // 30) == i].mean()) for i in range(int(t.max() // 30) + 1)],
           "taps_hist": {int(k): int((taps == k).sum()) for k in np.unique(taps)}}
    if prof is not None and len(prof):
        npr = prof.shape[1]
        db = 10 * np.log10(prof / prof[:, npr // 2:npr // 2 + 1])
        out["profile_median_db_rel_centre"] = [r1(v) for v in np.median(db, axis=0)]
        out["profile_lags_T"] = [float(v) for v in (np.arange(npr) - npr // 2) / 2]
    if wt is not None and len(wt):
        npr = wt.shape[1]
        nrm = wt / wt.sum(1, keepdims=True)
        lag = (np.arange(npr) - npr // 2) / 2
        out["w_energy_frac_outside_pm2T"] = pct(nrm[:, np.abs(lag) > 2].sum(1))
        out["w_energy_frac_outside_pm1T"] = pct(nrm[:, np.abs(lag) > 1].sum(1))
        out["w_energy_at_span_edge_pm2T"] = pct(nrm[:, np.isclose(np.abs(lag), 2)].sum(1))
    return out


# ---------------------------------------------------------------- main
def survey_events(rec):
    spec = importlib.util.spec_from_file_location("items678_survey", REPO / "analysis/results/field_20261101/items678_survey.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.survey(f"rec_rtlsdr_{rec}")


def tcsv(c):
    """Per-30 s statistics from bursts.csv."""
    t = c["t"]
    nb = int(t.max() // 30) + 1
    rows = []
    for i in range(nb):
        m = (t // 30) == i
        ok = c["ok"][m]
        sq = c["seq"][m & c["ok"]]
        txn = (sq.max() - sq.min() + 1) if len(sq) > 1 else None
        rows.append({"t0": 30 * i, "detections": int(m.sum()), "hdr_ok": int(ok.sum()), "ok_of_detections": r1(ok.mean()),
                     "tx_by_seq": None if txn is None else int(txn),
                     "rho_med": r1(np.nanmedian(c["rho"][m])), "sinr_train_med": r1(np.nanmedian(c["sinr_tr"][m])),
                     "sinr_train_med_ok": r1(np.nanmedian(c["sinr_tr"][m & c["ok"]])) if (m & c["ok"]).any() else None,
                     "cfo_med_ok": r1(np.nanmedian(c["cfo"][m & c["ok"]])) if (m & c["ok"]).any() else None})
    return rows



def psd_periods(r, periods):
    """Median PSD (per 2 kHz group, dBm) of the 2 ms blocks in each period (s): where does the in-channel extra power of A at 130-170 s sit?"""
    path = rec_path(r)
    n = path.stat().st_size // 8
    mm = np.memmap(path, np.complex64, "r", shape=(n,))
    w = np.hanning(BLK)
    norm = BLK * np.sum(w ** 2)
    out = {}
    for a, b in periods:
        x = np.asarray(mm[int(a * FS):int(b * FS)])
        nb = len(x) // BLK
        P = np.abs(np.fft.fft(x[:nb * BLK].reshape(nb, BLK) * w, axis=1)) ** 2 / norm
        m = np.fft.fftshift(np.median(P, axis=0)).reshape(-1, 4).mean(1)   # 4 bins = 2 kHz
        out[f"{a}-{b}"] = (10 * np.log10(m) + K_DBM)
    fr = np.fft.fftshift(np.fft.fftfreq(BLK, 1 / FS)).reshape(-1, 4).mean(1)
    return fr, out


def threshold_curve():
    """P(header ok) against the header training SINR, pooled over all 2026-11-07 recordings (and A alone)."""
    s, o, sa, oa = [], [], [], []
    for r in ("131010Z", "134912Z", "140214Z", "144947Z", "150357Z", "151937Z", "152340Z"):
        c = load_csv("20261107T" + r)
        s += list(c["sinr_tr"]); o += list(c["ok"])
        if r == "144947Z":
            sa, oa = c["sinr_tr"], c["ok"]
    s, o, sa, oa = map(np.array, (s, o, sa, oa))
    rows = []
    for lo in range(0, 10):
        m = (s >= lo) & (s < lo + 1)
        ma = (sa >= lo) & (sa < lo + 1)
        rows.append({"sinr_train_db": lo, "n_all": int(m.sum()), "ok_all": r1(o[m].mean()) if m.sum() else None, "n_A": int(ma.sum()), "ok_A": r1(oa[ma].mean()) if ma.sum() else None})
    return rows


def run_structure(r):
    """Fast or slow variation of A: success rate in 5 s bins against the binomial spread for the same mean rate (30 s blocks)."""
    c = load_csv(r)
    t, ok = c["t"], c["ok"]
    z = []
    for i in range(int(t.max() // 30) + 1):
        m30 = (t // 30) == i
        p = ok[m30].mean()
        for j in range(6):
            m = m30 & (((t - 30 * i) // 5) == j)
            if m.sum() > 5 and 0 < p < 1:
                z.append((ok[m].mean() - p) / np.sqrt(p * (1 - p) / m.sum()))
    z = np.array(z)
    return {"bins": len(z), "z_std": r1(np.std(z)), "note": "std of the 5 s success rate about the 30 s rate in binomial sigmas (1 = independent bursts, >1 = fades lasting seconds)"}


def event_spectra(r, events, nf=128):
    """Spectrum of every clip event (event +- 0.5 ms, 128-point frames: the events are 1-2 ms long, shorter than items678_survey's 1024 frames)
    against the median PSD of the 10 s around it; peak, flatness, excess per region."""
    path = rec_path(r)
    meta = json.loads(path.with_suffix(".sigmf-meta").read_text())["global"]
    f0, off = meta["sounder:frequency"], offset_of(r)
    n = path.stat().st_size // 8
    mm = np.memmap(path, np.complex64, "r", shape=(n,))
    w = np.hanning(nf)
    fr = np.fft.fftshift(np.fft.fftfreq(nf, 1 / FS))

    def psd(x):
        m = (len(x) - nf) // (nf // 2) + 1
        fr_ = np.stack([x[i * nf // 2:i * nf // 2 + nf] * w for i in range(m)])
        return np.fft.fftshift(np.abs(np.fft.fft(fr_, axis=1)) ** 2 / np.sum(w ** 2) / nf, axes=1)

    out = []
    for e in events:
        i0, i1 = int(e["start_s"] * FS) - int(0.0005 * FS), int((e["start_s"] + e["dur_s"]) * FS) + int(0.0005 * FS)
        seg = np.asarray(mm[i0:i1])
        bg = np.asarray(mm[max(0, i0 - int(5 * FS)):i0 + int(5 * FS)])
        Pb = np.median(psd(bg)[::4], axis=0)
        Pe = psd(seg).mean(0)
        inch = np.abs(fr - off) <= 17e3
        away = ~inch & (np.abs(fr) > 6e3)
        dbm = lambda v: float(10 * np.log10(np.sum(v)) + K_DBM)  # noqa: E731
        ex = 10 * np.log10(Pe / Pb)
        j = int(np.argmax(np.where(away, Pe, 0)))
        out.append({"start_s": e["start_s"], "dur_ms": 1e3 * e["dur_s"], "clipped_samples": int(np.sum((np.abs(seg.real) >= 0.99) | (np.abs(seg.imag) >= 0.99))),
                    "peak_amp": float(np.abs(seg).max()), "total_dbm": dbm(Pe), "background_total_dbm": dbm(Pb), "in_channel_dbm": dbm(Pe[inch]), "away_dbm": dbm(Pe[away]),
                    "excess_in_channel_db": r1(10 * np.log10(Pe[inch].sum() / Pb[inch].sum())), "excess_away_db": r1(10 * np.log10(Pe[away].sum() / Pb[away].sum())),
                    "peak_rf_mhz": float((f0 + fr[j]) / 1e6), "flatness_peak_over_median_db": r1(10 * np.log10(Pe[away].max() / np.median(Pe[away]))),
                    "excess_by_25khz": [{"f_khz": float(a / 1e3), "db": r1(np.mean(ex[(fr >= a) & (fr < a + 25e3)]))} for a in np.arange(-125e3, 125e3, 25e3)]})
    return out


def plot(res):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 3, figsize=(13, 3.8))
    for tag, col in (("A", "tab:red"), ("B", "tab:blue")):
        x = res[tag]
        t = [r["t0"] + 5 for r in x["per10"]]
        ax[0].plot(t, [r["ref +50k"][1] for r in x["per10"]], col, label=f"{tag} reference band +50 k, median")
        ax[0].plot(t, [r["channel"][0] for r in x["per10"]], col, ls="--", label=f"{tag} channel, 10th pct")
        ax[1].plot([r["t0"] + 15 for r in x["csv_per30s"]], [100 * (r["hdr_ok"] / r["tx_by_seq"] if r["tx_by_seq"] else 0) for r in x["csv_per30s"]], color=col, marker="o", label=tag)
        pr = x["decode_V1"].get("profile_median_db_rel_centre")
        if pr:
            ax[2].plot(x["decode_V1"]["profile_lags_T"], pr, color=col, marker=".", label=f"{tag} preamble correlation profile")
    ax[0].set(xlabel="s", ylabel="dBm in 34 kHz", title="noise over time")
    ax[1].set(xlabel="s", ylabel="% of transmitted bursts (seq) decoded", title="header success", ylim=(-3, 103))
    ax[2].set(xlabel="lag, symbols T", ylabel="dB re centre", title="delay profile (median of decoded headers)")
    for a_ in ax:
        a_.grid(alpha=.3)
        a_.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(OUT / "item3_site_e.png", dpi=90)


def main():
    ap = argparse.ArgumentParser()
    parallel.add_jobs_argument(ap)
    ap.add_argument("--skip-decode", action="store_true", help="keep decode_V* of the existing json")
    a = ap.parse_args()
    a.jobs = min(a.jobs, 2)
    res = {"runs": RUNS, "note": "A = 144947Z Site F (24 % header), B = 150357Z Site E (100 %)"}
    for tag, r in RUNS.items():
        c = load_csv(r)
        nl = noise_level(r)
        ex = np.array(nl.pop("level_excess_db"))
        nl.pop("level_dbm")
        t = c["t"]
        bins = [{"t0": 30 * i, "excess_med_all": r1(np.nanmedian(ex[(t // 30) == i])), "excess_med_ok": r1(np.nanmedian(ex[((t // 30) == i) & c["ok"]])) if (((t // 30) == i) & c["ok"]).any() else None,
                 "excess_med_failed": r1(np.nanmedian(ex[((t // 30) == i) & ~c["ok"]])) if (((t // 30) == i) & ~c["ok"]).any() else None} for i in range(int(t.max() // 30) + 1)]
        res[tag] = {"rec": r, "csv_per30s": tcsv(c), "header_level_excess_db_per30s": bins, **nl,
                    "rho": {"ok": [r1(v) for v in pct(c["rho"][c["ok"]])], "failed": [r1(v) for v in pct(c["rho"][~c["ok"]])]},
                    "snr_db_ok_pct": [r1(v) for v in pct(c["snr"][c["ok"]])],
                    "sinr_hdr_train_ok_pct": [r1(v) for v in pct(c["sinr_tr"][c["ok"]])], "sinr_hdr_train_failed_pct": [r1(v) for v in pct(c["sinr_tr"][~c["ok"]])],
                    "cfo_ok_pct": [r1(v) for v in pct(c["cfo"][c["ok"]])], "cfo_failed_pct": [r1(v) for v in pct(c["cfo"][~c["ok"]])],
                    "n_detections": int(len(t)), "n_ok": int(c["ok"].sum()),
                    "tx_by_seq": int(np.nanmax(c["seq"][c["ok"]]) - np.nanmin(c["seq"][c["ok"]]) + 1), "seq_unique_ok": int(len(set(c["seq"][c["ok"]])))}
        print(tag, "noise/level done", flush=True)
    if a.skip_decode and (OUT / "item3_site_e.json").exists():
        old = json.loads((OUT / "item3_site_e.json").read_text())
        for tag in RUNS:
            for var in V_NT:
                res[tag][f"decode_{var}"] = old[tag][f"decode_{var}"]
    if not a.skip_decode:
        for tag, r in RUNS.items():
            for var in V_NT:
                dd = decode_variant(r, var, a.jobs)
                res[tag][f"decode_{var}"] = summarize_variant(dd)
                print(tag, var, res[tag][f"decode_{var}"]["hdr_ok"], "/", len(dd), flush=True)
    res["threshold_curve"] = threshold_curve()
    res["A_run_structure"] = run_structure(RUNS["A"])
    fr, ps = psd_periods(RUNS["A"], [(60, 120), (130, 170)])
    d_ = ps["130-170"] - ps["60-120"]
    ch = np.abs(fr - offset_of(RUNS["A"])) <= 17e3
    res["A_psd_diff_130_170_minus_60_120_db"] = {"in_channel_mean": r1(10 * np.log10(np.mean(10 ** (d_[ch] / 10)))),
                                                  "outside_median": r1(np.median(d_[(~ch) & (np.abs(fr) > 6e3)])),
                                                  "max_bin": {"f_khz": r1(fr[np.argmax(np.where(ch, d_, -99))] / 1e3), "db": r1(d_[ch].max())},
                                                  "by_8khz": [{"f_khz": r1(f0 / 1e3), "db": r1(np.mean(d_[(fr >= f0) & (fr < f0 + 8e3)]))} for f0 in np.arange(-125e3, 125e3, 8e3)]}
    res["events_B"] = survey_events(RUNS["B"])
    res["events_A"] = survey_events(RUNS["A"])
    cb = load_csv(RUNS["B"])
    ev = []
    for e in res["events_B"]["clip_events"]:
        t0 = e["start_s"]
        j = np.argsort(np.abs(cb["t"] - t0))[:3]
        ev.append({"start_s": t0, "dur_ms": 1e3 * e["dur_s"], "nearest_bursts": [{"t_s": float(cb["t"][i]), "dt_ms": float(1e3 * (cb["t"][i] - t0)), "hdr_ok": bool(cb["ok"][i]), "status": cb["status"][i],
                                                                              "clip_frac": float(cb["clip"][i]), "cfo_hz": float(cb["cfo"][i]), "rho": float(cb["rho"][i])} for i in sorted(j)]})
    res["event_bursts_B"] = ev
    res["event_spectra_B"] = event_spectra(RUNS["B"], res["events_B"]["clip_events"])
    (OUT / "item3_site_e.json").write_text(json.dumps(res, indent=1, default=float))
    plot(res)
    print("written")


if __name__ == "__main__":
    main()
