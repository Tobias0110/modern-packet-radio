#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0095: slow sweeps (LayoutSweep, HeaderSweep) on the sim-box; $1 = before | after. Recipe of task 0093 verify.md section 1.
set -e
tag=$1
python3 cpp/build.py release --jobs 54 --build-dir cpp/build-box95$tag
cpp/build-box95$tag/native-release-vext/bin/modem_tests --suite LayoutSweep --suite HeaderSweep --only slow --data-cases=3000 > analysis/results/update83_0095/slow_${tag}_box.log 2>&1
