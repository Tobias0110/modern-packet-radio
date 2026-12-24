# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""HAT group 6a (task 0090 H1): the mode ladder through the cable loop J2 -> 40 dB -> J1, sent by the C++ TX build, received by the HAT's own RX,
decoded by the C++ receiver (cpp/python/modem_native.cpp via sim/iqloop/layer.py) and the Python receiver (analysis/rx_v1.py).

    python3 -m bench.hat_0090 plan                    limits, scale, RX gains, bursts and time of every condition (no board; writes plan_h1.json)
    python3 -m bench.hat_0090 build                   the stream files of every (condition, mode) (no board)
    python3 -m bench.hat_0090 run [--conditions corr,uncorr,lowest] [--modes 0-10]     the board: play, capture, fetch (cabling J2 -> 40 dB -> J1)
    python3 -m bench.hat_0090 decode [--jobs N]        both receivers on the fetched captures (PC only)
    python3 -m bench.hat_0090 summary                  the tables (PER, SINR / EVM, paired comparison, LO ratio, B.1 prediction)

TX: the C++ TX build of the PC (`LayerServer.tx_burst(output="device")`: the library's TX chain and the TX rate adapter 226.4 -> 150 kS/s, the
product's path), 250 user bytes per burst (B.1's size), BURSTS_PER_FILE bursts per file with GAP_S between them, the whole file scaled by one
factor (the same digital stream in every condition: paired) and the constant correction c(g) added to every sample (the stored 0088 FSU
correction at the lowest gain scaled to the gain, tools/sx1255_txcal.py scale_correction; docs/hardware/sx1255-tx-calibration.md).
Conditions (paired: identical bursts, only the gain and the correction differ):
    corr    the working point (3, 4) with c(g)          (the product's configuration)
    uncorr  the working point (3, 4) without correction
    lowest  the lowest gain (0, 0) with c(0)            (the alternative the owner rejected: power by the chip gain)
Board: `txcal.sh setup --tx-offset-hz 20000` (TX LO 430.000 MHz, RX LO 20 kHz below, as group 5: the TX LO line and the RX's own DC are 20 kHz
apart, so the gaps measure the TX LO line alone), then per mode `txcal.sh play --file F --starts STARTS` (linked duplex starts, each captures
the file + 60 ms; captures fetched by rsync and deleted on the board by the next play). The PC shifts every capture by the exact LO difference
(the setup's carrier words) so the signal sits at 0 Hz, then decodes. CONDUCTED ONLY; every way out runs the board `end` (TX bits, loopback bits,
TXFE1 off, TXFE2 at reset, GPIO22 low, both lines released: row 1).

Limits (written into plan_h1.json before the first burst): J1 at most -30 dBm = J2 at most +10 dBm with the 40 dB pads (T.J1_LIMIT_DBM), the
peak envelope at J2 predicted by T.predict_j2_pep_dbm (the 0089 model: full-scale tone -0.34 dBm at (0, 0), measured dac / mixer steps, LO
leakage -3.1 dBm independent of the gain, the offset c IN PHASE with the leakage (worst case, also for the corrected stream), the stream's
envelope peak like a tone); the scale is the largest that keeps every (condition, mode) at or below J2_TARGET_DBM. The board refuses again with
the PC's number. Jump rule: per condition the RX level of the bursts referred to J2 (path model of bench.hat_0089) may not rise more than 2 dB
over the first mode's reading (the expected change between modes is 0: one mean level); the RX peak target -12 dBFS (choose_rx, all paths in
phase); a capture at 0.98 FS stops the run; the Pi stops at 75 degC (board).
"""
import argparse
import hashlib
import json
import math
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from bench import hat_0089 as H
from bench import hat_group4 as G4
from bench import hat_txcal as B

T = B.T
REPO = B.REPO
sys.path.insert(0, str(REPO / "tools"))
import i2s_file as I2SF  # noqa: E402

OUT = REPO / "analysis" / "results" / "hat_txcal_0090"
FILES = REPO / "bench" / "hat_0090_files"          # stream files (gitignored; rebuilt by `build`)
CAPS = REPO / "bench" / "hat_0090_caps"            # fetched captures (gitignored; raw recordings never committed)
BOARD_CAPDIR = "hat0088/playcap"                   # txcal.sh play --starts: $WORK/hat0088/playcap
RATE = 150000
BOARD_ID = H.BOARD_ID
F_MHZ = 430.0
OFFSET_HZ = 20000
CONDITIONS = {"corr": ((3, 4), True), "uncorr": ((3, 4), False), "lowest": ((0, 0), True)}
N_MODES = 11
USER_BYTES = 250
BURSTS_PER_FILE = 50
STARTS = 4                                         # 4 x 50 = 200 bursts per (condition, mode)
LEAD_S = 0.030
GAP_S = 0.030
TAIL_S = 0.030
J2_TARGET_DBM = T.J2_LIMIT_DBM - 0.5               # 0.5 dB below the +10 dBm (J1 -30 dBm) limit
JUMP_MARGIN_DB = 2.0
CLIP_FS = 0.98
SEQ_BASE = 0x4000                                  # seq = SEQ_BASE + 256 * mode + k (k < 256): unique per (mode, burst) in a file
# time model (estimates; the first run measures them)
START_OVERHEAD_S = 0.45
BATCH_OVERHEAD_S = 15.0
FETCH_S_PER_MB = 0.12
SETUP_S = 40.0


class StopRun(B.StopRun):
    pass


# ---- the streams (pure) -----------------------------------------------------------------------------------------------------------------------------
def burst_header(mode, k):
    from sounder import frame_v1 as F
    seq = SEQ_BASE + 256 * mode + k
    return dict(type=F.TYPE_DATA, source="OE3TEC", dest=0x1234, seq=seq, sinr=255, src_ssid=0, mode=mode, rate=0), F.test_payload(seq, USER_BYTES)


def build_bursts(srv, mode, n=BURSTS_PER_FILE):
    """The C++ TX build of n bursts of one mode at 150 kS/s (unscaled: the build's own level, mean about -12 dBFS)."""
    out = []
    for k in range(n):
        h, user = burst_header(mode, k)
        iq, _, _ = srv.tx_burst(h, user, output="device")
        out.append({"seq": h["seq"], "iq": iq.astype(np.complex128), "user_sha": hashlib.sha1(user).hexdigest()[:12]})
    return out


def layout(bursts, rate=RATE):
    """Sample positions: LEAD, burst, GAP, burst, ..., TAIL."""
    pos, at = [], int(round(LEAD_S * rate))
    for b in bursts:
        pos.append((at, at + len(b["iq"])))
        at += len(b["iq"]) + int(round(GAP_S * rate))
    n = at - int(round(GAP_S * rate)) + int(round(TAIL_S * rate))
    return pos, n


def env_peak(bursts):
    return max(float(np.max(np.abs(b["iq"]))) for b in bursts)


def comp_peak(bursts):
    return max(float(np.max(np.abs(np.r_[b["iq"].real, b["iq"].imag]))) for b in bursts)


def correction(cond, c0):
    gain, corr = CONDITIONS[cond]
    return H.c_at(c0, gain) if corr else 0j


def prediction(cond, c0, env_fs):
    """Peak envelope at J2 (dBm) of a stream of envelope peak env_fs (FS) in a condition: T.predict_j2_pep_dbm, c in phase with the leakage."""
    gain, _ = CONDITIONS[cond]
    return T.predict_j2_pep_dbm(gain[0], gain[1], correction(cond, c0), 20 * math.log10(env_fs), 1)


def choose_scale(c0, env_build, comp_build, conds=tuple(CONDITIONS), target=J2_TARGET_DBM):
    """The largest scale s (<= 1) of the TX build's output such that every condition's predicted J2 peak is <= target and every component of
    s x + c stays <= CLIP_FS. Bisection on s (the prediction rises with s)."""
    def ok(s):
        for cd in conds:
            c = correction(cd, c0)
            if prediction(cd, c0, s * env_build) > target:
                return False
            if s * comp_build + max(abs(c.real), abs(c.imag)) > CLIP_FS:
                return False
        return True
    lo, hi = 0.0, 1.0
    if ok(hi):
        return hi
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if ok(mid) else (lo, mid)
    return lo


def make_file(bursts, scale, c):
    pos, n = layout(bursts)
    x = np.zeros(n, complex)
    for (a, b), br in zip(pos, bursts):
        x[a:b] = scale * br["iq"]
    x = x + c
    pk = float(np.max(np.abs(np.r_[x.real, x.imag])))
    if pk > CLIP_FS + 1e-9:
        raise StopRun("stream peak %.4f FS above %.2f FS" % (pk, CLIP_FS))
    if n / RATE > 10.0:
        raise StopRun("file %.2f s above the 10 s of a play burst" % (n / RATE))
    return x, pos


def mean_dbfs(bursts, scale):
    p = np.mean(np.concatenate([np.abs(b["iq"]) ** 2 for b in bursts]))
    return 10 * math.log10(p * scale * scale)


def rx_choice(cond, c0, env_fs, mean_fs_dbfs):
    gain, _ = CONDITIONS[cond]
    lines = [H.lo_j2_dbm(gain, correction(cond, c0)), H.tone_j2_dbm(gain, 20 * math.log10(env_fs))]
    r = H.choose_rx(lines, False, capture_s=1.0)
    r["burst_mean_rx_dbfs"] = H.tone_j2_dbm(gain, mean_fs_dbfs) + H.path_db("cable", *r["rx"])
    return r


def file_seconds(bursts):
    return layout(bursts)[1] / RATE


def time_estimate(secs_per_file, starts=STARTS):
    """Seconds for one (condition, mode): sync up, the starts (one hat_pa child per batch), the fetch."""
    mb = secs_per_file * RATE * 8 / 1e6
    batch = max_batch(secs_per_file)
    nb = math.ceil(starts / batch)
    return mb * FETCH_S_PER_MB + starts * (secs_per_file + START_OVERHEAD_S) + nb * BATCH_OVERHEAD_S + starts * mb * FETCH_S_PER_MB


def max_batch(secs):
    """txcal.sh _burst --starts: n * (s + 0.6) <= 60 and n <= 40."""
    return max(1, min(40, int(60 // (secs + 0.6))))


# ---- the capture analysis (pure) -------------------------------------------------------------------------------------------------------------------
def shift(x, f_cyc):
    n = np.arange(len(x))
    return x * np.exp(-2j * np.pi * f_cyc * n)


def template(man, x_file):
    """The transmitted signal of a file without the constant correction (what the chip's output carries besides its LO line)."""
    return x_file - complex(*man["c"])


def align(xs, t, max_lag=None):
    """Fractional delay and complex gain of the template t in the shifted capture xs: FFT cross-correlation, the integer peak, a parabolic
    fractional part, the template delayed by the FFT phase ramp, least-squares gain. Returns (delay_samples, gain, t_aligned of len(xs))."""
    n = 1 << int(math.ceil(math.log2(len(xs) + len(t))))
    X, Tt = np.fft.fft(xs, n), np.fft.fft(t, n)
    r = np.fft.ifft(X * np.conj(Tt))
    lim = max_lag or len(xs)
    k = int(np.argmax(np.abs(r[:lim])))
    a, b, c = (abs(r[(k - 1) % n]), abs(r[k]), abs(r[(k + 1) % n]))
    frac = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    d = k + frac
    f = np.fft.fftfreq(n)
    ta = np.fft.ifft(Tt * np.exp(-2j * np.pi * f * d))[:len(xs)]
    g = complex(np.vdot(ta, xs) / max(np.vdot(ta, ta).real, 1e-30))
    return d, g, ta


FIR_TAPS = 21


def fir_fit(ta, y, bm, taps=FIR_TAPS):
    """Least-squares FIR (taps centred on the aligned template) from the sent stream to the capture over the burst samples: the linear chain
    (TX / RX filters, the decimator droop, the on-board echo, the gain) taken out, so that the remainder is noise and non-linear error."""
    h = taps // 2
    idx = np.flatnonzero(bm)
    idx = idx[(idx >= h) & (idx < len(ta) - h)][::3]
    A = np.stack([ta[idx - k + h] for k in range(taps)], axis=1)
    w, *_ = np.linalg.lstsq(A, y[idx], rcond=None)
    out = np.zeros(len(ta), complex)
    for k in range(taps):
        out += w[k] * np.roll(ta, k - h)
    return out


def masks(man, d, n_cap, guard_s=0.003, rate=RATE):
    """Burst and gap masks of the capture from the manifest positions shifted by the measured delay (guard at every edge)."""
    g = int(guard_s * rate)
    bm = np.zeros(n_cap, bool)
    gm = np.zeros(n_cap, bool)
    k = int(round(d))
    ends = []
    for b in man["bursts"]:
        s0, s1 = b["start"] + k, b["end"] + k
        bm[max(0, s0 + g):max(0, min(n_cap, s1 - g))] = True
        ends.append((s0, s1))
    for (a0, a1), (b0, b1) in zip(ends[:-1], ends[1:]):
        gm[max(0, a1 + g):max(0, min(n_cap, b0 - g))] = True
    return bm, gm


def line_metrics(xs, man, x_file):
    """On the shifted capture (signal at 0 Hz; the caller removes the RX's own DC, the capture mean, before the shift: the TX LO line rotates
    at the LO difference in the raw capture and averages out): the delay and gain against the transmitted file, the mean power of the bursts, the TX LO line
    (the DC phasor in the gaps), the noise in the gaps, and the total error of the bursts after removing the gain, the LO line and nothing else:
    'evm_db' = residual power over signal power (noise + distortion + the on-board echo + the RX chain), a receiver-independent EVM."""
    t = template(man, x_file)
    d, g, ta = align(xs, t)
    bm, gm = masks(man, d, len(xs))
    if bm.sum() < 1000 or gm.sum() < 1000:
        return {"error": "too few burst or gap samples (%d / %d)" % (bm.sum(), gm.sum())}
    lo = complex(np.mean(xs[gm]))
    sig_c = fir_fit(ta, xs - lo, bm)
    sig = float(np.mean(np.abs(sig_c[bm]) ** 2))
    err = float(np.mean(np.abs(xs[bm] - sig_c[bm] - lo) ** 2))
    noise = float(np.mean(np.abs(xs[gm] - lo) ** 2))
    tot = float(np.mean(np.abs(xs[bm]) ** 2))
    dbv = lambda v: 10 * math.log10(max(v, 1e-30))  # noqa: E731
    return {"delay_samples": d, "gain_db": 20 * math.log10(max(abs(g), 1e-15)), "gain_deg": math.degrees(np.angle(g)),
            "burst_mean_dbfs": dbv(tot), "signal_dbfs": dbv(sig), "lo_dbfs": 20 * math.log10(max(abs(lo), 1e-15)), "lo_phase_deg": math.degrees(np.angle(lo)),
            "lo_below_mean_db": dbv(sig) - 20 * math.log10(max(abs(lo), 1e-15)), "gap_noise_dbfs": dbv(noise), "snr_gap_db": dbv(sig) - dbv(noise),
            "evm_db": dbv(err) - dbv(sig), "evm_pct": 100 * math.sqrt(err / max(sig, 1e-30)),
            "peak_fs": float(np.max(np.abs(np.r_[xs.real, xs.imag])))}


def evm_pct(sinr_db):
    return None if sinr_db is None else 100.0 * 10 ** (-sinr_db / 20)


def decode_cpp(xs, seqs, srv):
    """The C++ receiver on the shifted capture: per expected seq, decoded (PAYLOAD_DECODED, every codeword ok, the user bytes right) and SINR."""
    from sounder import frame_v1 as F
    ev = srv.rx_feed(np.concatenate([xs, np.zeros(16384, complex)]).astype(np.complex64))
    got = {}
    for e in ev:
        if e.status == "PAYLOAD_DECODED" and all(e.cw_ok) and e.seq in seqs and e.user == F.test_payload(e.seq, USER_BYTES):
            got[e.seq] = e.sinr_pay_db
    stat = {}
    for e in ev:
        stat[e.status] = stat.get(e.status, 0) + 1
    return got, stat


def decode_py(xs, seqs):
    """The Python receiver (analysis/rx_v1.receive at 226.4 kS/s: the capture resampled 566/375, the inverse of the TX adapter's ratio)."""
    from scipy.signal import resample_poly
    from analysis import rx_v1
    from sounder import frame_v1 as F
    y = resample_poly(xs, 566, 375)
    got = {}
    for rec in rx_v1.receive(y):
        h = rec.get("header")
        seq = getattr(h, "seq", None) if h is not None else None
        if seq in seqs and rec.get("pay_ok") and bytes(rec.get("payload") or b"") == F.test_payload(seq, USER_BYTES):
            got[seq] = rec.get("sinr_pay_db")
    return got


# ---- board access --------------------------------------------------------------------------------------------------------------------------------
class BoardRunner:
    def __init__(self, a):
        self.a = a

    def setup(self, res, rx):
        subprocess.run([str(G4.RASPI / "raspi-sync-up"), "cpp-spike/build-a64/bin/i2s_duplex"], check=True, cwd=REPO)
        ok = B.board_setup(res, self.a, offset_hz=OFFSET_HZ, rx=tuple(rx))
        words = (res.get("setups") or [{}])[-1].get("words") or ""
        res["delta_words"] = int(words.split("delta")[1].split()[0]) if "delta" in words else None
        return ok

    def sync_file(self, rel):
        subprocess.run([str(G4.RASPI / "raspi-sync-up"), rel], check=True, cwd=REPO)

    def play(self, args, timeout):
        b = B.TxBurst(*args)
        try:
            rc = b.finish(timeout)
        except BaseException:
            b.stop()
            raise
        return rc, b.lines

    def fetch(self, dest):
        dest.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["rsync", "-a", "-e", "ssh -o BatchMode=yes -o ConnectTimeout=10", "raspi:/home/klaus/work/%s/" % BOARD_CAPDIR, str(dest) + "/"],
                           capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise StopRun("fetch of the captures failed: %s" % r.stderr[-400:])
        return sorted(dest.glob("cap_*.i2sf"))

    def end(self, res):
        return B.board_end(res)


def stored_c0(board_id):
    return H.stored_c0(board_id)


def manifest_path(cond, mode):
    return FILES / f"{cond}_m{mode:02d}.json"


def file_path(cond, mode):
    return FILES / f"{cond}_m{mode:02d}.i2sf"


def do_build(a, srv=None):
    from sim.iqloop import layer as S
    c0 = stored_c0(a.board_id)
    own = srv is None
    srv = srv or S.LayerServer(None, RATE, 4096, 100.0)
    try:
        per_mode = {m: build_bursts(srv, m, a.bursts) for m in a.modes}
    finally:
        if own:
            srv.close()
    env_b = max(env_peak(v) for v in per_mode.values())
    comp_b = max(comp_peak(v) for v in per_mode.values())
    s = choose_scale(c0, env_b, comp_b, a.conditions)
    FILES.mkdir(parents=True, exist_ok=True)
    rows = []
    for cd in a.conditions:
        c = correction(cd, c0)
        for m, bursts in per_mode.items():
            x, pos = make_file(bursts, s, c)
            I2SF.write_frames(str(file_path(cd, m)), x, RATE, order="iq", fmt="s32msb")
            man = {"condition": cd, "mode": m, "gain": list(CONDITIONS[cd][0]), "c": [c.real, c.imag], "scale": s, "rate": RATE,
                   "bursts": [{"seq": b["seq"], "start": p[0], "end": p[1], "user_sha": b["user_sha"]} for b, p in zip(bursts, pos)],
                   "frames": len(x), "seconds": len(x) / RATE, "env_peak_fs": float(np.max(np.abs(x))),
                   "pred_j2_dbm": prediction(cd, c0, s * env_peak(bursts)), "mean_dbfs": mean_dbfs(bursts, s)}
            manifest_path(cd, m).write_text(json.dumps(man) + "\n")
            rows.append((cd, m, man["seconds"], man["pred_j2_dbm"]))
    print("scale %.4f (%.2f dB): TX build mean -12 dBFS -> %.1f dBFS; env peak %.3f FS" % (s, 20 * math.log10(s), -12 + 20 * math.log10(s), s * env_b))
    for r in rows:
        print("  %-6s mode %2d  %.2f s  J2 peak pred %+.1f dBm (J1 %+.1f)" % (r[0], r[1], r[2], r[3], r[3] - a.pads_db))
    return s


def do_plan(a, srv=None):
    from sim.iqloop import layer as S
    c0 = stored_c0(a.board_id)
    own = srv is None
    srv = srv or S.LayerServer(None, RATE, 4096, 100.0)
    try:
        per_mode = {m: build_bursts(srv, m, a.bursts) for m in a.modes}
    finally:
        if own:
            srv.close()
    env_b = max(env_peak(v) for v in per_mode.values())
    comp_b = max(comp_peak(v) for v in per_mode.values())
    s = choose_scale(c0, env_b, comp_b, a.conditions)
    plan = {"task": "0090 H1 (group 6a)", "cabling": "J2 -> %g dB pads -> J1 (as left by task 0089), fan on; no FSU, no re-cabling" % a.pads_db,
            "freq_mhz": F_MHZ, "tx_offset_hz": OFFSET_HZ, "board_id": a.board_id, "c0": [c0.real, c0.imag],
            "limits": {"j1_limit_dbm": T.J1_LIMIT_DBM, "j2_limit_dbm": T.J2_LIMIT_DBM, "j2_target_dbm": J2_TARGET_DBM, "pads_db": a.pads_db,
                       "model": "T.predict_j2_pep_dbm: FS tone -0.34 dBm at (0,0), measured dac / mixer steps, LO leakage -3.1 dBm independent of the "
                                "gain, c in phase with the leakage, the envelope peak like a tone",
                       "jump_margin_db": JUMP_MARGIN_DB, "rx_peak_target_dbfs": H.RX_PEAK_TARGET_DBFS, "temp_stop_mc": T.TEMP_STOP_MC,
                       "per_child": "at most 40 starts and 60 s of TX (txcal.sh _burst)"},
            "scale": s, "scale_db": 20 * math.log10(s), "stream_mean_dbfs": -12 + 20 * math.log10(s),
            "note_level": "the stream runs %.1f dB below the TX build's own level (mean -12 dBFS) because J1 may not exceed -30 dBm with 40 dB of pads; "
                          "the product level is checked by H2 at the FSU" % (-20 * math.log10(s)),
            "rows": [], "total_minutes": 0.0}
    tot = SETUP_S * len(a.conditions)
    for cd in a.conditions:
        gain, _ = CONDITIONS[cd]
        c = correction(cd, c0)
        for m, bursts in per_mode.items():
            secs = file_seconds(bursts)
            pred = prediction(cd, c0, s * env_peak(bursts))
            r = rx_choice(cd, c0, s * env_peak(bursts), mean_dbfs(bursts, s))
            t = time_estimate(secs, a.starts)
            tot += t
            plan["rows"].append({"condition": cd, "mode": m, "gain": list(gain), "c": [round(c.real, 5), round(c.imag, 5)], "file_s": round(secs, 2),
                                 "bursts": a.bursts * a.starts, "pred_j2_peak_dbm": round(pred, 2), "pred_j1_peak_dbm": round(pred - a.pads_db, 2),
                                 "mean_j2_dbm": round(H.tone_j2_dbm(gain, mean_dbfs(bursts, s)), 2), "rx": r["rx"],
                                 "rx_peak_dbfs": round(r["peak_dbfs"], 1), "rx_burst_mean_dbfs": round(r["burst_mean_rx_dbfs"], 1),
                                 "batch": max_batch(secs), "seconds_est": round(t, 0)})
    plan["total_minutes"] = round(tot / 60, 1)
    OUT.mkdir(parents=True, exist_ok=True)
    if not a.no_write:
        (OUT / "plan_h1.json").write_text(json.dumps(plan, indent=1) + "\n")
    print("H1 plan: scale %.3f (%.1f dB), stream mean %.1f dBFS; %d rows; about %.0f min" % (s, plan["scale_db"], plan["stream_mean_dbfs"], len(plan["rows"]),
                                                                                         plan["total_minutes"]))
    for r in plan["rows"]:
        if r["mode"] in (0, 10):
            print("  %-6s mode %2d gain %s  J2 peak %+.1f dBm  J1 peak %+.1f dBm  mean J2 %+.1f dBm  RX %s peak %.1f dBFS  %.0f s" % (
                r["condition"], r["mode"], r["gain"], r["pred_j2_peak_dbm"], r["pred_j1_peak_dbm"], r["mean_j2_dbm"], r["rx"], r["rx_peak_dbfs"], r["seconds_est"]))
    a.last_plan = plan
    return plan


CAPS_TAG = ""                                      # --caps-tag: a sub-folder of CAPS (H5 cycles, extra passes)


def capture_dir(cond, mode):
    return (CAPS / CAPS_TAG if CAPS_TAG else CAPS) / cond / f"m{mode:02d}"


def run_condition(a, cond, run, res, c0):
    man0 = json.loads(manifest_path(cond, a.modes[0]).read_text())
    gain, _ = CONDITIONS[cond]
    env_max = max(json.loads(manifest_path(cond, m).read_text())["env_peak_fs"] for m in a.modes)
    mean0 = man0["mean_dbfs"]
    rx = rx_choice(cond, c0, env_max, mean0)
    if a.rx:
        gain_ = CONDITIONS[cond][0]
        lines = [H.lo_j2_dbm(gain_, correction(cond, c0)), H.tone_j2_dbm(gain_, 20 * math.log10(env_max))]
        r2 = H.rx_prediction(lines, False, a.rx[0], a.rx[1], 1.0)
        corrected = r2["peak_dbfs"] + a.rx_offset_db
        if corrected > H.RX_PEAK_TARGET_DBFS:
            raise StopRun("--rx %s: predicted peak %.1f dBFS (model %.1f + measured offset %.1f) above %.0f dBFS" % (
                a.rx, corrected, r2["peak_dbfs"], a.rx_offset_db, H.RX_PEAK_TARGET_DBFS))
        r2["burst_mean_rx_dbfs"] = H.tone_j2_dbm(gain_, mean0) + H.path_db("cable", *a.rx)
        r2["peak_dbfs_corrected"] = corrected
        r2["rx_offset_db"] = a.rx_offset_db
        rx = r2
    entry = {"condition": cond, "gain": list(gain), "rx": rx, "modes": {}}
    res["conditions"][cond] = entry
    run.setup(entry, rx["rx"])
    if entry.get("delta_words") is None:
        raise StopRun("setup gave no carrier words (delta)")
    first = None
    for m in a.modes:
        man = json.loads(manifest_path(cond, m).read_text())
        if man["pred_j2_dbm"] > T.J2_LIMIT_DBM or man["pred_j2_dbm"] - a.pads_db > T.J1_LIMIT_DBM:
            raise StopRun("%s mode %d: predicted J2 %.1f dBm (J1 %.1f) above the limit" % (cond, m, man["pred_j2_dbm"], man["pred_j2_dbm"] - a.pads_db))
        fp = file_path(cond, m)
        rel = str(fp.relative_to(REPO)) if fp.is_relative_to(REPO) else str(fp)
        run.sync_file(rel)
        args = ["play", "--file", rel, "--dac-gain", str(gain[0]), "--mixer-gain", str(gain[1]), "--rx-lna", str(rx["rx"][0]), "--rx-pga", str(rx["rx"][1]),
                "--pred-dbm", "%.2f" % man["pred_j2_dbm"]]
        loop_s = getattr(a, "loop_seconds", None)
        if loop_s:                                     # task 0092 H.2: one continuous duplex start, the file cycled (xruns recovered inside i2s_duplex)
            args += ["--loop-seconds", str(int(loop_s))]
        else:
            args += ["--starts", str(a.starts), "--batch", str(max_batch(man["seconds"]))]
        if getattr(a, "xrun_continue", False) and not loop_s:
            args.append("--xrun-continue")
        if getattr(a, "duplex_other", False):
            args.append("--duplex-other")
        t0 = time.time()
        rc, lines = run.play(args, (int(loop_s) + 600) if loop_s else a.starts * (man["seconds"] + 3) + 300)
        me = {"board_rc": rc, "board_s": round(time.time() - t0, 1), "args": args,
              "placement": next((l.strip() for l in lines if l.startswith("Placement:")), None),
              "items": [l.strip() for l in lines if l.startswith(("PASS", "FAIL", "SUMMARY", "#batch", "#play_done", "#temp"))][-30:],
              "xrun_lines": [l.strip() for l in lines if l.startswith(("#xrun", "#start"))]}
        if loop_s:
            me["loop_lines"] = [l.strip() for l in lines if l.startswith(("#loop", "#temp_stop", "#play"))]
        entry["modes"][str(m)] = me
        if rc != 0:
            raise StopRun("%s mode %d: board play exit %s: %s" % (cond, m, rc, " | ".join(me["items"][-6:])))
        caps = run.fetch(capture_dir(cond, m))
        me["captures"] = len(caps)
        expected = a.starts
        if loop_s:                                     # the snapshots cap_sKKK.i2sf; the summary cap.json (the last line) has the xrun events
            sj = capture_dir(cond, m) / "cap.json"
            d = json.loads(sj.read_text().strip().splitlines()[-1]) if sj.exists() else {}
            me["loop"] = {k: d.get(k) for k in ("exit", "wall_s", "cycles", "mlock", "fifo_ok", "memory_mb", "xruns_capture", "xruns_playback",
                                               "xrun_events_dropped", "xrun_events", "snapshots", "temp_c")}
            snaps = d.get("snapshots") or []
            expected = sum(1 for s_ in snaps if s_.get("written"))
            gaps = {"cap_s%03d.i2sf" % s_["index"] for s_ in snaps if s_.get("xrun_inside")}
            me["xrun_snapshots"] = sorted(gaps)
            caps = [p for p in caps if p.name not in gaps]
        if len(caps) < expected - len(me.get("xrun_snapshots", [])):
            raise StopRun("%s mode %d: %d captures fetched, %d expected" % (cond, m, len(caps), a.starts))
        # the checks of every capture: clipping, the RX level referred to J2 (jump rule)
        f_cyc = H_fcyc(entry["delta_words"])
        hdr_f, w_f = I2SF.read_file(str(file_path(cond, m)))
        x_file = I2SF.to_complex(w_f, hdr_f)
        lv = []
        if getattr(a, "xrun_continue", False) and not loop_s:        # task 0091 U: a start that ended on an xrun is counted, its short capture is not analysed
            me["xrun_starts"], me["mlock"], kept = [], [], []
            for p in caps[:a.starts]:
                sj = p.with_suffix(".json")
                d = json.loads(sj.read_text()) if sj.exists() else {}
                me["mlock"].append(d.get("mlock"))
                if d.get("xruns_capture", 0) or d.get("xruns_playback", 0) or not d:
                    me["xrun_starts"].append({"capture": p.name, "xruns_capture": d.get("xruns_capture"), "xruns_playback": d.get("xruns_playback")})
                else:
                    kept.append(p)
            caps = kept
        for p in caps[:a.starts]:
            hdr, w = I2SF.read_file(str(p))
            x = I2SF.to_complex(w, hdr)
            pk = float(np.max(np.abs(np.r_[x.real, x.imag])))
            if pk >= CLIP_FS:
                raise StopRun("%s mode %d: capture %s clipped (peak %.3f FS)" % (cond, m, p.name, pk))
            lm = line_metrics(shift(x - np.mean(x), f_cyc), man, x_file)
            if "error" in lm:
                raise StopRun("%s mode %d: %s (%s)" % (cond, m, lm["error"], p.name))
            lv.append(lm["burst_mean_dbfs"])
        if not lv:
            print("  %-6s mode %2d: every start ended on an xrun" % (cond, m), flush=True)
            continue
        meas = float(np.median(lv))
        me["burst_mean_rx_dbfs"] = round(meas, 2)
        me["burst_mean_j2_dbm_est"] = round(meas - H.path_db("cable", *rx["rx"]), 2)
        if first is None:
            first = meas
        elif meas - first > JUMP_MARGIN_DB:
            raise StopRun("%s mode %d: the RX burst level rose %.1f dB over mode %d's (limit %.0f dB)" % (cond, m, meas - first, a.modes[0], JUMP_MARGIN_DB))
        print("  %-6s mode %2d: %d captures, burst mean %.1f dBFS (J2 est %+.1f dBm), board %.0f s" % (cond, m, len(caps), meas, me["burst_mean_j2_dbm_est"],
                                                                                                 me["board_s"]), flush=True)


def H_fcyc(delta_words):
    sys.path.insert(0, str(REPO / "tools" / "raspi-board" / "hat0088"))
    import g5_delay as G5
    return G5.f_cyc_of(delta_words)


def common_result(a, step):
    return {"step": step, "task": "0090 H1 (HAT group 6a)", "start": datetime.now(timezone.utc).isoformat(),
            "commit": "test" if a.fake_commit else G4.git_commit(), "cabling": "J2 -> %g dB -> J1 (as left by task 0089); no FSU; fan on" % a.pads_db,
            "freq_mhz": F_MHZ, "tx_offset_hz": OFFSET_HZ, "board_id": a.board_id,
            "limits": {"j1_limit_dbm": T.J1_LIMIT_DBM, "j2_limit_dbm": T.J2_LIMIT_DBM, "j2_target_dbm": J2_TARGET_DBM, "pads_db": a.pads_db,
                       "jump_margin_db": JUMP_MARGIN_DB, "rx_peak_target_dbfs": H.RX_PEAK_TARGET_DBFS, "temp_stop_mc": T.TEMP_STOP_MC},
            "conditions": {}}


def do_run(a, runner=None):
    if a.pads_db < H.MIN_PADS_DB:
        raise SystemExit("--pads-db %.0f below %.0f (J2 -> pads -> J1)" % (a.pads_db, H.MIN_PADS_DB))
    c0 = stored_c0(a.board_id)
    for cd in a.conditions:
        for m in a.modes:
            if not file_path(cd, m).exists():
                raise SystemExit("missing %s: run `build` first" % file_path(cd, m))
    res = common_result(a, "h1_run")
    run = runner or BoardRunner(a)
    stop = None
    try:
        for cd in a.conditions:
            run_condition(a, cd, run, res, c0)
            ok_end = run.end(res["conditions"][cd])
            if not ok_end:
                raise StopRun("board end failed after %s" % cd)
    except B.StopRun as e:
        stop = str(e)
        print("STOP:", stop, flush=True)
    except BaseException as e:
        stop = "interrupted: %r" % e
        raise
    finally:
        ok_end = run.end(res)
        res["stop"], res["end_ok"] = stop, ok_end
        for v in res["conditions"].values():
            v.pop("_synced", None)
        if a.no_write:
            a.last_result = res
        else:
            OUT.mkdir(parents=True, exist_ok=True)
            p = OUT / ("h1_run" + (f"_{a.label}" if a.label else "") + ".json")
            p.write_text(json.dumps(res, indent=1, default=str) + "\n")
            print("->", p)
    return 0 if stop is None and ok_end else 1


# ---- decoding (PC) ---------------------------------------------------------------------------------------------------------------------------------
_SRV = {}


def _decode_one(job):
    cond, mode, path, delta_words, want_py, files = job
    global FILES
    FILES = Path(files)
    from sim.iqloop import layer as S
    man = json.loads(manifest_path(cond, mode).read_text())
    seqs = {b["seq"] for b in man["bursts"]}
    hdr, w = I2SF.read_file(path)
    x = I2SF.to_complex(w, hdr)
    raw_dc = complex(np.mean(x))
    xs = shift(x, H_fcyc(delta_words))
    hf, wf = I2SF.read_file(str(file_path(cond, mode)))
    lm = line_metrics(shift(x - raw_dc, H_fcyc(delta_words)), man, I2SF.to_complex(wf, hf))   # the RX's own DC (the capture mean) removed for the metrics only
    if "s" not in _SRV:
        _SRV["s"] = S.LayerServer(None, RATE, 4096, 100.0)
    got_c, stat = decode_cpp(xs, seqs, _SRV["s"])
    got_p = decode_py(xs, seqs) if want_py else None
    return {"condition": cond, "mode": mode, "capture": Path(path).name, "n": len(seqs), "cpp_ok": len(got_c),
            "cpp_sinr": [v for v in got_c.values() if v is not None], "cpp_status": stat,
            "py_ok": None if got_p is None else len(got_p), "py_sinr": None if got_p is None else [float(v) for v in got_p.values() if v is not None],
            "lines": lm, "raw_dc_dbfs": 20 * math.log10(max(abs(raw_dc), 1e-15))}


def do_decode(a):
    from modem import parallel
    runf = OUT / ("h1_run" + (f"_{a.label}" if a.label else "") + ".json")
    res = json.loads(runf.read_text())
    jobs = []
    for cd, e in res["conditions"].items():
        for m in e["modes"]:
            for p in sorted(capture_dir(cd, int(m)).glob("cap_*.i2sf"))[:a.starts]:
                jobs.append((cd, int(m), str(p), e["delta_words"], not a.no_python, str(FILES)))
    print("decoding %d captures" % len(jobs), flush=True)
    rows = parallel.pmap(_decode_one, jobs, jobs=a.jobs)
    out = {"task": "0090 H1 decode", "run": runf.name, "rows": rows}
    (OUT / ("h1_decode" + (f"_{a.label}" if a.label else "") + ".json")).write_text(json.dumps(out, indent=1) + "\n")
    summarise(out, a)
    return 0


def summarise(dec, a):
    from modem import fec
    tab = {}
    for r in dec["rows"]:
        k = (r["condition"], r["mode"])
        t = tab.setdefault(k, {"n": 0, "cpp_ok": 0, "py_ok": 0, "py_n": 0, "cpp_sinr": [], "py_sinr": [], "lo": [], "mean": [], "snr_gap": []})
        t["n"] += r["n"]
        t["cpp_ok"] += r["cpp_ok"]
        t["cpp_sinr"] += r["cpp_sinr"]
        if r["py_ok"] is not None:
            t["py_ok"] += r["py_ok"]
            t["py_n"] += r["n"]
            t["py_sinr"] += r["py_sinr"]
        if "error" not in r["lines"]:
            t["lo"].append(r["lines"]["lo_below_mean_db"])
            t["mean"].append(r["lines"]["burst_mean_dbfs"])
            t["snr_gap"].append(r["lines"]["snr_gap_db"])
            t.setdefault("evm", []).append(r["lines"]["evm_db"])
    lines = ["| condition | mode | bursts | PER C++ | PER Python | SINR C++ median (dB) | EVM C++ (%) | SINR Python median (dB) | LO below burst mean (dB), median | SNR in the gaps (dB) | error vector against the sent stream (dB) |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    summ = []
    for (cd, m), t in sorted(tab.items(), key=lambda kv: (list(CONDITIONS).index(kv[0][0]), kv[0][1])):
        sc = float(np.median(t["cpp_sinr"])) if t["cpp_sinr"] else None
        sp = float(np.median(t["py_sinr"])) if t["py_sinr"] else None
        lo = float(np.median(t["lo"])) if t["lo"] else None
        row = {"condition": cd, "mode": m, "name": fec.MODES[m]["name"], "n": t["n"], "per_cpp": 1 - t["cpp_ok"] / t["n"],
               "per_py": None if not t["py_n"] else 1 - t["py_ok"] / t["py_n"], "sinr_cpp_db": sc, "evm_cpp_pct": evm_pct(sc), "sinr_py_db": sp,
               "lo_below_mean_db": lo, "snr_gap_db": float(np.median(t["snr_gap"])) if t["snr_gap"] else None,
               "evm_stream_db": float(np.median(t["evm"])) if t.get("evm") else None}
        summ.append(row)
        f = lambda v, p="%.1f": "-" if v is None else p % v  # noqa: E731
        lines.append("| %s | %s | %d | %s | %s | %s | %s | %s | %s | %s | %s |" % (cd, row["name"], t["n"], f(row["per_cpp"], "%.3f"), f(row["per_py"], "%.3f"),
                                                                            f(sc), f(row["evm_cpp_pct"], "%.2f"), f(sp), f(lo), f(row["snr_gap_db"]),
                                                                            f(row["evm_stream_db"])))
    text = "\n".join(lines)
    print(text)
    (OUT / ("h1_summary" + (f"_{a.label}" if a.label else "") + ".md")).write_text(text + "\n")
    (OUT / ("h1_summary" + (f"_{a.label}" if a.label else "") + ".json")).write_text(json.dumps(summ, indent=1) + "\n")
    return summ


# ---- CLI -------------------------------------------------------------------------------------------------------------------------------------------
def modes_arg(text):
    out = []
    for part in text.split(","):
        if "-" in part:
            x, y = part.split("-")
            out += list(range(int(x), int(y) + 1))
        elif part:
            out.append(int(part))
    if any(not 0 <= m < N_MODES for m in out):
        raise argparse.ArgumentTypeError("modes 0..%d" % (N_MODES - 1))
    return out


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("plan", "build", "run", "decode", "summary"))
    ap.add_argument("--conditions", default=",".join(CONDITIONS), type=lambda s: [c for c in s.split(",") if c])
    ap.add_argument("--modes", default="0-10", type=modes_arg)
    ap.add_argument("--bursts", type=int, default=BURSTS_PER_FILE)
    ap.add_argument("--starts", type=int, default=STARTS)
    ap.add_argument("--pads-db", type=float, default=40.0)
    ap.add_argument("--board-id", default=BOARD_ID)
    ap.add_argument("--freq-mhz", type=float, default=F_MHZ)
    ap.add_argument("--label", default="")
    ap.add_argument("--caps-tag", default="", help="captures under bench/hat_0090_caps/TAG/ (H5 cycles, extra passes)")
    ap.add_argument("--rx", default=None, type=lambda t: tuple(int(v) for v in t.split(",")), help="run: RX gain LNA,PGA instead of the model's choice")
    ap.add_argument("--rx-offset-db", type=float, default=0.0, help="run --rx: the measured RX peak minus the model's (from an earlier run; <= 0)")
    ap.add_argument("--xrun-continue", action="store_true", help="run: an i2s_duplex xrun is counted and logged, the run goes on (task 0091 U)")
    ap.add_argument("--loop-seconds", type=int, default=None, help="run: ONE continuous duplex start of S s per mode, the file cycled, snapshots every 240 s (task 0092 H.2)")
    ap.add_argument("--duplex-other", action="store_true", help="run: i2s_duplex started at SCHED_OTHER, its own --fifo 80 after mlockall (task 0091 U)")
    ap.add_argument("--jobs", type=int, default=None)
    ap.add_argument("--no-python", action="store_true", help="decode: the C++ receiver only")
    ap.add_argument("--no-write", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--fake-commit", action="store_true", help=argparse.SUPPRESS)
    return ap


def main(argv=None, runner=None):
    a = build_parser().parse_args(argv)
    global CAPS_TAG
    CAPS_TAG = a.caps_tag
    if a.rx_offset_db > 0:
        raise SystemExit("--rx-offset-db must be <= 0 (a measured margin, never added on top)")
    for c in a.conditions:
        if c not in CONDITIONS:
            raise SystemExit("unknown condition %s" % c)
    if a.cmd == "plan":
        do_plan(a)
        return 0
    if a.cmd == "build":
        do_build(a)
        return 0
    if a.cmd == "run":
        return do_run(a, runner)
    if a.cmd == "decode":
        return do_decode(a)
    dec = json.loads((OUT / ("h1_decode" + (f"_{a.label}" if a.label else "") + ".json")).read_text())
    summarise(dec, a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
