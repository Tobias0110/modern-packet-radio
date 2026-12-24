# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""tools/gps/gps_log.py against a local UDP sender: all datagrams, missing ones, no tracker, clock offset."""
import json
import socket
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools" / "gps"))
import gps_log  # noqa: E402


def pvt(i, t0=1_760_000_000.0, fix=3, valid_time=True, host_ahead=0.0):
    t = t0 + 0.04 * i
    from datetime import datetime, timezone
    return {"type": "pvt", "host_time": round(t + host_ahead, 3), "itow_ms": 100000 + 40 * i,
            "utc": datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds") if valid_time else None,
            "valid_date": valid_time, "valid_time": valid_time, "fix_type": fix, "fix_ok": fix >= 2, "num_sv": 9,
            "lat": 48.2, "lon": 16.3, "gspeed_ms": 1.5, "heading_deg": 90.0, "h_acc_m": 2.0, "s_acc_ms": 0.1}


def send(port, msgs, raw=()):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for m in msgs:
        s.sendto(json.dumps(m).encode(), ("127.0.0.1", port))
        time.sleep(0.002)
    for r in raw:
        s.sendto(r, ("127.0.0.1", port))
    s.close()
    time.sleep(0.3)


def lines(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()]


def test_logs_everything_with_host_times(tmp_path):
    lg = gps_log.GpsLogger(0, tmp_path / "a.gps.jsonl", host="127.0.0.1").start()
    t_before = time.time()
    send(lg.port, [pvt(i, t0=t_before) for i in range(50)], raw=[b"not json"])
    s = lg.stop()
    ls = lines(tmp_path / "a.gps.jsonl")
    assert len(ls) == 51 and ls[-1]["raw"] == "not json"
    assert all("rx_utc" in x and "rx_mono" in x for x in ls)
    assert ls[10]["gspeed_ms"] == 1.5 and ls[10]["rx_mono"] > ls[0]["rx_mono"]
    assert s["pvt"] == 50 and s["fixes"] == 50 and s["gaps"] == 0 and s["missing_datagrams"] == 0
    assert s["interval_s"] == pytest.approx(0.04)
    assert s["warning"] is None and s["file"] == "a.gps.jsonl"


def test_gaps_counted_from_itow(tmp_path):
    lg = gps_log.GpsLogger(0, tmp_path / "g.jsonl", host="127.0.0.1").start()
    ids = [i for i in range(60) if i not in (10, 11, 12, 30)]
    send(lg.port, [pvt(i) for i in ids])
    s = lg.stop()
    assert s["gaps"] == 2 and s["missing_datagrams"] == 4
    assert s["max_gap_s"] == pytest.approx(0.16)
    assert "gaps" in s["warning"]


def test_no_tracker_warns_and_continues(tmp_path):
    lg = gps_log.GpsLogger(0, tmp_path / "n.jsonl", host="127.0.0.1").start()
    time.sleep(0.3)
    s = lg.stop()
    assert s["datagrams"] == 0 and s["fixes"] == 0 and s["offset_s"] is None
    assert "no datagrams" in s["warning"]
    assert (tmp_path / "n.jsonl").read_text() == ""


def test_no_fix_is_reported(tmp_path):
    lg = gps_log.GpsLogger(0, tmp_path / "f.jsonl", host="127.0.0.1").start()
    send(lg.port, [pvt(i, fix=0, valid_time=False) for i in range(10)])
    s = lg.stop()
    assert s["pvt"] == 10 and s["fixes"] == 0 and s["offset_s"] is None and "no valid fix" in s["warning"]


def test_clock_offset_estimate(tmp_path):
    """Host clock 2.5 s ahead of the module's UTC: GPS minus host = -2.5 s (plus a few ms of latency)."""
    lg = gps_log.GpsLogger(0, tmp_path / "o.jsonl", host="127.0.0.1").start()
    now = time.time() - 2.5
    send(lg.port, [pvt(i, t0=now + 0.002 * i - 0.04 * i) for i in range(40)])  # module time lags the host by 2.5 s
    s = lg.stop()
    assert s["offset_s"] == pytest.approx(-2.5, abs=0.3) and s["offset_n"] == 40
    assert "host clock differs" in s["warning"]


def test_cli(tmp_path, capsys):
    import threading
    th = threading.Timer(0.3, lambda: send(5057, [pvt(i) for i in range(5)]))
    th.start()
    assert gps_log.main(["--port", "5057", "--out", str(tmp_path / "c.jsonl"), "--duration", "1"]) == 0
    th.join()
    assert json.loads(capsys.readouterr().out)["fixes"] == 5
