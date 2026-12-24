# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Pat's unanswered connect against the emulated ARDOP profile (task 0053 item 1a). Nothing transmits; run inside a loopback-only namespace:

    unshare -rn python3 analysis/pat_0053_connect.py --out analysis/results/pat_0053_connect [--waits 4 1.5] [--runs 2]

Per connect wait (Session.connect_wait_s): starts tools/ardop_pair.py (lossless, TEST1/TEST2, speed 1), a recording proxy (tools/tcp_trace.py) in front of
station TEST2, and `pat connect ardop:///TEST9` (calls TEST2, nobody answers: the radio ACKs each CONNECT_REQ, no CONNECT_ACK follows). Pat's
`ARQCALL TEST9 10` is sent as 10 attempts; the time is taken from the ARQCALL command to DISCONNECTED in the trace and as wall time of the pat process.
Never connects to the CMS: loopback only, test calls, no telnet alias used.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def trace_times(path):
    t_call = t_disc = None
    for ln in open(path):
        m = re.match(r"\s*([\d.]+) cmd\s+>.*ARQCALL TEST9", ln)
        if m and t_call is None:
            t_call = float(m.group(1))
        m = re.match(r"\s*([\d.]+) cmd\s+<.*DISCONNECTED", ln)
        if m and t_call is not None and t_disc is None:
            t_disc = float(m.group(1))
    return t_call, t_disc


def one(wait, out, tmp, run):
    pa, pb, tp = 8515 + 20 * run, 8525 + 20 * run, 8545 + 20 * run
    pair = subprocess.Popen([sys.executable, "tools/ardop_pair.py", "--port-a", str(pa), "--port-b", str(pb), "--lossless", "--mode", "64qam56",
                             "--connect-wait-s", str(wait)], cwd=ROOT, env=dict(os.environ, PYTHONPATH=ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    time.sleep(2)
    trace = os.path.join(out, f"trace_noanswer_wait{wait}_run{run}.txt")
    prox = subprocess.Popen([sys.executable, "tools/tcp_trace.py", "--listen", str(tp), "--target", str(pb), "--out", trace], cwd=ROOT)
    time.sleep(1)
    cfg = os.path.join(tmp, f"cfg{run}.json")
    json.dump({"mycall": "TEST2", "locator": "JN88", "ardop": {"addr": f"localhost:{tp}", "arq_bandwidth": {"Forced": False, "Max": 500}, "connect_requests": 10,
               "rig": "", "ptt_ctrl": False, "beacon_interval": 0, "cwid_enabled": False}, "http_addr": f"localhost:{8080 + run}", "version_reporting_disabled": True,
               "listen": [], "motd": [], "connect_aliases": {}, "service_codes": ["PUBLIC"], "auxiliary_addresses": [], "secure_login_password": "",
               "hamlib_rigs": {}}, open(cfg, "w"))
    t0 = time.time()
    r = subprocess.run(["pat", "--config", cfg, "--mbox", os.path.join(tmp, "mbox"), "--event-log", os.path.join(tmp, "ev.json"), "--log", os.path.join(tmp, "pat.log"),
                        "connect", "ardop:///TEST9"], input="\n", capture_output=True, text=True, timeout=120)
    wall = time.time() - t0
    time.sleep(0.5)
    prox.terminate()
    pair.terminate()
    prox.wait()
    pair.wait()
    t_call, t_disc = trace_times(trace)
    lines = (r.stdout + r.stderr).strip().splitlines()
    return {"connect_wait_s": wait, "pat_wall_s": round(wall, 2), "arqcall_to_disconnected_s": None if t_disc is None else round(t_disc - t_call, 2),
            "pat_last_lines": lines[-3:], "trace": os.path.basename(trace)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--waits", type=float, nargs="+", default=[4.0, 1.5])
    ap.add_argument("--runs", type=int, default=2)
    a = ap.parse_args()
    subprocess.run(["ip", "link", "set", "lo", "up"], check=False, capture_output=True)
    os.makedirs(a.out, exist_ok=True)
    res = []
    with tempfile.TemporaryDirectory() as tmp:
        for w in a.waits:
            for k in range(a.runs):
                res.append(one(w, a.out, tmp, k))
                print(res[-1], flush=True)
    json.dump({"what": "Pat v1.0.1 ARQCALL TEST9 10 against the emulator, nobody answers; the radio ACKs each CONNECT_REQ", "runs": res},
              open(os.path.join(a.out, "results.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
