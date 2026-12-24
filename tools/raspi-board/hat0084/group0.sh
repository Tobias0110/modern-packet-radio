#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# Task 0084 group 0 (fit and power): READ ONLY. No SPI, no GPIO write, no I2S. Cabling: J1 terminated 50 ohm, J2 unconnected.
#   tools/raspi-board/raspi-run --sync tools/raspi-board/hat0084 hat0084_group0 bash tools/raspi-board/hat0084/group0.sh
# Nothing is timed, so no Placement line (the script reads files and runs vcgencmd / pinctrl only).
set -u
. "$(dirname "$(readlink -f "$0")")/lib.sh"
echo "#info date $(date -Is)"; echo "#info uname $(uname -a)"; echo "#info uptime $(uptime -p), load $(cut -d' ' -f1-3 /proc/loadavg)"
t=$(vcgencmd get_throttled 2>&1); echo "#info vcgencmd_throttled $t"
case "$t" in throttled=0x0) item throttled PASS "$t" ;; throttled=*) item throttled FAIL "$t (under-voltage or throttling seen: bits 0-3 now, 16-19 since boot)" ;; *) item throttled FAIL "vcgencmd does not work: $t" ;; esac
echo "#info temperature $(vcgencmd measure_temp 2>&1) ($(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null) m degC)"
echo "#info arm clock $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null) kHz (cpufreq; vcgencmd measure_clk is not registered on this firmware)"
# HAT ID EEPROM (the firmware reads it at boot; these are device-tree properties)
for p in vendor product product_id product_ver uuid; do echo "#hat $p = $(tr -d '\0' < /proc/device-tree/hat/$p 2>/dev/null)"; done
[ "$(tr -d '\0' < /proc/device-tree/hat/product_id 2>/dev/null)" = 0x1255 ] && item hat_eeprom PASS "product_id 0x1255, $(tr -d '\0' < /proc/device-tree/hat/vendor 2>/dev/null) / $(tr -d '\0' < /proc/device-tree/hat/product 2>/dev/null)" || { grep -q "^force_eeprom_read=0" /boot/firmware/config.txt && item hat_eeprom INFO "no /proc/device-tree/hat: EEPROM ignored by force_eeprom_read=0 (apply.sh --with-hat); id read before: OH2EAT / SXceiver / 0x1255 / 0x0102" || item hat_eeprom FAIL "no HAT id 0x1255 in /proc/device-tree/hat"; }
# config.txt: the marked blocks and whatever else touches spi / i2s / gpio / dtoverlay
echo "#config marked blocks:"; awk '/^# image\/raspi (I2S|HAT) begin/ {p = 1} p {print "#config   " $0} /^# image\/raspi (I2S|HAT) end/ {p = 0}' /boot/firmware/config.txt
grep -n -E '^(dtoverlay|dtparam|gpio)=' /boot/firmware/config.txt | sed 's/^/#config line /'
echo "#info cmdline $(cat /proc/cmdline)"
# loaded overlays, SPI nodes
echo "#overlays $(dtoverlay -l 2>&1 | tr '\n' ' ')"
ls -l /dev/spidev* 2>&1 | sed 's/^/#dev /'
echo "#spi0 status $(tr -d '\0' < /proc/device-tree/soc/spi@7e204000/status 2>/dev/null)"
n=$(ls /dev/spidev0.* 2>/dev/null | wc -l); echo "#info spidev nodes on bus 0: $n"
echo "#groups $(id -nG)"
echo "#asound $(tr '\n' ' ' < /proc/asound/cards 2>/dev/null)"
# pin state (needs group gpio; read only)
if command -v pinctrl >/dev/null; then
    if p=$(pinctrl get 5,8-11,18-23 2>&1) && ! printf '%s' "$p" | grep -q 'Must be root'; then printf '%s\n' "$p" | sed 's/^/#pin /'
        for g in 22 23; do printf '%s\n' "$p" | grep -E "^ *$g:" | grep -q ' ip .*pd.*| lo' && item "gpio${g}_low" PASS "GPIO$g input, pull-down, low (chip TX supply off)" || item "gpio$g" INFO "GPIO$g: $(printf '%s\n' "$p" | grep -E "^ *$g:")"; done
    else echo "#pin not readable (klaus is not in group gpio yet: apply.sh --with-hat): $p"; item pins INFO "not readable without group gpio"; fi
fi
# kernel log lines (dmesg may be restricted for klaus)
if d=$(dmesg 2>&1) && ! printf '%s' "$d" | grep -q 'Operation not permitted\|not permitted'; then printf '%s\n' "$d" | grep -i -E 'spi|i2s|hat|under-?voltage|sx1255' | tail -n 40 | sed 's/^/#dmesg /'; printf '%s\n' "$d" | grep -q -i -E 'spi|i2s|hat|under-?voltage|sx1255' || echo "#dmesg no line about spi / i2s / hat / under-voltage / sx1255 since boot"
else echo "#dmesg not readable (kernel.dmesg_restrict): $(printf '%s' "$d" | head -1)"; fi
journalctl -k --no-pager 2>/dev/null | grep -i -E 'spi|i2s|hat|under-?voltage' | tail -n 20 | sed 's/^/#journal /'
finish group0
