#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""SX1255 register tool for the Raspberry Pi HAT (task 0084).

SPI frame format (datasheet SX1255 rev. 3.0, section 4.2, page 23): CPOL = 0,
CPHA = 0, MSB first.  First byte = wnr bit (1 = write, 0 = read) + 7 address
bits; then one data byte.  More data bytes with NSS held low are a burst, the
address increments by one per byte (read and write).

Reset (section 6.2.2, page 38): RESET pin high for > 100 us, release to
high-Z, wait 5 ms.  The HAT drives it from GPIO5 (active high).

TX guard: unless --allow-tx is given, any write whose RESULTING register value
sets MODE.tx_enable (bit 2) or MODE.driver_enable (bit 3), sets TXFE1 above the
lowest gain (bits 6-0 must be 0) or sets a loopback bit of CK_SEL (dig_loopback_en
bit 3, rf_loopback_en bit 2) is refused (exit 2, nothing written).  The DAC test
modes (TXFE1.tx_dac_gain >= 4) are refused even with --allow-tx.

Exit codes: 0 ok, 1 check failed, 2 usage error or refused by the TX guard.
"""
import argparse
import json
import sys
import time

# ---------------------------------------------------------------------------
# Register map, datasheet section 5 (Configuration and Status Registers).
# Entry: (address, name, [(field, msb, lsb, mode)], note).  The reset value is
# computed from RESET_FIELDS (per-field reset values of the datasheet).
# Fields named "unused" are kept so the table covers every bit.
# ---------------------------------------------------------------------------
_R = "rw"
_RO = "r"

REGISTERS = [
    # --- General registers, datasheet page 33 ---
    (0x00, "MODE", [("unused", 7, 4, _RO), ("driver_enable", 3, 3, _R), ("tx_enable", 2, 2, _R),
                    ("rx_enable", 1, 1, _R), ("ref_enable", 0, 0, _R)]),
    (0x01, "FRFH_RX", [("freq_rf_rx_23_16", 7, 0, _R)]),
    (0x02, "FRFM_RX", [("freq_rf_rx_15_8", 7, 0, _R)]),
    (0x03, "FRFL_RX", [("freq_rf_rx_7_0", 7, 0, _R)]),   # write latches the RX frequency
    (0x04, "FRFH_TX", [("freq_rf_tx_23_16", 7, 0, _R)]),
    (0x05, "FRFM_TX", [("freq_rf_tx_15_8", 7, 0, _R)]),
    (0x06, "FRFL_TX", [("freq_rf_tx_7_0", 7, 0, _R)]),   # write latches the TX frequency
    (0x07, "VERSION", [("chip_version", 7, 0, _RO)]),
    # --- Transmitter registers, page 34 ---
    (0x08, "TXFE1", [("unused", 7, 7, _RO), ("tx_dac_gain", 6, 4, _R), ("tx_mixer_gain", 3, 0, _R)]),
    (0x09, "TXFE2", [("unused", 7, 6, _RO), ("tx_mixer_tank_cap", 5, 3, _R),
                     ("tx_mixer_tank_res", 2, 0, _R)]),
    (0x0A, "TXFE3", [("unused", 7, 7, _RO), ("tx_pll_bw", 6, 5, _R), ("tx_filter_bw", 4, 0, _R)]),
    (0x0B, "TXFE4", [("unused", 7, 3, _R), ("tx_dac_bw", 2, 0, _R)]),
    # --- Receiver registers, pages 34-35 ---
    (0x0C, "RXFE1", [("rx_lna_gain", 7, 5, _R), ("rx_pga_gain", 4, 1, _R), ("rx_zin_200", 0, 0, _R)]),
    (0x0D, "RXFE2", [("rx_adc_bw", 7, 5, _R), ("rx_adc_trim", 4, 2, _R), ("rx_pga_bw", 1, 0, _R)]),
    (0x0E, "RXFE3", [("unused", 7, 3, _RO), ("rx_pll_bw", 2, 1, _R), ("rx_adc_temp", 0, 0, _R)]),
    # --- IRQ and pin mapping, page 35 ---
    (0x0F, "IO_MAP", [("iomap0", 7, 6, _R), ("iomap1", 5, 4, _R), ("iomap2", 3, 2, _R),
                      ("iomap3", 1, 0, _R)]),
    # --- Misc registers, pages 35-36 ---
    (0x10, "CK_SEL", [("unused", 7, 4, _RO), ("dig_loopback_en", 3, 3, _R), ("rf_loopback_en", 2, 2, _R),
                      ("ckout_enable", 1, 1, _R), ("ck_select_tx_dac", 0, 0, _R)]),
    # Datasheet lists "unused 7-3" and eol at bit 3: contradiction, unused taken as 7-4.
    (0x11, "STAT", [("unused", 7, 4, _RO), ("eol", 3, 3, _RO), ("xosc_ready", 2, 2, _RO),
                    ("pll_lock_rx", 1, 1, _RO), ("pll_lock_tx", 0, 0, _RO)]),
    (0x12, "IISM", [("iism_rx_disable", 7, 7, _R), ("iism_tx_disable", 6, 6, _R),
                    ("iism_mode", 5, 4, _R), ("iism_clk_div", 3, 0, _R)]),
    (0x13, "DIG_BRIDGE", [("int_dec_mantisse", 7, 7, _R), ("int_dec_m_parameter", 6, 6, _R),
                          ("int_dec_n_parameter", 5, 3, _R), ("iism_truncation", 2, 2, _R),
                          ("iism_status_flag", 1, 1, _RO), ("unused", 0, 0, _RO)]),
]

# Reset values per field (datasheet "Reset" column); fields not listed reset to 0.
RESET_FIELDS = {
    ("MODE", "ref_enable"): 1,
    ("FRFH_RX", "freq_rf_rx_23_16"): 0xC0, ("FRFM_RX", "freq_rf_rx_15_8"): 0xE3,
    ("FRFL_RX", "freq_rf_rx_7_0"): 0x8E,
    ("FRFH_TX", "freq_rf_tx_23_16"): 0xC0, ("FRFM_TX", "freq_rf_tx_15_8"): 0xE3,
    ("FRFL_TX", "freq_rf_tx_7_0"): 0x8E,
    ("VERSION", "chip_version"): 0x11,
    ("TXFE1", "tx_dac_gain"): 0x02, ("TXFE1", "tx_mixer_gain"): 0x0E,
    ("TXFE2", "tx_mixer_tank_cap"): 0x04, ("TXFE2", "tx_mixer_tank_res"): 0x04,
    ("TXFE3", "tx_pll_bw"): 0x03,
    ("TXFE4", "tx_dac_bw"): 0x02,
    ("RXFE1", "rx_lna_gain"): 0x01, ("RXFE1", "rx_pga_gain"): 0x0F, ("RXFE1", "rx_zin_200"): 1,
    ("RXFE2", "rx_adc_bw"): 0x07, ("RXFE2", "rx_adc_trim"): 0x05, ("RXFE2", "rx_pga_bw"): 0x01,
    ("RXFE3", "rx_pll_bw"): 0x03,
    ("CK_SEL", "ckout_enable"): 1,
}

BY_NAME = {n: (a, n, f) for a, n, f in REGISTERS}
BY_ADDR = {a: (a, n, f) for a, n, f in REGISTERS}
ADDR = {n: a for a, n, _ in REGISTERS}


def _reset_value(name, fields):
    v = 0
    for fname, msb, lsb, _ in fields:
        v |= RESET_FIELDS.get((name, fname), 0) << lsb
    return v


RESET = {a: _reset_value(n, f) for a, n, f in REGISTERS}

FREQ_REGS = {"rx": ("FRFH_RX", "FRFM_RX", "FRFL_RX"), "tx": ("FRFH_TX", "FRFM_TX", "FRFL_TX")}


class CtlError(Exception):
    """Usage error or refusal: exit code 2."""


class Refused(CtlError):
    pass


def field_mask(msb, lsb):
    return ((1 << (msb - lsb + 1)) - 1) << lsb


def decode(addr, value):
    """Return {field: value} for the named (non unused) fields of a register."""
    if addr not in BY_ADDR:
        return {}
    out = {}
    for fname, msb, lsb, _ in BY_ADDR[addr][2]:
        if fname != "unused":
            out[fname] = (value & field_mask(msb, lsb)) >> lsb
    return out


def resolve_reg(spec):
    """NAME or 0xADDR -> address."""
    s = spec.strip()
    if s.upper() in ADDR:
        return ADDR[s.upper()]
    try:
        a = int(s, 0)
    except ValueError:
        raise CtlError("unknown register %r" % spec)
    if not 0 <= a <= 0x7F:
        raise CtlError("address out of range: %r" % spec)
    return a


def resolve_field(spec):
    """NAME.FIELD -> (addr, name, (fname, msb, lsb, mode))."""
    if "." not in spec:
        raise CtlError("expected NAME.FIELD, got %r" % spec)
    rname, fname = spec.split(".", 1)
    if rname.upper() not in BY_NAME:
        raise CtlError("unknown register %r" % rname)
    addr, name, fields = BY_NAME[rname.upper()]
    for f in fields:
        if f[0] == fname.lower() and f[0] != "unused":
            return addr, name, f
    raise CtlError("unknown field %r in %s" % (fname, name))


def parse_int(s):
    try:
        return int(s, 0)
    except ValueError:
        raise CtlError("not a number: %r" % s)


# ---------------------------------------------------------------------------
# TX guard
# ---------------------------------------------------------------------------
def guard_reason(addr, value, allow_tx):
    """Reason string if writing `value` to `addr` is refused, else None."""
    if addr == ADDR["TXFE1"]:
        if (value >> 4) & 7 >= 4:
            return "TXFE1.tx_dac_gain >= 4 is a DAC test mode (always refused)"
        if not allow_tx and value & 0x7F:
            return "TXFE1 bits 6-0 must be 0 (lowest TX gain) without --allow-tx"
    if allow_tx:
        return None
    if addr == ADDR["MODE"]:
        if value & 0x04:
            return "MODE.tx_enable would be set; needs --allow-tx"
        if value & 0x08:
            return "MODE.driver_enable would be set; needs --allow-tx"
    if addr == ADDR["CK_SEL"]:
        if value & 0x08:
            return "CK_SEL.dig_loopback_en would be set; needs --allow-tx"
        if value & 0x04:
            return "CK_SEL.rf_loopback_en would be set; needs --allow-tx"
    return None


# ---------------------------------------------------------------------------
# Device access
# ---------------------------------------------------------------------------
class SxSpi:
    """Register access over a spidev-like object (xfer2)."""

    def __init__(self, spi):
        self.spi = spi

    def read(self, addr):
        return self.spi.xfer2([addr & 0x7F, 0x00])[1]

    def read_burst(self, addr, n):
        return list(self.spi.xfer2([addr & 0x7F] + [0] * n)[1:])

    def write(self, addr, value):
        self.spi.xfer2([0x80 | (addr & 0x7F), value & 0xFF])


class ResetModel:
    """Register file with datasheet reset values for --dry-run (no device)."""

    def __init__(self):
        self.regs = dict(RESET)

    def read(self, addr):
        return self.regs.get(addr, 0)

    def read_burst(self, addr, n):
        return [self.read(addr + i) for i in range(n)]

    def write(self, addr, value):
        self.regs[addr] = value & 0xFF


def open_spi(dev, speed_hz):
    import spidev  # lazy: not needed on the PC for tests
    bus, cs = [int(x) for x in dev.replace("/dev/spidev", "").split(".")]
    spi = spidev.SpiDev()
    spi.open(bus, cs)
    spi.mode = 0
    spi.max_speed_hz = speed_hz
    spi.bits_per_word = 8
    return spi


class GpioReset:
    """Drive the RESET line high via libgpiod v2, release to input."""

    def __init__(self, chip="/dev/gpiochip0", line=5):
        self.chip, self.line = chip, line

    def pulse(self, high_s=0.001):
        import gpiod  # lazy
        from gpiod.line import Direction, Value
        req = gpiod.request_lines(
            self.chip, consumer="sx1255_ctl",
            config={self.line: gpiod.LineSettings(direction=Direction.OUTPUT,
                                                  output_value=Value.ACTIVE)})
        try:
            time.sleep(high_s)
        finally:
            # back to input (high-Z) explicitly: a released line may otherwise keep its last output state (RESET high = chip held in reset)
            try:
                req.reconfigure_lines({self.line: gpiod.LineSettings(direction=Direction.INPUT)})
            finally:
                req.release()


class Ctl:
    def __init__(self, dev, allow_tx=False, dry_run=False):
        self.dev, self.allow_tx, self.dry_run = dev, allow_tx, dry_run
        self.writes = []

    def read(self, addr):
        return self.dev.read(addr)

    def write(self, addr, value):
        if addr not in BY_ADDR:
            raise Refused("write to unknown address 0x%02X refused" % addr)
        if all(f[3] == _RO for f in BY_ADDR[addr][2]):
            raise Refused("%s is read-only" % BY_ADDR[addr][1])
        if not 0 <= value <= 0xFF:
            raise CtlError("value out of range: %r" % value)
        why = guard_reason(addr, value, self.allow_tx)
        if why:
            raise Refused("refused by the TX guard: " + why)
        self.dev.write(addr, value)   # in dry-run this is the ResetModel
        self.writes.append({"addr": addr, "name": BY_ADDR[addr][1], "value": value})

    def set_field(self, addr, field, value):
        fname, msb, lsb, mode = field
        if mode == _RO:
            raise Refused("field %s is read-only" % fname)
        if value < 0 or value >> (msb - lsb + 1):
            raise CtlError("value %d does not fit field %s" % (value, fname))
        mask = field_mask(msb, lsb)
        new = (self.read(addr) & ~mask & 0xFF) | (value << lsb)
        self.write(addr, new)
        return new


# ---------------------------------------------------------------------------
# init-rx-b2
# ---------------------------------------------------------------------------
# IISM (0x12) = 0x22 = 0b0010_0010 (datasheet p. 36):
#   iism_rx_disable 0, iism_tx_disable 0, iism_mode = 10 (mode B2, I2S with I/Q
#   multiplexed on one line), iism_clk_div = 0010 (CLK_OUT = XTAL / 4 = 9.6 MHz
#   at 38.4 MHz).
# DIG_BRIDGE (0x13) = 0x2C = 0b0010_1100:
#   int_dec_mantisse 0 (first set, mant = 8), int_dec_m_parameter 0, n = 101 = 5,
#   IISM_truncation 1 (LSBs truncated, alignment on MSB), status flag 0.
#   Decimation = 8 * 3^0 * 2^5 = 256 -> fs = 38.4 MHz / 256 = 150 kS/s.
# Table 17 (first set, B2, p. 32): R = 256 with CLK_OUT = XTAL/4 gives 32 bits
# per sample, so one WS period = 64 BCLK = 9.6 MHz / 150 kHz: 32-bit slots.
INIT_IISM = 0x22
INIT_DIG_BRIDGE = 0x2C


def init_rx_b2(ctl):
    ctl.write(ADDR["MODE"], 0x01)                       # ref only while configuring
    ctl.write(ADDR["TXFE1"], 0x00)                      # lowest TX gain
    ctl.write(ADDR["IISM"], INIT_IISM)
    ctl.write(ADDR["DIG_BRIDGE"], INIT_DIG_BRIDGE)
    ctl.set_field(ADDR["RXFE1"], BY_NAME["RXFE1"][2][2], 0)   # rx_zin_200 = 0 (50 ohm)
    ctl.write(ADDR["MODE"], 0x03)                       # ref + rx, TX disabled


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def reg_info(addr, value):
    return {"addr": addr, "name": BY_ADDR[addr][1] if addr in BY_ADDR else None,
            "value": value, "fields": decode(addr, value)}


def cmd_freq(ctl, args, xosc_hz):
    if args.rx is None and args.tx is None:
        raise CtlError("freq needs --rx and/or --tx")
    res = {}
    for which, mhz in (("rx", args.rx), ("tx", args.tx)):
        if mhz is None:
            continue
        word = round(mhz * 1e6 * 2 ** 20 / xosc_hz)
        if not 0 <= word < 1 << 24:
            raise CtlError("frequency %s MHz out of range" % mhz)
        h, m, l = FREQ_REGS[which]
        for rn, v in zip((h, m, l), (word >> 16, (word >> 8) & 0xFF, word & 0xFF)):  # L last: latches
            ctl.write(ADDR[rn], v)
        res[which] = {"requested_mhz": mhz, "freq_rf": word, "regs": [word >> 16, (word >> 8) & 0xFF, word & 0xFF],
                      "actual_hz": xosc_hz * word / 2 ** 20}
    return res


def cmd_rwcheck(ctl):
    addr = ADDR["FRFM_RX"]   # latches only on FRFL_RX write: harmless
    old = ctl.read(addr)
    ok = True
    seen = []
    try:
        for pat in (0xA5, 0x5A):
            ctl.write(addr, pat)
            got = ctl.read(addr)
            seen.append({"pattern": pat, "read": got})
            ok = ok and got == pat
    finally:
        ctl.write(addr, old)
    restored = ctl.read(addr)
    return {"ok": ok and restored == old, "register": "FRFM_RX", "old": old, "tests": seen, "restored": restored}


def build_parser():
    p = argparse.ArgumentParser(description="SX1255 register tool")
    p.add_argument("--dev", default="/dev/spidev0.0")
    p.add_argument("--speed-hz", type=int, default=1000000)
    p.add_argument("--xosc-mhz", type=float, default=38.4)
    p.add_argument("--gpiochip", default="/dev/gpiochip0")
    p.add_argument("--reset-line", type=int, default=5)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--allow-tx", action="store_true")
    p.add_argument("--json", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("reset")
    sub.add_parser("dump")
    sub.add_parser("status")
    sub.add_parser("rwcheck")
    sub.add_parser("init-rx-b2")
    s = sub.add_parser("read")
    s.add_argument("reg")
    s = sub.add_parser("write")
    s.add_argument("reg")
    s.add_argument("value")
    s = sub.add_parser("set")
    s.add_argument("field")
    s.add_argument("value")
    s = sub.add_parser("freq")
    s.add_argument("--rx", type=float)
    s.add_argument("--tx", type=float)
    return p


def format_text(out):
    lines = []
    cmd = out["cmd"]
    for r in out.get("registers", []):
        fl = " ".join("%s=%d" % kv for kv in r["fields"].items())
        lines.append("0x%02X %-10s = 0x%02X  %s" % (r["addr"], r["name"] or "?", r["value"], fl))
    for k, f in out.get("freq", {}).items():
        lines.append("%s: freq_rf=0x%06X (regs %s) actual %.4f Hz" % (
            k, f["freq_rf"], " ".join("0x%02X" % x for x in f["regs"]), f["actual_hz"]))
    for w in out.get("writes", []):
        lines.append("%swrite 0x%02X %s <- 0x%02X" % ("[dry-run] " if out.get("dry_run") else "",
                                                       w["addr"], w["name"], w["value"]))
    if "ok" in out and cmd in ("rwcheck",):
        lines.append("rwcheck %s" % ("ok" if out["ok"] else "FAILED"))
    if cmd == "reset":
        lines.append("reset done" + (" (dry-run, line not touched)" if out.get("dry_run") else ""))
    return "\n".join(lines)


def run(args, spi=None, gpio=None):
    """Execute the parsed command; returns (result dict, exit code)."""
    xosc_hz = args.xosc_mhz * 1e6
    out = {"cmd": args.cmd, "dry_run": args.dry_run, "ok": True}
    if args.cmd == "reset":
        if not args.dry_run:
            (gpio or GpioReset(args.gpiochip, args.reset_line)).pulse()
            time.sleep(0.005)
        return out, 0
    if args.dry_run:
        dev = ResetModel()
    else:
        dev = SxSpi(spi if spi is not None else open_spi(args.dev, args.speed_hz))
    ctl = Ctl(dev, allow_tx=args.allow_tx, dry_run=args.dry_run)
    code = 0
    try:
        if args.cmd == "read":
            a = resolve_reg(args.reg)
            out["registers"] = [reg_info(a, ctl.read(a))]
        elif args.cmd == "write":
            ctl.write(resolve_reg(args.reg), parse_int(args.value))
        elif args.cmd == "set":
            a, _, f = resolve_field(args.field)
            ctl.set_field(a, f, parse_int(args.value))
        elif args.cmd == "dump":
            n = max(a for a, _, _ in REGISTERS) + 1
            vals = dev.read_burst(0, n)
            out["registers"] = [reg_info(a, vals[a]) for a in range(n)]
        elif args.cmd == "status":
            out["registers"] = [reg_info(ADDR["STAT"], ctl.read(ADDR["STAT"]))]
            out["status"] = out["registers"][0]["fields"]
        elif args.cmd == "freq":
            out["freq"] = cmd_freq(ctl, args, xosc_hz)
        elif args.cmd == "rwcheck":
            res = cmd_rwcheck(ctl)
            out.update(res)
            code = 0 if res["ok"] else 1
        elif args.cmd == "init-rx-b2":
            init_rx_b2(ctl)
    except CtlError as e:
        out["ok"] = False
        out["error"] = str(e)
        out["refused"] = isinstance(e, Refused)
        code = 2
    if ctl.writes:
        out["writes"] = ctl.writes
    if code:
        out["ok"] = False
    return out, code


def main(argv=None, spi=None, gpio=None, stdout=None):
    stdout = stdout or sys.stdout
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        out, code = run(args, spi=spi, gpio=gpio)
    except CtlError as e:
        out, code = {"cmd": args.cmd, "ok": False, "error": str(e), "dry_run": args.dry_run}, 2
    if args.json:
        print(json.dumps(out), file=stdout)
    else:
        txt = format_text(out)
        if txt:
            print(txt, file=stdout)
        if out.get("error"):
            print("error: " + out["error"], file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
