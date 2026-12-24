# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""analysis/power_trace.py (task 0047 item 3): step / noise / flutter warnings on synthetic frame v1 ladder recordings."""
import json
import functools
import itertools

import numpy as np
import pytest

from analysis import power_trace as PT
from analysis import field_check as FC
from sounder import frame_v1 as F

FS_REC, OFFSET, SECONDS = 250e3, -75e3, 60


@pytest.fixture(autouse=True)
def _remove_recordings(tmp_path):
    """The synthetic recordings are 120 MB each: remove them after every test (pytest keeps three runs of tmp_path in /tmp)."""
    yield
    for f in tmp_path.glob("*.cf32"):
        f.unlink()


@functools.lru_cache(maxsize=None)
def ladder_signal(seconds, rates=F.PAYLOAD_RATES, payload=250, gap_s=0.02, rms_dbfs=-30.0):
    """Frame v1 ladder bursts (three rates) at 226.4 kS/s, gaps 20 ms, at least `seconds` long; returns the array."""
    out, n = [], 0
    for _, x in itertools.islice(F.ladder_blocks_v1(rms_dbfs, gap_s, payload_bytes=payload, rates=rates, bursts_per_mode=2), 4000):
        out.append(x)
        n += len(x)
        if n >= seconds * F.FS:
            break
    return np.concatenate(out)[:int(seconds * F.FS)]


def recording(tmp_path, gain_db=None, noise_db=None, noise_dbfs=-60.0, seed=1, name="rec"):
    """cf32 recording at 250 kS/s: the ladder signal shifted to OFFSET, gain_db(t) per sample second, white noise (noise_db(t) dB
    extra per second). Returns the path (with .sigmf-meta without calibration)."""
    from scipy.signal import resample_poly
    sig = ladder_signal(SECONDS + 2)   # cached; read only
    sig = resample_poly(sig, 125, 113)[:int(SECONDS * FS_REC)]          # 226.4 -> 250 kS/s
    t = np.arange(len(sig)) / FS_REC
    x = sig * np.exp(2j * np.pi * OFFSET * t)
    sec = (t // 1).astype(int)
    if gain_db is not None:
        x = x * 10 ** (np.array([gain_db(s) for s in range(SECONDS)])[sec] / 20)
    nz = 10 ** (noise_dbfs / 20) / np.sqrt(2)
    scale = 10 ** (np.array([noise_db(s) if noise_db else 0.0 for s in range(SECONDS)])[sec] / 20)
    r = np.random.default_rng(seed)
    x = x + nz * scale * (r.standard_normal(len(x)) + 1j * r.standard_normal(len(x)))
    p = tmp_path / f"{name}.cf32"
    x.astype(np.complex64).tofile(p)
    p.with_suffix(".sigmf-meta").write_text(json.dumps({"global": {"core:datatype": "cf32_le", "core:sample_rate": FS_REC,
                                                                  "sounder:signal_offset_hz": OFFSET}, "captures": [{}]}))
    return p


def run(path):
    info = FC.file_info(path, FC.meta_global(path)["global"], OFFSET)
    rows, warns = [], []
    PT.trace(info, OFFSET, None, rows, warns, emit=lambda s: None)
    return rows, warns


def kinds(warns, kind):
    return [t for t, k, _ in warns if k == kind]


def test_steady_signal_no_warning(tmp_path):
    rows, warns = run(recording(tmp_path))
    assert len(rows) == SECONDS and all(r[2] is not None for r in rows)
    assert warns == []
    s = PT.summary(rows, warns, None)
    assert s["steps"] == 0 and s["burst_p95"] - s["burst_p5"] < 2.0


def test_10db_step_warns_at_the_right_second(tmp_path):
    rows, warns = run(recording(tmp_path, gain_db=lambda s: -10.0 if s >= 30 else 0.0))
    steps = kinds(warns, "STEP")
    assert len(steps) == 1 and 31 <= steps[0] <= 35       # step at t = 30 s, flagged when the last 3 seconds are on the new level
    assert "-10" in dict((k, x) for _, k, x in warns)["STEP"] or "-9" in dict((k, x) for _, k, x in warns)["STEP"]
    assert kinds(warns, "NOISE") == []


def test_3db_step_is_below_and_4db_above_the_limit(tmp_path):
    _, w2 = run(recording(tmp_path, gain_db=lambda s: -2.0 if s >= 30 else 0.0, name="a"))
    _, w5 = run(recording(tmp_path, gain_db=lambda s: -5.0 if s >= 30 else 0.0, name="b"))
    assert kinds(w2, "STEP") == [] and len(kinds(w5, "STEP")) == 1


def test_jitter_1db_silent_flutter_3db_warns_without_step_storm(tmp_path):
    rng = np.random.default_rng(5)
    jit = rng.uniform(-1, 1, SECONDS)
    _, w1 = run(recording(tmp_path, gain_db=lambda s: jit[s], name="j"))
    assert w1 == []
    # +-3 dB alternating every second (6 dB peak to peak): FLUTTER warnings, rate limited to one per 10 s, no STEP every second
    _, w3 = run(recording(tmp_path, gain_db=lambda s: 3.0 if s % 2 else -3.0, name="f"))
    assert 1 <= len(kinds(w3, "FLUTTER")) <= SECONDS // PT.FLUTTER_N
    assert kinds(w3, "STEP") == []     # settled-window rule: alternating values are not steps


def test_noise_change_3db_warns_noise_only(tmp_path):
    rows, warns = run(recording(tmp_path, noise_db=lambda s: 3.5 if s >= 30 else 0.0))
    n = kinds(warns, "NOISE")
    assert len(n) == 1 and 31 <= n[0] <= 36
    assert kinds(warns, "STEP") == []


def test_seconds_without_burst_are_skipped(tmp_path):
    p = recording(tmp_path, gain_db=lambda s: -60.0 if 20 <= s < 25 else 0.0, name="off")
    rows, warns = run(p)
    assert all(rows[s][2] is None for s in range(21, 24))
    assert kinds(warns, "STEP") == []


def test_growing_file_is_followed_like_a_live_recording(tmp_path):
    import threading
    import time
    src = recording(tmp_path, name="src")
    dst = tmp_path / "live.cf32"
    dst.write_bytes(b"")
    raw, done = src.read_bytes(), []

    def feed():
        for k in range(0, 8 * 250000 * 8, 250000 * 8 // 2):
            with open(dst, "ab") as fh:
                fh.write(raw[k:k + 250000 * 8 // 2])
            time.sleep(0.05)
        done.append(1)
    th = threading.Thread(target=feed)
    th.start()
    info = FC.file_info(dst, {"core:sample_rate": FS_REC}, OFFSET)
    rows, warns = [], []
    PT.trace(info, OFFSET, None, rows, warns, emit=lambda s: None, more=lambda k: not done, wait=lambda: time.sleep(0.02))
    th.join()
    assert len(rows) == 8 and warns == []
