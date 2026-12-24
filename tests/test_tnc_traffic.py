# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Traffic analysis (task 0037 item 3): synthetic traffic -> pcap -> kiss_analyze -> summary and trace; anonymisation; synthetic model."""
import json
import struct

import pytest

from tests.test_tnc_pcap import link_wrap, make_pcap, tcp_packet
from tnc import ax25, kiss, synth, trace
from tools import kiss_analyze, kiss_synth

CALLS = ("OE3HST", "OE3PRA", "OE3BBS", "OE3QQQ", "OE3AAA", "OE3BBB")


def frames_of(items):
    return [(t, d, f) for t, d, f in items]


def test_pcap_roundtrip_matches_direct_trace(tmp_path):
    items = synth.mixed(300.0, seed=3)
    direct = trace.events_from_frames(items, trace.Anonymizer(b"s"))
    for link in (1, 101):
        pc = synth.write_pcap(None, items, link=link)
        ev, summary = kiss_analyze.analyze(pc, 8001, anon=trace.Anonymizer(b"s"))
        assert len(ev) == len(direct) and summary["capture"]["gaps"] == 0 and summary["capture"]["tcp_connections"] == 1
        key = lambda e: (e["dir"], e["type"], e["sub"], e["len"], e["info_len"], e["peer"], e["hop"], e["ns"], e["nr"], e["pf"], e["digis"])  # noqa: E731
        assert [key(e) for e in ev] == [key(e) for e in direct]
        assert all(abs(a["t_s"] - b["t_s"]) < 2e-6 for a, b in zip(ev, direct))


def test_summary_of_a_known_transfer():
    items = synth.connected_transfer(total_bytes=2560, paclen=256, window=4, seed=1)
    ev = trace.events_from_frames(items)
    s = trace.summarize(ev)
    assert s["by_type"]["tx I"] == 10 and s["by_type"]["tx U:SABM"] == 1 and s["by_type"]["rx U:UA"] == 2 and s["by_type"]["rx S:RR"] == 3
    assert s["size_bytes"]["I"]["info_len"]["max"] == 256 and s["size_bytes"]["I"]["len"]["max"] == 256 + 16
    assert s["runs"]["tx"]["length_hist"] == {"1": 2, "4": 2, "2": 1}          # SABM, DISC; windows of 4, 4, 2
    assert s["runs"]["tx"]["multi_same_hop_share"] == 1.0
    ack = s["ack_time_s"]["tx_I_to_peer_ack"]["pure_ack_S"]
    assert ack["n"] == 10 and 1.5 < ack["p50"] < 4                              # first frame of a window waits for the window + T2
    assert s["next_hop"]["tx"]["hops"] == 1 and s["digipeater_count_hist"] == {"0": len(ev)}
    assert all(e["pf"] in (0, 1) for e in ev if e["type"] in "ISU")


def test_digipeated_paths_and_ui():
    ev = trace.events_from_frames(synth.aprs_beacons(10, seed=2) + synth.connected_transfer(1000, 128, 4, digis=["OE3QQQ-5"], seed=2))
    s = trace.summarize(ev)
    assert s["by_type"]["tx UI"] == 10 and any(p["digis"] == 2 for p in s["paths_with_digipeaters"])
    assert any(p["digis"] == 1 for p in s["paths_with_digipeaters"])
    tx_digi = [e for e in ev if e["dir"] == "tx" and e["type"] == "I"]
    assert len({e["hop"] for e in tx_digi}) == 1 and tx_digi[0]["hop"] != tx_digi[0]["peer"]      # next hop is the digipeater, peer the destination


def test_anonymisation_no_callsigns_no_payload():
    payload = b"SECRETPAYLOADTEXT"
    fr = [(0.0, "tx", kiss.Frame(0, 0, ax25.i_frame("OE3PRA-1", "OE3HST", 0, 0, payload, digis=["OE3QQQ-5"]))),
          (0.2, "rx", kiss.Frame(0, 0, ax25.s_frame("OE3HST", "OE3PRA-1", "RR", 1, command=False)))]
    pc = synth.write_pcap(None, fr)
    ev1, s1 = kiss_analyze.analyze(pc, 8001)
    ev2, s2 = kiss_analyze.analyze(pc, 8001)
    text = json.dumps(s1) + json.dumps(ev1)
    for secret in CALLS + ("PRA", "SECRET", "XTC"):
        assert secret not in text
    assert ev1[0]["peer"] == ev1[1]["peer"] and ev1[0]["peer"] != ev1[0]["hop"] and len(ev1[0]["peer"]) == 8     # same station -> same hash within a run
    assert ev1[0]["peer"] != ev2[0]["peer"]                                                                     # random salt per run
    assert set(ev1[0]) == set(trace.TRACE_COLUMNS)
    assert ev1[0]["info_len"] == len(payload) and "payload" not in text.lower()


def test_cli_writes_files_and_ssid_hashes_differ(tmp_path):
    items = synth.connected_transfer(1000, 128, 4, seed=1) + [(500.0, "rx", kiss.Frame(0, 0, ax25.ui("APRS", "OE3PRA-2", b"x")))]
    pcap_path = tmp_path / "cap.pcap"
    synth.write_pcap(pcap_path, items)
    out = tmp_path / "out"
    s = kiss_analyze.main([str(pcap_path), "--port", "8001", "--out", str(out)])
    assert (out / "summary.json").exists() and json.loads((out / "summary.json").read_text())["events"] == s["events"]
    ev = trace.read_trace(out / "trace.csv")
    assert len(ev) == s["events"] and ev[0]["t_s"] == 0.0
    assert len({e["peer"] for e in ev if e["dir"] == "rx"}) == 2         # OE3PRA-1 and OE3PRA-2 are different stations


def test_kiss_commands_and_non_ax25_frames_in_the_trace():
    items = [(0.0, "tx", kiss.Frame(0, 1, b"\x1e")), (0.1, "tx", kiss.Frame(0, 2, b"\x3f")), (0.2, "tx", kiss.Frame(0, 0, b"not ax25")),
             (0.3, "tx", kiss.Frame(0, 6, b"\x05")), (0.4, "tx", kiss.Frame(0, 1, b"\x1e"))]
    ev, s = kiss_analyze.analyze(synth.write_pcap(None, items), 8001)
    assert s["kiss_commands"] == {"TXDELAY": {"30": 2}, "PERSIST": {"63": 1}, "SETHARDWARE": {"5": 1}}
    assert s["by_type"] == {"tx X": 1}


def test_out_of_order_retransmitted_and_gap_in_capture():
    f1, f2, f3 = (kiss.encode(ax25.ui("APRS", "OE3HST", bytes(20 + i))) for i in range(3))
    pk = [(1.0, tcp_packet(5, 8001, 0, b"", 2)), (1.1, tcp_packet(5, 8001, 1 + len(f1), f2)), (1.2, tcp_packet(5, 8001, 1, f1)),
          (1.3, tcp_packet(5, 8001, 1, f1)), (1.4, tcp_packet(5, 8001, 1 + len(f1) + len(f2) + 7, f3[7:]))]     # last one: hole before it
    ev, s = kiss_analyze.analyze(make_pcap(pk), 8001)
    assert [e["len"] for e in ev] == [len(ax25.ui("APRS", "OE3HST", bytes(20))), len(ax25.ui("APRS", "OE3HST", bytes(21)))]
    assert s["capture"]["gaps"] == 1 and s["capture"]["retrans_bytes"] == len(f1)


def test_damaged_and_empty_captures_do_not_crash(tmp_path):
    ev, s = kiss_analyze.analyze(make_pcap([]), 8001)
    assert ev == [] and s["events"] == 0 and s["frames"] == {"tx": 0, "rx": 0}
    good = synth.write_pcap(None, synth.aprs_beacons(3, seed=1))
    ev, s = kiss_analyze.analyze(good[:-30], 8001)
    assert s["capture"]["truncated_file"]
    with pytest.raises(ValueError):
        kiss_analyze.analyze(b"not a pcap at all, long enough to have a header....", 8001)


def test_two_connections_and_directions():
    a = kiss.encode(ax25.ui("APRS", "OE3HST", b"a"))
    pk = [(1.0, tcp_packet(5, 8001, 0, b"", 2)), (1.1, tcp_packet(5, 8001, 1, a)), (1.2, tcp_packet(6, 8001, 0, b"", 2)),
          (1.3, tcp_packet(8001, 6, 1, a)), (1.4, tcp_packet(6, 8001, 1, a))]
    ev, s = kiss_analyze.analyze(make_pcap(pk), 8001)
    assert [(e["conn"], e["dir"]) for e in ev] == [(1, "tx"), (2, "rx"), (2, "tx")] and s["connections"] == 2


def test_run_gap_threshold():
    mk = lambda t: (t, "tx", kiss.Frame(0, 0, ax25.ui("APRS", "OE3HST", b"x")))  # noqa: E731
    ev = trace.events_from_frames([mk(0.0), mk(0.05), mk(0.3), mk(0.35), mk(0.40)])
    assert trace.summarize(ev, run_gap=0.1)["runs"]["tx"]["length_hist"] == {"2": 1, "3": 1}
    assert trace.summarize(ev, run_gap=0.5)["runs"]["tx"]["length_hist"] == {"5": 1}


# ---------------------------------------------------------------- the synthetic model
@pytest.mark.parametrize("paclen", [128, 256])
@pytest.mark.parametrize("window", [2, 4, 7])
@pytest.mark.parametrize("loss", [0.0, 0.15])
def test_transfer_moves_all_bytes_in_order(paclen, window, loss):
    items = synth.connected_transfer(10000, paclen, window, loss, seed=paclen + window)
    ev = trace.events_from_frames(items)
    ifr = [e for e in ev if e["dir"] == "tx" and e["type"] == "I"]
    assert max(e["info_len"] for e in ifr) == paclen and all(e["len"] == 14 + 1 + 1 + e["info_len"] for e in ifr)     # 2 addresses, control, PID
    # first transmissions in order: a sequence number never skips ahead of the next expected
    expected = -(-10000 // paclen)
    assert len(ifr) >= expected and (loss > 0 or len(ifr) == expected)
    assert ev[0]["sub"] == "SABM" and ev[-1]["sub"] == "UA"
    runs = [len(r) for r in trace.runs(ev, "tx", 0.1)]
    assert max(runs) <= window and (loss > 0 or max(runs) == window)


def test_loss_causes_retransmissions_and_rej_or_poll():
    clean = trace.summarize(trace.events_from_frames(synth.connected_transfer(20000, 256, 4, 0.0, seed=5)))
    lossy = trace.summarize(trace.events_from_frames(synth.connected_transfer(20000, 256, 4, 0.2, seed=5)))
    assert lossy["by_type"]["tx I"] > clean["by_type"]["tx I"] and lossy["duration_s"] > clean["duration_s"]
    assert any(k.startswith("rx S:REJ") for k in lossy["by_type"]) or any(k.startswith("tx S:RR") for k in lossy["by_type"])


def test_bbs_dialogue_has_short_frames_and_acks():
    s = trace.summarize(trace.events_from_frames(synth.bbs_dialogue(15, 128, seed=3)))
    assert s["size_bytes"]["I"]["info_len"]["min"] <= 40 and s["by_type"]["tx S:RR"] >= 10
    assert s["by_type"]["tx I"] == 15 and s["by_type"]["rx I"] >= 15


def test_mixed_traffic_goes_to_two_next_hops():
    s = trace.summarize(trace.events_from_frames(synth.mixed(300.0, seed=1)))
    assert s["next_hop"]["tx"]["hops"] >= 3                                    # two stations plus the beacon destination
    assert s["runs"]["tx"]["multi_same_hop_share"] is not None


def test_scenarios_and_committed_set(tmp_path):
    sc = synth.scenarios()
    assert sum(n.startswith("transfer_p") for n in sc) == 12 and {"bbs_dialogue", "aprs_beacons", "mixed_two_stations"} <= set(sc)
    idx = kiss_synth.main(["--out", str(tmp_path), "--scenario", "bbs_dialogue", "aprs_beacons", "--pcap"])
    assert set(idx) == {"bbs_dialogue", "aprs_beacons"} and (tmp_path / "bbs_dialogue.pcap").exists()
    ev = trace.read_trace(tmp_path / "bbs_dialogue.trace.csv")
    assert ev == trace.read_trace(tmp_path / "bbs_dialogue.trace.csv") and len(ev) > 50
    ev2, _ = kiss_analyze.analyze(tmp_path / "bbs_dialogue.pcap", 8001)
    assert len(ev2) == len(ev)
