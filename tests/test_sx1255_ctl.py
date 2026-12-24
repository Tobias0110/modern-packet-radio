# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
import importlib.util
import io
import json
import pathlib
import sys

import pytest

_p = pathlib.Path(__file__).resolve().parents[1] / "tools" / "sx1255_ctl.py"
_spec = importlib.util.spec_from_file_location("sx1255_ctl", _p)
sx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sx)


class FakeSpi:
    """Models the SX1255 SPI frame format and register file; records transfers."""

    def __init__(self):
        self.regs = dict(sx.RESET)
        self.transfers = []

    def xfer2(self, data):
        self.transfers.append(list(data))
        wnr, addr = data[0] >> 7, data[0] & 0x7F
        out = [0]
        for i, b in enumerate(data[1:]):
            if wnr:
                self.regs[addr + i] = b
                out.append(0)
            else:
                out.append(self.regs.get(addr + i, 0))
        return out

    @property
    def writes(self):
        return [t for t in self.transfers if t[0] & 0x80]


class FakeGpio:
    def __init__(self):
        self.events = []

    def pulse(self):
        self.events.append("high")
        self.events.append("release")


def run(argv, spi=None, gpio=None):
    spi = spi or FakeSpi()
    buf = io.StringIO()
    code = sx.main(argv, spi=spi, gpio=gpio, stdout=buf)
    return code, buf.getvalue(), spi


def test_register_count_and_reset_values():
    assert len(sx.REGISTERS) == 20
    assert [a for a, _, _ in sx.REGISTERS] == list(range(20))
    r = sx.RESET
    assert (r[0x00], r[0x01], r[0x02], r[0x03], r[0x07]) == (0x01, 0xC0, 0xE3, 0x8E, 0x11)
    assert (r[0x08], r[0x0C], r[0x10], r[0x12], r[0x13]) == (0x2E, 0x3F, 0x02, 0x00, 0x00)
    assert sx.decode(0x0C, 0x3F) == {"rx_lna_gain": 1, "rx_pga_gain": 15, "rx_zin_200": 1}


def test_frames_read_and_write():
    code, _, spi = run(["read", "VERSION"])
    assert code == 0 and spi.transfers == [[0x07, 0x00]]
    code, _, spi = run(["write", "0x0b", "0x03"])
    assert code == 0 and spi.transfers == [[0x8B, 0x03]]
    assert spi.regs[0x0B] == 3


def test_dump_burst():
    code, out, spi = run(["--json", "dump"])
    assert code == 0 and spi.transfers == [[0x00] + [0] * 20]
    assert len(json.loads(out)["registers"]) == 20


def test_freq_arithmetic():
    code, out, spi = run(["--json", "freq", "--rx", "437.7"])
    word = round(437.7e6 * 2 ** 20 / 38.4e6)
    assert code == 0
    assert spi.writes == [[0x81, word >> 16], [0x82, (word >> 8) & 0xFF], [0x83, word & 0xFF]]  # L last
    f = json.loads(out)["freq"]["rx"]
    assert f["freq_rf"] == word
    assert abs(f["actual_hz"] - 437.7e6) < 40
    code, _, spi = run(["freq", "--tx", "437.7"])
    assert [t[0] for t in spi.writes] == [0x84, 0x85, 0x86]
    assert run(["freq"])[0] == 2


@pytest.mark.parametrize("argv", [
    ["write", "MODE", "0x04"], ["write", "MODE", "0x08"], ["write", "MODE", "0x0F"],
    ["set", "MODE.tx_enable", "1"], ["set", "MODE.driver_enable", "1"],
    ["write", "TXFE1", "0x2E"], ["write", "TXFE1", "0x01"], ["set", "TXFE1.tx_dac_gain", "3"],
    ["write", "CK_SEL", "0x0C"], ["write", "CK_SEL", "0x04"], ["write", "CK_SEL", "0x08"],
    ["set", "CK_SEL.rf_loopback_en", "1"], ["set", "CK_SEL.dig_loopback_en", "1"],
    ["write", "TXFE1", "0x40"],
])
def test_tx_guard_refuses(argv):
    code, _, spi = run(argv)
    assert code == 2 and spi.writes == []


def test_guard_dac_test_mode_always():
    for v in ("0x40", "0x70", "0x4E"):
        code, _, spi = run(["--allow-tx", "write", "TXFE1", v])
        assert code == 2 and spi.writes == []


def test_allow_tx_permits_normal():
    code, _, spi = run(["--allow-tx", "write", "MODE", "0x0F"])
    assert code == 0 and spi.regs[0] == 0x0F
    code, _, spi = run(["--allow-tx", "write", "TXFE1", "0x2E"])
    assert code == 0 and spi.regs[8] == 0x2E
    code, _, spi = run(["--allow-tx", "set", "CK_SEL.rf_loopback_en", "1"])
    assert code == 0 and spi.regs[0x10] == 0x06


def test_set_judges_resulting_value():
    spi = FakeSpi()
    code, _, _ = run(["set", "MODE.rx_enable", "1"], spi)
    assert code == 0 and spi.regs[0] == 0x03
    spi.regs[0] = 0x05          # tx_enable already set in the chip: any MODE write result still has it
    spi.transfers.clear()
    code, _, _ = run(["set", "MODE.rx_enable", "1"], spi)
    assert code == 2 and spi.writes == []


def test_refuse_readonly_and_unknown():
    assert run(["write", "VERSION", "1"])[0] == 2
    assert run(["write", "0x40", "1"])[0] == 2
    assert run(["set", "STAT.eol", "1"])[0] == 2
    assert run(["read", "NOPE"])[0] == 2


def test_dry_run_writes_nothing():
    spi = FakeSpi()
    code, out, _ = run(["--dry-run", "--json", "init-rx-b2"], spi)
    assert code == 0 and spi.transfers == []
    assert json.loads(out)["writes"]
    assert run(["--dry-run", "write", "MODE", "0x04"], spi)[0] == 2
    gpio = FakeGpio()
    run(["--dry-run", "reset"], spi, gpio)
    assert gpio.events == []


def test_rwcheck_restores():
    spi = FakeSpi()
    spi.regs[0x02] = 0x77
    code, out, _ = run(["--json", "rwcheck"], spi)
    assert code == 0 and json.loads(out)["ok"] and spi.regs[0x02] == 0x77
    assert [t[1] for t in spi.writes] == [0xA5, 0x5A, 0x77]


def test_rwcheck_failure_exit1():
    class Stuck(FakeSpi):
        def xfer2(self, data):
            if data[0] & 0x80:
                self.transfers.append(list(data))
                return [0, 0]
            return super().xfer2(data)
    code, _, _ = run(["rwcheck"], Stuck())
    assert code == 1


def test_reset_toggles_line():
    gpio = FakeGpio()
    code, _, spi = run(["reset"], gpio=gpio)
    assert code == 0 and gpio.events == ["high", "release"] and spi.transfers == []


def test_init_rx_b2():
    code, out, spi = run(["--json", "init-rx-b2"])
    assert code == 0
    assert spi.regs[0x12] == 0x22 and spi.regs[0x13] == 0x2C
    assert spi.regs[0x00] == 0x03 and spi.regs[0x08] == 0x00
    assert spi.regs[0x0C] & 1 == 0
    f12, f13 = sx.decode(0x12, 0x22), sx.decode(0x13, 0x2C)
    assert f12["iism_mode"] == 2 and f12["iism_clk_div"] == 2
    assert f13["int_dec_n_parameter"] == 5 and f13["int_dec_mantisse"] == 0
    assert 38.4e6 / (8 * 2 ** 5) == 150e3 and 38.4e6 / 4 / 150e3 == 64
    assert json.loads(out)["ok"]


def test_json_status_parses():
    spi = FakeSpi()
    spi.regs[0x11] = 0x06
    code, out, _ = run(["--json", "status"], spi)
    s = json.loads(out)["status"]
    assert code == 0 and s["xosc_ready"] == 1 and s["pll_lock_rx"] == 1 and s["pll_lock_tx"] == 0
    code, out, _ = run(["--json", "write", "MODE", "4"])
    assert code == 2 and json.loads(out)["refused"] is True


def test_reset_pulse_returns_the_line_to_input_before_release(monkeypatch):
    """GpioReset.pulse with a fake libgpiod v2: output high first, then input (high-Z), then release (a released line may keep its output state)."""
    import types
    calls = []
    line_mod = types.SimpleNamespace(Direction=types.SimpleNamespace(OUTPUT="out", INPUT="in"), Value=types.SimpleNamespace(ACTIVE=1))

    class Req:
        def reconfigure_lines(self, cfg):
            calls.append(("reconfigure", {k: v.direction for k, v in cfg.items()}))

        def release(self):
            calls.append(("release",))

    def request_lines(chip, consumer, config):
        calls.append(("request", chip, {k: (v.direction, v.output_value) for k, v in config.items()}))
        return Req()

    fake = types.SimpleNamespace(request_lines=request_lines, line=line_mod,
                                 LineSettings=lambda direction, output_value=None: types.SimpleNamespace(direction=direction, output_value=output_value))
    monkeypatch.setitem(sys.modules, "gpiod", fake)
    monkeypatch.setitem(sys.modules, "gpiod.line", line_mod)
    sx.GpioReset("/dev/gpiochip0", 5).pulse(high_s=0)
    assert calls == [("request", "/dev/gpiochip0", {5: ("out", 1)}), ("reconfigure", {5: "in"}), ("release",)]
