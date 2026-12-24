# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Validation of the trace-driven prediction (sim/trace_rc.py, analysis/trace.py) on the emulator recordings of task 0011/0014.

    python3 -m analysis.trace_validation [--rec recordings/emu_v0_0014] [--res analysis/results/emu_v0_0014]
                                         [--out analysis/results/trace_validation_0014]

Per recording (emu_v0_snr<S>_fd<F>.cf32, analysed to <res>/snr<S>_fd<F>/frames.csv, emulator gain in .gain.npz):
 1. alignment of the emulator gain to the recording time (lag, correlation, drift between the halves),
 2. trace extracted by several methods against the true |g|^2: correlation, RMS dB error above -15 dB, percentiles, LCR / AFD,
 3. mean SNR: setpoint, rx_summary of the sigmf-meta, several estimators,
 4. frames lost / bridged against fade depth, bridging error of linear / Wiener / sample fill on a synthetic frame loss,
 5. goodput of the rate-control model (base / OLLA / genie, bursts 512 and 2048) from the extracted trace, from the true gain at the
    setpoint, against the hardware closed loop of analysis/link_test (summary.json files) and its simulation reference.
Outputs: validation.json, goodput_comparison.csv, trace_vs_true.png, cdf.png, goodput.png.
"""
import argparse
import csv
import json
import re
from pathlib import Path

import numpy as np

from . import trace as T

REPO = Path(__file__).resolve().parent.parent
LINK_RUNS = ["link_test_20261018T103119Z", "link_test_20261018T115228Z"]
METHODS = {   # name: (amplitude, interpolation, fill, phase, deconvolution)
    "snr_linear (old, no tap)": ("snr", "linear", "linear", "auto", False),
    "snr_bandlimited (old)": ("snr", "bandlimited", "linear", "raw", False),
    "power_linear": ("power", "linear", "linear", "auto", False),
    "power_bandlimited_rawphase": ("power", "bandlimited", "wiener", "raw", False),
    "power_bandlimited": ("power", "bandlimited", "wiener", "auto", False),
    "tap_bandlimited": ("tap", "bandlimited", "wiener", "auto", False),
    "auto_bandlimited_deconv (new)": ("auto", "bandlimited", "wiener", "auto", True),
}
NEW = "auto_bandlimited_deconv (new)"
OLD = "snr_bandlimited (old)"


def pct(x, q):
    return float(np.percentile(x, q))


def meta_of(rec):
    m = json.load(open(rec.with_suffix(".sigmf-meta")))["global"]
    return m["sounder:rx_summary"], m


def block_median_power(tg, g_lin, block=0.1):
    n = int(block * 1000); k = len(g_lin) // n
    return np.median(g_lin[:k * n].reshape(k, n).mean(axis=1))


def analyse_recording(rec, res, rng):
    name = rec.name.replace("emu_v0_", "").replace(".cf32", "")
    snr_set = float(re.match(r"snr(\d+)", name).group(1)); fd = float(re.search(r"fd(\d+)", name).group(1))
    fd = 13.4 if fd == 13 else float(fd)
    fr = T.load_frames(res / name / "frames.csv")
    z = np.load(rec.with_suffix(".gain.npz")); tgt = z["t"]; gain = z["gain"][:, 0]; G = np.abs(gain) ** 2
    rx, meta = meta_of(rec)
    t = fr["t"]; pdb = fr["power_db"]; pl = 10 ** (pdb / 10)
    out = {"name": name, "snr_setpoint_db": snr_set, "fd_hz": fd, "frames": int(len(t)), "emu_seed": int(z["seed"]), "emu_mean_gain": float(G.mean())}

    # ---- 1. alignment
    idx, tf, n = T.frame_grid(t, fr["counter"])
    lag, c = T.align(t, pl, tgt, gain, t_frame=tf)
    h1 = len(t) // 2
    l1, c1 = T.align(t[:h1], pl[:h1], tgt, gain, t_frame=tf, search=(lag - 0.05, lag + 0.05), step=0.0005)
    l2, c2 = T.align(t[h1:], pl[h1:], tgt, gain, t_frame=tf, search=(lag - 0.05, lag + 0.05), step=0.0005)
    snr_c = T.align(t, 10 ** (fr["snr_db"] / 10), tgt, gain, t_frame=tf, search=(lag - 0.05, lag + 0.05), step=0.0005)
    out["alignment"] = {"lag_s": lag, "corr_power_db_vs_true_frame_power": c, "lag_first_half_s": l1, "lag_second_half_s": l2,
                        "drift_us_per_min": 1e6 * (l2 - l1) / ((t[-1] - t[0]) / 2) * 60, "frame_period_s": tf,
                        "corr_snr_db_vs_true_frame_power": snr_c[1],
                        "note": "lag = emulator time of a frame start minus recording time; TX starts 1 s before RX, RX discards 0.5 s: expected 1.5 s"}
    Ptrue = T.frame_truth(tgt, gain, t, lag, tf, "power")
    Ctrue = T.frame_truth(tgt, gain, t, lag, tf, "complex")
    out["frame_level"] = {"corr_power_vs_mean_power": float(np.corrcoef(pl, Ptrue)[0, 1]),
                          "corr_power_vs_abs_mean_gain_sq": float(np.corrcoef(pl, Ctrue)[0, 1]),
                          "corr_tap_vs_mean_power": float(np.corrcoef(np.abs(fr["h"]) ** 2, Ptrue)[0, 1]),
                          "corr_snr_vs_mean_power": float(np.corrcoef(10 ** (fr["snr_db"] / 10), Ptrue)[0, 1]),
                          "rms_db_power_vs_true_above_m15": None}
    rel = 10 * np.log10(Ptrue / Ptrue.mean())
    m = rel > -15
    scale = pl[m].mean() / Ptrue[m].mean()
    out["frame_level"]["rms_db_power_vs_true_above_m15"] = float(np.sqrt(np.mean((10 * np.log10(pl[m] / scale / Ptrue[m])) ** 2)))

    # ---- 2. traces vs true
    tr = {}
    gtrue_all = {}
    stats = {}
    for mname, (amp, interp, fill, phase, dec) in METHODS.items():
        trc = T.extract(fr, amp=amp, interp=interp, fill=fill, phase=phase, deconv=dec)
        tr[mname] = trc
        ts = trc.tg + lag + tf / 2          # emulator time of the 1 kHz samples (frame centre)
        k = np.round((ts - tgt[0]) * 1000).astype(int); ok = (k >= 0) & (k < len(G))
        gt = G[k[ok]]
        ge = trc.g[ok]
        gtrue_all[mname] = (ts[ok], gt, ge)
        st = T.compare_traces(ge, gt)
        st["fade_est"] = T.fade_stats(ge / ge.mean()); st["fade_true"] = T.fade_stats(gt / gt.mean())
        stats[mname] = st
    out["trace_vs_true"] = stats
    out["theory_lcr_afd"] = {f"{th}": dict(zip(("lcr_per_s", "afd_ms"), T.rayleigh_lcr_afd(fd, th))) for th in (-10, -20)}
    out["missing_frames"] = {"grid_points": n, "detected": int(len(t)), "missing": int(n - len(t)), "crc_failed": int((~fr["crc_ok"]).sum())}

    # ---- frames vs fade depth
    edges = [-60, -20, -15, -10, -5, 0, 20]
    bins = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        mm = (rel >= lo) & (rel < hi)
        if mm.any():
            bins.append({"rel_db": [lo, hi], "frames": int(mm.sum()), "crc_failed_share": float((~fr["crc_ok"][mm]).mean()),
                         "median_abs_err_db_power": float(np.median(np.abs(10 * np.log10(pl[mm] / scale / Ptrue[mm]))))})
    out["frames_vs_depth"] = bins
    miss_depth = []
    gidx = np.setdiff1d(np.arange(n), idx)
    for i in gidx:
        tt = t[0] + tf * i
        a = int(round((tt + lag - tgt[0]) * 1000)); miss_depth.append(float(10 * np.log10(G[a:a + int(tf * 1000)].mean() / G.mean())))
    out["missing_frames"]["true_depth_db_of_missing"] = miss_depth

    # ---- synthetic frame loss: drop frames with the crc-failure probability of their depth, then bridge
    pf = np.interp(rel, [-20, -15, -10, -5, 0], [0.9, 0.7, 0.4, 0.15, 0.05])
    keep = rng.random(len(t)) > pf
    sub = {k: (v[keep] if isinstance(v, np.ndarray) else v) for k, v in fr.items()}
    drops = {}
    for fill in ("linear", "wiener", "sample"):
        trc = T.extract(sub, fill=fill)
        ts = trc.tg + lag + tf / 2; k = np.round((ts - tgt[0]) * 1000).astype(int); ok = (k >= 0) & (k < len(G))
        mt = (db_ := T.db(G[k[ok]] / G.mean()))
        st = T.compare_traces(trc.g[ok], G[k[ok]])
        br = trc.bridged[ok]
        e = T.db(trc.g[ok] / trc.g[ok].mean())[br] - mt[br]
        st.update({"dropped_frames": int((~keep).sum()), "bridged_samples": int(br.sum()), "bridged_bias_db": float(np.mean(e)),
                   "bridged_rms_db": float(np.sqrt(np.mean(e ** 2))), "fd_fit_hz": trc.fd_fit,
                   "p1_est_db": st["p1_est_db"], "p1_true_db": st["p1_true_db"], "fade_est": T.fade_stats(trc.g[ok] / trc.g[ok].mean())})
        drops[fill] = st
    out["synthetic_frame_loss"] = {"drop_probability": "crc-failure-like, 0.9 at -20 dB ... 0.05 at 0 dB", "results": drops}

    # ---- 3. mean SNR
    P = pl
    ms = {}
    sn = fr["snr_db"]
    ms["setpoint_avg_snr_34k_db"] = snr_set
    ms["old_10log_mean_snr_i"] = T.mean_snr34_db(P, sn, "snr", lin=True)
    ms["floor_fit"] = T.mean_snr34_db(P, sn, "floor", lin=True)
    ms["min1pct"] = T.mean_snr34_db(P, sn, "min1", lin=True)
    # meta: dBFS of the 34 kHz channel in 100 ms blocks (median) and the noise in 34 kHz
    trn = tr[NEW]
    gtr = T.extract(fr)      # mean-1 trace; scale back to P units
    block_med_rel = block_median_power(gtr.tg, gtr.g)           # median of 100 ms blocks / mean
    snr_meta_median = rx["channel_power_dbfs_median"] - rx["noise_in_34k_dbfs"]       # median-block SNR (includes noise power, negligible)
    ms["meta_median_block_snr_db"] = snr_meta_median
    ms["meta_mean_snr_from_trace_median_ratio"] = float(snr_meta_median - 10 * np.log10(block_med_rel))
    ms["true_gain_median_block_over_mean_db"] = float(10 * np.log10(block_median_power(tgt, G) / G.mean()))
    ms["trace_median_block_over_mean_db"] = float(10 * np.log10(block_med_rel))
    off = rx["channel_power_dbfs_median"] - 10 * np.log10(block_med_rel * P.mean())   # dBFS minus power_db units
    ms["meta_mean_snr_using_true_gain_ratio"] = float(snr_meta_median - ms["true_gain_median_block_over_mean_db"])
    ms["meta_noise_method"] = T.mean_snr34_db(P, sn, "meta", lin=True, meta_noise_db=rx["noise_in_34k_dbfs"] - off)
    ms["noise_floor_fit_dbfs"] = float(10 * np.log10(T.noise_floor_lin(P / 10 ** (sn / 10))) + off)
    ms["noise_in_34k_dbfs_meta"] = rx["noise_in_34k_dbfs"]
    ms["floor_vs_meta_db"] = ms["floor_fit"] - ms["meta_mean_snr_using_true_gain_ratio"]
    ms["old_vs_meta_db"] = ms["old_10log_mean_snr_i"] - ms["meta_mean_snr_using_true_gain_ratio"]
    ms["old_error_db"] = ms["old_10log_mean_snr_i"] - snr_set
    ms["floor_error_db"] = ms["floor_fit"] - snr_set
    ms["meta_noise_error_db"] = ms["meta_noise_method"] - snr_set
    out["mean_snr"] = ms
    out["_series"] = {"tr": tr, "gtrue": gtrue_all, "lag": lag, "tf": tf, "G": G, "tgt": tgt, "fr": fr, "snr_est": ms["floor_fit"], "snr_old": ms["old_10log_mean_snr_i"]}
    return out


def hardware_table():
    rows = []
    for d in LINK_RUNS:
        p = REPO / "analysis" / "results" / d / "summary.json"
        for r in json.load(open(p)):
            rows.append({"run": d, "snr": r["snr34_db"], "fd": r["fd_hz"], "burst": r["burst_bytes"], "hw_kbps": r["goodput_protocol_kbps"],
                         "hw_cw_per": r["codeword_per"], "sim_kbps": r.get("sim", {}).get("goodput_kbps"), "gain_file": REPO / "analysis" / "results" / d / f"gain_snr{r['snr34_db']:g}_fd{r['fd_hz']:g}_b{r['burst_bytes']}.npz"})
    return rows


def goodput_rows(results, bursts=(512, 2048), seeds=(1, 2, 3)):
    hw = hardware_table(); rows = []
    for r in results:
        s = r["_series"]; G = s["G"]; g_true = G / G.mean()
        fdk = r["fd_hz"]
        trc_new = s["tr"][NEW]; trc_old = s["tr"][OLD]
        a_new = T.predict_goodput(trc_new.g, s["snr_est"], bursts, convention="avg", seeds=seeds)
        a_old = T.predict_goodput(trc_old.g, s["snr_old"] - T.ES_N0_OFFSET_DB, bursts, convention="pep", seeds=seeds)   # as trace_rc did
        a_pep = T.predict_goodput(trc_new.g, s["snr_est"], bursts, convention="pep", seeds=seeds)
        b = T.predict_goodput(g_true, r["snr_setpoint_db"], bursts, convention="avg", seeds=seeds)
        snr_real = r["mean_snr"]["meta_mean_snr_using_true_gain_ratio"]      # realised SNR from the recorder's off-signal noise
        b2 = T.predict_goodput(g_true, snr_real, bursts, convention="avg", seeds=seeds)
        for B in bursts:
            h = next((x for x in hw if x["snr"] == r["snr_setpoint_db"] and x["fd"] == fdk and x["burst"] == B), None)
            hwk = h["hw_kbps"] if h else None
            row = {"recording": r["name"], "snr_setpoint_db": r["snr_setpoint_db"], "fd_hz": fdk, "burst": B,
                   "extracted_olla": a_new[B]["olla"], "extracted_base": a_new[B]["base"], "extracted_genie": a_new[B]["genie"],
                   "extracted_olla_old_method": a_old[B]["olla"], "extracted_olla_pep_convention": a_pep[B]["olla"],
                   "snr_realised_db": snr_real, "truegain_realised_snr_olla": b2[B]["olla"], "truegain_olla": b[B]["olla"], "truegain_base": b[B]["base"], "truegain_genie": b[B]["genie"],
                   "hardware_closed_loop": hwk, "link_test_sim_olla": h["sim_kbps"] if h else None}
            if hwk:
                row["dev_extracted_vs_hw_pct"] = 100 * (row["extracted_olla"] / hwk - 1)
                row["dev_old_method_vs_hw_pct"] = 100 * (row["extracted_olla_old_method"] / hwk - 1)
                row["dev_truegain_vs_hw_pct"] = 100 * (row["truegain_olla"] / hwk - 1)
                row["dev_linktest_sim_vs_hw_pct"] = 100 * (row["link_test_sim_olla"] / hwk - 1)
            row["dev_extracted_vs_truegain_pct"] = 100 * (row["extracted_olla"] / row["truegain_olla"] - 1)
            row["dev_extracted_vs_truegain_realised_snr_pct"] = 100 * (row["extracted_olla"] / row["truegain_realised_snr_olla"] - 1)
            rows.append(row)
    # true-gain and hardware-realisation predictions at all link-test setpoints (the recorded gains at other SNR: same realisation)
    extra = []
    for h in hw:
        fdn = 13.4 if h["fd"] > 10 else 5.0
        rec = next((r for r in results if r["fd_hz"] == fdn), None)
        if rec is None:
            continue
        gt = rec["_series"]["G"] / rec["_series"]["G"].mean()
        b = T.predict_goodput(gt, h["snr"], (h["burst"],), ("olla",), convention="avg", seeds=seeds)[h["burst"]]["olla"]
        ex = {"snr": h["snr"], "fd": h["fd"], "burst": h["burst"], "hardware": h["hw_kbps"], "sim_jakes_300s": h["sim_kbps"], "recorded_gain_olla": b}
        if h["gain_file"].exists():
            zz = np.load(h["gain_file"]); gg = np.abs(zz["gain"][:, 0]) ** 2
            ex["own_gain_log_olla"] = T.predict_goodput(gg, h["snr"], (h["burst"],), ("olla",), convention="avg", seeds=seeds, seconds=len(gg) / 1000.0)[h["burst"]]["olla"]
        extra.append(ex)
    return rows, extra


def plots(results, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(len(results), 1, figsize=(10, 2.6 * len(results)), sharex=True)
    for a, r in zip(np.atleast_1d(ax), results):
        s = r["_series"]
        ts, gt, ge = s["gtrue"][NEW]; _, _, go = s["gtrue"][OLD]
        t0 = 10.0; m = (ts > t0) & (ts < t0 + 4)
        a.plot(ts[m] - t0, T.db(gt[m] / gt.mean()), "k", lw=1.2, label="true |g|^2 (emulator)")
        a.plot(ts[m] - t0, T.db(ge[m]), lw=1, label="new: power + band-limited")
        a.plot(ts[m] - t0, T.db(go[m] / go.mean()), lw=0.8, ls="--", label="old: snr_db + band-limited")
        a.set_ylim(-35, 8); a.set_ylabel("dB re mean"); a.set_title(f"{r['name']}", fontsize=9, loc="left"); a.grid(alpha=0.3)
    np.atleast_1d(ax)[0].legend(fontsize=7, ncol=3); np.atleast_1d(ax)[-1].set_xlabel("s")
    fig.tight_layout(); fig.savefig(out / "trace_vs_true.png", dpi=110); plt.close(fig)

    fig, ax = plt.subplots(1, len(results), figsize=(3.6 * len(results), 3.4), sharey=True)
    for a, r in zip(np.atleast_1d(ax), results):
        s = r["_series"]; ts, gt, ge = s["gtrue"][NEW]; _, _, go = s["gtrue"][OLD]
        for x, lab, st in ((gt / gt.mean(), "true", "k-"), (ge, "new", "-"), (go / go.mean(), "old", "--")):
            v = np.sort(T.db(x)); a.semilogy(v, np.arange(1, len(v) + 1) / len(v), st, label=lab, lw=1)
        a.set_xlim(-30, 8); a.set_ylim(1e-3, 1); a.grid(alpha=0.3, which="both"); a.set_title(r["name"], fontsize=9); a.set_xlabel("dB re mean")
    np.atleast_1d(ax)[0].set_ylabel("CDF"); np.atleast_1d(ax)[0].legend(fontsize=7)
    fig.tight_layout(); fig.savefig(out / "cdf.png", dpi=110); plt.close(fig)


def plot_goodput(rows, extra, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    lab = [f"{r['snr_setpoint_db']:g} dB\nfd {r['fd_hz']:g}\n{r['burst']} B" for r in rows]
    x = np.arange(len(rows)); w = 0.2
    fig, ax = plt.subplots(figsize=(11, 4))
    for i, (k, n) in enumerate((("hardware_closed_loop", "hardware closed loop"), ("extracted_olla", "extracted trace"), ("truegain_olla", "true emulator gain"),
                                ("link_test_sim_olla", "link_test sim (Jakes)"))):
        ax.bar(x + (i - 1.5) * w, [r[k] or 0 for r in rows], w, label=n)
    ax.set_xticks(x); ax.set_xticklabels(lab, fontsize=7); ax.set_ylabel("OLLA goodput, kbps"); ax.legend(fontsize=8); ax.grid(axis="y", alpha=0.3)
    fig.tight_layout(); fig.savefig(out / "goodput.png", dpi=110); plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rec", type=Path, default=REPO / "recordings" / "emu_v0_0014")
    ap.add_argument("--res", type=Path, default=REPO / "analysis" / "results" / "emu_v0_0014")
    ap.add_argument("--out", type=Path, default=REPO / "analysis" / "results" / "trace_validation_0014")
    ap.add_argument("--no-goodput", action="store_true")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(5)
    results = []
    for rec in sorted(a.rec.glob("emu_v0_snr*_fd*.cf32")):
        name = rec.name.replace("emu_v0_", "").replace(".cf32", "")
        if (a.res / name / "frames.csv").exists():
            print("analysing", name, flush=True)
            results.append(analyse_recording(rec, a.res, rng))
    out = {"recordings": [{k: v for k, v in r.items() if k != "_series"} for r in results]}
    if not a.no_goodput:
        rows, extra = goodput_rows(results)
        out["goodput"] = rows; out["goodput_all_setpoints"] = extra
        keys = list(rows[0])
        with open(a.out / "goodput_comparison.csv", "w", newline="") as f:
            w = csv.DictWriter(f, keys); w.writeheader(); [w.writerow({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}) for r in rows]
        with open(a.out / "goodput_all_setpoints.csv", "w", newline="") as f:
            w = csv.DictWriter(f, list(extra[0])); w.writeheader(); [w.writerow({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}) for r in extra]
        plot_goodput(rows, extra, a.out)
        dev = [abs(r["dev_extracted_vs_hw_pct"]) for r in rows if "dev_extracted_vs_hw_pct" in r]
        out["goodput_summary"] = {"median_abs_dev_extracted_vs_hw_pct": float(np.median(dev)), "max_abs_dev_extracted_vs_hw_pct": float(np.max(dev)),
                                  "median_abs_dev_extracted_vs_truegain_realised_snr_pct": float(np.median([abs(r["dev_extracted_vs_truegain_realised_snr_pct"]) for r in rows])),
                                  "max_abs_dev_extracted_vs_truegain_realised_snr_pct": float(np.max([abs(r["dev_extracted_vs_truegain_realised_snr_pct"]) for r in rows])),
                                  "median_abs_dev_truegain_vs_hw_pct": float(np.median([abs(r["dev_truegain_vs_hw_pct"]) for r in rows if "dev_truegain_vs_hw_pct" in r])),
                                  "median_abs_dev_old_method_vs_hw_pct": float(np.median([abs(r["dev_old_method_vs_hw_pct"]) for r in rows if "dev_old_method_vs_hw_pct" in r])),
                                  "acceptance_pct": 20}
    plots(results, a.out)
    (a.out / "validation.json").write_text(json.dumps(out, indent=1, default=float))
    print("results in", a.out)
    return out


if __name__ == "__main__":
    main()
