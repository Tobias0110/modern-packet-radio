# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Gap / stale-buffer test for recordings made with analysis.record (task 0054 item 9; HackRF recorder data quality).

    python3 -m analysis.recording_gaps_0054 replay FILE.cf32 [--buffer N] [--blocks 300] [--out result.json]
    python3 -m analysis.recording_gaps_0054 bursts analysis/results/<run>/bursts.csv [--out result.json]

`replay`: the HackRF driver (libhackrf, 15 transfer buffers of 131072 samples at the device rate) hands out STALE buffers when the reader is too
slow: a buffer of 15 buffers earlier appears again, verbatim, in place of the new data, and no overflow is reported. In a recording that
shows as blocks that correlate (rho > 0.9 after DC removal) with the block exactly k * buffer samples earlier (k = 15, 30, ...); independent
noise gives rho of about 0.03. Works on any cf32 file; the buffer length in file samples is 131072 / decimation (HackRF, from the
sidecar sounder:decimation) or 131072 (RTL-SDR, no decimation). The share of blocks with a match is the share of stale (replaced) data.

`bursts`: checks on the bursts.csv of analysis.rx_v1 / analysis.field_check: seq numbers that appear at several times or run backwards (a
faithful recording is monotonic), header OK but payload failed at a high header SINR, payload pilot SINR far below the header SINR, and the
spacing of consecutive bursts against the per-mode median (a clean recording scatters by +-0.005 ms)."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

BUF = 131072          # samples per libhackrf / SoapyRTLSDR transfer buffer at the device rate


def buffer_len(path, override=None):
    """Buffer length in samples of the file (float: 131072 / decimation for the HackRF)."""
    if override:
        return float(override)
    meta = Path(path).with_suffix(".sigmf-meta")
    dec = 1
    if meta.exists():
        dec = json.loads(meta.read_text())["global"].get("sounder:decimation", 1) or 1
    return BUF / dec


def _rho(x, s, a, na, b, k, n, tol):
    """Best normalised correlation of block a (at s) with the block k*b earlier, lags +-tol."""
    c = int(round(s - k * b))
    if c - tol < 0:
        return 0.0
    seg = np.asarray(x[c - tol:c + n + tol], np.complex128)
    seg = seg - seg.mean()
    m = len(seg)
    if m < n + 2 * tol:
        return 0.0
    cc = np.fft.ifft(np.fft.fft(seg, m + n) * np.conj(np.fft.fft(a, m + n)))[:2 * tol + 1]
    e = np.sqrt(np.convolve(np.abs(seg) ** 2, np.ones(n), "valid")[:2 * tol + 1])
    r = np.abs(cc) / np.where(e * na > 0, e * na, np.inf)
    # a replay gives ONE sharp peak; a strong steady tone (carrier, LO leak) correlates at every lag: require peak > 2 x median over the lags
    return float(r.max()) if r.max() > 2.0 * float(np.median(r)) else 0.0


def replay_scan(path, buf=None, blocks=300, n=4096, max_k=32, thr=0.9, tol=16, seed=0, dtype=np.complex64):
    """Share of randomly chosen blocks that repeat the block k buffers earlier. Returns a dict."""
    x = np.memmap(path, dtype=dtype, mode="r")
    b = buffer_len(path, buf)
    N = len(x)
    lo = int(max_k * b) + tol
    if N < lo + n + tol + 1:
        raise ValueError(f"recording too short for lags up to {max_k} buffers ({N} samples)")
    rng = np.random.default_rng(seed)
    starts = rng.integers(lo, N - n - tol, blocks)
    hist, stale = defaultdict(int), 0
    for s in starts:
        a = np.asarray(x[s:s + n], np.complex128)
        a = a - a.mean()
        na = float(np.sqrt(np.vdot(a, a).real))
        if na == 0:
            continue
        hit = [k for k in range(1, max_k + 1) if _rho(x, s, a, na, b, k, n, tol) > thr]
        for k in hit:
            hist[k] += 1
        stale += bool(hit)
    return {"file": Path(path).name, "samples": int(N), "buffer_samples": b, "blocks_tested": int(len(starts)), "block": n, "threshold_rho": thr,
            "stale_blocks": int(stale), "stale_fraction": stale / max(len(starts), 1), "matches_by_lag_buffers": dict(sorted(hist.items()))}


def _flag(v):
    return str(v).strip().lower() in ("1", "true", "1.0")


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def burst_checks(rows, high_sinr_db=25.0, dt_tol_ms=0.5):
    """Checks on the rows (dicts) of a bursts.csv. See the module docstring."""
    ok = [r for r in rows if _flag(r["hdr_ok"])]
    out = {"bursts_found": len(rows), "hdr_ok": len(ok), "pay_ok": sum(_flag(r["pay_ok"]) for r in ok)}
    ok.sort(key=lambda r: _f(r["t_s"]))
    seq = [int(float(r["seq"])) for r in ok]
    t = [_f(r["t_s"]) for r in ok]
    by = defaultdict(list)
    for s, tt in zip(seq, t):
        by[s].append(tt)
    out["seq_distinct"] = len(by)
    out["seq_repeated_at_other_times"] = sum(len(v) > 1 for v in by.values())
    out["hdr_ok_repeats"] = sum(len(v) - 1 for v in by.values())
    out["seq_backward_steps"] = sum(1 for i in range(1, len(seq)) if seq[i] < seq[i - 1])
    if by:
        out["seq_missing_in_range"] = (max(by) - min(by) + 1) - len(by) if max(by) - min(by) < 100000 else None
    hi = [r for r in ok if _f(r["sinr_hdr_db"]) > high_sinr_db]
    out["hdr_sinr_gt_%g" % high_sinr_db] = len(hi)
    out["pay_fail_at_hdr_sinr_gt_%g" % high_sinr_db] = sum(not _flag(r["pay_ok"]) for r in hi)
    drop = np.array([_f(r["sinr_hdr_db"]) - _f(r["sinr_pay_pilot_db"]) for r in ok])
    drop = drop[np.isfinite(drop)]
    out["median_sinr_hdr_db"] = float(np.nanmedian([_f(r["sinr_hdr_db"]) for r in ok])) if ok else None
    out["median_sinr_pay_pilot_db"] = float(np.nanmedian([_f(r["sinr_pay_pilot_db"]) for r in ok])) if ok else None
    out["pilot_drop_gt_15_db"] = int((drop > 15).sum())
    d = defaultdict(list)
    for i in range(1, len(ok)):
        if seq[i] == seq[i - 1] + 1 and ok[i - 1]["mode_name"] == ok[i]["mode_name"]:
            d[(ok[i - 1]["mode_name"], ok[i - 1]["rate"], ok[i - 1]["length"])].append((t[i] - t[i - 1]) * 1e3)
    n_pairs = n_dev = 0
    for v in d.values():
        v = np.array(v)
        n_pairs += len(v)
        n_dev += int((np.abs(v - np.median(v)) > dt_tol_ms).sum())
    out["consecutive_pairs"] = n_pairs
    out["pairs_spacing_off_gt_%gms" % dt_tol_ms] = n_dev
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("replay")
    a.add_argument("file")
    a.add_argument("--buffer", type=float, default=None, help="buffer length in file samples (default 131072 / decimation from the sidecar)")
    a.add_argument("--blocks", type=int, default=300)
    a.add_argument("--out", default=None)
    b = sub.add_parser("bursts")
    b.add_argument("csv")
    b.add_argument("--out", default=None)
    args = p.parse_args(argv)
    if args.cmd == "replay":
        res = replay_scan(args.file, buf=args.buffer, blocks=args.blocks)
    else:
        res = burst_checks(list(csv.DictReader(open(args.csv))))
        res["source"] = args.csv
    txt = json.dumps(res, indent=1)
    print(txt)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(txt + "\n")
    return res


if __name__ == "__main__":
    main()
