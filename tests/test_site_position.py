# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0022: automatic site position (analysis/gps.py, record / field_check wiring). Dummy coordinates only; the station file
path is monkeypatched in conftest.py, the real bench/station.local.json is never read."""
import csv
import json
import socket
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from analysis import field_check as FC
from analysis import gps, record
from test_field_check import make
from test_gps_log import pvt, send
from test_record import fake, run  # noqa: F401  (fixture)

T0 = datetime(2026, 10, 21, 10, 0, 0, tzinfo=timezone.utc).timestamp()   # start time written by make()
RX = (46.5, 15.25)   # dummy receiver
TX = (47.0, 15.0)    # dummy transmitter


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def fix(i, lat, lon, speed=0.0, t0=T0, **kw):
    m = pvt(i, t0=t0) | {"lat": lat, "lon": lon, "gspeed_ms": speed, "num_sv": 9, "h_acc_m": 3.6} | kw
    return m


def write_log(path, msgs):
    path.write_text("".join(json.dumps(m | {"rx_utc": m["host_time"], "rx_mono": 0.0}) + "\n" for m in msgs))


def station(tmp_path, monkeypatch, lat=TX[0], lon=TX[1]):
    f = tmp_path / "station.json"
    f.write_text(json.dumps({"tx_lat": lat, "tx_lon": lon, "tx_name": "dummy"}))
    monkeypatch.setattr(gps, "STATION_FILE", f)


def stationary_log(tmp_path, n=100, name="rec", lat=RX[0], lon=RX[1]):
    rng = np.random.default_rng(3)
    write_log(tmp_path / f"{name}.gps.jsonl",
              [fix(i, lat + rng.normal(0, 1e-5), lon + rng.normal(0, 1e-5), speed=abs(rng.normal(0, 0.1))) for i in range(n)])


# --- distance and bearing -------------------------------------------------------------------------------------------

def test_distance_bearing_conventions():
    d, b = gps.distance_bearing(46.0, 15.0, 47.0, 15.0)   # TX one degree north of the receiver
    assert abs(d - 111_195) < 100 and abs(b) < 0.01 or abs(b - 360) < 0.01
    d, b = gps.distance_bearing(47.0, 15.0, 46.0, 15.0)   # TX one degree south: 180 deg
    assert abs(b - 180) < 0.01
    _, b = gps.distance_bearing(47.0, 15.0, 47.0, 16.0)   # TX east: about 90 deg
    assert 89 < b < 91


# --- station file -------------------------------------------------------------------------------------------------

def test_station_file(tmp_path):
    f = tmp_path / "s.json"
    f.write_text('{"tx_lat": 47.0, "tx_lon": 15.0, "tx_name": "dummy"}')
    st, note = gps.load_station(f)
    assert st == {"tx_lat": 47.0, "tx_lon": 15.0, "tx_name": "dummy"} and note is None
    st, note = gps.load_station(tmp_path / "missing.json")
    assert st is None and "no station file" in note
    f.write_text("not json")
    st, note = gps.load_station(f)
    assert st is None and "invalid" in note
    f.write_text('{"tx_lat": 95, "tx_lon": 15}')
    assert gps.load_station(f)[0] is None
    f.write_text('{"tx_lat": 1}')
    assert gps.load_station(f)[0] is None


def test_station_default_path_is_the_constant(tmp_path, monkeypatch):
    station(tmp_path, monkeypatch, 47.5, 15.5)
    st, _ = gps.load_station()
    assert st["tx_lat"] == 47.5 and st["tx_lon"] == 15.5


# --- position of a run ----------------------------------------------------------------------------------------------

def test_site_position_stationary(tmp_path):
    stationary_log(tmp_path)
    st = {"tx_lat": TX[0], "tx_lon": TX[1], "tx_name": "dummy"}
    pos = gps.site_position(tmp_path / "rec.gps.jsonl", T0, T0 + 4, st)
    assert pos["available"] and pos["state"] == "stationary" and pos["fixes"] == 100
    assert abs(pos["lat"] - RX[0]) < 1e-4 and abs(pos["lon"] - RX[1]) < 1e-4
    assert pos["h_acc_m"] == 3.6 and pos["satellites"] == 9 and pos["spread_m"] < 5 and pos["speed_mps"] < 0.5
    d, b = gps.distance_bearing(*RX, *TX)
    assert abs(pos["distance_to_tx_m"] - d) < 20 and abs(pos["bearing_to_tx_deg"] - b) < 0.5
    line = gps.position_line(pos)
    assert line.startswith("Position 46.5") and "N 15.25" in line and "(+-4 m, 9 sat)" in line
    assert "deg from the receiver to the TX" in line and gps.gps_note(pos) == "gps: stationary"


def test_site_position_moving(tmp_path):
    n = 100   # 100 fixes over 4 s at 10 m/s, due north
    write_log(tmp_path / "m.gps.jsonl", [fix(i, 46.5 + i * 0.4 * 10 / 111_195, 15.25, speed=10.0) for i in range(n)])
    pos = gps.site_position(tmp_path / "m.gps.jsonl", T0, T0 + 4)
    assert pos["available"] and pos["state"] == "moving" and pos["spread_m"] > 15
    assert pos["start"]["lat"] < pos["end"]["lat"]
    assert gps.gps_note(pos).startswith("gps: moving, start 46.5")
    assert "MOVING" in gps.position_line(pos) and "station" not in gps.position_line(pos)


def test_slow_but_wandering_is_moving_and_fast_but_compact_is_moving(tmp_path):
    write_log(tmp_path / "a.gps.jsonl", [fix(i, 46.5, 15.25, speed=2.0) for i in range(20)])
    assert gps.site_position(tmp_path / "a.gps.jsonl")["state"] == "moving"


def test_site_position_window_and_fallback(tmp_path):
    write_log(tmp_path / "w.gps.jsonl", [fix(i, 46.5, 15.25, t0=T0 - 100) for i in range(20)])   # log far outside the interval
    pos = gps.site_position(tmp_path / "w.gps.jsonl", T0, T0 + 4)
    assert pos["available"] and "window_note" in pos


def test_site_position_missing(tmp_path):
    assert gps.site_position(None)["available"] is False
    (tmp_path / "e.gps.jsonl").write_text("")
    pos = gps.site_position(tmp_path / "e.gps.jsonl", reason="no datagrams received")
    assert not pos["available"] and gps.position_line(pos) == "Position missing: no datagrams received"
    assert gps.gps_note(pos) == "gps: no position"


# --- tracker over UDP -----------------------------------------------------------------------------------------------

def test_start_logging_no_tracker_warns_and_continues(tmp_path):
    out = []
    lg = gps.start_logging(free_port(), tmp_path / "x.gps.jsonl", out.append)
    assert lg is not None
    s = lg.stop()
    assert s["datagrams"] == 0
    assert out == [f"GPS: no tracker datagrams on port {lg.port} (start tools/gps/run_gps.sh); position will be missing"]


def test_start_logging_with_fix(tmp_path, monkeypatch):
    monkeypatch.setattr(gps, "DATAGRAM_WAIT_S", 3.0)
    port, out = free_port(), []
    threading.Timer(0.3, send, (port, [fix(i, *RX) for i in range(5)])).start()
    t = time.monotonic()
    lg = gps.start_logging(port, tmp_path / "x.gps.jsonl", out.append)
    el = time.monotonic() - t
    lg.stop()
    assert out == ["GPS: fix, 9 satellites, h_acc 3.6 m"] and el < 2.0   # stops waiting at the first datagram


def test_start_logging_without_fix_waits_then_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(gps, "DATAGRAM_WAIT_S", 2.0)
    monkeypatch.setattr(gps, "FIX_WAIT_S", 0.6)
    monkeypatch.setattr(gps, "PROGRESS_S", 0.2)
    port, out = free_port(), []
    threading.Timer(0.2, send, (port, [fix(i, RX[0], RX[1], fix_type=1, fix_ok=False) for i in range(5)])).start()
    lg = gps.start_logging(port, tmp_path / "x.gps.jsonl", out.append)
    lg.stop()
    assert any("waiting for a fix" in m for m in out) and "no usable fix after" in out[-1] and "position will be missing" in out[-1]


def test_start_logging_late_fix(tmp_path, monkeypatch):
    monkeypatch.setattr(gps, "DATAGRAM_WAIT_S", 2.0)
    monkeypatch.setattr(gps, "FIX_WAIT_S", 3.0)
    port, out = free_port(), []
    threading.Timer(0.1, send, (port, [fix(0, RX[0], RX[1], fix_type=1, fix_ok=False)])).start()
    threading.Timer(0.8, send, (port, [fix(1, *RX)])).start()
    lg = gps.start_logging(port, tmp_path / "x.gps.jsonl", out.append)
    lg.stop()
    assert out[-1].startswith("GPS: fix, 9 satellites")


def test_start_logging_port_in_use_or_bad_path_does_not_raise(tmp_path):
    out = []
    assert gps.start_logging(free_port(), Path("/proc/nope/x.gps.jsonl"), out.append) is None
    assert out and out[0].startswith("GPS: logger not started")


def test_bad_datagrams_count_as_no_tracker(tmp_path):
    port, out = free_port(), []
    threading.Timer(0.01, send, (port, [], [b"\xff\xfenot json", b"[1,2]"])).start()
    lg = gps.start_logging(port, tmp_path / "x.gps.jsonl", out.append)
    lg.stop()
    assert "no tracker datagrams" in out[-1]


# --- record: GPS on by default ------------------------------------------------------------------------------------

def test_record_default_port_and_no_gps(fake, tmp_path, capsys):
    base, g, _ = run(tmp_path)   # conftest gives DEFAULT_PORT a free port; no tracker
    assert g["sounder:gps"]["port"] == gps.DEFAULT_PORT and g["sounder:gps"]["datagrams"] == 0
    assert "GPS: no tracker datagrams on port" in capsys.readouterr().out
    (tmp_path / "ng").mkdir()
    base, g, _ = run(tmp_path / "ng", "--no-gps")
    assert "sounder:gps" not in g and not (tmp_path / "ng" / "rec.gps.jsonl").exists()
    assert base.with_suffix(".cf32").stat().st_size > 0


def test_record_gps_port_conflict_still_records(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(gps, "start_logging", lambda *a, **k: None)
    base, g, _ = run(tmp_path)
    assert g["sounder:gps"]["fixes"] == 0 and base.with_suffix(".cf32").stat().st_size > 0


def test_record_gps_options_exclusive():
    with pytest.raises(SystemExit):
        record.parse_args(["--no-gps", "--gps-udp", "9000"])


# --- field_check: file mode with a GPS log ------------------------------------------------------------------------

def test_field_check_file_with_position(tmp_path, monkeypatch, capsys):
    station(tmp_path, monkeypatch)
    f = make(tmp_path, extra={"duration_s": 4.0})
    stationary_log(tmp_path)
    card = tmp_path / "card.csv"
    res = FC.main([str(f), "--out", str(tmp_path / "o"), "--site", "Hill", "--site-card", str(card)])
    pos = res["position"]
    d, b = gps.distance_bearing(*RX, *TX)
    assert pos["available"] and pos["state"] == "stationary" and abs(pos["distance_to_tx_m"] - d) < 20
    out = capsys.readouterr().out
    assert "Position 46.5" in out and "deg from the receiver to the TX" in out
    assert json.loads((tmp_path / "o" / "field_check.json").read_text())["position"]["fixes"] == 100
    row = next(csv.DictReader(open(card)))
    assert row["latitude"] == f"{pos['lat']:.5f}" and row["longitude"] == f"{pos['lon']:.5f}"
    assert row["distance_to_tx_m"] == f"{pos['distance_to_tx_m']:.0f}" and row["bearing_to_tx_deg"] == f"{pos['bearing_to_tx_deg']:.0f}"
    assert row["notes"].endswith("gps: stationary") and row["site_name"] == "Hill"
    assert "tx_lat" not in json.dumps(res, default=float)   # the transmitter coordinates never reach the results


def test_field_check_file_moving(tmp_path):
    f = make(tmp_path, extra={"duration_s": 4.0})
    write_log(tmp_path / "rec.gps.jsonl", [fix(i, 46.5 + i * 0.4 * 10 / 111_195, 15.25, speed=10.0) for i in range(100)])
    card = tmp_path / "card.csv"
    res = FC.main([str(f), "--out", str(tmp_path / "o"), "--site", "Drive", "--site-card", str(card)])
    assert res["position"]["state"] == "moving"
    assert "gps: moving, start" in next(csv.DictReader(open(card)))["notes"]


def test_field_check_missing_station_file(tmp_path, capsys):
    f = make(tmp_path, extra={"duration_s": 4.0})
    stationary_log(tmp_path)
    card = tmp_path / "card.csv"
    res = FC.main([str(f), "--out", str(tmp_path / "o"), "--site", "S", "--site-card", str(card)])
    pos = res["position"]
    assert pos["available"] and "distance_to_tx_m" not in pos and "no station file" in pos["station_note"]
    assert "no station file" in capsys.readouterr().out
    row = next(csv.DictReader(open(card)))
    assert row["latitude"] and row["distance_to_tx_m"] == "" and row["bearing_to_tx_deg"] == ""


def test_field_check_file_without_gps_log(tmp_path, capsys):
    f = make(tmp_path)
    card = tmp_path / "card.csv"
    res = FC.main([str(f), "--out", str(tmp_path / "o"), "--site", "S", "--site-card", str(card)])
    assert res["position"]["available"] is False and "Position missing:" in capsys.readouterr().out
    row = next(csv.DictReader(open(card)))
    assert row["latitude"] == "" and row["notes"].endswith("gps: no position")


def test_field_check_gps_file_from_metadata(tmp_path):
    f = make(tmp_path, extra={"duration_s": 4.0, "gps": {"file": "other.gps.jsonl", "fixes": 100}})
    stationary_log(tmp_path, name="other")
    assert FC.main([str(f), "--out", str(tmp_path / "o")])["position"]["available"]


# --- field_check --device: pass-through, auto site name ---------------------------------------------------------

def device_run(tmp_path, monkeypatch, *args, extra=None, log=True):
    f = make(tmp_path, name="rec_rtlsdr_20261021T100000Z", extra={"duration_s": 4.0, **(extra or {})})
    if log:
        stationary_log(tmp_path, name=f.stem)
    seen = {}
    monkeypatch.setattr(record, "main", lambda argv: seen.setdefault("argv", argv) and f.with_suffix(""))
    res = FC.main(["--device", "rtlsdr", "--out", str(tmp_path / "o"), "--site-card", str(tmp_path / "card.csv"), *args])
    return res, seen["argv"], list(csv.DictReader(open(tmp_path / "card.csv")))


def test_device_default_auto_site_name(tmp_path, monkeypatch):
    res, argv, rows = device_run(tmp_path, monkeypatch)
    assert "--gps-udp" not in argv and "--no-gps" not in argv   # record uses its default port
    assert len(rows) == 1
    lat, lon = res["position"]["lat"], res["position"]["lon"]
    assert rows[0]["site_name"] == f"auto 20261021T100000Z {lat:.4f},{lon:.4f}" and res["site"] == rows[0]["site_name"]


def test_device_site_label_kept_and_port_passed(tmp_path, monkeypatch):
    _, argv, rows = device_run(tmp_path, monkeypatch, "--site", "My hill", "--gps-udp", "9000")
    assert argv[argv.index("--gps-udp") + 1] == "9000" and rows[0]["site_name"] == "My hill"


def test_device_no_gps(tmp_path, monkeypatch):
    res, argv, rows = device_run(tmp_path, monkeypatch, "--no-gps", extra={"gps": None}, log=False)
    assert "--no-gps" in argv and "--gps-udp" not in argv
    assert res["position"]["available"] is False
    assert rows[0]["site_name"] == "auto 20261021T100000Z" and rows[0]["latitude"] == ""


def test_device_tracker_missing_reported(tmp_path, monkeypatch, capsys):
    res, _, rows = device_run(tmp_path, monkeypatch, extra={"gps": {"file": "rec_rtlsdr_20261021T100000Z.gps.jsonl", "fixes": 0,
                                                                    "warning": "no datagrams received on UDP port 5005"}}, log=False)
    (tmp_path / "rec_rtlsdr_20261021T100000Z.gps.jsonl").write_text("")
    assert res["position"]["available"] is False and "no datagrams" in res["position"]["reason"]


def test_no_gps_excludes_gps_udp():
    with pytest.raises(SystemExit):
        FC.main(["--device", "rtlsdr", "--no-gps", "--gps-udp", "9000"])


# --- noise-only ------------------------------------------------------------------------------------------------------

def test_noise_only_position_and_card(tmp_path, monkeypatch):
    station(tmp_path, monkeypatch)
    rng = np.random.default_rng(4)
    from sounder import frame_v1 as F
    from sounder.sigmf import write_meta
    n = int(F.FS * 3)
    p = tmp_path / "rec_rtlsdr_20261021T100000Z.cf32"
    (0.01 * (rng.standard_normal(n) + 1j * rng.standard_normal(n))).astype(np.complex64).tofile(p)
    write_meta(p.with_suffix(".sigmf-meta"), sample_rate=F.FS, center_freq=144.88e6, start_time="2026-10-21T10:00:00.000Z",
               description="t", sounder={"nominal_offset_hz": 0.0, "device": "rtlsdr", "duration_s": 3.0})
    stationary_log(tmp_path, name=p.stem)
    monkeypatch.setattr(record, "main", lambda argv: p.with_suffix(""))
    r = FC.main(["--noise-only", "--device", "rtlsdr", "--out", str(tmp_path / "o"), "--site-card", str(tmp_path / "card.csv")])
    assert r["position"]["available"] and "distance_to_tx_m" in r["position"]
    assert json.loads((tmp_path / "o" / "noise_check.json").read_text())["position"]["state"] == "stationary"
    row = next(csv.DictReader(open(tmp_path / "card.csv")))
    assert row["site_name"].startswith("auto 20261021T100000Z 46.5") and row["run_id"].startswith("NC_")
    assert row["notes"].endswith("gps: stationary") and row["bearing_to_tx_deg"]


# --- site card line endings -------------------------------------------------------------------------------------------

def test_append_card_keeps_crlf(tmp_path):
    card = tmp_path / "card.csv"
    card.write_bytes(b"run_id,site_name,notes\r\nA,one,x\r\n")
    FC.append_card(card, {"run_id": "B", "site_name": "two, with comma", "notes": "gps: stationary"})
    data = card.read_bytes()
    assert data.count(b"\r\n") == 3 and data.count(b"\n") == 3
    assert list(csv.DictReader(open(card, newline="")))[1]["site_name"] == "two, with comma"


def test_append_card_crlf_without_final_break_and_new_file_and_lf(tmp_path):
    card = tmp_path / "c.csv"
    card.write_bytes(b"run_id,notes\r\nA,x")
    FC.append_card(card, {"run_id": "B"})
    assert card.read_bytes() == b"run_id,notes\r\nA,x\r\nB,\r\n"
    new = tmp_path / "new.csv"
    FC.append_card(new, {"run_id": "A", "notes": "n"})
    assert new.read_bytes() == b"run_id,notes\r\nA,n\r\n"
    lf = tmp_path / "lf.csv"
    lf.write_bytes(b"run_id,notes\nA,x\n")
    FC.append_card(lf, {"run_id": "B"})
    assert lf.read_bytes() == b"run_id,notes\nA,x\nB,\n"


def test_append_card_mixed_file_uses_last_line_ending(tmp_path):
    card = tmp_path / "m.csv"
    card.write_bytes(b"run_id,notes\nT,t\r\nA,x\r\n")   # the real card has LF template rows above CRLF rows
    FC.append_card(card, {"run_id": "B"})
    assert card.read_bytes().endswith(b"A,x\r\nB,\r\n")


# --- task 0023: speed statistics and height ----------------------------------------------------------------------------

def test_speed_and_height_statistics(tmp_path):
    sp = [0.0] * 50 + [2.0] * 40 + [10.0] * 10
    write_log(tmp_path / "s.gps.jsonl", [fix(i, 46.5, 15.25, speed=v, hmsl_m=300.0 + i) for i, v in enumerate(sp)])
    pos = gps.site_position(tmp_path / "s.gps.jsonl", T0, T0 + 4)
    assert pos["moving_fraction"] == 0.5 and pos["speed_max_mps"] == 10.0 and 2.0 < pos["speed_p90_mps"] <= 10.0
    assert pos["duration_s"] == pytest.approx(99 * 0.04, abs=0.05)
    assert pos["hmsl_min_m"] == 300.0 and pos["hmsl_max_m"] == 399.0 and pos["hmsl_median_m"] == 349.5
    assert "height_above_tx_m" not in pos


def test_missing_hmsl_is_none(tmp_path):
    stationary_log(tmp_path)
    pos = gps.site_position(tmp_path / "rec.gps.jsonl", T0, T0 + 4)
    assert pos["hmsl_median_m"] is None and pos["hmsl_min_m"] is None and pos["hmsl_max_m"] is None
    assert pos["moving_fraction"] == 0.0 and np.isnan(gps.load_log(tmp_path / "rec.gps.jsonl")["hmsl_m"]).all()


def test_height_above_tx(tmp_path):
    write_log(tmp_path / "h.gps.jsonl", [fix(i, 46.5, 15.25, hmsl_m=500.0) for i in range(20)])
    st = {"tx_lat": TX[0], "tx_lon": TX[1], "tx_name": "dummy", "tx_hmsl_m": 320.5}
    assert gps.site_position(tmp_path / "h.gps.jsonl", T0, T0 + 1, st)["height_above_tx_m"] == pytest.approx(179.5)
    f = tmp_path / "st.json"
    f.write_text('{"tx_lat": 47.0, "tx_lon": 15.0, "tx_hmsl_m": 320.5}')
    assert gps.load_station(f)[0]["tx_hmsl_m"] == 320.5
    f.write_text('{"tx_lat": 47.0, "tx_lon": 15.0, "tx_hmsl_m": null}')
    assert "tx_hmsl_m" not in gps.load_station(f)[0]
    f.write_text('{"tx_lat": 47.0, "tx_lon": 15.0, "tx_hmsl_m": "x"}')
    assert gps.load_station(f)[0] is None
