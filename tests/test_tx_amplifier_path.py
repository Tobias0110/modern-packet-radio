# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""sounder.tx --path amplifier (owner decision 2026-11-06 after task 0055): power at the ENI 406L output, capped by the measured
limits of bench/amplifier_path.json; owner flag; never together with the direct flag; Lime muted until the stream runs.
Fake radio, no hardware, no relay board."""
import json

import pytest

from bench import operating_point as OP
from bench import switch as S
from sounder import tx
from test_onair import CLEAR, Events
from test_tx_direct_path import DIRECT, Boom, FakeRadio

AMP = {"measured": "amp-test", "amplifier": "ENI 406L", "gain_db": 37.2, "filter_loss_db": 0.0, "max_mean_dbm": 22.8,
       "max_mean_qpsk_dbm": 24.8, "uncertainty_db": 0.5, "scale": "true"}
AMP_NOMINAL = AMP | {"gain_db": 38.9, "max_mean_dbm": 24.5, "max_mean_qpsk_dbm": 26.5, "uncertainty_db": 1.5}  # before 2026-11-07


class AmpRadio(FakeRadio):
    def transmit(self, blocks, duration, on_block, stop=None, unmute_gain=None):
        self.calls["unmute_gain"] = unmute_gain
        return super().transmit(blocks, duration, on_block, stop)


@pytest.fixture
def env(tmp_path, monkeypatch):
    class E:
        pass
    e = E()
    e.ev, e.tmp, e.opened = Events(), tmp_path, []
    e.flag = tmp_path / "switch_config.local.json"
    e.flag.write_text(json.dumps({tx.AMPLIFIER_FLAG: True, tx.DIRECT_FLAG: False}))
    committed = tmp_path / "switch_config.json"
    committed.write_text("{}")

    def make_radio(a):
        e.opened.append(1)
        e.radio = AmpRadio(e.ev)
        return e.radio
    monkeypatch.setattr(tx, "CONFIG_FILES", (committed, e.flag))
    monkeypatch.setattr(tx, "DIRECT_TABLE", DIRECT)
    monkeypatch.setattr(tx, "AMPLIFIER_TABLE", AMP)
    monkeypatch.setattr(tx, "run_lbt", lambda a: CLEAR)
    monkeypatch.setattr(tx, "make_radio", make_radio)
    monkeypatch.setattr(tx, "make_switch", lambda: (_ for _ in ()).throw(AssertionError("no switch on the amplifier path")))
    monkeypatch.setattr(S, "Switch", Boom)
    e.log = tmp_path / "logs" / "onair.jsonl"
    e.args = ["--transmit", "--path", "amplifier", "--callsign", "OE3TEC", "--yes", "--duration", "5", "--frame", "v1", "--mode", "packets",
              "--out", str(tmp_path / "tx"), "--log", str(e.log)]
    return e


def test_happy_path_lowest_gain_then_unmute_in_stream(env):
    tx.main(env.args + ["--payload-mode", "ladder", "--power-dbm", "20"])
    assert env.ev == ["radio_open", "mute", "configure", "mute", "transmit", "mute", "radio_close"]
    assert env.radio.calls["configure"][2] is None  # configured at the lowest gain
    assert env.radio.calls["unmute_gain"] is not None
    r = json.loads(env.log.read_text().splitlines()[0])
    assert r["status"] == "ok" and r["path"] == "amplifier" and r["switch"] == []


def test_power_maps_through_the_amplifier_gain():
    t, _ = OP.table_for_path("amplifier", None, DIRECT, None, AMP)
    s = OP.settings_for(20.0, t, path="amplifier")
    assert s["lime_dbm"] == pytest.approx(20.0 - 37.2 + 0.17)
    assert t["path_loss_db"]["amplifier"] == pytest.approx(0.17 - 37.2)


@pytest.mark.parametrize("true_dbm,nominal_dbm,qpsk", [(22.8, 24.5, False), (24.8, 26.5, True), (10.0, 11.7, False)])
def test_rescale_keeps_the_drive(true_dbm, nominal_dbm, qpsk):
    """Task 0058 item 1: the true scale selects exactly the Lime gain and digital level of the nominal scale."""
    tn, _ = OP.table_for_path("amplifier", None, DIRECT, None, AMP_NOMINAL)
    tt, _ = OP.table_for_path("amplifier", None, DIRECT, None, AMP)
    a = OP.settings_for(nominal_dbm, tn, path="amplifier", qpsk_only=qpsk)
    b = OP.settings_for(true_dbm, tt, path="amplifier", qpsk_only=qpsk)
    assert (a["gain"], a["rms_dbfs"]) == (b["gain"], b["rms_dbfs"]) and a["lime_dbm"] == pytest.approx(b["lime_dbm"])


def test_repo_file_is_true_scale_and_keeps_the_drive():
    import json
    f = json.loads(OP.AMPLIFIER_FILE.read_text())
    assert f["scale"].startswith("true") and f["gain_db"] == 37.2 and f["max_mean_dbm"] == 22.8 and f["max_mean_qpsk_dbm"] == 24.8
    nom = f | f["nominal_scale_2026_11_05"]
    for true_dbm, nominal_dbm in ((22.8, 24.5), (10.0, 11.7)):
        a = OP.settings_for(nominal_dbm, OP.table_for_path("amplifier", None, DIRECT, None, nom)[0], path="amplifier")
        b = OP.settings_for(true_dbm, OP.table_for_path("amplifier", None, DIRECT, None, f)[0], path="amplifier")
        assert (a["gain"], a["rms_dbfs"]) == (b["gain"], b["rms_dbfs"])


@pytest.mark.parametrize("mode,power,ok", [("ladder", 22.8, True), ("ladder", 23.0, False), ("64-QAM 5/6", 23.0, False),
                                           ("QPSK 1/2", 24.8, True), ("QPSK 1/2", 25.0, False)])
def test_measured_caps(env, mode, power, ok):
    args = env.args + ["--payload-mode", mode, "--power-dbm", str(power)]
    if ok:
        tx.main(args)
    else:
        with pytest.raises(SystemExit, match="measured maximum"):
            tx.main(args)
        assert env.opened == []


def test_allow_high_power_does_not_lift_the_cap(env):
    with pytest.raises(SystemExit, match="measured maximum"):
        tx.main(env.args + ["--payload-mode", "ladder", "--power-dbm", "24", "--allow-high-power"])


@pytest.mark.parametrize("content", [json.dumps({tx.AMPLIFIER_FLAG: False}), "{}",
                                     json.dumps({tx.AMPLIFIER_FLAG: True, tx.DIRECT_FLAG: True})])
def test_refused_without_flag_or_with_both_flags(env, content):
    env.flag.write_text(content)
    with pytest.raises(SystemExit):
        tx.main(env.args + ["--payload-mode", "ladder", "--power-dbm", "10"])
    assert env.opened == []


def test_direct_refused_while_both_flags_true(env):
    env.flag.write_text(json.dumps({tx.AMPLIFIER_FLAG: True, tx.DIRECT_FLAG: True}))
    args = [x if x != "amplifier" else "direct" for x in env.args]
    with pytest.raises(SystemExit, match="only one cabling"):
        tx.main(args + ["--payload-mode", "ladder", "--power-dbm", "-10"])
    assert env.opened == []


def test_not_with_conducted(env):
    with pytest.raises(SystemExit):
        tx.main(["--transmit", "--conducted", "--path", "amplifier", "--yes"])
