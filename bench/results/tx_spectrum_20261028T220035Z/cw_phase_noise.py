# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
import json, signal, subprocess, sys, time
from pathlib import Path
import numpy as np
from bench.fsu import FSU, band_power_dbm
from bench.switch import loss_db
from bench import tx_spectrum_fsu as T
out = Path(sys.argv[1]); off = 10e3
f = FSU(); f.offset_for = lambda x: loss_db("fsu", x)
cmd = [sys.executable, "-m", "sounder.tx", "--transmit", "--conducted", "--path", "fsu", "--mode", "cw", "--cw-offset", "10000",
       "--gain", "52", "--rms-dbfs", "-12", "--duration", "900", "--yes"]
log = open(out / "tx_cw.log", "w")
p = subprocess.Popen(cmd, cwd=T.REPO, stdout=log, stderr=subprocess.STDOUT); time.sleep(20)
res = {"tx_cmd": cmd}
try:
    assert p.poll() is None
    for att in (20.0, 10.0):
        f.setup(T.FC + off, T.SPAN, T.RBW, T.VBW, T.POINTS, "RMS", T.SWEEP_S, att=att, ref=5.0, mode="WRIT", count=1)
        f.send("SENS:AVER:TYPE LIN"); f.send("TRIG:SOUR IMM"); f.send("SWE:EGAT OFF")
        fr, y, ov = T.sweep_trace(f, 30)
        np.savetxt(out / f"cw_att{att:g}.csv", np.c_[fr - T.FC - off, y], delimiter=",", header="offset_from_carrier_hz,dbm", comments="", fmt=["%.1f", "%.2f"])
        car = band_power_dbm(fr, y, T.RBW, T.FC + off - 2e3, T.FC + off + 2e3)
        w = {}
        for o in (40e3, 60e3, 80e3, 120e3):
            lo = band_power_dbm(fr, y, T.RBW, T.FC + off - o - 17e3, T.FC + off - o + 17e3) - car
            hi = band_power_dbm(fr, y, T.RBW, T.FC + off + o - 17e3, T.FC + off + o + 17e3) - car if o + 17e3 < T.SPAN / 2 else None
            w[f"{o/1e3:g}"] = {"lower_dbc_34k": lo, "upper_dbc_34k": hi, "lower_dbc_hz": lo - 10 * np.log10(34e3)}
        res[f"att{att:g}"] = {"carrier_dbm": car, "w34": w, "overload": ov}
        print(att, round(car, 2), {k: round(v["lower_dbc_34k"], 1) for k, v in w.items()}, {k: round(v["lower_dbc_hz"], 1) for k, v in w.items()}, flush=True)
finally:
    p.send_signal(signal.SIGTERM); p.wait(60)
    f.safe_input(); f.continuous(); f.close()
    (out / "cw_results.json").write_text(json.dumps(res, indent=1, default=str))
