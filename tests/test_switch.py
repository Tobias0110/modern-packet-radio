# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""bench.switch with a fake USB-RLY08B."""
import json

import pytest

import bench.switch as S
from bench.switch import CONFIG_FLAG, PATHS, Switch, SwitchError


class FakeBoard:
    def __init__(self, relays=0x00, stuck=None):
        self.relays, self.stuck, self.out, self.writes, self.is_open = relays, stuck, b"", [], True

    def reset_input_buffer(self):
        self.out = b""

    def write(self, data):
        self.writes.append(bytes(data))
        if data[0] == 0x5A:
            self.out += bytes([8, 1])
        elif data[0] == 0x5B:
            self.out += bytes([self.relays])
        elif data[0] == 0x5C:
            self.relays = data[1] if self.stuck is None else self.stuck

    def read(self, n):
        r, self.out = self.out[:n], self.out[n:]
        return r

    def close(self):
        self.is_open = False


def test_select_writes_one_atomic_byte_and_verifies():
    b = FakeBoard()
    sw = Switch(serial_port=b)
    muted = []
    safe = [p for p in PATHS if p not in ("antenna", "rf3_cal") and p not in S.UNCABLED]
    for path in safe:
        st = sw.select(path, mute=lambda: muted.append(path))
        assert st["path"] == path and b.relays == PATHS[path]
    sets = [w for w in b.writes if w[0] == 0x5C]
    assert all(len(w) == 2 for w in sets)
    assert muted == safe
    sw.close()
    assert b.relays == 0x00 and not b.is_open


def test_other_relays_keep_their_state():
    b = FakeBoard(relays=0xA0)
    sw = Switch(serial_port=b)
    sw.select("loopback", mute=lambda: None)
    assert b.relays == 0xA2
    sw.close()
    assert b.relays == 0xA0


def test_uncabled_path_refused_before_mute_and_write(monkeypatch):
    monkeypatch.setattr(S, "UNCABLED", {"fsu": "test"})
    b, muted = FakeBoard(), []
    sw = Switch(serial_port=b)
    with pytest.raises(SwitchError, match="not cabled"):
        sw.select("fsu", mute=lambda: muted.append(1))
    assert not muted and not [w for w in b.writes if w[0] == 0x5C]
    monkeypatch.setattr(S, "UNCABLED", {})
    assert sw.select("fsu", mute=lambda: None)["path"] == "fsu"
    sw.close()


def test_forbidden_paths_refused():
    sw = Switch(serial_port=FakeBoard())
    for bad in ("rf3", "off", "all", 3):
        with pytest.raises(SwitchError):
            sw.select(bad, mute=lambda: None)
    sw.close()


def test_readback_mismatch_raises():
    b = FakeBoard(stuck=0x05)
    sw = Switch(serial_port=b)
    with pytest.raises(SwitchError):
        sw.select("loopback", mute=lambda: None)
    sw.closed = True


def test_context_manager_returns_to_term_on_exception():
    b = FakeBoard()
    with pytest.raises(KeyboardInterrupt):
        with Switch(serial_port=b) as sw:
            sw.select("loopback", mute=lambda: None)
            raise KeyboardInterrupt
    assert b.relays == 0x00


def test_state_names():
    sw = Switch(serial_port=FakeBoard(relays=0x06))
    assert "OPEN" in sw.state()["port"] and sw.state()["path"] is None
    sw.closed = True


def cfg(tmp_path, value=True):
    f = tmp_path / "switch_config.json"
    f.write_text(json.dumps({CONFIG_FLAG: value}))
    return f


def test_antenna_refused_without_on_air_permission(tmp_path):
    b = FakeBoard()
    sw = Switch(serial_port=b, config_file=cfg(tmp_path))
    muted = []
    with pytest.raises(SwitchError, match="on-air"):
        sw.select("antenna", mute=lambda: muted.append(1))
    assert not muted and not [w for w in b.writes if w[0] == 0x5C] and b.relays == 0
    sw.close()


@pytest.mark.parametrize("content", [False, None, "true", 1])
def test_antenna_refused_without_config_flag(tmp_path, content):
    b = FakeBoard()
    f = cfg(tmp_path, content)
    sw = Switch(serial_port=b, config_file=f)
    with pytest.raises(SwitchError, match=CONFIG_FLAG):
        sw.select("antenna", mute=lambda: None, on_air=True)
    assert not [w for w in b.writes if w[0] == 0x5C]
    sw.close()


def test_antenna_refused_with_missing_or_broken_config(tmp_path):
    for f in (tmp_path / "none.json", tmp_path / "bad.json"):
        if f.name == "bad.json":
            f.write_text("{not json")
        sw = Switch(serial_port=FakeBoard(), config_file=f)
        with pytest.raises(SwitchError):
            sw.select("antenna", mute=lambda: None, on_air=True)
        sw.close()


def test_antenna_allowed_with_both_one_atomic_write(tmp_path):
    b = FakeBoard()
    sw = Switch(serial_port=b, config_file=cfg(tmp_path))
    st = sw.select("antenna", mute=lambda: None, on_air=True)
    assert st["path"] == "antenna" and st["port"] == "antenna (RF3)" and b.relays == 0x03
    sets = [w for w in b.writes if w[0] == 0x5C]
    assert sets == [bytes([0x5C, 0x03])]
    sw.close()
    assert b.relays == 0x00


def test_committed_config_defaults_to_false():
    import bench.switch as S
    assert json.loads(S.CONFIG_FILE.read_text()) == {CONFIG_FLAG: False, S.CAL_FLAG: False, "direct_antenna_path_confirmed": False,
                                                       "hackrf_onair_confirmed": False}


def test_forbidden_bytes_never_written(tmp_path):
    b = FakeBoard()
    sw = Switch(serial_port=b, config_file=cfg(tmp_path))
    for path in PATHS:
        for on_air in (False, True):
            try:
                sw.select(path, mute=lambda: None, on_air=on_air)
            except SwitchError:
                pass
    for bad in ("rf3", "off", "all", 3, 5, 6, 7, "antenna ", None):
        with pytest.raises(SwitchError):
            sw.select(bad, mute=lambda: None, on_air=True)
    sw.close()
    sets = [w[1] & 0x07 for w in b.writes if w[0] == 0x5C]
    assert sets and not set(sets) & {0x05, 0x06, 0x07}


def test_close_returns_state_and_second_close_is_noop(tmp_path):
    b = FakeBoard()
    sw = Switch(serial_port=b, config_file=cfg(tmp_path))
    sw.select("antenna", mute=lambda: None, on_air=True)
    assert sw.close()["path"] == "term" and sw.close() is None


def test_cli_antenna_needs_on_air(tmp_path, monkeypatch):
    import bench.switch as S
    b = FakeBoard()
    monkeypatch.setattr(S, "Switch", lambda port: Switch(serial_port=b, config_file=cfg(tmp_path)))
    with pytest.raises(SwitchError, match="on-air"):
        S.main(["--select", "antenna"])
    assert not [w for w in b.writes if w[0] == 0x5C]
    S.main(["--select", "antenna", "--on-air"])
    assert b.relays == 0x03  # the CLI keeps the requested path


def test_rf3_cal_needs_its_flag_and_not_the_antenna_flag(tmp_path):
    import json
    from bench.switch import Switch, SwitchError
    cfg = tmp_path / "c.json"
    for flags, ok in (({}, False), ({"rf3_attenuated_receiver_cal_confirmed": True}, True),
                      ({"rf3_attenuated_receiver_cal_confirmed": True, "rf3_antenna_path_confirmed": True}, False)):
        cfg.write_text(json.dumps(flags))
        ser = FakeBoard()
        sw = Switch(serial_port=ser, config_file=cfg)
        if ok:
            assert sw.select("rf3_cal", mute=lambda: None)["path"] == "rf3_cal"
            assert [w for w in ser.writes if w[0] == 0x5C] == [bytes([0x5C, 0x03])]
        else:
            with pytest.raises(SwitchError):
                sw.select("rf3_cal", mute=lambda: None)
        sw.closed = True


def test_local_file_overrides_committed_default_only_for_default_config(tmp_path, monkeypatch):
    import bench.switch as S
    local = tmp_path / "switch_config.local.json"
    monkeypatch.setattr(S, "LOCAL_CONFIG_FILE", local)
    committed = tmp_path / "switch_config.json"
    committed.write_text(json.dumps({CONFIG_FLAG: False, S.CAL_FLAG: False}))
    monkeypatch.setattr(S, "CONFIG_FILE", committed)
    sw = S.Switch(serial_port=FakeBoard(), config_file=committed)      # default config file: the local file counts
    assert not sw.antenna_confirmed()
    local.write_text(json.dumps({CONFIG_FLAG: True}))
    assert sw.antenna_confirmed()
    local.write_text("not json")
    assert not sw.antenna_confirmed()
    local.write_text(json.dumps({CONFIG_FLAG: True}))
    other = tmp_path / "other.json"
    other.write_text(json.dumps({CONFIG_FLAG: False}))
    assert not S.Switch(serial_port=FakeBoard(), config_file=other).antenna_confirmed()   # a test's own file is never overridden
