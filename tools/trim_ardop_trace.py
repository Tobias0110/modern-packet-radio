# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Trim a tools/tcp_trace.py recording of an ARDOP host program (task 0052 item 6) into the compact event file that tests/test_ardop_pat_replay_0052.py replays.

    python3 tools/trim_ardop_trace.py trace.txt > events.txt

One event per line, in trace order:
    c> TEXT     a command line of the host program (command port), full text
    c< TEXT     one line the TNC sent on the command port (BUFFER n lines are dropped: their numbers depend on the write sizes)
    d> N        the host program wrote a data frame with N data bytes (plain dialect: 2-byte count + data; the content is not kept)
    d< N        the TNC sent an ARQ frame with N data bytes (count + tag + data; the count includes the tag)
    # ...       comment (the first line says where it came from)
For a replay record with `--max-bytes` of at least 200 in tcp_trace (a cut command chunk keeps its visible start and ends in ` ...`).
"""
import re
import sys


def events(lines):
    out = []
    for ln in lines:
        f = re.match(r"\s*[\d.]+ frame ([<>]) +(\d+) (\w*)", ln)
        if f:
            out.append(f"d{f.group(1)} {f.group(2)}")
            continue
        m = re.match(r"\s*([\d.]+) (cmd |data) ([<>]) +(\d+) (.*)$", ln.rstrip("\n"))
        if not m:
            continue
        role, arrow, n, rest = m.group(2).strip(), m.group(3), int(m.group(4)), m.group(5)
        hexpart = rest.split(" | ")[0]
        if role == "data":
            continue                                       # the frame lines carry the data events
        cut = hexpart.endswith("...")                        # chunk cut by --max-bytes: the visible start is kept, marked with " ..." (not usable for a replay)
        raw = bytes.fromhex(hexpart.removesuffix(" ...").removesuffix("..."))
        for part in raw.split(b"\r"):
            if not part:
                continue
            text = part.decode("ascii") + (" ..." if cut and part is raw.split(b"\r")[-1] else "")
            if arrow == "<" and text.startswith("BUFFER "):
                continue
            out.append(f"c{arrow} {text}")
    return out


def main():
    src = sys.argv[1]
    print(f"# recorded with Pat v1.0.1 against tools/ardop_pair.py, {src.split('/')[-1]}")
    print("\n".join(events(open(src))))


if __name__ == "__main__":
    main()
