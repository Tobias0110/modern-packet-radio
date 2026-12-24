<!-- SPDX-License-Identifier: GPL-3.0-or-later; Copyright (C) Tobias Ecker and Matthias Preymann -->
# Superseded (task 0097 A.1, 2026-12-19)

This loop table (task 0095, harness that puts phantom ACKs on the air) is superseded by the strict table of task 0096,
`analysis/results/update84_0096/loop_rows_strict/table/table.md`, which is now the published goodput table. It is kept as the
record of the 0086-0095 behaviour (`tools/loop_table.py --phantom-acks` reproduces it). The strict table differs in 22 of 480
transfers and 3 of 60 row medians (fixed rows, all upward: +0.18, +1.475, +0.015 kbit/s).
