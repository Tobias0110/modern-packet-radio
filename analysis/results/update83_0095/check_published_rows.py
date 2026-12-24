# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0095 B: no committed loop-table row sends a burst that the receiver refuses as invalid (payload mode id 11 .. 14, payload length <= 4).

Every `table.json` under analysis/results with rows that carry `modes` ("mode/rate": number of data bursts) is read: every mode id must be a ladder
mode (0 .. len(fec.MODES) - 1 = 10). The smallest payload any transfer can send is that of a 1-byte frame (tnc.pack.n_user_for), its header length
is checked against the C++ boundary (length > CRC_BYTES = 4). Probes are header-only (mode id 15, length 0) and are not in `modes`.
Run from the repository root: python3 analysis/results/update83_0095/check_published_rows.py"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from modem import fec                       # noqa: E402
from sounder import frame_v1 as F            # noqa: E402
from tnc import pack                         # noqa: E402

PUBLISHED = "analysis/results/h4_rerun_0091/table_hat150_v3b_104096/table.json"


def main():
    n_modes = len(fec.MODES)
    smallest = F.payload_length(pack.n_user_for([1]))
    print(f"ladder modes: ids 0 .. {n_modes - 1}; invalid ids 11 .. 14; smallest payload of a 1-byte frame: length {smallest} (invalid: <= {F.CRC_BYTES})")
    assert n_modes == 11 and smallest > F.CRC_BYTES
    files = sorted((ROOT / "analysis/results").rglob("table*.json"))
    total = 0
    for f in files:
        try:
            d = json.loads(f.read_text())
        except ValueError:
            continue
        rows = d.get("rows") if isinstance(d, dict) else None
        if not rows or not isinstance(rows[0], dict) or "modes" not in rows[0]:
            continue
        ids = set()
        for r in rows:
            for k in r["modes"]:
                ids.add(int(k.split("/")[0]))
        bad = sorted(i for i in ids if not 0 <= i < n_modes)
        total += len(rows)
        print(f"{f.relative_to(ROOT)}: {len(rows)} rows, mode ids {min(ids)} .. {max(ids)}, sizes {sorted({r['case']['size'] for r in rows})}"
              f"{'  <-- INVALID ' + str(bad) if bad else ''}")
        assert not bad, (f, bad)
    assert (ROOT / PUBLISHED).exists()
    print(f"{total} rows in {len(files)} table files checked: none sends mode id 11 .. 14 or a payload length of 4 or less")


if __name__ == "__main__":
    main()
