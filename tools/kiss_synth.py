# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""kiss_synth.py: synthetic KISS traffic traces and summaries (task 0037). Model and assumptions: docstring of tnc/synth.py.

usage: python3 tools/kiss_synth.py --out DIR [--scenario NAME ...] [--pcap]

For every scenario writes DIR/<name>.trace.csv (format of tools/kiss_analyze.py, tnc/trace.py) and DIR/<name>.summary.json, plus
DIR/index.json. Callsigns are hashed with a FIXED salt here (synthetic data, so that the committed files are reproducible).
--pcap also writes DIR/<name>.pcap (not for committing)."""
import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from tnc import synth, trace  # noqa: E402

SALT = b"synthetic traffic, not secret"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--scenario", nargs="*", help="names (default: all)")
    p.add_argument("--pcap", action="store_true")
    p.add_argument("--run-gap", type=float, default=0.1)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    index = {}
    for name, items in synth.scenarios().items():
        if a.scenario and name not in a.scenario:
            continue
        ev = trace.events_from_frames(items, trace.Anonymizer(SALT))
        trace.write_trace(a.out / f"{name}.trace.csv", ev)
        s = trace.summarize(ev, a.run_gap)
        trace.write_summary(a.out / f"{name}.summary.json", s)
        if a.pcap:
            synth.write_pcap(a.out / f"{name}.pcap", items)
        index[name] = {"events": s["events"], "duration_s": s["duration_s"], "frames": s["frames"], "tx_runs": s["runs"]["tx"]["length_hist"]}
    (a.out / "index.json").write_text(json.dumps(index, indent=1))
    print(f"{len(index)} scenarios in {a.out}")
    return index


if __name__ == "__main__":
    main()
