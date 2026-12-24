# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""R&S FSU26 over LAN (PyVISA, VXI-11). Commands from a reference script (not published) and bench/fsu-scpi-notes.md (checked in the manual)."""
import time

import numpy as np
import pyvisa

DEFAULT_IP = "192.168.10.10"
SAFE_ATT_DB = 20.0  # first-contact settings for the Lime directly at the input (CLAUDE.md)
SAFE_REF_DBM = 10.0


class FSU:
    def __init__(self, ip=DEFAULT_IP, timeout_ms=30_000):
        self.rm = pyvisa.ResourceManager("@py")
        self.inst = self.rm.open_resource(f"TCPIP::{ip}::INSTR")
        self.inst.timeout = timeout_ms
        self.idn = self.query("*IDN?")
        self.offset_for = lambda freq: 0.0  # level offset per centre frequency (switch loss), see setup()

    def send(self, cmd):
        """Write a command and wait for completion."""
        self.inst.write(cmd)
        self.inst.query("*OPC?")

    def query(self, q):
        return self.inst.query(q).strip()

    def close(self):
        self.inst.close()
        self.rm.close()

    def safe_input(self, att=SAFE_ATT_DB, ref=SAFE_REF_DBM):
        self.send("INP:ATT:AUTO OFF")
        self.send(f"INP:ATT {att}")
        self.send(f"DISP:TRAC:Y:RLEV {ref}")
        self.send("INP:GAIN:STAT OFF")

    def setup(self, center, span, rbw, vbw=None, points=1251, detector="RMS", sweep_time=None,
              att=SAFE_ATT_DB, ref=SAFE_REF_DBM, mode="WRIT", count=1, level_offset=None):
        """level_offset (dB) is added to every reading, i.e. the insertion loss of the switch path in front of the
        FSU; default self.offset_for(center)."""
        self.send("SYST:DISP:UPD ON")
        off = self.offset_for(center) if level_offset is None else level_offset
        self.send(f"DISP:TRAC:Y:RLEV:OFFS {off:.2f}dB")
        self.safe_input(att, ref)
        self.send(f"FREQ:CENT {center:.0f}")
        self.send(f"FREQ:SPAN {span:.0f}")
        self.send(f"BAND {rbw:.0f}")
        self.send(f"BAND:VID {vbw or 3 * rbw:.0f}")
        self.send(f"SWE:POIN {points}")
        self.send(f"DET {detector}")
        self.send("SWE:TIME:AUTO ON" if sweep_time is None else f"SWE:TIME {sweep_time}")
        self.send(f"SWE:COUN {count}")
        self.send(f"DISP:TRAC1:MODE {mode}")

    def settings(self):
        q = {"center": "FREQ:CENT?", "span": "FREQ:SPAN?", "rbw": "BAND?", "vbw": "BAND:VID?", "points": "SWE:POIN?",
             "sweep_time": "SWE:TIME?", "att": "INP:ATT?", "ref": "DISP:TRAC:Y:RLEV?", "level_offset": "DISP:TRAC:Y:RLEV:OFFS?", "detector": "DET?",
             "trace_mode": "DISP:TRAC1:MODE?", "count": "SWE:COUN?", "ref_osc": "SENS:ROSC:SOUR?"}
        return {k: self.query(v) for k, v in q.items()}

    def single(self, timeout_ms=600_000):
        """One complete measurement (SWE:COUN sweeps) in single-sweep mode."""
        self.send("INIT:CONT OFF")
        old = self.inst.timeout
        self.inst.timeout = timeout_ms
        try:
            self.send("INIT;*WAI")
        finally:
            self.inst.timeout = old

    def continuous(self):
        self.send("INIT:CONT ON")

    def restart_maxhold(self):
        self.send("DISP:TRAC1:MODE WRIT")
        self.send("DISP:TRAC1:MODE MAXH")

    def trace(self):
        old = self.inst.timeout
        self.inst.timeout = 120_000
        y = np.array(self.query("TRAC? TRACE1").split(","), float)
        self.inst.timeout = old
        f = np.linspace(float(self.query("FREQ:STAR?")), float(self.query("FREQ:STOP?")), len(y))
        return f, y

    def peak(self):
        self.send("CALC:MARK ON")
        self.send("CALC:MARK:MAX")
        return float(self.query("CALC:MARK:X?")), float(self.query("CALC:MARK:Y?"))

    def count(self, resolution=1):
        """Marker-1 frequency counter on the highest peak (needs a fresh sweep after switching on)."""
        self.send("CALC:MARK ON")
        self.send("CALC:MARK:COUN ON")
        self.send(f"CALC:MARK:COUN:RES {resolution}")
        self.single()
        self.send("CALC:MARK:MAX")
        self.single()  # count on the peak found in the previous sweep (the first reading was stale otherwise)
        f = float(self.query("CALC:MARK:COUN:FREQ?"))
        self.send("CALC:MARK:COUN OFF")
        return f

    def overload(self):
        """STAT:QUES:POW:COND? bits: 0 RF overload, 2 IF overload, 3 overload trace, 7 input protection."""
        v = int(self.query("STAT:QUES:POW:COND?"))
        return {"rf": bool(v & 1), "if": bool(v & 4), "trace": bool(v & 8), "input_protection": bool(v & 128), "raw": v}


def band_power_dbm(f, y_dbm, rbw, lo, hi, nbw_factor=1.0):
    """Integrate an RMS-detector trace between lo and hi: sum of bin powers times bin spacing / noise bandwidth."""
    df = f[1] - f[0]
    sel = (f >= lo) & (f <= hi)
    p = np.sum(10 ** (y_dbm[sel] / 10)) * df / (rbw * nbw_factor)
    return 10 * np.log10(p)


def obw_hz(f, y_dbm, fraction=0.99):
    p = 10 ** (y_dbm / 10)
    c = np.cumsum(p) / p.sum()
    return np.interp(1 - (1 - fraction) / 2, c, f) - np.interp((1 - fraction) / 2, c, f)


def wait(seconds):
    time.sleep(seconds)
