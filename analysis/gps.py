# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""GPS log (tools/gps/gps_log.py, JSON lines) for the analysis (task 0015): reduced fields, interpolation to frame
times, distance / bearing, speed bins and the expected Doppler.

    log = load_log("run.gps.jsonl")            arrays t_utc, lat, lon, speed_mps, heading_deg, fix, nsat, hacc_m, sacc_mps
    g = at_times(log, t_utc_of_frames)         same fields interpolated; NaN outside the log or across gaps > 2 s

Time: GPS UTC (module time stamp) when it is valid, else the host receive time of the datagram (a note is added to
log["notes"]). Heading is the heading of motion (module value, meaningless below about 1 m/s).
"""
import json
import sys
import time
from pathlib import Path

import numpy as np

C_LIGHT = 299_792_458.0
FREQ_HZ = 144.88e6
GAP_S = 2.0
FIELDS = ("lat", "lon", "speed_mps", "heading_deg", "fix", "nsat", "hacc_m", "sacc_mps")
EXTRA = ("hmsl_m",)         # kept in the log but not interpolated by at_times
EARTH_R = 6_371_000.0
REPO = Path(__file__).resolve().parent.parent
STATION_FILE = REPO / "bench" / "station.local.json"   # untracked: transmitter position (tests monkeypatch this path)
DEFAULT_PORT = 5005          # the tracker's default UDP port (tools/gps/gps_tracker.py)
DATAGRAM_WAIT_S = 5.0        # wait for the first tracker datagram at the start of a run
FIX_WAIT_S = 30.0            # tracker running but no usable fix yet: wait this long
PROGRESS_S = 5.0             # progress line interval while waiting for a fix
POLL_S = 0.1
STATIONARY_SPEED_MPS = 1.0   # median ground speed below this ...
STATIONARY_SPREAD_M = 15.0   # ... and 5-95 % spread of the fixes below this: stationary
BINS = ("stationary", "<=30 km/h", "30-60 km/h", ">60 km/h")


def _utc(s):
    from datetime import datetime
    try:
        return datetime.fromisoformat(s).timestamp() if s else None
    except ValueError:
        return None


def load_log(path, decimate=1):
    """Read a .gps.jsonl file. Drops datagrams that are not NAV-PVT, without a valid fix (fix type 2, 3, 4 and fix_ok)
    or without position. decimate=N keeps every N-th fix (25 Hz -> 25/N Hz). Returns a dict of numpy arrays (sorted by
    time) plus "notes" (list of str); arrays are empty when there is no fix."""
    cols = {k: [] for k in ("t_utc",) + FIELDS + EXTRA}
    n_host = n_total = 0
    for line in Path(path).read_text().splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if "itow_ms" not in m or not m.get("fix_ok") or m.get("fix_type") not in (2, 3, 4) or m.get("lat") is None:
            continue
        n_total += 1
        t = _utc(m.get("utc")) if m.get("valid_time") else None
        if t is None:
            t = m.get("rx_utc")
            n_host += 1
        if t is None:
            continue
        cols["t_utc"].append(t)
        cols["lat"].append(m["lat"])
        cols["lon"].append(m["lon"])
        cols["speed_mps"].append(m.get("gspeed_ms", np.nan))
        cols["heading_deg"].append(m.get("heading_deg", np.nan))
        cols["fix"].append(m["fix_type"])
        cols["nsat"].append(m.get("num_sv", 0))
        cols["hacc_m"].append(m.get("h_acc_m", np.nan))
        cols["sacc_mps"].append(m.get("s_acc_ms", np.nan))
        cols["hmsl_m"].append(m.get("hmsl_m", np.nan))
    log = {k: np.array(v, float) for k, v in cols.items()}
    order = np.argsort(log["t_utc"], kind="stable")
    log = {k: v[order][::max(1, int(decimate))] for k, v in log.items()}
    notes = []
    if n_host:
        notes.append(f"{n_host} of {n_total} fixes have no valid GPS time: host receive time used")
    if not n_total:
        notes.append("no valid fixes in the log")
    log["notes"] = notes
    return log


def at_times(log, t_utc):
    """Log fields at the times t_utc (POSIX s): linear interpolation, heading on the circle, fix type and satellites
    from the poorer neighbour. NaN outside the log and between samples more than 2 s apart."""
    t = np.atleast_1d(np.asarray(t_utc, float))
    out = {k: np.full(t.shape, np.nan) for k in FIELDS}
    tl = log["t_utc"]
    if len(tl) == 0:
        return out
    i = np.searchsorted(tl, t, side="right") - 1
    ok = (t >= tl[0]) & (t <= tl[-1])
    i0 = np.clip(i, 0, len(tl) - 1)
    i1 = np.clip(i0 + 1, 0, len(tl) - 1)
    dt = tl[i1] - tl[i0]
    ok &= dt <= GAP_S
    w = np.where(dt > 0, (t - tl[i0]) / np.where(dt > 0, dt, 1), 0.0)
    for k in ("lat", "lon", "speed_mps", "hacc_m", "sacc_mps"):
        v = log[k]
        out[k] = v[i0] * (1 - w) + v[i1] * w
    h = np.deg2rad(log["heading_deg"])
    s = np.sin(h[i0]) * (1 - w) + np.sin(h[i1]) * w
    c = np.cos(h[i0]) * (1 - w) + np.cos(h[i1]) * w
    out["heading_deg"] = np.rad2deg(np.arctan2(s, c)) % 360.0
    out["fix"] = np.minimum(log["fix"][i0], log["fix"][i1])
    out["nsat"] = np.minimum(log["nsat"][i0], log["nsat"][i1])
    for k in FIELDS:
        out[k] = np.where(ok, out[k], np.nan)
    return out


def distance_bearing(lat, lon, lat0, lon0):
    """Great-circle distance (m, haversine, R = 6371 km) from (lat, lon) to (lat0, lon0) and the initial bearing
    (deg from north, clockwise) from the point towards (lat0, lon0). Arrays allowed."""
    p1, p2 = np.deg2rad(np.asarray(lat, float)), np.deg2rad(float(lat0))
    dl = np.deg2rad(float(lon0) - np.asarray(lon, float))
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    dist = 2 * EARTH_R * np.arcsin(np.sqrt(np.clip(a, 0, 1)))
    y = np.sin(dl) * np.cos(p2)
    x = np.cos(p1) * np.sin(p2) - np.sin(p1) * np.cos(p2) * np.cos(dl)
    return dist, np.rad2deg(np.arctan2(y, x)) % 360.0


def speed_bin(speed_mps):
    """Label per speed: "stationary" (< 1 m/s), "<=30 km/h", "30-60 km/h", ">60 km/h"; "" for NaN. Scalar in, str out."""
    v = np.atleast_1d(np.asarray(speed_mps, float))
    kmh = np.round(v * 3.6, 6)
    lab = np.where(v < 1.0, BINS[0], np.where(kmh <= 30, BINS[1], np.where(kmh <= 60, BINS[2], BINS[3])))
    lab = np.where(np.isnan(v), "", lab).astype(object)
    return str(lab[0]) if np.ndim(speed_mps) == 0 else lab


def expected_doppler_hz(speed_mps, heading_deg=None, bearing_to_tx_deg=None, freq_hz=FREQ_HZ):
    """Maximum Doppler shift v / lambda (Hz, lambda = c / freq_hz; 13.4 Hz at 100 km/h and 144.88 MHz). With heading
    and bearing to the transmitter: the signed shift of the direct path v / lambda * cos(heading - bearing)
    (positive = approaching)."""
    f = np.asarray(speed_mps, float) * freq_hz / C_LIGHT
    if heading_deg is None or bearing_to_tx_deg is None:
        return f
    return f * np.cos(np.deg2rad(np.asarray(heading_deg, float) - np.asarray(bearing_to_tx_deg, float)))


def annotate_frames(frames, t0_utc, log, tx=None):
    """Add utc_s, lat, lon, speed_mps, heading_deg, gps_fix, speed_bin (and dist_tx_m, bearing_tx_deg when tx =
    (lat, lon) is given) to the per-frame dicts in place; frame UTC = t0_utc + t_s. Returns the frames."""
    t = t0_utc + np.array([f["t_s"] for f in frames])
    g = at_times(log, t)
    d = b = None
    if tx is not None:
        d, b = distance_bearing(g["lat"], g["lon"], *tx)
    bins = speed_bin(g["speed_mps"])
    for j, f in enumerate(frames):
        f.update(utc_s=float(t[j]), lat=g["lat"][j], lon=g["lon"][j], speed_mps=g["speed_mps"][j],
                 heading_deg=g["heading_deg"][j], gps_fix=g["fix"][j], speed_bin=bins[j])
        if tx is not None:
            f.update(dist_tx_m=d[j], bearing_tx_deg=b[j])
    return frames


def summary_section(frames, log=None, tx=None):
    """"gps" section of summary.json from annotated frames: speed statistics, frames per speed bin."""
    v = np.array([f["speed_mps"] for f in frames], float)
    ok = np.isfinite(v)
    out = {"frames_with_gps": int(ok.sum()), "frames": len(frames),
           "frames_per_speed_bin": {b: int(sum(f["speed_bin"] == b for f in frames)) for b in BINS}}
    if ok.any():
        out["speed_kmh"] = {"mean": float(v[ok].mean() * 3.6), "max": float(v[ok].max() * 3.6),
                            **{f"p{p}": float(np.percentile(v[ok], p) * 3.6) for p in (5, 50, 95)}}
        out["max_doppler_hz_at_max_speed"] = float(expected_doppler_hz(v[ok].max()))
    if tx is not None:
        out["tx_position"] = list(tx)
        dd = np.array([f["dist_tx_m"] for f in frames], float)
        if np.isfinite(dd).any():
            out["dist_tx_m"] = {"min": float(np.nanmin(dd)), "median": float(np.nanmedian(dd)), "max": float(np.nanmax(dd))}
    if log is not None:
        out["log_fixes"] = int(len(log["t_utc"]))
        out["notes"] = list(log["notes"])
    return out


# --- task 0022: position of a field run -------------------------------------------------------------------------

def load_station(path=None):
    """Transmitter position from the untracked station file (default STATION_FILE, JSON {"tx_lat", "tx_lon", "tx_name", optional
    "tx_hmsl_m"}). Returns (station dict with floats tx_lat, tx_lon, str tx_name and, when given, float tx_hmsl_m, None) or (None, note) when the file is missing or invalid.
    Never raises."""
    path = Path(path) if path is not None else Path(STATION_FILE)
    if not path.exists():
        return None, f"no station file {path.name} (copy bench/station.example.json and enter the transmitter position): no distance"
    try:
        d = json.loads(path.read_text())
        lat, lon = float(d["tx_lat"]), float(d["tx_lon"])
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("out of range")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        return None, f"station file {path.name} is invalid ({type(exc).__name__}): no distance"
    st = {"tx_lat": lat, "tx_lon": lon, "tx_name": str(d.get("tx_name", ""))}
    try:
        if d.get("tx_hmsl_m") is not None:
            st["tx_hmsl_m"] = float(d["tx_hmsl_m"])
    except (ValueError, TypeError):
        return None, f"station file {path.name} is invalid (tx_hmsl_m): no distance"
    return st, None


def _logger_class():
    tools = str(REPO / "tools" / "gps")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import gps_log
    return gps_log.GpsLogger, gps_log.is_fix


def _tracker_state(msgs, is_fix):
    pvt = [m for m in list(msgs) if "itow_ms" in m]
    fixes = [m for m in pvt if is_fix(m) and m.get("lat") is not None]
    return len(pvt), fixes


def start_logging(port, path, say=print):
    """Start a GpsLogger on `port` writing to `path` and wait for the tracker (task 0022). Up to DATAGRAM_WAIT_S for the first
    datagram; when datagrams come without a usable fix, up to FIX_WAIT_S for one (progress lines). Prints what it finds. Never
    raises and never stops the run: returns the running logger, or None when it could not be started."""
    try:
        cls, is_fix = _logger_class()
        lg = cls(port, path).start()
    except Exception as exc:  # noqa: BLE001  port in use, no permission, import problem: the run goes on without GPS
        say(f"GPS: logger not started on port {port} ({exc}); position will be missing")
        return None
    try:
        t0 = time.monotonic()
        while time.monotonic() - t0 < DATAGRAM_WAIT_S and not _tracker_state(lg.msgs, is_fix)[0]:
            time.sleep(POLL_S)
        n, fixes = _tracker_state(lg.msgs, is_fix)
        if not n:
            say(f"GPS: no tracker datagrams on port {port} (start tools/gps/run_gps.sh); position will be missing")
            return lg
        t1, last = time.monotonic(), 0.0
        while not fixes and time.monotonic() - t1 < FIX_WAIT_S:
            time.sleep(POLL_S)
            n, fixes = _tracker_state(lg.msgs, is_fix)
            el = time.monotonic() - t1
            if not fixes and el - last >= PROGRESS_S:
                last = el
                nsv = (list(lg.msgs) or [{}])[-1].get("num_sv", "?")
                say(f"GPS: tracker running, waiting for a fix ({el:.0f} s of {FIX_WAIT_S:.0f} s, {nsv} satellites)")
        if fixes:
            m = fixes[-1]
            say(f"GPS: fix, {m.get('num_sv', '?')} satellites, h_acc {m.get('h_acc_m', float('nan')):.1f} m")
        else:
            say(f"GPS: tracker datagrams on port {port} but no usable fix after {FIX_WAIT_S:.0f} s; "
                "position will be missing unless a fix arrives during the recording")
    except Exception as exc:  # noqa: BLE001
        say(f"GPS: check failed ({exc}); continuing")
    return lg


def site_position(log_path, t0=None, t1=None, station=None, station_note=None, reason=None):
    """Position of a run from the GPS log `log_path` (usable fixes between t0 and t1, POSIX s, 1 s margin; all fixes when none
    fall inside). Returns a dict, always: "available" (bool), "reason" (why not), lat / lon (median), h_acc_m (median),
    spread_m (5-95 % range of the fixes, diagonal of the north and east ranges), fixes, satellites (median), speed_mps
    (median ground speed), speed_max_mps, speed_p90_mps, moving_fraction (fixes faster than 1 m/s), duration_s (first to last
    fix), hmsl_median_m / hmsl_min_m / hmsl_max_m (height above mean sea level, None without the field), "state" ("stationary": median speed < 1 m/s and spread < 15 m, else "moving" with "start" / "end"
    fix), and with a station: distance_to_tx_m and bearing_to_tx_deg (initial bearing from the receiver towards the
    transmitter, deg clockwise from north) and height_above_tx_m when the station has tx_hmsl_m. `station` is the dict of load_station, `station_note` its note."""
    out = {"available": False, "reason": reason or "no GPS log", "log": Path(log_path).name if log_path else None}
    if station_note:
        out["station_note"] = station_note
    if not log_path or not Path(log_path).exists():
        return out
    log = load_log(log_path)
    n = len(log["t_utc"])
    if not n:
        out["reason"] = reason or "no usable fix in the GPS log"
        return out
    sel = np.ones(n, bool)
    if t0 is not None and t1 is not None:
        sel = (log["t_utc"] >= t0 - 1.0) & (log["t_utc"] <= t1 + 1.0)
        if not sel.any():
            sel = np.ones(n, bool)
            out["window_note"] = "no fix inside the recording interval (clock offset?): all fixes of the log used"
    lat, lon = log["lat"][sel], log["lon"][sel]
    mlat, mlon = float(np.median(lat)), float(np.median(lon))
    north = (lat - mlat) * np.pi / 180 * EARTH_R
    east = (lon - mlon) * np.pi / 180 * EARTH_R * np.cos(np.deg2rad(mlat))
    spread = float(np.hypot(*(np.percentile(v, 95) - np.percentile(v, 5) for v in (north, east))))
    spd = log["speed_mps"][sel]
    speed = float(np.nanmedian(spd)) if np.isfinite(spd).any() else None
    still = spread < STATIONARY_SPREAD_M and (speed is None or speed < STATIONARY_SPEED_MPS)
    hacc = log["hacc_m"][sel]
    fin = np.isfinite(spd)
    hm = log["hmsl_m"][sel]
    hm = hm[np.isfinite(hm)]
    tt = log["t_utc"][sel]
    out.update(available=True, reason=None, lat=mlat, lon=mlon, fixes=int(sel.sum()), spread_m=spread, speed_mps=speed,
               speed_max_mps=float(spd[fin].max()) if fin.any() else None,
               speed_p90_mps=float(np.percentile(spd[fin], 90)) if fin.any() else None,
               moving_fraction=float(np.mean(spd[fin] > STATIONARY_SPEED_MPS)) if fin.any() else None,
               duration_s=float(tt[-1] - tt[0]),
               hmsl_median_m=float(np.median(hm)) if hm.size else None,
               hmsl_min_m=float(hm.min()) if hm.size else None, hmsl_max_m=float(hm.max()) if hm.size else None,
               h_acc_m=float(np.nanmedian(hacc)) if np.isfinite(hacc).any() else None,
               satellites=int(np.median(log["nsat"][sel])), stationary=bool(still), state="stationary" if still else "moving")
    if not still:
        out["start"] = {"lat": float(lat[0]), "lon": float(lon[0])}
        out["end"] = {"lat": float(lat[-1]), "lon": float(lon[-1])}
    if station:
        d, b = distance_bearing(mlat, mlon, station["tx_lat"], station["tx_lon"])
        out.update(distance_to_tx_m=float(d), bearing_to_tx_deg=float(b),
                   bearing_note="bearing from the receiver towards the transmitter, deg clockwise from north",
                   tx_name=station.get("tx_name", ""))
        if "tx_hmsl_m" in station and out["hmsl_median_m"] is not None:
            out["height_above_tx_m"] = out["hmsl_median_m"] - station["tx_hmsl_m"]
    return out


def position_line(pos):
    """One printed line for a site_position dict."""
    if not pos or not pos.get("available"):
        return f"Position missing: {(pos or {}).get('reason', 'no GPS')}"
    ns, ew = ("N" if pos["lat"] >= 0 else "S"), ("E" if pos["lon"] >= 0 else "W")
    acc = f"+-{pos['h_acc_m']:.0f} m, " if pos.get("h_acc_m") is not None else ""
    s = f"Position {abs(pos['lat']):.5f} {ns} {abs(pos['lon']):.5f} {ew} ({acc}{pos['satellites']} sat)"
    if pos["state"] == "moving":
        s = (f"Position MOVING, median {abs(pos['lat']):.5f} {ns} {abs(pos['lon']):.5f} {ew} ({acc}{pos['satellites']} sat), "
             f"spread {pos['spread_m']:.0f} m, start {pos['start']['lat']:.5f},{pos['start']['lon']:.5f} "
             f"end {pos['end']['lat']:.5f},{pos['end']['lon']:.5f}")
    if "distance_to_tx_m" in pos:
        s += f", {pos['distance_to_tx_m']:.0f} m, bearing {pos['bearing_to_tx_deg']:.0f} deg from the receiver to the TX"
    elif pos.get("station_note"):
        s += f"; {pos['station_note']}"
    return s


def gps_note(pos):
    """Site card note: gps: stationary / gps: moving (with start and end) / gps: no position."""
    if not pos or not pos.get("available"):
        return "gps: no position"
    if pos["state"] == "stationary":
        return "gps: stationary"
    return (f"gps: moving, start {pos['start']['lat']:.5f},{pos['start']['lon']:.5f} "
            f"end {pos['end']['lat']:.5f},{pos['end']['lon']:.5f}")
