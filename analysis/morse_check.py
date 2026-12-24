# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Decode a keyed CW carrier (the beacon of sounder.tx, docs/beacon.md) from a recording; receive side only.

    python3 -m analysis.morse_check RECORDING --offset-hz 0 [--search-hz 0] [--bw-hz 1000] [--json out.json]

RECORDING: .cf32 or .cu8 with .sigmf-meta (as for analysis.field_check). The carrier is at the recording centre plus --offset-hz
(the beacon offset plus the receiver's carrier frequency offset: --search-hz N takes the strongest line within +-N Hz of it).
Method: mix to zero, average to about --bw-hz (the data bursts of the same recording are 34 kHz wide and give only about 3 % of their power in
this slice), amplitude envelope, threshold half way between the noise (median) and the strong level (99.9th percentile),
runs shorter than 20 ms and elements clearly weaker than the common level dropped; messages are groups of elements separated by more than 3 s of silence; the dit of every message
is estimated from its own elements (a gap of more than 9 dits splits it, parts of fewer than 3 elements are dropped) (adaptive: any speed from 30 to 200 cpm), then dit / dah, character gap (3 dits) and word gap
(7 dits) are read. Prints one line per message: time from the start of the recording (UTC if the metadata has it), text, dit, cpm.
"""
import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from sounder import morse
from . import field_check as FC

CHUNK_S = 8.0
MIN_RUN_S = 0.020
MESSAGE_GAP_S = 3.0
MIN_ELEMENTS = 3


def envelope(info, offset_hz, bw_hz):
    """Amplitude envelope of the carrier at offset_hz: (samples, rate). Chunked, the file is never loaded as a whole."""
    fs, n = info["fs"], info["n"]
    d = max(1, int(round(fs / bw_hz)))
    step = int(CHUNK_S * fs) // d * d
    out = []
    for lo in range(0, n - d + 1, step):
        hi = min(n, lo + step)
        x = FC.read_window(info, lo, hi)
        x = x[:len(x) // d * d]
        x = x * np.exp(-2j * np.pi * offset_hz * (np.arange(lo, lo + len(x)) / fs))
        out.append(np.abs(x.reshape(-1, d).mean(axis=1)))
    return (np.concatenate(out) if out else np.zeros(0)), fs / d


def find_line(info, centre_hz, search_hz, seconds=60.0):
    """Frequency of the strongest narrow line within +-search_hz of centre_hz in the first `seconds` (Welch, about 8 Hz bins)."""
    from scipy.signal import welch
    fs = info["fs"]
    x = FC.read_window(info, 0, min(info["n"], int(seconds * fs)))
    f, p = welch(x, fs, nperseg=int(2 ** np.ceil(np.log2(fs / 8))), return_onesided=False)
    sel = np.abs(f - centre_hz) <= search_hz
    return float(f[sel][np.argmax(p[sel])])


def runs(on):
    """[(state, start, length)] of the boolean array."""
    idx = np.flatnonzero(np.diff(on.astype(np.int8))) + 1
    b = np.r_[0, idx, len(on)]
    return [(bool(on[s]), int(s), int(e - s)) for s, e in zip(b[:-1], b[1:])]


def keying(env, rate):
    """Key-down runs [(start_s, length_s)] after thresholding and the removal of glitches shorter than MIN_RUN_S."""
    if len(env) == 0:
        return []
    noise, strong = np.median(env), np.percentile(env, 99.9)
    if strong < 2.0 * noise:
        return []
    on = env > noise + 0.5 * (strong - noise)
    for _ in range(2):  # fill short dropouts, then remove short blips
        r = runs(on)
        for st, s, n in r:
            if n / rate < MIN_RUN_S and 0 < s and s + n < len(on):
                on[s:s + n] = not st
    r = [(s, n) for st, s, n in runs(on) if st]
    amp = np.array([env[s:s + n].mean() for s, n in r])
    if len(amp):  # chance crossings of the data bursts' own energy are weaker than the carrier: keep the elements near the common level
        ref = np.percentile(amp, 75)
        r = [e for e, v in zip(r, amp) if v >= noise + 0.8 * (ref - noise)]
    return [(s / rate, n / rate) for s, n in r]


def estimate_dit(on_len, off_len):
    """Dit from the shortest cluster of the key-down times and of the gaps inside the message: the threshold crossing makes key-down
    runs shorter and gaps longer by the same amount (the keying edges), so the mean of the two is the dit."""
    c = []
    for v in (on_len, off_len):
        v = np.sort(np.asarray(v))
        if len(v):
            c.append(float(np.median(v[v < 2.0 * np.percentile(v, 20)])))
    return float(np.mean(c))


def decode_message(el):
    """el: [(start_s, length_s)] of one message -> dict with text, dit, cpm, start, end, chars (text, start time)."""
    on_len = [l for _, l in el]
    gaps = [el[i + 1][0] - el[i][0] - el[i][1] for i in range(len(el) - 1)]
    dit = estimate_dit(on_len, gaps)
    chars, cur, cstart, text = [], "", el[0][0], ""
    for i, (s, l) in enumerate(el):
        if not cur:
            cstart = s
        cur += "." if l < 2.0 * dit else "-"
        g = gaps[i] if i < len(gaps) else None
        if g is None or g >= 2.0 * dit:
            ch = morse.DECODE.get(cur, "?")
            text += ch
            chars.append((ch, round(cstart, 3)))
            cur = ""
            if g is not None and g >= 5.0 * dit:
                text += " "
    return {"text": text, "dit_ms": round(dit * 1e3, 2), "cpm": round(6.0 / dit, 1), "start_s": round(el[0][0], 3),
            "end_s": round(el[-1][0] + el[-1][1], 3), "chars": chars}


def decode(env, rate):
    el = keying(env, rate)
    msgs, cur = [], []
    for e in el:
        if cur and e[0] - (cur[-1][0] + cur[-1][1]) > MESSAGE_GAP_S:
            msgs.append(cur)
            cur = []
        cur.append(e)
    if cur:
        msgs.append(cur)
    out = []
    for m in msgs:  # inside a group a gap of more than 9 dits is no word gap: split, and drop leftovers of fewer than 3 elements
        dit = estimate_dit([l for _, l in m], [m[i + 1][0] - m[i][0] - m[i][1] for i in range(len(m) - 1)])
        parts, cur = [], [m[0]]
        for e in m[1:]:
            if e[0] - (cur[-1][0] + cur[-1][1]) > 9 * dit:
                parts.append(cur)
                cur = []
            cur.append(e)
        parts.append(cur)
        out += [decode_message(q) for q in parts if len(q) >= MIN_ELEMENTS]
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("--offset-hz", type=float, default=0.0, help="carrier offset from the recording centre, Hz (beacon offset + receiver CFO)")
    p.add_argument("--search-hz", type=float, default=0.0, help="look for the strongest line within +-N Hz of --offset-hz first")
    p.add_argument("--bw-hz", type=float, default=1000.0, help="filter width (a boxcar average to this rate); default 1000")
    p.add_argument("--json", type=Path, help="write the messages as JSON")
    a = p.parse_args(argv)
    g = FC.meta_global(a.file)["global"]
    info = FC.file_info(a.file, g, a.offset_hz)
    off = find_line(info, a.offset_hz, a.search_hz) if a.search_hz > 0 else a.offset_hz
    env, rate = envelope(info, off, a.bw_hz)
    msgs = decode(env, rate)
    t0 = FC.meta_global(a.file)["captures"][0].get("core:datetime")
    print(f"{a.file.name}: carrier at {off:+.1f} Hz, {len(env) / rate:.1f} s, {len(msgs)} message(s)")
    for m in msgs:
        utc = ""
        if t0:
            try:
                utc = (datetime.fromisoformat(t0.replace("Z", "+00:00")) + timedelta(seconds=m["start_s"])).strftime("  %H:%M:%S UTC")
            except ValueError:
                pass
        print(f"  t = {m['start_s']:8.3f} .. {m['end_s']:8.3f} s{utc}  {m['text']}   (dit {m['dit_ms']:.1f} ms = {m['cpm']:.1f} cpm)")
    if a.json:
        a.json.write_text(json.dumps({"offset_hz": off, "start_utc": t0, "messages": msgs}, indent=1))
    return msgs


if __name__ == "__main__":
    main()
