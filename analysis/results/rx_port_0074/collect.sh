#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Collect the sim-box run rx0074 (task 0074 item 5) when `ssh sim-box 'job wait rx0074 85'` prints "exit 0". Run from the repo root.
set -e
sim-sync-down . analysis/results/rx_port_0074_box
cp analysis/results/rx_port_0074_box/report.md analysis/results/rx_port_0074/report.md
cp analysis/results/rx_port_0074_box/results.json analysis/results/rx_port_0074/results.json
rm -rf analysis/results/rx_port_0074_box
ssh sim-box 'ls /work/idle0074_failed 2>/dev/null | head'   # kept case files of failing chunks (empty = none)
