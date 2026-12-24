# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Shared settings of the raspi-* helpers (task 0060; rules in docs/raspi-board-procedure.md).
# RASPI_HOST (default raspi), RASPI_WORK (default /home/klaus/work): the board side never leaves RASPI_WORK.
# RASPI_DRYRUN=1 prints the ssh / rsync commands instead of running them (test without the board).
# No retry loops (rule 8): one try with a short connect timeout, then the error is reported.
RASPI_HOST=${RASPI_HOST:-raspi}
RASPI_WORK=${RASPI_WORK:-/home/klaus/work}
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10)
run() {
    if [ "${RASPI_DRYRUN:-0}" = 1 ]; then printf 'DRYRUN:'; printf ' %q' "$@"; printf '\n'; else "$@"; fi
}
check_rel() {   # board paths are relative to RASPI_WORK: no absolute paths, no ..
    case "$1" in /*|..|../*|*/..|*/../*) echo "path must be relative and stay below $RASPI_WORK: $1" >&2; exit 2 ;; esac
}
