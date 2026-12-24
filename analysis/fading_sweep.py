# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""PER versus average Es/N0 under emulated Rayleigh fading on the cabled loopback (task 0011 part 2).

    python3 -m analysis.fading_sweep                                  3 modes x fd 0.5 / 5 / 13.4 Hz, hardware (Lime loopback)
    python3 -m analysis.fading_sweep --modes "QPSK 1/2" --fds 13.4 --offsets=-4:4 --bursts 400
    python3 -m analysis.fading_sweep --dry-run                        no hardware: synthetic AWGN instead of the Lime

Each point sends frame v1 test bursts (250-byte codewords, 28.3 ksym/s payload) through sounder.channel_emu.Emulator (flat
Rayleigh, fixed seed per point, optional --profile ALPINE|STRESS) into the Lime TX; the cabled loopback (sounder.emu_radio.LimeLoop,
same circuit as sounder.loopback) records them, analysis.rx_v1 decodes. Targets are the average Es/N0 of the 10 % PER point of
sim/fading_*.json (ideal receiver, simulated pilots) plus --offsets (dB, step --step).

X axis. The emulator has unit mean power, so the AVERAGE Es/N0 of a point is the Es/N0 of the same TX settings without fading.
The level model of analysis.v1_sweep.settings (+- 1 dB) is not trusted for that: every point is preceded by a reference recording of
--ref-bursts bursts at the same TX/RX settings with the emulator off, and esn0_ref_db = power mean of the equalizer payload SINR
of those bursts is the average Es/N0 (it contains the small receiver SINR loss; the comparison with the ideal simulation tolerates
that). With fd 0.5 Hz a run of a few tens of seconds holds only ~10-30 independent fades, so the realised mean of |g|^2 over the
bursts (gain_avg_db, from the emulator log) differs from 0 dB by up to 1 dB: esn0_real_db = esn0_ref_db + gain_avg_db is the x axis
used for the 10 % crossing (the nominal one is kept too). PER: per_all = 1 - payload ok / bursts sent (headers lost in a fade count
as errors, sent from the sequence numbers), per_given_header = as analysis.v1_sweep. The simulation has no header or sync loss,
so per_given_header is the closer comparison at low fd; both crossings are reported against sim t10 (expected within 1.5 dB).

Outputs in analysis/results/fading_sweep_<UTC>/: points.csv, summary.json, per_<mode>.png, gain_<mode>_fd<fd>_<target>.npz (emulated
gain log at 1 kHz with the burst times). Raw recordings are not stored.
"""
import argparse
import csv
import json
import zlib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from modem import fec
from sounder import frame_v1 as V1
from sounder.channel_emu import Emulator, write_gain_log

from . import rx_v1
from .v1_sweep_sim import crossing

REPO = Path(__file__).resolve().parent.parent
FDS = (0.5, 5.0, 13.4)
MODES = ("QPSK 1/2", "16-QAM 3/4", "64-QAM 5/6")
ESN0_AT_G0 = 15.0  # as analysis.v1_sweep (task 0007)
MAX_DBFS, MIN_DBFS = -12.0, -40.0
REF_BW = 34e3
MAX_MODEL_DB = 26.0   # level model validity (v1_sweep points reach design + 3 dB = 24 dB)


def sim_file(name):
    return REPO / "sim" / f"fading_{name.replace('/', '-').replace('-QAM', 'QAM').replace(' ', '_')}_K2000_Rs28300.json"


def sim_curve(name, fd):
    """(10 % point in average Es/N0 dB, [(Es/N0, PER)] points) of the detailed fading simulation sim/fading_*.json."""
    d = json.loads(sim_file(name).read_text())[str(fd)]
    return d["t10"], [tuple(p) for p in d["points"]]


def sim_per(name, fd, esn0):
    """Simulated PER at an average Es/N0 (log-linear interpolation of the simulated points)."""
    _, pts = sim_curve(name, fd)
    x, p = zip(*pts)
    return float(10 ** np.interp(esn0, x, np.log10(np.clip(p, 1e-3, 1))))


def settings_fading(target_esn0, rate, headroom_db=8.0, table=None):
    """(TX gain, digital level dBFS, achievable Es/N0) for an average payload Es/N0 on the loopback. Level model of
    analysis.v1_sweep.settings, but the digital RMS stays at least `headroom_db` below -12 dBFS (more analog gain instead)
    so that fading peaks (+6 dB in 2 % of the time) do not clip the DAC. The third value is below the target when the gain
    table cannot reach it."""
    if table is None:
        from bench.operating_point import load_table
        table = load_table()
    rows = sorted((r for r in table["rows"] if r["modulation"] == "qpsk"), key=lambda r: r["gain_set"])
    p0 = rows[0]["lime_dbm"]
    shift = 10 * np.log10(V1.PAYLOAD_RATES[0] / rate)
    need = target_esn0 - ESN0_AT_G0 - shift
    best = next((r for r in rows if r["lime_dbm"] - p0 >= need + headroom_db), rows[-1])
    level = float(np.clip(MAX_DBFS + need - (best["lime_dbm"] - p0), MIN_DBFS, MAX_DBFS - headroom_db))
    achieved = (best["lime_dbm"] - p0) + level - MAX_DBFS + ESN0_AT_G0 + shift
    return best["gain_set"], level, float(achieved)


def burst_seconds(name, size, rate, gap_s):
    _, info = V1.build_burst(V1.Header(), V1.test_payload(0, size), name, rate)
    return info["length"] / V1.FS + gap_s


def source(level, gap_s, name, size, rate, callsign, lead_s=0.03):
    """TX source of a point: short silence, then consecutive test bursts (tag = sequence number)."""
    yield None, np.zeros(int(lead_s * V1.FS), complex)
    yield from V1.packet_blocks_v1(level, gap_s, callsign, size, name, rate)


def pmean_db(v):
    v = np.asarray([x for x in v if np.isfinite(x)], float)
    return float(10 * np.log10(np.mean(10 ** (v / 10)))) if len(v) else float("nan")


def stats(bursts, sent_range=None):
    """Counts and SINR means of decoded bursts (receive() output)."""
    s = rx_v1.summarize(bursts)
    pay = [b for b in bursts if b["hdr_ok"] and b["pay_ok"] is not None]
    seqs = [b["header"].seq for b in bursts if b["hdr_ok"]]
    sent = (max(seqs) - min(seqs) + 1) if seqs else 0
    ok = sum(1 for b in pay if b["pay_ok"])
    return {"sent": sent, "header_ok": s["header_ok"], "payload_ok": ok,
            "header_rate": s["header_ok"] / sent if sent else None,
            "per_all": 1 - ok / sent if sent else None, "per_given_header": 1 - ok / len(pay) if pay else None,
            "sinr_pay_mean_db": pmean_db([b["sinr_pay_pilot_db"] for b in pay]),
            "sinr_hdr_mean_db": pmean_db([b["sinr_hdr_db"] for b in bursts if b["hdr_ok"]]),
            "seq_first": min(seqs) if seqs else None, "seq_last": max(seqs) if seqs else None}


def burst_gain_db(emu, lo, hi, step=0.001):
    """Mean power gain (dB) of the emulated channel over the logged bursts with sequence numbers lo .. hi (tap-summed)."""
    p = []
    for tag, n0, n in emu.events:
        if isinstance(tag, (int, np.integer)) and lo <= tag <= hi:
            t = (n0 + np.arange(0, n, max(1, int(step * emu.fs)))) / emu.fs
            p.append(np.mean(np.sum(np.abs(emu.gain_at(t)) ** 2, axis=-1)))
    return float(10 * np.log10(np.mean(p))) if p else float("nan")


def make_loop(a, tx_gain, level, emu, esn0, rate):
    if a.dry_run:
        from sounder.emu_radio import FakeLoop
        snr34 = esn0 - 10 * np.log10(REF_BW / rate)
        return FakeLoop(level, snr34, emu, seed=a.seed, skip_s=a.skip_s)
    from sounder.emu_radio import LimeLoop
    return LimeLoop(tx_gain, level, a.rx_gain, emu)


def point(name, fd, target, a, out):
    rate, size = a.rate, a.size
    gain, level, achieved = settings_fading(target, rate, a.headroom) if not a.dry_run else (0.0, -20.0, target)
    row = {"mode": name, "fd_hz": fd, "profile": a.profile or "flat", "size": size, "rate": rate, "target_esn0_db": target,
           "tx_gain": gain, "rms_dbfs": level, "model_esn0_db": achieved}
    if target > MAX_MODEL_DB:
        print(f"warning: level model (task 0007, checked up to about 25 dB) extrapolated to {target:.1f} dB; the reference recording "
              "measures the real average Es/N0", flush=True)
    if achieved < target - 0.3:
        print(f"{name} fd {fd} target {target:.1f} dB: only {achieved:.1f} dB reachable, skipped", flush=True)
        return row | {"skipped": True}
    gap = a.gap_ms / 1e3
    n_s = lambda n: n * burst_seconds(name, size, rate, gap) + 1.0   # noqa: E731
    seed = a.seed + zlib.crc32(f"{name}|{fd}|{target:.2f}".encode()) % 100000
    # reference: emulator off, same TX / RX settings -> average Es/N0 of the point
    with make_loop(a, gain, level, None, target, rate) as loop:
        ref = stats(rx_v1.receive(loop.record(source(level, gap, name, size, rate, a.callsign), n_s(a.ref_bursts))))
        ref_info = loop.info()
    emu = Emulator(V1.FS, fd, seed, a.profile, limit=0.98)
    with make_loop(a, gain, level, emu, target, rate) as loop:
        y = loop.record(source(level, gap, name, size, rate, a.callsign), n_s(a.bursts))
        info = loop.info()
    st = stats(rx_v1.receive(y))
    g_db = burst_gain_db(emu, st["seq_first"], st["seq_last"]) if st["sent"] else float("nan")
    tag = f"{name.replace(' ', '').replace('/', '')}_fd{fd:g}_{target:+.1f}"
    write_gain_log(out / f"gain_{tag}.npz", emu, target_esn0_db=target, esn0_ref_db=ref["sinr_pay_mean_db"])
    row |= {"esn0_ref_db": ref["sinr_pay_mean_db"], "ref_per": ref["per_all"], "gain_avg_db": g_db,
            "esn0_real_db": ref["sinr_pay_mean_db"] + g_db, "tx_peak": emu.peak, "tx_clipped_samples": emu.n_clipped,
            "rx_peak_dbfs": info.get("rx_peak_dbfs"), "rx_overflows": info.get("rx_overflows"), "seed": seed, **st}
    t10, _ = sim_curve(name, fd) if (rate == 28300 and name in MODES and not a.profile) else (None, None)
    row["sim_per_at_esn0_real"] = sim_per(name, fd, row["esn0_real_db"]) if t10 is not None and np.isfinite(g_db) else None
    sim = row["sim_per_at_esn0_real"]
    print(f"{name:10s} fd {fd:4g} Hz target {target:5.1f} dB: ref {ref['sinr_pay_mean_db']:5.1f} dB, gain {g_db:+.2f} dB, headers "
          f"{st['header_ok']}/{st['sent']}, PER all {st['per_all']:.3f} given hdr {st['per_given_header']:.3f}"
          f"{'' if sim is None else f' (sim {sim:.3f})'}", flush=True)
    return row


def summarize(rows):
    """10 % PER crossings (average Es/N0, dB) against the simulated ones, per mode and fd."""
    out = {}
    for key in dict.fromkeys((r["mode"], r["fd_hz"], r["profile"]) for r in rows):
        rr = [r for r in rows if (r["mode"], r["fd_hz"], r["profile"]) == key and r.get("per_all") is not None
              and np.isfinite(r.get("esn0_real_db", np.nan))]
        name, fd, prof = key
        m = {"points": len(rr)}
        if prof == "flat" and name in MODES:
            m["sim_t10_db"] = sim_curve(name, fd)[0]
        for xk, xl in (("esn0_real_db", "real"), ("esn0_ref_db", "nominal")):
            for pk in ("per_all", "per_given_header"):
                v = crossing([r[xk] for r in rr], [max(r[pk], 1e-4) for r in rr], 0.1) if len(rr) > 1 else None
                m[f"t10_{xl}_{pk}"] = v
                if v is not None and "sim_t10_db" in m:
                    m[f"delta_{xl}_{pk}_db"] = v - m["sim_t10_db"]
        out[f"{name} fd {fd:g} {prof}"] = m
    return out


def plot(rows, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from bench.plot_results import SERIES, style
    for name in dict.fromkeys(r["mode"] for r in rows):
        fig, ax = plt.subplots(figsize=(7, 4.5))
        for i, fd in enumerate(dict.fromkeys(r["fd_hz"] for r in rows if r["mode"] == name)):
            rr = sorted((r for r in rows if r["mode"] == name and r["fd_hz"] == fd and r.get("per_all") is not None
                         and np.isfinite(r.get("esn0_real_db", np.nan))), key=lambda r: r["esn0_real_db"])
            ax.semilogy([r["esn0_real_db"] for r in rr], [max(r["per_all"], 1e-3) for r in rr], color=SERIES[i % 4], lw=2, marker="o",
                        ms=4, label=f"fd {fd:g} Hz (emulated)")
            if name in MODES:
                x, p = zip(*sim_curve(name, fd)[1])
                ax.semilogy(x, np.clip(p, 1e-3, 1), color=SERIES[i % 4], lw=0.9, ls="--")
        for t in (0.1, 0.01):
            ax.axhline(t, color="#bdbdbd", lw=0.8)
        ax.set_ylim(1e-3, 1.05)
        ax.legend(frameon=False, fontsize=8)
        style(ax, f"{name}: PER under emulated Rayleigh fading (dashed: sim)", "Average Es/N0 (dB)", "Packet error rate")
        fig.tight_layout()
        fig.savefig(out / f"per_{name.replace(' ', '_').replace('/', '')}.png", dpi=130)
        plt.close(fig)


def write(rows, out):
    with open(out / "points.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m analysis.fading_sweep", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--modes", default=",".join(MODES))
    p.add_argument("--fds", default=",".join(f"{f:g}" for f in FDS))
    p.add_argument("--offsets", default="-4:4", help="target average Es/N0 relative to the simulated 10 %% point, from:to (dB)")
    p.add_argument("--step", type=float, default=2.0)
    p.add_argument("--size", type=int, default=250, help="user bytes per burst (one codeword)")
    p.add_argument("--rate", type=float, default=28300.0)
    p.add_argument("--profile", choices=["ALPINE", "STRESS"], help="multipath taps after the flat fading (no simulation reference)")
    p.add_argument("--bursts", type=int, default=300)
    p.add_argument("--ref-bursts", type=int, default=60)
    p.add_argument("--gap-ms", type=float, default=10.0)
    p.add_argument("--rx-gain", type=float, default=20.0)
    p.add_argument("--headroom", type=float, default=8.0, help="digital level below -12 dBFS (fading peaks)")
    p.add_argument("--callsign", default="OE3TEC")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--dry-run", action="store_true", help="synthetic AWGN loopback in software, no hardware")
    p.add_argument("--skip-s", type=float, default=0.0, help="dry run only: channel time jump between bursts (independent fades)")
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    lo, hi = (float(v) for v in a.offsets.split(":"))
    offs = np.arange(lo, hi + 1e-9, a.step)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = a.out or REPO / "analysis" / "results" / f"fading_sweep_{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in a.modes.split(","):
        name = fec.mode(name)["name"]
        for fd in (float(f) for f in a.fds.split(",")):
            t10 = sim_curve(name, fd)[0] if name in MODES and fd in FDS else {"QPSK": 10.0, "16-QAM": 21.0, "64-QAM": 28.0}[name.split()[0]]
            for o in offs:
                rows.append(point(name, fd, round(t10 + o, 2), a, out))
                write(rows, out)
    summary = {"dry_run": a.dry_run, "bursts_per_point": a.bursts, "ref_bursts": a.ref_bursts, "rate": a.rate, "size": a.size,
               "profile": a.profile, "results": summarize([r for r in rows if not r.get("skipped")])}
    (out / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
    if any(r.get("per_all") is not None for r in rows):
        plot([r for r in rows if not r.get("skipped")], out)
    print(json.dumps(summary["results"], indent=1, default=float))
    print("results in", out)
    return rows


if __name__ == "__main__":
    main()
