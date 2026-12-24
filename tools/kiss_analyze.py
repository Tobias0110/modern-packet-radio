# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""kiss_analyze.py: anonymised summary and trace of the KISS TCP stream in a tcpdump .pcap (task 0037, docs/kiss-test-data.md).

usage: python3 tools/kiss_analyze.py capture.pcap --port 8101 [--out DIR] [--run-gap 0.1] [--ack-max 10]

Writes DIR/summary.json and DIR/trace.csv (default DIR = analysis/results/<capture name>_kiss). No payload bytes and no callsigns are
written: callsigns become salted hashes, the salt is random per run and never stored (hashes differ between runs). Column definitions and
the summary content: tnc/trace.py. The capture itself stays with the owner and is never committed."""
import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from tnc import pcap, trace  # noqa: E402


def analyze(source, port, run_gap=0.1, ack_max=10.0, anon=None):
    """(events, summary) of a pcap (path or bytes) with the KISS stream on TCP `port`."""
    pstats, tstats, kstats = {}, {}, {}
    flows = pcap.tcp_flows(pcap.read_pcap(source, pstats), port, tstats)
    events = trace.events_from_flows(flows, anon or trace.Anonymizer(), kstats)
    summary = trace.summarize(events, run_gap, ack_max)
    summary["capture"] = {"packets": tstats["packets"], "tcp_packets_on_port": tstats["tcp_packets"], "unparsed_packets": tstats["unparsed"],
                          "truncated_file": bool(pstats.get("truncated")), "tcp_connections": len(flows), **kstats}
    return events, summary


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("pcap", type=Path)
    p.add_argument("--port", type=int, required=True, help="TCP port of the KISS stream (e.g. 8101 for kisshub, 8001 for Direwolf)")
    p.add_argument("--out", type=Path)
    p.add_argument("--run-gap", type=float, default=0.1, help="frames of one direction closer than this (s) belong to one run (default 0.1)")
    p.add_argument("--ack-max", type=float, default=10.0, help="longest I frame to acknowledgement time counted (s)")
    a = p.parse_args(argv)
    events, summary = analyze(a.pcap, a.port, a.run_gap, a.ack_max)
    out = a.out or REPO / "analysis" / "results" / f"{a.pcap.stem}_kiss"
    out.mkdir(parents=True, exist_ok=True)
    trace.write_trace(out / "trace.csv", events)
    trace.write_summary(out / "summary.json", summary)
    print(f"{summary['events']} KISS frames in {summary['connections']} connection(s), {summary['duration_s']} s; results in {out}")
    return summary


if __name__ == "__main__":
    main()
