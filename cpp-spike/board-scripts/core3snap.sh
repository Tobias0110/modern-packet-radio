#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Snapshot of every thread whose last CPU is core 3: tid comm run_ns wait_ns slices (/proc/<pid>/task/<tid>/schedstat).
# No root needed. Two snapshots around a run show which SCHED_OTHER threads on core 3 waited (2026-11-13 stall probe).
for d in /proc/[0-9]*/task/[0-9]*; do
  read -r st < "$d/stat" 2>/dev/null || continue
  set -- ${st##*) }        # fields after "(comm) ": $1 = state (field 3), so field 39 (processor) is $37
  [ "${37}" = 3 ] || continue
  read -r run wait sl < "$d/schedstat" 2>/dev/null || continue
  echo "$(basename "$d") $(cat "$d/comm") $run $wait $sl"
done
