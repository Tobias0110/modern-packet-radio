# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Shared settings of the nano-* helpers (task 0060; rules in docs/nanopi-board-procedure.md).
# NANO_HOST (default nano), NANO_WORK (default /home/klaus/work): the board side never leaves NANO_WORK.
# NANO_DRYRUN=1 prints the ssh / rsync commands instead of running them (test without the board).
# No retry loops (rule 8): one try with a short connect timeout, then the error is reported.
NANO_HOST=${NANO_HOST:-nano}
NANO_WORK=${NANO_WORK:-/home/klaus/work}
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10)
run() {
    if [ "${NANO_DRYRUN:-0}" = 1 ]; then printf 'DRYRUN:'; printf ' %q' "$@"; printf '\n'; else "$@"; fi
}
check_rel() {   # board paths are relative to NANO_WORK: no absolute paths, no ..
    case "$1" in /*|..|../*|*/..|*/../*) echo "path must be relative and stay below $NANO_WORK: $1" >&2; exit 2 ;; esac
}
