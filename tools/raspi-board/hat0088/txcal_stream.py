#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""TX stream files of task 0088 part C (SX1255 TX LO / DC calibration): a constant (I, Q) offset added to zeros or to a tone, or a
piecewise-constant pattern of offsets (the loopback calibration of tools/sx1255_txcal.py). Runs on the board with numpy, and on the PC in the tests.
Extends tools/raspi-board/hat0084/g4_tone.py (same file format, level convention and tone sign; its make_tone is reused).

    python3 txcal_stream.py --i-dc 0.3 --q-dc -0.2 --zeros --seconds 3 --out FILE
    python3 txcal_stream.py --i-dc 0.3 --q-dc -0.2 --dbfs -20 --tone-hz 10000 --seconds 3 --out FILE
    python3 txcal_stream.py --pattern "0,0,0.12;0.1,0,0.06;0,0.1,0.09" --seconds 3 --out FILE      (I,Q,seconds per state, repeated)
    python3 txcal_stream.py --dbfs -20 --tones 4000,14000 --iq-gain-db 0.3 --iq-phase-deg -1.5 --seconds 3 --out FILE   (task 0089)
    python3 txcal_stream.py --check FILE      (task 0090: a stream built on the PC; prints one JSON line, exit 2 if it would clip or is too long)

Task 0089 (C.2 Q14 / Q16): --tones gives several tones (each at --dbfs, summed); --iq-gain-db / --iq-phase-deg apply an I/Q gain and phase
imbalance to the TONE part only (the constant offset, the DC correction, is added after it, unchanged): I' = 10^(+g/40) I,
Q' = 10^(-g/40) (Q cos(phi) + I sin(phi)), i.e. the Q branch of exp(+j w t) becomes sin(w t + phi). With g = 0 and phi = 0 the imbalance step
is skipped, so the stream is bit-identical to the one without the options (a test checks it).

Units: full scale (FS) = 1.0 per component (I and Q each, as g4_tone.py: a complex tone of peak |x| = 1 is 0 dBFS). The offset is added to
the complex samples before the I2S words (i2s_file.write_frames, s32msb, slot 0 = I, slot 1 = Q).
Refusals (ValueError, CLI exit 2): any offset component above MAX_DC_FS = 0.9; max(|I_dc|, |Q_dc|) + tone peak above CLIP_FS = 0.98 (the
per-component peak of the sum: no sample is ever clipped); a level above 0 dBFS; seconds outside (0, 10].
"""
import argparse
import sys
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parents[1]))                 # tools/ (i2s_file.py)
sys.path.insert(0, str(_HERE.parent / "hat0084"))         # g4_tone.py
import i2s_file as F  # noqa: E402
import g4_tone as G4  # noqa: E402

RATE = G4.RATE
CLIP_FS = 0.98
MAX_DC_FS = 0.9
MAX_SECONDS = 10.0


def tone_amp(dbfs):
    if dbfs is None:
        return 0.0
    if not dbfs <= 0.0:
        raise ValueError("level above 0 dBFS: %r" % dbfs)
    return 10 ** (dbfs / 20.0)


def check_levels(i_dc, q_dc, dbfs=None, n_tones=1, iq_gain_db=0.0):
    """Refuse an offset above MAX_DC_FS per component, or offset + tone peak above CLIP_FS per component. Returns the peak per component.
    n_tones tones at dbfs each add their amplitudes; an I/Q gain imbalance raises one component by 10^(|g|/40) (task 0089)."""
    for name, v in (("I", i_dc), ("Q", q_dc)):
        if not abs(v) <= MAX_DC_FS:
            raise ValueError("offset %s = %r above %.2f FS" % (name, v, MAX_DC_FS))
    peak = max(abs(i_dc), abs(q_dc)) + n_tones * tone_amp(dbfs) * 10 ** (abs(iq_gain_db) / 40.0)
    if peak > CLIP_FS:
        raise ValueError("offset + tone peak %.4f FS above %.2f FS (would clip): lower the tone level or the offset" % (peak, CLIP_FS))
    return peak


def apply_iq_imbalance(x, gain_db=0.0, phase_deg=0.0):
    """I' = 10^(+g/40) I, Q' = 10^(-g/40) (Q cos(phi) + I sin(phi)); g = phi = 0 returns x itself (bit-identical)."""
    if gain_db == 0.0 and phase_deg == 0.0:
        return x
    ph = np.radians(phase_deg)
    i = x.real * 10 ** (gain_db / 40.0)
    q = (x.imag * np.cos(ph) + x.real * np.sin(ph)) * 10 ** (-gain_db / 40.0)
    return i + 1j * q


def make_stream(i_dc, q_dc, seconds, dbfs=None, tone_hz=G4.OFFSET_HZ, rate=RATE, iq_gain_db=0.0, iq_phase_deg=0.0):
    """Complex samples: (i_dc + j q_dc) plus, if dbfs is given, the tone of g4_tone.make_tone (exp(+j 2 pi f t), above the TX LO).
    tone_hz may be a list (several tones, each at dbfs); the I/Q imbalance acts on the tones only (apply_iq_imbalance)."""
    tones = [float(tone_hz)] if np.isscalar(tone_hz) else [float(f) for f in tone_hz]
    if dbfs is not None and not tones:
        raise ValueError("a level without a tone frequency")
    check_levels(i_dc, q_dc, dbfs, len(tones) if dbfs is not None else 1, iq_gain_db)
    if not 0 < seconds <= MAX_SECONDS:
        raise ValueError("seconds must be in (0, %g]" % MAX_SECONDS)
    n = int(round(seconds * rate))
    x = np.full(n, complex(i_dc, q_dc))
    if dbfs is not None:
        t = G4.make_tone(dbfs, seconds, rate, tones[0])[:n]
        for f in tones[1:]:
            t = t + G4.make_tone(dbfs, seconds, rate, f)[:n]
        x = x + apply_iq_imbalance(t, iq_gain_db, iq_phase_deg)
    _assert_no_clip(x)
    return x


def pattern_lengths(states, rate=RATE):
    """[(i, q, seconds), ...] -> sample counts per state (each at least one sample)."""
    return [max(1, int(round(s * rate))) for _, _, s in states]


def make_pattern(states, seconds, rate=RATE):
    """A piecewise-constant offset sequence: the states [(i, q, seconds), ...] in order, repeated (cut) to `seconds`. Every state is checked."""
    if not states:
        raise ValueError("empty pattern")
    for i, q, s in states:
        check_levels(i, q)
        if not s > 0:
            raise ValueError("state length must be > 0")
    if not 0 < seconds <= MAX_SECONDS:
        raise ValueError("seconds must be in (0, %g]" % MAX_SECONDS)
    lens = pattern_lengths(states, rate)
    period = np.concatenate([np.full(n, complex(i, q)) for (i, q, _), n in zip(states, lens)])
    n = int(round(seconds * rate))
    x = np.resize(period, n)
    _assert_no_clip(x)
    return x


def _assert_no_clip(x):
    pk = float(np.max(np.abs(np.r_[x.real, x.imag]))) if len(x) else 0.0
    if pk > CLIP_FS + 1e-9:
        raise ValueError("stream peak %.4f FS above %.2f FS" % (pk, CLIP_FS))


def write_stream_file(path, x, rate=RATE):
    F.write_frames(path, x, rate, order="iq", fmt="s32msb")
    return len(x)


def check_file(path, max_seconds=MAX_SECONDS):
    """Task 0090 (`txcal.sh play`): the levels of a stream file built elsewhere (the PC's ladder bursts, the 64-QAM spectrum stream). Returns a dict
    with frames, seconds, the per-component peak (FS) and the envelope peak |x| in dBFS (the number the J2 prediction uses, like a tone's peak).
    Refused (ValueError): a per-component peak above CLIP_FS, more than max_seconds, an empty file, a rate other than RATE."""
    hdr, w = F.read_file(path)
    x = F.to_complex(w, hdr)
    rate = int(hdr.get("rate_hz", RATE))
    if rate != RATE:
        raise ValueError("rate %r, expected %d" % (rate, RATE))
    if not len(x):
        raise ValueError("empty stream")
    secs = len(x) / RATE
    if secs > max_seconds + 1e-9:
        raise ValueError("%.3f s above %g s" % (secs, max_seconds))
    comp = float(np.max(np.abs(np.r_[x.real, x.imag])))
    if comp > CLIP_FS + 1e-9:
        raise ValueError("stream peak %.4f FS above %.2f FS" % (comp, CLIP_FS))
    env = float(np.max(np.abs(x)))
    return {"frames": int(len(x)), "seconds": secs, "peak_comp_fs": comp, "env_peak_fs": env,
            "env_peak_dbfs": 20 * np.log10(max(env, 1e-12)), "mean_dbfs": float(10 * np.log10(max(np.mean(np.abs(x) ** 2), 1e-24)))}


def parse_pattern(text):
    out = []
    for part in text.split(";"):
        part = part.strip()
        if part:
            i, q, s = (float(v) for v in part.split(","))
            out.append((i, q, s))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--i-dc", type=float, default=0.0)
    ap.add_argument("--q-dc", type=float, default=0.0)
    ap.add_argument("--dbfs", type=float)
    ap.add_argument("--tone-hz", type=float, default=G4.OFFSET_HZ)
    ap.add_argument("--tones", default=None, help="several tone frequencies 'F1,F2,...' (Hz, each at --dbfs; instead of --tone-hz)")
    ap.add_argument("--iq-gain-db", type=float, default=0.0, help="I/Q gain imbalance applied to the tones (task 0089 Q14)")
    ap.add_argument("--iq-phase-deg", type=float, default=0.0, help="I/Q phase imbalance applied to the tones (task 0089 Q14)")
    ap.add_argument("--zeros", action="store_true", help="no tone (the offset alone)")
    ap.add_argument("--pattern", help="I,Q,seconds;I,Q,seconds;... repeated to --seconds (no tone)")
    ap.add_argument("--seconds", type=float, required=True)
    ap.add_argument("--rate", type=int, default=RATE)
    ap.add_argument("--out", required=True)
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "--check":
        import json
        if len(argv) != 2:
            print("usage: txcal_stream.py --check FILE", file=sys.stderr)
            return 2
        try:
            print(json.dumps(check_file(argv[1])))
        except (ValueError, OSError) as e:
            print("REFUSED: %s" % e, file=sys.stderr)
            return 2
        return 0
    a = ap.parse_args(argv)
    try:
        if a.pattern:
            if a.dbfs is not None:
                ap.error("--pattern takes no tone")
            st = parse_pattern(a.pattern)
            x = make_pattern(st, a.seconds, a.rate)
            what = "pattern of %d states" % len(st)
        else:
            if a.zeros == (a.dbfs is not None):
                ap.error("give exactly one of --dbfs and --zeros")
            tones = [float(f) for f in a.tones.split(",")] if a.tones else a.tone_hz
            x = make_stream(a.i_dc, a.q_dc, a.seconds, a.dbfs, tones, a.rate, a.iq_gain_db, a.iq_phase_deg)
            what = "offset (%+.4f, %+.4f) FS" % (a.i_dc, a.q_dc) + ("" if a.zeros else " + tone(s) %s Hz at %.1f dBFS each" % (tones, a.dbfs))
            if a.iq_gain_db or a.iq_phase_deg:
                what += ", I/Q imbalance %+.3f dB %+.3f deg" % (a.iq_gain_db, a.iq_phase_deg)
    except ValueError as e:
        print("REFUSED: %s" % e, file=sys.stderr)
        return 2
    n = write_stream_file(a.out, x, a.rate)
    print("%d frames %s, peak %.4f FS" % (n, what, float(np.max(np.abs(np.r_[x.real, x.imag])))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
