# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""On-air path of sounder.tx with fakes only: fake relay board, fake radio, injected listen-before-talk result.
Nothing here touches hardware."""
import json

import numpy as np
import pytest

from bench.switch import CONFIG_FLAG, Switch
from sounder import tx
from test_switch import FakeBoard

TABLE = {"freq_hz": 144.925e6, "measured": "test", "antenna_path_loss_db": 1.5,
         "rows": [{"modulation": "qpsk", "gain": g, "rms_dbfs": -12.0, "lime_dbm": a + 1.5, "antenna_dbm": a}
                  for g, a in ((20, -30.0), (30, -20.0), (40, -10.0), (50, 0.0), (60, 8.0))]}
CLEAR = {"occupancy_power": 0.0, "occupancy_peak": 0.0, "max_power_over_floor_db": 1.2, "seconds": 45, "clear": True}
BUSY = CLEAR | {"occupancy_peak": 0.2, "max_power_over_floor_db": 25.0, "clear": False}


class Events(list):
    pass


class RecBoard(FakeBoard):
    def __init__(self, ev):
        super().__init__()
        self.ev = ev

    def write(self, data):
        if data[0] == 0x5C:
            self.ev.append(f"switch:{data[1] & 7:02x}")
        super().write(data)


class FakeRadio:
    def __init__(self, ev, fail=None):
        self.ev, self.fail, self.calls = ev, fail, {}
        ev.append("radio_open")

    def mute(self): self.ev.append("mute")
    def close(self): self.ev.append("radio_close")

    def configure(self, fs, freq, gain, antenna, bw, clock):
        self.calls["configure"] = (fs, freq, gain)
        self.ev.append("configure")

    def info(self):
        return {"antenna": "BAND1", "gain": self.calls["configure"][2], "gain_elements": {}, "bandwidth": 5e6,
                "frequency": self.calls["configure"][1], "clock_source": "internal", "lo_locked": "true",
                "calibration_mode": "stored", "calibration": "fake", "hardware_info": {"boardSerialNumber": "x"}}

    def transmit(self, blocks, duration, on_block, stop=None):
        self.ev.append("transmit")
        self.calls["duration"], self.calls["stop"] = duration, stop
        for _ in range(3):
            tag, buf = next(blocks)
            on_block(tag, np.asarray(buf, np.complex64))
        if self.fail:
            raise self.fail
        return {"samples": 3, "blocks": 3, "underflows": 0, "write_errors": 0, "interrupted": False}


@pytest.fixture
def env(tmp_path, monkeypatch):
    class E:
        pass
    e = E()
    e.ev, e.tmp = Events(), tmp_path
    e.board = RecBoard(e.ev)
    cfgf = tmp_path / "switch_config.json"
    cfgf.write_text(json.dumps({CONFIG_FLAG: True}))
    e.cfgf, e.radio, e.lbt = cfgf, FakeRadio(Events()), CLEAR
    e.radio.ev = e.ev
    e.opened = []

    def lbt(a):
        e.ev.append("lbt")
        return e.lbt

    def make_radio(a):
        e.radio = FakeRadio(e.ev, fail=getattr(e, "fail", None))
        return e.radio
    monkeypatch.setattr(tx, "OPERATING_TABLE", TABLE)
    monkeypatch.setattr(tx, "run_lbt", lbt)
    monkeypatch.setattr(tx, "make_radio", make_radio)
    monkeypatch.setattr(tx, "make_switch", lambda: Switch(serial_port=e.board, config_file=e.cfgf))
    e.log = tmp_path / "logs" / "onair.jsonl"
    e.args = ["--transmit", "--path", "antenna", "--callsign", "OE3TEC", "--yes", "--lbt", "--duration", "5",
              "--out", str(tmp_path / "tx"), "--log", str(e.log)]
    return e


def switch_writes(e):
    return [w for w in e.board.writes if w[0] == 0x5C]


def test_happy_path_order_log_and_metadata(env):
    tx.main(env.args + ["--power-dbm", "-10"])
    assert env.ev == ["lbt", "radio_open", "mute", "switch:03", "configure", "transmit", "mute", "radio_close",
                      "switch:00"]
    assert env.board.relays == 0 and not env.board.is_open
    assert [w[1] for w in switch_writes(env)] == [0x03, 0x00]
    assert env.radio.calls["configure"][2] == 40 and env.radio.calls["duration"] == 5.0
    lines = [json.loads(x) for x in env.log.read_text().splitlines()]
    assert len(lines) == 1
    r = lines[0]
    assert r["status"] == "ok" and r["callsign"] == "OE3TEC" and r["freq_hz"] == 144.925e6
    assert r["power_target_dbm"] == -10 and r["gain"] == 40 and r["rms_dbfs"] == -12.0
    assert r["lbt"]["clear"] and r["frames_sent"] > 0 and r["duration_s"] >= 0
    assert [s["path"] for s in r["switch"]] == ["antenna", "term"] and r["start_utc"] < r["stop_utc"]
    meta = json.loads((env.tmp / "tx.sigmf-meta").read_text())["global"]
    assert meta["sounder:lbt"]["clear"] and meta["sounder:switch"]["path"] == "antenna"


def test_power_maps_through_table(env):
    tx.main(env.args + ["--power-dbm", "-15"])
    g = env.radio.calls["configure"][2]
    assert g == 40  # lowest row reaching -15 dBm is -10 dBm: digital level lowered by 5 dB
    r = json.loads(env.log.read_text())
    assert r["rms_dbfs"] == -17.0


def test_occupied_channel_refuses_before_anything_moves(env):
    env.lbt = BUSY
    with pytest.raises(SystemExit, match="occupied"):
        tx.main(env.args)
    assert env.ev == ["lbt"] and not switch_writes(env) and not env.board.writes
    r = json.loads(env.log.read_text())
    assert r["status"] == "refused: channel occupied" and r["lbt"]["clear"] is False


def test_high_power_needs_flag(env):
    with pytest.raises(SystemExit, match="allow-high-power"):
        tx.main(env.args + ["--power-dbm", "3"])
    assert env.ev == [] and not env.board.writes and not env.log.exists()
    tx.main(env.args + ["--power-dbm", "3", "--allow-high-power"])
    assert env.radio.calls["configure"][2] == 60


@pytest.mark.parametrize("extra", [["--gain", "10"], ["--rms-dbfs", "-20"]])
def test_raw_gain_and_level_refused_on_air(env, extra):
    with pytest.raises(SystemExit, match="operating-point"):
        tx.main(env.args + extra)
    assert env.ev == []


def test_duration_above_max_refused(env):
    a = [x for x in env.args if x not in ("5", "--duration")]
    with pytest.raises(SystemExit, match="max-duration"):
        tx.main(a + ["--duration", "601"])
    with pytest.raises(SystemExit, match="max-duration"):
        tx.main(a + ["--duration", "20", "--max-duration", "10"])
    assert env.ev == []
    tx.main(a + ["--duration", "20", "--max-duration", "20"])
    assert env.radio.calls["duration"] == 20.0
    assert env.radio.calls["stop"]() is False  # wall-clock stop is armed too


def test_lbt_seconds_range(env):
    for s in ("10", "90"):
        with pytest.raises(SystemExit, match="lbt-seconds"):
            tx.main(env.args + ["--lbt-seconds", s])
    assert env.ev == []


def test_on_air_requires_antenna_path_and_not_conducted(env):
    a = [x for x in env.args if x != "antenna"]
    a.remove("--path")
    with pytest.raises(SystemExit, match="--path antenna"):
        tx.main(a)
    with pytest.raises(SystemExit, match="not with --conducted"):
        tx.main(env.args + ["--conducted"])
    with pytest.raises(SystemExit, match="callsign"):
        tx.main([x for x in env.args if x not in ("OE3TEC", "--callsign")])
    assert env.ev == []


def test_cw_refused_on_air(env):
    with pytest.raises(SystemExit, match="cw"):
        tx.main(env.args + ["--mode", "cw"])


def test_config_flag_false_refuses_and_stays_on_term(env):
    env.cfgf.write_text(json.dumps({CONFIG_FLAG: False}))
    with pytest.raises(Exception, match=CONFIG_FLAG):
        tx.main(env.args)
    assert env.ev == ["lbt", "radio_open", "mute", "radio_close", "switch:00"] or "switch:03" not in env.ev
    assert env.board.relays == 0 and "configure" not in env.ev and "transmit" not in env.ev
    assert "error" in json.loads(env.log.read_text())["status"]


def test_exception_during_transmit_mutes_then_returns_to_term(env):
    env.fail = RuntimeError("underrun")
    with pytest.raises(RuntimeError):
        tx.main(env.args)
    assert env.ev == ["lbt", "radio_open", "mute", "switch:03", "configure", "transmit", "mute", "radio_close",
                      "switch:00"]
    assert env.board.relays == 0
    assert "underrun" in json.loads(env.log.read_text())["status"]


def test_ctrl_c_during_transmit_returns_to_term(env):
    env.fail = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        tx.main(env.args)
    assert env.ev[-3:] == ["mute", "radio_close", "switch:00"] and env.board.relays == 0
    assert json.loads(env.log.read_text())["status"].startswith("error: KeyboardInterrupt")


def test_confirmation_prompt_states_power_and_path(env, monkeypatch, capsys):
    args = [x for x in env.args if x != "--yes"]
    monkeypatch.setattr("builtins.input", lambda prompt="": "oe3tec")
    tx.main(args + ["--power-dbm", "-20"])
    out = capsys.readouterr().out
    assert "-20 dBm at the antenna port" in out and "path antenna" in out
    monkeypatch.setattr("builtins.input", lambda prompt="": "no")
    env.ev.clear()
    with pytest.raises(SystemExit, match="not confirmed"):
        tx.main(args)
    assert env.ev == []


def test_conducted_path_fsu_still_works_and_writes_no_onair_log(env, monkeypatch):
    import bench.switch as S
    monkeypatch.setattr(S, "UNCABLED", {})  # the logic of the path; the real RF1 is refused while it is not on the FSU
    a = ["--transmit", "--conducted", "--path", "fsu", "--duration", "1", "--out", str(env.tmp / "c"),
         "--log", str(env.log)]
    tx.main(a)
    assert env.ev == ["radio_open", "mute", "switch:01", "configure", "transmit", "mute", "radio_close", "switch:00"]
    assert not env.log.exists()


# ---------------------------------------------------------------- task 0017: ladder scan, long run, heartbeat
LADDER = ["--frame", "v1", "--mode", "packets", "--payload-mode", "ladder", "--payload-bytes", "20"]


@pytest.fixture
def env64(env, monkeypatch):
    rows = TABLE["rows"] + [r | {"modulation": "64qam", "rms_dbfs": -14.0} for r in TABLE["rows"]]
    monkeypatch.setattr(tx, "OPERATING_TABLE", TABLE | {"rows": rows})
    return env


def test_ladder_defaults_and_schedule():
    a = tx.parse_args(["--frame", "v1", "--mode", "packets", "--payload-mode", "ladder"])
    assert a.ladder and a.payload_rate == 28300 and a.payload_bytes == 250 and a.ladder_rates == [28300.0]
    assert a.bursts_per_mode == 10 and a.modulation == "64qam"
    assert [tx.burst_mode(a, i) for i in (0, 9, 10, 109, 110)] == [
        "QPSK 1/2 @28.3k", "QPSK 1/2 @28.3k", "QPSK 2/3 @28.3k", "64-QAM 5/6 @28.3k", "QPSK 1/2 @28.3k"]
    a = tx.parse_args(LADDER + ["--ladder-rates", "28300,7080", "--bursts-per-mode", "1"])
    assert [tx.burst_mode(a, i) for i in (10, 11, 22)] == ["64-QAM 5/6 @28.3k", "QPSK 1/2 @7.08k", "QPSK 1/2 @28.3k"]
    b = tx.parse_args(["--frame", "v1", "--mode", "packets"])
    assert not b.ladder and b.payload_rate == 14150 and b.payload_bytes == 20
    for bad in (["--ladder-rates", "28300"], LADDER + ["--ladder-rates", "9600"], LADDER + ["--ack"]):
        with pytest.raises(SystemExit):
            tx.parse_args(["--frame", "v1", "--mode", "packets"] + bad)


def test_ladder_dry_run_decodes_every_mode(tmp_path):
    from analysis import rx_v1
    from modem import fec
    tx.main(LADDER + ["--bursts-per-mode", "1", "--frames", "12", "--out", str(tmp_path / "d")])
    meta = json.loads((tmp_path / "d.sigmf-meta").read_text())["global"]["sounder:frame_v1"]
    assert meta["payload_mode"] == "ladder" and len(meta["ladder"]["schedule"]) == 11
    x = np.fromfile(tmp_path / "d.cf32", np.complex64)
    y = np.r_[np.zeros(4000, complex), x, np.zeros(4000, complex)]
    y = y + 1e-3 * (np.random.default_rng(1).standard_normal(len(y)) + 1j * np.random.default_rng(2).standard_normal(len(y)))
    bursts = [b for b in rx_v1.receive(y) if b["hdr_ok"]]
    assert [b["header"].seq for b in bursts] == list(range(12))
    assert [fec.MODES[b["header"].mode]["name"] for b in bursts] == [m["name"] for m in fec.MODES] + ["QPSK 1/2"]
    assert all(b["pay_ok"] for b in bursts)


def test_max_duration_needs_long_run(env64):
    with pytest.raises(SystemExit, match="long-run"):
        tx.main(env64.args + LADDER + ["--max-duration", "601"])
    with pytest.raises(SystemExit, match="7200"):
        tx.main(env64.args + LADDER + ["--max-duration", "7201", "--long-run"])
    assert not env64.board.writes
    tx.main(env64.args[:-6] + ["--duration", "7200"] + env64.args[-4:] + LADDER + ["--max-duration", "7200", "--long-run"])
    assert env64.radio.calls["duration"] == 7200.0
    assert json.loads(env64.log.read_text())["max_duration_s"] == 7200.0


def test_heartbeat_lines(env64, monkeypatch):
    clock = iter(range(0, 10_000, 70))  # each call 70 s later: one heartbeat per burst
    monkeypatch.setattr(tx.time, "monotonic", lambda: next(clock))
    tx.main(env64.args + LADDER + ["--bursts-per-mode", "1"])
    lines = [json.loads(x) for x in env64.log.read_text().splitlines()]
    beats = [x for x in lines if "heartbeat_utc" in x]
    assert len(beats) >= 2 and lines[-1]["status"] == "ok"
    assert beats[0]["bursts_sent"] == 1 and beats[0]["mode"] == "QPSK 1/2 @28.3k" and beats[0]["power_target_dbm"] == -10
    assert beats[1]["mode"] == "QPSK 2/3 @28.3k" and beats[0]["callsign"] == "OE3TEC"


def test_sigterm_stops_like_ctrl_c(env64, monkeypatch):
    import os
    import signal

    def transmit(self, blocks, duration, on_block, stop=None):
        self.ev.append("transmit")
        try:
            os.kill(os.getpid(), signal.SIGTERM)
        except KeyboardInterrupt:
            return {"samples": 0, "blocks": 0, "underflows": 0, "write_errors": 0, "interrupted": True}
        raise AssertionError("SIGTERM did not interrupt")
    monkeypatch.setattr(FakeRadio, "transmit", transmit)
    before = signal.getsignal(signal.SIGTERM)
    tx.main(env64.args + LADDER)
    assert env64.ev[-4:] == ["transmit", "mute", "radio_close", "switch:00"]
    assert json.loads(env64.log.read_text().splitlines()[-1])["status"] == "interrupted"
    assert signal.getsignal(signal.SIGTERM) == before


def test_lbt_off_by_default_no_receiver_needed(env):
    args = [x for x in env.args if x != "--lbt"]
    tx.main(args + ["--lbt-seconds", "5"])  # LBT options are ignored without --lbt
    assert env.ev == ["radio_open", "mute", "switch:03", "configure", "transmit", "mute", "radio_close", "switch:00"]
    r = json.loads(env.log.read_text())
    assert r["status"] == "ok" and r["lbt"]["enabled"] is False and r["callsign"] == "OE3TEC"
    assert tx.parse_args(["--transmit"]).lbt is False
