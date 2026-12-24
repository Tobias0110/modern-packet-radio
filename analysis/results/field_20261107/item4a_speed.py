# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
"""Task 0059 item 4a: per-speed tables (and route segments for 140214Z) of the moving runs; writes item4a_speed.json / .md.
Run from the repository root: python3 analysis/results/field_20261107/item4a_speed.py"""
import json
from pathlib import Path

from analysis import onair_report as O

R = Path("analysis/results")
RUNS = [("field_rec_rtlsdr_20261107T134912Z", False), ("field_rec_rtlsdr_20261107T140214Z", True), ("field_rec_rtlsdr_20261101T143335Z", False)]
res = [O.v1_speed_table(R / d, segments=seg) for d, seg in RUNS]
out = Path(__file__).parent
(out / "item4a_speed.json").write_text(json.dumps(res, indent=1))
(out / "item4a_speed.md").write_text("# Task 0059 item 4a: goodput etc. by speed bin\n\n" + O.speed_table_md(res))
