# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""sounder.tx --path direct (task 0043 part 1) and the per-path antenna loss of the operating-point table (part 2).
Fake radio, no hardware, no relay board: bench.switch.Switch is replaced by a class that fails when it is created."""
import json

import pytest

from bench import operating_point as OP
from bench import switch as S
from sounder import tx
from test_onair import CLEAR, FakeRadio, Events, TABLE as OLD_TABLE

# main table: lime_dbm = antenna_dbm + 1.49 (antenna) = direct + 0.17
MAIN = {"freq_hz": 144.925e6, "measured": "main-test", "antenna_path_loss_db": 1.49,
        "path_loss_db": {"antenna": 1.49, "direct": 0.17},
        "rows": [{"modulation": "qpsk", "gain": g, "rms_dbfs": -12.0, "lime_dbm": a + 1.49, "antenna_dbm": a}
                 for g, a in ((20, -30.0), (30, -20.0), (40, -10.0), (50, 0.0), (60, 8.0))]}
# direct-chain table: measured at the antenna-cable end, 0.5 dB less output than the main table assumes
DIRECT = {"freq_hz": 144.880e6, "measured": "direct-test", "referred_to": "Homemade1 output",
          "path_loss_db": {"direct": 0.17},
          "rows": [{"modulation": "qpsk", "gain": g, "rms_dbfs": -12.0, "lime_dbm": a + 0.17, "antenna_dbm": a}
                   for g, a in ((20, -30.5), (30, -20.5), (40, -10.5), (50, -0.5), (60, 7.5))]}


class Boom:
    def __init__(self, *a, **k):
        raise AssertionError("the relay board / bench.switch.Switch must not be touched on the direct path")


@pytest.fixture
def env(tmp_path, monkeypatch):
    class E:
        pass
    e = E()
    e.ev, e.tmp, e.fail = Events(), tmp_path, None
    flag = tmp_path / "switch_config.local.json"
    flag.write_text(json.dumps({tx.DIRECT_FLAG: True}))
    committed = tmp_path / "switch_config.json"
    committed.write_text(json.dumps({tx.DIRECT_FLAG: False}))
    e.flag, e.opened = flag, []

    def make_radio(a):
        e.opened.append(1)
        e.radio = FakeRadio(e.ev, fail=e.fail)
        return e.radio

    def make_switch():
        raise AssertionError("make_switch called on the direct path")
    monkeypatch.setattr(tx, "CONFIG_FILES", (committed, flag))
    monkeypatch.setattr(tx, "OPERATING_TABLE", MAIN)
    monkeypatch.setattr(tx, "DIRECT_TABLE", None)
    monkeypatch.setattr(tx, "DIRECT_TABLE_FILE", tmp_path / "no_direct_table.json")
    monkeypatch.setattr(tx, "run_lbt", lambda a: CLEAR)
    monkeypatch.setattr(tx, "make_radio", make_radio)
    monkeypatch.setattr(tx, "make_switch", make_switch)
    monkeypatch.setattr(S, "Switch", Boom)
    e.log = tmp_path / "logs" / "onair.jsonl"
    e.args = ["--transmit", "--path", "direct", "--callsign", "OE3TEC", "--yes", "--duration", "5",
              "--out", str(tmp_path / "tx"), "--log", str(e.log)]
    return e


def test_happy_path_direct_no_switch_and_log_record(env):
    tx.main(env.args + ["--power-dbm", "-10"])
    assert env.ev == ["radio_open", "mute", "configure", "transmit", "mute", "radio_close"]
    r = json.loads(env.log.read_text().splitlines()[0])
    assert r["status"] == "ok" and r["callsign"] == "OE3TEC" and r["switch"] == [] and r["path"] == "direct"
    meta = json.loads((env.tmp / "tx.sigmf-meta").read_text())["global"]
    assert "Homemade1" in meta["sounder:switch"]["path"] and "direct" in meta["sounder:switch"]["path"]


@pytest.mark.parametrize("content", [None, "{}", json.dumps({tx.DIRECT_FLAG: False}), json.dumps({tx.DIRECT_FLAG: "true"}),
                                     "not json"])
def test_refused_without_flag_and_radio_never_opened(env, content):
    if content is None:
        env.flag.unlink()
    else:
        env.flag.write_text(content)
    with pytest.raises(SystemExit, match=tx.DIRECT_FLAG):
        tx.main(env.args)
    assert env.opened == [] and env.ev == [] and not env.log.exists()


def test_flag_is_read_at_every_start(env):
    tx.main(env.args)
    env.flag.write_text(json.dumps({tx.DIRECT_FLAG: False}))
    n = len(env.opened)
    with pytest.raises(SystemExit, match=tx.DIRECT_FLAG):
        tx.main(env.args)
    assert len(env.opened) == n


def test_refused_with_conducted(env):
    with pytest.raises(SystemExit, match="not with --conducted"):
        tx.main(env.args + ["--conducted"])
    assert env.opened == []


def test_transmit_without_path_names_direct(env):
    a = [x for x in env.args if x not in ("direct", "--path")]
    with pytest.raises(SystemExit, match="--path direct"):
        tx.main(a)
    assert env.opened == []


def test_antenna_path_refused_early_without_switch(env, monkeypatch):
    monkeypatch.setattr(S, "UNCABLED", {"antenna": "no switch in the setup"})
    a = ["antenna" if x == "direct" else x for x in env.args]
    with pytest.raises(SystemExit, match="--path direct"):
        tx.main(a)
    assert env.opened == [] and env.ev == []


def test_other_gates_stay(env):
    with pytest.raises(SystemExit, match="allow-high-power"):
        tx.main(env.args + ["--power-dbm", "3"])
    with pytest.raises(SystemExit, match="max-duration"):
        tx.main(env.args + ["--max-duration", "700"])
    with pytest.raises(SystemExit, match="callsign"):
        tx.main([x for x in env.args if x not in ("OE3TEC", "--callsign")])
    with pytest.raises(SystemExit, match="operating-point"):
        tx.main(env.args + ["--gain", "10"])
    assert env.opened == []


def test_confirmation_prompt_names_path_and_table(env, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt="": "oe3tec")
    tx.main([x for x in env.args if x != "--yes"])
    out = capsys.readouterr().out
    assert "direct (Lime TX -> Homemade1 -> antenna)" in out and "NOT measured" in out
    monkeypatch.setattr("builtins.input", lambda prompt="": "no")
    env.ev.clear()
    with pytest.raises(SystemExit, match="not confirmed"):
        tx.main([x for x in env.args if x != "--yes"])
    assert env.ev == []


def test_error_during_transmit_mutes_and_closes(env):
    env.fail = RuntimeError("underrun")
    with pytest.raises(RuntimeError):
        tx.main(env.args)
    assert env.ev == ["radio_open", "mute", "configure", "transmit", "mute", "radio_close"]
    assert "underrun" in json.loads(env.log.read_text())["status"]


def test_ctrl_c_mutes_and_closes(env):
    env.fail = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        tx.main(env.args)
    assert env.ev[-2:] == ["mute", "radio_close"]


# ------------------------------------------------------------------------------------------------ part 2: per-path loss
def test_direct_gives_1_32_db_less_lime_power_than_antenna():
    d = OP.settings_for(-10.0, MAIN, path="direct")
    a = OP.settings_for(-10.0, MAIN, path="antenna")
    assert a["antenna_path_loss_db"] == 1.49 and d["antenna_path_loss_db"] == 0.17
    assert a["lime_dbm"] - d["lime_dbm"] == pytest.approx(1.32)
    assert d["lime_dbm"] - 0.17 == pytest.approx(-10.0) and d["antenna_dbm"] == -10.0


def test_level_follows_the_path_loss():
    d = OP.settings_for(-10.0, MAIN, path="direct")
    a = OP.settings_for(-10.0, MAIN, path="antenna")
    assert a["gain"] == d["gain"] == 40
    assert a["rms_dbfs"] == pytest.approx(-12.0) and d["rms_dbfs"] == pytest.approx(-13.32)


def test_old_table_without_block_still_works_for_antenna_but_direct_is_an_error():
    assert OP.settings_for(-10.0, OLD_TABLE)["antenna_path_loss_db"] == 1.5
    with pytest.raises(ValueError, match="direct"):
        OP.settings_for(-10.0, OLD_TABLE, path="direct")
    with pytest.raises(ValueError, match="direct"):
        OP.table_for_path("direct", OLD_TABLE, None, "/nonexistent/direct.json")


def test_committed_main_table_has_both_losses():
    t = OP.load_table()
    assert OP.path_loss_db(t, "antenna") == 1.49 and OP.path_loss_db(t, "direct") == 0.17
    assert t["antenna_path_loss_db"] == 1.49


def test_direct_table_preferred_when_present(env, tmp_path, monkeypatch, capsys):
    f = tmp_path / "operating_point_direct.json"
    f.write_text(json.dumps(DIRECT))
    monkeypatch.setattr(tx, "DIRECT_TABLE_FILE", f)
    t, src = OP.table_for_path("direct", MAIN, None, f)
    assert t["measured"] == "direct-test" and "direct-chain table" in src
    t2, src2 = OP.table_for_path("direct", MAIN, None, tmp_path / "missing.json")
    assert t2["measured"] == "main-test" and "NOT measured" in src2
    # through tx: -10 dBm at the cable end needs the row of -10.5 dBm trimmed -> level 0.5 dB higher? no: row -10.5 is below
    # the target, so the next row (gain 50, -0.5 dBm) is used and the level is lowered by 9.5 dB
    tx.main(env.args + ["--power-dbm", "-10"])
    r = json.loads(env.log.read_text().splitlines()[0])
    assert r["gain"] == 50 and r["rms_dbfs"] == pytest.approx(-21.5)
    monkeypatch.setattr(tx, "DIRECT_TABLE_FILE", tmp_path / "missing.json")
    tx.main(env.args + ["--power-dbm", "-10"])
    r = json.loads(env.log.read_text().splitlines()[1])
    assert r["gain"] == 40 and r["rms_dbfs"] == pytest.approx(-13.32)  # 1.32 dB below the antenna-path level


# ---------------------------------------------------------------------------------- bench measurement of the direct chain
def test_build_table_direct_is_referred_to_the_cable_end_and_round_trips():
    rows = [{"modulation": "qpsk", "gain_set": g, "gain": g, "rms_dbfs": -12.0, "fsu_dbm": p}
            for g, p in ((20, -60.0), (30, -50.0), (40, -40.0), (50, -30.0))]
    info = {"frequency": 144.88e6, "antenna": "BAND1", "calibration_mode": "stored", "calibration": "x"}
    t = OP.build_table(rows, "direct", 144.88e6, 0.17, info, {"path": "direct"}, ext_att_db=40.0)
    r = t["rows"][2]
    assert r["antenna_dbm"] == pytest.approx(0.0) and r["lime_dbm"] == pytest.approx(0.17)
    assert t["ext_att_db"] == 40.0 and t["referred_to"] == "Homemade1 output" and t["antenna_cable"] == "not included" and t["path_loss_db"] == {"direct": 0.17}
    s = OP.settings_for(-10.0, t, path="direct", freq=144.925e6)
    assert s["gain"] == 30 and s["antenna_dbm"] == -10.0
    with pytest.raises(ValueError):
        OP.settings_for(-10.0, t, path="antenna")  # no silent reuse of the direct loss


def test_direct_chain_zero_ext_att_accepted_but_fsu_att_and_sign_checked():
    with pytest.raises(SystemExit):
        OP.main(["--chain", "direct", "--ext-att-db", "-3"])
    with pytest.raises(SystemExit):
        OP.main(["--chain", "direct", "--ext-att-db", "0", "--fsu-att-db", "10"])
