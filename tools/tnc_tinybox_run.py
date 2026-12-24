# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Tinybox (external client, GPL-3.0, NOT part of this repository) against the emulated radio link of the TNC (task 0040 item 4).

    python3 tools/tnc_tinybox_run.py --kind agg --snr 20 --fd 5 --mode 6 --rate 0 --seeds 1 2 3 --out DIR

Starts per run: two KISS servers (A 8001, B 8011) over an emulated link, then TinyBox + tbclient through kisshub (A side: tbclient, B side:
mailbox), connects, saves an 8 kB mail, synchronises (the transfer), disconnects, and reports the seconds from the start of the sync until
the outbox is empty. The AX.25 values are the proposal of docs/tnc-tinybox-profile.md. Needs the Tinybox checkout (--tinybox, default
~/ext/Tinybox) and its virtual environment (--venv, default ~/ext/tinybox-venv); they are only run as programs, nothing is copied.
kind: old (tnc.links.emulated_pair: logistic PER, one frame per burst), single (tnc.radiolink, measured PER, one frame per burst, no radio
ACK), agg (aggregation + radio ACK, design ack rule), aggu (ack rule 'urgent'), auto (agg with the automatic rate controller, no --mode).
The run writes DIR/<kind>_<snr>_<fd>_<mode>_s<seed>/ with the logs, the link statistics (stats.json) and result.json; DIR/summary.json
collects all runs. Real time: a run takes 10-60 s.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

KISSHUB = "[tnc]\nprofile = generic\ntransport = tcp\nhost = 127.0.0.1\nport = {tnc}\n[kiss]\nair_baud = 57600\ntxdelay_ms = 100\nmax_lead_ms = 1500\nsend_params = no\n" \
          "[ax25]\npaclen = 256\nmaxframe = 7\nmaxframe_ext = 7\nt1_min_sec = 1.0\nt1_max_sec = 30.0\nt2_sec = 0.15\n[server]\nport = {srv}\n" \
          "[log]\nlevel = INFO\nfile = {d}/kisshub-{x}.log\nlinks_file = {d}/links-{x}.jsonl\n[update]\ncheck = no\n"
TBCLIENT = "[station]\nmycall = OE3TEC-2\n[tinybox]\ncall = OE3TEC-1\nauto_connect = no\n[radio]\ninterface = kiss\n[kiss]\nport = 8101\n[ax25]\nversion = 2.0\n" \
           "[web]\nhost = 127.0.0.1\nport = 7744\n[update]\ncheck = no\n"
TINYBOX = "[station]\nmailbox_call = OE3TEC-1\nsysop_call = OE3TEC\n[radio]\ninterface = kiss\n[kiss]\nport = 8111\n[ax25]\nversion = 2.0\nsrt_init_sec = 1.0\n" \
          "[telnet]\nenabled = yes\nport = 6300\n[update]\ncheck = no\n"


def serve(kind, snr, fd, mode, rate, seed, stats_path, limits=None):
    """Child process: the two servers over the emulated link; writes the link statistics every second."""
    from tnc import links, radiolink, server
    if kind == "old":
        la, lb = links.emulated_pair(snr_db=snr, fd_hz=fd, mode="QPSK 1/2", rate=0, seed=seed)
    else:
        kw = {"single": dict(aggregate=False, ack_policy="none"), "agg": dict(ack_policy="aggregated"), "aggu": dict(ack_policy="urgent"), "auto": {}}[kind]
        la, lb = radiolink.radio_pair(snr_db=snr, fd_hz=fd, mode=mode, rate=rate, seed=seed, **kw, **(limits or {}))
    server.TncServer(la, port=8001, poll_s=0.005).start()
    server.TncServer(lb, port=8011, poll_s=0.005).start()
    while True:
        time.sleep(1)
        st = {}
        for n, link in (("A", la), ("B", lb)):
            st[n] = dict(link.stats)
            if hasattr(link, "results"):
                st[n].update(exchanges_status={s: sum(r.status == s for r in link.results) for s in ("acked", "gave_up", "sent")},
                             retries_total=sum(r.retries for r in link.results))
        with open(stats_path, "w") as fh:
            json.dump(st, fh)


def api(path, data=None):
    req = urllib.request.Request("http://127.0.0.1:7744" + path, data=None if data is None else json.dumps(data).encode(),
                                 headers={"Content-Type": "application/json", "X-TBClient": "1"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read() or b"{}")
    except urllib.error.HTTPError as e:
        return {"http": e.code, "body": e.read().decode()[:200]}


def session(max_s=120.0):
    """connect, 8 kB mail, sync, disconnect (the scenario of task 0037); returns the sync time or None."""
    api("/api/connect", {"target": "OE3TEC-1", "ch": 1})
    for _ in range(30):
        time.sleep(0.5)
        if api("/api/state?ch=1")["state"] == "online":
            break
    body = ("The quick brown fox jumps over the lazy dog 0123456789. " * 200)[:8000]
    api("/api/mail/save", {"oid": None, "type": "P", "to": "OE3TEC", "subject": "kiss transfer", "body": body})
    t0 = time.time()
    api("/api/mail/sync", {"scope": "mail"})
    done = None
    for i in range(int(max_s / 0.5)):
        time.sleep(0.5)
        if api("/api/state?ch=1").get("mailbox", {}).get("outbox", 1) == 0 and i > 2:
            done = round(time.time() - t0, 1)
            break
    api("/api/disconnect", {"ch": 1})
    time.sleep(3)
    return done


def limits_of(a):
    """Burst limits given on the command line (none: the code defaults, ADR 0026); task 0045 uses 2048 B / 0.5 s to reproduce the runs of task 0040."""
    return {k: v for k, v in (("max_burst_bytes", a.max_burst_bytes), ("max_burst_airtime_s", a.max_burst_airtime_s)) if v is not None}


def one_run(a, seed, d):
    os.makedirs(d, exist_ok=True)
    for name, text in (("a-kisshub.conf", KISSHUB.format(tnc=8001, srv=8101, d=d, x="a")), ("b-kisshub.conf", KISSHUB.format(tnc=8011, srv=8111, d=d, x="b")),
                       ("tbclient.conf", TBCLIENT), ("tinybox.conf", TINYBOX)):
        with open(os.path.join(d, name), "w") as fh:
            fh.write(text)
    py = os.path.join(a.venv, "bin/python")
    out = lambda n: open(os.path.join(d, n), "w")                                    # noqa: E731
    procs = [subprocess.Popen([sys.executable, __file__, "--serve", a.kind, str(a.snr), str(a.fd), str(a.mode), str(a.rate), str(seed), os.path.join(d, "stats.json"), json.dumps(limits_of(a))],
                              stdout=out("pair.log"), stderr=subprocess.STDOUT)]
    time.sleep(1.5)
    for mod, conf, log in (("kisshub", "b-kisshub.conf", "kh-b.out"), ("tinybox", "tinybox.conf", "tinybox.out"), ("kisshub", "a-kisshub.conf", "kh-a.out")):
        procs.append(subprocess.Popen([py, "-m", mod, "-c", os.path.join(d, conf)], cwd=a.tinybox, stdout=out(log), stderr=subprocess.STDOUT))
    time.sleep(3)
    procs.append(subprocess.Popen([py, "-m", "tbclient", "-c", os.path.join(d, "tbclient.conf")], cwd=a.tinybox, stdout=out("tbclient.out"), stderr=subprocess.STDOUT))
    time.sleep(3)
    try:
        t = session()
        time.sleep(1.2)
        stats = json.load(open(os.path.join(d, "stats.json"))) if os.path.exists(os.path.join(d, "stats.json")) else {}
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
    return dict(kind=a.kind, snr=a.snr, fd=a.fd, mode=a.mode, rate=a.rate, seed=seed, limits=limits_of(a), sync_s=t, stats=stats)


def main(argv=None):
    if argv is None and len(sys.argv) > 1 and sys.argv[1] == "--serve":
        k, snr, fd, mode, rate, seed, path = sys.argv[2:9]
        lim = json.loads(sys.argv[9]) if len(sys.argv) > 9 else None
        serve(k, float(snr), float(fd), None if mode == "None" else int(mode), None if rate == "None" else int(rate), int(seed), path, lim)
        return None
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kind", choices=["old", "single", "agg", "aggu", "auto"], required=True)
    ap.add_argument("--snr", type=float, default=22.0, help="SNR in 34 kHz (old: Es/N0) in dB")
    ap.add_argument("--fd", type=float, default=5.0, help="Doppler spread of the Rayleigh fading in Hz (0: none)")
    ap.add_argument("--mode", type=int, default=None, help="fixed ladder mode index (default: automatic; old: always QPSK 1/2)")
    ap.add_argument("--rate", type=int, default=None, help="fixed rate index 0-2 (default 0 when --mode is given)")
    ap.add_argument("--max-burst-bytes", type=int, default=None, help="burst limit in bytes (default: tnc.limits default)")
    ap.add_argument("--max-burst-airtime-s", type=float, default=None, help="burst limit in seconds of air time (default: tnc.limits default)")
    ap.add_argument("--seeds", type=int, nargs="+", default=[1])
    ap.add_argument("--out", required=True)
    ap.add_argument("--tinybox", default=os.path.expanduser("~/ext/Tinybox"))
    ap.add_argument("--venv", default=os.path.expanduser("~/ext/tinybox-venv"))
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    runs = []
    for seed in a.seeds:
        d = os.path.join(a.out, f"{a.kind}_{a.snr:g}_{a.fd:g}_{a.mode}_s{seed}")
        for attempt in range(3):                      # the first connect sometimes finds the processes not ready: try again
            r = one_run(a, seed, d)
            if r["sync_s"] is not None:
                break
            r["attempt_failed"] = attempt + 1
        runs.append(r)
        json.dump(r, open(os.path.join(d, "result.json"), "w"))
        print(json.dumps({k: r[k] for k in ("kind", "snr", "fd", "mode", "seed", "sync_s")}), flush=True)
    summ = os.path.join(a.out, "summary.json")
    old = json.load(open(summ)) if os.path.exists(summ) else []
    json.dump(old + runs, open(summ, "w"), indent=1)
    return runs


if __name__ == "__main__":
    main()
