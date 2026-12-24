# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Anonymised KISS traffic traces and their summary (task 0037 item 3). Standard library only.

A trace is a list of events (dicts), one per KISS frame, in time order; as CSV the columns are TRACE_COLUMNS:
  t_s      seconds from the first frame of the capture
  conn     TCP connection number (1, 2, ...); 0 for synthetic traffic
  dir      'tx' = application -> TNC (frame to be transmitted), 'rx' = TNC -> application (frame heard)
  type     I, S, U, UI (AX.25 class; UI separately), X (data frame that is not valid AX.25), K (KISS command frame other than data)
  sub      S: RR RNR REJ SREJ; U: SABM SABME DISC DM UA FRMR XID TEST; K: TXDELAY PERSIST SLOTTIME TXTAIL FULLDUPLEX SETHARDWARE RETURN
  len      length of the AX.25 frame (KISS data after unescaping, without the command byte)
  info_len bytes after control (and PID)
  peer     hash of the far station: destination of a tx frame, source of an rx frame
  hop      hash of next_hop(frame): first digipeater not yet repeated, else the destination (both directions)
  ns, nr   sequence numbers (I; nr also S), pf poll/final bit (0/1), digis number of digipeaters in the path
  path     '+'-joined hashes of the digipeaters, val parameter byte of a K frame
No payload bytes and no callsigns are ever written: callsigns (with SSID) become the first 8 hex digits of BLAKE2s(salt + call); the
salt is 16 random bytes per run (Anonymizer) and is never stored, so hashes cannot be compared between runs.

Time stamps are those of the TCP segment that completed the KISS frame: several frames in one segment share a time (a queued window
the application wrote at once), so `back to back` runs are defined by a gap threshold (default 0.1 s, `run_gap`).
Modulo: AX.25 modulo 8 unless a SABME was seen between a pair of stations (then 128 for that pair until the next SABM).

summarize(events) gives: counts by direction and type, frame size distributions by type, inter-frame gaps per direction, runs of
back-to-back frames (length histogram, bytes, share of runs whose frames all have the same next hop), time from a received I frame to the
next frame sent to the same peer that is S or I (the acknowledgement, kind S = pure ack, I = piggybacked), the same for our I frames
(time to the next S or I frame received from the peer; contains the radio round trip), counts per next hop, paths with digipeaters,
KISS parameter commands. Acknowledgement matching is by peer and time only (not by N(R)), a heuristic; limit `ack_max` seconds.
"""
import bisect
import csv
import hashlib
import json
import os
import statistics
from collections import Counter, defaultdict

from . import ax25, kiss

TRACE_COLUMNS = ["t_s", "conn", "dir", "type", "sub", "len", "info_len", "peer", "hop", "ns", "nr", "pf", "digis", "path", "val"]
CMD_NAMES = {1: "TXDELAY", 2: "PERSIST", 3: "SLOTTIME", 4: "TXTAIL", 5: "FULLDUPLEX", 6: "SETHARDWARE", 0xFF: "RETURN"}


class Anonymizer:
    """Callsign -> 8 hex digits, salted. salt=None: 16 fresh random bytes (never stored)."""

    def __init__(self, salt=None):
        self._salt = os.urandom(16) if salt is None else bytes(salt)

    def __call__(self, text):
        return hashlib.blake2s(self._salt + text.encode("ascii", "replace"), digest_size=4).hexdigest()


def event_from_kiss(t, conn, direction, frame, anon, modulos):
    """Event dict for a kiss.Frame (no payload kept)."""
    base = {"t_s": t, "conn": conn, "dir": direction, "type": "K", "sub": "", "len": len(frame.data), "info_len": 0, "peer": "", "hop": "",
            "ns": "", "nr": "", "pf": "", "digis": 0, "path": "", "val": ""}
    if frame.cmd != kiss.CMD_DATA:
        base["sub"] = CMD_NAMES.get(frame.cmd, f"CMD{frame.cmd}")
        base["val"] = frame.data[0] if frame.data else ""
        return base
    pair = None
    raw = frame.data
    f = ax25.parse(raw, 8)
    if f is not None:
        pair = frozenset((f.dest.text, f.src.text))
        if modulos.get(pair) == 128:
            f = ax25.parse(raw, 128) or f
        if f.subtype == "SABME":
            modulos[pair] = 128
        elif f.subtype == "SABM":
            modulos[pair] = 8
    if f is None:
        base["type"] = "X"
        return base
    base.update(type="UI" if f.subtype == "UI" else f.kind, sub=f.subtype if f.kind in "SU" and f.subtype != "UI" else "", info_len=f.info_len,
                ns="" if f.ns is None else f.ns, nr="" if f.nr is None else f.nr, pf=int(f.pf), digis=len(f.digis),
                peer=anon(f.dest.text if direction == "tx" else f.src.text), hop=anon(ax25.next_hop(f)),
                path="+".join(anon(d.text) for d in f.digis))
    return base


def events_from_flows(flows, anon=None, stats=None):
    """Events of all flows (pcap.Flow): the streams are decoded with kiss.Decoder, a gap in a stream resets the decoder."""
    anon = anon or Anonymizer()
    stats = {} if stats is None else stats
    for k in ("frames", "gaps", "gap_bytes", "retrans_bytes", "garbage_bytes", "bad_escape", "too_long"):
        stats.setdefault(k, 0)
    out, modulos = [], {}
    for fl in flows:
        for direction, st in (("tx", fl.to_server), ("rx", fl.to_client)):
            dec = kiss.Decoder()
            stats["retrans_bytes"] += st.retrans_bytes
            latest = 0.0
            for ts, data, gap in st.pieces():
                latest = ts = max(latest, ts)          # out-of-order arrival: a frame is complete when the stream is contiguous up to it
                if gap:
                    stats["gaps"] += 1
                    stats["gap_bytes"] += gap
                    dec = kiss.Decoder()
                for fr in dec.feed(data):
                    stats["frames"] += 1
                    out.append(event_from_kiss(ts, fl.id, direction, fr, anon, modulos))
            for k in ("garbage_bytes", "bad_escape", "too_long"):
                stats[k] += dec.stats[k]
    out.sort(key=lambda e: e["t_s"])
    if out:
        t0 = out[0]["t_s"]
        for e in out:
            e["t_s"] = round(e["t_s"] - t0, 6)
    return out


def events_from_frames(items, anon=None, conn=0):
    """Events from (t, 'tx'|'rx', kiss.Frame) triples (synthetic traffic or a decoded log)."""
    anon = anon or Anonymizer()
    modulos = {}
    return [event_from_kiss(round(t, 6), conn, d, fr, anon, modulos) for t, d, fr in sorted(items, key=lambda x: x[0])]


def write_trace(path, events):
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, TRACE_COLUMNS)
        w.writeheader()
        w.writerows(events)


def read_trace(path):
    """Events from a trace CSV (numbers converted)."""
    out = []
    with open(path, newline="") as fh:
        for r in csv.DictReader(fh):
            for k in ("conn", "len", "info_len", "digis"):
                r[k] = int(r[k])
            r["t_s"] = float(r["t_s"])
            for k in ("ns", "nr", "pf", "val"):
                r[k] = int(r[k]) if r[k] != "" else ""
            out.append(r)
    return out


# ---------------------------------------------------------------- summary
def dist(v):
    v = sorted(v)
    if not v:
        return {"n": 0}
    q = lambda p: v[min(len(v) - 1, int(p * len(v)))]  # noqa: E731
    return {"n": len(v), "min": v[0], "mean": round(statistics.fmean(v), 4), "p50": q(0.5), "p90": q(0.9), "max": v[-1]}


def runs(events, direction, gap):
    """Runs of back-to-back data frames of one direction: consecutive frames with a spacing of at most `gap` seconds."""
    out, cur = [], []
    for e in events:
        if e["dir"] != direction or e["type"] == "K":
            continue
        if cur and e["t_s"] - cur[-1]["t_s"] > gap:
            out.append(cur)
            cur = []
        cur.append(e)
    if cur:
        out.append(cur)
    return out


def run_stats(rs):
    hist = Counter(min(len(r), 8) for r in rs)
    multi = [r for r in rs if len(r) >= 2]
    return {"runs": len(rs), "length_hist": {("8+" if k == 8 else str(k)): hist[k] for k in sorted(hist)}, "frames_per_run": dist([len(r) for r in rs]),
            "bytes_per_run": dist([sum(e["len"] for e in r) for r in rs]), "duration_s": dist([r[-1]["t_s"] - r[0]["t_s"] for r in multi]),
            "multi_frame_runs": len(multi), "multi_same_hop_share": round(sum(len({e["hop"] for e in r}) == 1 for r in multi) / len(multi), 3) if multi else None,
            "multi_with_I_share": round(sum(any(e["type"] == "I" for e in r) for r in multi) / len(multi), 3) if multi else None}


def ack_times(events, first_dir, ack_max):
    """For each I frame in direction first_dir: seconds to the next S or I frame to/from the same peer in the other direction."""
    other = "rx" if first_dir == "tx" else "tx"
    by_peer = defaultdict(list)
    for e in events:
        if e["dir"] == other and e["type"] in ("S", "I") and e["peer"]:
            by_peer[e["peer"]].append(e)
    times = {p: [e["t_s"] for e in v] for p, v in by_peer.items()}
    out = {"S": [], "I": []}
    for e in events:
        if e["dir"] == first_dir and e["type"] == "I" and e["peer"] in by_peer:
            i = bisect.bisect_right(times[e["peer"]], e["t_s"])
            if i < len(times[e["peer"]]):
                a = by_peer[e["peer"]][i]
                if a["t_s"] - e["t_s"] <= ack_max:
                    out[a["type"]].append(round(a["t_s"] - e["t_s"], 6))
    return {"all": dist(out["S"] + out["I"]), "pure_ack_S": dist(out["S"]), "piggyback_I": dist(out["I"])}


def per_hop(events, direction, top):
    h = defaultdict(lambda: Counter())
    for e in events:
        if e["dir"] == direction and e["type"] != "K" and e["hop"]:
            c = h[e["hop"]]
            c["frames"] += 1
            c["bytes"] += e["len"]
            c[e["type"]] += 1
    rows = sorted(h.items(), key=lambda kv: -kv[1]["frames"])
    return {"hops": len(h), "top": [{"hop": k} | dict(v) for k, v in rows[:top]]}


def summarize(events, run_gap=0.1, ack_max=10.0, top=20):
    """Summary dict (JSON serialisable, anonymous) of a trace."""
    data = [e for e in events if e["type"] != "K"]
    dur = events[-1]["t_s"] - events[0]["t_s"] if events else 0.0
    sizes = {}
    for typ in ("I", "S", "U", "UI", "X"):
        for key in ("len", "info_len"):
            v = [e[key] for e in data if e["type"] == typ]
            if v:
                sizes.setdefault(typ, {})[key] = dist(v)
    gaps = {}
    for d in ("tx", "rx"):
        ts = [e["t_s"] for e in data if e["dir"] == d]
        gaps[d] = dist([b - a for a, b in zip(ts, ts[1:])])
    paths = Counter((e["dir"], e["path"]) for e in data if e["digis"])
    cmds = defaultdict(Counter)
    for e in events:
        if e["type"] == "K":
            cmds[e["sub"]][e["val"]] += 1
    sub = Counter((e["dir"], e["type"] + (":" + e["sub"] if e["sub"] else "")) for e in data)
    return {"duration_s": round(dur, 3), "events": len(events), "connections": len({e["conn"] for e in events}), "run_gap_s": run_gap,
            "frames": {d: sum(e["dir"] == d for e in data) for d in ("tx", "rx")},
            "by_type": {f"{d} {t}": n for (d, t), n in sorted(sub.items())},
            "size_bytes": sizes, "inter_frame_gap_s": gaps,
            "runs": {d: run_stats(runs(events, d, run_gap)) for d in ("tx", "rx")},
            "ack_time_s": {"rx_I_to_our_ack": ack_times(events, "rx", ack_max), "tx_I_to_peer_ack": ack_times(events, "tx", ack_max)},
            "next_hop": {d: per_hop(events, d, top) for d in ("tx", "rx")},
            "digipeater_count_hist": {str(k): v for k, v in sorted(Counter((e["digis"]) for e in data).items())},
            "paths_with_digipeaters": [{"dir": d, "digis": p.count("+") + 1, "path": p, "frames": n} for (d, p), n in paths.most_common(top)],
            "kiss_commands": {k: {str(val): n for val, n in v.items()} for k, v in cmds.items()}}


def write_summary(path, summary):
    with open(path, "w") as fh:
        json.dump(summary, fh, indent=1)
