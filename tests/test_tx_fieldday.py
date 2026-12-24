# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0033 item 3: --alternate-rrc-window and --power-schedule of sounder.tx (fakes only, no hardware)."""
import json

import numpy as np
import pytest

from sounder import frame_v1 as V1
from sounder import tx
from test_onair import LADDER, env, env64  # noqa: F401  (fixtures)

ONE = LADDER + ["--bursts-per-mode", "1"]   # one ladder cycle = 11 bursts


def dry(tmp_path, name, extra, frames=24):
    tx.main(ONE + ["--frames", str(frames), "--out", str(tmp_path / name)] + extra)
    meta = json.loads((tmp_path / f"{name}.sigmf-meta").read_text())
    x = np.fromfile(tmp_path / f"{name}.cf32", np.complex64)
    starts = [a["core:sample_start"] for a in meta["annotations"]] + [len(x)]
    return [x[s:e] for s, e in zip(starts, starts[1:])], meta["global"]["sounder:frame_v1"], meta["global"].get("sounder:events", [])


def test_parse_schedule():
    assert tx.parse_power_schedule("-10:600,-15:600,-20:600") == [(-10, 600), (-15, 600), (-20, 600)]
    assert tx.parse_power_schedule(None) is None
    for bad in ("-10", "-10:0", "x:5", "-10:5,"):
        with pytest.raises(ValueError):
            tx.parse_power_schedule(bad)
    s = [(-10, 600), (-15, 600), (-20, 600)]
    assert [tx.power_at(s, t) for t in (0, 599.9, 600, 1199, 1200, 1800, 2400)] == [-10, -10, -15, -15, -20, -10, -15]


@pytest.mark.parametrize("extra", [["--power-schedule", "-10:60,-5:60"], ["--power-schedule", "-10:abc"],
                                   ["--power-dbm", "-15", "--power-schedule", "-10:60"]])
def test_schedule_above_limit_or_malformed_refused(extra):
    with pytest.raises(SystemExit):
        tx.parse_args(LADDER + extra)


@pytest.mark.parametrize("extra", [["--alternate-rrc-window", "6", "--rrc-window", "6"], ["--alternate-rrc-window", "0"]])
def test_alternate_needs_ladder_and_excludes_rrc_window(extra):
    with pytest.raises(SystemExit):
        tx.parse_args(LADDER + extra)
    with pytest.raises(SystemExit):
        tx.parse_args(["--frame", "v1", "--mode", "packets", "--alternate-rrc-window", "6"])


def test_step_below_level_floor_refused(tmp_path):
    with pytest.raises(SystemExit, match="dBFS"):
        tx.main(ONE + ["--power-schedule", "-10:1,-40:1", "--out", str(tmp_path / "x")])


def test_default_bit_exact_and_alternating_cycles(tmp_path):
    ref, meta0, ev0 = dry(tmp_path, "ref", ["--plain-rrc"])                 # the even cycles of the alternation are the plain RRC
    same, _, _ = dry(tmp_path, "same", ["--plain-rrc", "--power-schedule", "-10:1000"])   # one step at --power-dbm: unchanged
    alt, meta, ev = dry(tmp_path, "alt", ["--alternate-rrc-window", "6"])
    assert not ev0 and "alternate_shaping" not in meta0["ladder"]
    assert all(np.array_equal(a, b) for a, b in zip(ref, same))
    for i, (a, b) in enumerate(zip(ref, alt)):
        assert len(a) == len(b)
        assert np.array_equal(a, b) == (V1.ladder_cycle(i, 1) % 2 == 0), i
    assert meta["ladder"]["alternate_shaping"]["kaiser_beta"] == 6
    cyc = [e for e in ev if e["event"] == "ladder_cycle"]
    assert [(e["cycle"], e["shaping"], e["first_counter"], e["last_counter"]) for e in cyc] == [
        (0, "plain", 0, 10), (1, "kaiser6", 11, 21), (2, "plain", 22, 32)]


def test_kaiser_cycle_decodes(tmp_path):
    from analysis import rx_v1
    bursts, _, _ = dry(tmp_path, "alt", ["--alternate-rrc-window", "6"], frames=22)
    x = np.concatenate(bursts[11:])
    y = np.r_[np.zeros(4000, complex), x, np.zeros(4000, complex)]
    y = y + 1e-3 * (np.random.default_rng(1).standard_normal(len(y)) + 1j * np.random.default_rng(2).standard_normal(len(y)))
    got = [b for b in rx_v1.receive(y) if b["hdr_ok"]]
    assert [b["header"].seq for b in got] == list(range(11, 22)) and all(b["pay_ok"] for b in got)


def test_power_steps_scale_digitally(tmp_path):
    ref, _, _ = dry(tmp_path, "ref", [])
    stp, _, ev = dry(tmp_path, "stp", ["--power-schedule", "-10:0.1,-16:0.1"])
    steps = [e for e in ev if e["event"] == "power_step"]
    assert [e["power_target_dbm"] for e in steps[:3]] == [-10, -16, -10]
    assert steps[1]["rms_dbfs"] == pytest.approx(steps[0]["rms_dbfs"] - 6)
    g = 10 ** (-6 / 20)
    kinds = [("same" if np.array_equal(a, b) else "low" if np.allclose(b, g * a, atol=1e-7) else "?") for a, b in zip(ref, stp)]
    assert "?" not in kinds and "low" in kinds and kinds[0] == "same"


def test_onair_log_lines_and_prompt(env64, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt="": "OE3TEC")
    args = [x for x in env64.args if x != "--yes"]
    tx.main(args + ONE + ["--power-schedule", "-10:0.01,-20:0.01", "--alternate-rrc-window", "6"])
    out = capsys.readouterr().out
    assert "power schedule -10 dBm 0.01 s / -20 dBm 0.01 s (repeated)" in out and "Kaiser RRC (beta 6)" in out
    lines = [json.loads(x) for x in env64.log.read_text().splitlines()]
    steps = [x for x in lines if x.get("event") == "power_step"]
    assert steps and all("event_utc" in x and x["callsign"] == "OE3TEC" for x in steps)
    assert {x["power_target_dbm"] for x in steps} <= {-10, -20}
    cyc = [x for x in lines if x.get("event") == "ladder_cycle"]
    assert cyc[0]["cycle"] == 0 and cyc[0]["shaping"] == "plain" and cyc[0]["first_counter"] == 0
    assert lines[-1]["status"] == "ok" and lines[-1]["power_schedule"] == [[-10, 0.01], [-20, 0.01]]
    assert lines[-1]["alternate_rrc_window"] == 6 and lines[-1]["shaping"] == "alternating"
    assert env64.radio.calls["configure"][2] == 40   # TX gain of --power-dbm -10, fixed for the whole run


def test_heartbeat_shows_current_power(env64, monkeypatch):
    clock = iter(range(0, 10_000, 70))
    monkeypatch.setattr(tx.time, "monotonic", lambda: next(clock))
    tx.main(env64.args + ONE + ["--power-schedule", "-12:0.001,-20:1000"])
    beats = [json.loads(x) for x in env64.log.read_text().splitlines() if "heartbeat_utc" in x]
    assert beats and beats[-1]["power_target_dbm"] == -20
