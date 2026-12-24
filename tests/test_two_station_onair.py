# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""On-air variant of analysis.two_station_loop (task 0044 item 5) with fakes only: software stations, injected input and
listen-before-talk result, owner flags in a temporary folder. Nothing here opens a radio or the relay board."""
import json
import os
import signal
import sys
import time

import pytest

from analysis import two_station_loop as TL
from analysis import two_station_onair as OA
from sounder import tx
from test_onair import BUSY, CLEAR
from test_tx_direct_path import DIRECT, MAIN
from test_two_station import make_pair

TYPED = "OE3TEC OE3TEC"


class Env:
    pass


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env()
    e.events, e.opened, e.inputs, e.prompts, e.lbt_calls = [], [], [], [], []
    local = tmp_path / "switch_config.local.json"
    local.write_text(json.dumps({tx.DIRECT_FLAG: True, OA.HACKRF_FLAG: True}))
    committed = tmp_path / "switch_config.json"
    committed.write_text(json.dumps({tx.DIRECT_FLAG: False, OA.HACKRF_FLAG: False}))
    e.local, e.log = local, tmp_path / "logs" / "onair.jsonl"
    monkeypatch.setattr(tx, "CONFIG_FILES", (committed, local))
    monkeypatch.setattr(tx, "OPERATING_TABLE", MAIN)
    monkeypatch.setattr(tx, "DIRECT_TABLE", DIRECT)
    e.lbt = CLEAR

    def lbt(a):
        e.lbt_calls.append(a.lbt_device)
        return e.lbt
    monkeypatch.setattr(tx, "run_lbt", lbt)
    e.answer = TYPED

    def fake_input(prompt=""):
        e.prompts.append(prompt)
        return e.answer
    monkeypatch.setattr("builtins.input", fake_input)

    def build_hw(a):
        e.opened.append(1)
        pair, _ = make_pair()
        for name, st in pair.st.items():
            st.mute = (lambda n=name: e.events.append(f"mute_{n}"))
            st.close = (lambda n=name: e.events.append(f"close_{n}"))
        e.pair = pair
        return pair, {"fake_hw": True}
    monkeypatch.setattr(TL, "build_hw", build_hw)
    e.base = ["--transmit", "--turnaround", "--exchanges", "2", "--directions", "a2b", "--hackrf-amp", "--out", str(tmp_path / "res"),
              "--log", str(e.log), "--callsign", "OE3TEC"]
    monkeypatch.delitem(sys.modules, "bench.switch", raising=False)
    return e


def records(e):
    return [json.loads(x) for x in e.log.read_text().splitlines()] if e.log.exists() else []


def refused(e, args, match):
    with pytest.raises(SystemExit, match=match):
        TL.main(e.base + args)
    assert e.opened == [] and e.prompts == [] and e.lbt_calls == []


def test_happy_path_logs_one_line_and_never_imports_the_switch(env):
    TL.main(env.base)
    assert sorted(env.events) == ["close_a", "close_b", "mute_a", "mute_b"]
    assert env.events.index("mute_a") < env.events.index("close_a") and env.events.index("mute_b") < env.events.index("close_b")
    r, = [x for x in records(env) if "heartbeat_utc" not in x]
    assert r["status"] == "ok" and r["callsign"] == "OE3TEC" and r["path"] == "direct" and r["same_pc"] and r["lbt"]["clear"]
    assert r["freq_hz"] == 144.925e6 and r["stations"]["a"]["power_target_dbm"] == -10.0 and r["stations"]["b"]["power_target_dbm"] == -10.0
    assert r["stations"]["b"]["amp"] is True and r["stations"]["a"]["device"] == "lime" and r["bursts_sent"] >= 2
    assert r["start_utc"] and r["stop_utc"] and r["duration_s"] >= 0 and r["session_max_s"] == 600.0
    assert env.lbt_calls == ["rtlsdr"]
    assert "bench.switch" not in sys.modules


def test_confirmation_names_both_stations_and_the_filter(env):
    TL.main(env.base)
    p = env.prompts[0]
    assert "station A: Lime" in p and "station B: HackRF" in p and "BAND-PASS FILTER" in p and "OE3TEC OE3TEC" in p


@pytest.mark.parametrize("answer", ["", "OE3TEC", "oe3tec x", "yes"])
def test_wrong_confirmation_opens_nothing(env, answer):
    env.answer = answer
    with pytest.raises(SystemExit, match="not confirmed"):
        TL.main(env.base)
    assert env.opened == [] and env.lbt_calls == []
    assert records(env)[0]["status"] == "aborted: not confirmed"


def test_case_insensitive_confirmation(env):
    env.answer = "oe3tec oe3tec"
    TL.main(env.base)
    assert env.opened == [1]


@pytest.mark.parametrize("flag", [tx.DIRECT_FLAG, OA.HACKRF_FLAG])
@pytest.mark.parametrize("content", [None, "{}", "false", '"true"', "not json"])
def test_refused_without_owner_flags(env, flag, content):
    cfg = {tx.DIRECT_FLAG: True, OA.HACKRF_FLAG: True}
    if content is None:
        cfg.pop(flag)
        env.local.write_text(json.dumps(cfg))
    elif content == "{}":
        env.local.write_text(json.dumps({k: v for k, v in cfg.items() if k != flag}))
    elif content in ("false", '"true"'):
        env.local.write_text(json.dumps(cfg | {flag: json.loads(content)}))
    else:
        env.local.write_text(content)
        refused(env, [], "_confirmed")
        return
    refused(env, [], flag)
    assert not env.log.exists()


def test_hackrf_refusal_text_names_the_filter(env):
    env.local.write_text(json.dumps({tx.DIRECT_FLAG: True}))
    refused(env, [], "without a band-pass filter")


@pytest.mark.parametrize("args", [["--power-dbm", "0.5"], ["--lime-dbm", "3"]])
def test_power_above_limit(env, args):
    refused(env, args, "at most 0 dBm")


@pytest.mark.parametrize("args", [["--hackrf-dbm", "-9.9"], ["--power-dbm", "0"]])
def test_hackrf_without_filter_at_most_minus_10_dbm(env, args):
    # owner decision 2026-10-31: the HackRF transmits without a band-pass filter, short tests only, at most -10 dBm
    refused(env, args, "at most -10 dBm")


def test_zero_dbm_is_allowed_for_the_lime(env):
    TL.main(env.base + ["--lime-dbm", "0", "--hackrf-dbm", "-10"])
    assert records(env)[0]["stations"]["a"]["power_target_dbm"] == 0.0


def test_hackrf_amp_off_cannot_reach_the_default_power(env):
    args = [x for x in env.base if x != "--hackrf-amp"]
    with pytest.raises(SystemExit, match="HackRF AMP is off"):
        TL.main(args)
    assert env.opened == []
    # ... and a level inside the AMP-off range works
    TL.main(args + ["--hackrf-dbm", "-20"])
    assert env.opened == [1]


@pytest.mark.parametrize("freq", [145.5e6, 144.0e6, 144.4e6, 144.98e6])
def test_outside_data_segment(env, freq):
    refused(env, ["--freq", str(freq)], "outside the 2 m data segment")


@pytest.mark.parametrize("bad", ["", "TOOLONGCALL", "OE 3TEC"])
def test_callsign_required(env, bad):
    args = list(env.base)
    args[args.index("--callsign") + 1] = bad
    with pytest.raises(SystemExit, match="callsign"):
        TL.main(args)
    assert env.opened == [] and env.prompts == []


def test_callsign_survives_the_header():
    assert OA.callsign_in_header("OE3TEC") and not OA.callsign_in_header("OE3TECä")


@pytest.mark.parametrize("extra", [["--conducted"], ["--fake"]])
def test_transmit_is_exclusive_with_conducted_and_fake(env, extra):
    with pytest.raises(SystemExit) as ei:
        TL.main(env.base + extra)
    assert ei.value.code == 2 and env.opened == [] and env.prompts == []


def test_session_longer_than_limit(env):
    refused(env, ["--session-max", "601"], "at most 600")
    refused(env, ["--session-max", "0"], "at most 600")


def test_lbt_seconds_range(env):
    refused(env, ["--lbt-seconds", "5"], "--lbt-seconds")


def test_busy_channel_refuses_before_opening(env):
    env.lbt = BUSY
    with pytest.raises(SystemExit, match="occupied"):
        TL.main(env.base)
    assert env.opened == []
    assert records(env)[0]["status"] == "refused: channel occupied"


def test_lbt_sensitivity_refusal(env):
    env.lbt = CLEAR | {"clear": False, "refused": "listening device too insensitive"}
    with pytest.raises(SystemExit, match="insensitive"):
        TL.main(env.base)
    assert env.opened == [] and records(env)[0]["status"].startswith("refused")


def test_lbt_cannot_be_switched_off(env):
    with pytest.raises(SystemExit) as ei:
        TL.main(env.base + ["--no-lbt"])
    assert ei.value.code == 2


def test_error_mutes_and_closes_both(env, monkeypatch):
    def boom(pair):
        raise RuntimeError("stream died")
    monkeypatch.setattr(TL, "calibrate_floors", boom)
    with pytest.raises(RuntimeError, match="stream died"):
        TL.main(env.base)
    assert sorted(env.events) == ["close_a", "close_b", "mute_a", "mute_b"]
    r = records(env)[0]
    assert r["status"] == "error: RuntimeError: stream died" and r["stop_utc"]


def test_ctrl_c_and_sigterm_mute_and_close_both(env, monkeypatch):
    def interrupt(pair):
        raise KeyboardInterrupt
    monkeypatch.setattr(TL, "calibrate_floors", interrupt)
    with pytest.raises(KeyboardInterrupt):
        TL.main(env.base)
    assert sorted(env.events) == ["close_a", "close_b", "mute_a", "mute_b"] and records(env)[0]["status"] == "interrupted"
    env.events.clear()
    env.log.unlink()
    old = signal.getsignal(signal.SIGTERM)

    def term(pair):
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(1)
    monkeypatch.setattr(TL, "calibrate_floors", term)
    with pytest.raises(KeyboardInterrupt):
        TL.main(env.base)
    assert sorted(env.events) == ["close_a", "close_b", "mute_a", "mute_b"] and records(env)[0]["status"] == "interrupted"
    assert signal.getsignal(signal.SIGTERM) == old


def test_close_failure_of_one_station_still_closes_the_other(env, monkeypatch):
    def bad_build(a):
        pair, s = make_pair()
        pair.st["a"].mute = lambda: (_ for _ in ()).throw(RuntimeError("mute failed"))
        pair.st["a"].close = lambda: env.events.append("close_a")
        pair.st["b"].mute = lambda: env.events.append("mute_b")
        pair.st["b"].close = lambda: env.events.append("close_b")
        return pair, s
    monkeypatch.setattr(TL, "build_hw", bad_build)
    with pytest.raises(RuntimeError, match="mute failed"):
        TL.main(env.base)
    assert "close_a" in env.events and "close_b" in env.events and "mute_b" in env.events


def test_session_deadline_stops_a_series(env):
    TL.main(env.base[:env.base.index("--exchanges")] + ["--exchanges", "50", "--session-max", "0.001"] + env.base[env.base.index("--directions"):])
    assert records(env)[0]["bursts_sent"] < 50


def test_heartbeat_lines(env):
    pair, _ = make_pair()
    ns = type("A", (), {})()
    ns.freq, ns.callsign, ns.session_max, ns.lime_dbm, ns.hackrf_dbm = 144.925e6, "OE3TEC", 600.0, -10.0, -10.0
    ns.smoke = ns.turnaround = ns.loop = False
    ns.log = env.log
    st = {"lime": {"gain": 50, "rms_dbfs": -13.0}, "hackrf": {"vga": 40, "amp": True, "rms_dbfs": -12.0}, "table_source": "t"}
    run = OA.OnAir(ns, st, log=env.log, input_fn=lambda p: TYPED, lbt_fn=lambda a: CLEAR, heartbeat_s=0.05)
    ns.lbt_seconds, ns.lbt_device = 45.0, "rtlsdr"
    with run:
        run.attach(pair)
        time.sleep(0.3)
    beats = [r for r in records(env) if "heartbeat_utc" in r]
    assert len(beats) >= 2 and beats[0]["callsign"] == "OE3TEC" and beats[0]["power_target_dbm"] == {"a": -10.0, "b": -10.0}
    assert records(env)[-1]["status"] == "ok" and pair.closed
