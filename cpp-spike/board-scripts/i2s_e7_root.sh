#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0066 item 1(a) E7: warm-up variants. Each variant needs the I2S0 block "in place" (as after a reboot); E6 (task 0065)
# showed that the driver rebind gives the same state. So: the FIRST variant uses the reboot state, every later one a fresh
# rebind (/usr/local/sbin/i2s0-rebind.sh, installed by apply.sh). After each reset: one warm-up, then 20 linked starts of 5 s
# with the marker pattern, correction off (i2s_duplex --warmup Wx --starts 20, run as klaus). Order: W1 (reboot state), then
# control without warm-up, W2, W3, W5, W4 (W4 last: items 1(b)-(d) continue from its state as klaus).
#
# Read-only for the system apart from the rebinds (the same unbind / bind the owner ran for E6); changes no setting.
# Run as root RIGHT AFTER THE REBOOT, before anything opens the sound card, from /home/klaus/work/cpp-spike/build/cross/bin:
#   sudo bash i2s_e7_root.sh
# Output (owned by klaus): e7_root.txt. Takes about 12 minutes.
set -u
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 2; }
cd "$(dirname "$(readlink -f "$0")")" || exit 2
pgrep -x i2s_duplex >/dev/null && { echo "i2s_duplex already running: stop it first" >&2; exit 2; }
REB=/usr/local/sbin/i2s0-rebind.sh
[ -x "$REB" ] || { echo "$REB missing (apply.sh --i2s installs it)" >&2; exit 2; }
RS=/sys/devices/platform/soc/1c22000.i2s/power/runtime_status
OUT=e7_root.txt
C="--device hw:loopback,0 --rate 192000 --channels 2 --format S32_LE --period 128 --buffer-ms 20 --core 2 --fifo 80 --pattern marker --mode linked --starts 20 --start-seconds 5"
info(){ echo "#$1 uptime_s $(cut -d' ' -f1 /proc/uptime) temp $(cat /sys/class/thermal/thermal_zone0/temp) runtime_status $(cat $RS 2>/dev/null)"; }
run(){  # $1 = warm-up variant (none = control)
    info "before_$1"
    sudo -u klaus timeout 300 ./i2s_duplex $C --warmup "$1" | grep -E '"warmup"|"start_result"|"start_summary"'
    echo "#rc ${PIPESTATUS[0]}"
    info "after_$1"
}
{
    echo "#e7 date $(date -Is) kernel $(uname -r)"
    info boot
    echo "#variant W1 (reboot state)"; run W1
    for v in none W2 W3 W5 W4; do
        echo "#rebind for $v"; "$REB" 2>&1 | sed 's/^/#rebind /'
        [ "${PIPESTATUS[0]}" = 0 ] || { echo "#rebind failed: stopped (reboot the board)"; break; }
        sleep 2
        echo "#variant $v"; run "$v"
    done
    dmesg 2>/dev/null | grep -i -E 'i2s|asoc|loopback' | tail -n 12 | sed 's/^/#dmesg /'
    echo "#done"
} > "$OUT" 2>&1
chown klaus:klaus "$OUT"
grep -E '"warmup"|start_summary|^#variant|^#rc' "$OUT" | sed -E 's/.*"warmup":"([^"]*)".*"ms":([0-9.]+).*"slot_phase":(-?[0-9]+).*/  warm-up \1 \2 ms phase \3/; s/.*"phase0":([0-9]+),"phase1":([0-9]+).*/  starts: phase0 \1 phase1 \2/'
echo "full output: $(pwd)/$OUT"
