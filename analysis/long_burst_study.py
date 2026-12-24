# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Long bursts under fast fading (task 0013): per-codeword statistics, oracle test, channel-estimate error, simulation receiver.

    python3 -m analysis.long_burst_study --fds 13.4,5 --bytes 2048,512 --bursts 400 --variants base,oracle --out DIR

Software only: frame v1 bursts (16-QAM 1/2, 28.3 ksym/s by default) through sounder.channel_emu.Emulator (flat Rayleigh, fixed seed per
chunk of bursts, channel time jumps by SKIP_S after every burst so that bursts see independent fades) and AWGN (sounder.emu_radio.FakeLoop),
decoded by analysis.rx_v1.receive. The emulator is a deterministic function of absolute time, so the TRUE complex gain at every payload symbol
is known. Per codeword:
  ok                   CRC-32 passed
  sinr_est_db          pilot-derived SINR of the receiver: mean |g_est|^2 over the codeword's symbols / noise variance estimate
  sinr_true_db         mean |c g_true|^2 / true noise power (residual against the TRUE transmitted symbols with the true gain)
  eesm_db              EESM (beta 8, 16-QAM) of the true per-symbol SNR |c g_true|^2 / true noise: what a perfectly tracked receiver sees
  nv_est, nv_true      noise variance used by the receiver / actual (equalizer-output units; true = mean |z - c g_true s|^2 over the codeword)
  gerr                 mean |g_est - c g_true|^2 over the codeword's symbols divided by the mean |c g_true|^2 (channel-estimate error)
  evm_est, evm_true    mean |z/g_est - s|^2 and mean |z/(c g_true) - s|^2 over the data symbols (both relative to |s|^2 = 1)
  t0_ms                start time of the codeword in the payload block
and per burst the gain error in time bins of the payload. c is one complex constant (equalizer scale) times a phase ramp (the residual carrier offset of the receiver's CFO estimate)
fitted on the pilots against the true gain (the receiver's own oracle variant does the same).
Variants (flags of analysis.rx_v1): base (repository receiver), oracle (rx_v1.ORACLE: true gain series), and any entry of VARIANTS.
Simulation receiver (sim/fading_coded.py: pilots smoothed over W, linear interpolation, CSI weighted LLRs) on the same received symbols:
variant `simrx` is computed from the equalizer output z of the base receiver, `simrx_true` from z with the true symbols' pilot positions
(identical, kept for clarity).
"""
import argparse
import json
import zlib
from pathlib import Path

import numpy as np

from modem import fec
from modem.parallel import WorkerPool, add_jobs_argument
from sounder import frame_v1 as F
from sounder.channel_emu import Emulator
from sounder.emu_radio import FakeLoop

from . import rx_v1

REPO = Path(__file__).resolve().parent.parent
SKIP_S = 0.4
GAP_S = 0.01
LEVEL = -20.0
BETA = {"qpsk": 2.0, "16qam": 8.0, "64qam": 40.0}
NBINS = 8
DEFAULT_FLAGS = {k: getattr(rx_v1, k) for k in dir(rx_v1) if k.isupper() and isinstance(getattr(rx_v1, k), (bool, int, float, tuple))
                 and k not in ("NT_HDR", "NT_PAY", "PAD")} | {"EQ.PHASE_UNWRAP": rx_v1.EQ.PHASE_UNWRAP, "SFO_HALF": rx_v1.SFO_HALF}
VARIANTS = {   # receiver flag sets, cumulative fixes are added by name in the study (see run_study)
    "base": {},
    "oracle": {"_oracle": True},
}


def set_flags(flags):
    """Flags of rx_v1 (plain names) and of rx_v1_eq (prefix EQ.); keys starting with _ are study options."""
    for k, v in (DEFAULT_FLAGS | {k: v for k, v in flags.items() if not k.startswith("_")}).items():
        if k.startswith("EQ."):
            setattr(rx_v1.EQ, k[3:], v)
        else:
            setattr(rx_v1, k, v)


def eesm_db(snr_lin, beta):
    x = -np.asarray(snr_lin) / beta
    m = x.max()
    return float(10 * np.log10(max(-beta * (m + np.log(np.mean(np.exp(x - m)))), 1e-9)))


def db(x):
    return float(10 * np.log10(x)) if x > 1e-30 and np.isfinite(x) else -300.0


def make_chunk(name, nbytes, rate, fd, snr34, n, seed, skip_s=SKIP_S):
    """Recording of n bursts through emulator + AWGN. Returns (y, emulator, log [(seq, record start, length)], loop)."""
    emu = Emulator(F.FS, fd, seed)
    loop = FakeLoop(LEVEL, snr34, emu, seed=seed, skip_s=skip_s)
    log = []

    def src():
        pos = int(0.03 * F.FS)
        yield None, np.zeros(pos, complex)
        for seq in range(n):
            x, _ = F.build_burst(F.Header(source="OE3TEC", seq=seq), F.test_payload(seq, nbytes), name, rate, LEVEL)
            x = np.r_[x, np.zeros(int(GAP_S * F.FS), complex)]
            log.append((seq, pos, len(x)))
            pos += len(x)
            yield seq, x
        while True:
            yield None, np.zeros(65536, complex)

    nb = len(F.build_burst(F.Header(), F.test_payload(0, nbytes), name, rate, LEVEL)[0]) + int(GAP_S * F.FS)
    dur = (int(0.03 * F.FS) + nb * n) / F.FS + 0.05
    y = loop.record(src(), dur)
    return y, emu, log


class Mapper:
    """Record sample index -> emulator channel sample index (bursts placed with channel time jumps)."""

    def __init__(self, emu, log):
        ev = [e for e in emu.events if isinstance(e[0], (int, np.integer))]
        self.r0 = np.array([l[1] for l in log], float)
        self.c0 = np.array([e[1] for e in ev], float)
        self.emu = emu

    def channel_index(self, r):
        r = np.asarray(r, float)
        i = np.clip(np.searchsorted(self.r0, r, side="right") - 1, 0, len(self.r0) - 1)
        return self.c0[i] + (r - self.r0[i])

    def gain(self, r):
        return self.emu.gains(self.channel_index(r))[:, 0]


def sim_cw_ok(ps, h, md, W):
    """CRC results of the burst when the equalizer output ps["z_raw"] is detected with the receiver of sim/fading_coded.py: the pilot
    gain estimates z / ref smoothed by a W-pilot moving average (edge padded), real and imaginary part interpolated linearly, soft
    demapping with the CSI weight |h|^2 (noise variance of the burst / |h|^2 per symbol), then the same batched Viterbi decoder."""
    mask, lay = ps["mask"], ps["layout"]
    pil = np.flatnonzero(mask)
    hest = sim_receiver(ps["z_raw"], pil, F.pilot_values(len(pil), md["bits_per_symbol"]), None, W, md, lay, mask)
    zt = ps["z_raw"] / hest
    nv = ps["nv0"] / np.abs(hest) ** 2
    data, nvd = zt[~mask], nv[~mask]
    bits, i = [], 0
    for b, ns in zip(lay["bytes"], lay["symbols"]):
        bits.append(fec.decode_blocks(data[None, i:i + ns], nvd[None, i:i + ns], 8 * b, md["id"])[0])
        i += ns
    return F.descramble(np.concatenate(bits), h.seq)[1]


def sim_receiver(zraw, pil, ref, esn0_hint, W, md, layout, mask):
    """Receiver of sim/fading_coded.py on the equalizer output zraw of one burst: pilot estimates smoothed by a W-pilot moving average
    (edge padded), linear interpolation (real and imaginary part), CSI-weighted soft demapping. Returns the per-codeword CRC-free bits
    (hard decisions of the decoder) as a list of arrays."""
    hp = zraw[pil] / ref
    if W > 1:
        pad = W // 2
        hp = np.convolve(np.pad(hp, pad, mode="edge"), np.ones(W) / W, mode="valid")[:len(pil)]
    n = np.arange(len(zraw))
    hest = np.interp(n, pil, hp.real) + 1j * np.interp(n, pil, hp.imag)
    return hest


def analyse_burst(rec, seq, nbytes, mapper, md, flags):
    """Per-codeword rows and the gain-error bins of one decoded burst."""
    ps, h = rec["pay"], rec["header"]
    sp = F.PAYLOAD_SPS[h.rate]
    n0 = F.TRAIN_LEN
    mask = ps["mask"]
    lay = ps["layout"]
    user = F.test_payload(seq, F.user_length(h.length))
    known = F.insert_pilots(F.encode_payload(user, seq, md), md["bits_per_symbol"])
    z, g = ps["z_raw"], ps["g"]
    m = len(z)
    gt = mapper.gain(ps["p0"] + sp * (n0 + np.arange(m)))
    pil = np.flatnonzero(mask)
    c, rho = rx_v1.fit_const_ramp(gt[pil], known[pil], z[pil], pil.astype(float))
    gtc = c * np.exp(1j * rho * np.arange(m)) * gt     # true gain in the receiver's equalizer scale incl. the CFO residual ramp
    res_true = z - gtc * known
    nv_true_all = np.abs(res_true) ** 2
    evm_est = np.abs(z - g * known) ** 2          # error power in equalizer units; reported relative to the mean signal power |c g_true|^2
    evm_true = np.abs(z - gtc * known) ** 2
    gerr = np.abs(g - gtc) ** 2
    pg = float(np.mean(np.abs(gtc) ** 2))
    didx = np.flatnonzero(~mask)
    rows, i = [], 0
    rate_hz = F.PAYLOAD_RATES[h.rate]
    nv_est = ps["nv0"]
    for cw, ns in enumerate(lay["symbols"]):
        d = didx[i:i + ns]
        i += ns
        lo, hi = d[0], d[-1] + 1
        seg = slice(lo, hi)
        nvt = float(np.mean(nv_true_all[seg]))
        snr_sym = np.abs(gtc[seg]) ** 2 / nvt
        rows.append({"cw": cw, "ok": bool(rec["cw_ok"][cw]), "t0_ms": 1e3 * lo / rate_hz,
                     "sinr_est_db": db(np.mean(np.abs(g[seg]) ** 2) / nv_est),
                     "sinr_true_db": db(np.mean(np.abs(gtc[seg]) ** 2) / nvt), "eesm_db": eesm_db(snr_sym, BETA[md["modulation"]]),
                     "nv_est": float(nv_est), "nv_true": nvt, "gerr": float(np.mean(gerr[seg]) / pg),
                     "evm_est": float(np.mean(evm_est[seg][~mask[seg]]) / pg), "evm_true": float(np.mean(evm_true[seg][~mask[seg]]) / pg),
                     "mean_g2": float(np.mean(np.abs(gtc[seg]) ** 2) / pg), "min_g2_db": db(float(np.min(np.abs(gtc[seg]) ** 2) / pg))})
    edges = np.linspace(0, m, NBINS + 1).astype(int)
    bins = [float(np.mean(gerr[edges[k]:edges[k + 1]]) / pg) for k in range(NBINS)]
    bins_nv = [float(np.mean(nv_true_all[edges[k]:edges[k + 1]])) for k in range(NBINS)]
    return rows, bins, bins_nv, {"eps_ppm": ps["sfo_ppm"], "half": ps["half"], "gtc": gtc, "nv_est": float(nv_est), "pg": pg, "rho_hz": float(rho * rate_hz / (2 * np.pi))}


def chunk(args):
    """One chunk of bursts for one variant. Returns dict with per-codeword rows etc."""
    name, nbytes, rate, fd, snr34, n, seed, flags, extra = args      # extra: (chunk index, dump flag)
    cid, dump = extra if extra else (0, False)
    set_flags(flags)
    md = fec.mode(name)
    y, emu, log = make_chunk(name, nbytes, rate, fd, snr34, n, seed)
    mapper = Mapper(emu, log)
    sfo = float(flags.get("_sfo_ppm", 0.0))
    if sfo:   # sample-clock offset of the receiver: y(n (1 + sfo)) by cubic Lagrange interpolation (positive: receiver clock fast)
        pos = np.arange(1, len(y) - 4) * (1 + sfo * 1e-6)
        pos = pos[(pos >= 1) & (pos <= len(y) - 4)]
        y = np.r_[0j, rx_v1.EQ.lagrange(y, pos), np.zeros(len(y) - len(pos) - 1, complex)]
    rx_v1.ORACLE = (lambda r: mapper.gain(r)) if flags.get("_oracle") else None
    try:
        got = rx_v1.receive(y)
    finally:
        rx_v1.ORACLE = None
    by = {b["header"].seq: b for b in got if b["hdr_ok"] and b["header"].seq < n}
    if flags.get("_simrx"):   # simulation receiver on the same equalizer outputs (replaces the CRC results, other columns as the base)
        for b in by.values():
            if "pay" in b:
                b["cw_ok"] = sim_cw_ok(b["pay"], b["header"], md, flags["_simrx"])
    rows, bins, bins_nv, info, info_dump = [], [], [], [], []
    inf_gt = [None]
    ncw = len(F.codeword_sizes(F.payload_length(nbytes)))
    for seq in range(n):
        b = by.get(seq)
        if b is None or "pay" not in b:
            rows.append({"seq": seq + 1000 * cid, "lost": True})
            continue
        if sfo:   # true-gain analysis needs the unresampled time base: only the CRC results
            rows += [{"cw": c, "ok": bool(o), "seq": seq + 1000 * cid, "sinr_est_db": b["sinr_pay_pilot_db"], "sinr_true_db": 0.0, "eesm_db": 0.0,
                      "nv_est": 1.0, "nv_true": 1.0, "gerr": 1.0, "evm_est": 1.0, "evm_true": 1.0, "t0_ms": 0.0}
                     for c, o in enumerate(b["cw_ok"])]
            info.append({"eps_ppm": b["pay"]["sfo_ppm"]})
            continue
        r, bn, bnv, inf = analyse_burst(b, seq, nbytes, mapper, md, flags)
        inf_gt[0] = inf.pop("gtc")
        for x in r:
            x["seq"] = seq + 1000 * cid
        if dump:
            info_dump.append({"seq": seq, "z": b["pay"]["z_raw"].astype(np.complex64), "g": b["pay"]["g"].astype(np.complex64),
                              "gt": np.asarray(inf_gt[0], np.complex64), "nv0": b["pay"]["nv0"], "mask": b["pay"]["mask"], "cw_ok": b["cw_ok"]})
        rows += r
        bins.append(bn)
        bins_nv.append(bnv)
        info.append(inf)
    return {"rows": rows, "bins": bins, "bins_nv": bins_nv, "info": info, "ncw": ncw, "n": n, "dump": info_dump}


def run(name, nbytes, rate, fd, snr34, bursts, variant, flags, pool, chunk_size=25, seed0=0, dump=False):
    jobs = []
    for k, i in enumerate(range(0, bursts, chunk_size)):
        seed = 1 + k + seed0 + zlib.crc32(f"{name}|{nbytes}|{fd}|{snr34}".encode()) % 100000   # same seeds for every variant
        jobs.append((name, nbytes, rate, fd, snr34, min(chunk_size, bursts - i), seed, flags, (k, dump)))
    res = list(pool.map(chunk, jobs))
    rows = [r for c in res for r in c["rows"]]
    return {"variant": variant, "name": name, "bytes": nbytes, "fd": fd, "snr34": snr34, "bursts": bursts, "ncw": res[0]["ncw"],
            "rows": rows, "bins": [b for c in res for b in c["bins"]], "bins_nv": [b for c in res for b in c["bins_nv"]],
            "info": [i for c in res for i in c["info"]], "dump": [d | {"seq": d["seq"] + 1000 * k} for k, c in enumerate(res) for d in c["dump"]]}


def summarize(r, sinr_bins=(-99, 14, 18, 22, 26, 30, 99)):
    rows = [x for x in r["rows"] if "cw" in x]
    lost = sum(1 for x in r["rows"] if x.get("lost"))
    out = {"variant": r["variant"], "fd": r["fd"], "bytes": r["bytes"], "snr34": r["snr34"], "bursts": r["bursts"], "headers_lost": lost,
           "codewords": len(rows), "per": 1 - float(np.mean([x["ok"] for x in rows])) if rows else None}
    ncw = r["ncw"]
    out["per_by_cw"] = [1 - float(np.mean([x["ok"] for x in rows if x["cw"] == k])) if any(x["cw"] == k for x in rows) else None
                        for k in range(ncw)]
    out["n_by_cw"] = [sum(1 for x in rows if x["cw"] == k) for k in range(ncw)]
    for key in ("sinr_est_db", "eesm_db"):
        v = np.array([x[key] for x in rows])
        ok = np.array([x["ok"] for x in rows])
        t = []
        for lo, hi in zip(sinr_bins[:-1], sinr_bins[1:]):
            s = (v >= lo) & (v < hi)
            t.append({"lo": lo, "hi": hi, "n": int(s.sum()), "per": None if not s.any() else 1 - float(ok[s].mean())})
        out["per_by_" + key] = t
    out["median_gerr_db"] = db(float(np.median([x["gerr"] for x in rows])))
    out["gerr_by_bin_db"] = [db(float(np.mean([b[k] for b in r["bins"]]))) for k in range(NBINS)] if r["bins"] else None
    out["nv_ratio_db_median"] = db(float(np.median([x["nv_est"] / x["nv_true"] for x in rows])))
    out["nv_ratio_db_mean"] = db(float(np.mean([x["nv_est"] / x["nv_true"] for x in rows])))
    out["nv_err_by_cw_db"] = [db(float(np.median([x["nv_est"] / x["nv_true"] for x in rows if x["cw"] == k]))) for k in range(ncw)]
    out["sinr_bias_db"] = float(np.median([x["sinr_est_db"] - x["sinr_true_db"] for x in rows]))
    out["evm_est_by_cw_db"] = [db(float(np.mean([x["evm_est"] for x in rows if x["cw"] == k]))) for k in range(ncw)]
    out["evm_true_by_cw_db"] = [db(float(np.mean([x["evm_true"] for x in rows if x["cw"] == k]))) for k in range(ncw)]
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--mode", default="16-QAM 1/2")
    p.add_argument("--rate", type=float, default=28300.0)
    p.add_argument("--fds", default="13.4,5")
    p.add_argument("--bytes", default="2048,512")
    p.add_argument("--snr", default="30")
    p.add_argument("--bursts", type=int, default=200)
    p.add_argument("--variants", default="base,oracle")
    add_jobs_argument(p)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    import analysis.long_burst_variants as LV  # noqa: PLC0415  (receiver flag sets of the fixes, defined once they exist)
    allv = {**VARIANTS, **LV.VARIANTS}
    results = []
    with WorkerPool(a.jobs) as pool:
        for v in a.variants.split(","):
            for fd in (float(x) for x in a.fds.split(",")):
                for nb in (int(x) for x in a.bytes.split(",")):
                    for snr in (float(x) for x in a.snr.split(",")):
                        r = run(a.mode, nb, a.rate, fd, snr, a.bursts, v, allv[v], pool)
                        s = summarize(r)
                        print(v, fd, nb, snr, "PER", f"{s['per']:.3f}", "by cw", [round(x, 3) for x in s["per_by_cw"] if x is not None],
                              "hdr lost", s["headers_lost"], flush=True)
                        results.append(r)
    tag = a.out / "study.json"
    tag.write_text(json.dumps([summarize(r) for r in results], indent=1, default=float))
    (a.out / "raw.json").write_text(json.dumps(results, default=float))
    return results


if __name__ == "__main__":
    main()
